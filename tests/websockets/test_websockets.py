import asyncio
import math
import sys
import threading
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock

import pytest

import strawberry
from strawberry.http.async_base_view import AsyncBaseHTTPView
from strawberry.subscriptions import GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL
from strawberry.subscriptions.protocols.graphql_transport_ws.types import (
    ConnectionAckMessage,
)
from tests.http.clients.base import HttpClient
from tests.views.schema import Query, schema


@pytest.fixture(
    params=["integer", "nesting", "custom-value-error", "custom-recursion-error"]
)
def undecodable_message(request, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "integer":
        limit = sys.get_int_max_str_digits()
        if limit == 0 or limit > 10_000:
            pytest.skip("Integer digit limit disabled or too high for a bounded test")
        return '{"ignored":' + "1" * (limit + 1) + "}"
    if request.param == "nesting":
        depth = sys.getrecursionlimit() + 100
        if depth > 10_000:
            pytest.skip("Recursion limit too high for a bounded test")
        return "[" * depth + "0" + "]" * depth

    error = ValueError if request.param == "custom-value-error" else RecursionError
    original_decode_json = AsyncBaseHTTPView.decode_json

    def decode_json(self: AsyncBaseHTTPView, data: str | bytes) -> object:
        if data == "custom decoder rejection":
            raise error("Cannot decode this frame")
        return original_decode_json(self, data)

    monkeypatch.setattr(AsyncBaseHTTPView, "decode_json", decode_json)
    return "custom decoder rejection"


@pytest.mark.parametrize(
    "protocol", [GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL]
)
@pytest.mark.parametrize("initialized", [False, True])
async def test_decoder_failures_follow_the_protocol(
    http_client_class: type[HttpClient],
    undecodable_message: str,
    protocol: str,
    initialized: bool,
):
    stopped = [threading.Event(), threading.Event()]

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def value(self, index: int) -> AsyncGenerator[int, None]:
            try:
                yield index
                if index < 2:
                    await asyncio.Event().wait()
            finally:
                if index < 2:
                    stopped[index].set()

    test_client = http_client_class(
        strawberry.Schema(query=Query, subscription=Subscription)
    )
    legacy = protocol == GRAPHQL_WS_PROTOCOL
    start_type = "start" if legacy else "subscribe"

    async with test_client.ws_connect("/graphql", protocols=[protocol]) as ws:
        if initialized:
            await ws.send_json({"type": "connection_init"})
            assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}
            for index in range(2):
                await ws.send_json(
                    {
                        "type": start_type,
                        "id": str(index),
                        "payload": {
                            "query": f"subscription {{ value(index: {index}) }}"
                        },
                    }
                )
                message = await ws.receive_json(timeout=2)
                assert message["payload"]["data"] == {"value": index}

        await ws.send_text(undecodable_message)

        if not legacy:
            await ws.receive(timeout=2)
            assert ws.closed
            assert ws.close_code == 4400
            assert ws.close_reason == "WebSocket message must be valid JSON"
        else:
            if not initialized:
                await ws.send_json({"type": "connection_init"})
                assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}

            # A valid operation is also a barrier: the malformed frame was ignored.
            await ws.send_json(
                {
                    "type": "start",
                    "id": "control",
                    "payload": {"query": "subscription { value(index: 2) }"},
                }
            )
            message = await ws.receive_json(timeout=2)
            assert message["id"] == "control"
            assert message["payload"]["data"] == {"value": 2}
            assert await ws.receive_json(timeout=2) == {
                "type": "complete",
                "id": "control",
            }
            assert not any(event.is_set() for event in stopped)

            if initialized:
                for index in range(2):
                    await ws.send_json({"type": "stop", "id": str(index)})
                    assert await ws.receive_json(timeout=2) == {
                        "type": "complete",
                        "id": str(index),
                    }

        if initialized:
            for event in stopped:
                assert await asyncio.to_thread(event.wait, 5)


@pytest.mark.asgi
@pytest.mark.parametrize(
    "protocol", [GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL]
)
@pytest.mark.parametrize(
    "error_type", [KeyError, TypeError, RuntimeError, asyncio.CancelledError]
)
@pytest.mark.parametrize("source", ["decoder", "connection-hook"])
async def test_application_errors_are_not_malformed_messages(
    protocol: str, error_type: type[BaseException], source: str
):
    from asgiref.testing import ApplicationCommunicator

    from strawberry.asgi import GraphQL

    class FailingView(GraphQL):
        def decode_json(self, data: str | bytes) -> object:
            if source == "decoder":
                raise error_type("Application error")
            return super().decode_json(data)

        async def on_ws_connect(self, context: object) -> None:
            raise error_type("Application error")

    communicator = ApplicationCommunicator(
        FailingView(schema),
        {
            "type": "websocket",
            "path": "/graphql",
            "headers": [],
            "subprotocols": [protocol],
        },
    )
    try:
        await communicator.send_input({"type": "websocket.connect"})
        assert (await communicator.receive_output(timeout=2))[
            "type"
        ] == "websocket.accept"
        await communicator.send_input(
            {"type": "websocket.receive", "text": '{"type":"connection_init"}'}
        )
        done, _ = await asyncio.wait({communicator.future}, timeout=2)
        assert done
        with pytest.raises(error_type, match="Application error"):
            communicator.future.result()
        assert communicator.output_queue.empty()
    finally:
        # The expected application exception was already retrieved above.
        communicator.stop(exceptions=False)


