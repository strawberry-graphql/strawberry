"""Tests for fields that pydantic types inherit from their parents."""

from typing import Annotated, Any

import pydantic
import pytest

import strawberry
from strawberry.exceptions import (
    ConflictingInheritedFieldsError,
    GuardedFieldOverrideError,
)
from strawberry.permission import BasePermission


class IsStaff(BasePermission):
    message = "Staff only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


@strawberry.pydantic.type
class Account(pydantic.BaseModel):
    email: Annotated[str, strawberry.field(permission_classes=[IsStaff])] = "a@b.c"


def _query(type_: type, field: str) -> Any:
    @strawberry.type
    class Query:
        @strawberry.field(graphql_type=type_)
        def value(self) -> Any:
            return type_()

    result = strawberry.Schema(query=Query).execute_sync(f"{{ value {{ {field} }} }}")

    return result.errors[0].message if result.errors else result.data


def test_plain_annotations_cannot_override_guarded_fields():
    with pytest.raises(
        GuardedFieldOverrideError,
        match=(
            "Field `email` on type `Company` overrides a field inherited from "
            "`Account` that has permission classes or extensions"
        ),
    ):

        @strawberry.pydantic.type
        class Company(Account):
            email: str = "a@b.c"


def test_overrides_keep_the_permission_classes():
    @strawberry.pydantic.type
    class Organization(Account):
        email: Annotated[str, strawberry.field(description="Work email")] = "a@b.c"

    @strawberry.pydantic.type
    class Company(Organization):
        name: str = "Acme"

    assert _query(Organization, "email") == "Staff only"
    assert _query(Company, "email") == "Staff only"


def test_overrides_can_remove_the_permission_classes():
    @strawberry.pydantic.type
    class Company(Account):
        email: Annotated[str, strawberry.field(permission_classes=[])] = "a@b.c"

    assert _query(Company, "email") == {"value": {"email": "a@b.c"}}


def test_resolver_overrides_keep_the_permission_classes():
    @strawberry.pydantic.type
    class Base(pydantic.BaseModel):
        @strawberry.pydantic.field(permission_classes=[IsStaff])
        def label(self) -> str:
            return "base"

    @strawberry.pydantic.type
    class Child(Base):
        @strawberry.pydantic.field(description="Label")
        def label(self) -> str:
            return "child"

    assert _query(Child, "label") == "Staff only"


def test_unrelated_parents_with_different_guards_conflict():
    @strawberry.pydantic.type
    class PublicProfile(pydantic.BaseModel):
        email: str = "a@b.c"

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `email`"):

        @strawberry.pydantic.type
        class Company(PublicProfile, Account):
            pass


def test_input_types_can_override_guarded_fields():
    @strawberry.pydantic.input
    class BaseInput(pydantic.BaseModel):
        role: Annotated[str, strawberry.field(permission_classes=[IsStaff])] = "a"

    @strawberry.pydantic.input
    class ChildInput(BaseInput):
        role: str = "member"

    assert ChildInput().role == "member"


class UndecoratedAccount(pydantic.BaseModel):
    email: Annotated[str, strawberry.field(permission_classes=[IsStaff])] = "a@b.c"


class UndecoratedCompany(UndecoratedAccount):
    email: str = "a@b.c"


@pytest.mark.parametrize("base", [UndecoratedAccount, UndecoratedCompany])
def test_plain_annotations_cannot_override_guarded_fields_of_models(base: type):
    with pytest.raises(GuardedFieldOverrideError, match="Field `email` on type"):

        @strawberry.pydantic.type
        class Company(base):  # type: ignore[misc,valid-type]
            email: str = "a@b.c"


def test_overrides_keep_the_permission_classes_of_models():
    @strawberry.pydantic.type
    class Company(UndecoratedAccount):
        email: Annotated[str, strawberry.field(description="Work email")] = "a@b.c"

    assert _query(Company, "email") == "Staff only"
