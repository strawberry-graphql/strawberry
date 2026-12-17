from collections.abc import AsyncGenerator, Iterator
from typing import Any
from unittest.mock import Mock

import pytest
from graphql.error import GraphQLError

import strawberry
from strawberry.extensions import (
    MaskErrors,
    MaxTokensLimiter,
    ParserCache,
    SchemaExtension,
    ValidationCache,
)


@pytest.mark.parametrize(
    "query",
    [
        "query { testField( }",
        "query { missingField }",
    ],
)
def test_mask_pre_execution_errors_sync(query: str):
    @strawberry.type
    class Query:
        @strawberry.field
        def test_field(self) -> str:
            return "TestField"

    schema = strawberry.Schema(
        query=Query,
        extensions=[ValidationCache, MaskErrors],
    )

    result = schema.execute_sync(query)

    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Unexpected error."]


def test_mask_cached_validation_errors_sync():
    @strawberry.type
    class Query:
        @strawberry.field
        def test_field(self) -> str:
            return "TestField"

    schema = strawberry.Schema(
        query=Query,
        extensions=[ValidationCache, MaskErrors],
    )

    query = "query { missingField }"
    results = (schema.execute_sync(query), schema.execute_sync(query))

    for result in results:
        assert result.data is None
        assert result.errors is not None
        assert [error.message for error in result.errors] == ["Unexpected error."]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "query { testField( }",
        "query { missingField }",
    ],
)
async def test_mask_pre_execution_errors_async(query: str):
    @strawberry.type
    class Query:
        @strawberry.field
        def test_field(self) -> str:
            return "TestField"

    schema = strawberry.Schema(
        query=Query,
        extensions=[ValidationCache, MaskErrors],
    )

    result = await schema.execute(query)

    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Unexpected error."]


def test_mask_all_errors():
    @strawberry.type
    class Query:
        @strawberry.field
        def hidden_error(self) -> str:
            raise KeyError("This error is not visible")

    schema = strawberry.Schema(query=Query, extensions=[MaskErrors])

    query = "query { hiddenError }"

    result = schema.execute_sync(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "Unexpected error.",
            "path": ["hiddenError"],
        }
    ]


@pytest.mark.asyncio
async def test_mask_all_errors_async():
    @strawberry.type
    class Query:
        @strawberry.field
        def hidden_error(self) -> str:
            raise KeyError("This error is not visible")

    schema = strawberry.Schema(query=Query, extensions=[MaskErrors])

    query = "query { hiddenError }"

    result = await schema.execute(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "Unexpected error.",
            "path": ["hiddenError"],
        }
    ]


def test_mask_some_errors():
    class VisibleError(Exception):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def visible_error(self) -> str:
            raise VisibleError("This error is visible")

        @strawberry.field
        def hidden_error(self) -> str:
            raise Exception("This error is not visible")

    def should_mask_error(error: GraphQLError) -> bool:
        original_error = error.original_error
        return not (original_error and isinstance(original_error, VisibleError))

    schema = strawberry.Schema(
        query=Query,
        extensions=[lambda: MaskErrors(should_mask_error=should_mask_error)],
    )

    query = "query { hiddenError }"

    result = schema.execute_sync(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "Unexpected error.",
            "path": ["hiddenError"],
        }
    ]

    query = "query { visibleError }"

    result = schema.execute_sync(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "This error is visible",
            "path": ["visibleError"],
        }
    ]


def test_process_errors_original_error():
    @strawberry.type
    class Query:
        @strawberry.field
        def hidden_error(self) -> str:
            raise ValueError("This error is not visible")

    mock_process_error = Mock()

    class CustomSchema(strawberry.Schema):
        def process_errors(self, errors, execution_context):
            for error in errors:
                mock_process_error(error)

    schema = CustomSchema(query=Query, extensions=[MaskErrors])

    query = "query { hiddenError }"

    result = schema.execute_sync(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "Unexpected error.",
            "path": ["hiddenError"],
        }
    ]

    assert mock_process_error.call_count == 1
    call = mock_process_error.call_args_list[0]
    assert call[0][0].message == "This error is not visible"
    assert isinstance(call[0][0].original_error, ValueError)


def test_graphql_error_masking():
    @strawberry.type
    class Query:
        @strawberry.field
        def graphql_error(self) -> str:
            return None  # type: ignore

    schema = strawberry.Schema(query=Query, extensions=[MaskErrors])

    query = "query { graphqlError }"

    result = schema.execute_sync(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "Unexpected error.",
            "path": ["graphqlError"],
        }
    ]


@pytest.mark.asyncio
async def test_mask_errors_with_strawberry_execution_result_async():
    """Test that MaskErrors works correctly with async execution (which returns StrawberryExecutionResult)."""

    @strawberry.type
    class Query:
        @strawberry.field
        def test_field(self) -> str:
            raise ValueError("Original error message")

    schema = strawberry.Schema(query=Query, extensions=[MaskErrors])

    query = "query { testField }"

    # Use async execution to ensure we get StrawberryExecutionResult path
    result = await schema.execute(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "Unexpected error.",
            "path": ["testField"],
        }
    ]


