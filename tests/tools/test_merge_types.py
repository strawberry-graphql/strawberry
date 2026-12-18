from textwrap import dedent

import pytest

import strawberry
from strawberry.exceptions import ConflictingInheritedFieldsError
from strawberry.schema_directive import Location
from strawberry.tools import merge_types
from strawberry.types.base import get_object_definition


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


def test_description():
    """It should attach an explicit description to the merged type"""
    ComboQuery = merge_types(
        "SuperSchema",
        (ComplexGreeter, Person),
        description="Combined root query",
    )
    definition = get_object_definition(ComboQuery, strict=True)
    assert definition.description == "Combined root query"

    schema = strawberry.Schema(query=ComboQuery)
    sdl = '''
        schema {
          query: SuperSchema
        }

        """Combined root query"""
        type SuperSchema {
          hi(name: String! = "world"): String!
          bye(name: String! = "world"): String!
          name: String!
          age: Int!
        }
    '''
    assert dedent(sdl).strip() == str(schema)


def test_directives():
    """It should attach explicit schema directives to the merged type"""

    @strawberry.schema_directive(locations=[Location.OBJECT])
    class Tag:
        name: str

    tag = Tag(name="public")
    ComboQuery = merge_types(
        "SuperSchema",
        (SimpleGreeter, Person),
        directives=[tag],
    )
    definition = get_object_definition(ComboQuery, strict=True)
    assert list(definition.directives) == [tag]

    schema = strawberry.Schema(query=ComboQuery)
    sdl = """
        directive @tag(name: String!) on OBJECT

        schema {
          query: SuperSchema
        }

        type SuperSchema @tag(name: "public") {
          hi: String!
          name: String!
          age: Int!
        }
    """
    assert dedent(sdl).strip() == str(schema)


def test_extend_and_combined_metadata():
    """It should support description, directives, and extend together"""

    @strawberry.schema_directive(locations=[Location.OBJECT], repeatable=True)
    class Tag:
        name: str

    tags = [Tag(name="a"), Tag(name="b")]
    ComboQuery = merge_types(
        "SuperSchema",
        (SimpleGreeter, Person),
        description="Extended query",
        directives=tags,
        extend=True,
    )
    definition = get_object_definition(ComboQuery, strict=True)
    assert definition.description == "Extended query"
    assert list(definition.directives) == tags
    assert definition.extend is True

    schema = strawberry.Schema(query=ComboQuery)
    sdl = '''
        directive @tag(name: String!) repeatable on OBJECT

        schema {
          query: SuperSchema
        }

        """Extended query"""
        extend type SuperSchema @tag(name: "a") @tag(name: "b") {
          hi: String!
          name: String!
          age: Int!
        }
    '''
    assert dedent(sdl).strip() == str(schema)


def test_directives_none():
    """It should accept directives=None consistently with strawberry.type"""
    ComboQuery = merge_types("SuperSchema", (SimpleGreeter, Person), directives=None)
    definition = get_object_definition(ComboQuery, strict=True)
    assert definition.directives is None
    schema = strawberry.Schema(query=ComboQuery)
    assert "type SuperSchema" in str(schema)


def test_defaults_do_not_inherit_source_metadata():
    """Omitting metadata keeps existing behavior without copying source metadata"""

    @strawberry.schema_directive(locations=[Location.OBJECT])
    class Tag:
        name: str

    @strawberry.type(description="Source A", directives=[Tag(name="a")])
    class QueryA:
        a: str

    @strawberry.type(description="Source B", directives=[Tag(name="b")], extend=True)
    class QueryB:
        b: int

    ComboQuery = merge_types("ComboQuery", (QueryA, QueryB))
    definition = get_object_definition(ComboQuery, strict=True)
    assert definition.description is None
    assert list(definition.directives) == []
    assert definition.extend is False
