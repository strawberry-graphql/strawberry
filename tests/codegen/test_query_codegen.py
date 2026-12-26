# - 1. test fragments
# - 2. test variables
# - 3. test input objects
# - 4. test mutations (raise?)
# - 5. test subscriptions (raise)

from enum import Enum, IntEnum, StrEnum
from pathlib import Path
from typing import Any

import pytest
from graphql import GraphQLError
from pytest_snapshot.plugin import Snapshot

import strawberry
from strawberry.codegen import QueryCodegen, QueryCodegenPlugin
from strawberry.codegen.exceptions import (
    InvalidOperationError,
    MultipleOperationsProvidedError,
    NoOperationNameProvidedError,
    NoOperationProvidedError,
)
from strawberry.codegen.plugins.python import PythonPlugin
from strawberry.codegen.plugins.typescript import TypeScriptPlugin
from strawberry.codegen.query_codegen import _py_to_graphql_value
from strawberry.codegen.types import (
    GraphQLEnum,
    GraphQLEnumValue,
    GraphQLObjectValue,
)
from strawberry.schema.config import StrawberryConfig
from strawberry.schema.name_converter import NameConverter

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


def test_fails_with_field_not_in_schema(schema, tmp_path):
    query = tmp_path / "query.graphql"
    data = "query OperationName {\n  integr\n}"
    with query.open("w") as f:
        f.write(data)

    generator = QueryCodegen(schema, plugins=[PythonPlugin(query)])

    with pytest.raises(InvalidOperationError) as exc_info:
        generator.run(data)

    assert exc_info.value.messages == [
        "2:3: Cannot query field 'integr' on type 'Query'. Did you mean 'integer'?"
    ]


def test_fails_with_unknown_fragment(schema, tmp_path):
    query = tmp_path / "query.graphql"
    data = "query OperationName { ...Missing }"
    with query.open("w") as f:
        f.write(data)

    generator = QueryCodegen(schema, plugins=[PythonPlugin(query)])

    with pytest.raises(InvalidOperationError, match="Unknown fragment 'Missing'"):
        generator.run(data)


def test_enum_names_from_values(tmp_path):
    @strawberry.enum
    class Flavour(Enum):
        VANILLA = "vanilla"

    @strawberry.type
    class Query:
        flavour: Flavour

    schema = strawberry.Schema(
        Query, config=StrawberryConfig(enum_graphql_name_from="value")
    )
    generator = QueryCodegen(schema, plugins=[TypeScriptPlugin(tmp_path)])

    code = generator.run("query Flavours { flavour }").to_string()

    assert 'vanilla = "vanilla"' in code
    assert "VANILLA" not in code


def test_enum_defaults_use_the_names_of_the_schema(tmp_path):
    @strawberry.enum
    class Flavour(Enum):
        VANILLA = "vanilla"

    @strawberry.enum(graphql_name_from="key")
    class Size(Enum):
        BIG = "big"

    @strawberry.enum
    class Topping(Enum):
        NUTS = strawberry.enum_value("nuts", name="hazelnuts")

    @strawberry.input
    class Order:
        flavour: Flavour = Flavour.VANILLA
        extra_flavours: list[Flavour] = (Flavour.VANILLA,)  # type: ignore
        size: Size = Size.BIG
        topping: Topping = Topping.NUTS

    @strawberry.type
    class Query:
        @strawberry.field
        def price(self, order: Order) -> int:
            return 1

    schema = strawberry.Schema(
        Query, config=StrawberryConfig(enum_graphql_name_from="value")
    )
    generator = QueryCodegen(schema, plugins=[PythonPlugin(tmp_path)])

    code = generator.run("query Price($order: Order!) { price(order: $order) }")
    module: dict[str, Any] = {}
    exec(code.to_string(), module)  # noqa: S102

    order = module["Order"]
    assert order.flavour is module["Flavour"].vanilla
    assert order.extra_flavours == [module["Flavour"].vanilla]
    assert order.size is module["Size"].BIG
    assert order.topping is module["Topping"].hazelnuts


