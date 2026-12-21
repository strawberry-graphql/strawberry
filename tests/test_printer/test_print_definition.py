from typing import Annotated, Generic, TypeVar

import pytest

import strawberry
from strawberry.annotation import StrawberryAnnotation
from strawberry.schema_directive import Location
from strawberry.types.union import StrawberryUnion

T = TypeVar("T")


def make_query() -> type:
    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self) -> str:
            return "hello"

    return Query


def test_object_print_definition_is_stored():
    @strawberry.type
    class Visible:
        name: str

    @strawberry.type(print_definition=False)
    class Hidden:
        name: str

    assert Visible.__strawberry_definition__.print_definition is True
    assert Hidden.__strawberry_definition__.print_definition is False


def test_input_print_definition_is_stored():
    @strawberry.input(print_definition=False)
    class HiddenInput:
        name: str

    assert HiddenInput.__strawberry_definition__.print_definition is False


def test_interface_print_definition_is_stored():
    @strawberry.interface(print_definition=False)
    class HiddenInterface:
        name: str

    assert HiddenInterface.__strawberry_definition__.print_definition is False


def test_union_print_definition_is_stored():
    @strawberry.type
    class A:
        a: str

    @strawberry.type
    class B:
        b: str

    hidden = strawberry.union("Hidden", print_definition=False)
    visible = strawberry.union("Visible")

    Annotated[A | B, hidden]
    Annotated[A | B, visible]

    assert hidden.print_definition is False
    assert visible.print_definition is True


def test_hidden_object_registered_as_schema_type_is_not_printed():
    @strawberry.type(print_definition=False)
    class Support:
        name: str

    schema = strawberry.Schema(query=make_query(), types=[Support])

    assert schema._schema.get_type("Support") is not None
    assert "type Support" not in schema.as_str()


def test_hidden_interface_registered_as_schema_type_is_not_printed():
    @strawberry.interface(print_definition=False)
    class Support:
        name: str

    schema = strawberry.Schema(query=make_query(), types=[Support])

    assert schema._schema.get_type("Support") is not None
    assert "interface Support" not in schema.as_str()


def test_hidden_union_resolved_from_annotated_is_not_printed():
    @strawberry.type
    class A:
        a: str

    @strawberry.type
    class B:
        b: str

    @strawberry.type(print_definition=False)
    class Support:
        value: Annotated[
            A | B, strawberry.union("SupportUnion", print_definition=False)
        ]

    schema = strawberry.Schema(query=make_query(), types=[Support])

    assert schema._schema.get_type("SupportUnion") is not None
    assert "union SupportUnion" not in schema.as_str()
    assert "type Support" not in schema.as_str()


@pytest.mark.parametrize("hidden_first", [True, False])
def test_union_print_definition_does_not_depend_on_registration_order(
    hidden_first: bool,
) -> None:
    @strawberry.type
    class A:
        a: str

    @strawberry.type
    class B:
        b: str

    @strawberry.type(print_definition=False)
    class SupportInferred:
        # Inferred union named "AB" with the default print_definition=True.
        value: A | B

    @strawberry.type(print_definition=False)
    class SupportHidden:
        value: Annotated[A | B, strawberry.union("AB", print_definition=False)]

    support_types = (
        [SupportHidden, SupportInferred]
        if hidden_first
        else [SupportInferred, SupportHidden]
    )

    schema = strawberry.Schema(query=make_query(), types=support_types)

    assert schema._schema.get_type("AB") is not None
    assert "union AB" not in schema.as_str()


def test_union_copy_with_keeps_specialized_generic_member() -> None:
    @strawberry.type
    class Page(Generic[T]):
        items: list[T]

    @strawberry.type
    class Other:
        x: str

    union = StrawberryUnion(
        name="PageOrOther",
        type_annotations=(StrawberryAnnotation(Page[T]), StrawberryAnnotation(Other)),
    )

    copied = union.copy_with({"T": int})

    specialized = copied.types[0]
    definition = specialized.__strawberry_definition__  # type: ignore[attr-defined]
    assert definition.is_graphql_generic is False
    assert definition.concrete_of is not None
    assert definition.concrete_of.origin is Page
    assert copied.types[1] is Other


def test_hidden_generic_specialization_is_not_printed():
    @strawberry.type(print_definition=False)
    class Support(Generic[T]):
        value: T

    schema = strawberry.Schema(query=make_query(), types=[Support[int]])

    assert schema._schema.get_type("IntSupport") is not None
    assert "type IntSupport" not in schema.as_str()


def test_federation_decorators_accept_print_definition():
    @strawberry.federation.type(print_definition=False)
    class FederatedType:
        name: str

    @strawberry.federation.input(print_definition=False)
    class FederatedInput:
        name: str

    @strawberry.federation.interface(print_definition=False)
    class FederatedInterface:
        name: str

    federated_union = strawberry.federation.union(
        "FederatedUnion", print_definition=False
    )

    assert FederatedType.__strawberry_definition__.print_definition is False
    assert FederatedInput.__strawberry_definition__.print_definition is False
    assert FederatedInterface.__strawberry_definition__.print_definition is False
    assert federated_union.print_definition is False


def test_hidden_input_used_only_by_hidden_directive_is_not_printed():
    @strawberry.input(print_definition=False)
    class HiddenConfig:
        reason: str

    @strawberry.schema_directive(
        locations=[Location.FIELD_DEFINITION], print_definition=False
    )
    class Hidden:
        config: HiddenConfig | None = strawberry.UNSET

    @strawberry.type
    class Query:
        name: str = strawberry.field(default="Patrick", directives=[Hidden()])

    schema = strawberry.Schema(query=Query)

    # The type stays in the schema, available to introspection and execution,
    # even though its definition is not printed.
    assert schema._schema.get_type("HiddenConfig") is not None
    assert schema.as_str() == "type Query {\n  name: String! @hidden\n}"


def test_hidden_object_referenced_by_visible_field_is_printed():
    @strawberry.type(print_definition=False)
    class Hidden:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def hidden(self) -> Hidden:
            return Hidden(name="hidden")

    schema = strawberry.Schema(query=Query)

    assert "type Hidden {" in schema.as_str()
    assert schema.execute_sync("{ hidden { name } }").data == {
        "hidden": {"name": "hidden"}
    }


def test_hidden_interface_implemented_by_visible_type_is_printed():
    @strawberry.interface(print_definition=False)
    class Node:
        id: strawberry.ID

    @strawberry.type
    class Item(Node):
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def item(self) -> Item:
            return Item(id=strawberry.ID("1"), name="item")

    schema = strawberry.Schema(query=Query)

    assert "interface Node {" in schema.as_str()
    assert schema._schema.get_type("Node") is not None


def test_hidden_union_referenced_by_visible_field_is_printed():
    @strawberry.type
    class A:
        a: str

    @strawberry.type
    class B:
        b: str

    MyUnion = Annotated[A | B, strawberry.union("MyUnion", print_definition=False)]

    @strawberry.type
    class Query:
        @strawberry.field
        def value(self) -> MyUnion:
            return A(a="a")

    schema = strawberry.Schema(query=Query)

    assert "union MyUnion = A | B" in schema.as_str()
    assert schema.execute_sync("{ value { ... on A { a } } }").data == {
        "value": {"a": "a"}
    }
