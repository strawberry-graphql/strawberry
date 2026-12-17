from typing import Any, Optional

import pytest
from graphql import build_schema, validate_schema

import strawberry
from strawberry.exceptions import (
    InvalidOneOfInputFieldError,
    StrawberryInputCoercionError,
    UnresolvedFieldTypeError,
)
from strawberry.schema_directives import OneOf


@strawberry.input(one_of=True)
class MaybeOneOfInput:
    a: strawberry.Maybe[str | None]
    b: strawberry.Maybe[int | None]


@strawberry.input(one_of=True)
class NullableOneOfInput:
    a: str | None
    b: int | None


@strawberry.type
class ExampleResult:
    a: str | None
    b: int | None


@strawberry.type
class Query:
    @strawberry.field
    def maybe_test(self, input: MaybeOneOfInput) -> ExampleResult:
        if input.a:
            return ExampleResult(a=input.a.value, b=None)
        if input.b:
            return ExampleResult(a=None, b=input.b.value)
        return ExampleResult(a=None, b=None)

    @strawberry.field
    def nullable_test(self, input: NullableOneOfInput) -> ExampleResult:
        return ExampleResult(a=input.a, b=input.b)


schema = strawberry.Schema(query=Query)


@pytest.mark.parametrize(
    ("default_value", "variables"),
    [
        ("{a: null, b: null}", {}),
        ('{ a: "abc", b: 123 }', {}),
        ("{a: null, b: 123}", {}),
        ("{}", {}),
    ],
)
@pytest.mark.parametrize(
    ("query_template", "expected_input_name"),
    [
        (
            "query ($input: MaybeOneOfInput! = {default_value}) {{ maybeTest(input: $input) {{ a b }} }}",
            "MaybeOneOfInput",
        ),
        (
            "query ($input: NullableOneOfInput! = {default_value}) {{ nullableTest(input: $input) {{ a b }} }}",
            "NullableOneOfInput",
        ),
    ],
)
def test_must_specify_at_least_one_key_default(
    query_template: str,
    default_value: str,
    variables: dict[str, Any],
    expected_input_name: str,
):
    query = query_template.format(default_value=default_value)

    result = schema.execute_sync(query, variable_values=variables)

    assert result.errors
    assert len(result.errors) == 1
    assert isinstance(result.errors[0], StrawberryInputCoercionError)
    assert result.errors[0].extensions == {}
    assert (
        result.errors[0].message
        == f"OneOf Input Object '{expected_input_name}' must specify exactly one key."
    )


@pytest.mark.parametrize(
    ("value", "variables"),
    [
        ("{a: null, b: null}", {}),
        ('{ a: "abc", b: 123 }', {}),
        ("{a: null, b: 123}", {}),
        ("{}", {}),
        ("{ a: $a, b: 123 }", {"a": "abc"}),
        ("{ a: $a, b: 123 }", {}),
        ("{ a: $a, b: $b }", {"a": "abc"}),
        ("$input", {"input": {"a": "abc", "b": 123}}),
        ("$input", {"input": {"a": "abc", "b": None}}),
        ("$input", {"input": {}}),
        ('{ a: "abc", b: null }', {}),
    ],
)
@pytest.mark.parametrize(
    ("query_template", "input_name"),
    [
        (
            "query {variable_definitions} {{ maybeTest(input: {value}) {{ a b }} }}",
            "MaybeOneOfInput",
        ),
        (
            "query {variable_definitions} {{ nullableTest(input: {value}) {{ a b }} }}",
            "NullableOneOfInput",
        ),
    ],
)
def test_must_specify_at_least_one_key_literal(
    query_template: str, value: str, variables: dict[str, Any], input_name: str
):
    variables_definitions = []

    if "$a" in value:
        variables_definitions.append("$a: String")

    if "$b" in value:
        variables_definitions.append("$b: Int")

    if "$input" in value:
        variables_definitions.append(f"$input: {input_name}!")

    variables_definition_str = (
        f"({', '.join(variables_definitions)})" if variables_definitions else ""
    )

    query = query_template.format(
        variable_definitions=variables_definition_str, value=value
    )

    result = schema.execute_sync(query, variable_values=variables)

    assert result.errors
    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, StrawberryInputCoercionError)
    assert error.extensions == {}
    assert (
        error.message
        == f"OneOf Input Object '{input_name}' must specify exactly one key."
    )


@pytest.mark.parametrize(
    "query",
    [
        "query ($input: MaybeOneOfInput!) { maybeTest(input: $input) { b } } ",
        "query ($input: NullableOneOfInput!) { nullableTest(input: $input) { b } } ",
    ],
)
def test_value_must_be_non_null_input(query: str):
    result = schema.execute_sync(query, variable_values={"input": {"a": None}})

    assert result.errors
    assert len(result.errors) == 1
    error = result.errors[0]
    assert isinstance(error, StrawberryInputCoercionError)
    assert error.extensions == {}
    assert error.message == "Value for member field 'a' must be non-null"


