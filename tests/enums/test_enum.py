import textwrap
from enum import Enum, IntEnum
from typing import Annotated

import pytest

import strawberry
from strawberry.exceptions import ObjectIsNotAnEnumError
from strawberry.schema.config import StrawberryConfig
from strawberry.types.base import get_object_definition
from strawberry.types.enum import StrawberryEnumDefinition


def test_basic_enum():
    @strawberry.enum
    class IceCreamFlavour(Enum):
        VANILLA = "vanilla"
        STRAWBERRY = "strawberry"
        CHOCOLATE = "chocolate"

    definition = IceCreamFlavour.__strawberry_definition__

    assert definition.name == "IceCreamFlavour"
    assert definition.description is None

    assert definition.values[0].name == "VANILLA"
    assert definition.values[0].value == "vanilla"

    assert definition.values[1].name == "STRAWBERRY"
    assert definition.values[1].value == "strawberry"

    assert definition.values[2].name == "CHOCOLATE"
    assert definition.values[2].value == "chocolate"


def test_can_pass_name_and_description():
    @strawberry.enum(name="Flavour", description="example")
    class IceCreamFlavour(Enum):
        VANILLA = "vanilla"
        STRAWBERRY = "strawberry"
        CHOCOLATE = "chocolate"

    definition = IceCreamFlavour.__strawberry_definition__

    assert definition.name == "Flavour"
    assert definition.description == "example"


def test_can_use_enum_as_arguments():
    @strawberry.enum
    class IceCreamFlavour(Enum):
        VANILLA = "vanilla"
        STRAWBERRY = "strawberry"
        CHOCOLATE = "chocolate"

    @strawberry.type
    class Query:
        @strawberry.field
        def flavour_available(self, flavour: IceCreamFlavour) -> bool:
            return flavour == IceCreamFlavour.STRAWBERRY

    field = Query.__strawberry_definition__.fields[0]

    assert isinstance(field.arguments[0].type, StrawberryEnumDefinition)


@pytest.mark.raises_strawberry_exception(
    ObjectIsNotAnEnumError,
    match="strawberry.enum can only be used with subclasses of Enum. ",
)
def test_raises_error_when_using_enum_with_a_not_enum_class():
    @strawberry.enum
    class AClass:
        hello = "world"


def test_can_deprecate_enum_values():
    @strawberry.enum
    class IceCreamFlavour(Enum):
        VANILLA = strawberry.enum_value("vanilla")
        STRAWBERRY = strawberry.enum_value(
            "strawberry", deprecation_reason="We ran out"
        )
        CHOCOLATE = "chocolate"

    definition = IceCreamFlavour.__strawberry_definition__

    assert definition.values[0].name == "VANILLA"
    assert definition.values[0].value == "vanilla"
    assert definition.values[0].deprecation_reason is None

    assert definition.values[1].name == "STRAWBERRY"
    assert definition.values[1].value == "strawberry"
    assert definition.values[1].deprecation_reason == "We ran out"

    assert definition.values[2].name == "CHOCOLATE"
    assert definition.values[2].value == "chocolate"
    assert definition.values[2].deprecation_reason is None


def test_can_describe_enum_values():
    @strawberry.enum
    class IceCreamFlavour(Enum):
        VANILLA = strawberry.enum_value("vanilla")
        STRAWBERRY = strawberry.enum_value(
            "strawberry",
            description="Our favourite",
        )
        CHOCOLATE = "chocolate"

    definition = IceCreamFlavour.__strawberry_definition__

    assert definition.values[0].name == "VANILLA"
    assert definition.values[0].value == "vanilla"
    assert definition.values[0].description is None

    assert definition.values[1].name == "STRAWBERRY"
    assert definition.values[1].value == "strawberry"
    assert definition.values[1].description == "Our favourite"

    assert definition.values[2].name == "CHOCOLATE"
    assert definition.values[2].value == "chocolate"
    assert definition.values[2].description is None


def test_can_use_enum_values():
    @strawberry.enum
    class TestEnum(Enum):
        A = "A"
        B = strawberry.enum_value("B")
        C = strawberry.enum_value("Coconut", deprecation_reason="We ran out")

    assert TestEnum.B.value == "B"

    assert [x.value for x in TestEnum.__members__.values()] == [
        "A",
        "B",
        "Coconut",
    ]


def test_int_enums():
    @strawberry.enum
    class TestEnum(IntEnum):
        A = 1
        B = 2
        C = 3
        D = strawberry.enum_value(4, description="D")

    assert TestEnum.A.value == 1
    assert TestEnum.B.value == 2
    assert TestEnum.C.value == 3
    assert TestEnum.D.value == 4

    assert [x.value for x in TestEnum.__members__.values()] == [1, 2, 3, 4]


