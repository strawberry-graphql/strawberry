import textwrap
from typing import Generic, TypeVar

import strawberry
from strawberry.scalars import JSON


def test_support_nested_generics():
    T = TypeVar("T")

    @strawberry.type
    class User:
        name: str

    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Connection(Generic[T]):
        edge: Edge[T]

    @strawberry.type
    class Query:
        @strawberry.field
        def users(self) -> Connection[User]:
            return Connection(edge=Edge(node=User(name="Patrick")))

    schema = strawberry.Schema(query=Query)

    query = """{
        users {
            __typename
            edge {
                __typename
                node {
                    name
                }
            }
        }
    }"""

    result = schema.execute_sync(query)

    assert not result.errors
    assert result.data == {
        "users": {
            "__typename": "UserConnection",
            "edge": {"__typename": "UserEdge", "node": {"name": "Patrick"}},
        }
    }


def test_unions_nested_inside_a_list():
    T = TypeVar("T")

    @strawberry.type
    class JsonBlock:
        data: JSON

    @strawberry.type
    class BlockRowtype(Generic[T]):
        total: int
        items: list[T]

    @strawberry.type
    class Query:
        @strawberry.field
        def blocks(
            self,
        ) -> list[BlockRowtype[int] | BlockRowtype[str] | JsonBlock]:
            return [
                BlockRowtype(total=3, items=["a", "b", "c"]),
                BlockRowtype(total=1, items=[1, 2, 3, 4]),
                JsonBlock(data=JSON({"a": 1})),
            ]

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(
        """query {
        blocks {
            __typename
            ... on IntBlockRowtype {
                a: items
            }
            ... on StrBlockRowtype {
                b: items
            }
            ... on JsonBlock {
                data
            }
        }
    }"""
    )

    assert not result.errors

    assert result.data == {
        "blocks": [
            {"__typename": "StrBlockRowtype", "b": ["a", "b", "c"]},
            {"__typename": "IntBlockRowtype", "a": [1, 2, 3, 4]},
            {"__typename": "JsonBlock", "data": {"a": 1}},
        ]
    }


def test_unions_nested_inside_a_list_with_no_items():
    T = TypeVar("T")

    @strawberry.type
    class JsonBlock:
        data: JSON

    @strawberry.type
    class BlockRowtype(Generic[T]):
        total: int
        items: list[T]

    @strawberry.type
    class Query:
        @strawberry.field
        def blocks(
            self,
        ) -> list[BlockRowtype[int] | BlockRowtype[str] | JsonBlock]:
            return [
                BlockRowtype(total=3, items=[]),
                BlockRowtype(total=1, items=[]),
                JsonBlock(data=JSON({"a": 1})),
            ]

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(
        """query {
        blocks {
            __typename
            ... on IntBlockRowtype {
                a: items
            }
            ... on StrBlockRowtype {
                b: items
            }
            ... on JsonBlock {
                data
            }
        }
    }"""
    )

    assert not result.errors

    assert result.data == {
        "blocks": [
            {"__typename": "IntBlockRowtype", "a": []},
            {"__typename": "IntBlockRowtype", "a": []},
            {"__typename": "JsonBlock", "data": {"a": 1}},
        ]
    }


def test_unions_nested_inside_a_list_of_lists():
    T = TypeVar("T")

    @strawberry.type
    class JsonBlock:
        data: JSON

    @strawberry.type
    class BlockRowtype(Generic[T]):
        total: int
        items: list[list[T]]

    @strawberry.type
    class Query:
        @strawberry.field
        def blocks(
            self,
        ) -> list[BlockRowtype[int] | BlockRowtype[str] | JsonBlock]:
            return [
                BlockRowtype(total=3, items=[["a", "b", "c"]]),
                BlockRowtype(total=1, items=[[1, 2, 3, 4]]),
                JsonBlock(data=JSON({"a": 1})),
            ]

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync(
        """query {
        blocks {
            __typename
            ... on IntBlockRowtype {
                a: items
            }
            ... on StrBlockRowtype {
                b: items
            }
            ... on JsonBlock {
                data
            }
        }
    }"""
    )

    assert not result.errors

    assert result.data == {
        "blocks": [
            {"__typename": "StrBlockRowtype", "b": [["a", "b", "c"]]},
            {"__typename": "IntBlockRowtype", "a": [[1, 2, 3, 4]]},
            {"__typename": "JsonBlock", "data": {"a": 1}},
        ]
    }


