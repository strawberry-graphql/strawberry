"""Tests for resolving the specialization of a generic type an object belongs to.

An instance of a generic class doesn't record its type arguments, so when a
field typed as a union or an interface returns one, Strawberry compares the
values of its generic fields with the type arguments of each specialization.
"""

import abc
import dataclasses
from typing import Annotated, Any, Generic, TypeVar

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

    result = schema.execute_sync("{ edge { __typename } }")

    assert not result.errors
    assert result.data == {"edge": {"__typename": "MemoEdge"}}

    # the resolver can return a value of either type argument, and nothing
    # stored tells which one
    result = schema.execute_sync("{ emptyEdge { __typename } }")

    assert result.data is None
    assert result.errors is not None
    assert "more than one is possible: ArticleEdge, MemoEdge" in (
        result.errors[0].message
    )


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


def test_values_cast_to_a_type_implementing_an_interface_decide_the_type():
    @dataclasses.dataclass
    class Row:
        id: int

    @strawberry.interface
    class Node:
        id: int

    @strawberry.type
    class Page(Node):
        pass

    @strawberry.type
    class Hit(Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Node] | Hit[Memo]:
            return Hit(item=strawberry.cast(Page, Row(id=1)))

        @strawberry.field
        def exact(self) -> Hit[Node] | Hit[Page]:
            return Hit(item=strawberry.cast(Page, Row(id=1)))

    schema = strawberry.Schema(query=Query, types=[Page])

    result = schema.execute_sync(
        """{
            hit { __typename ... on NodeHit { item { __typename id } } }
            exact { __typename }
        }"""
    )

    assert not result.errors
    assert result.data == {
        "hit": {"__typename": "NodeHit", "item": {"__typename": "Page", "id": 1}},
        "exact": {"__typename": "PageHit"},
    }


@strawberry.type
class Draft(Article):
    body: str = strawberry.field(permission_classes=[AlwaysDeny])


@strawberry.type
class FinalDraft(Draft):
    pass


