import json
from collections.abc import AsyncGenerator

from strawberry.http.base import BaseView
from strawberry.http.streaming import (
    MultipartSubscriptionTransport,
    MultipartTransport,
    SSETransport,
)
from strawberry.subscriptions import MULTIPART_SUBSCRIPTION_PROTOCOL


def test_compact_json_preserves_stream_framing() -> None:
    view = BaseView()

    def encode(data: object) -> str:
        encoded = view.encode_json(data)
        assert isinstance(encoded, str)
        return encoded

    payload = {"data": {"message": "café\n🍓"}}
    encoded = r'{"data":{"message":"caf\u00e9\n\ud83c\udf53"}}'
    multipart = MultipartTransport()
    subscription = MultipartSubscriptionTransport()
    sse = SSETransport()

    assert multipart.encode_multipart_data(payload, encode) == (
        "\r\nContent-Type: application/json; charset=utf-8\r\n"
        f"Content-Length: {len(encoded.encode())}\r\n\r\n{encoded}\r\n---"
    )
    wrapped = '{"payload":' + encoded + "}"
    assert subscription.encode_next(payload, encode) == (
        "\r\nContent-Type: application/json; charset=utf-8\r\n"
        f"Content-Length: {len(wrapped.encode())}\r\n\r\n{wrapped}\r\n--graphql"
    )
    assert sse.encode_next(payload, encode) == f"event: next\r\ndata: {encoded}\r\n\r\n"
    assert sse.encode_complete() == "event: complete\r\ndata: \r\n\r\n"
    assert sse.heartbeat_message(encode) == ": ping\r\n\r\n"


def test_multipart_transport_encode_multipart_data_uses_utf8_byte_length() -> None:
    encoded_json = json.dumps({"value": "\u00e9"}, ensure_ascii=False)
    transport = MultipartTransport()

    data = transport.encode_multipart_data({"value": "\u00e9"}, lambda _: encoded_json)

    assert f"Content-Length: {len(encoded_json.encode())}\r\n" in data


async def test_multipart_transport_streams_data() -> None:
    transport = MultipartTransport()

    async def data() -> AsyncGenerator[object, None]:
        yield {"data": {"ok": True}}

    stream = transport.stream(data, json.dumps)

    result = [chunk async for chunk in stream()]

    assert transport.headers == {"Content-Type": 'multipart/mixed; boundary="-"'}
    assert result[0] == "---"
    assert '"data": {"ok": true}' in result[1]
    assert result[-1] == "--\r\n"


def test_multipart_subscription_transport_accepts_content_type() -> None:
    transport = MultipartSubscriptionTransport()

    assert transport.accepts_content_type(
        "multipart/mixed",
        {"boundary": "graphql", "subscriptionspec": "1.0,application/json"},
    )
    assert transport.accepts_content_type(
        "multipart/mixed",
        {"subscriptionspec": '"1.0",application/json'},
    )
    assert not transport.accepts_content_type(
        "multipart/mixed",
        {"boundary": "other", "subscriptionspec": "1.0,application/json"},
    )
    assert not transport.accepts_content_type(
        "application/json",
        {"subscriptionspec": "1.0,application/json"},
    )


def test_multipart_subscription_transport_accepts_header() -> None:
    transport = MultipartSubscriptionTransport()

    assert transport.accepts(
        "multipart/mixed;boundary=graphql;subscriptionSpec=1.0,application/json"
    )
    assert transport.accepts(
        "multipart/mixed;subscriptionSpec=1.0;boundary=graphql,application/json"
    )
    assert transport.accepts(
        'multipart/mixed;subscriptionSpec=1.0;boundary="graphql", application/json'
    )
    assert transport.accepts(
        "application/json, multipart/mixed;boundary=graphql;subscriptionSpec=1.0"
    )
    assert not transport.accepts("application/json, text/event-stream")
    assert not transport.accepts("")
    assert not transport.accepts(", ,")


def test_multipart_subscription_transport_accepts_custom_separator() -> None:
    transport = MultipartSubscriptionTransport(separator="custom")

    assert transport.accepts(
        "multipart/mixed;boundary=custom;subscriptionSpec=1.0,application/json"
    )
    assert transport.accepts(
        "application/json, multipart/mixed;subscriptionSpec=1.0;boundary=custom"
    )
    assert not transport.accepts(
        "multipart/mixed;boundary=graphql;subscriptionSpec=1.0,application/json"
    )
    assert transport.accepts_content_type(
        "multipart/mixed",
        {"boundary": "custom", "subscriptionspec": "1.0"},
    )
    assert not transport.accepts_content_type(
        "multipart/mixed",
        {"boundary": "graphql", "subscriptionspec": "1.0"},
    )

    comma_transport = MultipartSubscriptionTransport(separator="a,b")
    assert comma_transport.accepts(
        'multipart/mixed;boundary="a,b";subscriptionSpec="1.0", application/json'
    )

    escaped_transport = MultipartSubscriptionTransport(separator='a"b')
    assert escaped_transport.accepts(
        r'multipart/mixed;boundary="a\"b";subscriptionSpec="1.0", application/json'
    )


