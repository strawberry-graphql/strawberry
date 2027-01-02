from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator
from datetime import timedelta
from typing import TYPE_CHECKING
from unittest import mock

import pytest
import pytest_asyncio

from strawberry.subscriptions import GRAPHQL_WS_PROTOCOL
from strawberry.subscriptions.protocols.graphql_ws.types import (
    CompleteMessage,
    ConnectionAckMessage,
    ConnectionErrorMessage,
    ConnectionInitMessage,
    ConnectionKeepAliveMessage,
    DataMessage,
    ErrorMessage,
    StartMessage,
)
from tests.views.schema import MyExtension, Schema, Subscription, schema
from tests.websockets.utils import wait_until

if TYPE_CHECKING:
    from tests.http.clients.base import HttpClient, WebSocketClient


@pytest_asyncio.fixture
async def ws_raw(http_client: HttpClient) -> AsyncGenerator[WebSocketClient, None]:
    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        yield ws
        await ws.close()
        assert ws.closed


@pytest_asyncio.fixture
async def ws(ws_raw: WebSocketClient) -> AsyncGenerator[WebSocketClient, None]:
    ws = ws_raw

    await ws.send_legacy_message({"type": "connection_init"})
    response: ConnectionAckMessage = await ws.receive_json()
    assert response["type"] == "connection_ack"

    yield ws

    await ws.send_legacy_message({"type": "connection_terminate"})
    # make sure the WebSocket is disconnected now
    await ws.receive(timeout=2)  # receive close
    assert ws.closed


async def test_simple_subscription(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": 'subscription { echo(message: "Hi") }',
            },
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] == {"echo": "Hi"}

    await ws.send_legacy_message({"type": "stop", "id": "demo"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"


@pytest.mark.parametrize(
    "message",
    [
        {"type": "start", "id": "demo"},
        {"type": "start", "id": "demo", "payload": []},
        {"type": "start", "id": "demo", "payload": {"query": 1}},
        {
            "type": "start",
            "id": "demo",
            "payload": {"query": "subscription { listener }", "variables": ["nope"]},
        },
        {
            "type": "start",
            "id": "demo",
            "payload": {"query": "subscription { listener }", "operationName": False},
        },
        {
            "type": "start",
            "id": "new",
            "payload": {"query": "subscription { listener }", "variables": 0},
        },
        {"type": "stop", "id": ["demo"]},
    ],
)
async def test_malformed_messages_leave_active_operations_running_at_the_limit(
    http_client_class: type[HttpClient], message: dict[str, object]
):
    test_client = http_client_class(schema, max_subscriptions_per_connection=2)
    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}
        for id in ("demo", "other"):
            await ws.send_legacy_message(
                {
                    "type": "start",
                    "id": id,
                    "payload": {
                        "query": 'subscription { yieldOnceAndWait(message: "Hi") }'
                    },
                }
            )
            data_message = await ws.receive_json(timeout=2)
            assert (data_message["type"], data_message["id"]) == ("data", id)

        await ws.send_json(message)
        # This response is a barrier. The malformed message must neither respond
        # with a limit error nor cancel either of the existing operations.
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "control",
                "payload": {"query": "subscription { listener }"},
            }
        )
        assert await ws.receive_json(timeout=2) == {
            "type": "error",
            "id": "control",
            "payload": {"message": "Subscription limit reached"},
        }
        assert Subscription.active_infinity_subscriptions == 2

        for id in ("demo", "other"):
            await ws.send_legacy_message({"type": "stop", "id": id})
            assert await ws.receive_json(timeout=2) == {"type": "complete", "id": id}
        assert Subscription.active_infinity_subscriptions == 0

        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "demo",
                "payload": {"query": 'subscription { echo(message: "reused") }'},
            }
        )
        message = await ws.receive_json(timeout=2)
        assert message["payload"]["data"] == {"echo": "reused"}
        assert await ws.receive_json(timeout=2) == {"type": "complete", "id": "demo"}