def test_using_generics_with_an_interface():
    T = TypeVar("T")

    @strawberry.interface
    class BlockInterface:
        id: strawberry.ID
        disclaimer: str | None = strawberry.field(default=None)

    @strawberry.type
    class JsonBlock(BlockInterface):
        data: JSON

    @strawberry.type
    class BlockRowtype(BlockInterface, Generic[T]):
        total: int
        items: list[T]

    @strawberry.type
    class Query:
        @strawberry.field
        def blocks(self) -> list[BlockInterface]:
            return [
                BlockRowtype(id=strawberry.ID("3"), total=3, items=["a", "b", "c"]),
                BlockRowtype(id=strawberry.ID("1"), total=1, items=[1, 2, 3, 4]),
                JsonBlock(id=strawberry.ID("2"), data=JSON({"a": 1})),
            ]

    schema = strawberry.Schema(
        query=Query, types=[BlockRowtype[int], JsonBlock, BlockRowtype[str]]
    )

    expected_schema = textwrap.dedent(
        '''
        interface BlockInterface {
          id: ID!
          disclaimer: String
        }

        type IntBlockRowtype implements BlockInterface {
          id: ID!
          disclaimer: String
          total: Int!
          items: [Int!]!
        }

        """
        The `JSON` scalar type represents JSON values as specified by [ECMA-404](https://ecma-international.org/wp-content/uploads/ECMA-404_2nd_edition_december_2017.pdf).
        """
        scalar JSON @specifiedBy(url: "https://ecma-international.org/wp-content/uploads/ECMA-404_2nd_edition_december_2017.pdf")

        type JsonBlock implements BlockInterface {
          id: ID!
          disclaimer: String
          data: JSON!
        }

        type Query {
          blocks: [BlockInterface!]!
        }

        type StrBlockRowtype implements BlockInterface {
          id: ID!
          disclaimer: String
          total: Int!
          items: [String!]!
        }
    '''
    ).strip()

    assert str(schema) == expected_schema

    result = schema.execute_sync(
        """query {
        blocks {
            id
            __typename
            ... on IntBlockRowtype {
                a: items
            }
            ... on StrBlockRowtype {
                b: items
            }
            ... on JsonBlock {
                data
            }
        }
    }"""
    )

    assert not result.errors

    assert result.data == {
        "blocks": [
            {"id": "3", "__typename": "StrBlockRowtype", "b": ["a", "b", "c"]},
            {"id": "1", "__typename": "IntBlockRowtype", "a": [1, 2, 3, 4]},
            {"id": "2", "__typename": "JsonBlock", "data": {"a": 1}},
        ]
    }


def test_supports_generic_in_unions_with_nesting():
    T = TypeVar("T")

    @strawberry.type
    class User:
        name: str

    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Connection(Generic[T]):
        edge: Edge[T]

    @strawberry.type
    class Fallback:
        node: str

    @strawberry.type
    class Query:
        @strawberry.field
        def users(self) -> Connection[User] | Fallback:
            return Connection(edge=Edge(node=User(name="Patrick")))

    schema = strawberry.Schema(query=Query)

    query = """{
        users {
            __typename
            ... on UserConnection {
                edge {
                    __typename
                    node {
                        name
                    }
                }
            }
        }
    }"""

    result = schema.execute_sync(query)

    assert not result.errors
    assert result.data == {
        "users": {
            "__typename": "UserConnection",
            "edge": {"__typename": "UserEdge", "node": {"name": "Patrick"}},
        }
    }


