from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock, patch

import pytest
import pytest_asyncio
from graphql import parse
from pytest_mock import MockerFixture

import strawberry
from strawberry.extensions import ParserCache
from strawberry.extensions import parser_cache as parser_cache_module
from strawberry.http.async_base_view import AsyncBaseHTTPView
from strawberry.subscriptions import GRAPHQL_TRANSPORT_WS_PROTOCOL
from strawberry.subscriptions.protocols.graphql_transport_ws import (
    handlers as transport_handlers,
)
from strawberry.subscriptions.protocols.graphql_transport_ws.types import (
    CompleteMessage,
    ConnectionAckMessage,
    ConnectionInitMessage,
    ErrorMessage,
    NextMessage,
    PingMessage,
    PongMessage,
    SubscribeMessage,
)
from tests.http.clients.base import DebuggableGraphQLTransportWSHandler
from tests.views.schema import MyExtension, Query, Schema, Subscription, schema
from tests.websockets.utils import wait_until

if TYPE_CHECKING:
    from tests.http.clients.base import HttpClient, WebSocketClient


@pytest_asyncio.fixture
async def ws_raw(http_client: HttpClient) -> AsyncGenerator[WebSocketClient, None]:
    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        yield ws
        await ws.close()
        assert ws.closed


@pytest_asyncio.fixture
async def ws(ws_raw: WebSocketClient) -> WebSocketClient:
    await ws_raw.send_message({"type": "connection_init"})
    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}
    return ws_raw


def assert_next(
    next_message: NextMessage,
    id: str,
    data: dict[str, object],
    extensions: dict[str, object] | None = None,
):
    """
    Assert that the NextMessage payload contains the provided data.
    If extensions is provided, it will also assert that the
    extensions are present
    """
    assert next_message["type"] == "next"
    assert next_message["id"] == id
    assert set(next_message["payload"].keys()) <= {"data", "errors", "extensions"}
    assert "data" in next_message["payload"]
    assert next_message["payload"]["data"] == data
    if extensions is not None:
        assert "extensions" in next_message["payload"]
        assert next_message["payload"]["extensions"] == extensions


async def test_unknown_message_type(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_json({"type": "NOT_A_MESSAGE_TYPE"})

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Unknown message type: NOT_A_MESSAGE_TYPE"


async def test_missing_message_type(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_json({"notType": None})

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Failed to parse message"


async def test_parsing_an_invalid_message(ws: WebSocketClient):
    await ws.send_json({"type": "subscribe", "notPayload": None})

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Failed to parse message"


@pytest.mark.parametrize(
    "message",
    [
        [],
        "hello",
        1,
        True,
        None,
        {"type": None},
        {"type": 1},
        {"type": ["subscribe"]},
        {"type": "complete"},
        {"type": "complete", "id": None},
        {"type": "complete", "id": False},
        {"type": "complete", "id": ["1"]},
    ],
)
@pytest.mark.parametrize("initialized", [False, True])
async def test_malformed_messages_close_the_socket(
    ws_raw: WebSocketClient, message: object, initialized: bool
):
    ws = ws_raw
    if initialized:
        await ws.send_json({"type": "connection_init"})
        assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}

    await ws.send_text(json.dumps(message))

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Failed to parse message"


@pytest.mark.parametrize(
    "payload",
    [
        "{ hello }",
        ["{ hello }"],
        None,
        {},
        {"query": None},
        {"query": ["{ hello }"]},
        {"query": "{ hello }", "variables": ["nope"]},
        {"query": "{ hello }", "variables": "nope"},
        {"query": "{ hello }", "variables": 1},
        {"query": "{ hello }", "variables": False},
        {"query": "{ hello }", "operationName": ["nope"]},
        {"query": "{ hello }", "operationName": 0},
        {"query": "{ hello }", "extensions": []},
    ],
)
@pytest.mark.parametrize("initialized", [False, True])
async def test_subscribe_with_a_malformed_payload_closes_the_socket(
    ws_raw: WebSocketClient, payload: object, initialized: bool
):
    ws = ws_raw
    if initialized:
        await ws.send_json({"type": "connection_init"})
        assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}
    await ws.send_json({"type": "subscribe", "id": "1", "payload": payload})

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Failed to parse message"