@pytest.mark.parametrize("field", ["union", "reversedUnion", "interface"])
def test_exact_type_argument_wins_over_a_subclass(field: str):
    @strawberry.type
    class Hit(Result, Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Hit[Article] | Hit[Draft]:
            return Hit(item=Draft(body="secret"))

        @strawberry.field
        def reversed_union(self) -> Hit[Draft] | Hit[Article]:
            return Hit(item=Draft(body="secret"))

        @strawberry.field
        def interface(self) -> Result:
            return Hit(item=Draft(body="secret"))

    schema = strawberry.Schema(query=Query, types=[Hit[Article], Hit[Draft]])

    result = schema.execute_sync(
        f"""{{
            {field} {{
                __typename
                ... on ArticleHit {{ item {{ body }} }}
                ... on DraftHit {{ item {{ body }} }}
            }}
        }}"""
    )

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Not authorized"
    assert "secret" not in str(result)


def test_closest_specialization_wins():
    @strawberry.type
    class Hit(Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Article] | Hit[Draft]:
            return Hit(item=FinalDraft(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ hit { __typename } }")

    assert not result.errors
    assert result.data == {"hit": {"__typename": "DraftHit"}}


def test_subclass_without_a_specialization_resolves_to_its_parents():
    @strawberry.type
    class Hit(Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Article] | Hit[User]:
            return Hit(item=Draft(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ hit { __typename } }")

    assert not result.errors
    assert result.data == {"hit": {"__typename": "ArticleHit"}}


def test_specializations_outside_the_union_do_not_win():
    @strawberry.type
    class Hit(Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Article] | Hit[User]:
            return Hit(item=Draft(body="secret"))

        @strawberry.field
        def draft_hit(self) -> Hit[Draft]:
            return Hit(item=Draft(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ hit { __typename } }")

    assert not result.errors
    assert result.data == {"hit": {"__typename": "ArticleHit"}}


def test_exact_scalar_type_argument_wins_over_a_subclass():
    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Query:
        @strawberry.field
        def edge(self) -> Edge[int] | Edge[bool]:
            return Edge(node=True)

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ edge { __typename ... on BoolEdge { node } } }")

    assert not result.errors
    assert result.data == {"edge": {"__typename": "BoolEdge", "node": True}}


def test_virtual_subclasses_resolve_to_their_own_specialization():
    @strawberry.type
    class Shape(abc.ABC):
        name: str

    @strawberry.type
    class Square:
        name: str

    Shape.register(Square)

    @strawberry.type
    class Hit(Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Shape] | Hit[Square]:
            return Hit(item=Square(name="square"))

        @strawberry.field
        def shape_hit(self) -> Hit[Shape] | Hit[User]:
            return Hit(item=Square(name="square"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ hit { __typename } shapeHit { __typename } }")

    assert not result.errors
    assert result.data == {
        "hit": {"__typename": "SquareHit"},
        "shapeHit": {"__typename": "ShapeHit"},
    }


@dataclasses.dataclass
class MemoRow:
    body: str


@strawberry.interface
class SearchResult:
    score: float


@strawberry.type
class Hit(SearchResult, Generic[T]):
    item: T


@pytest.mark.parametrize("field", ["union", "interface"])
def test_objects_matching_no_specialization_are_not_resolved_to_the_first_one(
    field: str,
):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Hit[Article] | Hit[Memo]:
            return Hit(score=1.0, item=MemoRow(body="secret"))

        @strawberry.field
        def interface(self) -> SearchResult:
            return Hit(score=1.0, item=MemoRow(body="secret"))

    schema = strawberry.Schema(query=Query, types=[Hit[Article], Hit[Memo]])

    result = schema.execute_sync(
        f"""{{
            {field} {{
                __typename
                ... on ArticleHit {{ item {{ body }} }}
                ... on MemoHit {{ item {{ body }} }}
            }}
        }}"""
    )

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == (
        f'The object returned for the field "{field}" is an instance of the '
        'generic type "Hit", but its values don\'t tell which of its '
        "specializations it belongs to, and more than one is possible: "
        "ArticleHit, MemoHit. Create the object from its specialization, like "
        "`Hit[...](...)`, return instances of the type arguments, or cast the "
        "values with `strawberry.cast`."
    )
    assert "secret" not in str(result)


@pytest.mark.parametrize("field", ["union", "interface"])
def test_fields_with_resolvers_matching_no_specialization_are_ambiguous(
    field: str,
):
    @strawberry.type
    class LazyHit(SearchResult, Generic[T]):
        @strawberry.field
        def item(self) -> T:
            return Memo(body="secret")  # type: ignore[return-value]

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> LazyHit[Article] | LazyHit[Memo]:
            return LazyHit(score=1.0)

        @strawberry.field
        def interface(self) -> SearchResult:
            return LazyHit(score=1.0)

    schema = strawberry.Schema(query=Query, types=[LazyHit[Article], LazyHit[Memo]])

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert result.data is None
    assert result.errors is not None
    assert "more than one is possible: ArticleLazyHit, MemoLazyHit" in (
        result.errors[0].message
    )


@pytest.mark.parametrize("field", ["union", "interface"])
def test_a_single_specialization_accepts_alike_objects(field: str):
    @strawberry.type
    class Other(SearchResult):
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Hit[Memo] | Other:
            return Hit(score=1.0, item=MemoRow(body="secret"))

        @strawberry.field
        def interface(self) -> SearchResult:
            return Hit(score=1.0, item=MemoRow(body="secret"))

    schema = strawberry.Schema(query=Query, types=[Hit[Memo], Other])

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "MemoHit"}}


def test_single_union_specialization_precedes_schema_wide_matches():
    @strawberry.type
    class Change(Result, Generic[A, B]):
        actor: A
        subject: B

    @strawberry.type
    class Failure:
        message: str

    @strawberry.type
    class Query:
        other: Change[User, JSON]

        @strawberry.field
        def change(self) -> Change[User, Memo] | Failure:
            return Change(actor=User(name="Ada"), subject=MemoRow(body="secret"))

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync("{ change { __typename } }")

    assert not result.errors
    assert result.data == {"change": {"__typename": "UserMemoChange"}}


def test_fields_typed_with_a_specialization_accept_alike_objects():
    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Article]:
            return Hit(score=1.0, item=MemoRow(body="public"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ hit { __typename item { body } } }")

    assert not result.errors
    assert result.data == {
        "hit": {"__typename": "ArticleHit", "item": {"body": "public"}}
    }


def test_generic_objects_are_not_resolved_to_decorated_subclasses():
    @strawberry.type
    class ArticleHit(Hit[Article]): ...

    @strawberry.type
    class MemoHit(Hit[Memo]): ...

    @strawberry.type
    class Query:
        @strawberry.field
        def result(self) -> SearchResult:
            return Hit(score=1.0, item=Memo(body="secret"))

    schema = strawberry.Schema(query=Query, types=[ArticleHit, MemoHit])

    result = schema.execute_sync("{ result { __typename } }")

    assert result.data is None
    assert result.errors is not None
    assert "must resolve to an Object type at runtime" in result.errors[0].message


@strawberry.type
class Box(Result, Generic[T]):
    value: T


def _resolve_box(
    value: object, first: Any, second: Any, field: str, selection: str = ""
) -> strawberry.types.ExecutionResult:
    """Return `Box(value=value)` from a union or an interface of two specializations."""

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Box[first] | Box[second]:  # type: ignore[valid-type]
            return Box(value=value)

        @strawberry.field
        def interface(self) -> Result:
            return Box(value=value)

    schema = strawberry.Schema(query=Query, types=[Box[first], Box[second]])

    return schema.execute_sync(f"{{ {field} {{ __typename {selection} }} }}")


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("scalar", [strawberry.ID, JSON])
@pytest.mark.parametrize("scalar_first", [True, False])
def test_objects_are_not_resolved_to_a_specialization_over_a_scalar(
    field: str, scalar: Any, scalar_first: bool
):
    first, second = (scalar, Memo) if scalar_first else (Memo, scalar)

    result = _resolve_box(
        Memo(body="secret"),
        first,
        second,
        field,
        selection=f"""
            ... on MemoBox {{ memo: value {{ body }} }}
            ... on {"IDBox" if scalar is strawberry.ID else "JSONBox"} {{ value }}
        """,
    )

    # the object isn't served as the value of the scalar, which would skip the
    # permissions of its fields
    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Not authorized"]
    assert result.errors[0].path == [field, "memo", "body"]
    assert "secret" not in str(result)


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("scalar", [strawberry.ID, JSON])
@pytest.mark.parametrize("scalar_first", [True, False])
def test_compared_type_arguments_win_over_the_ones_that_cannot_be_checked(
    field: str, scalar: Any, scalar_first: bool
):
    first, second = (scalar, str) if scalar_first else (str, scalar)

    result = _resolve_box("text", first, second, field)

    assert not result.errors
    assert result.data == {field: {"__typename": "StrBox"}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("scalar_first", [True, False])
def test_every_field_is_compared_before_the_ones_that_cannot_be_checked(
    field: str, scalar_first: bool
):
    @strawberry.type
    class Change(Result, Generic[A, B]):
        actor: A
        subject: B

    unchecked, compared = Change[User, strawberry.ID], Change[User, str]
    first, second = (unchecked, compared) if scalar_first else (compared, unchecked)

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> first | second:  # type: ignore[valid-type]
            return Change(actor=User(name="ada"), subject="text")

        @strawberry.field
        def interface(self) -> Result:
            return Change(actor=User(name="ada"), subject="text")

    schema = strawberry.Schema(query=Query, types=[first, second])

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "UserStrChange"}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("scalar_first", [True, False])
def test_nested_specializations_over_a_scalar_do_not_win(
    field: str, scalar_first: bool
):
    @strawberry.type
    class Item(Generic[T]):
        node: T

    unchecked, compared = Item[strawberry.ID], Item[Memo]
    first, second = (unchecked, compared) if scalar_first else (compared, unchecked)

    result = _resolve_box(Item(node=Memo(body="secret")), first, second, field)

    assert not result.errors
    assert result.data == {field: {"__typename": "MemoItemBox"}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # `None` is not a value of a type argument that isn't optional
        (None, "MemoOptionalBox"),
        ("text", "IDBox"),
    ],
)
@pytest.mark.parametrize("scalar_first", [True, False])
def test_none_is_not_the_value_of_a_scalar(
    field: str, value: object, expected: str, scalar_first: bool
):
    first, second = (
        (strawberry.ID, Memo | None) if scalar_first else (Memo | None, strawberry.ID)
    )

    result = _resolve_box(value, first, second, field)

    assert not result.errors
    assert result.data == {field: {"__typename": expected}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # strings and mappings are never served as lists
        ("text", "IDBox"),
        ({"key": "value"}, "IDBox"),
        ([Memo(body="secret")], "MemoListBox"),
    ],
)
@pytest.mark.parametrize("scalar_first", [True, False])
def test_values_that_are_not_lists_do_not_match_a_list(
    field: str, value: object, expected: str, scalar_first: bool
):
    first, second = (
        (strawberry.ID, list[Memo]) if scalar_first else (list[Memo], strawberry.ID)
    )

    result = _resolve_box(value, first, second, field)

    assert not result.errors
    assert result.data == {field: {"__typename": expected}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_iterators_are_not_consumed_to_decide_the_type(field: str):
    result = _resolve_box(
        (memo for memo in [Memo(body="secret")]), strawberry.ID, list[Memo], field
    )

    # the first of the specializations the value can be of
    assert not result.errors
    assert result.data == {field: {"__typename": "IDBox"}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("scalar", [strawberry.ID, JSON, list[strawberry.ID]])
@pytest.mark.parametrize(
    "value", [Memo(body="secret"), [Memo(body="secret")]], ids=["object", "list"]
)
def test_a_single_specialization_over_a_scalar_does_not_accept_objects(
    field: str, scalar: Any, value: object
):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Box[scalar] | User:  # type: ignore[valid-type]
            return Box(value=value)

        @strawberry.field
        def interface(self) -> Result:
            return Box(value=value)

    schema = strawberry.Schema(query=Query, types=[Box[scalar]])

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert result.data is None
    assert result.errors is not None
    assert "secret" not in str(result)


LazyMemo = Annotated[
    "Memo", strawberry.lazy("tests.schema.test_generics_type_resolution")
]


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize(
    ("argument", "expected"),
    [(LazyMemo, "MemoBox"), (Article | Memo, "ArticleMemoBox")],
)
def test_a_single_specialization_over_objects_accepts_alike_objects(
    field: str, argument: Any, expected: str
):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Box[argument] | User:  # type: ignore[valid-type]
            return Box(value=MemoRow(body="public"))

        @strawberry.field
        def interface(self) -> Result:
            return Box(value=MemoRow(body="public"))

    schema = strawberry.Schema(query=Query, types=[Box[argument]])

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": expected}}


@strawberry.type
class Page(Result, Generic[T]):
    items: list[T]

    @strawberry.field
    def first(self) -> T | None:
        return self.items[0] if self.items else None


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize(
    ("specialization", "expected"),
    [(Page[Article], "ArticlePage"), (Page[Memo], "MemoPage")],
)
def test_objects_created_from_a_specialization_resolve_to_it(
    field: str, specialization: Any, expected: str
):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Page[Article] | Page[Memo]:
            return specialization(items=[])

        @strawberry.field
        def interface(self) -> Result:
            return specialization(items=[])

    schema = strawberry.Schema(query=Query, types=[Page[Article], Page[Memo]])

    # no value tells the type, as the list is empty and `first` has a resolver
    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": expected}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("scalar_first", [True, False])
def test_objects_created_from_a_specialization_over_a_scalar_resolve_to_it(
    field: str, scalar_first: bool
):
    first, second = (strawberry.ID, str) if scalar_first else (str, strawberry.ID)

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Box[first] | Box[second]:  # type: ignore[valid-type]
            return Box[strawberry.ID](value=strawberry.ID("1"))

        @strawberry.field
        def interface(self) -> Result:
            return Box[strawberry.ID](value=strawberry.ID("1"))

    schema = strawberry.Schema(query=Query, types=[Box[first], Box[second]])

    # the value alone, a `str`, is closer to `Box[str]`
    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "IDBox"}}


