from typing import Generic, TypeVar

from graphql import parse, validate

import strawberry
from strawberry.exceptions import StrawberryInputCoercionError
from strawberry.schema.config import StrawberryConfig
from strawberry.schema.name_converter import NameConverter
from strawberry.schema.validation_rules.maybe_null import MaybeNullValidationRule


def test_maybe_null_validation_rule_input_fields():
    """Test MaybeNullValidationRule validates input object fields correctly."""

    @strawberry.input
    class TestInput:
        strict_field: strawberry.Maybe[str]  # Should reject null
        flexible_field: strawberry.Maybe[str | None]  # Should allow null

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def test(self, input: TestInput) -> str:
            return "success"

    schema = strawberry.Schema(query=Query, mutation=Mutation)

    # Test 1: Valid values should work
    result = schema.execute_sync("""
        mutation {
            test(input: { strictField: "hello", flexibleField: "world" })
        }
    """)
    assert not result.errors
    assert result.data == {"test": "success"}

    # Test 2: Flexible field can be null
    result = schema.execute_sync("""
        mutation {
            test(input: { strictField: "hello", flexibleField: null })
        }
    """)
    assert not result.errors
    assert result.data == {"test": "success"}

    # Test 3: Strict field cannot be null
    result = schema.execute_sync("""
        mutation {
            test(input: { strictField: null, flexibleField: "world" })
        }
    """)
    assert result.errors
    assert len(result.errors) == 1
    error = result.errors[0]
    assert "Expected value of type 'str', found null" in str(error)
    assert "strictField" in str(error)
    assert "cannot be explicitly set to null" in str(error)
    assert "Use 'Maybe[str | None]'" in str(error)


def test_maybe_null_validation_rule_resolver_arguments():
    """Test MaybeNullValidationRule validates resolver arguments correctly."""

    @strawberry.type
    class Query:
        @strawberry.field
        def search(
            self,
            query: strawberry.Maybe[str] = None,  # Should reject null
            filter_by: strawberry.Maybe[str | None] = None,  # Should allow null
        ) -> str:
            return "success"

    schema = strawberry.Schema(query=Query)

    # Test 1: Valid values should work
    result = schema.execute_sync("""
        query {
            search(query: "hello", filterBy: "world")
        }
    """)
    assert not result.errors
    assert result.data == {"search": "success"}

    # Test 2: Flexible argument can be null
    result = schema.execute_sync("""
        query {
            search(query: "hello", filterBy: null)
        }
    """)
    assert not result.errors
    assert result.data == {"search": "success"}

    # Test 3: Strict argument cannot be null
    result = schema.execute_sync("""
        query {
            search(query: null, filterBy: "world")
        }
    """)
    assert result.errors
    assert len(result.errors) == 1
    error = result.errors[0]
    assert "Expected value of type 'str', found null" in str(error)
    assert "query" in str(error)
    assert "cannot be explicitly set to null" in str(error)
    assert "Use 'Maybe[str | None]'" in str(error)


def test_maybe_null_validation_rule_multiple_errors():
    """Test that multiple null violations are all reported."""

    @strawberry.input
    class TestInput:
        field1: strawberry.Maybe[str]
        field2: strawberry.Maybe[int]
        field3: strawberry.Maybe[str | None]  # This one allows null

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def test(self, input: TestInput) -> str:
            return "success"

    schema = strawberry.Schema(query=Query, mutation=Mutation)

    # Test with multiple nulls - should get multiple errors
    result = schema.execute_sync("""
        mutation {
            test(input: { field1: null, field2: null, field3: null })
        }
    """)
    assert result.errors
    assert len(result.errors) == 2  # field1 and field2 should fail, field3 should pass

    error_messages = [str(error) for error in result.errors]
    assert any("field1" in msg for msg in error_messages)
    assert any("field2" in msg for msg in error_messages)
    # field3 should NOT generate an error because it allows null


def test_maybe_null_validation_rule_nested_input():
    """Test validation works with nested input objects."""

    @strawberry.input
    class NestedInput:
        value: strawberry.Maybe[str]

    @strawberry.input
    class TestInput:
        nested: NestedInput

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def test(self, input: TestInput) -> str:
            return "success"

    schema = strawberry.Schema(query=Query, mutation=Mutation)

    # Test with null in nested input
    result = schema.execute_sync("""
        mutation {
            test(input: { nested: { value: null } })
        }
    """)
    assert result.errors
    assert len(result.errors) == 1
    error = result.errors[0]
    assert "Expected value of type 'str', found null" in str(error)
    assert "value" in str(error)