@pytest.mark.parametrize("id", [None, False, 1, {}, ["1"]])
async def test_subscribe_with_a_non_string_id_closes_the_socket(
    ws: WebSocketClient, id: object
):
    await ws.send_json(
        {"type": "subscribe", "id": id, "payload": {"query": "{ hello }"}}
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Failed to parse message"


@pytest.mark.parametrize("initialized", [False, True])
@pytest.mark.parametrize("message_type", ["ping", "pong"])
@pytest.mark.parametrize("payload", [[], "invalid", 1, False])
async def test_malformed_heartbeat_payload(
    ws_raw: WebSocketClient, initialized: bool, message_type: str, payload: object
):
    if initialized:
        await ws_raw.send_json({"type": "connection_init"})
        assert await ws_raw.receive_json(timeout=2) == {"type": "connection_ack"}

    await ws_raw.send_json({"type": message_type, "payload": payload})
    await ws_raw.receive(timeout=2)
    assert ws_raw.closed
    assert ws_raw.close_code == 4400
    assert ws_raw.close_reason == "Failed to parse message"


@pytest.mark.parametrize("initialized", [False, True])
@pytest.mark.parametrize("payload", [{}, {"payload": None}, {"payload": {"value": 1}}])
async def test_optional_heartbeat_payloads(
    ws_raw: WebSocketClient, initialized: bool, payload: dict[str, object]
):
    if initialized:
        await ws_raw.send_json({"type": "connection_init"})
        assert await ws_raw.receive_json(timeout=2) == {"type": "connection_ack"}

    await ws_raw.send_json({"type": "pong", **payload})
    await ws_raw.send_json({"type": "ping", **payload})
    assert await ws_raw.receive_json(timeout=2) == {"type": "pong"}


async def test_null_connection_init_payload(ws_raw: WebSocketClient):
    await ws_raw.send_json({"type": "connection_init", "payload": None})
    assert await ws_raw.receive_json(timeout=2) == {"type": "connection_ack"}


async def test_malformed_subscribe_before_init_closes_with_4400(
    ws_raw: WebSocketClient,
):
    await ws_raw.send_json({"type": "subscribe", "id": "a", "payload": []})
    await ws_raw.receive(timeout=2)
    assert ws_raw.closed
    assert ws_raw.close_code == 4400
    assert ws_raw.close_reason == "Failed to parse message"


@pytest.mark.parametrize(
    "invalid_message",
    [[], {"type": "complete"}, {"type": "connection_init", "payload": []}],
)
async def test_malformed_message_stops_queued_channels_operations(
    http_client_class: type[HttpClient], invalid_message: object, mocker: MockerFixture
):
    if http_client_class.__name__ != "ChannelsHttpClient":
        pytest.skip("Channels can buffer frames after a close")

    executed = False

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def action(self) -> bool:
            nonlocal executed
            executed = True
            return True

    test_client = http_client_class(strawberry.Schema(query=Query, mutation=Mutation))
    decode = mocker.spy(AsyncBaseHTTPView, "decode_json")
    queued_message = json.dumps(
        {
            "type": "subscribe",
            "id": "queued",
            "payload": {"query": "mutation { action }"},
        }
    )
    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.send_json({"type": "connection_init"})
        assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}
        await ws.send_text(json.dumps(invalid_message))
        await ws.send_text(queued_message)
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4400

    # Disconnect waits for the handler and operation tasks to finish. The queued
    # frame must not even be decoded, regardless of when its resolver could run.
    assert queued_message not in [call.args[1] for call in decode.call_args_list]
    assert not executed


@pytest.mark.parametrize("payload", [{}, {"variables": None}])
async def test_subscribe_without_variables_for_a_declared_variable_errors(
    ws: WebSocketClient, payload
):
    await ws.send_json(
        {
            "type": "subscribe",
            "id": "1",
            "payload": {
                "query": "subscription ($message: String!) { echo(message: $message) }",
                **payload,
            },
        }
    )

    # Absent/null variables are normalised to {} before execution, so a
    # missing required variable is a GraphQL error, not a closed socket.
    message = await ws.receive_json()
    assert message["type"] == "error"
    assert not ws.closed