def test_does_not_raise_duplicated_type_error():
    T = TypeVar("T")

    @strawberry.type
    class Wrapper(Generic[T]):
        value: T

    @strawberry.type
    class Query:
        a: Wrapper[Wrapper[int]]
        b: Wrapper[Wrapper[int]]

    schema = strawberry.Schema(query=Query)

    expected_schema = textwrap.dedent(
        """
        type IntWrapper {
          value: Int!
        }

        type IntWrapperWrapper {
          value: IntWrapper!
        }

        type Query {
          a: IntWrapperWrapper!
          b: IntWrapperWrapper!
        }
    """
    ).strip()
    assert str(schema) == expected_schema


def test_generic_using_a_generic_with_another_type_parameter():
    T = TypeVar("T")
    U = TypeVar("U")

    @strawberry.type
    class Article:
        title: str

    @strawberry.type
    class Memo:
        body: str

    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Thread(Generic[T, U]):
        subject: T
        attachment: Edge[U]
        attachments: list[Edge[U]]
        last_attachment: Edge[U] | None

        @strawberry.field
        def first_attachment(self) -> Edge[U]:
            return self.attachments[0]

    @strawberry.type
    class Query:
        @strawberry.field
        def thread(self) -> Thread[Article, Memo]:
            edge = Edge(node=Memo(body="hello"))
            return Thread(
                subject=Article(title="title"),
                attachment=edge,
                attachments=[edge],
                last_attachment=None,
            )

    schema = strawberry.Schema(query=Query)

    expected_schema = textwrap.dedent(
        """
        type Article {
          title: String!
        }

        type ArticleMemoThread {
          subject: Article!
          attachment: MemoEdge!
          attachments: [MemoEdge!]!
          lastAttachment: MemoEdge
          firstAttachment: MemoEdge!
        }

        type Memo {
          body: String!
        }

        type MemoEdge {
          node: Memo!
        }

        type Query {
          thread: ArticleMemoThread!
        }
    """
    ).strip()
    assert str(schema) == expected_schema

    result = schema.execute_sync(
        "{ thread { attachments { node { body } } firstAttachment { node { body } } } }"
    )

    assert not result.errors
    assert result.data == {
        "thread": {
            "attachments": [{"node": {"body": "hello"}}],
            "firstAttachment": {"node": {"body": "hello"}},
        }
    }


def test_generic_using_a_generic_with_swapped_type_parameters():
    A = TypeVar("A")
    B = TypeVar("B")

    @strawberry.type
    class Pair(Generic[A, B]):
        first: A
        second: B

    @strawberry.type
    class Swap(Generic[A, B]):
        pair: Pair[B, A]

    @strawberry.type
    class Query:
        @strawberry.field
        def swap(self) -> Swap[int, str]:
            return Swap(pair=Pair(first="a", second=1))

    schema = strawberry.Schema(query=Query)

    expected_schema = textwrap.dedent(
        """
        type IntStrSwap {
          pair: StrIntPair!
        }

        type Query {
          swap: IntStrSwap!
        }

        type StrIntPair {
          first: String!
          second: Int!
        }
    """
    ).strip()
    assert str(schema) == expected_schema

    result = schema.execute_sync("{ swap { pair { first second } } }")

    assert not result.errors
    assert result.data == {"swap": {"pair": {"first": "a", "second": 1}}}


def test_generic_using_a_generic_with_a_concrete_argument():
    A = TypeVar("A")
    B = TypeVar("B")

    @strawberry.type
    class Pair(Generic[A, B]):
        first: A
        second: B

    @strawberry.type
    class Outer(Generic[A, B]):
        pair: Pair[str, B]

    @strawberry.type
    class Query:
        @strawberry.field
        def outer(self) -> Outer[int, float]:
            return Outer(pair=Pair(first="a", second=1.5))

    schema = strawberry.Schema(query=Query)

    expected_schema = textwrap.dedent(
        """
        type IntFloatOuter {
          pair: StrFloatPair!
        }

        type Query {
          outer: IntFloatOuter!
        }

        type StrFloatPair {
          first: String!
          second: Float!
        }
    """
    ).strip()
    assert str(schema) == expected_schema


