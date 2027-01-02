import json
from datetime import UTC, datetime, timedelta, timezone
from http.cookies import SimpleCookie

import pytest

import strawberry
from strawberry.http.temporal_response import TemporalResponse
from strawberry.subscriptions import GRAPHQL_SSE_PROTOCOL


def _parse_cookie(header: str) -> SimpleCookie:
    parsed = SimpleCookie()
    parsed.load(header)
    return parsed


def _make_cookie_schema() -> strawberry.Schema:
    @strawberry.type
    class Query:
        @strawberry.field
        def set_cookies(self, info: strawberry.Info) -> str:
            response: TemporalResponse = info.context["response"]
            response.headers["X-Custom"] = "ok"
            response.set_cookie("a", "1", httponly=True)
            response.set_cookie("b", "2", secure=True, samesite="strict")
            return "done"

        @strawberry.field
        def set_single_cookie(self, info: strawberry.Info) -> str:
            response: TemporalResponse = info.context["response"]
            response.set_cookie("only", "yes", path="/api")
            return "done"

    return strawberry.Schema(query=Query)


def test_set_cookie_defaults_and_multiple_cookies():
    response = TemporalResponse()
    response.headers["X-Test"] = "1"
    response.set_cookie("session", "abc")
    response.set_cookie(
        "prefs",
        "dark",
        max_age=0,
        path="/app",
        domain="example.com",
        secure=True,
        httponly=True,
        samesite="none",
    )

    assert response.headers == {"X-Test": "1"}
    assert len(response.cookies) == 2

    first = _parse_cookie(response.cookies[0])["session"]
    assert first.value == "abc"
    assert first["path"] == "/"
    assert first["samesite"] == "Lax"

    second = _parse_cookie(response.cookies[1])["prefs"]
    assert second.value == "dark"
    assert second["max-age"] == "0"
    assert second["path"] == "/app"
    assert second["domain"] == "example.com"
    assert second["secure"] is True
    assert second["httponly"] is True
    assert second["samesite"] == "None"


def test_set_cookie_empty_value_and_no_samesite_or_path():
    response = TemporalResponse()
    response.set_cookie("empty", value="", path=None, samesite=None)

    assert "Path=" not in response.cookies[0]
    assert "SameSite=" not in response.cookies[0]
    assert _parse_cookie(response.cookies[0])["empty"].value == ""


@pytest.mark.parametrize(
    ("expires", "expected_fragment"),
    [
        (
            datetime(2027, 1, 1, 12, 0, tzinfo=UTC),
            "Fri, 01 Jan 2027 12:00:00 GMT",
        ),
        (
            datetime(2027, 1, 1, 12, 0),
            "Fri, 01 Jan 2027 12:00:00 GMT",
        ),
        (
            datetime(2027, 1, 1, 14, 0, tzinfo=timezone(timedelta(hours=2))),
            "Fri, 01 Jan 2027 12:00:00 GMT",
        ),
        ("Wed, 01 Jan 2027 12:00:00 GMT", "Wed, 01 Jan 2027 12:00:00 GMT"),
        (60, "expires="),
    ],
)
def test_set_cookie_expires_variants(expires, expected_fragment):
    response = TemporalResponse()
    response.set_cookie("token", "val", expires=expires)

    assert expected_fragment in response.cookies[0]


def test_set_cookie_rejects_invalid_samesite():
    response = TemporalResponse()
    with pytest.raises(ValueError, match="samesite"):
        response.set_cookie("token", "val", samesite="invalid")  # type: ignore[arg-type]


@pytest.mark.sanic
async def test_sanic_preserves_multiple_set_cookie_headers():
    from sanic import Sanic

    from strawberry.sanic.views import GraphQLView

    app = Sanic("test_temporal_response_cookies")
    app.add_route(GraphQLView.as_view(schema=_make_cookie_schema()), "/graphql")

    _request, response = await app.asgi_client.post(
        "/graphql", json={"query": "{ setCookies }"}
    )

    assert response.status_code == 200
    assert response.json == {"data": {"setCookies": "done"}}
    assert response.headers["x-custom"] == "ok"
    set_cookies = response.headers.get_list("set-cookie")
    assert len(set_cookies) == 2
    assert _parse_cookie(set_cookies[0])["a"].value == "1"
    assert _parse_cookie(set_cookies[0])["a"]["httponly"] is True
    assert _parse_cookie(set_cookies[1])["b"].value == "2"
    assert _parse_cookie(set_cookies[1])["b"]["secure"] is True
    assert _parse_cookie(set_cookies[1])["b"]["samesite"] == "Strict"