@pytest.mark.parametrize(
    ("query", "expected_input_name"),
    [
        ("query { maybeTest(input: { a: null }) { a b } } ", "MaybeOneOfInput"),
        ("query { nullableTest(input: { a: null }) { a b } } ", "NullableOneOfInput"),
    ],
)
def test_value_must_be_non_null_literal(query: str, expected_input_name: str):
    result = schema.execute_sync(query, variable_values={"input": {"a": None}})

    assert result.errors
    assert len(result.errors) == 1
    assert isinstance(result.errors[0], StrawberryInputCoercionError)
    assert result.errors[0].extensions == {}
    assert (
        result.errors[0].message == f"Field '{expected_input_name}.a' must be non-null."
    )


@pytest.mark.parametrize(
    ("query", "expected_input_name"),
    [
        ("query ($b: Int) { maybeTest(input: { b: $b }) { a b } } ", "MaybeOneOfInput"),
        (
            "query ($b: Int) { nullableTest(input: { b: $b }) { a b } } ",
            "NullableOneOfInput",
        ),
    ],
)
def test_value_must_be_non_null_variable(query: str, expected_input_name: str):
    result = schema.execute_sync(query, variable_values={})

    assert result.errors
    assert len(result.errors) == 1
    assert isinstance(result.errors[0], StrawberryInputCoercionError)
    assert result.errors[0].extensions == {}
    assert (
        result.errors[0].message
        == f"Variable 'b' must be non-nullable to be used for OneOf Input Object '{expected_input_name}'."
    )


@pytest.mark.parametrize(
    ("value", "variables", "expected"),
    [
        ("{ b: $b }", {"b": 123}, {"b": 123}),
        ("$input", {"input": {"b": 123}}, {"b": 123}),
        ('{ a: "abc" }', {}, {"a": "abc"}),
        ("$input", {"input": {"a": "abc"}}, {"a": "abc"}),
    ],
)
@pytest.mark.parametrize(
    ("field_name", "input_name"),
    [
        ("maybeTest", "MaybeOneOfInput"),
        ("nullableTest", "NullableOneOfInput"),
    ],
)
def test_works(
    field_name: str,
    input_name: str,
    value: str,
    variables: dict[str, Any],
    expected: dict[str, Any],
):
    variables_definitions = []

    if "$b" in value:
        variables_definitions.append("$b: Int!")

    if "$input" in value:
        variables_definitions.append(f"$input: {input_name}!")

    variables_definition_str = (
        f"({', '.join(variables_definitions)})" if variables_definitions else ""
    )

    output_field = next(iter(expected.keys()))

    query = f"""
        query {variables_definition_str} {{
          {field_name}(input: {value}) {{
            {output_field}
          }}
        }}
    """

    result = schema.execute_sync(query, variable_values=variables)

    assert not result.errors
    assert result.data == {field_name: expected}


def test_works_with_camelcasing():
    global ExampleWithLongerNames, Result

    @strawberry.input(directives=[OneOf()])
    class ExampleWithLongerNames:
        a_field: strawberry.Maybe[str | None]
        b_field: strawberry.Maybe[int | None]

    @strawberry.type
    class Result:
        a_field: str | None
        b_field: int | None

    @strawberry.type
    class Query:
        @strawberry.field
        def test(self, input: ExampleWithLongerNames) -> Result:
            return Result(  # noqa: F821
                a_field=input.a_field.value if input.a_field else None,
                b_field=input.b_field.value if input.b_field else None,
            )

    schema = strawberry.Schema(query=Query)

    query = """
        query ($input: ExampleWithLongerNames!) {
          test(input: $input) {
            aField
            bField
          }
        }
    """

    result = schema.execute_sync(query, variable_values={"input": {"aField": "abc"}})

    assert not result.errors
    assert result.data["test"] == {"aField": "abc", "bField": None}

    del ExampleWithLongerNames, Result


def test_introspection():
    query = """
        query {
          maybe: __type(name: "MaybeOneOfInput") {
            name
            isOneOf
          }
          nullable: __type(name: "NullableOneOfInput") {
            name
            isOneOf
          }
        }
    """

    result = schema.execute_sync(query)

    assert not result.errors

    assert result.data == {
        "maybe": {"name": "MaybeOneOfInput", "isOneOf": True},
        "nullable": {"name": "NullableOneOfInput", "isOneOf": True},
    }


