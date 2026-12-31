"""Tests for fields inherited from parent types and re-declared on subclasses."""

import dataclasses
import textwrap
from typing import Annotated, Any

import pytest

import strawberry
from strawberry import relay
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


def test_input_types_can_override_guarded_fields():
    # permission classes and extensions don't do anything on input fields
    @strawberry.input
    class BaseInput:
        role: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.input
    class ChildInput(BaseInput):
        role: str = "member"

    assert ChildInput().role == "member"


def test_private_annotations_can_hide_guarded_fields():
    @strawberry.type
    class Business:
        name: str
        email: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.type
    class Company(Business):
        email: strawberry.Private[str]

    schema = strawberry.Schema(query=Company)
    company = Company(name="Acme", email="a@acme.example")
    result = schema.execute_sync("{ name }", root_value=company)
    assert result.data == {"name": "Acme"}

    result = schema.execute_sync("{ email }", root_value=company)
    assert result.errors
    assert "Cannot query field 'email'" in result.errors[0].message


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
            "from `Restricted`, which declare it with different permission "
            "classes or extensions"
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
        secret: str = strawberry.field(permission_classes=[IsStaff])

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `secret`"):

        @strawberry.type
        class Both(Left, Right):
            pass


def test_diamonds_can_inherit_fields_that_only_differ_in_directives():
    @strawberry.type
    class Base:
        secret: str

    @strawberry.type
    class Left(Base):
        pass

    @strawberry.type
    class Right(Base):
        secret: str = strawberry.field(directives=[Sensitive(reason="pii")])

    @strawberry.type
    class Both(Left, Right):
        pass

    @strawberry.type
    class Query:
        both: Both

    assert "secret: String!" in str(strawberry.Schema(query=Query))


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


def test_diamonds_whose_parents_both_declare_a_field_inherit_the_first_one():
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


