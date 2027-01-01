import logging

import pytest

from strawberry.subscriptions import GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL
from tests.http.clients.base import HttpClient, WebSocketRejectedError
from tests.views.schema import schema

API_HOST = "api.example.com"
WEBSOCKET_PROTOCOLS = [GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL]


async def assert_connects(
    http_client: HttpClient,
    headers: dict[str, str],
    *,
    protocol: str = GRAPHQL_TRANSPORT_WS_PROTOCOL,
) -> None:
    async with http_client.ws_connect(
        "/graphql", protocols=[protocol], headers=headers
    ) as ws:
        await ws.send_json({"type": "connection_init"})
        assert await ws.receive_json() == {"type": "connection_ack"}
        await ws.close()


async def assert_rejected(
    http_client: HttpClient,
    headers: dict[str, str],
    *,
    protocol: str = GRAPHQL_TRANSPORT_WS_PROTOCOL,
) -> None:
    with pytest.raises(WebSocketRejectedError):
        async with http_client.ws_connect(
            "/graphql", protocols=[protocol], headers=headers
        ):
            pass  # pragma: no cover


async def test_allows_clients_without_origin(http_client: HttpClient):
    await assert_connects(http_client, headers={"host": API_HOST})


async def test_allows_same_origin(http_client: HttpClient):
    await assert_connects(
        http_client, headers={"host": API_HOST, "origin": f"https://{API_HOST}"}
    )


async def test_allows_same_origin_reported_by_fetch_metadata(http_client: HttpClient):
    # e.g. behind a proxy that rewrites the Host header
    await assert_connects(
        http_client,
        headers={
            "host": "127.0.0.1:8000",
            "origin": f"https://{API_HOST}",
            "sec-fetch-site": "same-origin",
        },
    )


async def test_rejects_cross_origin_by_default(
    http_client: HttpClient, caplog: pytest.LogCaptureFixture
):
    with caplog.at_level(logging.WARNING, logger="strawberry.ws"):
        await assert_rejected(
            http_client, headers={"host": API_HOST, "origin": "https://evil.example"}
        )

    assert caplog.messages == [
        (
            "Rejected WebSocket connection from origin 'https://evil.example' to "
            "host 'api.example.com'. If pages on this origin should be able to "
            "connect, add it to `allowed_origins`."
        )
    ]


async def test_rejects_sibling_origin_on_the_same_site(http_client: HttpClient):
    # SameSite=Lax cookies are sent from sibling subdomains and other ports
    await assert_rejected(
        http_client,
        headers={
            "host": API_HOST,
            "origin": "https://other.example.com",
            "sec-fetch-site": "same-site",
        },
    )


async def test_rejects_null_origin(http_client: HttpClient):
    await assert_rejected(http_client, headers={"host": API_HOST, "origin": "null"})


async def test_rejects_malformed_origin(http_client: HttpClient):
    await assert_rejected(
        http_client, headers={"host": API_HOST, "origin": "https://["}
    )


@pytest.mark.parametrize("protocol", WEBSOCKET_PROTOCOLS)
@pytest.mark.parametrize(
    "origin",
    [
        f"//{API_HOST}",
        f"https://user@{API_HOST}",
        f"https://:pass@{API_HOST}",
        f"https://@{API_HOST}",
        f"https://{API_HOST}/graphql",
        f"https://{API_HOST}/",
        f"https://{API_HOST}?x=1",
        f"https://{API_HOST}#fragment",
        f"https://{API_HOST}?",
        f"https://{API_HOST}#",
        "https://api.exa\tmple.com",
    ],
)
async def test_rejects_malformed_same_host_origin(
    http_client: HttpClient, origin: str, protocol: str
) -> None:
    await assert_rejected(
        http_client, headers={"host": API_HOST, "origin": origin}, protocol=protocol
    )


@pytest.mark.parametrize("protocol", WEBSOCKET_PROTOCOLS)
@pytest.mark.parametrize(
    "host",
    [
        f"user@{API_HOST}",
        f":pass@{API_HOST}",
        f"@{API_HOST}",
        f"{API_HOST}/graphql",
        f"{API_HOST}?x=1",
        f"{API_HOST}#fragment",
        f"{API_HOST}?",
        f"{API_HOST}#",
        "api.exa\tmple.com",
    ],
)
async def test_rejects_malformed_same_origin_host(
    http_client: HttpClient, host: str, protocol: str
) -> None:
    await assert_rejected(
        http_client,
        headers={"host": host, "origin": f"https://{API_HOST}"},
        protocol=protocol,
    )