@pytest.mark.parametrize(
    "protocol", [GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL]
)
@pytest.mark.parametrize("initialized", [False, True])
async def test_unknown_and_completed_operation_ids_are_ignored(
    http_client: HttpClient, protocol: str, initialized: bool
):
    legacy = protocol == GRAPHQL_WS_PROTOCOL
    stop_type = "stop" if legacy else "complete"
    async with http_client.ws_connect("/graphql", protocols=[protocol]) as ws:
        if initialized:
            await ws.send_json({"type": "connection_init"})
            assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}

        await ws.send_json({"type": stop_type, "id": "unknown"})
        if not initialized:
            await ws.send_json({"type": "connection_init"})
            assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}

        for variables in (None, {}):
            # Unknown or already completed IDs are harmless; an ID can be reused.
            await ws.send_json({"type": stop_type, "id": ""})
            await ws.send_json(
                {
                    "type": "start" if legacy else "subscribe",
                    "id": "",
                    "payload": {
                        "query": 'subscription { echo(message: "control") }',
                        "variables": variables,
                        "operationName": None,
                        "extensions": None,
                    },
                }
            )
            message = await ws.receive_json(timeout=2)
            assert message["id"] == ""
            assert message["payload"]["data"] == {"echo": "control"}
            assert await ws.receive_json(timeout=2) == {"type": "complete", "id": ""}


@pytest.mark.quart
async def test_quart_disconnect_shields_cleanup_with_a_timeout():
    quart = pytest.importorskip("tests.http.clients.quart")
    anyio = pytest.importorskip("anyio")
    cleanup_finished = False

    async def app(scope, receive, send):
        nonlocal cleanup_finished

        await receive()  # connect
        assert anyio.current_effective_deadline() == math.inf

        before = anyio.current_time()
        await receive()  # disconnect
        deadline = anyio.current_effective_deadline()
        assert before + 30 <= deadline <= anyio.current_time() + 30

        # Starlette cancels the app immediately after sending the disconnect.
        client.cancel()
        await anyio.sleep(0)
        cleanup_finished = True

    receive = AsyncMock(
        side_effect=[{"type": "websocket.connect"}, {"type": "websocket.disconnect"}]
    )
    with anyio.CancelScope() as client:
        await quart.QuartAsgiAppAdapter(app)(
            {"type": "websocket"}, receive, AsyncMock()
        )

    assert cleanup_finished


async def test_turning_off_graphql_ws(http_client_class: type[HttpClient]):
    http_client = http_client_class(
        schema, subscription_protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    )

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4406
        assert ws.close_reason == "Subprotocol not acceptable"


async def test_turning_off_graphql_transport_ws(http_client_class: type[HttpClient]):
    http_client = http_client_class(
        schema, subscription_protocols=[GRAPHQL_WS_PROTOCOL]
    )

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4406
        assert ws.close_reason == "Subprotocol not acceptable"


async def test_turning_off_all_subprotocols(http_client_class: type[HttpClient]):
    http_client = http_client_class(schema, subscription_protocols=[])

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4406
        assert ws.close_reason == "Subprotocol not acceptable"

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4406
        assert ws.close_reason == "Subprotocol not acceptable"


async def test_generally_unsupported_subprotocols_are_rejected(http_client: HttpClient):
    async with http_client.ws_connect(
        "/graphql", protocols=["imaginary-protocol"]
    ) as ws:
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4406
        assert ws.close_reason == "Subprotocol not acceptable"


async def test_clients_can_prefer_subprotocols(http_client_class: type[HttpClient]):
    http_client = http_client_class(
        schema,
        subscription_protocols=[GRAPHQL_WS_PROTOCOL, GRAPHQL_TRANSPORT_WS_PROTOCOL],
    )

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL]
    ) as ws:
        assert ws.accepted_subprotocol == GRAPHQL_TRANSPORT_WS_PROTOCOL
        await ws.close()
        assert ws.closed

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL, GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        assert ws.accepted_subprotocol == GRAPHQL_WS_PROTOCOL
        await ws.close()
        assert ws.closed


async def test_handlers_use_the_views_encode_json_method(
    http_client: HttpClient, mocker
):
    spy = mocker.spy(AsyncBaseHTTPView, "encode_json")

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.send_json({"type": "connection_init"})
        connection_ack_message: ConnectionAckMessage = await ws.receive_json()
        assert connection_ack_message == {"type": "connection_ack"}

        await ws.close()
        assert ws.closed

    assert spy.call_count == 1


async def test_handlers_use_the_views_decode_json_method(
    http_client: HttpClient, mocker
):
    spy = mocker.spy(AsyncBaseHTTPView, "decode_json")

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.send_message({"type": "connection_init"})

        connection_ack_message: ConnectionAckMessage = await ws.receive_json()
        assert connection_ack_message == {"type": "connection_ack"}

        await ws.close()
        assert ws.closed

    assert spy.call_count == 1
