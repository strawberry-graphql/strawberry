"""Inherited fields re-declared in modules with postponed annotations."""

from __future__ import annotations

import textwrap
from typing import Any

import pytest

import strawberry
from strawberry.exceptions import GuardedFieldOverrideError
from strawberry.permission import BasePermission
from strawberry.types.base import get_object_definition
from tests.schema.inherited_account import BaseAccount


class IsStaff(BasePermission):
    message = "Staff only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


HiddenStr = strawberry.Private[str]


@strawberry.type
class Account:
    name: str
    api_key: str
    email: str = strawberry.field(permission_classes=[IsStaff])
    phone: str = strawberry.field(permission_classes=[IsStaff])


@strawberry.type
class PublicAccount(Account):
    api_key: strawberry.Private[str]
    email: strawberry.Private[str]
    phone: HiddenStr


@strawberry.type
class DerivedAccount(PublicAccount):
    nickname: str


@strawberry.input
class AccountInput:
    name: str
    is_admin: bool = strawberry.field(default=False, description="Staff only")
    role: str = strawberry.field(default="user", permission_classes=[IsStaff])


@strawberry.input
class SignupInput(AccountInput):
    is_admin: strawberry.Private[bool] = False
    role: strawberry.Private[str] = "user"


@strawberry.type
class Query:
    account: PublicAccount
    derived: DerivedAccount

    @strawberry.field
    def signup(self, input: SignupInput) -> bool:
        return input.is_admin


def test_inherited_fields_re_declared_as_private_are_hidden():
    fields = get_object_definition(PublicAccount, strict=True).fields

    assert [field.python_name for field in fields] == ["name"]

    schema = strawberry.Schema(query=Query)

    expected = """
    type DerivedAccount {
      name: String!
      nickname: String!
    }

    type PublicAccount {
      name: String!
    }

    type Query {
      account: PublicAccount!
      derived: DerivedAccount!
      signup(input: SignupInput!): Boolean!
    }

    input SignupInput {
      name: String!
    }
    """

    assert str(schema) == textwrap.dedent(expected).strip()


def test_inherited_aliases_use_the_declaring_module():
    @strawberry.type
    class Hidden(BaseAccount):
        secret: HiddenStr

    @strawberry.type
    class Leaf(Hidden): ...

    schema = strawberry.Schema(query=Leaf)
    root = Leaf(name="Ada", secret="example")
    result = schema.execute_sync("{ name }", root_value=root)
    assert not result.errors
    assert result.data == {"name": "Ada"}

    result = schema.execute_sync("{ secret }", root_value=root)
    assert result.data is None
    assert result.errors
    assert "Cannot query field 'secret' on type 'Leaf'" in result.errors[0].message


@pytest.mark.raises_strawberry_exception(
    GuardedFieldOverrideError, match="Field `email` on type"
)
def test_plain_annotations_cannot_override_guarded_fields():
    @strawberry.type
    class Company(Account):
        name: str
        email: str


@strawberry.type
class Company(Account):
    name: DefinedLater  # type: ignore[assignment]
    api_key: strawberry.Private[str]


@strawberry.type
class DefinedLater:
    value: str


def test_annotations_that_cannot_be_evaluated_yet_can_override_fields():
    schema = strawberry.Schema(query=Company)
    root = Company(
        name=DefinedLater(value="Ada"), api_key="private", email="", phone=""
    )
    result = schema.execute_sync("{ name { value } }", root_value=root)
    assert not result.errors
    assert result.data == {"name": {"value": "Ada"}}

    result = schema.execute_sync("{ apiKey }", root_value=root)
    assert result.errors
    assert "Cannot query field 'apiKey'" in result.errors[0].message