@strawberry.type
class Item(Generic[T]):
    node: T


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize(
    ("specialization", "expected"),
    [
        (Page[Item[Article]], "ArticleItemPage"),
        (Page[Item[Memo]], "MemoItemPage"),
        (Page[list[Item[Memo]]], "MemoItemListPage"),
    ],
)
def test_objects_created_from_a_nested_specialization_resolve_to_it(
    field: str, specialization: Any, expected: str
):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(
            self,
        ) -> Page[Item[Article]] | Page[Item[Memo]] | Page[list[Item[Memo]]]:
            return specialization(items=[])

        @strawberry.field
        def interface(self) -> Result:
            return specialization(items=[])

    schema = strawberry.Schema(
        query=Query,
        types=[Page[Item[Article]], Page[Item[Memo]], Page[list[Item[Memo]]]],
    )

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": expected}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("union_first", [True, False])
def test_objects_created_from_a_specialization_over_a_union_resolve_to_it(
    field: str, union_first: bool
):
    first, second = (Article | Memo, Memo) if union_first else (Memo, Article | Memo)

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Box[first] | Box[second]:  # type: ignore[valid-type]
            return Box[Article | Memo](value=Memo(body="secret"))

        @strawberry.field
        def interface(self) -> Result:
            return Box[Article | Memo](value=Memo(body="secret"))

    schema = strawberry.Schema(query=Query, types=[Box[first], Box[second]])

    # the value alone is as close to `Box[Memo]`
    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "ArticleMemoBox"}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_objects_created_from_a_specialization_missing_from_the_schema(field: str):
    @strawberry.type
    class Draft(Article): ...

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Page[Article] | Page[Memo]:
            return Page[Draft](items=[Draft(body="draft")])

        @strawberry.field
        def interface(self) -> Result:
            return Page[Draft](items=[Draft(body="draft")])

        @strawberry.field
        def empty(self) -> Page[Article] | Page[Memo]:
            return Page[Draft](items=[])

    schema = strawberry.Schema(query=Query, types=[Page[Article], Page[Memo]])

    # the values are compared, as the schema doesn't have `Page[Draft]`
    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "ArticlePage"}}

    result = schema.execute_sync("{ empty { __typename } }")

    assert result.data is None
    assert result.errors is not None
    assert "more than one is possible: ArticlePage, MemoPage" in (
        result.errors[0].message
    )


