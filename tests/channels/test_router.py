import json
from io import BytesIO
from unittest import mock

import pytest
from channels.testing import HttpCommunicator

from strawberry.subscriptions import (
    GRAPHQL_SSE_PROTOCOL,
    GRAPHQL_TRANSPORT_WS_PROTOCOL,
    GRAPHQL_WS_PROTOCOL,
)
from tests.http.clients.channels import create_multipart_request_body
from tests.views.schema import schema


def _fake_asgi():
    return lambda: None


@mock.patch("strawberry.channels.router.GraphQLHTTPConsumer.as_asgi")
@mock.patch("strawberry.channels.router.GraphQLWSConsumer.as_asgi")
@pytest.mark.parametrize("pattern", ["^graphql", "^foo"])
def test_included_paths(ws_asgi: mock.Mock, http_asgi: mock.Mock, pattern: str):
    from strawberry.channels.router import GraphQLProtocolTypeRouter

    http_ret = _fake_asgi()
    http_asgi.return_value = http_ret

    ws_ret = _fake_asgi()
    ws_asgi.return_value = ws_ret

    protocols = (
        GRAPHQL_TRANSPORT_WS_PROTOCOL,
        GRAPHQL_WS_PROTOCOL,
        GRAPHQL_SSE_PROTOCOL,
    )
    router = GraphQLProtocolTypeRouter(
        schema,
        url_pattern=pattern,
        subscription_protocols=protocols,
    )
    assert set(router.application_mapping) == {"http", "websocket"}
    http_asgi.assert_called_once_with(
        schema=schema,
        subscription_protocols=protocols,
        multipart_uploads_enabled=False,
    )
    ws_asgi.assert_called_once_with(
        schema=schema,
        subscription_protocols=protocols,
        allowed_origins=(),
    )

    assert len(router.application_mapping["http"].routes) == 1
    http_route = router.application_mapping["http"].routes[0]
    assert http_route.pattern._regex == pattern
    assert http_route.callback is http_ret

    assert len(router.application_mapping["websocket"].routes) == 1
    http_route = router.application_mapping["websocket"].routes[0]
    assert http_route.pattern._regex == pattern
    assert http_route.callback is ws_ret


@mock.patch("strawberry.channels.router.GraphQLHTTPConsumer.as_asgi")
@mock.patch("strawberry.channels.router.GraphQLWSConsumer.as_asgi")
@pytest.mark.parametrize("pattern", ["^graphql", "^foo"])
def test_included_paths_with_django_app(
    ws_asgi: mock.Mock,
    http_asgi: mock.Mock,
    pattern: str,
):
    from strawberry.channels.router import GraphQLProtocolTypeRouter

    http_ret = _fake_asgi()
    http_asgi.return_value = http_ret

    ws_ret = _fake_asgi()
    ws_asgi.return_value = ws_ret

    django_app = _fake_asgi()
    protocols = (
        GRAPHQL_TRANSPORT_WS_PROTOCOL,
        GRAPHQL_WS_PROTOCOL,
        GRAPHQL_SSE_PROTOCOL,
    )
    router = GraphQLProtocolTypeRouter(
        schema,
        django_application=django_app,
        url_pattern=pattern,
        subscription_protocols=protocols,
    )
    assert set(router.application_mapping) == {"http", "websocket"}
    http_asgi.assert_called_once_with(
        schema=schema,
        subscription_protocols=protocols,
        multipart_uploads_enabled=False,
    )
    ws_asgi.assert_called_once_with(
        schema=schema,
        subscription_protocols=protocols,
        allowed_origins=(),
    )

    assert len(router.application_mapping["http"].routes) == 2
    http_route = router.application_mapping["http"].routes[0]
    assert http_route.pattern._regex == pattern
    assert http_route.callback is http_ret

    django_route = router.application_mapping["http"].routes[1]
    assert django_route.pattern._regex == "^"
    assert django_route.callback is django_app

    assert len(router.application_mapping["websocket"].routes) == 1
    http_route = router.application_mapping["websocket"].routes[0]
    assert http_route.pattern._regex == pattern
    assert http_route.callback is ws_ret


@mock.patch("strawberry.channels.router.GraphQLWSConsumer.as_asgi")
def test_passes_allowed_origins_to_the_websocket_consumer(ws_asgi: mock.Mock):
    from strawberry.channels.router import GraphQLProtocolTypeRouter

    ws_asgi.return_value = _fake_asgi()

    GraphQLProtocolTypeRouter(schema, allowed_origins=["https://app.example.com"])

    assert ws_asgi.call_args.kwargs["allowed_origins"] == ["https://app.example.com"]


@mock.patch("strawberry.channels.router.GraphQLHTTPConsumer.as_asgi")
def test_passes_multipart_uploads_enabled_to_the_http_consumer(http_asgi: mock.Mock):
    from strawberry.channels.router import GraphQLProtocolTypeRouter

    http_asgi.return_value = _fake_asgi()

    GraphQLProtocolTypeRouter(schema, multipart_uploads_enabled=True)

    assert http_asgi.call_args.kwargs["multipart_uploads_enabled"] is True


@pytest.mark.parametrize("multipart_uploads_enabled", [False, True])
async def test_multipart_upload_through_router(multipart_uploads_enabled: bool):
    from strawberry.channels.router import GraphQLProtocolTypeRouter

    router = GraphQLProtocolTypeRouter(
        schema,
        multipart_uploads_enabled=multipart_uploads_enabled,
    )

    query = "mutation($textFile: Upload!) { readText(textFile: $textFile) }"
    body: dict[str, object] = {
        "operations": json.dumps({"query": query, "variables": {"textFile": None}}),
        "map": json.dumps({"textFile": ["variables.textFile"]}),
    }
    headers, request_body = create_multipart_request_body(
        body,
        {"textFile": BytesIO(b"strawberry")},
    )
    header_tuples = [(k.encode(), v.encode()) for k, v in headers]

    communicator = HttpCommunicator(
        router,
        "POST",
        "/graphql",
        body=request_body,
        headers=header_tuples,
    )
    response = await communicator.get_response()

    if multipart_uploads_enabled:
        assert response["status"] == 200
        payload = json.loads(response["body"])
        assert payload.get("errors") is None
        assert payload["data"] == {"readText": "strawberry"}
    else:
        assert response["status"] == 400
        assert response["body"] == b"Unsupported content type"
