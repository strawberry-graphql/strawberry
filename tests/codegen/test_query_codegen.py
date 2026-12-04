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


def test_python_plugin_emits_schema_descriptions_as_docstrings(tmp_path):
    import strawberry

    @strawberry.type(description="A tracked issue.")
    class Issue:
        id: strawberry.ID = strawberry.field(description="Unique identifier.")
        title: str = strawberry.field(description="Line 1.\nLine 2.")

    @strawberry.input(description="Fields for a new issue.")
    class IssueCreateInput:
        title: str = strawberry.field(description='Title with "quotes".')

    @strawberry.type
    class Query:
        @strawberry.field
        def issue(self, id: strawberry.ID) -> Issue:
            return Issue(id=id, title="")

    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def issue_create(self, input: IssueCreateInput) -> Issue:
            return Issue(id=strawberry.ID("1"), title=input.title)

    local_schema = strawberry.Schema(query=Query, mutation=Mutation)
    document = """
    mutation Create($input: IssueCreateInput!) {
        issueCreate(input: $input) {
            id
            title
        }
    }
    """
    query = tmp_path / "ops.graphql"
    generator = QueryCodegen(local_schema, plugins=[PythonPlugin(query)])
    output = generator.run(document).to_string()

    assert 'class CreateResultIssueCreate:\n    """A tracked issue."""' in output
    assert '    id: str\n    """Unique identifier."""' in output
    assert '    title: str\n    """\n    Line 1.\n    Line 2.\n    """' in output
    assert 'class IssueCreateInput:\n    """Fields for a new issue."""' in output
    assert '    title: str\n    """Title with "quotes"."""' in output
    # Generated Python must be syntactically valid
    compile(output, "ops.py", "exec")


def test_python_plugin_docstring_edge_cases_and_fragments(tmp_path):
    from typing import Union

    import strawberry

    @strawberry.type(description='Example: """')
    class Bug:
        id: strawberry.ID = strawberry.field(description="")
        note: str = strawberry.field(description="Null\x00byte")

    @strawberry.type(description="A feature item.")
    class Feature:
        id: strawberry.ID

    @strawberry.type
    class Query:
        @strawberry.field
        def item(self) -> Union[Bug, Feature]:
            return Feature(id=strawberry.ID("1"))

    local_schema = strawberry.Schema(query=Query)

    frag_doc = """
    fragment BugFields on Bug {
        id
        note
    }
    query GetItem {
        item {
            ... on Bug { id note }
            ... on Feature { id }
        }
    }
    """
    query = tmp_path / "edge.graphql"
    output = (
        QueryCodegen(local_schema, plugins=[PythonPlugin(query)])
        .run(frag_doc)
        .to_string()
    )

    assert 'class BugFields:\n    """Example: \\"\\"\\""""' in output
    assert '    id: str\n    """"""' in output
    assert '    note: str\n    """Null\\x00byte"""' in output
    assert 'class GetItemResultItemFeature:\n    """A feature item."""' in output
    compile(output, "edge.py", "exec")