def test_objects_created_from_an_alias_that_cannot_be_resolved_are_compared():
    @strawberry.type
    class Query:
        @strawberry.field
        def page(self) -> Page[Article] | Page[Memo]:
            return Page["Unknown"](items=[Memo(body="secret")])  # type: ignore[name-defined]

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ page { __typename } }")

    assert not result.errors
    assert result.data == {"page": {"__typename": "MemoPage"}}


def test_objects_created_from_an_alias_that_cannot_be_remembered_are_compared():
    # the alias can't be hashed
    unhashable = Box[Annotated[Memo, {"key": "value"}]]

    @strawberry.type
    class Query:
        @strawberry.field
        def box(self) -> Box[Article] | Box[Memo]:
            return unhashable(value=Memo(body="secret"))

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ box { __typename } }")

    assert not result.errors
    assert result.data == {"box": {"__typename": "MemoBox"}}


def test_objects_created_from_another_generic_type_are_compared():
    @strawberry.type
    class Query:
        @strawberry.field
        def box(self) -> Box[Article] | Box[Memo]:
            box = Box(value=Memo(body="secret"))
            # not set by Python, which names the class of the object
            box.__orig_class__ = Page[Article]  # type: ignore[attr-defined]

            return box

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ box { __typename } }")

    assert not result.errors
    assert result.data == {"box": {"__typename": "MemoBox"}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_objects_created_from_a_specialization_over_a_lazy_type_resolve_to_it(
    field: str,
):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Page[Article] | Page[LazyMemo]:
            return Page[LazyMemo](items=[])

        @strawberry.field
        def interface(self) -> Result:
            return Page[LazyMemo](items=[])

    schema = strawberry.Schema(query=Query, types=[Page[Article], Page[LazyMemo]])

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "MemoPage"}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("scalar", [strawberry.ID, JSON])
@pytest.mark.parametrize("scalar_first", [True, False])
def test_orm_rows_are_not_inferred_as_scalars(
    field: str, scalar: Any, scalar_first: bool
):
    first, second = (scalar, Memo) if scalar_first else (Memo, scalar)
    scalar_name = "IDBox" if scalar is strawberry.ID else "JSONBox"
    result = _resolve_box(
        MemoRow(body="secret"),
        first,
        second,
        field,
        selection=f"""
            ... on MemoBox {{ memo: value {{ body }} }}
            ... on {scalar_name} {{ value }}
        """,
    )

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Not authorized"
    assert result.errors[0].path == [field, "memo", "body"]
    assert "secret" not in str(result)