@pytest.mark.parametrize(
    "message",
    [
        [],
        "start",
        1,
        True,
        None,
        {},
        {"type": None},
        {"type": ["start"]},
        {"type": "start", "id": "1"},
        {"type": "start", "payload": {"query": "{ hello }"}},
        {"type": "start", "id": False, "payload": {"query": "{ hello }"}},
        {"type": "start", "id": ["1"], "payload": {"query": "{ hello }"}},
        {"type": "start", "id": "1", "payload": "{ hello }"},
        {"type": "start", "id": "1", "payload": None},
        {"type": "start", "id": "1", "payload": {"query": None}},
        {
            "type": "start",
            "id": "1",
            "payload": {"query": "{ hello }", "variables": ["nope"]},
        },
        {
            "type": "start",
            "id": "1",
            "payload": {"query": "{ hello }", "variables": "nope"},
        },
        {
            "type": "start",
            "id": "1",
            "payload": {"query": "{ hello }", "operationName": ["nope"]},
        },
        {"type": "stop"},
        {"type": "stop", "id": None},
        {"type": "stop", "id": False},
        {"type": "stop", "id": ["1"]},
    ],
)
@pytest.mark.parametrize("initialized", [False, True])
async def test_malformed_messages_are_ignored(
    ws_raw: WebSocketClient, message: object, initialized: bool
):
    ws = ws_raw
    if initialized:
        await ws.send_legacy_message({"type": "connection_init"})
        assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}

    await ws.send_text(json.dumps(message))

    if not initialized:
        await ws.send_legacy_message({"type": "connection_init"})
        assert await ws.receive_json(timeout=2) == {"type": "connection_ack"}

    # the handler survived: a valid operation still works
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": 'subscription { echo(message: "Hi") }',
                "variables": None,
                "operationName": None,
            },
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["payload"]["data"] == {"echo": "Hi"}

    await ws.send_legacy_message({"type": "stop", "id": "demo"})
    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"


