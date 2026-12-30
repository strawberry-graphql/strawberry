import enum
from typing import Annotated

import strawberry


@strawberry.type
class LaziestType:
    something: bool


@strawberry.enum
class LazyStatus(enum.Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"


@strawberry.input
class LazyFilter:
    name: str | None = None
    status: (
        Annotated["LazyStatus", strawberry.lazy("tests.codegen.lazy_type")] | None
    ) = None
    any_of: (
        list[Annotated["LazyFilter", strawberry.lazy("tests.codegen.lazy_type")]] | None
    ) = None