async def test_non_text_ws_messages_result_in_socket_closure(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_bytes(
        json.dumps(ConnectionInitMessage({"type": "connection_init"})).encode()
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "WebSocket message type must be text"


async def test_non_json_ws_messages_result_in_socket_closure(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_text("not valid json")

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "WebSocket message must be valid JSON"


async def test_ws_message_frame_types_cannot_be_mixed(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_message({"type": "connection_init"})

    ack_message: ConnectionAckMessage = await ws.receive_json()
    assert ack_message == {"type": "connection_ack"}

    await ws.send_bytes(
        json.dumps(
            SubscribeMessage(
                {
                    "id": "sub1",
                    "type": "subscribe",
                    "payload": {
                        "query": "subscription { debug { isConnectionInitTimeoutTaskDone } }"
                    },
                }
            )
        ).encode()
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "WebSocket message type must be text"


async def test_connection_init_timeout(http_client_class: type[HttpClient]):
    test_client = http_client_class(
        schema, connection_init_wait_timeout=timedelta(seconds=0)
    )

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4408
        assert ws.close_reason == "Connection initialisation timeout"


async def test_connection_init_timeout_cancellation(
    ws_raw: WebSocketClient,
):
    # Verify that the timeout task is cancelled after the connection Init
    # message is received
    ws = ws_raw
    await ws.send_message({"type": "connection_init"})

    connection_ack_message: ConnectionAckMessage = await ws.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {
                "query": "subscription { debug { isConnectionInitTimeoutTaskDone } }"
            },
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(
        next_message, "sub1", {"debug": {"isConnectionInitTimeoutTaskDone": True}}
    )


async def test_close_twice(http_client: HttpClient):
    """An invalid init payload cancels the timeout that would close it again."""
    handler = None

    def on_init(_handler):
        nonlocal handler
        handler = _handler

    with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
        async with http_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            await ws.send_json({"type": "connection_init", "payload": "invalid value"})

            await ws.receive(timeout=2)
            assert ws.closed
            assert ws.close_code == 4400
            assert ws.close_reason == "Invalid connection init payload"

            assert handler is not None
            timeout_task = handler.connection_init_timeout_task
            assert timeout_task is not None
            await wait_until(timeout_task.done)
            assert timeout_task.cancelled()


async def test_too_many_initialisation_requests(ws: WebSocketClient):
    await ws.send_message({"type": "connection_init"})
    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4429
    assert ws.close_reason == "Too many initialisation requests"


async def test_connections_are_accepted_by_default(ws_raw: WebSocketClient):
    await ws_raw.send_message({"type": "connection_init"})
    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws_raw.close()
    assert ws_raw.closed


@pytest.mark.parametrize("payload", [None, {"token": "secret"}])
async def test_setting_a_connection_ack_payload(ws_raw: WebSocketClient, payload):
    await ws_raw.send_message(
        {
            "type": "connection_init",
            "payload": {"test-accept": True, "ack-payload": payload},
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack", "payload": payload}

    await ws_raw.close()
    assert ws_raw.closed


async def test_connection_ack_payload_may_be_unset(ws_raw: WebSocketClient):
    await ws_raw.send_message(
        {
            "type": "connection_init",
            "payload": {"test-accept": True},
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws_raw.close()
    assert ws_raw.closed


async def test_rejecting_connection_closes_socket_with_expected_code_and_message(
    ws_raw: WebSocketClient,
):
    await ws_raw.send_message(
        {"type": "connection_init", "payload": {"test-reject": True}}
    )

    await ws_raw.receive(timeout=2)
    assert ws_raw.closed
    assert ws_raw.close_code == 4403
    assert ws_raw.close_reason == "Forbidden"


async def test_context_can_be_modified_from_within_on_ws_connect(
    ws_raw: WebSocketClient,
):
    await ws_raw.send_message(
        {
            "type": "connection_init",
            "payload": {"test-modify": True},
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws_raw.send_message(
        {
            "type": "subscribe",
            "id": "demo",
            "payload": {
                "query": "subscription { connectionParams }",
            },
        }
    )

    next_message: NextMessage = await ws_raw.receive_json()
    assert next_message["type"] == "next"
    assert next_message["id"] == "demo"
    assert "data" in next_message["payload"]
    assert next_message["payload"]["data"] == {
        "connectionParams": {"test-modify": True, "modified": True}
    }

    await ws_raw.close()
    assert ws_raw.closed


async def test_ping_pong(ws: WebSocketClient):
    await ws.send_message({"type": "ping"})
    pong_message: PongMessage = await ws.receive_json()
    assert pong_message == {"type": "pong"}


async def test_can_send_payload_with_additional_things(ws_raw: WebSocketClient):
    ws = ws_raw

    # send  init

    await ws.send_message({"type": "connection_init"})

    await ws.receive(timeout=2)

    await ws.send_message(
        {
            "type": "subscribe",
            "payload": {
                "query": 'subscription { echo(message: "Hi") }',
                "extensions": {
                    "some": "other thing",
                },
            },
            "id": "1",
        }
    )

    next_message: NextMessage = await ws.receive_json(timeout=2)

    assert next_message == {
        "type": "next",
        "id": "1",
        "payload": {"data": {"echo": "Hi"}, "extensions": {"example": "example"}},
    }


async def test_server_sent_ping(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": "subscription { requestPing }"},
        }
    )

    ping_message: PingMessage = await ws.receive_json()
    assert ping_message == {"type": "ping"}

    await ws.send_message({"type": "pong"})

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"requestPing": True})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub1", "type": "complete"}


async def test_unauthorized_subscriptions(ws_raw: WebSocketClient):
    ws = ws_raw
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi") }'},
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4401
    assert ws.close_reason == "Unauthorized"


async def test_duplicated_operation_ids(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi", delay: 5) }'},
        }
    )

    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi", delay: 5) }'},
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4409
    assert ws.close_reason == "Subscriber for sub1 already exists"


async def test_reused_operation_ids(ws: WebSocketClient):
    """Test that an operation id can be re-used after it has been
    previously used for a completed operation.
    """
    # Use sub1 as an id for an operation
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi") }'},
        }
    )

    next_message1: NextMessage = await ws.receive_json()
    assert_next(next_message1, "sub1", {"echo": "Hi"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub1", "type": "complete"}

    # operation is now complete.  Create a new operation using
    # the same ID
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi") }'},
        }
    )

    next_message2: NextMessage = await ws.receive_json()
    assert_next(next_message2, "sub1", {"echo": "Hi"})


async def test_simple_subscription(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi") }'},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"echo": "Hi"})
    await ws.send_message({"id": "sub1", "type": "complete"})


async def test_document_is_parsed_by_schema_once(
    ws: WebSocketClient, mocker: MockerFixture
):
    from strawberry.schema import schema as schema_module

    parse_spy = mocker.spy(schema_module, "parse")

    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi") }'},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"echo": "Hi"})
    await ws.send_message({"id": "sub1", "type": "complete"})

    parse_spy.assert_called_once()


async def test_document_parsing_uses_schema_extensions(
    http_client_class: type[HttpClient],
):
    from strawberry.schema import schema as schema_module

    parser_cache_module._get_parse_cache.cache_clear()
    cached_schema = Schema(
        query=Query,
        subscription=Subscription,
        extensions=[ParserCache],
    )
    test_client = http_client_class(cached_schema)

    with (
        patch.object(
            transport_handlers,
            "parse",
            side_effect=AssertionError("transport should not parse GraphQL documents"),
            create=True,
        ),
        patch("strawberry.extensions.parser_cache.parse", wraps=parse) as cache_parse,
        patch.object(schema_module, "parse", wraps=schema_module.parse) as schema_parse,
    ):
        async with test_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            await ws.send_message({"type": "connection_init"})
            connection_ack_message: ConnectionAckMessage = await ws.receive_json()
            assert connection_ack_message == {"type": "connection_ack"}

            await ws.send_message(
                {
                    "id": "sub1",
                    "type": "subscribe",
                    "payload": {"query": 'subscription { echo(message: "Hi") }'},
                }
            )

            next_message: NextMessage = await ws.receive_json()
            assert_next(next_message, "sub1", {"echo": "Hi"})
            await ws.send_message({"id": "sub1", "type": "complete"})

    cache_parse.assert_called_once_with('subscription { echo(message: "Hi") }')
    schema_parse.assert_not_called()
    parser_cache_module._get_parse_cache.cache_clear()


@pytest.mark.parametrize(
    ("extra_payload", "expected_message"),
    [
        ({}, "Hi1"),
        ({"operationName": None}, "Hi1"),
        ({"operationName": "Subscription1"}, "Hi1"),
        ({"operationName": "Subscription2"}, "Hi2"),
    ],
)
async def test_operation_selection(
    ws: WebSocketClient, extra_payload, expected_message
):
    await ws.send_json(
        {
            "type": "subscribe",
            "id": "sub1",
            "payload": {
                "query": """
                    subscription Subscription1 { echo(message: "Hi1") }
                    subscription Subscription2 { echo(message: "Hi2") }
                """,
                **extra_payload,
            },
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"echo": expected_message})
    await ws.send_message({"id": "sub1", "type": "complete"})


@pytest.mark.parametrize(
    ("operation_name"),
    ["", "Subscription2"],
)
async def test_invalid_operation_selection(ws: WebSocketClient, operation_name):
    await ws.send_message(
        {
            "type": "subscribe",
            "id": "sub1",
            "payload": {
                "query": """
                    subscription Subscription1 { echo(message: "Hi1") }
                """,
                "operationName": f"{operation_name}",
            },
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == f'Unknown operation named "{operation_name}".'


async def test_operation_selection_without_operations(ws: WebSocketClient):
    await ws.send_message(
        {
            "type": "subscribe",
            "id": "sub1",
            "payload": {
                "query": """
                    fragment Fragment1 on Query { __typename }
                """,
            },
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Can't get GraphQL operation type"


async def test_subscription_syntax_error(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": "subscription { INVALID_SYNTAX "},
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Syntax Error: Expected Name, found <EOF>."


async def test_subscription_field_errors(ws: WebSocketClient):
    process_errors = Mock()
    with patch.object(Schema, "process_errors", process_errors):
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {
                    "query": "subscription { notASubscriptionField }",
                },
            }
        )

        error_message: ErrorMessage = await ws.receive_json()
        assert error_message["type"] == "error"
        assert error_message["id"] == "sub1"
        assert len(error_message["payload"]) == 1

        assert "locations" in error_message["payload"][0]
        assert error_message["payload"][0]["locations"] == [{"line": 1, "column": 16}]

        assert "message" in error_message["payload"][0]
        assert (
            error_message["payload"][0]["message"]
            == "Cannot query field 'notASubscriptionField' on type 'Subscription'."
        )

        process_errors.assert_called_once()


async def test_incremental_delivery_frames_are_rejected(ws: WebSocketClient):
    """``stream`` expands incremental delivery (``@defer``/``@stream``) into raw
    graphql-core frames, which the graphql-transport-ws ``next`` message cannot
    represent. The handler must reject such an operation with an ``error`` rather
    than crash or emit a malformed payload.

    A synthetic frame is injected so the behaviour is exercised regardless of the
    installed graphql-core version (incremental delivery needs >= 3.3).
    """

    class FakeIncrementalFrame:
        # Mimics a graphql-core incremental frame: notably NOT a strawberry
        # ``ExecutionResult`` and missing ``data``/``errors`` accessors.
        has_next = True
        incremental = ()

    stream_closed = threading.Event()

    async def fake_stream(
        self, *args: object, **kwargs: object
    ) -> AsyncGenerator[FakeIncrementalFrame, None]:
        async def frames() -> AsyncGenerator[FakeIncrementalFrame, None]:
            try:
                yield FakeIncrementalFrame()
                await asyncio.sleep(999)
            finally:
                stream_closed.set()

        return frames()

    with patch.object(Schema, "stream", fake_stream):
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {"query": 'subscription { echo(message: "Hi") }'},
            }
        )

        error_message: ErrorMessage = await ws.receive_json()
        assert error_message["type"] == "error"
        assert error_message["id"] == "sub1"
        assert len(error_message["payload"]) == 1
        assert (
            "Incremental delivery is not supported"
            in error_message["payload"][0]["message"]
        )
        await wait_until(stream_closed.is_set)


async def test_subscription_cancellation(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi", delay: 99) }'},
        }
    )

    await ws.send_message(
        {
            "id": "sub2",
            "type": "subscribe",
            "payload": {
                "query": "subscription { debug { numActiveResultHandlers } }",
            },
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub2", {"debug": {"numActiveResultHandlers": 2}})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub2", "type": "complete"}

    await ws.send_message({"id": "sub1", "type": "complete"})

    await ws.send_message(
        {
            "id": "sub3",
            "type": "subscribe",
            "payload": {
                "query": "subscription { debug { numActiveResultHandlers } }",
            },
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub3", {"debug": {"numActiveResultHandlers": 1}})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub3", "type": "complete"}


async def test_subscription_errors(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {
                "query": 'subscription { error(message: "TEST ERR") }',
            },
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert next_message["type"] == "next"
    assert next_message["id"] == "sub1"

    assert "errors" in next_message["payload"]
    payload_errors = next_message["payload"]["errors"]
    assert payload_errors is not None
    assert len(payload_errors) == 1

    assert "path" in payload_errors[0]
    assert payload_errors[0]["path"] == ["error"]

    assert "message" in payload_errors[0]
    assert payload_errors[0]["message"] == "TEST ERR"


async def test_operation_error_no_complete(ws: WebSocketClient):
    """Test that an "error" message is not followed by "complete"."""
    # Since we don't include the operation variables,
    # the subscription will fail immediately.
    # see https://github.com/enisdenjo/graphql-ws/blob/master/PROTOCOL.md#error
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {
                "query": "subscription Foo($bar: String!){ exception(message: $bar) }",
            },
        }
    )

    error_message: ErrorMessage = await ws.receive_json()
    assert error_message["type"] == "error"
    assert error_message["id"] == "sub1"

    # after an "error" message, there should be nothing more
    # sent regarding "sub1", not even a "complete".
    await ws.send_message({"type": "ping"})

    pong_message: PongMessage = await ws.receive_json(timeout=1)
    assert pong_message == {"type": "pong"}


async def test_subscription_exceptions(ws: WebSocketClient):
    process_errors = Mock()
    with patch.object(Schema, "process_errors", process_errors):
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {
                    "query": 'subscription { exception(message: "TEST EXC") }',
                },
            }
        )

        next_message: NextMessage = await ws.receive_json()
        assert next_message["type"] == "next"
        assert next_message["id"] == "sub1"
        assert "errors" in next_message["payload"]
        assert next_message["payload"]["errors"] == [{"message": "TEST EXC"}]
        process_errors.assert_called_once()


async def test_single_result_query_operation(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": "query { hello }"},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"hello": "Hello world"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub1", "type": "complete"}


async def test_single_result_query_operation_async(ws: WebSocketClient):
    """Test a single result query operation on an
    `async` method in the schema, including an artificial
    async delay.
    """
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'query { asyncHello(name: "Dolly", delay:0.01)}'},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"asyncHello": "Hello Dolly"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub1", "type": "complete"}


async def test_single_result_query_operation_overlapped(ws: WebSocketClient):
    """Test that two single result queries can be in flight at the same time,
    just like regular queries.  Start two queries with separate ids. The
    first query has a delay, so we expect the message to the second
    query to be delivered first.
    """
    # first query
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'query { asyncHello(name: "Dolly", delay:1)}'},
        }
    )
    # second query
    await ws.send_message(
        {
            "id": "sub2",
            "type": "subscribe",
            "payload": {"query": 'query { asyncHello(name: "Dolly", delay:0)}'},
        }
    )

    # we expect the message to the second query to arrive first
    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub2", {"asyncHello": "Hello Dolly"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub2", "type": "complete"}


async def test_single_result_mutation_operation(ws: WebSocketClient):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": "mutation { hello }"},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"hello": "strawberry"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub1", "type": "complete"}