def test_an_unchecked_scalar_does_not_disambiguate_orm_rows():
    @strawberry.type
    class Query:
        @strawberry.field
        def hit(self) -> Hit[Article] | Hit[Memo] | Hit[strawberry.ID]:
            return Hit(score=1, item=MemoRow(body="secret"))

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync("{ hit { __typename ... on IDHit { item } } }")

    assert result.data is None
    assert result.errors is not None
    assert "more than one is possible: ArticleHit, MemoHit" in result.errors[0].message
    assert "secret" not in str(result)


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("container", [list, tuple])
def test_every_item_must_match_the_list_specialization(field: str, container: type):
    @strawberry.type
    class Story:
        title: str

    @strawberry.type
    class Preview(Story):
        owner: str

    items = container([Preview(title="draft", owner="Ada"), Story(title="published")])

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Page[Story] | Page[Preview]:
            return Page(items=items)

        @strawberry.field
        def interface(self) -> Result:
            return Page(items=items)

    schema = strawberry.Schema(query=Query, types=[Page[Story], Page[Preview]])
    result = schema.execute_sync(
        f"""{{
            {field} {{
                __typename
                ... on StoryPage {{ items {{ title }} }}
                ... on PreviewPage {{ items {{ owner }} }}
            }}
        }}"""
    )

    assert not result.errors
    assert result.data == {
        field: {
            "__typename": "StoryPage",
            "items": [{"title": "draft"}, {"title": "published"}],
        }
    }


