"""Tests for fields inherited from parent types and re-declared on subclasses."""

import textwrap
from typing import Any

import pytest

import strawberry
from strawberry.exceptions import (
    ConflictingInheritedFieldsError,
    GuardedFieldOverrideError,
)
from strawberry.extensions import FieldExtension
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


@strawberry.interface
class Document:
    title: str
    body: str

    @strawberry.field
    def summary(self) -> str:
        return self.body[:10]


@strawberry.interface
class Versioned(Document):
    version: int


@strawberry.interface
class Restricted(Document):
    body: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.field(permission_classes=[IsStaff])
    def summary(self) -> str:
        return self.body[:10]


def test_diamonds_inherit_the_first_declaration_in_the_mro():
    @strawberry.type
    class Payslip(Restricted, Versioned):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def payslip(self) -> Payslip:
            return Payslip(title="payslip", body="net pay 1234", version=1)

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ payslip { body } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


def test_diamonds_cannot_inherit_conflicting_fields():
    with pytest.raises(
        ConflictingInheritedFieldsError,
        match=(
            "Field `body` on type `Contract` is inherited from `Document` and "
            "from `Restricted` with different permission classes, extensions, "
            "directives or resolvers"
        ),
    ):

        @strawberry.type
        class Contract(Versioned, Restricted):
            pass


def test_diamonds_cannot_inherit_conflicting_resolvers():
    @strawberry.interface
    class Summarized(Document):
        version: int

    @strawberry.interface
    class RestrictedSummary(Document):
        @strawberry.field(permission_classes=[IsStaff])
        def summary(self) -> str:
            return ""

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `summary`"):

        @strawberry.type
        class Contract(Summarized, RestrictedSummary):
            pass


def test_diamonds_with_an_undecorated_parent_cannot_inherit_conflicting_fields():
    class PlainVersioned(Document):
        pass

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `body`"):

        @strawberry.type
        class Contract(PlainVersioned, Restricted):
            pass


def test_diamonds_cannot_inherit_conflicting_fields_of_object_types():
    @strawberry.type
    class Base:
        secret: str

    @strawberry.type
    class Left(Base):
        pass

    @strawberry.type
    class Right(Base):
        secret: str = strawberry.field(directives=[Sensitive(reason="pii")])

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `secret`"):

        @strawberry.type
        class Both(Left, Right):
            pass


def test_diamonds_can_declare_the_conflicting_field():
    @strawberry.type
    class Contract(Versioned, Restricted):
        body: str = strawberry.field(permission_classes=[IsStaff])

        @strawberry.field(permission_classes=[IsStaff])
        def summary(self) -> str:
            return self.body[:10]

    @strawberry.type
    class Query:
        @strawberry.field
        def contract(self) -> Contract:
            return Contract(title="contract", body="penalty clause", version=1)

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ contract { body } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


def test_diamonds_can_inherit_fields_with_the_same_guards():
    @strawberry.interface
    class Left(Document):
        body: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.interface
    class Right(Document):
        body: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.type
    class Both(Left, Right):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def both(self) -> Both:
            return Both(title="t", body="b")

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ both { body } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


class HasRole(BasePermission):
    message = "Missing role"

    def __init__(self, role: str) -> None:
        self.role = role

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return self.role == "viewer"


def test_diamonds_cannot_inherit_fields_with_permissions_set_up_differently():
    @strawberry.interface
    class Root:
        body: str = strawberry.field(
            extensions=[PermissionExtension([HasRole("viewer")])]
        )

    @strawberry.interface
    class Left(Root):
        pass

    @strawberry.interface
    class Right(Root):
        body: str = strawberry.field(
            extensions=[PermissionExtension([HasRole("admin")])]
        )

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `body` on type"):

        @strawberry.type
        class Both(Left, Right):
            pass


def test_diamonds_can_inherit_fields_with_permissions_set_up_in_the_same_way():
    extension = PermissionExtension([HasRole("admin")])

    @strawberry.interface
    class Root:
        body: str = strawberry.field(extensions=[extension])

    @strawberry.interface
    class Left(Root):
        pass

    @strawberry.interface
    class Right(Root):
        body: str = strawberry.field(
            extensions=[PermissionExtension([HasRole("admin")])]
        )

    # what an extension caches, like a schema using it does, isn't how it's set up
    assert extension.supports_sync

    @strawberry.type
    class Both(Left, Right):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def both(self) -> Both:
            return Both(body="b")

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ both { body } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Missing role"


class Prefix(FieldExtension):
    def __init__(self, prefix: str) -> None:
        self.prefix = prefix

    def resolve(
        self, next_: Any, source: Any, info: strawberry.Info, **kwargs: Any
    ) -> Any:
        return self.prefix + str(next_(source, info, **kwargs))


def test_diamonds_cannot_inherit_fields_with_extensions_set_up_differently():
    @strawberry.interface
    class Root:
        title: str = strawberry.field(extensions=[Prefix("a")])

    @strawberry.interface
    class Left(Root):
        pass

    @strawberry.interface
    class Right(Root):
        title: str = strawberry.field(extensions=[Prefix("b")])

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `title` on type"):

        @strawberry.type
        class Both(Left, Right):
            pass


class Upper(FieldExtension):
    def resolve(
        self, next_: Any, source: Any, info: strawberry.Info, **kwargs: Any
    ) -> Any:
        return str(next_(source, info, **kwargs)).upper()


class Lower(FieldExtension):
    def resolve(
        self, next_: Any, source: Any, info: strawberry.Info, **kwargs: Any
    ) -> Any:
        return str(next_(source, info, **kwargs)).lower()


def test_diamonds_can_inherit_fields_with_extensions_of_the_same_class():
    @strawberry.interface
    class Root:
        title: str = strawberry.field(extensions=[Upper()])

    @strawberry.interface
    class Left(Root):
        pass

    @strawberry.interface
    class Right(Root):
        title: str = strawberry.field(extensions=[Upper()])

    @strawberry.type
    class Both(Left, Right):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def both(self) -> Both:
            return Both(title="t")

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ both { title } }")

    assert not result.errors
    assert result.data == {"both": {"title": "T"}}


def test_diamonds_cannot_inherit_fields_with_extensions_of_different_classes():
    @strawberry.interface
    class Root:
        title: str = strawberry.field(extensions=[Upper()])

    @strawberry.interface
    class Left(Root):
        pass

    @strawberry.interface
    class Right(Root):
        title: str = strawberry.field(extensions=[Lower()])

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `title` on type"):

        @strawberry.type
        class Both(Left, Right):
            pass