def test_multipart_subscription_transport_splits_after_escaped_quote() -> None:
    transport = MultipartSubscriptionTransport()

    # If the escaped quote flipped the quote state, the comma would stay unsplit
    # and the whole value would parse as a single `text/plain` range.
    assert transport.accepts(
        r'text/plain;x="a\"b", multipart/mixed;boundary=graphql;subscriptionSpec=1.0'
    )


def test_multipart_subscription_transport_honors_q_zero() -> None:
    transport = MultipartSubscriptionTransport()

    assert not transport.accepts(
        "multipart/mixed;boundary=graphql;subscriptionSpec=1.0;q=0"
    )
    assert not transport.accepts(
        "application/json, multipart/mixed;boundary=graphql;subscriptionSpec=1.0;q=0.0"
    )
    assert transport.accepts(
        "multipart/mixed;boundary=graphql;subscriptionSpec=1.0;q=0.5"
    )


def test_multipart_subscription_content_type_quotes_special_separator() -> None:
    assert MultipartSubscriptionTransport(separator="custom").headers == {
        "Content-Type": "multipart/mixed;boundary=custom;subscriptionSpec=1.0,application/json"
    }
    assert MultipartSubscriptionTransport(separator="a,b").headers == {
        "Content-Type": 'multipart/mixed;boundary="a,b";subscriptionSpec=1.0,application/json'
    }
    assert MultipartSubscriptionTransport(separator='a"b').headers == {
        "Content-Type": r'multipart/mixed;boundary="a\"b";subscriptionSpec=1.0,application/json'
    }


def test_multipart_subscription_transport_encodes_messages() -> None:
    transport = MultipartSubscriptionTransport(separator="custom")

    next_message = transport.encode_next({"data": {"ok": True}}, json.dumps)
    heartbeat_message = transport.heartbeat_message(json.dumps)

    assert transport.headers == {
        "Content-Type": "multipart/mixed;boundary=custom;subscriptionSpec=1.0,application/json"
    }
    assert '"payload": {"data": {"ok": true}}' in next_message
    assert next_message.endswith("\r\n--custom")
    assert heartbeat_message.endswith("{}\r\n--custom")
    assert transport.encode_complete() == "\r\n--custom--\r\n"


def test_base_view_caches_stream_transport_map() -> None:
    class MockTransport(MultipartSubscriptionTransport):
        calls = 0

        def __init__(self) -> None:
            super().__init__()
            type(self).calls += 1

    class MockView(BaseView[object]):
        protocols = (MULTIPART_SUBSCRIPTION_PROTOCOL,)
        stream_transport_classes_by_protocol = {
            MULTIPART_SUBSCRIPTION_PROTOCOL: MockTransport,
        }

    view = MockView()

    transport = view._get_stream_transport("multipart-subscription")

    assert transport is view._get_stream_transport_from_headers(
        {
            "Accept": (
                "multipart/mixed;boundary=graphql;subscriptionSpec=1.0,application/json"
            )
        }
    )
    assert transport is view._get_stream_transport_from_content_type(
        "multipart/mixed",
        {"boundary": "graphql", "subscriptionspec": "1.0,application/json"},
    )
    assert MockTransport.calls == 1


def test_base_view_only_instantiates_enabled_stream_transports() -> None:
    class MockTransport(MultipartSubscriptionTransport):
        calls = 0

        def __init__(self) -> None:
            super().__init__()
            type(self).calls += 1

    class MockView(BaseView[object]):
        stream_transport_classes_by_protocol = {
            MULTIPART_SUBSCRIPTION_PROTOCOL: MockTransport,
        }

    view = MockView()

    assert view._get_stream_transport("multipart-subscription") is None
    assert (
        view._get_stream_transport_from_headers(
            {
                "Accept": (
                    "multipart/mixed;boundary=graphql;subscriptionSpec=1.0,application/json"
                )
            }
        )
        is None
    )
    assert MockTransport.calls == 0