def test_union_accepts_a_row_for_the_only_object_specialization_without_an_interface():
    @strawberry.type
    class Wrapper(Generic[T]):
        item: T

    @strawberry.type
    class Query:
        @strawberry.field
        def wrapper(self) -> Wrapper[strawberry.ID] | Wrapper[Article]:
            return Wrapper(item=MemoRow(body="public"))

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync(
        "{ wrapper { __typename ... on ArticleWrapper { item { body } } } }"
    )

    assert not result.errors
    assert result.data == {
        "wrapper": {"__typename": "ArticleWrapper", "item": {"body": "public"}}
    }


@pytest.mark.parametrize("field", ["union", "interface"])
def test_a_later_object_rules_out_both_scalar_and_incompatible_list(field: str):
    result = _resolve_box(
        [None, Memo(body="secret")],
        strawberry.ID,
        list[Article | None],
        field,
    )

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].path == [field]


def test_an_undecided_union_member_is_still_possible():
    @strawberry.type
    class Collection(Generic[T]):
        items: list[T]

    result = _resolve_box(
        Collection(items=[]), Collection[Article] | User, Draft, "union"
    )

    assert not result.errors
    assert result.data == {"union": {"__typename": "ArticleCollectionUserBox"}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_a_nested_cast_to_a_generic_type_cannot_choose_a_specialization(field: str):
    @dataclasses.dataclass
    class Row:
        node: Memo

    row = strawberry.cast(Item, Row(node=Memo(body="secret")))
    result = _resolve_box(
        row,
        Item[Article],
        Item[Memo],
        field,
        selection="... on ArticleItemBox { value { node { body } } }",
    )

    assert result.data is None
    assert result.errors is not None
    assert (
        "more than one is possible: ArticleItemBox, MemoItemBox"
        in result.errors[0].message
    )
    assert "secret" not in str(result)


def test_a_nested_cast_to_a_specialization_names_the_exact_type():
    row = strawberry.cast(Item[Memo], MemoRow(body="secret"))
    result = _resolve_box(row, Item[Article], Item[Memo], "union")

    assert not result.errors
    assert result.data == {"union": {"__typename": "MemoItemBox"}}


def test_integers_can_be_returned_for_a_float_specialization():
    @strawberry.type
    class Change(Generic[A, B]):
        actor: A
        subject: B

    @strawberry.type
    class Query:
        @strawberry.field
        def change(self) -> Change[User, float] | Article:
            return Change(actor=User(name="Ada"), subject=1)

    result = strawberry.Schema(query=Query).execute_sync(
        "{ change { ... on UserFloatChange { subject } } }"
    )

    assert not result.errors
    assert result.data == {"change": {"subject": 1.0}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("as_list", [False, True])
def test_nested_declared_type_keeps_its_permissions(field: str, as_list: bool):
    @strawberry.type
    class PublicMemo(Memo):
        body: str = strawberry.field(permission_classes=[])

    item = Item[Memo](node=PublicMemo(body="secret"))
    result = _resolve_box(
        [item] if as_list else item,
        list[Item[PublicMemo]] if as_list else Item[PublicMemo],
        list[Item[Memo]] if as_list else Item[Memo],
        field,
        selection=(
            "... on MemoItemListBox { value { node { body } } } "
            "... on PublicMemoItemListBox { value { node { body } } }"
            if as_list
            else "... on MemoItemBox { value { node { body } } } "
            "... on PublicMemoItemBox { value { node { body } } }"
        ),
    )
    assert result.data is None
    assert result.errors
    assert result.errors[0].message == "Not authorized"


@pytest.mark.parametrize("field", ["union", "interface"])
def test_generic_row_can_be_accepted_by_an_explicit_predicate(field: str):
    @strawberry.interface
    class Named:
        name: str

    @strawberry.type
    class Row(Named, Generic[T]):
        name: T

    @strawberry.type
    class View(Named):
        @classmethod
        def is_type_of(cls, obj: Any, info: Any) -> bool:
            return isinstance(obj, Row)

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> View | User:
            return Row(name="Ada")  # type: ignore[return-value]

        @strawberry.field
        def interface(self) -> Named:
            return Row(name="Ada")

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync(
        f"{{ {field} {{ __typename ... on View {{ name }} }} }}"
    )
    assert not result.errors
    assert result.data == {field: {"__typename": "View", "name": "Ada"}}


def test_nested_cast_to_a_specialization_implementing_an_interface():
    @strawberry.type
    class Entry(Result, Generic[T]):
        node: T

    @dataclasses.dataclass
    class Row:
        node: Article

    value = strawberry.cast(Entry[Article], Row(node=Article(body="public")))
    result = _resolve_box(
        value,
        Result,
        Entry[Article],
        "union",
        selection="... on ArticleEntryBox { value { node { body } } }",
    )
    assert not result.errors
    assert result.data == {
        "union": {
            "__typename": "ArticleEntryBox",
            "value": {"node": {"body": "public"}},
        }
    }


def test_nested_list_and_optional_are_distinct_specializations():
    @strawberry.type
    class Holder(Generic[A, B]):
        box: Box[A] | Box[B]

    @strawberry.type
    class Query:
        @strawberry.field
        def holder(self) -> Holder[Article | None, list[Article]]:
            return Holder(box=Box[list[Article]](value=[Article(body="hello")]))

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync(
        "{ holder { box { __typename ... on ArticleListBox { value { body } } } } }"
    )
    assert not result.errors
    assert result.data == {
        "holder": {
            "box": {"__typename": "ArticleListBox", "value": [{"body": "hello"}]}
        }
    }


@pytest.mark.parametrize("field", ["union", "interface"])
def test_untyped_iterator_cannot_choose_between_list_specializations(field: str):
    values = (item for item in [Memo(body="secret")])
    result = _resolve_box(
        values,
        list[Article],
        list[Memo],
        field,
        selection="... on ArticleListBox { value { body } }",
    )
    assert result.data is None
    assert result.errors
    assert "more than one is possible" in result.errors[0].message
    assert next(values).body == "secret"


@pytest.mark.parametrize("field", ["union", "interface"])
async def test_generic_row_awaits_custom_predicates(field: str):
    @strawberry.type
    class Rejected(Result):
        @classmethod
        async def is_type_of(cls, obj: Any, info: Any) -> bool:
            return False

    @strawberry.type
    class Accepted(Result):
        @classmethod
        def is_type_of(cls, obj: Any, info: Any) -> bool:
            return isinstance(obj, Box)

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Rejected | Accepted:
            return Box(value="Ada")  # type: ignore[return-value]

        @strawberry.field
        def interface(self) -> Result:
            return Box(value="Ada")

    result = await strawberry.Schema(query=Query).execute(
        f"{{ {field} {{ __typename }} }}"
    )
    assert not result.errors
    assert result.data == {field: {"__typename": "Accepted"}}


@pytest.mark.parametrize("field", ["union", "interface"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("same_subject", [False, True])
@pytest.mark.parametrize("wrapper", ["list", "list_of_boxes", "box_of_list"])
def test_iterator_with_known_fields_only_ranks_equal_iterator_types(
    field: str, reverse: bool, same_subject: bool, wrapper: str
):
    @strawberry.type
    class Change(Result, Generic[A, B]):
        actor: A
        subject: B

    other = User if same_subject else Memo
    if wrapper == "list_of_boxes":
        subject, other_subject = list[Box[User]], list[Box[other]]
        item = Box(value=User(name="Ada"))
    else:
        subject, other_subject = list[User], list[other]
        item = User(name="Ada")

    values = iter([item])
    value = values
    if wrapper == "box_of_list":
        subject, other_subject = Box[subject], Box[other_subject]
        value = Box(value=values)

    first = Change[Draft, subject]
    second = Change[Article, other_subject]
    if reverse:
        first, second = second, first

    root = Change(actor=Draft(body="draft"), subject=value)

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> first | second:  # type: ignore[valid-type]
            return root

        @strawberry.field
        def interface(self) -> Result:
            return root

    result = strawberry.Schema(query=Query, types=[first, second]).execute_sync(
        f"{{ {field} {{ __typename }} }}"
    )

    if same_subject:
        assert not result.errors
        expected = {
            "list": "DraftUserListChange",
            "list_of_boxes": "DraftUserBoxListChange",
            "box_of_list": "DraftUserListBoxChange",
        }[wrapper]
        assert result.data == {field: {"__typename": expected}}
    else:
        assert result.data is None
        assert result.errors
        assert "more than one is possible" in result.errors[0].message

    assert next(values) is item
