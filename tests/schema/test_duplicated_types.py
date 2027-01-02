import textwrap
import uuid
from collections.abc import Callable
from enum import Enum
from typing import Annotated, Any, Generic, TypeVar

import pytest

import strawberry
from strawberry.exceptions import DuplicatedTypeName
from strawberry.extensions import FieldExtension
from strawberry.permission import BasePermission, PermissionExtension
from strawberry.scalars import JSON
from strawberry.schema.config import StrawberryConfig
from strawberry.schema_directive import Location


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type (.*) is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_input_types():
    @strawberry.input(name="DuplicatedInput")
    class A:
        a: int

    @strawberry.input(name="DuplicatedInput")
    class B:
        b: int

    @strawberry.type
    class Query:
        field: int

    strawberry.Schema(query=Query, types=[A, B])


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type (.*) is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_types():
    @strawberry.type(name="DuplicatedType")
    class A:
        a: int

    @strawberry.type(name="DuplicatedType")
    class B:
        b: int

    @strawberry.type
    class Query:
        field: int

    strawberry.Schema(query=Query, types=[A, B])


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type (.*) is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_interfaces():
    @strawberry.interface(name="DuplicatedType")
    class A:
        a: int

    @strawberry.interface(name="DuplicatedType")
    class B:
        b: int

    @strawberry.type
    class Query:
        pass

    strawberry.Schema(query=Query, types=[A, B])


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type (.*) is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_enums():
    @strawberry.enum(name="DuplicatedType")
    class A(Enum):
        A = 1

    @strawberry.enum(name="DuplicatedType")
    class B(Enum):
        B = 1

    @strawberry.type
    class Query:
        field: int

    strawberry.Schema(query=Query, types=[A, B])


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type (.*) is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_names_across_different_types():
    @strawberry.interface(name="DuplicatedType")
    class A:
        a: int

    @strawberry.type(name="DuplicatedType")
    class B:
        b: int

    @strawberry.type
    class Query:
        field: int

    strawberry.Schema(query=Query, types=[A, B])


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type (.*) is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_types_between_schema_and_extra_types():
    @strawberry.type(name="DuplicatedType")
    class A:
        a: int

    @strawberry.type(name="DuplicatedType")
    class B:
        b: int

    @strawberry.type
    class Query:
        field: A

    strawberry.Schema(query=Query, types=[B])


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type Error is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_types_in_unions_with_the_same_name():
    @strawberry.type
    class Ok:
        ok: bool

    @strawberry.type(name="Error")
    class A:
        a: int

    @strawberry.type(name="Error")
    class B:
        b: int

    @strawberry.type
    class Query:
        # both unions are named OkError
        a: Ok | A
        b: Ok | B

    strawberry.Schema(query=Query)


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match=r"Type AB is defined multiple times in the schema",
)
def test_schema_has_no_duplicated_union_names():
    @strawberry.type
    class A:
        a: int

    @strawberry.type
    class B:
        b: int

    @strawberry.type
    class C:
        c: int

    @strawberry.type
    class Query:
        a: A | B
        b: Annotated[A | C, strawberry.union("AB")]

    strawberry.Schema(query=Query)


def test_allows_the_same_union_in_different_fields():
    @strawberry.type
    class A:
        a: int

    @strawberry.type
    class B:
        b: int

    @strawberry.type
    class Query:
        first: A | B
        second: list[A | B]
        third: Annotated[A | B, strawberry.union("AB")]

    schema = strawberry.Schema(query=Query)

    assert "union AB = A | B" in str(schema)


def test_allows_multiple_instance_of_same_generic():
    T = TypeVar("T")

    @strawberry.type
    class A(Generic[T]):
        a: T

    @strawberry.type
    class Query:
        first: A[int]
        second: A[int]

    schema = strawberry.Schema(Query)

    expected_schema = textwrap.dedent(
        """
        type IntA {
          a: Int!
        }

        type Query {
          first: IntA!
          second: IntA!
        }
        """
    ).strip()

    assert str(schema) == expected_schema


