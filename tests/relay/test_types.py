import inspect
import typing_extensions
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator
from typing import Any, Optional, Union, assert_type, cast
from unittest.mock import MagicMock

import pytest

import strawberry
from strawberry import relay
from strawberry.relay.utils import should_resolve_list_connection_edges, to_base64
from strawberry.schema.config import StrawberryConfig
from strawberry.schema.name_converter import NameConverter
from strawberry.types.info import Info
from strawberry.types.nodes import SelectedField

from .schema import Fruit, FruitAsync, fruits_resolver, schema


class FakeInfo:
    schema = schema


# We only need that info contains the schema for the tests
fake_info = cast("Info", FakeInfo())


@pytest.mark.parametrize("type_name", [None, 1, 1.1])
def test_global_id_wrong_type_name(type_name: Any):
    with pytest.raises(relay.GlobalIDValueError):
        relay.GlobalID(type_name=type_name, node_id="foobar")


@pytest.mark.parametrize("node_id", [None, 1, 1.1])
def test_global_id_wrong_type_node_id(node_id: Any):
    with pytest.raises(relay.GlobalIDValueError):
        relay.GlobalID(type_name="foobar", node_id=node_id)


def test_global_id_from_id():
    gid = relay.GlobalID.from_id("Zm9vYmFyOjE=")
    assert gid.type_name == "foobar"
    assert gid.node_id == "1"


@pytest.mark.parametrize("value", ["foobar", ["Zm9vYmFy"], 123])
def test_global_id_from_id_error(value: Any):
    with pytest.raises(relay.GlobalIDValueError):
        relay.GlobalID.from_id(value)


def test_global_id_resolve_type():
    gid = relay.GlobalID(type_name="Fruit", node_id="1")
    type_ = gid.resolve_type(fake_info)
    assert type_ is Fruit


def test_global_id_resolve_node_sync():
    gid = relay.GlobalID(type_name="Fruit", node_id="1")
    fruit = gid.resolve_node_sync(fake_info)
    assert isinstance(fruit, Fruit)
    assert fruit.id == 1
    assert fruit.name == "Banana"


def test_global_id_resolve_node_sync_non_existing():
    gid = relay.GlobalID(type_name="Fruit", node_id="999")
    fruit = gid.resolve_node_sync(fake_info)
    assert_type(fruit, Optional[relay.Node])
    assert fruit is None


def test_global_id_resolve_node_sync_non_existing_but_required():
    gid = relay.GlobalID(type_name="Fruit", node_id="999")
    with pytest.raises(KeyError):
        gid.resolve_node_sync(fake_info, required=True)


def test_global_id_resolve_node_sync_ensure_type():
    gid = relay.GlobalID(type_name="Fruit", node_id="1")
    fruit = gid.resolve_node_sync(fake_info, ensure_type=Fruit)
    assert_type(fruit, Fruit)
    assert isinstance(fruit, Fruit)
    assert fruit.id == 1
    assert fruit.name == "Banana"


def test_global_id_resolve_node_sync_ensure_type_with_union():
    class Foo: ...

    gid = relay.GlobalID(type_name="Fruit", node_id="1")
    fruit = gid.resolve_node_sync(fake_info, ensure_type=Union[Fruit, Foo])
    assert_type(fruit, Union[Fruit, Foo])
    assert isinstance(fruit, Fruit)
    assert fruit.id == 1
    assert fruit.name == "Banana"


def test_global_id_resolve_node_sync_ensure_type_wrong_type():
    class Foo: ...

    gid = relay.GlobalID(type_name="Fruit", node_id="1")
    with pytest.raises(TypeError):
        gid.resolve_node_sync(fake_info, ensure_type=Foo)


async def test_global_id_resolve_node():
    gid = relay.GlobalID(type_name="FruitAsync", node_id="1")
    fruit = await gid.resolve_node(fake_info)
    assert_type(fruit, Optional[relay.Node])
    assert isinstance(fruit, FruitAsync)
    assert fruit.id == 1
    assert fruit.name == "Banana"


async def test_global_id_resolve_node_non_existing():
    gid = relay.GlobalID(type_name="FruitAsync", node_id="999")
    fruit = await gid.resolve_node(fake_info)
    assert_type(fruit, Optional[relay.Node])
    assert fruit is None