def test_maybe_null_validation_rule_different_types():
    """Test validation works with different field types."""

    @strawberry.input
    class TestInput:
        string_field: strawberry.Maybe[str]
        int_field: strawberry.Maybe[int]
        bool_field: strawberry.Maybe[bool]
        list_field: strawberry.Maybe[list[str]]

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def test(self, input: TestInput) -> str:
            return "success"

    schema = strawberry.Schema(query=Query, mutation=Mutation)

    # Test each field type with null
    test_cases = [
        ("stringField", "str"),
        ("intField", "int"),
        ("boolField", "bool"),
        ("listField", "list[str]"),
    ]

    for field_name, type_name in test_cases:
        result = schema.execute_sync(f"""
            mutation {{
                test(input: {{ {field_name}: null }})
            }}
        """)
        assert result.errors
        assert len(result.errors) == 1
        error = result.errors[0]
        assert f"Expected value of type '{type_name}', found null" in str(error)


def test_maybe_null_validation_rule_custom_graphql_names():
    """Test validation works with custom GraphQL field names."""

    @strawberry.input
    class TestInput:
        internal_name: strawberry.Maybe[str] = strawberry.field(name="customName")

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def test(self, input: TestInput) -> str:
            return "success"

    schema = strawberry.Schema(query=Query, mutation=Mutation)

    # Test with custom GraphQL name
    result = schema.execute_sync("""
        mutation {
            test(input: { customName: null })
        }
    """)
    assert result.errors
    assert len(result.errors) == 1
    error = result.errors[0]
    assert "customName" in str(error)


async def test_maybe_null_validation_rule_auto_camel_case_false():
    """Test MaybeNullValidationRule validates snake_case fields when auto_camel_case=False."""

    @strawberry.input
    class TestInput:
        strict_field: strawberry.Maybe[str]
        flexible_field: strawberry.Maybe[str | None]

    executed: list[str] = []

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def log_event(self) -> str:
            executed.append("log_event")
            return "logged"

        @strawberry.mutation
        def test(self, input: TestInput) -> str:
            executed.append("test")
            return "success"

    schema = strawberry.Schema(
        query=Query,
        mutation=Mutation,
        config=StrawberryConfig(auto_camel_case=False),
    )

    invalid_query = """
        mutation {
            log_event
            test(input: { strict_field: null, flexible_field: "world" })
        }
    """

    validation_errors = validate(
        schema._schema, parse(invalid_query), [MaybeNullValidationRule]
    )
    assert len(validation_errors) == 1
    assert isinstance(validation_errors[0], StrawberryInputCoercionError)
    assert "Field 'strict_field' of type 'Maybe[str]'" in str(validation_errors[0])

    sync_result = schema.execute_sync(invalid_query)
    assert executed == []
    assert sync_result.errors
    assert len(sync_result.errors) == 1
    assert sync_result.errors[0].path is None
    assert isinstance(sync_result.errors[0], StrawberryInputCoercionError)
    assert "Field 'strict_field' of type 'Maybe[str]'" in str(sync_result.errors[0])

    async_result = await schema.execute(invalid_query)
    assert executed == []
    assert async_result.errors
    assert len(async_result.errors) == 1
    assert async_result.errors[0].path is None
    assert isinstance(async_result.errors[0], StrawberryInputCoercionError)

    valid_result = schema.execute_sync("""
        mutation {
            test(input: { strict_field: "hello", flexible_field: null })
        }
    """)
    assert not valid_result.errors
    assert valid_result.data == {"test": "success"}


def test_maybe_null_validation_rule_auto_camel_case_false_does_not_conflate_names():
    """With auto_camel_case=False, snake_case and camelCase fields stay distinct."""

    @strawberry.input
    class ConflictingInput:
        first_name: strawberry.Maybe[str]
        firstName: strawberry.Maybe[str | None]  # noqa: N815

    @strawberry.type
    class Query:
        @strawberry.field
        def update(self, input: ConflictingInput) -> str:
            return repr(input.firstName)

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(auto_camel_case=False),
    )

    # firstName allows null; it must not be mistaken for to_camel_case("first_name")
    valid_result = schema.execute_sync("{ update(input: { firstName: null }) }")
    assert not valid_result.errors
    assert valid_result.data == {"update": "Some(None)"}

    # first_name forbids null and must be caught at validation time
    invalid_query = "{ update(input: { first_name: null }) }"
    validation_errors = validate(
        schema._schema, parse(invalid_query), [MaybeNullValidationRule]
    )
    assert len(validation_errors) == 1
    assert "Field 'first_name' of type 'Maybe[str]'" in str(validation_errors[0])