def test_allows_multiple_levels_of_nested_generics():
    T = TypeVar("T")

    @strawberry.type
    class Collection(Generic[T]):
        field1: list[T] = strawberry.field(resolver=lambda: [])  # noqa: PIE807
        field2: list[T] = strawberry.field(resolver=lambda: [])  # noqa: PIE807

    @strawberry.type
    class Container(Generic[T]):
        items: list[T]

    @strawberry.type
    class TypeA:
        id: str

    @strawberry.type
    class TypeB:
        id: int

    @strawberry.type
    class Query:
        @strawberry.field
        def a(self) -> Container[Collection[TypeA]]:
            return Container(items=[])

        @strawberry.field
        def b(self) -> Container[Collection[TypeB]]:
            return Container(items=[])

    schema = strawberry.Schema(query=Query)

    expected_schema = textwrap.dedent(
        """
        type Query {
          a: TypeACollectionContainer!
          b: TypeBCollectionContainer!
        }

        type TypeA {
          id: String!
        }

        type TypeACollection {
          field1: [TypeA!]!
          field2: [TypeA!]!
        }

        type TypeACollectionContainer {
          items: [TypeACollection!]!
        }

        type TypeB {
          id: Int!
        }

        type TypeBCollection {
          field1: [TypeB!]!
          field2: [TypeB!]!
        }

        type TypeBCollectionContainer {
          items: [TypeBCollection!]!
        }
        """
    ).strip()

    assert str(schema) == expected_schema


def test_allows_duplicated_types_when_validation_disabled():
    @strawberry.type(name="DuplicatedType")
    class A:
        a: int

    @strawberry.type(name="DuplicatedType")
    class B:
        b: int

    @strawberry.type
    class Query:
        field: int

    schema = strawberry.Schema(
        query=Query,
        types=[A, B],
        config=StrawberryConfig(_unsafe_disable_same_type_validation=True),
    )

    expected_schema = textwrap.dedent(
        """
        type DuplicatedType {
          a: Int!
        }

        type Query {
          field: Int!
        }
        """
    ).strip()

    assert str(schema) == expected_schema


class Color(Enum):
    RED = "red"
    BLUE = "blue"


def make_filter_input(name_type: type, default_color: Color) -> type:
    # classes made in a function share their module and qualified name, like
    # the classes of a reimported module do
    @strawberry.input
    class FilterInput:
        name: name_type  # type: ignore[valid-type]
        color: Color = default_color

    return FilterInput


def test_same_named_classes_with_the_same_fields_are_the_same_type():
    first_input = make_filter_input(str, Color.RED)
    second_input = make_filter_input(str, Color.RED)

    @strawberry.type
    class Query:
        @strawberry.field
        def first(self, filter: first_input) -> str:  # type: ignore[valid-type]
            return filter.name

        @strawberry.field
        def second(self, filter: second_input) -> str:  # type: ignore[valid-type]
            return filter.name

    schema = strawberry.Schema(query=Query)

    assert str(schema).count("input FilterInput") == 1


@pytest.mark.parametrize(
    ("name_type", "default_color"), [(int, Color.RED), (str, Color.BLUE)]
)
@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match="Type FilterInput is defined multiple times in the schema",
)
def test_same_named_classes_with_different_fields_are_duplicated_types(
    name_type: type, default_color: Color
):
    first_input = make_filter_input(str, Color.RED)
    second_input = make_filter_input(name_type, default_color)

    @strawberry.type
    class Query:
        @strawberry.field
        def first(self, filter: first_input) -> str:  # type: ignore[valid-type]
            return filter.name

        @strawberry.field
        def second(self, filter: second_input) -> str:  # type: ignore[valid-type]
            return filter.name

    strawberry.Schema(query=Query)


