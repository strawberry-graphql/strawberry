# - 1. test fragments
# - 2. test variables
# - 3. test input objects
# - 4. test mutations (raise?)
# - 5. test subscriptions (raise)

from pathlib import Path

import pytest
from pytest_snapshot.plugin import Snapshot

from strawberry.codegen import QueryCodegen, QueryCodegenPlugin
from strawberry.codegen.exceptions import (
    MultipleOperationsProvidedError,
    NoOperationNameProvidedError,
    NoOperationProvidedError,
)
from strawberry.codegen.plugins.python import PythonPlugin
from strawberry.codegen.plugins.typescript import TypeScriptPlugin

HERE = Path(__file__).parent
QUERIES = list(HERE.glob("queries/*.graphql"))


@pytest.mark.parametrize(
    ("plugin_class", "plugin_name", "extension"),
    [
        (PythonPlugin, "python", "py"),
        (TypeScriptPlugin, "typescript", "ts"),
    ],
    ids=["python", "typescript"],
)
@pytest.mark.parametrize("query", QUERIES, ids=[x.name for x in QUERIES])
def test_codegen(  # noqa: PLR0917
    query: Path,
    plugin_class: type[QueryCodegenPlugin],
    plugin_name: str,
    extension: str,
    snapshot: Snapshot,
    schema,
):
    generator = QueryCodegen(schema, plugins=[plugin_class(query)])

    result = generator.run(query.read_text())

    code = result.to_string()

    snapshot.snapshot_dir = HERE / "snapshots" / plugin_name
    snapshot.assert_match(code, f"{query.with_suffix('').stem}.{extension}")


def test_codegen_fails_if_no_operation_name(schema, tmp_path):
    query = tmp_path / "query.graphql"
    data = "query { hello }"
    with query.open("w") as f:
        f.write(data)

    generator = QueryCodegen(schema, plugins=[PythonPlugin(query)])

    with pytest.raises(NoOperationNameProvidedError):
        generator.run(data)


def test_codegen_fails_if_no_operation(schema, tmp_path):
    query = tmp_path / "query.graphql"
    data = "type X { hello: String }"
    with query.open("w") as f:
        f.write(data)

    generator = QueryCodegen(schema, plugins=[PythonPlugin(query)])

    with pytest.raises(NoOperationProvidedError):
        generator.run(data)


def test_fails_with_multiple_operations(schema, tmp_path):
    query = tmp_path / "query.graphql"
    data = "query { hello } query { world }"
    with query.open("w") as f:
        f.write(data)

    generator = QueryCodegen(schema, plugins=[PythonPlugin(query)])

    with pytest.raises(MultipleOperationsProvidedError):
        generator.run(data)


@pytest.mark.parametrize("plugin_class", [PythonPlugin, TypeScriptPlugin])
def test_nested_fragment_spread_does_not_depend_on_definition_order(
    plugin_class: type[QueryCodegenPlugin], schema, tmp_path
):
    operation = "query OperationName { listLife { ...LifeFields } }"
    life_fields = (
        "fragment LifeFields on PersonAnimalLifeContainer"
        " { items1 { ...PersonFields } }"
    )
    person_fields = "fragment PersonFields on Person { name age }"
    query = tmp_path / "query.graphql"

    def generate(document: str) -> str:
        generator = QueryCodegen(schema, plugins=[plugin_class(query)])
        return generator.run(document).to_string()

    inner_first = generate(f"{operation}\n{person_fields}\n{life_fields}")
    inner_last = generate(f"{operation}\n{life_fields}\n{person_fields}")

    assert inner_last == inner_first
    assert "PersonFields" in inner_last


def test_python_plugin_custom_scalar_map_and_fallback(tmp_path):
    from typing import NewType

    import strawberry
    from strawberry.schema.config import StrawberryConfig

    JSONObject = NewType("JSONObject", object)
    TimelessDate = NewType("TimelessDate", object)
    UnmappedScalar = NewType("UnmappedScalar", object)

    @strawberry.type
    class Query:
        @strawberry.field
        def metadata(self) -> JSONObject:
            return JSONObject({})

        @strawberry.field
        def created(self) -> TimelessDate:
            return TimelessDate("")

        @strawberry.field
        def extra(self) -> UnmappedScalar:
            return UnmappedScalar("")

    local_schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(
            scalar_map={
                JSONObject: strawberry.scalar(name="JSONObject"),
                TimelessDate: strawberry.scalar(name="TimelessDate"),
                UnmappedScalar: strawberry.scalar(name="UnmappedScalar"),
            }
        ),
    )
    query = tmp_path / "scalars.graphql"
    plugin = PythonPlugin(
        query,
        scalar_map={
            "JSONObject": "dict[str, typing.Any]",
            "TimelessDate": "datetime.date",
        },
    )
    generator = QueryCodegen(local_schema, plugins=[plugin])
    with pytest.warns(UserWarning, match="UnmappedScalar"):
        output = generator.run("query Scalars { metadata created extra }").to_string()

    assert "from typing import Any, NewType" in output
    assert "from datetime import date" in output
    assert 'UnmappedScalar = NewType("UnmappedScalar", Any)' in output
    assert "metadata: dict[str, Any]" in output
    assert "created: date" in output
    assert "extra: UnmappedScalar" in output
    compile(output, "scalars.py", "exec")


def test_python_plugin_scalar_security_literals_and_import_collisions(tmp_path):
    from typing import NewType

    import strawberry
    from strawberry.schema.config import StrawberryConfig

    Mode = NewType("Mode", object)
    AddrA = NewType("AddrA", object)
    AddrB = NewType("AddrB", object)
    Unsafe = NewType("Unsafe", object)

    @strawberry.type
    class Query:
        @strawberry.field
        def mode(self) -> Mode:
            return Mode("a.b")

        @strawberry.field
        def addr_a(self) -> AddrA:
            return AddrA("")

        @strawberry.field
        def addr_b(self) -> AddrB:
            return AddrB("")

        @strawberry.field
        def unsafe(self) -> Unsafe:
            return Unsafe("")

    local_schema = strawberry.Schema(
        query=Query,
        config=StrawberryConfig(
            scalar_map={
                Mode: strawberry.scalar(name="Mode"),
                AddrA: strawberry.scalar(name="AddrA"),
                AddrB: strawberry.scalar(name="AddrB"),
                Unsafe: strawberry.scalar(name="Unsafe"),
            }
        ),
    )

    query = tmp_path / "safe.graphql"
    plugin = PythonPlugin(
        query,
        scalar_map={
            "Mode": 'typing.Literal["a.b"]',
            "AddrA": "customer.models.Address",
            "AddrB": "supplier.models.Address",
        },
    )
    output = (
        QueryCodegen(local_schema, plugins=[plugin])
        .run("query Safe { mode addrA addrB }")
        .to_string()
    )

    assert "from typing import Literal" in output
    assert "from customer.models import Address" in output
    assert "from supplier.models import Address as Address_2" in output
    assert "mode: Literal['a.b']" in output
    assert "addr_a: Address" in output
    assert "addr_b: Address_2" in output
    assert "from a import b" not in output

    bad_plugin = PythonPlugin(
        query,
        scalar_map={"Unsafe": "__import__('os').system('echo pwned')"},
    )
    with pytest.raises(ValueError, match="Unsupported scalar type annotation"):
        QueryCodegen(local_schema, plugins=[bad_plugin]).run("query Bad { unsafe }")