@pytest.mark.parametrize("protocol", WEBSOCKET_PROTOCOLS)
@pytest.mark.parametrize(
    ("origin", "host"),
    [
        (f"https://{API_HOST}:0", API_HOST),
        (f"https://{API_HOST}", f"{API_HOST}:0"),
        (f"https://{API_HOST}:0", f"{API_HOST}:443"),
        (f"http://{API_HOST}:0", f"{API_HOST}:80"),
    ],
)
async def test_rejects_port_zero_matching_default_port(
    http_client: HttpClient, origin: str, host: str, protocol: str
) -> None:
    await assert_rejected(
        http_client, headers={"host": host, "origin": origin}, protocol=protocol
    )


@pytest.mark.parametrize("protocol", WEBSOCKET_PROTOCOLS)
@pytest.mark.parametrize(
    ("origin", "host"),
    [
        ("https://API.EXAMPLE.COM:443", API_HOST),
        (f" http://{API_HOST} ", f"{API_HOST}:80"),
        ("http://localhost:5173", "localhost:5173"),
        ("http://127.0.0.1:8000", "127.0.0.1:8000"),
        ("http://[::1]", "[::1]:80"),
        ("https://[::1]:443", "[::1]"),
        ("http://[::1]:8000", "[::1]:8000"),
        (f"https://{API_HOST}:0", f"{API_HOST}:0"),
    ],
)
async def test_allows_normalized_host_and_port(
    http_client: HttpClient, origin: str, host: str, protocol: str
) -> None:
    await assert_connects(
        http_client, headers={"host": host, "origin": origin}, protocol=protocol
    )


async def test_allows_same_origin_with_explicit_default_port(http_client: HttpClient):
    await assert_connects(
        http_client,
        headers={"host": f"{API_HOST}:443", "origin": f"https://{API_HOST}"},
    )


async def test_allowed_origins(http_client_class: type[HttpClient]):
    http_client = http_client_class(
        schema, allowed_origins=["https://App.example.com:443"]
    )

    await assert_connects(
        http_client, headers={"host": API_HOST, "origin": "https://app.example.com"}
    )
    await assert_rejected(
        http_client, headers={"host": API_HOST, "origin": "http://app.example.com"}
    )
    await assert_rejected(
        http_client, headers={"host": API_HOST, "origin": "https://evil.example"}
    )


@pytest.mark.parametrize("protocol", WEBSOCKET_PROTOCOLS)
@pytest.mark.parametrize(
    "origin",
    [
        "https://user@app.example.com",
        "https://:pass@app.example.com",
        "https://@app.example.com",
        "https://app.example.com/graphql",
        "https://app.example.com/",
        "https://app.example.com?x=1",
        "https://app.example.com#fragment",
        "https://app.example.com?",
        "https://app.example.com#",
        "https://app.exa\tmple.com",
    ],
)
async def test_rejects_malformed_allowlisted_origin(
    http_client_class: type[HttpClient], origin: str, protocol: str
) -> None:
    http_client = http_client_class(
        schema, allowed_origins=["https://app.example.com/"]
    )

    await assert_rejected(
        http_client, headers={"host": API_HOST, "origin": origin}, protocol=protocol
    )


@pytest.mark.parametrize(
    "origin",
    [
        "https://:pass@app.example.com",
        "https://@app.example.com",
        "https://app.example.com?",
        "https://app.example.com#",
        "https://app.exa\tmple.com",
    ],
)
async def test_rejects_malformed_allowed_origins_when_view_is_created(
    http_client_class: type[HttpClient], origin: str
) -> None:
    # Channels and Quart create the view when a connection arrives.
    with pytest.raises(ValueError, match="Invalid origin"):
        await assert_connects(
            http_client_class(schema, allowed_origins=[origin]),
            headers={"host": API_HOST},
        )


async def test_allowed_origins_wildcard(http_client_class: type[HttpClient]):
    http_client = http_client_class(schema, allowed_origins=["*"])

    await assert_connects(
        http_client, headers={"host": API_HOST, "origin": "https://evil.example"}
    )