class Origin:
    # a class that doesn't define `__eq__`, so its instances are only equal
    # to themselves
    def __init__(self, x: int = 0) -> None:
        self.x = x


def make_shape(x: int) -> type:
    @strawberry.type
    class Shape:
        origin: JSON = strawberry.field(default_factory=lambda: Origin(x))

    return Shape


def test_same_named_classes_with_defaults_only_equal_to_themselves_are_the_same_type():
    first_shape = make_shape(0)
    second_shape = make_shape(0)

    @strawberry.type
    class Query:
        first: first_shape  # type: ignore[valid-type]
        second: second_shape  # type: ignore[valid-type]

    schema = strawberry.Schema(query=Query)

    assert str(schema).count("type Shape") == 1


@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName, match="Type Shape is defined multiple times in the schema"
)
def test_same_named_classes_with_defaults_holding_other_values_are_duplicated_types():
    first_shape = make_shape(0)
    second_shape = make_shape(1)

    @strawberry.type
    class Query:
        first: first_shape  # type: ignore[valid-type]
        second: second_shape  # type: ignore[valid-type]

    strawberry.Schema(query=Query)


class Deny(BasePermission):
    message = "Denied"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


class HasRole(BasePermission):
    message = "Missing role"

    def __init__(self, role: str) -> None:
        self.role = role

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


@strawberry.schema_directive(locations=[Location.FIELD_DEFINITION])
class Sensitive:
    reason: str


def make_account(**field_options: Any) -> type:
    @strawberry.type
    class Account:
        secret: str = strawberry.field(**field_options)

    return Account


def make_account_with_resolver(secret: str) -> type:
    @strawberry.type
    class Account:
        @strawberry.field
        def secret(self) -> str:
            return secret

    return Account


def permission_for_role(role: str) -> type[BasePermission]:
    class CheckRole(BasePermission):
        def has_permission(
            self, source: Any, info: strawberry.Info, **kwargs: Any
        ) -> bool:
            return info.context["role"] == role

    return CheckRole


class PredicatePermission(BasePermission):
    def __init__(self, allowed: bool) -> None:
        self.check = lambda: allowed

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return self.check()


def role_extension(role: str) -> FieldExtension:
    class CheckRole(FieldExtension):
        def resolve(
            self,
            next_: Callable[..., Any],
            source: Any,
            info: strawberry.Info,
            **kwargs: Any,
        ) -> Any:
            if info.context["role"] != role:
                raise PermissionError
            return next_(source, info, **kwargs)

    return CheckRole()


class TokenGuard(FieldExtension):
    def __init__(self, token: object) -> None:
        self.token = token

    def resolve(
        self,
        next_: Callable[..., Any],
        source: Any,
        info: strawberry.Info,
        **kwargs: Any,
    ) -> Any:
        if info.context["token"] is not self.token:
            raise PermissionError
        return next_(source, info, **kwargs)


SHARED_TOKEN = object()


def account_with_captured_default(role: str, *, keyword_only: bool) -> type:
    if keyword_only:

        def helper(*, role: str = role) -> str:
            return role
    else:

        def helper(role: str = role) -> str:
            return role

    def wrapped() -> str:
        return helper()

    return make_account(resolver=wrapped)


class NoResolverExtension(FieldExtension):
    pass


