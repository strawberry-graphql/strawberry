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
