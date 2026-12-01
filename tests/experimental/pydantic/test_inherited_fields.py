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
