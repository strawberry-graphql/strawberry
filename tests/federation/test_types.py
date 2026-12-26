from enum import Enum, IntEnum
from typing import Annotated

import strawberry
from strawberry.federation.schema_directives import External
from strawberry.schema.config import StrawberryConfig
from strawberry.types import get_object_definition


def test_type():
    @strawberry.federation.type(keys=["id"])
    class Location:
        id: strawberry.ID

    assert Location(id=strawberry.ID("1")).id == "1"


def test_type_and_override():
    @strawberry.federation.type(keys=["id"])
    class Location:
        id: strawberry.ID
        address: str = strawberry.federation.field(override="start")

    location = Location(id=strawberry.ID("1"), address="ABC")

    assert location.id == "1"
    assert location.address == "ABC"


def test_type_and_override_with_resolver():
    @strawberry.federation.type(keys=["id"])
    class Location:
        id: strawberry.ID
        address: str = strawberry.federation.field(
            override="start", resolver=lambda: "ABC"
        )

    location = Location(id=strawberry.ID("1"))

    assert location.id == "1"


def test_annotated_federation_field():
    @strawberry.federation.type
    class Product:
        sku: Annotated[
            str,
            strawberry.federation.field(external=True, default="default-sku"),
        ]

    field = get_object_definition(Product).fields[0]

    assert Product().sku == "default-sku"
    assert any(isinstance(directive, External) for directive in field.directives)


def test_enum_graphql_name_from():
    @strawberry.federation.enum(tags=["public"])
    class Flavour(Enum):
        VANILLA = "vanilla"

    @strawberry.federation.enum(graphql_name_from="key")
    class Size(IntEnum):
        SMALL = 1

    @strawberry.federation.type
    class Query:
        flavour: Flavour
        size: Size

    schema = strawberry.federation.Schema(
        Query, config=StrawberryConfig(enum_graphql_name_from="value")
    )

    assert 'enum Flavour @tag(name: "public") {\n  vanilla\n}' in schema.as_str()
    assert "enum Size {\n  SMALL\n}" in schema.as_str()