def test_diamonds_cannot_inherit_fields_declared_in_the_same_way():
    # declarations aren't compared, so re-declaring the same options still
    # needs the field to be declared on the type
    @strawberry.interface
    class Root:
        body: str = strawberry.field(
            extensions=[PermissionExtension([HasRole("admin")])]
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


def test_plain_annotations_cannot_override_a_guarded_field_of_any_parent():
    @strawberry.interface
    class Other(Document):
        version: int

    # `Other` comes last, so its unguarded `body` is the one dataclasses keep
    with pytest.raises(
        GuardedFieldOverrideError,
        match="Field `body` on type `Contract` overrides a field inherited from "
        "`Restricted`",
    ):

        @strawberry.type
        class Contract(Restricted, Other):
            body: str


class IsAdmin(BasePermission):
    message = "Admin only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


def _query_email(company_type: type, **values: Any) -> Any:
    @strawberry.type
    class Query:
        @strawberry.field(graphql_type=company_type)
        def company(self) -> Any:
            return company_type(**values)

    schema = strawberry.Schema(query=Query, types=[company_type])

    result = schema.execute_sync("{ company { email } }")

    return result.errors[0].message if result.errors else result.data


@pytest.mark.parametrize(
    "override",
    [
        strawberry.field,
        lambda: strawberry.field(description="Work email"),
        lambda: strawberry.field(directives=[Sensitive(reason="pii")]),
        lambda: strawberry.field(extensions=[Prefix("email: ")]),
        lambda: strawberry.federation.field(shareable=True),
    ],
)
def test_overrides_keep_the_permission_classes(override: Any):
    @strawberry.type
    class Company(Account):
        email: str = override()

    assert _query_email(Company, name="Acme", email="a@acme.example") == "Staff only"


def test_overrides_in_annotated_keep_the_permission_classes():
    @strawberry.type
    class Company(Account):
        email: Annotated[str, strawberry.field(description="Work email")]

    assert _query_email(Company, name="Acme", email="a@acme.example") == "Staff only"


def test_resolver_overrides_keep_the_permission_classes():
    @strawberry.type
    class Company(Account):
        @strawberry.field(description="Work email")
        def email(self) -> str:
            return "a@acme.example"

    assert _query_email(Company, name="Acme") == "Staff only"


def test_mutation_overrides_keep_the_permission_classes():
    @strawberry.type
    class Mutation:
        @strawberry.mutation(permission_classes=[IsStaff])
        def reset(self) -> bool:
            return True

    @strawberry.type
    class AppMutation(Mutation):
        @strawberry.mutation(description="Reset everything")
        def reset(self) -> bool:
            return True

    @strawberry.type
    class Query:
        ok: bool = True

    schema = strawberry.Schema(query=Query, mutation=AppMutation)

    result = schema.execute_sync("mutation { reset }")

    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


def test_overrides_of_overrides_keep_the_permission_classes():
    @strawberry.interface
    class Organization(Account):
        email: str = strawberry.field(description="Work email")

    @strawberry.type
    class Company(Organization):
        email: str = strawberry.field(description="Billing email")

    assert _query_email(Company, name="Acme", email="a@acme.example") == "Staff only"


def test_overrides_replace_the_permission_classes_they_pass():
    @strawberry.type
    class Company(Account):
        email: str = strawberry.field(permission_classes=[IsAdmin])

    assert _query_email(Company, name="Acme", email="a@acme.example") == "Admin only"


def test_overrides_can_remove_the_permission_classes():
    @strawberry.type
    class Company(Account):
        email: str = strawberry.field(permission_classes=[])

    assert _query_email(Company, name="Acme", email="a@acme.example") == {
        "company": {"email": "a@acme.example"}
    }


def test_removing_the_extensions_keeps_the_permission_classes():
    @strawberry.type
    class Company(Account):
        email: str = strawberry.field(extensions=[])

    assert _query_email(Company, name="Acme", email="a@acme.example") == "Staff only"


@pytest.mark.parametrize(
    ("extension", "expected"),
    [
        (lambda: PermissionExtension([IsStaff()]), "Staff only"),
        (lambda: Prefix("email: "), {"company": {"email": "email: a@acme.example"}}),
    ],
)
def test_overrides_keep_the_extensions(extension: Any, expected: Any):
    @strawberry.interface
    class Base:
        email: str = strawberry.field(extensions=[extension()])

    @strawberry.type
    class Company(Base):
        email: str = strawberry.field(description="Work email")

    assert _query_email(Company, email="a@acme.example") == expected


def test_overrides_can_remove_the_extensions():
    @strawberry.interface
    class Base:
        email: str = strawberry.field(extensions=[PermissionExtension([IsStaff()])])

    @strawberry.type
    class Company(Base):
        email: str = strawberry.field(extensions=[])

    assert _query_email(Company, email="a@acme.example") == {
        "company": {"email": "a@acme.example"}
    }


def test_overrides_cannot_change_the_resolver_of_fields_with_extensions():
    @strawberry.interface
    class Base:
        email: str = strawberry.field(extensions=[PermissionExtension([IsStaff()])])

    with pytest.raises(
        GuardedFieldOverrideError,
        match=(
            "Field `email` on type `Company` changes the resolver of a field "
            "inherited from `Base` that has extensions"
        ),
    ):

        @strawberry.type
        class Company(Base):
            @strawberry.field
            def email(self) -> str:
                return "a@acme.example"

    @strawberry.type
    class Firm(Base):
        @strawberry.field(extensions=[PermissionExtension([IsAdmin()])])
        def email(self) -> str:
            return "a@acme.example"

    assert _query_email(Firm) == "Admin only"


def test_relay_connection_overrides_keep_the_permission_classes():
    @strawberry.type
    class Fruit(relay.Node):
        id: relay.NodeID[int]

    @strawberry.type
    class Base:
        @relay.connection(relay.ListConnection[Fruit], permission_classes=[IsStaff])
        def fruits(self) -> list[Fruit]:
            return [Fruit(id=1)]

    @strawberry.type
    class Guarded(Base):
        @relay.connection(relay.ListConnection[Fruit], description="Fruits")
        def fruits(self) -> list[Fruit]:
            return [Fruit(id=1)]

    @strawberry.type
    class Public(Base):
        @relay.connection(relay.ListConnection[Fruit], permission_classes=[])
        def fruits(self) -> list[Fruit]:
            return [Fruit(id=1)]

    @strawberry.type
    class Query:
        @strawberry.field
        def guarded(self) -> Guarded:
            return Guarded()

        @strawberry.field
        def public(self) -> Public:
            return Public()

    schema = strawberry.Schema(query=Query)

    guarded = schema.execute_sync("{ guarded { fruits { edges { node { id } } } } }")
    public = schema.execute_sync("{ public { fruits { edges { node { id } } } } }")

    assert guarded.errors is not None
    assert guarded.errors[0].message == "Staff only"
    assert not public.errors
    assert public.data == {
        "public": {"fruits": {"edges": [{"node": {"id": "RnJ1aXQ6MQ=="}}]}}
    }


@strawberry.interface
class AdminDocument(Document):
    body: str = strawberry.field(permission_classes=[IsAdmin])


@strawberry.interface
class StaffDocument(Document):
    body: str = strawberry.field(permission_classes=[IsStaff])


def test_parents_with_different_permission_classes_conflict():
    with pytest.raises(
        ConflictingInheritedFieldsError,
        match=(
            "Field `body` on type `Both` is inherited from `AdminDocument` and "
            "from `StaffDocument`"
        ),
    ):

        @strawberry.type
        class Both(AdminDocument, StaffDocument):
            pass


def test_overrides_cannot_inherit_from_parents_that_conflict():
    with pytest.raises(ConflictingInheritedFieldsError, match="Field `body`"):

        @strawberry.type
        class Both(AdminDocument, StaffDocument):
            body: str = strawberry.field(description="Body")


def test_overrides_passing_the_permission_classes_settle_conflicts():
    @strawberry.type
    class Both(AdminDocument, StaffDocument):
        body: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.type
    class Query:
        @strawberry.field
        def both(self) -> Both:
            return Both(title="t", body="b")

    result = strawberry.Schema(query=Query).execute_sync("{ both { body } }")

    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


@strawberry.interface
class PublicProfile:
    email: str


@pytest.mark.parametrize("bases", [(PublicProfile, Account), (Account, PublicProfile)])
def test_unrelated_parents_with_different_guards_conflict(bases: tuple[type, ...]):
    with pytest.raises(ConflictingInheritedFieldsError, match="Field `email`"):
        strawberry.type(type("Company", bases, {}))


def test_diamonds_can_inherit_the_same_permission_classes():
    @strawberry.interface
    class Root:
        body: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.interface
    class Left(Root):
        version: int

    @strawberry.interface
    class Right(Root):
        body: str = strawberry.field(permission_classes=[IsStaff])

    @strawberry.type
    class Both(Left, Right):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def both(self) -> Both:
            return Both(body="b", version=1)

    result = strawberry.Schema(query=Query).execute_sync("{ both { body } }")

    assert result.errors is not None
    assert result.errors[0].message == "Staff only"


def test_inherited_fields_re_declared_as_private_are_hidden():
    @strawberry.type
    class FullAccount:
        name: str
        api_key: str

        @strawberry.field
        def masked_key(self) -> str:
            return "***"

    @strawberry.type
    class PublicAccount(FullAccount):
        api_key: strawberry.Private[str]
        masked_key: strawberry.Private[str]

    @strawberry.type
    class DerivedAccount(PublicAccount):
        pass

    @strawberry.type
    class Query:
        account: PublicAccount
        derived: DerivedAccount

    schema = strawberry.Schema(query=Query)

    expected = """
    type DerivedAccount {
      name: String!
    }

    type PublicAccount {
      name: String!
    }

    type Query {
      account: PublicAccount!
      derived: DerivedAccount!
    }
    """

    assert str(schema) == textwrap.dedent(expected).strip()

    result = schema.execute_sync("{ account { apiKey } }")

    assert result.errors is not None
    assert "Cannot query field 'apiKey'" in result.errors[0].message


def test_inherited_input_fields_re_declared_as_private_are_hidden():
    @strawberry.input
    class AccountInput:
        name: str
        is_admin: bool = False

    @strawberry.input
    class SignupInput(AccountInput):
        is_admin: strawberry.Private[bool] = False

    @strawberry.type
    class Query:
        @strawberry.field
        def signup(self, input: SignupInput) -> bool:
            return input.is_admin

    schema = strawberry.Schema(query=Query)

    expected = """
    type Query {
      signup(input: SignupInput!): Boolean!
    }

    input SignupInput {
      name: String!
    }
    """

    assert str(schema) == textwrap.dedent(expected).strip()

    result = schema.execute_sync('{ signup(input: { name: "eve", isAdmin: true }) }')

    assert result.errors is not None
    assert "isAdmin" in result.errors[0].message


def test_interface_fields_cannot_be_hidden_with_private():
    @strawberry.interface
    class Node:
        id: str
        secret: str

    @strawberry.type
    class Impl(Node):
        secret: strawberry.Private[str]

    @strawberry.type
    class Query:
        node: Impl

    with pytest.raises(
        ValueError, match=r"Interface field Node\.secret expected but Impl"
    ):
        strawberry.Schema(query=Query)


def test_a_diamond_uses_the_nearest_private_or_public_declaration():
    @strawberry.type
    class Base:
        name: strawberry.Private[str]
        secret: str

    @strawberry.type
    class Unchanged(Base):
        pass

    @strawberry.type
    class Override(Base):
        name: str
        secret: strawberry.Private[str]

    @strawberry.type
    class Leaf(Unchanged, Override):
        pass

    schema = strawberry.Schema(query=Leaf)
    root = Leaf(name="Ada", secret="value")
    assert schema.execute_sync("{ name }", root_value=root).data == {"name": "Ada"}

    result = schema.execute_sync("{ secret }", root_value=root)
    assert result.errors
    assert "Cannot query field 'secret'" in result.errors[0].message


def test_diamond_preserves_public_input_defaults_when_another_field_is_hidden():
    @strawberry.input
    class Base:
        name: str = "Base"
        secret: str = "internal"

    @strawberry.input
    class Left(Base):
        pass

    @strawberry.input
    class Right(Base):
        name: str = "Right"
        secret: "strawberry.Private[str]" = "hidden"

    @strawberry.input
    class Both(Left, Right):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def name(self, data: Both) -> str:
            return data.name

    schema = strawberry.Schema(query=Query)
    assert 'name: String! = "Base"' in str(schema)
    assert "secret" not in str(schema)
    result = schema.execute_sync("{ name(data: {}) }")
    assert not result.errors
    assert result.data == {"name": Both().name}


def test_inherited_input_default_can_be_replaced_by_a_dataclass_factory():
    @strawberry.input
    class Base:
        token: str = "base"

    @strawberry.input
    class Child(Base):
        token: str = dataclasses.field(default_factory=lambda: "child")

    @strawberry.type
    class Query:
        @strawberry.field
        def token(self, data: Child) -> str:
            return data.token

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync("{ token(data: {}) }")
    assert not result.errors
    assert result.data == {"token": "child"}
