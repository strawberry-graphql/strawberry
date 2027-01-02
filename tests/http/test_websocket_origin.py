import pytest

from strawberry.http.websocket_origin import (
    is_same_origin,
    normalize_allowed_origins,
    normalize_origin,
)


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("https://example.com", "https://example.com"),
        ("HTTPS://Example.COM", "https://example.com"),
        ("https://example.com:443", "https://example.com"),
        ("http://example.com:80", "http://example.com"),
        ("https://example.com:8443", "https://example.com:8443"),
        ("http://example.com:443", "http://example.com:443"),
        ("http://localhost:5173", "http://localhost:5173"),
        ("http://[::1]:8000", "http://[::1]:8000"),
        ("http://[::1]:80", "http://[::1]"),
        ("https://example.com:0", "https://example.com:0"),
        ("null", None),
        ("https://[", None),
        ("https://example.com:99999", None),
        ("example.com", None),
        ("https://user@example.com", None),
        ("https://:pass@example.com", None),
        ("https://@example.com", None),
        ("https://example.com/graphql", None),
        ("https://example.com/", None),
        ("https://example.com?x=1", None),
        ("https://example.com#x", None),
        ("//example.com", None),
        ("https://example.com?", None),
        ("https://example.com#", None),
        ("https://exa\tmple.com", None),
        ("https://exa\nmple.com", None),
        ("https://exa\rmple.com", None),
        ("https://example.com\n", None),
        ("\x00https://example.com", None),
        ("https://exa mple.com", None),
        (" https://example.com ", "https://example.com"),
    ],
)
def test_normalize_origin(origin: str, expected: str | None):
    assert normalize_origin(origin) == expected


def test_normalize_allowed_origins():
    assert normalize_allowed_origins(
        ["https://App.example.com:443", "https://app.example.com/", "*"]
    ) == frozenset({"https://app.example.com", "*"})


@pytest.mark.parametrize(
    "origin",
    [
        "app.example.com",
        "https://",
        "https://example.com/graphql",
        "https://example.com?x=1",
        "https://example.com#x",
        "*.example.com",
        "https://[",
        "https://example.com:abc",
        "https://user@example.com",
        "https://:pass@example.com",
        "https://@example.com",
        "//example.com",
        "https://example.com?",
        "https://example.com#",
        "https://example.com/?",
        "https://example.com/#",
        "https://exa\tmple.com",
        "https://exa\nmple.com",
        "https://exa\rmple.com",
        "null",
    ],
)
def test_normalize_allowed_origins_rejects_invalid_origins(origin: str):
    with pytest.raises(ValueError, match="Invalid origin"):
        normalize_allowed_origins([origin])


def test_normalize_allowed_origins_rejects_a_bare_string():
    with pytest.raises(TypeError, match=r"Did you mean \['https://example.com'\]"):
        normalize_allowed_origins("https://example.com")


@pytest.mark.parametrize(
    ("origin", "host", "expected"),
    [
        ("https://example.com", "example.com", True),
        ("https://Example.com", "example.COM", True),
        # Schemes aren't compared, so TLS terminated at a proxy still matches
        ("http://example.com", "example.com", True),
        ("http://localhost:8000", "localhost:8000", True),
        ("http://localhost:5173", "localhost:8000", False),
        ("https://other.example.com", "example.com", False),
        ("https://example.com.evil.com", "example.com", False),
        ("null", "example.com", False),
        ("https://example.com", None, False),
        ("https://example.com", "", False),
        # Explicit default ports match ones the browser leaves out
        ("https://example.com", "example.com:443", True),
        ("http://example.com", "example.com:80", True),
        ("https://example.com:443", "example.com", True),
        ("https://example.com", "example.com:8443", False),
        ("https://example.com:8443", "example.com", False),
        ("http://[::1]:8000", "[::1]:8000", True),
        # Malformed values never match, and never raise
        ("https://[", "example.com", False),
        ("https://example.com", "example.com:abc", False),
        ("https://example.com", "[", False),
        # Port 0 must not fall back to the default port
        ("https://example.com:0", "example.com", False),
        ("https://example.com", "example.com:0", False),
        ("https://example.com:0", "example.com:443", False),
        ("http://example.com:0", "example.com", False),
        ("https://example.com:0", "example.com:0", True),
        # Missing scheme or extra URL components must be rejected
        ("//example.com", "example.com", False),
        ("https://evil.com@example.com", "example.com", False),
        ("https://:pass@example.com", "example.com", False),
        ("https://@example.com", "example.com", False),
        ("https://example.com/path", "example.com", False),
        ("https://example.com/", "example.com", False),
        ("https://example.com?x=1", "example.com", False),
        ("https://example.com#x", "example.com", False),
        ("https://example.com", "evil.com@example.com", False),
        ("https://example.com", ":pass@example.com", False),
        ("https://example.com", "example.com/path", False),
        ("https://example.com", "example.com?x=1", False),
        ("https://example.com", "example.com#x", False),
        ("https://example.com", "http://example.com", False),
        (" https://example.com ", "example.com", True),
        ("https://example.com", " example.com ", True),
        # Empty query/fragment markers and control characters must be rejected
        ("https://example.com?", "example.com", False),
        ("https://example.com#", "example.com", False),
        ("https://example.com", "example.com?", False),
        ("https://example.com", "example.com#", False),
        ("https://exa\tmple.com", "example.com", False),
        ("https://exa\nmple.com", "example.com", False),
        ("https://exa\rmple.com", "example.com", False),
        ("https://example.com", "exa\tmple.com", False),
        ("https://example.com", "exa\nmple.com", False),
        ("https://example.com", "   ", False),
    ],
)
def test_is_same_origin(origin: str, host: str | None, expected: bool):
    assert is_same_origin(origin, host) is expected
