import dataclasses
import textwrap
from operator import getitem
from pathlib import Path
from typing import Generic, TypeVar

import pytest

import strawberry
from strawberry import relay
from strawberry.exceptions import DuplicatedFieldError
from strawberry.extensions.field_extension import FieldExtension
from strawberry.printer import print_schema
from strawberry.schema.config import StrawberryConfig
from strawberry.types.field import StrawberryField
from strawberry.types.info import Info


def test_custom_field():
    class CustomField(StrawberryField):
        def get_result(self, root, info, args, kwargs):
            return getattr(root, self.python_name) * 2

    @strawberry.type
    class Query:
        a: str = CustomField(default="Example")  # type: ignore

    schema = strawberry.Schema(query=Query)

    query = "{ a }"

    result = schema.execute_sync(query, root_value=Query())

    assert not result.errors
    assert result.data == {"a": "ExampleExample"}


def test_default_resolver_gets_attribute():
    @strawberry.type
    class User:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> User:
            return User(name="Patrick")

    schema = strawberry.Schema(query=Query)

    query = "{ user { name } }"

    result = schema.execute_sync(query)

    assert not result.errors
    assert result.data
    assert result.data["user"]["name"] == "Patrick"


def test_can_change_default_resolver():
    @strawberry.type
    class User:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> User:
            return {"name": "Patrick"}  # type: ignore

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(default_resolver=getitem),
    )

    query = "{ user { name } }"

    result = schema.execute_sync(query)

    assert not result.errors
    assert result.data
    assert result.data["user"]["name"] == "Patrick"


def test_field_metadata():
    @strawberry.type
    class Query:
        a: str = strawberry.field(default="Example", metadata={"Foo": "Bar"})

    (a,) = dataclasses.fields(Query)
    assert a.metadata == {"Foo": "Bar"}


def test_field_type_priority():
    """Prioritise the field annotation on the class over the resolver annotation."""

    def my_resolver() -> str:
        return "1.33"

    @strawberry.type
    class Query:
        a: float = strawberry.field(resolver=my_resolver)

    schema = strawberry.Schema(Query)

    expected = """
    type Query {
      a: Float!
    }
    """

    assert print_schema(schema) == textwrap.dedent(expected).strip()

    query = "{ a }"

    result = schema.execute_sync(query, root_value=Query())

    assert not result.errors
    assert result.data == {
        "a": 1.33,
    }


def test_field_type_override():
    @strawberry.type
    class Query:
        a: float = strawberry.field(graphql_type=str)
        b = strawberry.field(graphql_type=int)

        @strawberry.field(graphql_type=float)
        def c(self):
            return "3.4"

    schema = strawberry.Schema(Query)

    expected = """
    type Query {
      a: String!
      b: Int!
      c: Float!
    }
    """

    assert print_schema(schema) == textwrap.dedent(expected).strip()

    query = "{ a, b, c }"

    result = schema.execute_sync(query, root_value=Query(a=1.33, b=2))

    assert not result.errors
    assert result.data == {
        "a": "1.33",
        "b": 2,
        "c": 3.4,
    }


def test_field_type_default():
    @strawberry.type
    class User:
        name: str = "James"

    @strawberry.type
    class Query:
        @strawberry.field
        def a(self) -> User:
            return User()

    schema = strawberry.Schema(Query)

    expected = """
    type Query {
      a: User!
    }

    type User {
      name: String!
    }
    """

    assert print_schema(schema) == textwrap.dedent(expected).strip()


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match="Field `slot_info` is defined multiple times on type `Example`",
)
def test_annotation_and_decorated_async_resolver_raises_duplicated_field_error():
    @strawberry.type
    class Example:
        id: int
        slot_info: str

        @strawberry.field
        async def slot_info(self, info: Info) -> str | None:
            return None


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match="Field `slot_info` is defined multiple times on type `Example`",
)
def test_decorated_resolver_then_annotation_raises_duplicated_field_error():
    @strawberry.type
    class Example:
        @strawberry.field
        def slot_info(self) -> str | None:
            return None

        slot_info: str


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match="Field `save` is defined multiple times on type `Mutation`",
)
def test_annotation_and_mutation_decorator_raises_duplicated_field_error():
    @strawberry.type
    class Mutation:
        save: bool

        @strawberry.mutation
        def save(self) -> bool:
            return True


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match="Field `slot_info` is defined multiple times on type `Example`",
)
def test_annotation_and_staticmethod_resolver_raises_duplicated_field_error():
    @strawberry.type
    class Example:
        slot_info: str

        @strawberry.field
        @staticmethod
        def slot_info() -> str:
            return "value"


