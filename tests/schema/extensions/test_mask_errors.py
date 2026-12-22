import asyncio
from collections.abc import AsyncGenerator
from unittest.mock import Mock

import pytest
from graphql.error import GraphQLError

import strawberry
from strawberry.extensions import (
    MaskErrors,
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


@strawberry.type
class ParserCacheQuery:
    hello: str = "world"


@strawberry.type
class ParserCacheSubscription:
    @strawberry.subscription
    async def ticks(self) -> AsyncGenerator[int, None]:
        yield 1


def _parser_cache_schema() -> strawberry.Schema:
    return strawberry.Schema(
        query=ParserCacheQuery,
        subscription=ParserCacheSubscription,
        extensions=[MaskErrors, ParserCache],
    )


def test_mask_parser_cache_parse_errors_sync():
    # ParserCache parses the document in its own hook, so the syntax error is
    # raised there rather than by the schema's parse call.
    result = _parser_cache_schema().execute_sync("query { hello ")

    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Unexpected error."]


async def test_mask_parser_cache_parse_errors_async():
    result = await _parser_cache_schema().execute("query { hello ")

    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Unexpected error."]


async def test_mask_parser_cache_parse_errors_subscription():
    stream = await _parser_cache_schema().subscribe("subscription { ticks ")

    async for result in stream:
        assert result.data is None
        assert result.errors is not None
        assert [error.message for error in result.errors] == ["Unexpected error."]
        break
    else:  # pragma: no cover
        pytest.fail("The subscription produced no result")


class _RaisingParserCache(ParserCache):
    """Stands in for a parsing extension whose own hook fails unexpectedly."""

    def on_parse(self) -> None:
        raise ValueError("super secret parser detail")


def _raising_parser_schema() -> strawberry.Schema:
    return strawberry.Schema(
        query=ParserCacheQuery, extensions=[MaskErrors, _RaisingParserCache]
    )


def test_mask_a_non_graphql_parser_hook_error_sync():
    # A bug in a parsing extension is a bug in the extension, not a parse error,
    # but the client must not be handed its message.
    result = _raising_parser_schema().execute_sync("{ hello }")

    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Unexpected error."]


async def test_mask_a_non_graphql_parser_hook_error_async():
    result = await _raising_parser_schema().execute("{ hello }")

    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Unexpected error."]


class _ReportsPreExecutionErrors(SchemaExtension):
    def get_results(self) -> dict[str, bool]:
        return {"has_errors": bool(self.execution_context.pre_execution_errors)}


@pytest.mark.parametrize("execute", ["sync", "async"])
def test_parser_hook_errors_reach_extension_results(execute):
    # The parse error is recorded before extension results are collected, on
    # both paths, so an extension reading it there sees it.
    schema = strawberry.Schema(
        query=ParserCacheQuery,
        extensions=[_ReportsPreExecutionErrors, MaskErrors, ParserCache],
    )
    if execute == "sync":
        result = schema.execute_sync("query { hello ")
    else:
        result = asyncio.run(schema.execute("query { hello "))

    assert result.extensions == {"has_errors": True}