@pytest.mark.parametrize(
    "message",
    [
        {"type": "start", "id": "1"},
        {"type": "start", "id": ["1"], "payload": {"query": "{ hello }"}},
        {"type": "start", "id": "1", "payload": "{ hello }"},
    ],
)
async def test_malformed_start_before_connection_init_is_ignored(
    ws_raw: WebSocketClient, message
):
    await ws_raw.send_legacy_message(message)

    # The malformed start is ignored, so the socket stays open and the
    # normal handshake still works.
    await ws_raw.send_legacy_message({"type": "connection_init"})
    ack = await ws_raw.receive_json()
    assert ack["type"] == "connection_ack"
    assert not ws_raw.closed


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
            "type": "start",
            "id": "demo",
            "payload": {
                "query": """
                    subscription Subscription1 { echo(message: "Hi1") }
                    subscription Subscription2 { echo(message: "Hi2") }
                """,
                **extra_payload,
            },
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] == {"echo": expected_message}

    await ws.send_legacy_message({"type": "stop", "id": "demo"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"


@pytest.mark.parametrize(
    ("operation_name"),
    ["", "Subscription2"],
)
async def test_invalid_operation_selection(ws: WebSocketClient, operation_name):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": """
                    subscription Subscription1 { echo(message: "Hi1") }
                """,
                "operationName": operation_name,
            },
        }
    )

    error_message: ErrorMessage = await ws.receive_json()
    assert error_message["type"] == "error"
    assert error_message["id"] == "demo"
    assert error_message["payload"] == {
        "message": f'Unknown operation named "{operation_name}".'
    }


async def test_operation_selection_without_operations(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": """
                    fragment Fragment1 on Query { __typename }
                """,
            },
        }
    )

    error_message: ErrorMessage = await ws.receive_json()
    assert error_message["type"] == "error"
    assert error_message["id"] == "demo"
    assert error_message["payload"] == {"message": "Can't get GraphQL operation type"}


async def test_connections_are_accepted_by_default(ws_raw: WebSocketClient):
    await ws_raw.send_legacy_message({"type": "connection_init"})
    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws_raw.close()
    assert ws_raw.closed


async def test_setting_a_connection_ack_payload(ws_raw: WebSocketClient):
    await ws_raw.send_legacy_message(
        {
            "type": "connection_init",
            "payload": {"test-accept": True, "ack-payload": {"token": "secret"}},
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {
        "type": "connection_ack",
        "payload": {"token": "secret"},
    }

    await ws_raw.close()
    assert ws_raw.closed


async def test_connection_ack_payload_may_be_unset(ws_raw: WebSocketClient):
    await ws_raw.send_legacy_message(
        {
            "type": "connection_init",
            "payload": {"test-accept": True},
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws_raw.close()
    assert ws_raw.closed


async def test_a_connection_ack_payload_of_none_is_treated_as_unset(
    ws_raw: WebSocketClient,
):
    await ws_raw.send_legacy_message(
        {
            "type": "connection_init",
            "payload": {"test-accept": True, "ack-payload": None},
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws_raw.close()
    assert ws_raw.closed


async def test_rejecting_connection_results_in_error_message_and_socket_closure(
    ws_raw: WebSocketClient,
):
    await ws_raw.send_legacy_message(
        {"type": "connection_init", "payload": {"test-reject": True}}
    )

    connection_error_message: ConnectionErrorMessage = await ws_raw.receive_json()
    assert connection_error_message == {"type": "connection_error", "payload": {}}

    await ws_raw.receive(timeout=2)
    assert ws_raw.closed
    assert ws_raw.close_code == 1011
    assert not ws_raw.close_reason


async def test_rejecting_connection_with_custom_connection_error_payload(
    ws_raw: WebSocketClient,
):
    await ws_raw.send_legacy_message(
        {
            "type": "connection_init",
            "payload": {"test-reject": True, "err-payload": {"custom": "error"}},
        }
    )

    connection_error_message: ConnectionErrorMessage = await ws_raw.receive_json()
    assert connection_error_message == {
        "type": "connection_error",
        "payload": {"custom": "error"},
    }

    await ws_raw.receive(timeout=2)
    assert ws_raw.closed
    assert ws_raw.close_code == 1011
    assert not ws_raw.close_reason


async def test_connection_init_timeout(http_client_class: type[HttpClient]):
    """Like on graphql-transport-ws, a connection that does not send
    connection_init in time is closed with 4408."""
    test_client = http_client_class(
        schema, connection_init_wait_timeout=timedelta(seconds=0)
    )

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.receive(timeout=2)
        assert ws.closed
        assert ws.close_code == 4408
        assert ws.close_reason == "Connection initialisation timeout"


async def test_connection_init_cancels_the_timeout(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": "subscription { debug { isConnectionInitTimeoutTaskDone } }"
            },
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["payload"]["data"] == {
        "debug": {"isConnectionInitTimeoutTaskDone": True}
    }

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"


async def test_repeated_connection_init_is_ignored(ws_raw: WebSocketClient):
    """A repeated connection_init must not replace the connection params,
    call on_ws_connect again or start another keep-alive task."""
    ws = ws_raw

    await ws.send_legacy_message(
        {"type": "connection_init", "payload": {"strawberry": "rocks"}}
    )
    connection_ack_message: ConnectionAckMessage = await ws.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    # on_ws_connect would reject this payload if it ran again
    await ws.send_legacy_message(
        {"type": "connection_init", "payload": {"test-reject": True}}
    )
    # and a first connection_init with this payload would close the connection
    await ws.send_legacy_message({"type": "connection_init", "payload": "rocks"})
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {"query": "subscription { connectionParams }"},
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["payload"]["data"] == {
        "connectionParams": {"strawberry": "rocks"}
    }
    assert not ws.closed


async def test_repeated_connection_init_does_not_add_keep_alives(
    http_client_class: type[HttpClient],
):
    # Each keep-alive task sends one "ka" as it starts, then none for 10 s.
    http_client = http_client_class(schema, keep_alive=True, keep_alive_interval=10)

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        for _ in range(5):
            await ws.send_legacy_message({"type": "connection_init"})
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "demo",
                "payload": {
                    "query": 'subscription { echo(message: "Hi", delay: 0.2) }'
                },
            }
        )

        message_types = []
        while not message_types or message_types[-1] != "complete":
            message = await ws.receive_json()
            message_types.append(message["type"])

        assert message_types.count("connection_ack") == 1
        assert message_types.count("ka") == 1

        await ws.send_legacy_message({"type": "connection_terminate"})


async def test_start_without_connection_init_is_rejected(
    ws_raw: WebSocketClient,
):
    """Sending a 'start' message without a prior 'connection_init' must be rejected.

    This ensures that the on_ws_connect authentication hook cannot be bypassed
    by skipping the connection_init handshake.
    """
    await ws_raw.send_legacy_message(
        {
            "type": "start",
            "id": "1",
            "payload": {
                "query": "subscription { listener }",
            },
        }
    )

    await ws_raw.receive(timeout=2)
    assert ws_raw.closed
    assert ws_raw.close_code == 4401
    assert ws_raw.close_reason == "Unauthorized"


async def test_context_can_be_modified_from_within_on_ws_connect(
    ws_raw: WebSocketClient,
):
    await ws_raw.send_legacy_message(
        {
            "type": "connection_init",
            "payload": {"test-modify": True},
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws_raw.receive_json()
    assert connection_ack_message == {"type": "connection_ack"}

    await ws_raw.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": "subscription { connectionParams }",
            },
        }
    )

    data_message: DataMessage = await ws_raw.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] == {
        "connectionParams": {"test-modify": True, "modified": True}
    }

    await ws_raw.close()
    assert ws_raw.closed


async def test_sends_keep_alive(http_client_class: type[HttpClient]):
    http_client = http_client_class(schema, keep_alive=True, keep_alive_interval=0.1)

    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "demo",
                "payload": {
                    "query": 'subscription { echo(message: "Hi", delay: 0.15) }',
                },
            }
        )

        ack_message: ConnectionAckMessage = await ws.receive_json()
        assert ack_message["type"] == "connection_ack"

        # we can't be sure how many keep-alives exactly we
        # get but they should be more than one.
        keepalive_count = 0
        while True:
            ka_or_data_message: (
                ConnectionKeepAliveMessage | DataMessage
            ) = await ws.receive_json()
            if ka_or_data_message["type"] == "ka":
                keepalive_count += 1
            else:
                break
        assert keepalive_count >= 1

        assert ka_or_data_message["type"] == "data"
        assert ka_or_data_message["id"] == "demo"
        assert ka_or_data_message["payload"]["data"] == {"echo": "Hi"}

        # Litestar's receive_json blocks the event loop, so asyncio.timeout can't
        # interrupt it; check a wall-clock deadline between frames instead.
        deadline = time.monotonic() + 5
        complete_message: CompleteMessage = await ws.receive_json()
        while complete_message["type"] == "ka":
            assert time.monotonic() < deadline, "no complete frame within 5s"
            complete_message = await ws.receive_json()
        assert complete_message["type"] == "complete"
        assert complete_message["id"] == "demo"

        await ws.send_legacy_message({"type": "connection_terminate"})


async def test_subscription_cancellation(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {"query": 'subscription { echo(message: "Hi", delay: 99) }'},
        }
    )

    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "debug1",
            "payload": {
                "query": "subscription { debug { numActiveResultHandlers } }",
            },
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "debug1"
    assert data_message["payload"]["data"] == {"debug": {"numActiveResultHandlers": 2}}

    complete_message1 = await ws.receive_json()
    assert complete_message1["type"] == "complete"
    assert complete_message1["id"] == "debug1"

    await ws.send_legacy_message({"type": "stop", "id": "demo"})

    complete_message2 = await ws.receive_json()
    assert complete_message2["type"] == "complete"
    assert complete_message2["id"] == "demo"

    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "debug2",
            "payload": {
                "query": "subscription { debug { numActiveResultHandlers} }",
            },
        }
    )

    data_message2 = await ws.receive_json()
    assert data_message2["type"] == "data"
    assert data_message2["id"] == "debug2"
    assert data_message2["payload"]["data"] == {"debug": {"numActiveResultHandlers": 1}}

    complete_message3: CompleteMessage = await ws.receive_json()
    assert complete_message3["type"] == "complete"
    assert complete_message3["id"] == "debug2"


async def test_subscription_errors(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {"query": 'subscription { error(message: "TEST ERR") }'},
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] is None

    assert "errors" in data_message["payload"]
    assert data_message["payload"]["errors"] is not None
    assert len(data_message["payload"]["errors"]) == 1

    assert "path" in data_message["payload"]["errors"][0]
    assert data_message["payload"]["errors"][0]["path"] == ["error"]

    assert "message" in data_message["payload"]["errors"][0]
    assert data_message["payload"]["errors"][0]["message"] == "TEST ERR"

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"


async def test_subscription_exceptions(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {"query": 'subscription { exception(message: "TEST EXC") }'},
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] is None

    assert "errors" in data_message["payload"]
    assert data_message["payload"]["errors"] is not None
    assert data_message["payload"]["errors"] == [{"message": "TEST EXC"}]

    await ws.send_legacy_message({"type": "stop", "id": "demo"})
    complete_message = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"


async def test_subscription_field_error(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "invalid-field",
            "payload": {"query": "subscription { notASubscriptionField }"},
        }
    )

    error_message: ErrorMessage = await ws.receive_json()
    assert error_message["type"] == "error"
    assert error_message["id"] == "invalid-field"
    assert error_message["payload"] == {
        "locations": [{"line": 1, "column": 16}],
        "message": (
            "Cannot query field 'notASubscriptionField' on type 'Subscription'."
        ),
    }


async def test_subscription_syntax_error(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "syntax-error",
            "payload": {"query": "subscription { example "},
        }
    )

    error_message: ErrorMessage = await ws.receive_json()
    assert error_message["type"] == "error"
    assert error_message["id"] == "syntax-error"
    assert error_message["payload"] == {
        "locations": [{"line": 1, "column": 24}],
        "message": "Syntax Error: Expected Name, found <EOF>.",
    }


async def test_non_text_ws_messages_result_in_socket_closure(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_bytes(
        json.dumps(ConnectionInitMessage({"type": "connection_init"})).encode()
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 1002
    assert ws.close_reason == "WebSocket message type must be text"


async def test_non_json_ws_messages_are_ignored(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_text("NOT VALID JSON")
    await ws.send_legacy_message({"type": "connection_init"})

    connection_ack_message: ConnectionAckMessage = await ws.receive_json()
    assert connection_ack_message["type"] == "connection_ack"

    await ws.send_text("NOT VALID JSON")
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": 'subscription { echo(message: "Hi") }',
            },
        }
    )

    data_message = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] == {"echo": "Hi"}

    await ws.send_text("NOT VALID JSON")
    await ws.send_legacy_message({"type": "stop", "id": "demo"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"

    await ws.send_text("NOT VALID JSON")
    await ws.send_legacy_message({"type": "connection_terminate"})
    await ws.receive(timeout=2)  # receive close
    assert ws.closed


async def test_ws_message_frame_types_cannot_be_mixed(ws_raw: WebSocketClient):
    ws = ws_raw

    await ws.send_legacy_message({"type": "connection_init"})

    connection_ack_message: ConnectionAckMessage = await ws.receive_json()
    assert connection_ack_message["type"] == "connection_ack"

    await ws.send_bytes(
        json.dumps(
            StartMessage(
                {
                    "type": "start",
                    "id": "demo",
                    "payload": {
                        "query": 'subscription { echo(message: "Hi") }',
                    },
                }
            )
        ).encode()
    )

    await ws.receive(timeout=2)
    assert ws.closed
    assert ws.close_code == 1002
    assert ws.close_reason == "WebSocket message type must be text"


async def test_unknown_protocol_messages_are_ignored(ws_raw: WebSocketClient):
    ws = ws_raw
    await ws.send_json({"type": "NotAProtocolMessage"})
    await ws.send_legacy_message({"type": "connection_init"})

    await ws.send_json({"type": "NotAProtocolMessage"})
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": 'subscription { echo(message: "Hi") }',
            },
        }
    )

    connection_ack_message: ConnectionAckMessage = await ws.receive_json()
    assert connection_ack_message["type"] == "connection_ack"

    data_message = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] == {"echo": "Hi"}

    await ws.send_json({"type": "NotAProtocolMessage"})
    await ws.send_legacy_message({"type": "stop", "id": "demo"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"

    await ws.send_json({"type": "NotAProtocolMessage"})
    await ws.send_legacy_message({"type": "connection_terminate"})

    # make sure the WebSocket is disconnected now
    await ws.receive(timeout=2)  # receive close
    assert ws.closed


async def test_custom_context(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": "subscription { context }",
            },
        }
    )

    data_message: DataMessage = await ws.receive_json()
    assert data_message["type"] == "data"
    assert data_message["id"] == "demo"
    assert data_message["payload"]["data"] == {"context": "a value from context"}

    await ws.send_legacy_message({"type": "stop", "id": "demo"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"


async def test_resolving_enums(ws: WebSocketClient):
    await ws.send_legacy_message(
        {
            "type": "start",
            "id": "demo",
            "payload": {
                "query": "subscription { flavors }",
            },
        }
    )

    data_message1: DataMessage = await ws.receive_json()
    assert data_message1["type"] == "data"
    assert data_message1["id"] == "demo"
    assert data_message1["payload"]["data"] == {"flavors": "VANILLA"}

    data_message2: DataMessage = await ws.receive_json()
    assert data_message2["type"] == "data"
    assert data_message2["id"] == "demo"
    assert data_message2["payload"]["data"] == {"flavors": "STRAWBERRY"}

    data_message3: DataMessage = await ws.receive_json()
    assert data_message3["type"] == "data"
    assert data_message3["id"] == "demo"
    assert data_message3["payload"]["data"] == {"flavors": "CHOCOLATE"}

    await ws.send_legacy_message({"type": "stop", "id": "demo"})

    complete_message: CompleteMessage = await ws.receive_json()
    assert complete_message["type"] == "complete"
    assert complete_message["id"] == "demo"


async def test_task_cancellation_separation(http_client: HttpClient):
    # The tasks of the server are only visible when it runs in the event loop of
    # the test, as it does with aiohttp.
    try:
        from tests.http.clients.aiohttp import AioHttpClient

        aio = isinstance(http_client, AioHttpClient)
    except ImportError:
        aio = False

    def get_result_handler_tasks():
        return [
            task
            for task in asyncio.all_tasks()
            if "BaseGraphQLWSHandler.handle_async_results" in repr(task)
        ]

    connection1 = http_client.ws_connect("/graphql", protocols=[GRAPHQL_WS_PROTOCOL])
    connection2 = http_client.ws_connect("/graphql", protocols=[GRAPHQL_WS_PROTOCOL])

    async with connection1 as ws1, connection2 as ws2:
        start_message: StartMessage = {
            "type": "start",
            "id": "demo",
            "payload": {"query": 'subscription { yieldOnceAndWait(message: "Hi") }'},
        }

        # 0 active result handler tasks
        if aio:
            assert len(get_result_handler_tasks()) == 0

        await ws1.send_legacy_message({"type": "connection_init"})
        await ws1.send_legacy_message(start_message)
        await ws1.receive_json()  # ack
        await ws1.receive_json()  # data

        # 1 active result handler tasks
        if aio:
            assert len(get_result_handler_tasks()) == 1

        await ws2.send_legacy_message({"type": "connection_init"})
        await ws2.send_legacy_message(start_message)
        await ws2.receive_json()
        await ws2.receive_json()

        # 2 active result handler tasks
        if aio:
            assert len(get_result_handler_tasks()) == 2

        await ws1.send_legacy_message({"type": "stop", "id": "demo"})
        await ws1.receive_json()  # complete

        # 1 active result handler tasks, once the stopped one finishes
        if aio:
            await wait_until(lambda: len(get_result_handler_tasks()) == 1)

        await ws2.send_legacy_message({"type": "stop", "id": "demo"})
        await ws2.receive_json()  # complete

        # 0 active result handler tasks, once the stopped one finishes
        if aio:
            await wait_until(lambda: len(get_result_handler_tasks()) == 0)

        await ws1.send_legacy_message(
            {
                "type": "start",
                "id": "debug1",
                "payload": {
                    "query": "subscription { debug { numActiveResultHandlers } }",
                },
            }
        )

        data_message: DataMessage = await ws1.receive_json()
        assert data_message["type"] == "data"
        assert data_message["id"] == "debug1"

        # The one active result handler is the one for this debug subscription
        assert data_message["payload"]["data"] == {
            "debug": {"numActiveResultHandlers": 1}
        }

        complete_message: CompleteMessage = await ws1.receive_json()
        assert complete_message["type"] == "complete"
        assert complete_message["id"] == "debug1"


async def test_injects_connection_params(http_client: HttpClient):
    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message(
            {
                "type": "connection_init",
                "payload": {"strawberry": "rocks"},
            }
        )
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "demo",
                "payload": {
                    "query": "subscription { connectionParams }",
                },
            }
        )

        connection_ack_message: ConnectionAckMessage = await ws.receive_json()
        assert connection_ack_message["type"] == "connection_ack"

        data_message: DataMessage = await ws.receive_json()
        assert data_message["type"] == "data"
        assert data_message["id"] == "demo"
        assert data_message["payload"]["data"] == {
            "connectionParams": {"strawberry": "rocks"}
        }

        await ws.send_legacy_message({"type": "stop", "id": "demo"})

        complete_message: CompleteMessage = await ws.receive_json()
        assert complete_message["type"] == "complete"
        assert complete_message["id"] == "demo"

        await ws.send_legacy_message({"type": "connection_terminate"})

        # make sure the WebSocket is disconnected now
        await ws.receive(timeout=2)  # receive close
        assert ws.closed


async def test_rejects_connection_params(http_client: HttpClient):
    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_json(
            {
                "type": "connection_init",
                "id": "demo",
                "payload": "gonna fail",
            }
        )

        connection_error_message: ConnectionErrorMessage = await ws.receive_json()
        assert connection_error_message["type"] == "connection_error"

        # make sure the WebSocket is disconnected now
        await ws.receive(timeout=2)  # receive close
        assert ws.closed


@mock.patch.object(MyExtension, MyExtension.get_results.__name__, return_value={})
async def test_no_extensions_results_wont_send_extensions_in_payload(
    mock: mock.MagicMock, http_client: HttpClient
):
    async with http_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "demo",
                "payload": {
                    "query": 'subscription { echo(message: "Hi") }',
                },
            }
        )

        connection_ack_message = await ws.receive_json()
        assert connection_ack_message["type"] == "connection_ack"

        data_message: DataMessage = await ws.receive_json()
        mock.assert_called_once()
        assert data_message["type"] == "data"
        assert data_message["id"] == "demo"
        assert "extensions" not in data_message["payload"]

        await ws.send_legacy_message({"type": "stop", "id": "demo"})
        await ws.receive_json()


async def test_unexpected_client_disconnects_are_gracefully_handled(
    ws_raw: WebSocketClient,
):
    ws = ws_raw
    process_errors = mock.Mock()

    with mock.patch.object(Schema, "process_errors", process_errors):
        await ws.send_legacy_message({"type": "connection_init"})

        connection_ack_message: ConnectionAckMessage = await ws.receive_json()
        assert connection_ack_message["type"] == "connection_ack"

        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub1",
                "payload": {
                    "query": 'subscription { infinity(message: "Hi") }',
                },
            }
        )
        await ws.receive_json()
        assert Subscription.active_infinity_subscriptions == 1

        await ws.close()
        await wait_until(lambda: Subscription.active_infinity_subscriptions == 0)

        assert not process_errors.called


async def test_max_subscriptions_per_connection(http_client_class: type[HttpClient]):
    """Test that subscriptions beyond the limit are rejected with an error."""
    test_client = http_client_class(schema, max_subscriptions_per_connection=2)

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        response: ConnectionAckMessage = await ws.receive_json()
        assert response["type"] == "connection_ack"

        # First two subscriptions should succeed
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub1",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }',
                },
            }
        )
        data_message: DataMessage = await ws.receive_json()
        assert data_message["type"] == "data"
        assert data_message["id"] == "sub1"

        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub2",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }',
                },
            }
        )
        data_message = await ws.receive_json()
        assert data_message["type"] == "data"
        assert data_message["id"] == "sub2"

        # Third subscription should be rejected
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub3",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }',
                },
            }
        )
        error_message: ErrorMessage = await ws.receive_json()
        assert error_message["type"] == "error"
        assert error_message["id"] == "sub3"
        assert error_message["payload"] == {"message": "Subscription limit reached"}

        # Completing one should free a slot
        await ws.send_legacy_message({"type": "stop", "id": "sub1"})

        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub4",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }',
                },
            }
        )
        # The 'complete' for sub1 is always sent before sub4's first data message
        # (cleanup_operation awaits the cancelled task, which sends the complete).
        msg = await ws.receive_json()
        while msg.get("id") == "sub1":
            msg = await ws.receive_json()
        assert msg["type"] == "data"
        assert msg["id"] == "sub4"

        await ws.close()


async def test_reusing_operation_id_does_not_count_against_limit(
    http_client_class: type[HttpClient],
):
    """Reusing an existing operation ID should clean up the old subscription
    and not count against the subscription limit."""
    test_client = http_client_class(schema, max_subscriptions_per_connection=2)

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        response: ConnectionAckMessage = await ws.receive_json()
        assert response["type"] == "connection_ack"

        # Fill up to the limit
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub1",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }',
                },
            }
        )
        data_message: DataMessage = await ws.receive_json()
        assert data_message["type"] == "data"
        assert data_message["id"] == "sub1"

        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub2",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hi") }',
                },
            }
        )
        data_message = await ws.receive_json()
        assert data_message["type"] == "data"
        assert data_message["id"] == "sub2"

        # Reuse "sub1" — should clean up the old one, not hit the limit
        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub1",
                "payload": {
                    "query": 'subscription { yieldOnceAndWait(message: "Hello") }',
                },
            }
        )

        msg = await ws.receive_json()
        # skip any leftover messages from the old sub1
        while msg.get("id") == "sub1" and msg.get("type") == "complete":
            msg = await ws.receive_json()

        assert msg["type"] == "data"
        assert msg["id"] == "sub1"

        await ws.close()


async def test_completed_subscriptions_do_not_count_against_limit(
    http_client_class: type[HttpClient],
):
    """Subscriptions that complete on their own must release their slot,
    otherwise a client could hit the limit with operations that are no longer
    active."""
    test_client = http_client_class(schema, max_subscriptions_per_connection=2)

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        response: ConnectionAckMessage = await ws.receive_json()
        assert response["type"] == "connection_ack"

        # Each of these completes on its own after a single result, so the
        # third one must not be rejected even though the limit is 2.
        for operation_id in ("sub1", "sub2", "sub3"):
            await ws.send_legacy_message(
                {
                    "type": "start",
                    "id": operation_id,
                    "payload": {
                        "query": 'subscription { echo(message: "Hi") }',
                    },
                }
            )

            data_message: DataMessage = await ws.receive_json()
            assert data_message["type"] == "data"
            assert data_message["id"] == operation_id
            assert data_message["payload"]["data"] == {"echo": "Hi"}

            complete_message: CompleteMessage = await ws.receive_json()
            assert complete_message["type"] == "complete"
            assert complete_message["id"] == operation_id

        # Stopping an operation that already completed is a no-op and must
        # not affect the connection.
        await ws.send_legacy_message({"type": "stop", "id": "sub1"})

        await ws.send_legacy_message(
            {
                "type": "start",
                "id": "sub4",
                "payload": {
                    "query": 'subscription { echo(message: "Hi") }',
                },
            }
        )
        data_message = await ws.receive_json()
        assert data_message["type"] == "data"
        assert data_message["id"] == "sub4"

        complete_message = await ws.receive_json()
        assert complete_message["type"] == "complete"
        assert complete_message["id"] == "sub4"

        await ws.close()


async def test_failed_subscriptions_do_not_count_against_limit(
    http_client_class: type[HttpClient],
):
    """Operations that fail before execution (e.g. validation errors) must
    release their slot as well."""
    test_client = http_client_class(schema, max_subscriptions_per_connection=2)

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        response: ConnectionAckMessage = await ws.receive_json()
        assert response["type"] == "connection_ack"

        for operation_id in ("sub1", "sub2", "sub3"):
            await ws.send_legacy_message(
                {
                    "type": "start",
                    "id": operation_id,
                    "payload": {"query": "subscription { doesNotExist }"},
                }
            )

            error_message: ErrorMessage = await ws.receive_json()
            assert error_message["type"] == "error"
            assert error_message["id"] == operation_id
            assert error_message["payload"] != {"message": "Subscription limit reached"}

        await ws.close()


async def test_max_subscriptions_per_connection_disabled(
    http_client_class: type[HttpClient],
):
    """Test that setting max_subscriptions_per_connection to None disables the limit."""
    test_client = http_client_class(schema, max_subscriptions_per_connection=None)

    async with test_client.ws_connect(
        "/graphql", protocols=[GRAPHQL_WS_PROTOCOL]
    ) as ws:
        await ws.send_legacy_message({"type": "connection_init"})
        response: ConnectionAckMessage = await ws.receive_json()
        assert response["type"] == "connection_ack"

        # Should be able to create many subscriptions without limit
        for i in range(5):
            await ws.send_legacy_message(
                {
                    "type": "start",
                    "id": f"sub{i}",
                    "payload": {
                        "query": 'subscription { yieldOnceAndWait(message: "Hi") }',
                    },
                }
            )
            data_message: DataMessage = await ws.receive_json()
            assert data_message["type"] == "data"
            assert data_message["id"] == f"sub{i}"

        for i in range(5):
            await ws.send_legacy_message({"type": "stop", "id": f"sub{i}"})
        await ws.close()