def test_explicit_resolver_from_the_class_body_is_not_a_duplicated_field():
    @strawberry.type
    class Query:
        def answer() -> int:
            return 42

        answer: str = strawberry.field(resolver=answer)

    result = strawberry.Schema(query=Query).execute_sync("{ answer }")
    assert not result.errors
    assert result.data == {"answer": "42"}


@pytest.mark.parametrize("decorator_form", [True, False])
def test_resolver_with_the_same_qualname_is_not_a_duplicated_field(decorator_form):
    def helper() -> str:
        return "from another module"

    helper.__module__ = "helpers"
    helper.__qualname__ = f"{test_resolver_with_the_same_qualname_is_not_a_duplicated_field.__qualname__}.<locals>.Query.answer"

    @strawberry.type
    class Query:
        answer: str = (
            strawberry.field(helper)
            if decorator_form
            else strawberry.field(resolver=helper)
        )

    result = strawberry.Schema(query=Query).execute_sync("{ answer }")
    assert not result.errors
    assert result.data == {"answer": "from another module"}


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match=(
        "Fields `a` and `b` on type `Example` both map to the GraphQL field name `abc`"
    ),
)
def test_duplicate_explicit_graphql_field_name_raises_error():
    @strawberry.type
    class Example:
        a: int = strawberry.field(name="abc")
        b: str = strawberry.field(name="abc")

    @strawberry.type
    class Query:
        example: Example

    strawberry.Schema(query=Query)


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match=(
        "Fields `a` and `b` on type `ExampleInput` both map to the GraphQL "
        "field name `abc`"
    ),
)
def test_duplicate_explicit_graphql_name_on_input_raises_error():
    @strawberry.input
    class ExampleInput:
        a: int = strawberry.field(name="abc")
        b: str = strawberry.field(name="abc")

    @strawberry.type
    class Query:
        @strawberry.field
        def check(self, inp: ExampleInput) -> int:
            return 1

    strawberry.Schema(query=Query)


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match=(
        "Fields `a` and `b` on type `Node` both map to the GraphQL field name `abc`"
    ),
)
def test_duplicate_explicit_graphql_name_on_interface_raises_error():
    @strawberry.interface
    class Node:
        a: int = strawberry.field(name="abc")
        b: str = strawberry.field(name="abc")

    @strawberry.type
    class Query:
        node: Node

    strawberry.Schema(query=Query)


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match=(
        "Fields `foo_bar` and `fooBar` on type `Example` both map to the GraphQL "
        "field name `fooBar`"
    ),
)
def test_camel_case_field_name_collision_raises_error():
    @strawberry.type
    class Example:
        foo_bar: int
        fooBar: str  # noqa: N815

    @strawberry.type
    class Query:
        example: Example

    strawberry.Schema(query=Query)


def test_camel_case_collision_allowed_when_auto_camel_case_disabled():
    @strawberry.type
    class Example:
        foo_bar: int
        fooBar: str  # noqa: N815

    @strawberry.type
    class Query:
        example: Example

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(auto_camel_case=False),
    )

    expected = """
    type Example {
      foo_bar: Int!
      fooBar: String!
    }

    type Query {
      example: Example!
    }
    """

    assert print_schema(schema) == textwrap.dedent(expected).strip()


def test_subclass_override_by_python_name_is_allowed():
    @strawberry.type
    class Base:
        slot_info: str
        alias: int = strawberry.field(name="abc")

    @strawberry.type
    class Child(Base):
        @strawberry.field
        def slot_info(self) -> str:
            return "overridden"

        alias: int = strawberry.field(name="abc")

    @strawberry.type
    class Query:
        @strawberry.field
        def child(self) -> Child:
            return Child(alias=1)

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ child { slotInfo abc } }")
    assert not result.errors
    assert result.data == {"child": {"slotInfo": "overridden", "abc": 1}}


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match=(
        "Fields `a` and `b` on type `Child` both map to the GraphQL field name `abc`"
    ),
)
def test_subclass_graphql_name_collision_with_inherited_field_raises_error():
    @strawberry.type
    class Base:
        a: int = strawberry.field(name="abc")

    @strawberry.type
    class Child(Base):
        b: str = strawberry.field(name="abc")

    @strawberry.type
    class Query:
        child: Child

    strawberry.Schema(query=Query)