@pytest.mark.parametrize(
    ("extra_payload", "expected_message"),
    [
        ({}, "Hello Strawberry1"),
        ({"operationName": None}, "Hello Strawberry1"),
        ({"operationName": "Query1"}, "Hello Strawberry1"),
        ({"operationName": "Query2"}, "Hello Strawberry2"),
    ],
)
async def test_single_result_operation_selection(
    ws: WebSocketClient, extra_payload, expected_message
):
    query = """
        query Query1 {
            hello(name: "Strawberry1")
        }
        query Query2 {
            hello(name: "Strawberry2")
        }
    """

    await ws.send_json(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": query, **extra_payload},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"hello": expected_message})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message == {"id": "sub1", "type": "complete"}


@pytest.mark.parametrize(
    "operation_name",
    ["", "Query2"],
)
async def test_single_result_invalid_operation_selection(
    ws: WebSocketClient, operation_name
):
    query = """
        query Query1 {
            hello
        }
    """

    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": query, "operationName": operation_name},
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == f'Unknown operation named "{operation_name}".'


async def test_single_result_operation_selection_without_operations(
    ws: WebSocketClient,
):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {
                "query": """
                    fragment Fragment1 on Query { __typename }
                """,
            },
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Can't get GraphQL operation type"


async def test_single_result_execution_error(ws: WebSocketClient):
    process_errors = Mock()
    with patch.object(Schema, "process_errors", process_errors):
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {
                    "query": "query { alwaysFail }",
                },
            }
        )

        next_message: NextMessage = await ws.receive_json()
        assert next_message["type"] == "next"
        assert next_message["id"] == "sub1"

        assert "errors" in next_message["payload"]
        payload_errors = next_message["payload"]["errors"]
        assert payload_errors is not None
        assert len(payload_errors) == 1

        assert "path" in payload_errors[0]
        assert payload_errors[0]["path"] == ["alwaysFail"]

        assert "message" in payload_errors[0]
        assert payload_errors[0]["message"] == "You are not authorized"

        process_errors.assert_called_once()