def test_default_enum_implementation() -> None:
    class Foo(Enum):
        BAR = "bar"
        BAZ = "baz"

    @strawberry.type
    class Query:
        @strawberry.field
        def foo(self, foo: Foo) -> Foo:
            return foo

    schema = strawberry.Schema(Query)
    res = schema.execute_sync("{ foo(foo: BAR) }")
    assert not res.errors
    assert res.data
    assert res.data["foo"] == "BAR"


def test_default_enum_reuse() -> None:
    class Foo(Enum):
        BAR = "bar"
        BAZ = "baz"

    @strawberry.type
    class SomeType:
        foo: Foo
        bar: Foo

    definition = get_object_definition(SomeType, strict=True)
    assert definition.fields[1].type is definition.fields[1].type


def test_default_enum_with_enum_name_and_value() -> None:
    class Foo(Enum):
        FOO = "foo"
        BAR = strawberry.enum_value("bar")
        BAZ = strawberry.enum_value("baz", name="Baz")

    @strawberry.type
    class Query:
        @strawberry.field
        def foo(self, enums: list[Foo]) -> list[Foo]:
            assert enums == [Foo.FOO, Foo.BAR, Foo.BAZ]
            return enums

    schema = strawberry.Schema(Query)
    res = schema.execute_sync("{ foo(enums: [FOO, BAR, Baz]) }")
    assert not res.errors
    assert res.data
    assert res.data["foo"] == ["FOO", "BAR", "Baz"]


def test_use_enum_values() -> None:
    @strawberry.enum(graphql_name_from="value")
    class Foo(Enum):
        FOO = "foo"
        BAR = strawberry.enum_value("bar")
        BAZ = strawberry.enum_value("baz", name="Baz")

    @strawberry.type
    class Query:
        @strawberry.field
        def foo(self, enums: list[Foo]) -> list[Foo]:
            assert enums == [Foo.FOO, Foo.BAR, Foo.BAZ]
            return enums

    schema = strawberry.Schema(Query)
    res = schema.execute_sync("{ foo(enums: [foo, bar, Baz]) }")
    assert not res.errors
    assert res.data
    assert res.data["foo"] == ["foo", "bar", "Baz"]


def test_invalid_enum_value() -> None:
    @strawberry.enum(graphql_name_from="value")
    class Foo(Enum):
        FOO = 5  # Should be an string

    @strawberry.type
    class Query:
        foo: Foo

    with pytest.raises(TypeError, match=r"Expected name to be a string."):
        strawberry.Schema(Query)


def test_use_enum_values_from_config():
    @strawberry.enum
    class Flavour(Enum):
        VANILLA = "vanilla"
        MINT = strawberry.enum_value("mint", deprecation_reason="Sold out")
        COOKIE = strawberry.enum_value("cookie", name="cookieDough")

    @strawberry.enum(graphql_name_from="key")
    class Size(IntEnum):
        SMALL = 1

    class Topping(Enum):
        NUTS = "nuts"

    @strawberry.input
    class Order:
        flavour: Flavour = Flavour.MINT
        toppings: list[Topping]

    @strawberry.type
    class Query:
        @strawberry.field
        def flavours(self, order: Order, size: Size = Size.SMALL) -> list[Flavour]:
            assert order.toppings == [Topping.NUTS]
            assert size is Size.SMALL
            return [order.flavour, Flavour.VANILLA, Flavour.COOKIE]

    schema = strawberry.Schema(
        Query, config=StrawberryConfig(enum_graphql_name_from="value")
    )

    assert (
        str(schema)
        == textwrap.dedent(
            """
        enum Flavour {
          vanilla
          mint @deprecated(reason: "Sold out")
          cookieDough
        }

        input Order {
          flavour: Flavour! = mint
          toppings: [Topping!]!
        }

        type Query {
          flavours(order: Order!, size: Size! = SMALL): [Flavour!]!
        }

        enum Size {
          SMALL
        }

        enum Topping {
          nuts
        }
        """
        ).strip()
    )

    res = schema.execute_sync("{ flavours(order: { toppings: [nuts] }) }")
    assert not res.errors
    assert res.data == {"flavours": ["mint", "vanilla", "cookieDough"]}

    res = schema.execute_sync(
        "query ($order: Order!) { flavours(order: $order) }",
        variable_values={"order": {"flavour": "vanilla", "toppings": ["nuts"]}},
    )
    assert not res.errors
    assert res.data == {"flavours": ["vanilla", "vanilla", "cookieDough"]}


def test_enum_shared_between_schemas_with_different_configs():
    @strawberry.enum
    class Flavour(Enum):
        VANILLA = "vanilla"

    @strawberry.type
    class Query:
        flavour: Flavour = Flavour.VANILLA

    by_value = strawberry.Schema(
        Query, config=StrawberryConfig(enum_graphql_name_from="value")
    )
    by_key = strawberry.Schema(Query)

    for schema, name in ((by_value, "vanilla"), (by_key, "VANILLA")):
        res = schema.execute_sync("{ flavour }", root_value=Query())
        assert not res.errors
        assert res.data == {"flavour": name}


