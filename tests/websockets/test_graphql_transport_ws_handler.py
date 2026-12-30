import asyncio
from collections.abc import AsyncGenerator
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest

import strawberry
from strawberry.subscriptions.protocols.graphql_transport_ws import handlers
from strawberry.subscriptions.protocols.graphql_transport_ws.handlers import (
    BaseGraphQLTransportWSHandler,
)
from strawberry.subscriptions.protocols.graphql_transport_ws.types import (
    SubscribeMessage,
)
from tests.views.schema import Query


def make_handler(
    subscription: type | None, limit: int
) -> BaseGraphQLTransportWSHandler:
    handler = BaseGraphQLTransportWSHandler(
        view=Mock(),
        websocket=AsyncMock(),
        context={},
        root_value=None,
        schema=strawberry.Schema(query=Query, subscription=subscription),
        connection_init_wait_timeout=timedelta(seconds=5),
        max_subscriptions_per_connection=limit,
    )
    handler.connection_acknowledged = True
    return handler


def subscribe(id: str) -> SubscribeMessage:
    return {
        "type": "subscribe",
        "id": id,
        "payload": {"query": "subscription { value }"},
    }


async def test_late_completion_preserves_reused_id():
    started = asyncio.Event()
    cleaning = asyncio.Event()
    release = asyncio.Event()
    stopped = asyncio.Event()

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def value(self) -> AsyncGenerator[int, None]:
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                if cleaning.is_set():
                    stopped.set()
                    raise
                cleaning.set()
                await release.wait()
                yield 1

    handler = make_handler(Subscription, limit=2)
    async with asyncio.timeout(5):
        await handler.handle_message(subscribe("a"))
        await started.wait()
        old = handler.operations["a"].task
        assert old is not None
        await handler.handle_message({"type": "complete", "id": "a"})
        await cleaning.wait()
        started.clear()
        await handler.handle_message(subscribe("a"))
        await started.wait()
        replacement = handler.operations["a"]
        try:
            release.set()
            await old
            assert handler.operations["a"] is replacement
            handler.websocket.send_json.assert_not_awaited()

            await handler.handle_message(subscribe("b"))
            await handler.handle_message(subscribe("c"))
            handler.websocket.send_json.assert_awaited_once_with(
                {
                    "type": "error",
                    "id": "c",
                    "payload": [{"message": "Subscription limit reached"}],
                }
            )
        finally:
            await handler.shutdown()
        assert stopped.is_set()
        assert replacement.task.done()


@pytest.mark.parametrize("cancel_handler", [False, True])
async def test_disconnect_waits_for_client_initiated_cleanup(cancel_handler: bool):
    started = asyncio.Event()
    cleaning = asyncio.Event()
    disconnected = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def value(self) -> AsyncGenerator[int, None]:
            started.set()
            try:
                await asyncio.Event().wait()
                yield 1
            finally:
                cleaning.set()
                await release.wait()
                finished.set()

    async def incoming():
        yield {"type": "connection_init"}
        yield subscribe("a")
        await started.wait()
        yield {"type": "complete", "id": "a"}
        await cleaning.wait()
        yield subscribe("b")
        disconnected.set()

    handler = make_handler(Subscription, limit=1)
    handler.connection_acknowledged = False
    handler.view.on_ws_connect = AsyncMock(return_value=strawberry.UNSET)
    handler.websocket.iter_json = incoming
    async with asyncio.timeout(5):
        connection = asyncio.create_task(handler.handle())
        # The message loop has ended and shutdown is waiting for the resolver.
        await disconnected.wait()
        assert not connection.done()
        if cancel_handler:
            connection.cancel()
            await asyncio.sleep(0)
            assert not connection.done()
        release.set()
        await connection
        assert finished.is_set()
        handler.websocket.send_json.assert_awaited_with(
            {
                "type": "error",
                "id": "b",
                "payload": [{"message": "Subscription limit reached"}],
            }
        )


@pytest.mark.parametrize("cancel_before_shutdown", [False, True])
@pytest.mark.parametrize("ignore_cancellation", [False, True])
async def test_forced_shutdown_bounds_blocked_cleanup(
    cancel_before_shutdown: bool,
    ignore_cancellation: bool,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(handlers, "_FORCED_SHUTDOWN_TIMEOUT", 0.05)
    started = asyncio.Event()
    cleaning = asyncio.Event()
    interrupted = asyncio.Event()
    release = asyncio.Event()

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def value(self) -> AsyncGenerator[int, None]:
            started.set()
            try:
                await asyncio.Event().wait()
                yield 1
            finally:
                cleaning.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    interrupted.set()
                    if not ignore_cancellation:
                        raise
                    await release.wait()

    handler = make_handler(Subscription, limit=1)

    async def incoming():
        yield subscribe("a")
        await started.wait()
        if cancel_before_shutdown:
            await asyncio.Event().wait()

    handler.websocket.iter_json = incoming
    async with asyncio.timeout(5):
        shutdown = asyncio.create_task(handler.handle())
        await started.wait()
        (operation,) = handler.operation_tasks
        try:
            if cancel_before_shutdown:
                shutdown.cancel()
            await cleaning.wait()
            if not cancel_before_shutdown:
                # Normal shutdown has no deadline, even for slow cleanup.
                done, _ = await asyncio.wait({shutdown}, timeout=0.15)
                assert not done
                assert not interrupted.is_set()
                shutdown.cancel()
            done, _ = await asyncio.wait({shutdown}, timeout=1)
            assert done == {shutdown}
            assert shutdown.cancelled() is cancel_before_shutdown
            if not shutdown.cancelled():
                shutdown.result()
            assert interrupted.is_set()
            assert operation.done() is not ignore_cancellation
            assert (
                "still running after forced shutdown" in caplog.text
            ) is ignore_cancellation
        finally:
            release.set()
            await asyncio.gather(shutdown, operation, return_exceptions=True)


@pytest.mark.parametrize("finish_during_grace", [True, False])
async def test_final_send_holds_slot_until_done(finish_during_grace: bool):
    sending = asyncio.Event()
    release = asyncio.Event()
    stopped = asyncio.Event()

    async def send(message):
        if message["type"] == "complete":
            sending.set()
            try:
                await release.wait()
            finally:
                stopped.set()

    handler = make_handler(None, limit=1)
    handler.websocket.send_json.side_effect = send
    async with asyncio.timeout(5):
        await handler.handle_message(
            {"type": "subscribe", "id": "a", "payload": {"query": "{ __typename }"}}
        )
        await sending.wait()
        if finish_during_grace:
            asyncio.get_running_loop().call_soon(release.set)
        await handler.handle_message(
            {"type": "subscribe", "id": "b", "payload": {"query": "{ __typename }"}}
        )
        if finish_during_grace:
            assert stopped.is_set()
            assert "b" in handler.operations
        else:
            handler.websocket.send_json.assert_awaited_with(
                {
                    "type": "error",
                    "id": "b",
                    "payload": [{"message": "Subscription limit reached"}],
                }
            )
        await handler.shutdown()
        assert stopped.is_set()