async def test_single_result_pre_execution_error(ws: WebSocketClient):
    """Test that single-result-operations which raise exceptions
    behave in the same way as streaming operations.
    """
    process_errors = Mock()
    with patch.object(Schema, "process_errors", process_errors):
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {
                    "query": "query { IDontExist }",
                },
            }
        )

        error_message: ErrorMessage = await ws.receive_json()
        assert error_message["type"] == "error"
        assert error_message["id"] == "sub1"
        assert len(error_message["payload"]) == 1
        assert "message" in error_message["payload"][0]
        assert (
            error_message["payload"][0]["message"]
            == "Cannot query field 'IDontExist' on type 'Query'."
        )
        process_errors.assert_called_once()


async def test_single_result_duplicate_ids_sub(ws: WebSocketClient):
    """Test that single-result-operations and streaming operations
    share the same ID namespace. Start a regular subscription,
    then issue a single-result operation with same ID and expect an
    error due to already existing ID
    """
    # regular subscription
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi", delay: 5) }'},
        }
    )
    # single result subscription with duplicate id
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {
                "query": "query { hello }",
            },
        }
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4409
    assert ws.close_reason == "Subscriber for sub1 already exists"


async def test_single_result_duplicate_ids_query(ws: WebSocketClient):
    """Test that single-result-operations don't allow duplicate
    IDs for two asynchronous queries. Issue one async query
    with delay, then another with same id. Expect error.
    """
    # single result subscription 1
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'query { asyncHello(name: "Hi", delay: 5) }'},
        }
    )
    # single result subscription with duplicate id
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {
                "query": "query { hello }",
            },
        }
    )

    # We expect the remote to close the socket due to duplicate ID in use
    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4409
    assert ws.close_reason == "Subscriber for sub1 already exists"