def test_annotated_enum_with_description():
    class IceCreamFlavour(Enum):
        VANILLA = "vanilla"
        STRAWBERRY = "strawberry"
        CHOCOLATE = "chocolate"

    MyIceCreamFlavour = Annotated[
        IceCreamFlavour, strawberry.enum(description="Ice cream flavours")
    ]

    @strawberry.type
    class Query:
        @strawberry.field
        def flavour(self) -> MyIceCreamFlavour:
            return IceCreamFlavour.VANILLA

    schema = strawberry.Schema(Query)
    schema_str = str(schema)
    assert '"""Ice cream flavours"""' in schema_str
    assert "enum IceCreamFlavour" in schema_str


def test_annotated_enum_with_name():
    class Flavour(Enum):
        VANILLA = "vanilla"
        STRAWBERRY = "strawberry"

    MyIceCreamFlavour = Annotated[Flavour, strawberry.enum(name="IceCreamFlavour")]

    @strawberry.type
    class Query:
        @strawberry.field
        def flavour(self) -> MyIceCreamFlavour:
            return Flavour.VANILLA

    schema = strawberry.Schema(Query)
    assert "IceCreamFlavour" in str(schema)


def test_annotated_enum_on_already_decorated():
    @strawberry.enum
    class Flavour(Enum):
        VANILLA = "vanilla"
        STRAWBERRY = "strawberry"

    MyFlavour = Annotated[Flavour, strawberry.enum(description="Flavours")]

    @strawberry.type
    class Query:
        @strawberry.field
        def flavour(self) -> MyFlavour:
            return Flavour.VANILLA

    schema = strawberry.Schema(Query)
    assert "enum Flavour" in str(schema)


def test_annotated_enum_as_resolver_parameter():
    class Color(Enum):
        RED = "red"
        GREEN = "green"
        BLUE = "blue"

    GqlColor = Annotated[Color, strawberry.enum()]

    @strawberry.type
    class Query:
        @strawberry.field
        def color_name(self, color: GqlColor) -> str:
            return color.value

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync("{ colorName(color: RED) }")
    assert result.errors is None
    assert result.data == {"colorName": "red"}


def test_annotated_enum_with_name_as_resolver_parameter():
    class Color(Enum):
        RED = "red"

    GqlColor = Annotated[Color, strawberry.enum(name="GqlColor", description="A color")]

    @strawberry.type
    class Query:
        @strawberry.field
        def color_name(self, color: GqlColor) -> str:
            return color.value

    schema = strawberry.Schema(query=Query)

    assert str(schema) == textwrap.dedent(
        '''\
        """A color"""
        enum GqlColor {
          RED
        }

        type Query {
          colorName(color: GqlColor!): String!
        }'''
    )

    result = schema.execute_sync("{ colorName(color: RED) }")

    assert not result.errors
    assert result.data == {"colorName": "red"}


def test_annotated_enum_with_name_in_annotated_resolver_parameters():
    class Color(Enum):
        RED = "red"

    GqlColor = Annotated[Color, strawberry.enum(name="GqlColor")]

    @strawberry.type
    class Query:
        @strawberry.field
        def color_name(
            self,
            color: Annotated[GqlColor, strawberry.argument(description="A color")],
        ) -> str:
            return color.value

        @strawberry.field
        def color_names(
            self,
            colors: Annotated[list[GqlColor], strawberry.argument(name="values")],
        ) -> list[str]:
            return [color.value for color in colors]

        @strawberry.field
        def optional_color_name(self, color: GqlColor | None = None) -> str | None:
            return color.value if color else None

    schema = strawberry.Schema(query=Query)

    assert str(schema) == textwrap.dedent(
        '''\
        enum GqlColor {
          RED
        }

        type Query {
          colorName(
            """A color"""
            color: GqlColor!
          ): String!
          colorNames(values: [GqlColor!]!): [String!]!
          optionalColorName(color: GqlColor = null): String
        }'''
    )

    result = schema.execute_sync(
        "{ colorName(color: RED) colorNames(values: [RED]) optionalColorName }"
    )

    assert not result.errors
    assert result.data == {
        "colorName": "red",
        "colorNames": ["red"],
        "optionalColorName": None,
    }


def test_enum_value_with_unhashable_value():
    @strawberry.enum
    class Color(Enum):
        RED = strawberry.enum_value([1, 2], description="Red")

    @strawberry.type
    class Query:
        @strawberry.field
        def color(self) -> Color:
            return Color.RED

    schema = strawberry.Schema(query=Query)

    assert Color([1, 2]) is Color.RED
    assert schema.execute_sync("{ color }").data == {"color": "RED"}
