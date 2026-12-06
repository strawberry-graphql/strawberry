from graphql import located_error

import strawberry
from strawberry.types import Info


def test_fetch_entities():
    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str

        @classmethod
        def resolve_reference(cls, upc) -> "Product":
            return Product(upc=upc)

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [{"__typename": "Product", "upc": "B00005N5PF"}]
        },
    )

    assert not result.errors

    assert result.data == {"_entities": [{"upc": "B00005N5PF"}]}


def test_info_param_in_resolve_reference():
    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str
        debug_field_name: str

        @classmethod
        def resolve_reference(cls, info: strawberry.Info, upc: str) -> "Product":
            return Product(upc=upc, debug_field_name=info.field_name)

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                    debugFieldName
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [{"__typename": "Product", "upc": "B00005N5PF"}]
        },
    )

    assert not result.errors

    assert result.data == {
        "_entities": [
            {
                "upc": "B00005N5PF",
                # _entities is the field that's called by federation
                "debugFieldName": "_entities",
            }
        ]
    }


def test_does_not_need_custom_resolve_reference_for_basic_things():
    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [{"__typename": "Product", "upc": "B00005N5PF"}]
        },
    )

    assert not result.errors

    assert result.data == {"_entities": [{"upc": "B00005N5PF"}]}


def test_does_not_need_custom_resolve_reference_nested():
    @strawberry.federation.type(keys=["id"])
    class Something:
        id: str

    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str
        something: Something

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                    something {
                        id
                    }
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [
                {"__typename": "Product", "upc": "B00005N5PF", "something": {"id": "1"}}
            ]
        },
    )

    assert not result.errors

    assert result.data == {
        "_entities": [{"upc": "B00005N5PF", "something": {"id": "1"}}]
    }


def test_fails_properly_when_wrong_key_is_passed():
    @strawberry.type
    class Something:
        id: str

    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str
        something: Something

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                    something {
                        id
                    }
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [{"__typename": "Product", "not_upc": "B00005N5PF"}]
        },
    )

    assert result.errors

    assert result.errors[0].message == "Unable to resolve reference for Product"


def test_fails_properly_when_wrong_data_is_passed():
    @strawberry.federation.type(keys=["id"])
    class Something:
        id: str

    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str
        something: Something

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                    something {
                        id
                    }
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [
                {
                    "__typename": "Product",
                    "upc": "B00005N5PF",
                    "not_something": {"id": "1"},
                }
            ]
        },
    )

    assert result.errors

    assert result.errors[0].message == "Unable to resolve reference for Product"


def test_propagates_original_error_message_with_auto_graphql_error_metadata():
    @strawberry.federation.type(keys=["id"])
    class Product:
        id: strawberry.ID

        @classmethod
        def resolve_reference(cls, id: strawberry.ID) -> "Product":
            raise Exception("Foo bar")

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def mock(self) -> Product | None:
            return None

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    id
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [
                {
                    "__typename": "Product",
                    "id": "B00005N5PF",
                }
            ]
        },
    )

    assert len(result.errors) == 1
    error = result.errors[0].formatted
    assert error["message"] == "Foo bar"
    assert error["path"] == ["_entities", 0]
    assert error["locations"] == [{"column": 13, "line": 3}]
    assert "extensions" not in error


def test_propagates_custom_type_error_message_with_auto_graphql_error_metadata():
    class MyTypeError(TypeError):
        pass

    @strawberry.federation.type(keys=["id"])
    class Product:
        id: strawberry.ID

        @classmethod
        def resolve_reference(cls, id: strawberry.ID) -> "Product":
            raise MyTypeError("Foo bar")

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def mock(self) -> Product | None:
            return None

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    id
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [
                {
                    "__typename": "Product",
                    "id": "B00005N5PF",
                }
            ]
        },
    )

    assert len(result.errors) == 1
    error = result.errors[0].formatted
    assert error["message"] == "Foo bar"
    assert error["path"] == ["_entities", 0]
    assert error["locations"] == [{"column": 13, "line": 3}]
    assert "extensions" not in error