async def test_injects_connection_params(ws_raw: WebSocketClient):
    ws = ws_raw
    await ws.send_message(
        {"type": "connection_init", "payload": {"strawberry": "rocks"}}
    )

    connection_ack_message: ConnectionAckMessage = await ws.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": "subscription { connectionParams }"},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    assert_next(next_message, "sub1", {"connectionParams": {"strawberry": "rocks"}})

    await ws.send_message({"id": "sub1", "type": "complete"})


async def test_rejects_connection_params_not_dict(ws_raw: WebSocketClient):
    ws = ws_raw
    await ws.send_json({"type": "connection_init", "payload": "gonna fail"})

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Invalid connection init payload"


@pytest.mark.parametrize(
    "payload",
    [[], "invalid value", 1],
)
async def test_rejects_connection_params_with_wrong_type(
    payload: object, ws_raw: WebSocketClient
):
    ws = ws_raw
    await ws.send_json({"type": "connection_init", "payload": payload})

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 4400
    assert ws.close_reason == "Invalid connection init payload"


async def test_subsciption_cancel_finalization_delay(
    http_client_class: type[HttpClient],
):
    """A cancelled subscription's slow finalizer doesn't block the websocket."""
    finalizing = threading.Event()
    release_finalizer = threading.Event()
    finalized = threading.Event()

    @strawberry.type
    class SlowFinalizerSubscription:
        @strawberry.subscription
        async def slow_finalizer(self) -> AsyncGenerator[str, None]:
            try:
                yield "hello"
                await asyncio.Event().wait()
            finally:
                finalizing.set()
                # Bounded, so a blocked websocket fails the test instead of hanging
                with contextlib.suppress(AssertionError):
                    await wait_until(release_finalizer.is_set, timeout=5)
                finalized.set()

    test_client = http_client_class(
        Schema(query=Query, subscription=SlowFinalizerSubscription)
    )

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.send_message({"type": "connection_init"})
        connection_ack_message: ConnectionAckMessage = await ws.receive_json()
        assert connection_ack_message == {"type": "connection_ack"}

        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {"query": "subscription { slowFinalizer }"},
            }
        )
        next_message: NextMessage = await ws.receive_json()
        assert_next(next_message, "sub1", {"slowFinalizer": "hello"})

        await ws.send_message({"id": "sub1", "type": "complete"})
        await wait_until(finalizing.is_set)

        await ws.send_message(
            {
                "id": "sub2",
                "type": "subscribe",
                "payload": {"query": "query { hello }"},
            }
        )
        next_message = await ws.receive_json()
        assert_next(next_message, "sub2", {"hello": "Hello world"})
        assert not finalized.is_set()

        release_finalizer.set()
        await ws.close()


async def test_error_handler_for_timeout(http_client: HttpClient):
    """Test that the error handler is called when the timeout
    task encounters an error.
    """
    with contextlib.suppress(ImportError):
        from tests.http.clients.channels import ChannelsHttpClient

        if isinstance(http_client, ChannelsHttpClient):
            pytest.skip("Can't patch on_init for this client")

    if not AsyncMock:
        pytest.skip("Don't have AsyncMock")

    ws = ws_raw
    handler = None
    errorhandler = AsyncMock()

    def on_init(_handler):
        nonlocal handler
        if handler:
            return
        handler = _handler
        # patch the object
        handler.handle_task_exception = errorhandler
        # cause an attribute error in the timeout task
        handler.connection_init_wait_timeout = None

    with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
        async with http_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            await wait_until(lambda: errorhandler.called)
            await ws.send_message({"type": "connection_init"})
            connection_ack_message: ConnectionAckMessage = await ws.receive_json()
            assert connection_ack_message == {"type": "connection_ack"}
            await ws.close()

    # the error hander should have been called
    assert handler
    errorhandler.assert_called_once()
    args = errorhandler.call_args
    assert isinstance(args[0][0], AttributeError)
    assert "total_seconds" in str(args[0][0])


async def test_subscription_errors_continue(ws: WebSocketClient):
    """Verify that an ExecutionResult with errors during subscription does not terminate
    the subscription.
    """
    process_errors = Mock()
    with patch.object(Schema, "process_errors", process_errors):
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {
                    "query": "subscription { flavorsInvalid }",
                },
            }
        )

        next_message1: NextMessage = await ws.receive_json()
        assert next_message1["type"] == "next"
        assert next_message1["id"] == "sub1"
        assert "data" in next_message1["payload"]
        assert next_message1["payload"]["data"] == {"flavorsInvalid": "VANILLA"}

        next_message2: NextMessage = await ws.receive_json()
        assert next_message2["type"] == "next"
        assert next_message2["id"] == "sub1"
        assert "data" in next_message2["payload"]
        assert next_message2["payload"]["data"] is None
        assert "errors" in next_message2["payload"]
        assert "cannot represent value" in str(next_message2["payload"]["errors"])
        process_errors.assert_called_once()

        next_message3: NextMessage = await ws.receive_json()
        assert next_message3["type"] == "next"
        assert next_message3["id"] == "sub1"
        assert "data" in next_message3["payload"]
        assert next_message3["payload"]["data"] == {"flavorsInvalid": "CHOCOLATE"}

        complete_message: CompleteMessage = await ws.receive_json()
        assert complete_message["type"] == "complete"
        assert complete_message["id"] == "sub1"


@patch.object(MyExtension, MyExtension.get_results.__name__, return_value={})
async def test_no_extensions_results_wont_send_extensions_in_payload(
    mock: Mock, ws: WebSocketClient
):
    await ws.send_message(
        {
            "id": "sub1",
            "type": "subscribe",
            "payload": {"query": 'subscription { echo(message: "Hi") }'},
        }
    )

    next_message: NextMessage = await ws.receive_json()
    mock.assert_called_once()
    assert_next(next_message, "sub1", {"echo": "Hi"})
    assert "extensions" not in next_message["payload"]