async def test_global_id_resolve_node_non_existing_but_required():
    gid = relay.GlobalID(type_name="FruitAsync", node_id="999")
    with pytest.raises(KeyError):
        await gid.resolve_node(fake_info, required=True)


async def test_global_id_resolve_node_ensure_type():
    gid = relay.GlobalID(type_name="FruitAsync", node_id="1")
    fruit = await gid.resolve_node(fake_info, ensure_type=FruitAsync)
    assert_type(fruit, FruitAsync)
    assert isinstance(fruit, FruitAsync)
    assert fruit.id == 1
    assert fruit.name == "Banana"


async def test_global_id_resolve_node_ensure_type_with_union():
    class Foo: ...

    gid = relay.GlobalID(type_name="FruitAsync", node_id="1")
    fruit = await gid.resolve_node(fake_info, ensure_type=Union[FruitAsync, Foo])
    assert_type(fruit, Union[FruitAsync, Foo])
    assert isinstance(fruit, FruitAsync)
    assert fruit.id == 1
    assert fruit.name == "Banana"


async def test_global_id_resolve_node_ensure_type_wrong_type():
    class Foo: ...

    gid = relay.GlobalID(type_name="FruitAsync", node_id="1")
    with pytest.raises(TypeError):
        await gid.resolve_node(fake_info, ensure_type=Foo)


async def test_resolve_async_list_connection():
    @strawberry.type
    class SomeType(relay.Node):
        id: relay.NodeID[int]

    @strawberry.type
    class Query:
        @relay.connection(relay.ListConnection[SomeType])
        async def some_type_conn(self) -> AsyncGenerator[SomeType, None]:
            yield SomeType(id=0)
            yield SomeType(id=1)
            yield SomeType(id=2)

    schema = strawberry.Schema(query=Query)
    ret = await schema.execute(
        """\
    query {
      someTypeConn {
        edges {
          node {
            id
          }
        }
      }
    }
    """
    )
    assert ret.errors is None
    assert ret.data == {
        "someTypeConn": {
            "edges": [
                {"node": {"id": to_base64("SomeType", 0)}},
                {"node": {"id": to_base64("SomeType", 1)}},
                {"node": {"id": to_base64("SomeType", 2)}},
            ],
        }
    }


async def test_resolve_async_list_connection_but_sync_after_sliced():
    # We are mimicking an object which is async iterable, but when sliced
    # returns something that is not anymore. This is similar to an already
    # prefetched django QuerySet, which is async iterable by default, but
    # when sliced, since it is already prefetched, will return a list.
    class Slicer:
        def __init__(self, nodes) -> None:
            self.nodes = nodes

        async def __aiter__(self):
            for n in self.nodes:
                yield n

        def __getitem__(self, key):
            return self.nodes[key]

    @strawberry.type
    class SomeType(relay.Node):
        id: relay.NodeID[int]

    @strawberry.type
    class Query:
        @relay.connection(relay.ListConnection[SomeType])
        async def some_type_conn(self) -> AsyncIterable[SomeType]:
            return Slicer([SomeType(id=0), SomeType(id=1), SomeType(id=2)])

    schema = strawberry.Schema(query=Query)
    ret = await schema.execute(
        """\
    query {
      someTypeConn {
        edges {
          node {
            id
          }
        }
      }
    }
    """
    )
    assert ret.errors is None
    assert ret.data == {
        "someTypeConn": {
            "edges": [
                {"node": {"id": to_base64("SomeType", 0)}},
                {"node": {"id": to_base64("SomeType", 1)}},
                {"node": {"id": to_base64("SomeType", 2)}},
            ],
        }
    }


def test_overwrite_resolve_id_and_no_node_id():
    @strawberry.type
    class Fruit(relay.Node):
        color: str

        @classmethod
        def resolve_id(cls, root) -> str:
            return "test"  # pragma: no cover

    @strawberry.type
    class Query:
        @strawberry.field
        def fruit(self) -> Fruit:
            return Fruit(color="red")  # pragma: no cover

    strawberry.Schema(query=Query)