@pytest.mark.parametrize("attribute", ["python_name", "graphql_name"])
def test_field_extension_can_change_the_graphql_name(attribute: str):
    class RenameExtension(FieldExtension):
        def apply(self, field: StrawberryField) -> None:
            setattr(field, attribute, "renamed")

        def resolve(self, next_, source, info, **kwargs: object):
            return next_(source, info, **kwargs)

    @strawberry.type
    class Query:
        @strawberry.field(extensions=[RenameExtension()])
        def value(self) -> str:
            return "hi"

    result = strawberry.Schema(query=Query).execute_sync("{ renamed }")
    assert not result.errors
    assert result.data == {"renamed": "hi"}


def test_private_field_does_not_collide_with_graphql_field_name():
    @strawberry.type
    class Example:
        secret: strawberry.Private[int]
        public: str = strawberry.field(name="secret")

    @strawberry.type
    class Query:
        @strawberry.field
        def example(self) -> Example:
            return Example(secret=1, public="ok")

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync("{ example { secret } }")
    assert not result.errors
    assert result.data == {"example": {"secret": "ok"}}


def test_strawberry_type_can_override_relay_node_id_field():
    @strawberry.type
    class Fruit(relay.Node):
        code: relay.NodeID[int]

        @strawberry.field
        def id(self) -> relay.GlobalID:
            return relay.GlobalID("Fruit", f"custom-{self.code}")

    @strawberry.type
    class Query:
        @strawberry.field
        def fruit(self) -> Fruit:
            return Fruit(code=1)

    result = strawberry.Schema(query=Query).execute_sync("{ fruit { id } }")
    assert not result.errors
    assert result.data == {"fruit": {"id": relay.to_base64("Fruit", "custom-1")}}


def test_relay_node_keeps_node_id_when_id_is_node_id_or_renamed():
    @strawberry.type
    class Berry(relay.Node):
        id: relay.NodeID[int]

    @strawberry.type
    class Citrus(relay.Node):
        code: relay.NodeID[int]
        id: str = strawberry.field(name="customId")

    @strawberry.type
    class Query:
        @strawberry.field
        def berry(self) -> Berry:
            return Berry(id=2)

        @strawberry.field
        def citrus(self) -> Citrus:
            return Citrus(code=3, id="lemon")

    result = strawberry.Schema(query=Query).execute_sync(
        "{ berry { id } citrus { id customId } }"
    )
    assert not result.errors
    assert result.data == {
        "berry": {"id": relay.to_base64("Berry", 2)},
        "citrus": {"id": relay.to_base64("Citrus", 3), "customId": "lemon"},
    }


@pytest.mark.raises_strawberry_exception(
    DuplicatedFieldError,
    match="Fields `_id` and `other` on type `Fruit` both map to the GraphQL field name `id`",
)
def test_relay_node_other_field_named_id_raises_duplicated_field_error():
    @strawberry.type
    class Fruit(relay.Node):
        code: relay.NodeID[int]
        other: str = strawberry.field(name="id")

    @strawberry.type
    class Query:
        fruit: Fruit

    strawberry.Schema(query=Query)


def test_generic_type_duplicate_field_points_to_user_class_source():
    T = TypeVar("T")

    @strawberry.type
    class Box(Generic[T]):
        a: T = strawberry.field(name="dup")
        b: str = strawberry.field(name="dup")

    @strawberry.type
    class Query:
        box: Box[int]

    with pytest.raises(
        DuplicatedFieldError,
        match=(
            "Fields `a` and `b` on type `Box` both map to the GraphQL field name `dup`"
        ),
    ) as exc_info:
        strawberry.Schema(query=Query)

    assert exc_info.value.cls is Box
    source = exc_info.value.exception_source
    assert source is not None
    assert source.path.resolve() == Path(__file__).resolve()