async def test_unexpected_client_disconnects_are_gracefully_handled(
    ws: WebSocketClient,
):
    process_errors = Mock()

    with patch.object(Schema, "process_errors", process_errors):
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {"query": 'subscription { infinity(message: "Hi") }'},
            }
        )
        await ws.receive(timeout=2)
        assert Subscription.active_infinity_subscriptions == 1

        await ws.close()
        await wait_until(lambda: Subscription.active_infinity_subscriptions == 0)

        assert not process_errors.called


async def test_max_subscriptions_per_connection(http_client_class: type[HttpClient]):
    """Test that subscriptions beyond the limit are rejected with an error."""
    test_client = http_client_class(schema, max_subscriptions_per_connection=2)

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.send_message({"type": "connection_init"})
        connection_ack_message: ConnectionAckMessage = await ws.receive_json()
        assert connection_ack_message == {"type": "connection_ack"}

        # First two subscriptions should succeed
        await ws.send_message(
            {
                "id": "sub1",
                "type": "subscribe",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }'
                },
            }
        )
        next_message: NextMessage = await ws.receive_json()
        assert next_message["type"] == "next"
        assert next_message["id"] == "sub1"

        await ws.send_message(
            {
                "id": "sub2",
                "type": "subscribe",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }'
                },
            }
        )
        next_message = await ws.receive_json()
        assert next_message["type"] == "next"
        assert next_message["id"] == "sub2"

        # Third subscription should be rejected
        await ws.send_message(
            {
                "id": "sub3",
                "type": "subscribe",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }'
                },
            }
        )
        error_message: ErrorMessage = await ws.receive_json()
        assert error_message["type"] == "error"
        assert error_message["id"] == "sub3"
        assert error_message["payload"] == [{"message": "Subscription limit reached"}]

        # Completing one should free a slot
        await ws.send_message({"id": "sub1", "type": "complete"})

        await ws.send_message(
            {
                "id": "sub4",
                "type": "subscribe",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }'
                },
            }
        )
        next_message = await ws.receive_json()
        assert next_message["type"] == "next"
        assert next_message["id"] == "sub4"

        await ws.send_message({"id": "sub2", "type": "complete"})
        await ws.send_message({"id": "sub4", "type": "complete"})
        await ws.close()


async def test_max_subscriptions_per_connection_disabled(
    http_client_class: type[HttpClient],
):
    """Test that setting max_subscriptions_per_connection to None disables the limit."""
    test_client = http_client_class(schema, max_subscriptions_per_connection=None)

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
    ) as ws:
        await ws.send_message({"type": "connection_init"})
        connection_ack_message: ConnectionAckMessage = await ws.receive_json()
        assert connection_ack_message == {"type": "connection_ack"}

        # Should be able to create many subscriptions without limit
        for i in range(5):
            await ws.send_message(
                {
                    "id": f"sub{i}",
                    "type": "subscribe",
                    "payload": {
                        "query": 'subscription { yieldOnceAndWait(message: "Hi") }'
                    },
                }
            )
            next_message: NextMessage = await ws.receive_json()
            assert next_message["type"] == "next"
            assert next_message["id"] == f"sub{i}"

        for i in range(5):
            await ws.send_message({"id": f"sub{i}", "type": "complete"})
        await ws.close()


async def test_task_done_callback_fires_for_completed_operations(
    http_client: HttpClient,
):
    """The done callback fires for each completed operation task."""
    handler = None
    callback_count = 0
    all_callbacks_fired = threading.Event()
    expected_callbacks = 6  # 1 timeout task + 5 operations

    def on_init(_handler):
        nonlocal handler
        handler = _handler
        original_task_done = _handler._task_done

        def tracking_task_done(task):
            nonlocal callback_count
            original_task_done(task)
            callback_count += 1
            if callback_count >= expected_callbacks:
                all_callbacks_fired.set()

        _handler._task_done = tracking_task_done

    with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
        async with http_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            await ws.send_message({"type": "connection_init"})
            await ws.receive_json()  # ack

            for i in range(5):
                sub_id = f"sub{i}"
                await ws.send_message(
                    {
                        "id": sub_id,
                        "type": "subscribe",
                        "payload": {
                            "query": f'subscription {{ echo(message: "msg{i}") }}'
                        },
                    }
                )
                await ws.receive_json()  # next
                complete = await ws.receive_json()  # complete
                assert complete["type"] == "complete"

            await wait_until(all_callbacks_fired.is_set)
            await ws.close()

    assert callback_count == expected_callbacks


async def test_done_callback_fires_for_cancelled_subscription(
    http_client: HttpClient,
):
    """The done callback fires for a cancelled subscription task."""
    handler = None
    cancelled_callback_fired = threading.Event()

    def on_init(_handler):
        nonlocal handler
        handler = _handler
        original_task_done = _handler._task_done

        def tracking_task_done(task):
            original_task_done(task)
            if task.cancelled():
                cancelled_callback_fired.set()

        _handler._task_done = tracking_task_done

    with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
        async with http_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            await ws.send_message({"type": "connection_init"})
            await ws.receive_json()  # ack

            await ws.send_message(
                {
                    "id": "sub1",
                    "type": "subscribe",
                    "payload": {
                        "query": 'subscription { echo(message: "Hi", delay: 99) }'
                    },
                }
            )

            await ws.send_message({"id": "sub1", "type": "complete"})

            await wait_until(cancelled_callback_fired.is_set)
            await ws.close()