def test_resolve_id_attr_ignores_qualified_classvar():
    @strawberry.type
    class Fruit(relay.Node):
        id: relay.NodeID[int]

    Fruit.__annotations__["registry"] = (
        f"{typing_extensions.__name__}.ClassVar[MissingType]"
    )

    assert Fruit.resolve_id_attr() == "id"


def test_list_connection_without_edges_or_page_info(mocker: MagicMock):
    @strawberry.type(name="Connection", description="A connection to a list of items.")
    class DummyListConnectionWithTotalCount(relay.ListConnection[relay.NodeType]):
        @strawberry.field(description="Total quantity of existing nodes.")
        def total_count(self) -> int:
            return -1

    @strawberry.type
    class Query:
        fruits: DummyListConnectionWithTotalCount[Fruit] = relay.connection(
            resolver=fruits_resolver
        )

    mock = mocker.patch("strawberry.relay.types.Edge.resolve_edge")
    schema = strawberry.Schema(query=Query)
    ret = schema.execute_sync(
        """
    query {
      fruits {
        totalCount
      }
    }
    """
    )
    mock.assert_not_called()
    assert ret.errors is None
    assert ret.data == {
        "fruits": {
            "totalCount": -1,
        }
    }


async def test_async_list_connection_without_edges_or_page_info(mocker: MagicMock):
    consumed = 0

    class AsyncOnlyIterable:
        def __aiter__(self) -> AsyncIterator[Fruit]:
            return self._iter()

        async def _iter(self) -> AsyncGenerator[Fruit, None]:
            nonlocal consumed
            for fruit in fruits_resolver():
                consumed += 1
                yield fruit

        def __getitem__(self, key: slice) -> list[Fruit]:
            raise AssertionError("async iterable should not be sliced")

    @strawberry.type(name="Connection", description="A connection to a list of items.")
    class DummyListConnectionWithTotalCount(relay.ListConnection[relay.NodeType]):
        @strawberry.field(description="Total quantity of existing nodes.")
        def total_count(self) -> int:
            return -1

    @strawberry.type
    class Query:
        @relay.connection(DummyListConnectionWithTotalCount[Fruit])
        async def fruits_gen(self) -> AsyncGenerator[Fruit, None]:
            nonlocal consumed
            for fruit in fruits_resolver():
                consumed += 1
                yield fruit

        @relay.connection(DummyListConnectionWithTotalCount[Fruit])
        async def fruits_iterable(self) -> AsyncIterable[Fruit]:
            return AsyncOnlyIterable()

    mock = mocker.patch("strawberry.relay.types.Edge.resolve_edge")
    schema = strawberry.Schema(query=Query)
    ret = await schema.execute(
        """
    query {
      fruitsGen {
        totalCount
      }
      fruitsIterable {
        totalCount
      }
    }
    """
    )
    mock.assert_not_called()
    assert consumed == 0
    assert ret.errors is None
    assert ret.data == {
        "fruitsGen": {"totalCount": -1},
        "fruitsIterable": {"totalCount": -1},
    }


async def test_async_list_connection_without_edges_or_page_info_direct_await():
    consumed = 0

    async def async_fruits() -> AsyncGenerator[Fruit, None]:
        nonlocal consumed
        for fruit in fruits_resolver():
            consumed += 1
            yield fruit

    @strawberry.type(name="Connection")
    class CountingConnection(relay.ListConnection[relay.NodeType]):
        @strawberry.field
        def total_count(self) -> int:
            return 5

    @strawberry.type
    class Query:
        @strawberry.field
        async def fruits(self, info: Info) -> CountingConnection[Fruit]:
            resolved = CountingConnection[Fruit].resolve_connection(
                async_fruits(), info=info
            )
            assert inspect.isawaitable(resolved)
            conn = await resolved
            assert conn.edges == []
            assert conn.page_info == relay.PageInfo(
                has_next_page=False,
                has_previous_page=False,
                start_cursor=None,
                end_cursor=None,
            )
            return conn

    schema = strawberry.Schema(query=Query)
    ret = await schema.execute("{ fruits { totalCount } }")
    assert ret.errors is None
    assert ret.data == {"fruits": {"totalCount": 5}}
    assert consumed == 0


