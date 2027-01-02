from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import suppress
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    cast,
)

from strawberry.exceptions import ConnectionRejectionError
from strawberry.http.exceptions import NonTextMessageReceived, WebSocketDisconnected
from strawberry.http.typevars import Context, RootValue
from strawberry.subscriptions.protocols.graphql_ws.types import (
    CompleteMessage,
    ConnectionInitMessage,
    ConnectionTerminateMessage,
    DataMessage,
    ErrorMessage,
    OperationMessage,
    StartMessage,
    StopMessage,
)
from strawberry.types.execution import ExecutionResult, PreExecutionError
from strawberry.types.unset import UnsetType

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from datetime import timedelta

    from strawberry.http.async_base_view import AsyncBaseHTTPView, AsyncWebSocketAdapter
    from strawberry.schema import BaseSchema

logger = logging.getLogger("strawberry.ws")


class BaseGraphQLWSHandler(Generic[Context, RootValue]):
    def __init__(  # noqa: PLR0917
        self,
        view: AsyncBaseHTTPView[Any, Any, Any, Any, Any, Context, RootValue],
        websocket: AsyncWebSocketAdapter,
        context: Context,
        root_value: RootValue | None,
        schema: BaseSchema,
        keep_alive: bool,
        keep_alive_interval: float | None,
        max_subscriptions_per_connection: int | None = None,
    ) -> None:
        self.view = view
        self.websocket = websocket
        self.context = context
        self.root_value = root_value
        self.schema = schema
        self.keep_alive = keep_alive
        self.keep_alive_interval = keep_alive_interval
        self.max_subscriptions_per_connection = max_subscriptions_per_connection
        self.connection_init_wait_timeout: timedelta | None = (
            view.connection_init_wait_timeout
        )
        self.connection_init_timeout_task: asyncio.Task | None = None
        self.keep_alive_task: asyncio.Task | None = None
        self.subscriptions: dict[str, AsyncGenerator] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self.connection_init_received: bool = False
        self.connection_timed_out: bool = False
        self.connection_acknowledged: bool = False

    async def handle(self) -> None:
        if self.connection_init_wait_timeout is not None:
            self.connection_init_timeout_task = asyncio.create_task(
                self.handle_connection_init_timeout()
            )

        try:
            try:
                async for message in self.websocket.iter_json(
                    ignore_parsing_errors=True
                ):
                    await self.handle_message(cast("OperationMessage", message))
            except NonTextMessageReceived:
                await self.websocket.close(
                    code=1002, reason="WebSocket message type must be text"
                )
        except WebSocketDisconnected:
            pass
        finally:
            if self.connection_init_timeout_task:
                self.connection_init_timeout_task.cancel()
                with suppress(asyncio.CancelledError):
                    await self.connection_init_timeout_task

            try:
                if self.keep_alive_task:
                    self.keep_alive_task.cancel()
                    await asyncio.gather(self.keep_alive_task, return_exceptions=True)
            finally:
                await self.cleanup()

    async def handle_message(
        self,
        message: OperationMessage,
    ) -> None:
        # This protocol ignores messages it does not understand (non-JSON
        # ones are already dropped by iter_json), including JSON values that
        # are not objects or have no string type, instead of crashing.
        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            return

        if message["type"] == "connection_init":
            await self.handle_connection_init(message)
        elif message["type"] == "connection_terminate":
            await self.handle_connection_terminate(message)
        elif message["type"] == "start":
            await self.handle_start(message)
        elif message["type"] == "stop":
            await self.handle_stop(message)

    async def handle_connection_init_timeout(self) -> None:
        assert self.connection_init_wait_timeout is not None
        try:
            await asyncio.sleep(self.connection_init_wait_timeout.total_seconds())

            if self.connection_init_received:
                return  # pragma: no cover

            self.connection_timed_out = True
            await self.websocket.close(
                code=4408, reason="Connection initialisation timeout"
            )
        except Exception:  # pragma: no cover
            logger.exception("Failed to close a connection that was not initialised")

    async def handle_connection_init(self, message: ConnectionInitMessage) -> None:
        if self.connection_timed_out:
            # The connection is being closed for not initialising in time.
            return  # pragma: no cover

        if self.connection_init_timeout_task:
            self.connection_init_timeout_task.cancel()

        if self.connection_init_received:
            # A connection is initialised once. A repeated init is ignored, like
            # other unexpected messages on this protocol: handling it would
            # replace ``connection_params`` underneath running operations
            # before ``on_ws_connect`` has checked them, and start another
            # keep-alive task.
            return

        payload = message.get("payload")
        if payload is not None and not isinstance(payload, dict):
            await self.send_message({"type": "connection_error"})
            await self.websocket.close(code=1000, reason="")
            return

        self.connection_init_received = True

        if isinstance(self.context, dict):
            self.context["connection_params"] = payload
        elif hasattr(self.context, "connection_params"):
            self.context.connection_params = payload

        try:
            connection_ack_payload = await self.view.on_ws_connect(self.context)
        except ConnectionRejectionError as e:
            await self.send_message({"type": "connection_error", "payload": e.payload})
            await self.websocket.close(code=1011, reason="")
            return

        if (
            isinstance(connection_ack_payload, UnsetType)
            or connection_ack_payload is None
        ):
            await self.send_message({"type": "connection_ack"})
        else:
            await self.send_message(
                {"type": "connection_ack", "payload": connection_ack_payload}
            )

        self.connection_acknowledged = True

        if self.keep_alive:
            keep_alive_handler = self.handle_keep_alive()
            self.keep_alive_task = asyncio.create_task(keep_alive_handler)

    async def handle_connection_terminate(
        self, message: ConnectionTerminateMessage
    ) -> None:
        await self.websocket.close(code=1000, reason="")

    async def handle_start(self, message: StartMessage) -> None:
        # Validate before the acknowledgement gate, so a malformed start is
        # ignored (as promised for this protocol) instead of closing with 4401.
        operation_id = message.get("id")
        payload = message.get("payload")
        if (
            not isinstance(operation_id, str)
            or not isinstance(payload, dict)
            or not isinstance(payload.get("query"), str)
            # Every field is validated before any state changes below: a
            # malformed start must not cancel an active subscription with the
            # same id or answer with the subscription limit.
            or not isinstance(payload.get("operationName"), (str, type(None)))
            or not isinstance(payload.get("variables"), (dict, type(None)))
        ):
            return

        if not self.connection_acknowledged:
            await self.websocket.close(code=4401, reason="Unauthorized")
            return

        # Clean up existing operation with same ID to prevent task leaks
        if operation_id in self.tasks:
            await self.cleanup_operation(operation_id)

        if (
            self.max_subscriptions_per_connection is not None
            and len(self.tasks) >= self.max_subscriptions_per_connection
        ):
            await self.send_message(
                ErrorMessage(
                    type="error",
                    id=operation_id,
                    payload={"message": "Subscription limit reached"},
                )
            )
            return

        query = payload["query"]
        operation_name = payload.get("operationName")
        variables = payload.get("variables") or {}

        result_handler = self.handle_async_results(
            operation_id, query, operation_name, variables
        )
        self.tasks[operation_id] = asyncio.create_task(result_handler)

    async def handle_stop(self, message: StopMessage) -> None:
        operation_id = message.get("id")
        if not isinstance(operation_id, str):
            return

        await self.cleanup_operation(operation_id)

    async def handle_keep_alive(self) -> None:
        assert self.keep_alive_interval
        while True:
            await self.send_message({"type": "ka"})
            await asyncio.sleep(self.keep_alive_interval)

    async def handle_async_results(
        self,
        operation_id: str,
        query: str,
        operation_name: str | None,
        variables: dict[str, object] | None,
    ) -> None:
        try:
            result_source = await self.schema.subscribe(
                query=query,
                variable_values=variables,
                operation_name=operation_name,
                context_value=self.context,
                root_value=self.root_value,
            )
            self.subscriptions[operation_id] = result_source

            is_first_result = True

            async for result in result_source:
                if is_first_result and isinstance(result, PreExecutionError):
                    assert result.errors

                    await self.send_message(
                        ErrorMessage(
                            type="error",
                            id=operation_id,
                            payload=result.errors[0].formatted,
                        )
                    )
                    return

                await self.send_data_message(result, operation_id)
                is_first_result = False

            await self.send_message(CompleteMessage(type="complete", id=operation_id))

        except asyncio.CancelledError:
            await self.send_message(CompleteMessage(type="complete", id=operation_id))
        finally:
            # The operation is over, whether it completed on its own, failed
            # before execution or was stopped. Release its bookkeeping so that
            # it no longer counts towards ``max_subscriptions_per_connection``
            # and its id can be reused right away.
            self.subscriptions.pop(operation_id, None)
            self.tasks.pop(operation_id, None)

    async def cleanup_operation(self, operation_id: str) -> None:
        result_source = self.subscriptions.pop(operation_id, None)
        if result_source is not None:
            with suppress(RuntimeError):
                await result_source.aclose()

        task = self.tasks.pop(operation_id, None)
        if task is None:
            # Already finished (and released itself), or never existed
            return

        # Ignore the operation's cancellation while letting cancellation of
        # the connection propagate to the message loop.
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def cleanup(self) -> None:
        cancellation: asyncio.CancelledError | None = None

        for operation_id in list(self.tasks):
            try:
                await self.cleanup_operation(operation_id)
            except asyncio.CancelledError as exc:
                # Finish stopping the remaining operations before propagating it.
                cancellation = exc

        if cancellation is not None:
            raise cancellation

    async def send_data_message(
        self, execution_result: ExecutionResult, operation_id: str
    ) -> None:
        data_message: DataMessage = {
            "type": "data",
            "id": operation_id,
            "payload": {"data": execution_result.data},
        }

        if execution_result.errors:
            data_message["payload"]["errors"] = [
                err.formatted for err in execution_result.errors
            ]

        if execution_result.extensions:
            data_message["payload"]["extensions"] = execution_result.extensions

        await self.send_message(data_message)

    async def send_message(self, message: OperationMessage) -> None:
        await self.websocket.send_json(message)


__all__ = ["BaseGraphQLWSHandler"]
