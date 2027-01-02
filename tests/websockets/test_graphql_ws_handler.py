import asyncio
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, Mock

import pytest

import strawberry
from strawberry.subscriptions.protocols.graphql_ws.handlers import BaseGraphQLWSHandler
from strawberry.types.unset import UNSET
from tests.views.schema import Query
from tests.websockets.utils import wait_until


def make_handler(
    websocket: AsyncMock, schema: strawberry.Schema
) -> BaseGraphQLWSHandler:
    return BaseGraphQLWSHandler(
        view=Mock(
            connection_init_wait_timeout=None,
            on_ws_connect=AsyncMock(return_value=UNSET),
        ),
        websocket=websocket,
        context={},
        root_value=None,
        schema=schema,
        keep_alive=False,
        keep_alive_interval=None,
    )


async def test_handled_task_group_error_does_not_end_the_connection():
    async def fail() -> None:
        raise ValueError

    async def on_ws_connect(context: object) -> None:
        # On Python 3.11 and 3.12 a handled TaskGroup error can leave the
        # parent task's cancellation count nonzero.
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(fail())
        except* ValueError:
            pass

    async def iter_json(**kwargs: object) -> AsyncGenerator[object, None]:
        yield {"type": "connection_init"}
        yield {"type": "connection_terminate"}

    websocket = AsyncMock()
    websocket.iter_json = iter_json
    handler = make_handler(websocket, strawberry.Schema(query=Query))
    handler.view.on_ws_connect = on_ws_connect

    await asyncio.create_task(handler.handle())

    websocket.close.assert_awaited_once_with(code=1000, reason="")


@pytest.mark.parametrize("stop_first", [True, False], ids=["stop", "shutdown"])
async def test_connection_cancellation_during_operation_cleanup(stop_first: bool):
    messages: asyncio.Queue[object] = asyncio.Queue()
    finalizing = asyncio.Event()
    active: set[str] = set()

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def value(self, id: str) -> AsyncGenerator[str, None]:
            active.add(id)
            try:
                yield id
                await asyncio.Event().wait()
            finally:
                try:
                    if id == "a":
                        finalizing.set()
                        await asyncio.Event().wait()
                finally:
                    active.remove(id)

    async def iter_json(**kwargs: object) -> AsyncGenerator[object, None]:
        while (message := await messages.get()) is not None:
            yield message

    websocket = AsyncMock()
    websocket.iter_json = iter_json
    handler = make_handler(
        websocket, strawberry.Schema(query=Query, subscription=Subscription)
    )
    messages.put_nowait({"type": "connection_init"})
    for id in ("a", "b"):
        query = f'subscription {{ value(id: "{id}") }}'
        messages.put_nowait({"type": "start", "id": id, "payload": {"query": query}})

    connection = asyncio.create_task(handler.handle())
    try:
        async with asyncio.timeout(5):
            await wait_until(lambda: active == {"a", "b"})
            if stop_first:
                messages.put_nowait({"type": "stop", "id": "a"})
            else:
                messages.put_nowait(None)  # End the message stream to trigger shutdown
            await finalizing.wait()

        # Quart cancels the handler when the client disconnects
        connection.cancel()
        done, _ = await asyncio.wait({connection}, timeout=1)
        assert done
        assert connection.cancelled()
        assert not active
    finally:
        connection.cancel()
        await asyncio.wait({connection}, timeout=1)


async def test_connection_cancellation_while_the_keep_alive_stops():
    started = asyncio.Event()
    keep_alive_stopping = asyncio.Event()
    stopped = False

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def value(self) -> AsyncGenerator[str, None]:
            nonlocal stopped

            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped = True
            yield "value"

    async def iter_json(**kwargs: object) -> AsyncGenerator[object, None]:
        yield {"type": "connection_init"}
        query = "subscription { value }"
        yield {"type": "start", "id": "a", "payload": {"query": query}}
        await started.wait()

    async def send_json(message: dict[str, object]) -> None:
        if message["type"] == "ka":
            try:
                await asyncio.Event().wait()
            finally:
                keep_alive_stopping.set()
                await asyncio.Event().wait()

    websocket = AsyncMock()
    websocket.iter_json = iter_json
    websocket.send_json = send_json
    handler = make_handler(
        websocket, strawberry.Schema(query=Query, subscription=Subscription)
    )
    handler.keep_alive = True
    handler.keep_alive_interval = 10

    connection = asyncio.create_task(handler.handle())
    async with asyncio.timeout(5):
        await keep_alive_stopping.wait()
        connection.cancel()
        await asyncio.wait({connection})

    assert connection.cancelled()
    assert stopped
