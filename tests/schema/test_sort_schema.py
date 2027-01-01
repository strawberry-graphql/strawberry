import textwrap
from enum import Enum

from graphql import (
    GraphQLDeferDirective,
    GraphQLStreamDirective,
    introspection_types,
    specified_directives,
)

import strawberry
from strawberry.printer import print_schema
from strawberry.schema.config import StrawberryConfig


def test_sort_schema_export():
    @strawberry.type
    class User:
        z_field: str
        a_field: int

    @strawberry.type
    class Query:
        c_user: User
        a_hello: str
        b_number: int

    @strawberry.type
    class Mutation:
        z_action: str
        a_action: str

    schema = strawberry.Schema(
        query=Query,
        mutation=Mutation,
        config=StrawberryConfig(sort_schema=True),
    )

    expected = """
    type Mutation {
      aAction: String!
      zAction: String!
    }

    type Query {
      aHello: String!
      bNumber: Int!
      cUser: User!
    }

    type User {
      aField: Int!
      zField: String!
    }
    """

    assert print_schema(schema) == textwrap.dedent(expected).strip()


def test_sort_schema_export_interfaces_and_inputs():
    @strawberry.interface
    class Node:
        id: strawberry.ID

    @strawberry.interface
    class Named:
        name: str

    @strawberry.type
    class User(Node, Named):
        z_score: int
        age: int

    @strawberry.input
    class UserFilter:
        z_name: str
        age: int

    @strawberry.type
    class Query:
        @strawberry.field
        def users(self, first: int, filter: UserFilter) -> list[Node]:
            return []

    schema = strawberry.Schema(
        query=Query,
        types=[User],
        config=StrawberryConfig(sort_schema=True),
    )

    expected = """
    interface Named {
      name: String!
    }

    interface Node {
      id: ID!
    }

    type Query {
      users(filter: UserFilter!, first: Int!): [Node!]!
    }

    type User implements Named & Node {
      age: Int!
      id: ID!
      name: String!
      zScore: Int!
    }

    input UserFilter {
      age: Int!
      zName: String!
    }
    """

    assert print_schema(schema) == textwrap.dedent(expected).strip()


def test_sort_schema_introspection():
    @strawberry.type
    class Query:
        c_field: str
        a_field: str
        b_field: str

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(sort_schema=True),
    )

    query = """
    {
      __schema {
        queryType {
          fields {
            name
          }
        }
      }
    }
    """

    result = schema.execute_sync(query)
    assert not result.errors
    assert result.data == {
        "__schema": {
            "queryType": {
                "fields": [
                    {"name": "aField"},
                    {"name": "bField"},
                    {"name": "cField"},
                ]
            }
        }
    }


@strawberry.enum
class Color(Enum):
    RED = "red"
    BLUE = "blue"


def test_sort_schema_enum_argument():
    @strawberry.type
    class Query:
        @strawberry.field
        def color_name(self, color: Color) -> str:
            assert isinstance(color, Color)
            return color.name

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(sort_schema=True),
    )

    result = schema.execute_sync("{ colorName(color: BLUE) }")
    assert not result.errors
    assert result.data == {"colorName": "BLUE"}

    result = schema.execute_sync(
        "query ($color: Color!) { colorName(color: $color) }",
        variable_values={"color": "BLUE"},
    )
    assert not result.errors
    assert result.data == {"colorName": "BLUE"}


def test_sort_schema_enum_return():
    @strawberry.type
    class Query:
        @strawberry.field
        def color(self) -> Color:
            return Color.BLUE

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(sort_schema=True),
    )

    result = schema.execute_sync("{ color }")
    assert not result.errors
    assert result.data == {"color": "BLUE"}


def test_sort_schema_export_enum_default():
    @strawberry.type
    class Query:
        @strawberry.field
        def paint(self, size: int = 1, color: Color = Color.RED) -> str:
            return "painted"

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(sort_schema=True),
    )

    expected = """
    enum Color {
      BLUE
      RED
    }

    type Query {
      paint(color: Color! = RED, size: Int! = 1): String!
    }
    """

    assert print_schema(schema) == textwrap.dedent(expected).strip()


def test_sort_schema_union_return():
    @strawberry.type
    class Zebra:
        stripes: int

    @strawberry.type
    class Ant:
        legs: int

    @strawberry.type
    class Query:
        @strawberry.field
        def animal(self) -> Zebra | Ant:
            return Ant(legs=6)

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(sort_schema=True),
    )

    result = schema.execute_sync("{ animal { __typename ... on Ant { legs } } }")
    assert not result.errors
    assert result.data == {"animal": {"__typename": "Ant", "legs": 6}}


def test_sort_schema_does_not_change_shared_types():
    @strawberry.type
    class Query:
        b_field: str
        a_field: str

    def get_shared_orders() -> dict[str, list[str]]:
        orders = {
            name: list(getattr(type_, "fields", None) or getattr(type_, "values", {}))
            for name, type_ in introspection_types.items()
        }
        for directive in (
            *specified_directives,
            GraphQLDeferDirective,
            GraphQLStreamDirective,
        ):
            orders[f"@{directive.name}"] = [
                *directive.args,
                *(location.name for location in directive.locations),
            ]
        return orders

    unsorted_schema = strawberry.Schema(query=Query)
    unsorted_sdl = print_schema(unsorted_schema)
    shared_orders = get_shared_orders()

    strawberry.Schema(
        query=Query,
        config=StrawberryConfig(
            sort_schema=True,
            enable_experimental_incremental_execution=True,
        ),
    )

    assert get_shared_orders() == shared_orders
    assert print_schema(unsorted_schema) == unsorted_sdl
