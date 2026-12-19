from collections.abc import AsyncGenerator
from typing import Any

import pytest

import strawberry
from strawberry.exceptions import UndecoratedSubclassError
from strawberry.extensions import SchemaExtension


@strawberry.type
class Query:
    name: str

    @strawberry.field
    def greeting(self) -> str:
        return f"Hello, {self.name}!"


@strawberry.type
class Mutation:
    prefix: str

    @strawberry.mutation
    def say(self, text: str) -> str:
        return f"{self.prefix}: {text}"


@strawberry.type
class Subscription:
    start: int

    @strawberry.subscription
    async def count(self, steps: int = 2) -> AsyncGenerator[int, None]:
        for i in range(self.start, self.start + steps):
            yield i


def test_schema_query_instance_sync():
    root = Query(name="Patrick")
    schema = strawberry.Schema(query=root)

    assert schema.query is Query
    assert str(schema) == str(strawberry.Schema(query=Query))

    result = schema.execute_sync("{ name greeting }")
    assert result.errors is None
    assert result.data == {"name": "Patrick", "greeting": "Hello, Patrick!"}


async def test_schema_query_mutation_subscription_instances():
    schema = strawberry.Schema(
        query=Query(name="Patrick"),
        mutation=Mutation(prefix="LOG"),
        subscription=Subscription(start=10),
    )

    assert schema.query is Query
    assert schema.mutation is Mutation
    assert schema.subscription is Subscription

    query_result = await schema.execute("{ name greeting }")
    assert query_result.errors is None
    assert query_result.data == {"name": "Patrick", "greeting": "Hello, Patrick!"}

    mutation_result = await schema.execute('mutation { say(text: "hi") }')
    assert mutation_result.errors is None
    assert mutation_result.data == {"say": "LOG: hi"}

    sub = await schema.subscribe("subscription { count(steps: 3) }")
    values = [res.data["count"] async for res in sub if res.data is not None]
    assert values == [10, 11, 12]


async def test_schema_root_instance_overridden_by_explicit_root_value():
    schema = strawberry.Schema(
        query=Query(name="Default"),
        mutation=Mutation(prefix="DEFAULT"),
        subscription=Subscription(start=1),
    )

    sync_override = schema.execute_sync(
        "{ name greeting }", root_value=Query(name="Override")
    )
    assert sync_override.errors is None
    assert sync_override.data == {"name": "Override", "greeting": "Hello, Override!"}

    async_override = await schema.execute(
        'mutation { say(text: "ok") }', root_value=Mutation(prefix="CUSTOM")
    )
    assert async_override.errors is None
    assert async_override.data == {"say": "CUSTOM: ok"}

    sub = await schema.subscribe(
        "subscription { count(steps: 2) }", root_value=Subscription(start=50)
    )
    values = [res.data["count"] async for res in sub if res.data is not None]
    assert values == [50, 51]


async def test_schema_stream_uses_operation_default_root_value():
    schema = strawberry.Schema(
        query=Query(name="StreamQuery"),
        mutation=Mutation(prefix="STREAM"),
        subscription=Subscription(start=7),
    )

    query_stream = await schema.stream("{ name }")
    query_results = [res async for res in query_stream]
    assert len(query_results) == 1
    assert query_results[0].errors is None
    assert query_results[0].data == {"name": "StreamQuery"}

    mutation_stream = await schema.stream('mutation { say(text: "go") }')
    mutation_results = [res async for res in mutation_stream]
    assert len(mutation_results) == 1
    assert mutation_results[0].errors is None
    assert mutation_results[0].data == {"say": "STREAM: go"}

    sub_stream = await schema.stream("subscription { count(steps: 2) }")
    sub_values = [res.data["count"] async for res in sub_stream if res.data is not None]
    assert sub_values == [7, 8]


