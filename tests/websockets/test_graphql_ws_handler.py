import asyncio
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, Mock

import strawberry
from strawberry.subscriptions.protocols.graphql_ws.handlers import BaseGraphQLWSHandler
from strawberry.types.unset import UNSET
from tests.views.schema import Query
from tests.websockets.utils import wait_until


async def test_cancelling_the_connection_while_stopping_an_operation_ends_it():
    messages: asyncio.Queue[object] = asyncio.Queue()
    finalizing = asyncio.Event()
    release_finalizer = asyncio.Event()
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
                if id == "a":
                    finalizing.set()
                    await release_finalizer.wait()
                active.remove(id)

    async def iter_json(**kwargs: object) -> AsyncGenerator[object, None]:
        while True:
            yield await messages.get()

    websocket = AsyncMock()
    websocket.iter_json = iter_json
    handler = BaseGraphQLWSHandler(
        view=Mock(
            connection_init_wait_timeout=None,
            on_ws_connect=AsyncMock(return_value=UNSET),
        ),
        websocket=websocket,
        context={},
        root_value=None,
        schema=strawberry.Schema(query=Query, subscription=Subscription),
        keep_alive=False,
        keep_alive_interval=None,
    )
    messages.put_nowait({"type": "connection_init"})
    for id in ("a", "b"):
        query = f'subscription {{ value(id: "{id}") }}'
        messages.put_nowait({"type": "start", "id": id, "payload": {"query": query}})

    connection = asyncio.create_task(handler.handle())
    try:
        async with asyncio.timeout(5):
            await wait_until(lambda: active == {"a", "b"})
            messages.put_nowait({"type": "stop", "id": "a"})
            await finalizing.wait()

        # Quart cancels the handler when the client disconnects
        connection.cancel()
        done, _ = await asyncio.wait({connection}, timeout=0.05)
        assert not done, "didn't wait for the finalizer"

        release_finalizer.set()
        done, _ = await asyncio.wait({connection}, timeout=1)
        assert done
        assert not active
    finally:
        connection.cancel()
        await asyncio.wait({connection}, timeout=1)