def test_introspection_builtin():
    query = """
        query {
          __type(name: "String") {
            name
            isOneOf
          }
        }
    """

    result = schema.execute_sync(query)

    assert not result.errors

    assert result.data == {"__type": {"name": "String", "isOneOf": False}}


def _schema_with(input_type: type) -> strawberry.Schema:
    @strawberry.type
    class Query:
        @strawberry.field
        def find(self, by: input_type) -> str:  # type: ignore[valid-type]
            return "found"

    return strawberry.Schema(query=Query)


@pytest.mark.raises_strawberry_exception(
    InvalidOneOfInputFieldError,
    match="Field `name` of the OneOf input type `SearchBy` can't have a default value",
)
def test_one_of_field_with_a_none_default_raises_error():
    # GraphQL would fill in `null` for `name` when a client sets `email`, so no
    # request could set exactly one key
    @strawberry.input(one_of=True)
    class SearchBy:
        name: str | None = None
        email: str | None = None

    _schema_with(SearchBy)


@pytest.mark.raises_strawberry_exception(
    InvalidOneOfInputFieldError,
    match="Field `email` of the OneOf input type `SearchBy` can't have a default value",
)
def test_one_of_field_with_a_default_raises_error():
    @strawberry.input(one_of=True)
    class SearchBy:
        name: strawberry.Maybe[str]
        email: str | None = strawberry.field(default="me@example.com")

    _schema_with(SearchBy)


@pytest.mark.raises_strawberry_exception(
    InvalidOneOfInputFieldError,
    match="Field `name` of the OneOf input type `SearchBy` must be nullable",
)
def test_required_one_of_field_raises_error():
    @strawberry.input(one_of=True)
    class SearchBy:
        name: str
        email: strawberry.Maybe[str]

    _schema_with(SearchBy)


def test_one_of_fields_without_a_default_are_valid():
    @strawberry.input(one_of=True)
    class SearchBy:
        name: strawberry.Maybe[str]
        email: str | None = strawberry.UNSET

    schema = _schema_with(SearchBy)

    for query in ('{ find(by: { name: "Patrick" }) }', '{ find(by: { email: "a" }) }'):
        result = schema.execute_sync(query)

        assert not result.errors
        assert result.data == {"find": "found"}


def test_optional_one_of_fields_without_a_default_are_none_when_not_set():
    @strawberry.input(one_of=True)
    class SearchBy:
        name: str | None
        email: str | None

    @strawberry.type
    class Query:
        @strawberry.field
        def find(self, by: SearchBy) -> str:
            return f"name={by.name} email={by.email}"

    schema = strawberry.Schema(query=Query)

    assert "  name: String\n  email: String\n" in str(schema)
    assert schema.execute_sync('{ find(by: { name: "Patrick" }) }').data == {
        "find": "name=Patrick email=None"
    }
    assert schema.execute_sync('{ find(by: { email: "a" }) }').data == {
        "find": "name=None email=a"
    }


def test_one_of_defaults_leave_out_fields_set_to_none():
    @strawberry.input(one_of=True)
    class SearchBy:
        name: str | None
        email: str | None

    @strawberry.input
    class Filter:
        by: SearchBy = strawberry.field(
            default_factory=lambda: SearchBy(name="Patrick", email=None)
        )

    @strawberry.type
    class Query:
        @strawberry.field
        def find(self, by: SearchBy = SearchBy(name="Patrick", email=None)) -> str:
            return f"name={by.name} email={by.email}"

        @strawberry.field
        def search(self, filter: Filter) -> str:
            return "found"

    schema = strawberry.Schema(query=Query)
    sdl = str(schema)

    # a OneOf field can't be null, so `email: null` would be an invalid default
    assert 'find(by: SearchBy! = { name: "Patrick" }): String!' in sdl
    assert '  by: SearchBy! = { name: "Patrick" }\n' in sdl
    assert validate_schema(build_schema(sdl)) == []
    assert schema.execute_sync("{ find }").data == {"find": "name=Patrick email=None"}


def test_one_of_fields_hidden_from_the_schema_are_not_checked():
    @strawberry.input(one_of=True)
    class SearchBy:
        name: strawberry.Maybe[str]
        legacy_name: str | None = strawberry.field(
            default=None, metadata={"internal": True}
        )

    @strawberry.type
    class Query:
        @strawberry.field
        def find(self, by: SearchBy) -> str:
            return "found"

    class PublicSchema(strawberry.Schema):
        def get_fields(self, type_definition: Any) -> list[Any]:
            return [
                field
                for field in type_definition.fields
                if not field.metadata.get("internal")
            ]

    schema = PublicSchema(query=Query)

    assert "legacy_name" not in str(schema)
    assert schema.execute_sync('{ find(by: { name: "x" }) }').data == {"find": "found"}