def test_schema_multi_operation_document_selects_matching_root_value():
    schema = strawberry.Schema(
        query=Query(name="DocQuery"),
        mutation=Mutation(prefix="DOC"),
    )
    document = """
        query GetName { name }
        mutation RunSay { say(text: "hello") }
    """

    q_res = schema.execute_sync(document, operation_name="GetName")
    assert q_res.errors is None
    assert q_res.data == {"name": "DocQuery"}

    m_res = schema.execute_sync(document, operation_name="RunSay")
    assert m_res.errors is None
    assert m_res.data == {"say": "DOC: hello"}


def test_schema_mixed_class_and_instance_roots():
    @strawberry.type
    class StaticQuery:
        @strawberry.field
        def has_root(self) -> bool:
            return self is not None

    schema = strawberry.Schema(
        query=StaticQuery,
        mutation=Mutation(prefix="MIX"),
    )

    q_res = schema.execute_sync("{ hasRoot }")
    assert q_res.errors is None
    assert q_res.data == {"hasRoot": False}

    m_res = schema.execute_sync('mutation { say(text: "ok") }')
    assert m_res.errors is None
    assert m_res.data == {"say": "MIX: ok"}


def test_schema_falsy_root_instance_and_falsy_override():
    @strawberry.type
    class FalsyQuery:
        name: str

        def __bool__(self) -> bool:
            return False

    schema = strawberry.Schema(query=FalsyQuery(name="FalsyDefault"))

    default_res = schema.execute_sync("{ name }")
    assert default_res.errors is None
    assert default_res.data == {"name": "FalsyDefault"}

    override_res = schema.execute_sync(
        "{ name }", root_value=FalsyQuery(name="FalsyExplicit")
    )
    assert override_res.errors is None
    assert override_res.data == {"name": "FalsyExplicit"}


def test_schema_extension_sees_default_root_value():
    seen_roots: list[Any] = []

    class CaptureRootExtension(SchemaExtension):
        def on_execute(self):
            seen_roots.append(self.execution_context.root_value)
            yield

    root = Query(name="Tracked")
    schema = strawberry.Schema(query=root, extensions=[CaptureRootExtension])

    result = schema.execute_sync("{ name }")
    assert result.errors is None
    assert result.data == {"name": "Tracked"}
    assert seen_roots == [root]


def test_schema_rejects_undecorated_subclass_instance():
    class SubQuery(Query):
        pass

    with pytest.raises(UndecoratedSubclassError):
        strawberry.Schema(query=SubQuery(name="Bad"))

    with pytest.raises(UndecoratedSubclassError):
        strawberry.federation.Schema(query=SubQuery(name="Bad"))


async def test_federation_schema_root_instances_and_entities():
    @strawberry.federation.type(keys=["id"])
    class User:
        id: strawberry.ID

        @classmethod
        def resolve_reference(cls, id: strawberry.ID) -> "User":
            return cls(id=id)

    @strawberry.type
    class FedQuery:
        service_name: str

        @strawberry.field
        def user(self) -> User:
            return User(id=strawberry.ID("1"))

    schema = strawberry.federation.Schema(
        query=FedQuery(service_name="users"),
        mutation=Mutation(prefix="FED"),
        subscription=Subscription(start=3),
    )

    q_res = schema.execute_sync(
        """
        query {
            serviceName
            _service { sdl }
            _entities(representations: [{ __typename: "User", id: "42" }]) {
                ... on User { id }
            }
        }
        """
    )
    assert q_res.errors is None
    assert q_res.data is not None
    assert q_res.data["serviceName"] == "users"
    assert "type User" in q_res.data["_service"]["sdl"]
    assert q_res.data["_entities"] == [{"id": "42"}]

    m_res = await schema.execute('mutation { say(text: "fed") }')
    assert m_res.errors is None
    assert m_res.data == {"say": "FED: fed"}

    sub = await schema.subscribe("subscription { count(steps: 2) }")
    values = [res.data["count"] async for res in sub if res.data is not None]
    assert values == [3, 4]


def test_federation_schema_mutation_instance_without_query():
    schema = strawberry.federation.Schema(mutation=Mutation(prefix="ONLY_MUT"))

    m_res = schema.execute_sync('mutation { say(text: "ok") }')
    assert m_res.errors is None
    assert m_res.data == {"say": "ONLY_MUT: ok"}
