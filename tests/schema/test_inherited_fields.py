"""Tests for fields inherited from parent types and re-declared on subclasses."""

import textwrap
from typing import Any

import pytest

import strawberry
from strawberry.exceptions import GuardedFieldOverrideError
from strawberry.permission import BasePermission, PermissionExtension
from strawberry.schema_directive import Location


class IsStaff(BasePermission):
    message = "Staff only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


@strawberry.schema_directive(locations=[Location.FIELD_DEFINITION])
class Sensitive:
    reason: str


@strawberry.interface
class Account:
    name: str
    email: str = strawberry.field(permission_classes=[IsStaff])


def test_inherited_guarded_fields_keep_their_permissions():
    @strawberry.type
    class Person(Account):
        nickname: str

    @strawberry.type
    class Query:
        @strawberry.field
        def person(self) -> Person:
            return Person(name="Ada", email="ada@example.com", nickname="ada")

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ person { email } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


def test_plain_annotations_cannot_override_guarded_fields():
    with pytest.raises(
        GuardedFieldOverrideError,
        match=(
            "Field `email` on type `Company` overrides a field inherited from "
            "`Account` that has permission classes or extensions, which a plain "
            "annotation would drop"
        ),
    ):

        @strawberry.type
        class Company(Account):
            name: str
            email: str
            vat_number: str


def test_plain_annotations_with_a_default_cannot_override_guarded_fields():
    with pytest.raises(GuardedFieldOverrideError, match="Field `email` on type"):

        @strawberry.type
        class Company(Account):
            email: str = ""


def test_plain_annotations_cannot_override_fields_with_extensions():
    @strawberry.type
    class Base:
        secrets: list[str] | None = strawberry.field(
            extensions=[PermissionExtension([IsStaff()], fail_silently=True)]
        )

    with pytest.raises(GuardedFieldOverrideError, match="Field `secrets` on type"):

        @strawberry.type
        class Child(Base):
            secrets: list[str] | None = None


def test_plain_annotations_can_override_fields_with_directives():
    @strawberry.type
    class Base:
        ssn: str = strawberry.field(directives=[Sensitive(reason="pii")])

    @strawberry.type
    class Child(Base):
        ssn: str

    # like any other field re-declared with a plain annotation
    [field] = Child.__strawberry_definition__.fields

    assert field.directives == []


def test_plain_annotations_can_override_federation_fields():
    @strawberry.federation.interface
    class Product:
        upc: str = strawberry.federation.field(shareable=True)
        name: str = strawberry.federation.field(tags=["internal"])

    @strawberry.federation.type
    class Book(Product):
        upc: str
        name: str = "book"

    assert [field.python_name for field in Book.__strawberry_definition__.fields] == [
        "upc",
        "name",
    ]


def test_plain_annotations_cannot_override_guarded_resolvers():
    @strawberry.type
    class Base:
        @strawberry.field(permission_classes=[IsStaff])
        def email(self) -> str:
            return "ada@example.com"

    with pytest.raises(GuardedFieldOverrideError, match="Field `email` on type"):

        @strawberry.type
        class Child(Base):
            email: str


def test_plain_annotations_cannot_override_guarded_fields_of_input_types():
    @strawberry.input
    class BaseInput:
        role: str = strawberry.field(permission_classes=[IsStaff])

    with pytest.raises(GuardedFieldOverrideError, match="Field `role` on type"):

        @strawberry.input
        class ChildInput(BaseInput):
            role: str = "member"


def test_strawberry_field_can_override_guarded_fields():
    class IsOwner(BasePermission):
        message = "Owner only"

        def has_permission(
            self, source: Any, info: strawberry.Info, **kwargs: Any
        ) -> bool:
            return False

    @strawberry.type
    class Company(Account):
        email: str = strawberry.field(permission_classes=[IsOwner])
        public_email: str = strawberry.field()

    @strawberry.type
    class Query:
        @strawberry.field
        def company(self) -> Company:
            return Company(
                name="Acme",
                email="billing@acme.example",
                public_email="info@acme.example",
            )

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ company { email } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Owner only"


def test_plain_annotations_can_override_unguarded_fields():
    @strawberry.interface
    class Error:
        message: str

    @strawberry.interface
    class FieldError(Error):
        message: str
        field: str

    @strawberry.type
    class PasswordTooShort(FieldError):
        message: str
        field: str
        min_length: int

    @strawberry.type
    class Query:
        error: PasswordTooShort

    schema = strawberry.Schema(query=Query)

    expected = """
    interface Error {
      message: String!
    }

    interface FieldError implements Error {
      message: String!
      field: String!
    }

    type PasswordTooShort implements FieldError & Error {
      message: String!
      field: String!
      minLength: Int!
    }

    type Query {
      error: PasswordTooShort!
    }
    """

    assert str(schema) == textwrap.dedent(expected).strip()