GUARDED_ACCOUNTS = [
    pytest.param(
        lambda: make_account(permission_classes=[Deny]),
        lambda: make_account(permission_classes=[Deny], resolver=lambda: "redacted"),
        id="permission-and-resolver",
    ),
    pytest.param(
        lambda: make_account(extensions=[NoResolverExtension()]),
        lambda: make_account(
            extensions=[NoResolverExtension()], resolver=lambda: "redacted"
        ),
        id="extension-and-resolver",
    ),
    pytest.param(
        lambda: account_with_captured_default("viewer", keyword_only=False),
        lambda: account_with_captured_default("admin", keyword_only=False),
        id="captured-function-default",
    ),
    pytest.param(
        lambda: account_with_captured_default("viewer", keyword_only=True),
        lambda: account_with_captured_default("admin", keyword_only=True),
        id="captured-function-keyword-default",
    ),
    pytest.param(
        lambda: make_account(extensions=[TokenGuard(object())]),
        lambda: make_account(extensions=[TokenGuard(object())]),
        id="different-identity-tokens",
    ),
    pytest.param(
        lambda: make_account(extensions=[role_extension("viewer")]),
        lambda: make_account(extensions=[role_extension("admin")]),
        id="extension-closure",
    ),
    pytest.param(
        lambda: make_account(permission_classes=[permission_for_role("viewer")]),
        lambda: make_account(permission_classes=[permission_for_role("admin")]),
        id="permission-method-closure",
    ),
    pytest.param(
        lambda: make_account(
            extensions=[PermissionExtension([PredicatePermission(True)])]
        ),
        lambda: make_account(
            extensions=[PermissionExtension([PredicatePermission(False)])]
        ),
        id="permission-predicate-closure",
    ),
    pytest.param(
        make_account,
        lambda: make_account(permission_classes=[Deny]),
        id="permission-classes",
    ),
    pytest.param(
        lambda: make_account(extensions=[PermissionExtension([HasRole("viewer")])]),
        lambda: make_account(extensions=[PermissionExtension([HasRole("admin")])]),
        id="permissions-set-up-differently",
    ),
    pytest.param(
        make_account,
        lambda: make_account(directives=[Sensitive(reason="pii")]),
        id="directives",
    ),
    pytest.param(
        make_account,
        lambda: make_account(resolver=lambda: "redacted"),
        id="resolver",
    ),
    pytest.param(
        lambda: make_account_with_resolver("secret"),
        lambda: make_account_with_resolver("redacted"),
        id="resolvers-closing-over-other-values",
    ),
]


@pytest.mark.parametrize(("make_first", "make_second"), GUARDED_ACCOUNTS)
@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.raises_strawberry_exception(
    DuplicatedTypeName,
    match="Type Account is defined multiple times in the schema",
)
def test_same_named_classes_guarded_differently_are_duplicated_types(
    make_first: Callable[[], type], make_second: Callable[[], type], swap: bool
):
    first_account, second_account = make_first(), make_second()

    if swap:
        first_account, second_account = second_account, first_account

    @strawberry.type
    class Query:
        first: first_account  # type: ignore[valid-type]
        second: second_account  # type: ignore[valid-type]

    strawberry.Schema(query=Query)


@pytest.mark.parametrize(
    "make",
    [
        lambda: make_account(permission_classes=[Deny]),
        lambda: make_account(extensions=[PermissionExtension([HasRole("admin")])]),
        lambda: make_account(directives=[Sensitive(reason="pii")]),
        lambda: make_account_with_resolver("redacted"),
        lambda: make_account(extensions=[TokenGuard(SHARED_TOKEN)]),
    ],
    ids=[
        "permission-classes",
        "permission-extension",
        "directives",
        "resolver",
        "shared-token",
    ],
)
def test_same_named_classes_guarded_in_the_same_way_are_the_same_type(
    make: Callable[[], type],
):
    first_account, second_account = make(), make()

    @strawberry.type
    class Query:
        first: first_account  # type: ignore[valid-type]
        second: second_account  # type: ignore[valid-type]

    schema = strawberry.Schema(query=Query)

    assert str(schema).count("type Account") == 1


def test_same_named_inputs_with_the_same_random_default_factory_are_the_same_type():
    def make_input() -> type:
        @strawberry.input
        class CreateInput:
            id: uuid.UUID = strawberry.field(default_factory=uuid.uuid4)

        return CreateInput

    @strawberry.type
    class Query:
        name: str

    schema = strawberry.Schema(query=Query, types=[make_input(), make_input()])

    assert str(schema).count("input CreateInput") == 1
