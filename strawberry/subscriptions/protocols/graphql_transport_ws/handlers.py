from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    cast,
)

from graphql import GraphQLError, GraphQLSyntaxError

from strawberry.exceptions import ConnectionRejectionError
from strawberry.http.exceptions import (
    NonJsonMessageReceived,
    NonTextMessageReceived,
    WebSocketDisconnected,
)
from strawberry.http.typevars import Context, RootValue
from strawberry.schema.exceptions import CannotGetOperationTypeError
from strawberry.subscriptions.protocols.graphql_transport_ws.types import (
    CompleteMessage,
    ConnectionInitMessage,
    Message,
    NextMessagePayload,
    PingMessage,
    PongMessage,
    SubscribeMessage,
)
from strawberry.types.execution import ExecutionResult, PreExecutionError
from strawberry.types.unset import UnsetType
from strawberry.utils.aio import aclosing

if TYPE_CHECKING:
    from datetime import timedelta

    from strawberry.http.async_base_view import AsyncBaseHTTPView, AsyncWebSocketAdapter
    from strawberry.schema import BaseSchema
    from strawberry.schema.schema import StreamResult


class _OperationStreamClosed(Exception):
    """Raised when an operation closes the websocket instead of completing."""


_OPERATION_CLEANUP_GRACE_PERIOD = 0.2
_FORCED_SHUTDOWN_TIMEOUT = 1.0


