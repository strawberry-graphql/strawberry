"""Tests for resolving the specialization of a generic type an object belongs to.

An instance of a generic class doesn't record its type arguments, so when a
field typed as a union or an interface returns one, Strawberry compares the
values of its generic fields with the type arguments of each specialization.
"""

import dataclasses
from typing import Any, Generic, TypeVar

import pytest

import strawberry
from strawberry.permission import BasePermission
from strawberry.scalars import JSON

A = TypeVar("A")
B = TypeVar("B")
T = TypeVar("T")


class AlwaysDeny(BasePermission):
    message = "Not authorized"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


@strawberry.type
class User:
    name: str


@strawberry.type
class Article:
    body: str


@strawberry.type
class Memo:
    body: str = strawberry.field(permission_classes=[AlwaysDeny])


@strawberry.interface
class Result:
    id: strawberry.ID = strawberry.ID("1")


@pytest.mark.parametrize("field", ["union", "interface"])
def test_every_generic_field_decides_the_type(field: str):
    @strawberry.type
    class Change(Result, Generic[A, B]):
        actor: A
        subject: B

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Change[User, Article] | Change[User, Memo]:
            return Change(actor=User(name="ada"), subject=Memo(body="secret"))

        @strawberry.field
        def interface(self) -> Result:
            return Change(actor=User(name="ada"), subject=Memo(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(
        f"""{{
            {field} {{
                __typename
                ... on UserArticleChange {{ subject {{ body }} }}
                ... on UserMemoChange {{ subject {{ body }} }}
            }}
        }}"""
    )

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Not authorized"
    assert "secret" not in str(result)


@pytest.mark.parametrize("field", ["union", "interface"])
def test_optional_generic_fields_decide_the_type(field: str):
    @strawberry.type
    class Lookup(Result, Generic[T]):
        subject: T | None

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Lookup[Article] | Lookup[Memo]:
            return Lookup(subject=Memo(body="secret"))

        @strawberry.field
        def interface(self) -> Result:
            return Lookup(subject=Memo(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "MemoLookup"}}


def test_none_in_optional_generic_fields_is_undecided():
    @strawberry.type
    class Lookup(Generic[T]):
        subject: T | None

    @strawberry.type
    class Query:
        @strawberry.field
        def lookup(self) -> Lookup[Article] | Lookup[Memo]:
            return Lookup(subject=None)

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ lookup { __typename } }")

    assert not result.errors
    assert result.data == {"lookup": {"__typename": "ArticleLookup"}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_empty_lists_do_not_decide_the_type(field: str):
    @strawberry.type
    class Versioned(Result, Generic[T]):
        previous: list[T]
        subject: T

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Versioned[Article] | Versioned[Memo]:
            return Versioned(previous=[], subject=Memo(body="secret"))

        @strawberry.field
        def interface(self) -> Result:
            return Versioned(previous=[], subject=Memo(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "MemoVersioned"}}


def test_none_items_in_lists_are_undecided():
    @strawberry.type
    class Page(Generic[T]):
        items: list[T | None]

    @strawberry.type
    class Query:
        @strawberry.field
        def page(self) -> Page[Article] | Page[Memo]:
            return Page(items=[None, Memo(body="secret")])

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ page { __typename } }")

    assert not result.errors
    assert result.data == {"page": {"__typename": "MemoPage"}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_nested_generic_fields_decide_the_type(field: str):
    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Connection(Result, Generic[T]):
        edges: list[Edge[T]]

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Connection[Article] | Connection[Memo]:
            return Connection(edges=[Edge(node=Memo(body="secret"))])

        @strawberry.field
        def interface(self) -> Result:
            return Connection(edges=[Edge(node=Memo(body="secret"))])

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "MemoConnection"}}


def test_fields_with_resolvers_do_not_decide_the_type():
    @strawberry.type
    class Edge(Generic[T]):
        nodes: list[T]

        @strawberry.field
        def first(self) -> T:
            return self.nodes[0]

    @strawberry.type
    class Query:
        @strawberry.field
        def edge(self) -> Edge[Article] | Edge[Memo]:
            return Edge(nodes=[Memo(body="secret")])

        @strawberry.field
        def empty_edge(self) -> Edge[Article] | Edge[Memo]:
            return Edge(nodes=[])

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ edge { __typename } emptyEdge { __typename } }")

    assert not result.errors
    assert result.data == {
        "edge": {"__typename": "MemoEdge"},
        "emptyEdge": {"__typename": "ArticleEdge"},
    }


def test_type_arguments_that_cannot_be_checked_are_undecided():
    @strawberry.type
    class Change(Generic[A, B]):
        actor: A
        subject: B

    @strawberry.type
    class Fallback:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def json_change(self) -> Fallback | Change[User, JSON]:
            return Change(actor=User(name="ada"), subject={"key": "value"})

        @strawberry.field
        def id_change(self) -> Fallback | Change[User, strawberry.ID]:
            return Change(actor=User(name="ada"), subject=strawberry.ID("1"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(
        """{
            jsonChange { __typename ... on UserJSONChange { subject } }
            idChange { __typename ... on UserIDChange { subject } }
        }"""
    )

    assert not result.errors
    assert result.data == {
        "jsonChange": {"__typename": "UserJSONChange", "subject": {"key": "value"}},
        "idChange": {"__typename": "UserIDChange", "subject": "1"},
    }


def test_container_type_arguments_decide_the_type():
    @strawberry.type
    class Change(Generic[A, B]):
        actor: A
        subject: B

    @strawberry.type
    class Query:
        @strawberry.field
        def list_change(self) -> Change[User, list[Article]] | Change[User, list[Memo]]:
            return Change(actor=User(name="ada"), subject=[Memo(body="secret")])

        @strawberry.field
        def optional_change(self) -> User | Change[User, Memo | None]:
            return Change(actor=User(name="ada"), subject=Memo(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(
        "{ listChange { __typename } optionalChange { __typename } }"
    )

    assert not result.errors
    assert result.data == {
        "listChange": {"__typename": "UserMemoListChange"},
        "optionalChange": {"__typename": "UserMemoOptionalChange"},
    }


def test_cast_values_decide_the_type():
    @dataclasses.dataclass
    class Row:
        body: str

    @strawberry.type
    class Hit(Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Article] | Hit[Memo]:
            return Hit(item=strawberry.cast(Memo, Row(body="secret")))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ hit { __typename } }")

    assert not result.errors
    assert result.data == {"hit": {"__typename": "MemoHit"}}