@pytest.mark.sanic
async def test_sanic_streaming_preserves_multiple_set_cookie_headers():
    from collections.abc import AsyncGenerator

    from sanic import Sanic
    from sanic.request import Request

    from strawberry.sanic.views import GraphQLView

    @strawberry.type
    class Query:
        hello: str = "world"

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def ping(self) -> AsyncGenerator[str, None]:
            yield "pong"

    class CookieGraphQLView(GraphQLView):
        async def get_context(self, request: Request, response: TemporalResponse):
            response.set_cookie("a", "1")
            response.set_cookie("b", "2")
            return await super().get_context(request, response)

    app = Sanic("test_temporal_response_stream_cookies")
    app.add_route(
        CookieGraphQLView.as_view(
            schema=strawberry.Schema(query=Query, subscription=Subscription),
            subscription_protocols=[GRAPHQL_SSE_PROTOCOL],
        ),
        "/graphql",
    )

    _request, response = await app.asgi_client.post(
        "/graphql",
        json={"query": "subscription { ping }"},
        headers={"accept": "text/event-stream"},
    )

    assert response.status_code == 200
    set_cookies = response.headers.get_list("set-cookie")
    assert len(set_cookies) == 2
    assert _parse_cookie(set_cookies[0])["a"].value == "1"
    assert _parse_cookie(set_cookies[1])["b"].value == "2"


@pytest.mark.chalice
def test_chalice_sets_single_and_multiple_cookies_and_merges_existing_header():
    from chalice.app import Chalice
    from chalice.test import Client

    from strawberry.chalice.views import GraphQLView

    app = Chalice(app_name="test_temporal_response_cookies")
    view = GraphQLView(schema=_make_cookie_schema())

    @app.route("/graphql", methods=["POST"], content_types=["application/json"])
    def handle_graphql():
        assert app.current_request is not None
        return view.execute_request(app.current_request)

    with Client(app) as client:
        single = client.http.post(
            "/graphql",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"query": "{ setSingleCookie }"}),
        )
        assert single.status_code == 200
        assert single.headers["Set-Cookie"] == "only=yes; Path=/api; SameSite=Lax"

        multiple = client.http.post(
            "/graphql",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"query": "{ setCookies }"}),
        )
        assert multiple.status_code == 200
        assert multiple.headers["X-Custom"] == "ok"
        assert isinstance(multiple.headers["Set-Cookie"], list)
        assert len(multiple.headers["Set-Cookie"]) == 2
        assert _parse_cookie(multiple.headers["Set-Cookie"][0])["a"].value == "1"
        assert _parse_cookie(multiple.headers["Set-Cookie"][1])["b"].value == "2"

    # Verify manual Set-Cookie in headers is merged with set_cookie() values.
    sub_response = TemporalResponse(headers={"set-cookie": "manual=1; Path=/"})
    sub_response.set_cookie("auto", "2")
    merged = view.create_response({"data": {"ok": True}}, sub_response)
    assert merged.headers["Set-Cookie"] == [
        "manual=1; Path=/",
        "auto=2; Path=/; SameSite=Lax",
    ]


@pytest.mark.channels
@pytest.mark.parametrize(
    "consumer_name", ["GraphQLHTTPConsumer", "SyncGraphQLHTTPConsumer"]
)
async def test_channels_preserves_multiple_set_cookie_headers(consumer_name):
    from channels.testing import HttpCommunicator

    import strawberry.channels

    consumer_class = getattr(strawberry.channels, consumer_name)
    communicator = HttpCommunicator(
        consumer_class.as_asgi(schema=_make_cookie_schema()),
        "POST",
        "/graphql",
        body=json.dumps({"query": "{ setCookies }"}).encode(),
        headers=[(b"content-type", b"application/json")],
    )

    response = await communicator.get_response()

    assert response["status"] == 200
    assert json.loads(response["body"]) == {"data": {"setCookies": "done"}}
    assert (b"X-Custom", b"ok") in response["headers"]
    set_cookies = [
        value.decode("latin-1")
        for key, value in response["headers"]
        if key.lower() == b"set-cookie"
    ]
    assert len(set_cookies) == 2
    assert _parse_cookie(set_cookies[0])["a"].value == "1"
    assert _parse_cookie(set_cookies[1])["b"].value == "2"


@pytest.mark.channels
async def test_channels_streaming_preserves_multiple_set_cookie_headers():
    from collections.abc import AsyncGenerator

    from channels.testing import HttpCommunicator

    from strawberry.channels import GraphQLHTTPConsumer
    from strawberry.channels.handlers.http_handler import ChannelsRequest

    @strawberry.type
    class Query:
        hello: str = "world"

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def ping(self) -> AsyncGenerator[str, None]:
            yield "pong"

    class CookieConsumer(GraphQLHTTPConsumer):
        async def get_context(
            self, request: ChannelsRequest, response: TemporalResponse
        ):
            response.set_cookie("a", "1")
            response.set_cookie("b", "2")
            return await super().get_context(request, response)

    communicator = HttpCommunicator(
        CookieConsumer.as_asgi(
            schema=strawberry.Schema(query=Query, subscription=Subscription),
            subscription_protocols=[GRAPHQL_SSE_PROTOCOL],
        ),
        "POST",
        "/graphql",
        body=json.dumps({"query": "subscription { ping }"}).encode(),
        headers=[
            (b"content-type", b"application/json"),
            (b"accept", b"text/event-stream"),
        ],
    )

    response = await communicator.get_response()

    assert response["status"] == 200
    set_cookies = [
        value.decode("latin-1")
        for key, value in response["headers"]
        if key.lower() == b"set-cookie"
    ]
    assert len(set_cookies) == 2
    assert _parse_cookie(set_cookies[0])["a"].value == "1"
    assert _parse_cookie(set_cookies[1])["b"].value == "2"
