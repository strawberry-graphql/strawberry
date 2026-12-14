from unittest.mock import patch

import pytest
from graphql import validate

import strawberry
from strawberry.extensions import (
    MaxAliasesLimiter,
    QueryDepthLimiter,
    ValidationCache,
)
from strawberry.extensions import max_aliases as _max_aliases_module
from strawberry.extensions import (
    query_depth_limiter as _query_depth_limiter_module,
)
from strawberry.extensions import validation_cache as _validation_cache_module


@pytest.fixture(autouse=True)
def _clear_validation_caches():
    # ``ValidationCache`` shares its LRU cache module-level keyed by
    # ``maxsize``; clear between tests so patched call counts stay independent.
    _validation_cache_module._get_validate_cache.cache_clear()
    yield
    _validation_cache_module._get_validate_cache.cache_clear()


@patch("strawberry.schema.schema.validate", wraps=validate)
def test_validation_cache_extension(mock_validate):
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

        @strawberry.field
        def ping(self) -> str:
            return "pong"

    schema = strawberry.Schema(query=Query, extensions=[ValidationCache])

    query = "query { hello }"

    result = schema.execute_sync(query)

    assert not result.errors
    assert result.data == {"hello": "world"}

    assert mock_validate.call_count == 1

    # Run query multiple times
    for _ in range(3):
        result = schema.execute_sync(query)
        assert not result.errors
        assert result.data == {"hello": "world"}

    # validate is still only called once
    assert mock_validate.call_count == 1

    # Running a second query doesn't cache
    query2 = "query { ping }"
    result = schema.execute_sync(query2)

    assert not result.errors
    assert result.data == {"ping": "pong"}

    assert mock_validate.call_count == 2


@patch("strawberry.schema.schema.validate", wraps=validate)
def test_validation_cache_extension_max_size(mock_validate):
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

        @strawberry.field
        def ping(self) -> str:
            return "pong"

    schema = strawberry.Schema(
        query=Query,
        extensions=[lambda: ValidationCache(maxsize=1)],
    )

    query = "query { hello }"

    for _ in range(2):
        result = schema.execute_sync(query)
        assert not result.errors
        assert result.data == {"hello": "world"}

    assert mock_validate.call_count == 1

    query2 = "query { ping }"
    result = schema.execute_sync(query2)

    assert not result.errors
    assert mock_validate.call_count == 2

    # running the first query again doesn't cache
    result = schema.execute_sync(query)
    assert not result.errors

    # validate is still only called once
    assert mock_validate.call_count == 3


@pytest.mark.asyncio
async def test_validation_cache_extension_async():
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

        @strawberry.field
        def ping(self) -> str:
            return "pong"

    schema = strawberry.Schema(query=Query, extensions=[ValidationCache])

    query = "query { hello }"

    with patch("strawberry.schema.schema.validate", wraps=validate) as mock_validate:
        result = await schema.execute(query)

        assert not result.errors
        assert result.data == {"hello": "world"}

        assert mock_validate.call_count == 1

        # Run query multiple times
        for _ in range(3):
            result = await schema.execute(query)
            assert not result.errors
            assert result.data == {"hello": "world"}

        # validate is still only called once
        assert mock_validate.call_count == 1

        # Running a second query doesn't cache
        query2 = "query { ping }"
        result = await schema.execute(query2)

        assert not result.errors
        assert result.data == {"ping": "pong"}

        assert mock_validate.call_count == 2


def test_validation_cache_extension_default_is_bounded():
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    schema = strawberry.Schema(query=Query, extensions=[ValidationCache])

    cache = ValidationCache()
    assert cache.cached_validate_document.cache_info().maxsize == 128

    for i in range(200):
        result = schema.execute_sync(f"query {{ alias_{i}: hello }}")
        assert not result.errors

    assert cache.cached_validate_document.cache_info().currsize == 128


@patch("strawberry.schema.schema.validate", wraps=validate)
def test_validation_cache_with_query_depth_limiter_factory(mock_validate):
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    recorded_depths: list[dict[str, int]] = []

    def on_depth(depths: dict[str, int]) -> None:
        recorded_depths.append(depths)

    def should_ignore(_ctx: _query_depth_limiter_module.IgnoreContext) -> bool:
        return False

    schema = strawberry.Schema(
        query=Query,
        extensions=[
            ValidationCache,
            lambda: QueryDepthLimiter(
                max_depth=10,
                callback=on_depth,
                should_ignore=should_ignore,
            ),
        ],
    )

    query = "query { hello }"

    for _ in range(3):
        result = schema.execute_sync(query)
        assert not result.errors
        assert result.data == {"hello": "world"}

    assert mock_validate.call_count == 1
    assert recorded_depths == [{"anonymous": 0}]

    assert _query_depth_limiter_module.create_validator(
        10, should_ignore, on_depth
    ) is _query_depth_limiter_module.create_validator(
        max_depth=10, should_ignore=should_ignore, callback=on_depth
    )


def test_query_depth_limiter_with_unhashable_callables():
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    class UnhashableCallback:
        __hash__ = None  # type: ignore[assignment]

        def __init__(self) -> None:
            self.calls: list[dict[str, int]] = []

        def __call__(self, depths: dict[str, int]) -> None:
            self.calls.append(depths)

    class UnhashableIgnore:
        __hash__ = None  # type: ignore[assignment]

        def __call__(self, _ctx: _query_depth_limiter_module.IgnoreContext) -> bool:
            return False

    cb = UnhashableCallback()
    ignore = UnhashableIgnore()

    schema = strawberry.Schema(
        query=Query,
        extensions=[
            ValidationCache,
            lambda: QueryDepthLimiter(
                max_depth=10,
                callback=cb,
                should_ignore=ignore,
            ),
        ],
    )

    result = schema.execute_sync("query { hello }")
    assert not result.errors
    assert result.data == {"hello": "world"}
    assert cb.calls == [{"anonymous": 0}]


@patch("strawberry.schema.schema.validate", wraps=validate)
def test_validation_cache_with_max_aliases_limiter_factory(mock_validate):
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    schema = strawberry.Schema(
        query=Query,
        extensions=[
            ValidationCache,
            lambda: MaxAliasesLimiter(max_alias_count=5),
        ],
    )

    query = "query { a: hello }"

    for _ in range(3):
        result = schema.execute_sync(query)
        assert not result.errors
        assert result.data == {"a": "world"}

    assert mock_validate.call_count == 1
    assert _max_aliases_module.create_validator(
        5
    ) is _max_aliases_module.create_validator(max_alias_count=5)