def test_propagates_original_error_message_and_graphql_error_metadata():
    @strawberry.federation.type(keys=["id"])
    class Product:
        id: strawberry.ID

        @classmethod
        def resolve_reference(cls, info: Info, id: strawberry.ID) -> "Product":
            exception = Exception("Foo bar")
            exception.extensions = {"baz": "qux"}
            raise located_error(
                exception,
                nodes=info._raw_info.field_nodes[0],
                path=["_entities_override", 0],
            )

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def mock(self) -> Product | None:
            return None

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    id
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [
                {
                    "__typename": "Product",
                    "id": "B00005N5PF",
                }
            ]
        },
    )

    assert len(result.errors) == 1
    error = result.errors[0].formatted
    assert error["message"] == "Foo bar"
    assert error["path"] == ["_entities_override", 0]
    assert error["locations"] == [{"column": 13, "line": 3}]
    assert error["extensions"] == {"baz": "qux"}


async def test_can_use_async_resolve_reference():
    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str

        @classmethod
        async def resolve_reference(cls, upc: str) -> "Product":
            return Product(upc=upc)

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                }
            }
        }
    """

    result = await schema.execute(
        query,
        variable_values={
            "representations": [{"__typename": "Product", "upc": "B00005N5PF"}]
        },
    )

    assert not result.errors

    assert result.data == {"_entities": [{"upc": "B00005N5PF"}]}


async def test_can_use_async_resolve_reference_multiple_representations():
    @strawberry.federation.type(keys=["upc"])
    class Product:
        upc: str

        @classmethod
        async def resolve_reference(cls, upc: str) -> "Product":
            return Product(upc=upc)

    @strawberry.federation.type(extend=True)
    class Query:
        @strawberry.field
        def top_products(self, first: int) -> list[Product]:  # pragma: no cover
            return []

    schema = strawberry.federation.Schema(query=Query)

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Product {
                    upc
                }
            }
        }
    """

    result = await schema.execute(
        query,
        variable_values={
            "representations": [
                {"__typename": "Product", "upc": "B00005N5PF"},
                {"__typename": "Product", "upc": "B00005N5PG"},
            ]
        },
    )

    assert not result.errors

    assert result.data == {"_entities": [{"upc": "B00005N5PF"}, {"upc": "B00005N5PG"}]}


def test_resolve_reference_returning_plain_object_with_inline_resolver():
    from types import SimpleNamespace

    groups = {
        "1": SimpleNamespace(id="1", name="Hello", altname="Hey"),
        "2": SimpleNamespace(id="2", name="Strawberry"),
    }

    @strawberry.federation.type(keys=["id"])
    class Group:
        id: strawberry.ID
        name: str
        altname: str = strawberry.field(
            resolver=lambda root: getattr(root, "altname", root.name),
        )

        @classmethod
        def resolve_reference(cls, id: str) -> "Group | None":
            return groups.get(id)  # type: ignore[return-value]

    schema = strawberry.federation.Schema(types=[Group])

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Group {
                    id
                    name
                    altname
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [
                {"__typename": "Group", "id": "1"},
                {"__typename": "Group", "id": "2"},
                {"__typename": "Group", "id": "999"},
            ]
        },
    )

    assert not result.errors
    assert result.data == {
        "_entities": [
            {"id": "1", "name": "Hello", "altname": "Hey"},
            {"id": "2", "name": "Strawberry", "altname": "Strawberry"},
            None,
        ]
    }
    assert not hasattr(groups["1"], "__as_strawberry_type__")