async def test_list_connection_auto_camel_case_false_resolves_page_info():
    consumed = 0

    @strawberry.type(name="Connection")
    class CountingConnection(relay.ListConnection[relay.NodeType]):
        @strawberry.field
        def total_count(self) -> int:
            return 5

    @strawberry.type
    class Query:
        @relay.connection(CountingConnection[Fruit])
        def fruits_sync(self) -> list[Fruit]:
            return list(fruits_resolver())

        @relay.connection(CountingConnection[Fruit])
        async def fruits_async(self) -> AsyncGenerator[Fruit, None]:
            nonlocal consumed
            for fruit in fruits_resolver():
                consumed += 1
                yield fruit

        @strawberry.field
        def check_default_helper(self, info: Info) -> CountingConnection[Fruit]:
            assert should_resolve_list_connection_edges(info) is True
            return CountingConnection(
                edges=[],
                page_info=relay.PageInfo(
                    has_next_page=False,
                    has_previous_page=False,
                    start_cursor=None,
                    end_cursor=None,
                ),
            )

    schema = strawberry.Schema(
        query=Query, config=StrawberryConfig(auto_camel_case=False)
    )

    sync_res = schema.execute_sync(
        "{ fruits_sync(first: 1) { page_info { has_next_page end_cursor } } }"
    )
    assert sync_res.errors is None
    assert sync_res.data == {
        "fruits_sync": {
            "page_info": {
                "has_next_page": True,
                "end_cursor": to_base64("arrayconnection", 0),
            }
        }
    }

    async_res = await schema.execute(
        "{ fruits_async(first: 1) { page_info { has_next_page end_cursor } } }"
    )
    assert async_res.errors is None
    assert async_res.data == {
        "fruits_async": {
            "page_info": {
                "has_next_page": True,
                "end_cursor": to_base64("arrayconnection", 0),
            }
        }
    }
    assert consumed == 2

    consumed = 0
    skip_res = await schema.execute("{ fruits_async { total_count } }")
    assert skip_res.errors is None
    assert skip_res.data == {"fruits_async": {"total_count": 5}}
    assert consumed == 0

    helper_res = schema.execute_sync(
        "{ check_default_helper { page_info { has_next_page } } }"
    )
    assert helper_res.errors is None


async def test_list_connection_custom_name_converter_resolves_page_info():
    class PrefixNameConverter(NameConverter):
        def from_field(self, field) -> str:
            return f"x_{field.python_name}"

    @strawberry.type
    class Query:
        @relay.connection(relay.ListConnection[Fruit])
        async def fruits(self) -> AsyncGenerator[Fruit, None]:
            for fruit in fruits_resolver():
                yield fruit

    schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(name_converter=PrefixNameConverter()),
    )
    res = await schema.execute(
        "{ x_fruits(first: 1) { x_page_info { x_has_next_page x_end_cursor } } }"
    )
    assert res.errors is None
    assert res.data == {
        "x_fruits": {
            "x_page_info": {
                "x_has_next_page": True,
                "x_end_cursor": to_base64("arrayconnection", 0),
            }
        }
    }


def test_list_connection_with_nested_fragments():
    ret = schema.execute_sync(
        """
    query {
      fruits {
        ...FruitFragment
      }
    }

    fragment FruitFragment on FruitConnection {
        edges {
            node {
                id
            }
        }
    }
    """
    )
    assert ret.errors is None
    assert ret.data == {
        "fruits": {
            "edges": [
                {"node": {"id": "RnJ1aXQ6MQ=="}},
                {"node": {"id": "RnJ1aXQ6Mg=="}},
                {"node": {"id": "RnJ1aXQ6Mw=="}},
                {"node": {"id": "RnJ1aXQ6NA=="}},
                {"node": {"id": "RnJ1aXQ6NQ=="}},
            ]
        }
    }


