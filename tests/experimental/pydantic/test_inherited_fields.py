"""Tests for fields that pydantic types inherit from other types."""

from typing import Any

import pytest
from pydantic import BaseModel

import strawberry
from strawberry.exceptions import GuardedFieldOverrideError
from strawberry.permission import BasePermission


class IsStaff(BasePermission):
    message = "Staff only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


def test_auto_fields_cannot_override_guarded_fields():
    class UserModel(BaseModel):
        name: str
        email: str

    class AdminModel(UserModel):
        role: str

    @strawberry.experimental.pydantic.type(model=UserModel)
    class User:
        name: strawberry.auto
        email: strawberry.auto = strawberry.field(permission_classes=[IsStaff])

    with pytest.raises(GuardedFieldOverrideError, match="Field `email` on type"):

        @strawberry.experimental.pydantic.type(model=AdminModel)
        class Admin(User):
            email: strawberry.auto
            role: strawberry.auto


def test_overrides_keep_the_permission_classes():
    class UserModel(BaseModel):
        email: str

    class AdminModel(UserModel):
        role: str

    @strawberry.experimental.pydantic.type(model=UserModel)
    class User:
        email: strawberry.auto = strawberry.field(permission_classes=[IsStaff])

    @strawberry.experimental.pydantic.type(model=AdminModel)
    class Admin(User):
        email: strawberry.auto = strawberry.field(description="Work email")
        role: strawberry.auto

    @strawberry.type
    class Query:
        @strawberry.field
        def admin(self) -> Admin:
            return Admin(email="a@acme.example", role="admin")

    result = strawberry.Schema(query=Query).execute_sync("{ admin { email } }")

    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


def test_inherited_fields_re_declared_as_private_are_hidden():
    class UserModel(BaseModel):
        name: str
        password_hash: str

    @strawberry.experimental.pydantic.type(model=UserModel)
    class User:
        name: strawberry.auto
        password_hash: strawberry.auto

    @strawberry.experimental.pydantic.type(model=UserModel)
    class PublicUser(User):
        name: strawberry.auto
        password_hash: strawberry.Private[str]

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> PublicUser:
            return PublicUser.from_pydantic(
                UserModel(name="Ada", password_hash="secret")
            )

    schema = strawberry.Schema(query=Query)

    assert "passwordHash" not in str(schema)

    result = schema.execute_sync("{ user { name } }")

    assert not result.errors
    assert result.data == {"user": {"name": "Ada"}}