async def test_async_resolve_reference_returning_plain_objects():
    import asyncio
    from types import SimpleNamespace

    @strawberry.federation.type(keys=["id"])
    class Group:
        id: strawberry.ID
        name: str

        @classmethod
        async def resolve_reference(cls, id: str) -> "Group":
            if id == "1":
                await asyncio.sleep(0.01)
            return SimpleNamespace(id=id, name=f"Group {id}")  # type: ignore[return-value]

    @strawberry.federation.type(keys=["id"])
    class User:
        id: strawberry.ID
        username: str

        @classmethod
        async def resolve_reference(cls, id: str) -> "User":
            return SimpleNamespace(id=id, username=f"user-{id}")  # type: ignore[return-value]

    schema = strawberry.federation.Schema(types=[Group, User])

    query = """
        query ($r1: [_Any!]!, $r2: [_Any!]!) {
            first: _entities(representations: $r1) {
                ... on Group { id name }
                ... on User { id username }
            }
            second: _entities(representations: $r2) {
                ... on Group { id name }
            }
        }
    """

    result = await schema.execute(
        query,
        variable_values={
            "r1": [
                {"__typename": "Group", "id": "1"},
                {"__typename": "User", "id": "2"},
            ],
            "r2": [{"__typename": "Group", "id": "3"}],
        },
    )

    assert not result.errors
    assert result.data == {
        "first": [
            {"id": "1", "name": "Group 1"},
            {"id": "2", "username": "user-2"},
        ],
        "second": [{"id": "3", "name": "Group 3"}],
    }


def test_resolve_reference_returning_dict_with_custom_default_resolver():
    from strawberry.schema.config import StrawberryConfig

    def dict_or_attr_resolver(root: object, field: str) -> object:
        if isinstance(root, dict):
            return root[field]
        return getattr(root, field)

    shared_row = {"id": "1", "name": "Shared"}

    @strawberry.federation.type(keys=["id"])
    class Group:
        id: strawberry.ID
        name: str

        @classmethod
        def resolve_reference(cls, id: str) -> "Group":
            return shared_row  # type: ignore[return-value]

    schema = strawberry.federation.Schema(
        types=[Group],
        config=StrawberryConfig(default_resolver=dict_or_attr_resolver),
    )

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Group {
                    id
                    name
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={
            "representations": [
                {"__typename": "Group", "id": "1"},
                {"__typename": "Group", "id": "1"},
            ]
        },
    )

    assert not result.errors
    assert result.data == {
        "_entities": [
            {"id": "1", "name": "Shared"},
            {"id": "1", "name": "Shared"},
        ]
    }
    assert not schema._entity_type_hints


def test_resolve_reference_returning_unallowed_strawberry_type_still_errors():
    @strawberry.type
    class NotAnEntity:
        id: strawberry.ID

    @strawberry.federation.type(keys=["id"])
    class Group:
        id: strawberry.ID

        @classmethod
        def resolve_reference(cls, id: str) -> "Group":
            return NotAnEntity(id=strawberry.ID(id))  # type: ignore[return-value]

    schema = strawberry.federation.Schema(types=[Group])

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Group {
                    id
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={"representations": [{"__typename": "Group", "id": "1"}]},
    )

    from strawberry.exceptions import UnallowedReturnTypeForUnion

    assert result.errors
    assert isinstance(result.errors[0].original_error, UnallowedReturnTypeForUnion)


def test_resolve_reference_respects_is_type_of_rejection():
    from types import SimpleNamespace

    from strawberry.exceptions import WrongReturnTypeForUnion

    @strawberry.federation.type(keys=["id"])
    class Group:
        id: strawberry.ID
        name: str

        @classmethod
        def is_type_of(cls, obj: object, info: strawberry.Info) -> bool:
            return getattr(obj, "kind", None) == "group"

        @classmethod
        def resolve_reference(cls, id: str) -> "Group":
            return SimpleNamespace(id=id, name="NotAGroup", kind="other")  # type: ignore[return-value]

    schema = strawberry.federation.Schema(types=[Group])

    query = """
        query ($representations: [_Any!]!) {
            _entities(representations: $representations) {
                ... on Group {
                    id
                    name
                }
            }
        }
    """

    result = schema.execute_sync(
        query,
        variable_values={"representations": [{"__typename": "Group", "id": "1"}]},
    )

    assert result.errors
    assert isinstance(result.errors[0].original_error, WrongReturnTypeForUnion)
    assert not schema._entity_type_hints