def test_maybe_null_validation_rule_custom_name_converter():
    """Test MaybeNullValidationRule respects custom NameConverter field names."""

    class PrefixNameConverter(NameConverter):
        def from_field(self, field) -> str:
            return f"prefix_{field.python_name}"

    @strawberry.input
    class TestInput:
        strict_field: strawberry.Maybe[str]
        flexible_field: strawberry.Maybe[str | None]

    executed: list[str] = []

    @strawberry.type
    class Query:
        @strawberry.field
        def check(self, input: TestInput) -> str:
            executed.append("check")
            return "ok"

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(name_converter=PrefixNameConverter()),
    )

    invalid_query = "{ prefix_check(input: { prefix_strict_field: null }) }"
    validation_errors = validate(
        schema._schema, parse(invalid_query), [MaybeNullValidationRule]
    )
    assert len(validation_errors) == 1
    assert "Field 'prefix_strict_field' of type 'Maybe[str]'" in str(
        validation_errors[0]
    )

    result = schema.execute_sync(invalid_query)
    assert executed == []
    assert result.errors
    assert len(result.errors) == 1
    assert result.errors[0].path is None

    valid_result = schema.execute_sync(
        "{ prefix_check(input: { prefix_flexible_field: null }) }"
    )
    assert not valid_result.errors
    assert valid_result.data == {"prefix_check": "ok"}


def test_maybe_null_validation_rule_generic_input_subclass():
    """Test MaybeNullValidationRule resolves TypeVars on generic input subclasses."""
    T = TypeVar("T")

    @strawberry.input
    class GenericBox(Generic[T]):
        value: strawberry.Maybe[T]

    @strawberry.input
    class StrSubBox(GenericBox[str]):
        pass

    @strawberry.input
    class OptStrSubBox(GenericBox[str | None]):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def check_strict(self, box: StrSubBox) -> str:
            return repr(box.value)

        @strawberry.field
        def check_opt(self, box: OptStrSubBox) -> str:
            return repr(box.value)

    schema = strawberry.Schema(query=Query)

    # Specialized Maybe[str | None] must allow explicit null
    opt_result = schema.execute_sync("{ checkOpt(box: { value: null }) }")
    assert not opt_result.errors
    assert opt_result.data == {"checkOpt": "Some(None)"}

    # Specialized Maybe[str] must reject null with resolved type name 'str'
    strict_result = schema.execute_sync("{ checkStrict(box: { value: null }) }")
    assert strict_result.errors
    assert len(strict_result.errors) == 1
    assert strict_result.errors[0].path is None
    assert "Expected value of type 'str', found null" in str(strict_result.errors[0])
    assert "Field 'value' of type 'Maybe[str]'" in str(strict_result.errors[0])


def test_maybe_null_validation_rule_nested_generic_maybe_subclass():
    """Nested Maybe[Maybe[str]] from generic specialization must still reject null."""
    T = TypeVar("T")

    @strawberry.input
    class Box(Generic[T]):
        value: strawberry.Maybe[T]

    @strawberry.input
    class Nested(Box[strawberry.Maybe[str]]):
        pass

    executed: list[str] = []

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "world"

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def first(self) -> str:
            executed.append("first")
            return "ok"

        @strawberry.mutation
        def second(self, box: Nested) -> str:
            executed.append("second")
            return repr(box.value)

    schema = strawberry.Schema(query=Query, mutation=Mutation)

    invalid_query = "mutation { first second(box: { value: null }) }"
    validation_errors = validate(
        schema._schema, parse(invalid_query), [MaybeNullValidationRule]
    )
    assert len(validation_errors) == 1
    assert isinstance(validation_errors[0], StrawberryInputCoercionError)
    assert "Expected value of type 'str', found null" in str(validation_errors[0])
    assert "Field 'value' of type 'Maybe[str]'" in str(validation_errors[0])

    result = schema.execute_sync(invalid_query)
    assert executed == []
    assert result.errors
    assert len(result.errors) == 1
    assert result.errors[0].path is None
    assert isinstance(result.errors[0], StrawberryInputCoercionError)


def test_maybe_null_validation_rule_variable_default_value_snake_case():
    """Test MaybeNullValidationRule validates variable default values with auto_camel_case=False."""

    @strawberry.input
    class TestInput:
        strict_field: strawberry.Maybe[str]

    executed: list[str] = []

    @strawberry.type
    class Query:
        @strawberry.field
        def check(self, input: TestInput) -> str:
            executed.append("check")
            return "ok"

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(auto_camel_case=False),
    )

    invalid_query = """
        query($input: TestInput = { strict_field: null }) {
            check(input: $input)
        }
    """
    validation_errors = validate(
        schema._schema, parse(invalid_query), [MaybeNullValidationRule]
    )
    assert len(validation_errors) == 1
    assert "Field 'strict_field' of type 'Maybe[str]'" in str(validation_errors[0])

    result = schema.execute_sync(invalid_query)
    assert executed == []
    assert result.errors
    assert len(result.errors) == 1
    assert result.errors[0].path is None