@pytest.mark.asyncio
async def test_mask_errors_selective_async():
    """Test selective error masking with async execution."""

    class VisibleError(Exception):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def visible_error(self) -> str:
            raise VisibleError("This error is visible")

        @strawberry.field
        def hidden_error(self) -> str:
            raise ValueError("This error is not visible")

    def should_mask_error(error: GraphQLError) -> bool:
        original_error = error.original_error
        return not (original_error and isinstance(original_error, VisibleError))

    schema = strawberry.Schema(
        query=Query,
        extensions=[lambda: MaskErrors(should_mask_error=should_mask_error)],
    )

    # Test hidden error
    query = "query { hiddenError }"
    result = await schema.execute(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "Unexpected error.",
            "path": ["hiddenError"],
        }
    ]

    # Test visible error
    query = "query { visibleError }"
    result = await schema.execute(query)
    assert result.errors is not None
    formatted_errors = [err.formatted for err in result.errors]
    assert formatted_errors == [
        {
            "locations": [{"column": 9, "line": 1}],
            "message": "This error is visible",
            "path": ["visibleError"],
        }
    ]


def _make_tracked_parser_cache() -> tuple[ParserCache, list[int]]:
    cache = ParserCache()
    original_cached_parse = cache.cached_parse_document
    calls: list[int] = []

    def tracked_cached_parse(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return original_cached_parse(*args, **kwargs)

    cache.cached_parse_document = tracked_cached_parse  # type: ignore[method-assign]
    return cache, calls


@pytest.mark.asyncio
async def test_mask_errors_with_parser_cache_masks_parse_errors():
    @strawberry.type
    class Query:
        hello: str = "world"

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def ticks(self) -> AsyncGenerator[int, None]:
            yield 1

    cache, hook_calls = _make_tracked_parser_cache()

    schema = strawberry.Schema(
        query=Query,
        subscription=Subscription,
        extensions=[MaskErrors, lambda: cache],
    )

    sync_result = schema.execute_sync("{ hello ")
    assert sync_result.errors is not None
    assert [err.message for err in sync_result.errors] == ["Unexpected error."]

    async_result = await schema.execute("{ hello ")
    assert async_result.errors is not None
    assert [err.message for err in async_result.errors] == ["Unexpected error."]

    stream = await schema.subscribe("subscription { ticks ")
    sub_results = [result async for result in stream]
    assert len(sub_results) == 1
    assert sub_results[0].errors is not None
    assert [err.message for err in sub_results[0].errors] == ["Unexpected error."]
    assert len(hook_calls) == 3


@pytest.mark.asyncio
async def test_mask_errors_with_parser_cache_and_max_tokens_limiter():
    @strawberry.type
    class Query:
        hello: str = "world"

    @strawberry.type
    class Subscription:
        @strawberry.subscription
        async def ticks(self) -> AsyncGenerator[int, None]:
            yield 1

    cache, hook_calls = _make_tracked_parser_cache()

    schema = strawberry.Schema(
        query=Query,
        subscription=Subscription,
        extensions=[
            MaskErrors,
            lambda: cache,
            lambda: MaxTokensLimiter(max_token_count=2),
        ],
    )

    sync_result = schema.execute_sync("query { hello }")
    assert sync_result.errors is not None
    assert [err.message for err in sync_result.errors] == ["Unexpected error."]

    async_result = await schema.execute("query { hello }")
    assert async_result.errors is not None
    assert [err.message for err in async_result.errors] == ["Unexpected error."]

    stream = await schema.subscribe("subscription { ticks }")
    sub_results = [result async for result in stream]
    assert len(sub_results) == 1
    assert sub_results[0].errors is not None
    assert [err.message for err in sub_results[0].errors] == ["Unexpected error."]
    assert len(hook_calls) == 3


@pytest.mark.asyncio
async def test_parse_hook_teardown_runs_and_non_graphql_errors_are_masked():
    @strawberry.type
    class Query:
        hello: str = "world"

    teardown_calls = 0

    class TrackingParseExtension(SchemaExtension):
        def on_parse(self) -> Iterator[None]:
            nonlocal teardown_calls
            yield
            teardown_calls += 1

    class FailingParseExtension(SchemaExtension):
        def on_parse(self) -> Iterator[None]:
            raise RuntimeError("sensitive parser hook failure")
            yield

    teardown_schema = strawberry.Schema(
        query=Query,
        extensions=[MaskErrors, TrackingParseExtension],
    )
    sync_syntax = teardown_schema.execute_sync("{ hello ")
    assert sync_syntax.errors is not None
    assert [err.message for err in sync_syntax.errors] == ["Unexpected error."]

    async_syntax = await teardown_schema.execute("{ hello ")
    assert async_syntax.errors is not None
    assert [err.message for err in async_syntax.errors] == ["Unexpected error."]
    assert teardown_calls == 2

    failing_schema = strawberry.Schema(
        query=Query,
        extensions=[MaskErrors, FailingParseExtension],
    )
    sync_hook_err = failing_schema.execute_sync("{ hello }")
    assert sync_hook_err.errors is not None
    assert [err.message for err in sync_hook_err.errors] == ["Unexpected error."]

    async_hook_err = await failing_schema.execute("{ hello }")
    assert async_hook_err.errors is not None
    assert [err.message for err in async_hook_err.errors] == ["Unexpected error."]