def test_enum_in_a_mapping_uses_the_collected_name():
    class Flavour(Enum):
        VANILLA = "vanilla"

    types = [GraphQLEnum("Flavour", ["vanilla"], Flavour)]

    assert _py_to_graphql_value({"flavour": Flavour.VANILLA}, types) == (
        GraphQLObjectValue({"flavour": GraphQLEnumValue("vanilla", "Flavour")})
    )


def test_enum_default_is_found_by_identity(tmp_path):
    @strawberry.enum
    class Limit(Enum):
        SOME = 1.0
        NONE = float("nan")

        def __eq__(self, other):
            return isinstance(other, Limit)

        __hash__ = Enum.__hash__

    @strawberry.input
    class Order:
        limit: Limit = Limit.NONE

    @strawberry.type
    class Query:
        @strawberry.field
        def price(self, order: Order) -> int:
            return 1

    generator = QueryCodegen(strawberry.Schema(Query), plugins=[PythonPlugin(tmp_path)])

    code = generator.run("query Price($order: Order!) { price(order: $order) }")

    assert "limit: Limit = Limit.NONE" in code.to_string()


class LowerCaseEnums(NameConverter):
    def from_enum_value(self, enum, enum_value):
        return super().from_enum_value(enum, enum_value).lower()


def test_enum_default_of_an_int_field(tmp_path):
    @strawberry.enum
    class Level(IntEnum):
        LOW = 1

    @strawberry.input
    class Order:
        level: int = Level.LOW

    @strawberry.type
    class Query:
        @strawberry.field
        def price(self, order: Order) -> int:
            return 1

    schema = strawberry.Schema(
        Query,
        config=StrawberryConfig(
            enum_graphql_name_from="value", name_converter=LowerCaseEnums()
        ),
    )
    generator = QueryCodegen(schema, plugins=[TypeScriptPlugin(tmp_path)])

    code = generator.run("query Price($order: Order!) { price(order: $order) }")

    assert "level: number" in code.to_string()
    assert "Level" not in schema.schema_converter.type_map


def test_enum_default_of_a_str_field_before_the_enum(tmp_path):
    @strawberry.enum
    class Flavour(StrEnum):
        VANILLA = "vanilla"

    @strawberry.input
    class Order:
        label: str = Flavour.VANILLA
        flavour: Flavour = Flavour.VANILLA

    @strawberry.type
    class Query:
        @strawberry.field
        def price(self, order: Order) -> int:
            return 1

    schema = strawberry.Schema(
        Query, config=StrawberryConfig(enum_graphql_name_from="value")
    )
    generator = QueryCodegen(schema, plugins=[PythonPlugin(tmp_path)])

    code = generator.run("query Price($order: Order!) { price(order: $order) }")
    module: dict[str, Any] = {}
    exec(code.to_string(), module)  # noqa: S102

    order = module["Order"]
    assert order.label is module["Flavour"].vanilla
    assert order.flavour is module["Flavour"].vanilla


def test_enum_names_use_the_name_converter(tmp_path):
    @strawberry.enum
    class Flavour(Enum):
        VANILLA = 1

    @strawberry.input
    class Order:
        flavour: Flavour = Flavour.VANILLA

    @strawberry.type
    class Query:
        @strawberry.field
        def price(self, order: Order) -> int:
            return 1

    schema = strawberry.Schema(
        Query, config=StrawberryConfig(name_converter=LowerCaseEnums())
    )
    generator = QueryCodegen(schema, plugins=[PythonPlugin(tmp_path)])

    code = generator.run("query Price($order: Order!) { price(order: $order) }")

    assert 'vanilla = "vanilla"' in code.to_string()
    assert "flavour: Flavour = Flavour.vanilla" in code.to_string()


def test_invalid_operation_error_without_location():
    error = InvalidOperationError([GraphQLError("Something is wrong.")])

    assert error.messages == ["Something is wrong."]
    assert str(error) == "Something is wrong."