async def test_shutdown_with_multiple_in_flight_operations(
    http_client: HttpClient,
):
    """Closing a connection with in-flight subscriptions cancels all tasks cleanly."""
    handler = None
    shutdown_callbacks = 0
    all_shutdown = threading.Event()

    def on_init(_handler):
        nonlocal handler
        handler = _handler
        original_task_done = _handler._task_done

        def tracking_task_done(task):
            nonlocal shutdown_callbacks
            original_task_done(task)
            if task.cancelled():
                shutdown_callbacks += 1
                if shutdown_callbacks >= 3:  # 3 operation tasks
                    all_shutdown.set()

        _handler._task_done = tracking_task_done

    with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
        async with http_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            await ws.send_message({"type": "connection_init"})
            await ws.receive_json()  # ack

            for i in range(3):
                await ws.send_message(
                    {
                        "id": f"sub{i}",
                        "type": "subscribe",
                        "payload": {
                            "query": 'subscription { yieldOnceAndWait(message: "Hi") }'
                        },
                    }
                )
                next_message: NextMessage = await ws.receive_json()
                assert next_message["type"] == "next"
                assert next_message["id"] == f"sub{i}"

            assert handler is not None
            assert len(handler.operations) == 3

            await ws.close()

        await wait_until(all_shutdown.is_set)
        # 3 operation tasks + possibly the connection_init_timeout_task
        assert shutdown_callbacks >= 3


async def test_task_done_callback_retrieves_exception(
    http_client: HttpClient,
):
    """The done callback retrieves unhandled exceptions from the timeout task.

    Makes handle_task_exception re-raise so the exception escapes the
    coroutine's except block, then verifies the callback retrieved it.
    """
    handler = None
    callback_fired = threading.Event()

    def on_init(_handler):
        nonlocal handler
        handler = _handler
        # Break the timeout attribute to cause an AttributeError
        handler.connection_init_wait_timeout = None

        # Make handle_task_exception re-raise so the exception escapes
        async def reraise(error):
            raise error

        handler.handle_task_exception = reraise

        original_task_done = _handler._task_done

        def tracking_task_done(task):
            original_task_done(task)
            callback_fired.set()

        _handler._task_done = tracking_task_done

    with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
        async with http_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            # Wait for the timeout task to fail and the callback to fire
            await wait_until(callback_fired.is_set)

            assert handler is not None
            assert handler.connection_init_timeout_task is not None
            assert handler.connection_init_timeout_task.done()
            assert not handler.connection_init_timeout_task.cancelled()
            # The exception escaped the coroutine and was retrieved by _task_done
            assert isinstance(
                handler.connection_init_timeout_task.exception(), AttributeError
            )

            # Clear the timeout task so shutdown() doesn't re-raise
            # when awaiting the already-failed task
            handler.connection_init_timeout_task = None

            await ws.send_message({"type": "connection_init"})
            connection_ack_message: ConnectionAckMessage = await ws.receive_json()
            assert connection_ack_message == {"type": "connection_ack"}
            await ws.close()


async def test_task_done_callback_on_unhandled_operation_exception(
    http_client: HttpClient,
):
    """The done callback retrieves unhandled exceptions from operation tasks.

    Patches run_operation to raise, bypassing the internal except block,
    and verifies the callback fires and retrieves the exception.
    """
    handler = None
    failed_task_exception: list[BaseException] = []
    callback_fired = threading.Event()

    def on_init(_handler):
        nonlocal handler
        handler = _handler
        original_task_done = _handler._task_done

        def tracking_task_done(task):
            original_task_done(task)
            if not task.cancelled() and task.exception() is not None:
                failed_task_exception.append(task.exception())
                callback_fired.set()

        _handler._task_done = tracking_task_done

    with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
        async with http_client.ws_connect(
            "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
        ) as ws:
            await ws.send_message({"type": "connection_init"})
            await ws.receive_json()  # ack

            assert handler is not None

            async def failing_run(operation):
                raise RuntimeError("simulated crash")

            handler.run_operation = failing_run

            await ws.send_message(
                {
                    "id": "sub1",
                    "type": "subscribe",
                    "payload": {"query": 'subscription { echo(message: "Hi") }'},
                }
            )

            await wait_until(callback_fired.is_set)
            await ws.close()

    assert len(failed_task_exception) == 1
    assert isinstance(failed_task_exception[0], RuntimeError)


async def test_shutdown_awaits_cancelled_subscription_tasks(
    http_client: HttpClient,
):
    """Shutdown must await cancelled subscription tasks so their finally-blocks
    complete before shared resources are torn down.

    Regression test for https://github.com/strawberry-graphql/strawberry/issues/4284
    """
    cleanup_done_at_shutdown_end: bool = False
    shutdown_done = threading.Event()

    def on_init(_handler):
        original_shutdown = _handler.shutdown

        async def tracked_shutdown():
            nonlocal cleanup_done_at_shutdown_end
            await original_shutdown()
            cleanup_done_at_shutdown_end = (
                Subscription.active_infinity_subscriptions == 0
            )
            shutdown_done.set()

        _handler.shutdown = tracked_shutdown

    try:
        with patch.object(DebuggableGraphQLTransportWSHandler, "on_init", on_init):
            async with http_client.ws_connect(
                "/graphql", protocols=[GRAPHQL_TRANSPORT_WS_PROTOCOL]
            ) as ws:
                await ws.send_message({"type": "connection_init"})
                await ws.receive_json()

                await ws.send_message(
                    {
                        "id": "sub1",
                        "type": "subscribe",
                        "payload": {
                            "query": 'subscription { infinity(message: "Hi") }'
                        },
                    }
                )
                await ws.receive(timeout=2)
                assert Subscription.active_infinity_subscriptions == 1

                await ws.close()
                await wait_until(shutdown_done.is_set)

        assert cleanup_done_at_shutdown_end is True
    except AttributeError:
        pytest.skip("Can't patch on_init for this client")