async def test_list_connection_does_not_convert_the_nested_selection(
    mocker: MagicMock,
):
    @strawberry.type
    class Basket:
        @relay.connection(relay.ListConnection[Fruit])
        def fruits(self) -> list[Fruit]:
            return []

    @strawberry.type
    class Query:
        @strawberry.field
        def baskets(self) -> list[Basket]:
            return [Basket(), Basket()]

    # `info.selected_fields` converts everything below the connection and
    # would do so again for every basket
    spy = mocker.spy(SelectedField, "from_node")
    schema = strawberry.Schema(query=Query)
    query = """
    query {
      baskets {
        fruits {
          edges {
            node {
              id
              name
              color
            }
          }
        }
      }
    }
    """
    expected = {"baskets": [{"fruits": {"edges": []}}] * 2}

    ret = schema.execute_sync(query)
    assert ret.errors is None
    assert ret.data == expected

    ret = await schema.execute(query)
    assert ret.errors is None
    assert ret.data == expected

    spy.assert_not_called()


def test_list_connection_inspects_each_fragment_once(mocker: MagicMock):
    spy = mocker.spy(SelectedField, "from_node")

    # every fragment spreads the next one twice
    levels = 20
    fragments = "\n".join(
        f"fragment F{i} on FruitConnection {{ ...F{i + 1} ...F{i + 1} }}"
        for i in range(levels)
    )
    ret = schema.execute_sync(
        f"""
        query {{ fruits {{ ...F0 }} }}
        {fragments}
        fragment F{levels} on FruitConnection {{ edges {{ node {{ name }} }} }}
        """
    )

    assert ret.errors is None
    assert ret.data == {
        "fruits": {
            "edges": [
                {"node": {"name": "Banana"}},
                {"node": {"name": "Apple"}},
                {"node": {"name": "Pineapple"}},
                {"node": {"name": "Grape"}},
                {"node": {"name": "Orange"}},
            ]
        }
    }
    spy.assert_not_called()


def test_list_connection_built_inside_a_wrapper_type_resolves_edges():
    @strawberry.type
    class FruitsWrapper:
        fruits: relay.ListConnection[Fruit]

    @strawberry.type
    class Query:
        @strawberry.field
        def wrapper(self, info: Info) -> FruitsWrapper:
            # the connection is resolved with the wrapper field's info, so the
            # `edges` selection sits one level below it
            connection = relay.ListConnection[Fruit].resolve_connection(
                list(fruits_resolver()), info=info, first=2
            )
            assert isinstance(connection, relay.ListConnection)
            return FruitsWrapper(fruits=connection)

    schema = strawberry.Schema(query=Query)
    ret = schema.execute_sync(
        """
        query {
          wrapper {
            fruits {
              edges { node { name } }
            }
          }
        }
        """
    )

    assert ret.errors is None
    assert ret.data == {
        "wrapper": {
            "fruits": {
                "edges": [{"node": {"name": "Banana"}}, {"node": {"name": "Apple"}}]
            }
        }
    }


def test_list_connection_built_two_levels_below_the_resolver_resolves_edges():
    @strawberry.type
    class Inner:
        fruits: relay.ListConnection[Fruit]

    @strawberry.type
    class Outer:
        inner: Inner

    @strawberry.type
    class Query:
        @strawberry.field
        def outer(self, info: Info) -> Outer:
            # the connection is resolved with the outer field's info, so the
            # `edges` selection sits two levels below it, under fields that
            # are not connections
            connection = relay.ListConnection[Fruit].resolve_connection(
                list(fruits_resolver()), info=info, first=2
            )
            assert isinstance(connection, relay.ListConnection)
            return Outer(inner=Inner(fruits=connection))

    schema = strawberry.Schema(query=Query)
    expected = {
        "outer": {
            "inner": {
                "fruits": {
                    "edges": [
                        {"node": {"name": "Banana"}},
                        {"node": {"name": "Apple"}},
                    ]
                }
            }
        }
    }

    ret = schema.execute_sync(
        """
        query {
          outer {
            inner {
              fruits {
                edges { node { name } }
              }
            }
          }
        }
        """
    )
    assert ret.errors is None
    assert ret.data == expected

    ret = schema.execute_sync(
        """
        query {
          outer { ...OuterFields }
        }

        fragment OuterFields on Outer {
          inner {
            ... on Inner { fruits { ...Edges } }
          }
        }

        fragment Edges on FruitConnection {
          edges { node { name } }
        }
        """
    )
    assert ret.errors is None
    assert ret.data == expected
