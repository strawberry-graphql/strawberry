from textwrap import dedent

import pytest

import strawberry
from strawberry.exceptions import ConflictingInheritedFieldsError
from strawberry.schema_directive import Location
from strawberry.tools import merge_types


@strawberry.schema_directive(locations=[Location.OBJECT])
class CacheControl:
    max_age: int


@strawberry.type
class Person:
    @strawberry.field
    def name(self) -> str:
        return "Eve"

    @strawberry.field
    def age(self) -> int:
        return 42


@strawberry.type
class SimpleGreeter:
    @strawberry.field
    def hi(self) -> str:
        return "Hi"


@strawberry.type
class ComplexGreeter:
    @strawberry.field
    def hi(self, name: str = "world") -> str:
        return f"Hello, {name}!"

    @strawberry.field
    def bye(self, name: str = "world") -> str:
        return f"Bye, {name}!"


def test_custom_name():
    """The resulting type should have a custom name is one is specified"""
    custom_name = "SuperQuery"
    ComboQuery = merge_types(custom_name, (ComplexGreeter, Person))
    assert ComboQuery.__name__ == custom_name


def test_inheritance():
    """It should merge multiple types following the regular inheritance rules"""
    ComboQuery = merge_types("SuperType", (ComplexGreeter, Person))

    definition = ComboQuery.__strawberry_definition__
    assert len(definition.fields) == 4

    actuals = [(field.python_name, field.type) for field in definition.fields]
    expected = [("hi", str), ("bye", str), ("name", str), ("age", int)]
    assert actuals == expected


def test_empty_list():
    """It should raise when the `types` argument is empty"""
    with pytest.raises(ValueError):
        merge_types("EmptyType", ())


def test_schema():
    """It should create a valid, usable schema based on a merged query"""
    ComboQuery = merge_types("SuperSchema", (ComplexGreeter, Person))
    schema = strawberry.Schema(query=ComboQuery)

    sdl = """
        schema {
          query: SuperSchema
        }

        type SuperSchema {
          hi(name: String! = "world"): String!
          bye(name: String! = "world"): String!
          name: String!
          age: Int!
        }
    """
    assert dedent(sdl).strip() == str(schema)

    result = schema.execute_sync("query { hi }")
    assert not result.errors
    assert result.data == {"hi": "Hello, world!"}


def test_fields_override():
    """It should warn when merging results in overriding fields"""
    with pytest.warns(Warning):  # noqa: PT030
        merge_types("FieldsOverride", (ComplexGreeter, SimpleGreeter))


def test_metadata_is_not_merged_by_default():
    """Metadata of the merged types should be dropped unless it is passed"""

    @strawberry.type(
        description="Product queries",
        directives=[CacheControl(max_age=60)],
        extend=True,
    )
    class ProductQueries:
        @strawberry.field
        def product(self) -> str:
            return "product"

    @strawberry.type
    class AccountQueries:
        @strawberry.field
        def account(self) -> str:
            return "account"

    ComboQuery = merge_types("Query", (ProductQueries, AccountQueries))

    definition = ComboQuery.__strawberry_definition__
    assert definition.description is None
    assert list(definition.directives or ()) == []
    assert definition.extend is False


def test_description_can_be_set():
    ComboQuery = merge_types(
        "SuperType", (ComplexGreeter, Person), description="Merged queries"
    )

    assert ComboQuery.__strawberry_definition__.description == "Merged queries"


def test_directives_can_be_set():
    directive = CacheControl(max_age=60)
    ComboQuery = merge_types(
        "SuperType", (ComplexGreeter, Person), directives=[directive]
    )

    assert list(ComboQuery.__strawberry_definition__.directives or ()) == [directive]


def test_extend_can_be_set():
    ComboQuery = merge_types("SuperType", (ComplexGreeter, Person), extend=True)

    assert ComboQuery.__strawberry_definition__.extend is True


def test_metadata_is_printed_in_schema():
    ComboQuery = merge_types(
        "SuperType",
        (ComplexGreeter, Person),
        description="Merged queries",
        directives=[CacheControl(max_age=60)],
    )
    schema = strawberry.Schema(query=ComboQuery)

    sdl = """
        directive @cacheControl(maxAge: Int!) on OBJECT

        schema {
          query: SuperType
        }

        \"\"\"Merged queries\"\"\"
        type SuperType @cacheControl(maxAge: 60) {
          hi(name: String! = "world"): String!
          bye(name: String! = "world"): String!
          name: String!
          age: Int!
        }
    """
    assert dedent(sdl).strip() == str(schema)


def test_fields_with_different_permission_classes_conflict():
    class IsStaff(strawberry.BasePermission):
        def has_permission(
            self, source: object, info: strawberry.Info, **kwargs: object
        ) -> bool:
            return False

    @strawberry.type
    class Public:
        @strawberry.field
        def secret(self) -> str:
            return "public"

    @strawberry.type
    class Restricted:
        @strawberry.field(permission_classes=[IsStaff])
        def secret(self) -> str:
            return "restricted"

    with (
        pytest.warns(Warning, match="overridden fields: secret"),
        pytest.raises(ConflictingInheritedFieldsError, match="Field `secret`"),
    ):
        merge_types("Merged", (Public, Restricted))
