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


class UserModel(BaseModel):
    id: int
    name: str
    password_hash: str


class AdminModel(UserModel):
    role: str


def test_all_fields_excludes_private_fields_of_a_pydantic_parent():
    @strawberry.experimental.pydantic.interface(model=UserModel, all_fields=True)
    class User:
        password_hash: strawberry.Private[str]

    @strawberry.experimental.pydantic.type(model=AdminModel, all_fields=True)
    class Admin(User):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def admin(self) -> Admin:
            return Admin.from_pydantic(
                AdminModel(id=1, name="ada", password_hash="secret", role="root")
            )

    schema = strawberry.Schema(query=Query, types=[Admin])

    assert "passwordHash" not in str(schema)

    result = schema.execute_sync("{ admin { name role } }")

    assert not result.errors
    assert result.data == {"admin": {"name": "ada", "role": "root"}}

    # the attribute is still filled in from the model
    admin = Admin.from_pydantic(
        AdminModel(id=1, name="ada", password_hash="secret", role="root")
    )
    assert admin.password_hash == "secret"


def test_all_fields_excludes_private_fields_of_a_strawberry_parent():
    @strawberry.interface
    class Account:
        id: int
        password_hash: strawberry.Private[str]

    @strawberry.experimental.pydantic.type(model=UserModel, all_fields=True)
    class User(Account):
        pass

    @strawberry.type
    class Query:
        user: User

    schema = strawberry.Schema(query=Query)

    assert "passwordHash" not in str(schema)


def test_all_fields_excludes_string_annotated_private_fields():
    # as written with `from __future__ import annotations`
    @strawberry.interface
    class Account:
        id: int
        password_hash: "strawberry.Private[str]"

    @strawberry.experimental.pydantic.type(model=UserModel, all_fields=True)
    class User(Account):
        pass

    @strawberry.experimental.pydantic.type(model=AdminModel, all_fields=True)
    class Admin:
        password_hash: "strawberry.Private[str]"

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> User:
            return User(id=1, name="ada", password_hash="secret")

        admin: Admin

    schema = strawberry.Schema(query=Query)

    assert "passwordHash" not in str(schema)
    assert schema.execute_sync("{ user { name } }").data == {"user": {"name": "ada"}}


def test_all_fields_excludes_private_fields_of_a_pydantic_input_parent():
    class ProfileModel(BaseModel):
        name: str
        is_admin: bool = False

    class SignupModel(ProfileModel):
        invite: str

    @strawberry.experimental.pydantic.input(model=ProfileModel, all_fields=True)
    class ProfileInput:
        is_admin: strawberry.Private[bool] = False

    @strawberry.experimental.pydantic.input(model=SignupModel, all_fields=True)
    class SignupInput(ProfileInput):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def signup(self, input: SignupInput) -> bool:
            return input.to_pydantic().is_admin

    schema = strawberry.Schema(query=Query)

    assert "isAdmin" not in str(schema)

    result = schema.execute_sync(
        '{ signup(input: { name: "eve", invite: "x", isAdmin: true }) }'
    )

    assert result.errors is not None
    assert "isAdmin" in result.errors[0].message


def test_all_fields_subclasses_can_expose_a_private_field_again():
    @strawberry.experimental.pydantic.interface(model=UserModel, all_fields=True)
    class User:
        password_hash: strawberry.Private[str]

    @strawberry.experimental.pydantic.type(model=AdminModel, all_fields=True)
    class Admin(User):
        password_hash: strawberry.auto

    @strawberry.type
    class Query:
        admin: Admin

    schema = strawberry.Schema(query=Query, types=[Admin])

    assert "passwordHash: String!" in str(schema)


def test_all_fields_uses_the_nearest_declaration_in_a_diamond():
    @strawberry.type
    class Base:
        name: strawberry.Private[str]
        password_hash: str

    @strawberry.type
    class Unchanged(Base):
        pass

    @strawberry.type
    class Override(Base):
        name: str
        password_hash: strawberry.Private[str]

    @strawberry.experimental.pydantic.type(model=UserModel, all_fields=True)
    class Leaf(Unchanged, Override):
        pass

    schema = strawberry.Schema(query=Leaf)
    root = Leaf(id=1, name="Ada", password_hash="value")
    assert schema.execute_sync("{ name }", root_value=root).data == {"name": "Ada"}

    result = schema.execute_sync("{ passwordHash }", root_value=root)
    assert result.errors
    assert "Cannot query field 'passwordHash'" in result.errors[0].message