def test_generic_using_a_generic_with_a_differently_named_type_parameter():
    T = TypeVar("T")
    U = TypeVar("U")

    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Connection(Generic[U]):
        edges: list[Edge[U]]

    @strawberry.type
    class Query:
        @strawberry.field
        def connection(self) -> Connection[int]:
            return Connection(edges=[Edge(node=1)])

    schema = strawberry.Schema(query=Query)

    expected_schema = textwrap.dedent(
        """
        type IntConnection {
          edges: [IntEdge!]!
        }

        type IntEdge {
          node: Int!
        }

        type Query {
          connection: IntConnection!
        }
    """
    ).strip()
    assert str(schema) == expected_schema


def test_generic_input_using_a_generic_with_another_type_parameter():
    T = TypeVar("T")
    U = TypeVar("U")

    @strawberry.input
    class Range(Generic[T]):
        min: T
        max: T

    @strawberry.input
    class Filter(Generic[T, U]):
        name: T
        ranges: list[Range[U]]

    @strawberry.type
    class Query:
        @strawberry.field
        def search(self, filter: Filter[str, int]) -> list[int]:
            return [range_.max - range_.min for range_ in filter.ranges]

    schema = strawberry.Schema(query=Query)

    expected_schema = textwrap.dedent(
        """
        input IntRange {
          min: Int!
          max: Int!
        }

        type Query {
          search(filter: StrIntFilter!): [Int!]!
        }

        input StrIntFilter {
          name: String!
          ranges: [IntRange!]!
        }
    """
    ).strip()
    assert str(schema) == expected_schema

    result = schema.execute_sync(
        '{ search(filter: { name: "a", ranges: [{ min: 1, max: 3 }] }) }'
    )

    assert not result.errors
    assert result.data == {"search": [2]}


def test_nested_generic_fields_keep_the_permissions_of_their_type_arguments():
    from typing import Any

    from strawberry.permission import BasePermission

    T = TypeVar("T")
    U = TypeVar("U")

    class AlwaysDeny(BasePermission):
        message = "Not authorized"

        def has_permission(
            self, source: Any, info: strawberry.Info, **kwargs: Any
        ) -> bool:
            return False

    @strawberry.type
    class Article:
        body: str

    @strawberry.type
    class Memo:
        body: str = strawberry.field(permission_classes=[AlwaysDeny])

    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Thread(Generic[T, U]):
        subject: T
        attachments: list[Edge[U]]

    @strawberry.type
    class Query:
        @strawberry.field
        def thread(self) -> Thread[Article, Memo]:
            return Thread(
                subject=Article(body="public"),
                attachments=[Edge(node=Memo(body="secret"))],
            )

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ thread { attachments { node { body } } } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Not authorized"
    assert "secret" not in str(result)


def test_union_members_use_the_type_parameters_of_their_alias():
    T = TypeVar("T")
    U = TypeVar("U")

    @strawberry.type
    class Edge(Generic[T]):
        node: T

    @strawberry.type
    class Failure:
        message: str

    @strawberry.type
    class Thread(Generic[T, U]):
        head: T
        direct: Edge[U]
        either: Edge[U] | Failure

    @strawberry.type
    class Query:
        @strawberry.field
        def thread(self) -> Thread[str, int]:
            return Thread(head="post", direct=Edge(node=1), either=Edge(node=2))

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync(
        "{ thread { direct { node } either { ... on IntEdge { node } } } }"
    )

    assert not result.errors
    assert result.data == {"thread": {"direct": {"node": 1}, "either": {"node": 2}}}
