import pytest

HTTP_CLIENTS: list[tuple[str, str, list[pytest.MarkDecorator]]] = [
    ("AioHttpClient", "aiohttp", [pytest.mark.aiohttp]),
    ("AsgiHttpClient", "asgi", [pytest.mark.asgi]),
    ("AsyncDjangoHttpClient", "async_django", [pytest.mark.django]),
    ("AsyncFlaskHttpClient", "async_flask", [pytest.mark.flask]),
    ("ChannelsHttpClient", "channels", [pytest.mark.channels]),
    ("ChaliceHttpClient", "chalice", [pytest.mark.chalice]),
    ("DjangoHttpClient", "django", [pytest.mark.django]),
    ("FastAPIHttpClient", "fastapi", [pytest.mark.fastapi]),
    ("FlaskHttpClient", "flask", [pytest.mark.flask]),
    ("QuartHttpClient", "quart", [pytest.mark.quart]),
    ("SanicHttpClient", "sanic", [pytest.mark.sanic]),
    ("LitestarHttpClient", "litestar", [pytest.mark.litestar]),
    (
        "SyncChannelsHttpClient",
        "channels",
        [pytest.mark.channels, pytest.mark.django_db],
    ),
]

WEBSOCKET_CLIENTS: list[tuple[str, str, list[pytest.MarkDecorator]]] = [
    ("AioHttpClient", "aiohttp", [pytest.mark.aiohttp]),
    ("AsgiHttpClient", "asgi", [pytest.mark.asgi]),
    ("ChannelsHttpClient", "channels", [pytest.mark.channels]),
    ("FastAPIHttpClient", "fastapi", [pytest.mark.fastapi]),
    ("LitestarHttpClient", "litestar", [pytest.mark.litestar]),
    ("QuartHttpClient", "quart", [pytest.mark.quart]),
]