def test_one_of_field_with_an_unresolvable_type_raises_unresolved_error():
    @strawberry.input(one_of=True)
    class SearchBy:
        name: strawberry.Maybe[str]
        other: Optional["DoesNotExist"] = strawberry.UNSET  # noqa: F821

    with pytest.raises(UnresolvedFieldTypeError):
        _schema_with(SearchBy)


def test_one_of_variable_in_fragment_before_and_after_operation():
    @strawberry.input(one_of=True)
    class FindUserInput:
        id: strawberry.ID | None = strawberry.UNSET
        email: str | None = strawberry.UNSET

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self, where: FindUserInput) -> str:
            return "ok"

        @strawberry.field
        def ping(self, email: str | None = None) -> str:
            return "pong"

    local_schema = strawberry.Schema(query=Query)

    # Fragment defined before the operation
    q_fragment_first = """
    fragment UserField on Query {
      user(where: { email: $email })
    }
    query Find($email: String!) {
      ...UserField
    }
    """
    res1 = local_schema.execute_sync(
        q_fragment_first, variable_values={"email": "a@example.com"}
    )
    assert res1.errors is None
    assert res1.data == {"user": "ok"}

    # Operation defined before the fragment
    q_operation_first = """
    query Find($email: String!) {
      ...UserField
    }
    fragment UserField on Query {
      user(where: { email: $email })
    }
    """
    res2 = local_schema.execute_sync(
        q_operation_first, variable_values={"email": "a@example.com"}
    )
    assert res2.errors is None
    assert res2.data == {"user": "ok"}

    # Multi-operation document with intervening fragment
    q_multi_op = """
    query OpA($email: String) { ping(email: $email) }
    fragment UserField on Query { user(where: { email: $email }) }
    query OpB($email: String!) { ...UserField }
    """
    res_multi = local_schema.execute_sync(
        q_multi_op,
        operation_name="OpB",
        variable_values={"email": "a@example.com"},
    )
    assert res_multi.errors is None
    assert res_multi.data == {"user": "ok"}


def test_one_of_undefined_variable_reports_graphql_validation_error():
    @strawberry.input(one_of=True)
    class FindUserInput:
        id: strawberry.ID | None = strawberry.UNSET
        email: str | None = strawberry.UNSET

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self, where: FindUserInput) -> str:
            return "ok"

    local_schema = strawberry.Schema(query=Query)
    query = """
    query Find {
      user(where: { email: $missingVar })
    }
    """
    result = local_schema.execute_sync(query)
    assert result.errors is not None
    assert len(result.errors) == 1
    assert (
        "Variable '$missingVar' is not defined by operation 'Find'."
        in result.errors[0].message
    )


def test_one_of_nullable_variable_in_fragment_is_rejected():
    @strawberry.input(one_of=True)
    class FindUserInput:
        id: strawberry.ID | None = strawberry.UNSET
        email: str | None = strawberry.UNSET

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self, where: FindUserInput) -> str:
            return "ok"

    local_schema = strawberry.Schema(query=Query)
    query = """
    fragment UserField on Query {
      user(where: { email: $email })
    }
    query Find($email: String) {
      ...UserField
    }
    """
    result = local_schema.execute_sync(
        query, variable_values={"email": "a@example.com"}
    )
    assert result.errors is not None
    assert len(result.errors) == 1
    assert isinstance(result.errors[0], StrawberryInputCoercionError)
    assert (
        result.errors[0].message
        == "Variable 'email' must be non-nullable to be used for OneOf Input Object 'FindUserInput'."
    )


@pytest.mark.parametrize(
    "query",
    [
        """
        query OpA($email: String!) { ...UserField }
        fragment UserField on Query { user(where: { email: $email }) }
        query OpB($email: String) { ...UserField }
        """,
        """
        query OpA($email: String) { ...UserField }
        fragment UserField on Query { user(where: { email: $email }) }
        query OpB($email: String!) { ...UserField }
        """,
    ],
)
def test_one_of_shared_fragment_rejects_if_any_operation_uses_nullable_variable(
    query: str,
):
    @strawberry.input(one_of=True)
    class FindUserInput:
        id: strawberry.ID | None = strawberry.UNSET
        email: str | None = strawberry.UNSET

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self, where: FindUserInput) -> str:
            return "ok"

    local_schema = strawberry.Schema(query=Query)
    result = local_schema.execute_sync(
        query,
        operation_name="OpA",
        variable_values={"email": "a@example.com"},
    )
    assert result.errors is not None
    assert len(result.errors) == 1
    assert isinstance(result.errors[0], StrawberryInputCoercionError)
    assert (
        result.errors[0].message
        == "Variable 'email' must be non-nullable to be used for OneOf Input Object 'FindUserInput'."
    )