class BaseGraphQLTransportWSHandler(Generic[Context, RootValue]):
    task_logger: logging.Logger = logging.getLogger("strawberry.ws.task")

    def __init__(  # noqa: PLR0917
        self,
        view: AsyncBaseHTTPView[Any, Any, Any, Any, Any, Context, RootValue],
        websocket: AsyncWebSocketAdapter,
        context: Context,
        root_value: RootValue | None,
        schema: BaseSchema,
        connection_init_wait_timeout: timedelta,
        max_subscriptions_per_connection: int | None = None,
    ) -> None:
        self.view = view
        self.websocket = websocket
        self.context = context
        self.root_value = root_value
        self.schema = schema
        self.connection_init_wait_timeout = connection_init_wait_timeout
        self.max_subscriptions_per_connection = max_subscriptions_per_connection
        self.connection_init_timeout_task: asyncio.Task | None = None
        self.connection_init_received = False
        self.connection_acknowledged = False
        self.connection_timed_out = False
        self.operations: dict[str, Operation[Context, RootValue]] = {}
        # IDs can be reused while a task is cleaning up or sending its last frame.
        self.operation_tasks: set[asyncio.Task[None]] = set()

    async def handle(self) -> None:
        self.on_request_accepted()

        try:
            try:
                async for message in self.websocket.iter_json():
                    await self.handle_message(cast("Message", message))
            except NonTextMessageReceived:
                await self.handle_invalid_message("WebSocket message type must be text")
            except NonJsonMessageReceived:
                await self.handle_invalid_message(
                    "WebSocket message must be valid JSON"
                )
        except WebSocketDisconnected:
            pass
        finally:
            await self.shutdown()

    async def shutdown(self) -> None:
        tasks = set(self.operation_tasks)
        if self.connection_init_timeout_task:
            tasks.add(self.connection_init_timeout_task)

        for operation_id in list(self.operations):
            await self.cleanup_operation(operation_id)
        # Cancel outstanding final sends, but don't interrupt cleanup started
        # by a client complete with a second cancellation.
        for task in tasks:
            if not task.cancelling():
                task.cancel()
        if not tasks:
            return

        # The server can cancel handle() before or during shutdown. A normal
        # disconnect waits indefinitely; wait() keeps cancellation out of the
        # resolver's finally block until its grace period expires.
        current = asyncio.current_task()
        if current is None or not current.cancelling():
            with suppress(asyncio.CancelledError):
                await asyncio.wait(tasks)
                return

        pending = await self._wait_for_cleanup(tasks)
        if pending:
            for task in pending:
                task.cancel()
            pending = await self._wait_for_cleanup(pending)
            if pending:
                self.task_logger.warning(
                    "%d WebSocket task(s) still running after forced shutdown",
                    len(pending),
                )

    @staticmethod
    async def _wait_for_cleanup(
        tasks: set[asyncio.Task[None]],
    ) -> set[asyncio.Task[None]]:
        # Repeated cancellation must not restart the timeout.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _FORCED_SHUTDOWN_TIMEOUT
        while (remaining := deadline - loop.time()) > 0:
            with suppress(asyncio.CancelledError):
                _, pending = await asyncio.wait(tasks, timeout=remaining)
                return pending
        return {task for task in tasks if not task.done()}

    def on_request_accepted(self) -> None:
        # handle_request should call this once it has sent the
        # websocket.accept() response to start the timeout.
        assert not self.connection_init_timeout_task
        self.connection_init_timeout_task = asyncio.create_task(
            self.handle_connection_init_timeout()
        )
        self.connection_init_timeout_task.add_done_callback(self._task_done)

    async def handle_connection_init_timeout(self) -> None:
        try:
            delay = self.connection_init_wait_timeout.total_seconds()
            await asyncio.sleep(delay=delay)

            if self.connection_init_received:
                return  # pragma: no cover

            self.connection_timed_out = True
            reason = "Connection initialisation timeout"
            await self.websocket.close(code=4408, reason=reason)
        except Exception as error:  # noqa: BLE001
            await self.handle_task_exception(error)  # pragma: no cover

    def _task_done(self, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        # Retrieve exception to prevent "Task exception was never retrieved" warning.
        # Exceptions are already logged by handle_task_exception in the coroutines.
        task.exception()

    async def handle_task_exception(self, error: Exception) -> None:  # pragma: no cover
        self.task_logger.exception("Exception in worker task", exc_info=error)  # noqa: LOG004

    async def handle_message(self, message: Message) -> None:
        # A client can send any JSON value: a list, a string or an object
        # with wrongly typed fields. The protocol closes on invalid
        # messages (4400) instead of crashing the handler with a TypeError.
        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            await self.handle_invalid_message("Failed to parse message")
            return

        if message["type"] in {"ping", "pong"}:
            payload = message.get("payload")
            if payload is not None and not isinstance(payload, dict):
                await self.handle_invalid_message("Failed to parse message")
                return

        if message["type"] == "connection_init":
            await self.handle_connection_init(message)

        elif message["type"] == "ping":
            await self.handle_ping(message)

        elif message["type"] == "pong":
            await self.handle_pong(message)

        elif message["type"] == "subscribe":
            await self.handle_subscribe(message)

        elif message["type"] == "complete":
            await self.handle_complete(message)

        else:
            error_message = f"Unknown message type: {message['type']}"
            await self.handle_invalid_message(error_message)

    async def handle_connection_init(self, message: ConnectionInitMessage) -> None:
        if self.connection_timed_out:
            # No way to reliably exercise this case during testing
            return  # pragma: no cover

        if self.connection_init_timeout_task:
            self.connection_init_timeout_task.cancel()

        payload = message.get("payload")
        if payload is None:
            payload = {}

        if not isinstance(payload, dict):
            await self.handle_invalid_message("Invalid connection init payload")
            return

        if self.connection_init_received:
            reason = "Too many initialisation requests"
            await self.websocket.close(code=4429, reason=reason)
            return

        self.connection_init_received = True

        if isinstance(self.context, dict):
            self.context["connection_params"] = payload
        elif hasattr(self.context, "connection_params"):
            self.context.connection_params = payload

        try:
            connection_ack_payload = await self.view.on_ws_connect(self.context)
        except ConnectionRejectionError:
            await self.websocket.close(code=4403, reason="Forbidden")
            return

        if isinstance(connection_ack_payload, UnsetType):
            await self.send_message({"type": "connection_ack"})
        else:
            await self.send_message(
                {"type": "connection_ack", "payload": connection_ack_payload}
            )

        self.connection_acknowledged = True

    async def handle_ping(self, message: PingMessage) -> None:
        await self.send_message({"type": "pong"})

    async def handle_pong(self, message: PongMessage) -> None:
        pass

    async def handle_subscribe(self, message: SubscribeMessage) -> None:
        operation_id = message.get("id")
        payload = message.get("payload")
        if (
            not isinstance(operation_id, str)
            or not isinstance(payload, dict)
            or not isinstance(payload.get("query"), str)
            or not isinstance(payload.get("extensions"), (dict, type(None)))
        ):
            await self.handle_invalid_message("Failed to parse message")
            return

        variables = payload.get("variables")
        if variables is None:
            variables = {}
        elif not isinstance(variables, dict):
            await self.handle_invalid_message("Failed to parse message")
            return

        operation_name = payload.get("operationName")
        if operation_name is not None and not isinstance(operation_name, str):
            await self.handle_invalid_message("Failed to parse message")
            return

        if not self.connection_acknowledged:
            await self.websocket.close(code=4401, reason="Unauthorized")
            return

        if operation_id in self.operations:
            reason = f"Subscriber for {operation_id} already exists"
            await self.websocket.close(code=4409, reason=reason)
            return

        # NOTE: this applies to all in-flight operations (queries and mutations
        # executed over WebSocket included), not only subscriptions.
        if await self._is_operation_limit_reached():
            error = GraphQLError("Subscription limit reached")
            await self.send_message(
                {
                    "id": operation_id,
                    "type": "error",
                    "payload": [error.formatted],
                }
            )
            return

        operation = Operation(
            self,
            operation_id,
            payload["query"],
            variables,
            operation_name,
        )

        self.operations[operation.id] = operation
        operation.task = asyncio.create_task(self.run_operation(operation))
        self.operation_tasks.add(operation.task)
        operation.task.add_done_callback(self.operation_tasks.discard)
        operation.task.add_done_callback(self._task_done)

    async def _is_operation_limit_reached(self) -> bool:
        limit = self.max_subscriptions_per_connection
        if limit is None or len(self.operation_tasks) < limit:
            return False

        # Done callbacks may not have run yet. Only wait for tasks whose IDs
        # were released, so a queued complete can still stop an active operation.
        running = {task for task in self.operation_tasks if not task.done()}
        if len(running) < limit:
            return False
        finishing = running - {op.task for op in self.operations.values()}
        if not finishing:
            return True

        await asyncio.wait(
            finishing,
            timeout=_OPERATION_CLEANUP_GRACE_PERIOD,
            return_when=asyncio.FIRST_COMPLETED,
        )
        return sum(not task.done() for task in running) >= limit

    async def run_operation(self, operation: Operation[Context, RootValue]) -> None:
        """The operation task's top level method. Cleans-up and de-registers the operation once it is done."""
        try:
            result_source = await self.schema.stream(
                operation.query,
                variable_values=operation.variables,
                context_value=self.context,
                root_value=self.root_value,
                operation_name=operation.operation_name,
            )

            async with aclosing(result_source):
                await self._send_result_stream(operation, result_source)

            await operation.send_operation_message(
                CompleteMessage(id=operation.id, type="complete")
            )

        except _OperationStreamClosed:
            return
        except Exception as error:  # pragma: no cover
            await self.handle_task_exception(error)

            with suppress(Exception):
                await operation.send_operation_message(
                    {"id": operation.id, "type": "complete"}
                )

            raise

    async def _send_result_stream(
        self,
        operation: Operation[Context, RootValue],
        result_source: StreamResult,
    ) -> None:
        is_first_result = True

        async for result in result_source:
            if operation.completed:
                return
            if is_first_result and isinstance(result, PreExecutionError):
                await self._handle_pre_execution_error(operation, result)
                return

            if not isinstance(result, ExecutionResult):
                await self._reject_incremental_delivery(operation)
                return

            await operation.send_next(result)
            is_first_result = False

    async def _handle_pre_execution_error(
        self,
        operation: Operation[Context, RootValue],
        result: PreExecutionError,
    ) -> None:
        assert result.errors
        if close_reason := self._get_pre_execution_close_reason(result.errors[0]):
            await self.websocket.close(code=4400, reason=close_reason)
            if self.operations.get(operation.id) is operation:
                self.forget_id(operation.id)
            raise _OperationStreamClosed

        await operation.send_initial_errors(result.errors)

    async def _reject_incremental_delivery(
        self, operation: Operation[Context, RootValue]
    ) -> None:
        # Incremental delivery (``@defer``/``@stream``) yields raw graphql-core
        # frames that the graphql-transport-ws ``next`` message has no wire
        # representation for. Reject the operation rather than send a malformed
        # or partial payload.
        await operation.send_initial_errors(
            [
                GraphQLError(
                    "Incremental delivery is not supported over graphql-transport-ws"
                )
            ]
        )

    def forget_id(self, id: str) -> None:
        # de-register the operation id making it immediately available
        # for reuse
        del self.operations[id]

    async def handle_complete(self, message: CompleteMessage) -> None:
        operation_id = message.get("id")
        if not isinstance(operation_id, str):
            await self.handle_invalid_message("Failed to parse message")
            return

        await self.cleanup_operation(operation_id=operation_id)

    async def handle_invalid_message(self, error_message: str) -> None:
        await self.websocket.close(code=4400, reason=error_message)
        raise WebSocketDisconnected

    @staticmethod
    def _get_pre_execution_close_reason(error: GraphQLError) -> str | None:
        if isinstance(error, GraphQLSyntaxError):
            return error.message

        if isinstance(error.original_error, CannotGetOperationTypeError):
            return error.original_error.as_http_error_reason()

        return None

    async def send_message(self, message: Message) -> None:
        await self.websocket.send_json(message)

    async def cleanup_operation(self, operation_id: str) -> None:
        if operation_id not in self.operations:
            return
        operation = self.operations.pop(operation_id)
        assert operation.task
        # A resolver can suppress cancellation and produce another result.
        operation.completed = True
        operation.task.cancel()
        # do not await the task here, lest we block the main
        # websocket handler Task.


class Operation(Generic[Context, RootValue]):
    """A class encapsulating a single operation with its id. Helps enforce protocol state transition."""

    __slots__ = [
        "completed",
        "handler",
        "id",
        "operation_name",
        "query",
        "task",
        "variables",
    ]

    def __init__(
        self,
        handler: BaseGraphQLTransportWSHandler[Context, RootValue],
        id: str,
        query: str,
        variables: dict[str, object] | None,
        operation_name: str | None,
    ) -> None:
        self.handler = handler
        self.id = id
        self.query = query
        self.variables = variables
        self.operation_name = operation_name
        self.completed = False
        self.task: asyncio.Task | None = None

    async def send_operation_message(self, message: Message) -> None:
        if self.completed:
            return
        if message["type"] == "complete" or message["type"] == "error":
            self.completed = True
            # de-register the operation _before_ sending the final message
            self.handler.forget_id(self.id)
        await self.handler.send_message(message)

    async def send_initial_errors(self, errors: list[GraphQLError]) -> None:
        # Initial errors see https://github.com/enisdenjo/graphql-ws/blob/master/PROTOCOL.md#error
        # "This can occur before execution starts,
        # usually due to validation errors, or during the execution of the request"
        await self.send_operation_message(
            {
                "id": self.id,
                "type": "error",
                "payload": [err.formatted for err in errors],
            }
        )

    async def send_next(self, execution_result: ExecutionResult) -> None:
        next_payload: NextMessagePayload = {"data": execution_result.data}

        if execution_result.errors:
            next_payload["errors"] = [err.formatted for err in execution_result.errors]

        if execution_result.extensions:
            next_payload["extensions"] = execution_result.extensions

        await self.send_operation_message(
            {"id": self.id, "type": "next", "payload": next_payload}
        )


__all__ = ["BaseGraphQLTransportWSHandler", "Operation"]
