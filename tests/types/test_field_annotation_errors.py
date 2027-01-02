"""Tests for `strawberry.field()` in annotations that configure no field.

Strawberry reads the options of a `strawberry.field()` from the annotation of
a class attribute when the type is created. Anywhere else, like the return
annotation of a resolver or a type argument, they'd be ignored, so Strawberry
raises instead of silently dropping permissions.
"""

from typing import Annotated, Any, Generic, TypeVar

import pytest

import strawberry
from strawberry.exceptions import (
    InvalidStrawberryFieldAnnotationError,
    MultipleStrawberryFieldsError,
    UnresolvedStrawberryFieldError,
)
from strawberry.permission import BasePermission

T = TypeVar("T")


class IsAdmin(BasePermission):
    message = "Admins only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


AdminOnly = Annotated[T, strawberry.field(permission_classes=[IsAdmin])]


def test_duplicate_field_points_to_resolver_return_annotation():
    pytest.importorskip("libcst")

    with pytest.raises(MultipleStrawberryFieldsError) as error:

        @strawberry.type
        class User:
            @strawberry.field
            async def iban(self) -> AdminOnly[str]:
                return "GB33BUKB20201555555555"

    source = error.value.exception_source
    assert source is not None
    line = source.code.splitlines()[source.error_line - 1]
    assert line[source.error_column : source.error_column_end] == "AdminOnly[str]"
    assert "@strawberry.field" in source.code.splitlines()[source.start_line - 1]


def test_class_attributes_keep_the_options_of_an_alias():
    @strawberry.type
    class User:
        email: AdminOnly[str]

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> User:
            return User(email="ada@example.com")

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ user { email } }")

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Admins only"


@pytest.mark.raises_strawberry_exception(
    MultipleStrawberryFieldsError,
    match=(
        "Field `iban` on type `User` is defined both by the resolver and by "
        r"`strawberry.field\(\)` in its return annotation"
    ),
)
def test_resolver_return_annotations_cannot_carry_a_field():
    @strawberry.type
    class User:
        @strawberry.field
        def iban(self) -> AdminOnly[str]:
            return "GB33BUKB20201555555555"


@pytest.mark.raises_strawberry_exception(
    MultipleStrawberryFieldsError,
    match=r"Field `delete_user` on type `Mutation` is defined both by the resolver and by",
)
def test_mutation_return_annotations_cannot_carry_a_field():
    @strawberry.type
    class Mutation:
        @strawberry.mutation
        def delete_user(self) -> AdminOnly[bool]:
            return True


@pytest.mark.raises_strawberry_exception(
    MultipleStrawberryFieldsError,
    match=r"Field `iban` on type `User` is defined both by the resolver and by",
)
def test_resolvers_passed_to_fields_cannot_carry_a_field():
    def get_iban() -> AdminOnly[str]:
        return "GB33BUKB20201555555555"

    @strawberry.type
    class User:
        iban: str = strawberry.field(resolver=get_iban)


@pytest.mark.raises_strawberry_exception(
    MultipleStrawberryFieldsError,
    match=r"Annotation for field `iban` on type `User` cannot have multiple",
)
def test_graphql_type_cannot_carry_a_field():
    @strawberry.type
    class User:
        iban: str = strawberry.field(graphql_type=AdminOnly[str])


@strawberry.type
class LateUser:
    phone: "AdminOnlyPhone"


# an alias defined after the type using it can't be read when the type is created
AdminOnlyPhone = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]


@pytest.mark.raises_strawberry_exception(
    UnresolvedStrawberryFieldError,
    match=r"The `strawberry.field\(\)` options of field `phone` on type `LateUser`",
)
def test_aliases_defined_after_the_type_cannot_carry_a_field():
    @strawberry.type
    class Query:
        user: LateUser

    strawberry.Schema(query=Query)


@pytest.mark.raises_strawberry_exception(
    InvalidStrawberryFieldAnnotationError,
    match=r"`strawberry.field\(\)` for field `names` on type `User`",
)
def test_nested_fields_in_resolver_return_annotations_are_still_invalid():
    @strawberry.type
    class User:
        @strawberry.field
        def names(self) -> list[Annotated[str, strawberry.field()]]:
            return []


@strawberry.type
class Setting(Generic[T]):
    name: str
    value: T


@pytest.mark.raises_strawberry_exception(
    InvalidStrawberryFieldAnnotationError,
    match=(
        "Type argument `T` of `Setting` in `SecretSetting` "
        r"cannot contain `strawberry.field\(\)`"
    ),
)
def test_generic_base_arguments_cannot_carry_a_field():
    @strawberry.type
    class SecretSetting(Setting[AdminOnly[str]]):
        pass

    @strawberry.type
    class Query:
        setting: SecretSetting

    strawberry.Schema(query=Query)


@pytest.mark.raises_strawberry_exception(
    InvalidStrawberryFieldAnnotationError,
    match=r"Type argument `T` of `Setting` cannot contain `strawberry.field\(\)`",
)
def test_generic_aliases_cannot_carry_a_field():
    @strawberry.type
    class Query:
        @strawberry.field
        def setting(self) -> Setting[AdminOnly[str]]:
            return Setting(name="smtp", value="hunter2")


def test_generic_base_arguments_without_a_field_still_work():
    @strawberry.type
    class StrSetting(Setting[str]):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def setting(self) -> StrSetting:
            return StrSetting(name="smtp", value="hunter2")

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ setting { value } }")

    assert not result.errors
    assert result.data == {"setting": {"value": "hunter2"}}


@pytest.mark.parametrize(
    "annotation",
    ["strawberry.DoesNotExist", "UndefinedName", "not a valid annotation", "1 +"],
)
def test_resolver_return_annotations_that_cannot_be_evaluated_are_left_alone(
    annotation: str,
):
    def get_iban(root: Any):
        return "IT60X0542811101000000123456"

    # the annotation of the attribute replaces it as the type of the field
    get_iban.__annotations__["return"] = annotation

    @strawberry.type
    class Query:
        iban: str = strawberry.field(resolver=get_iban)

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ iban }")

    assert not result.errors
    assert result.data == {"iban": "IT60X0542811101000000123456"}


def get_secret() -> "LateSecret":
    return "secret"


@strawberry.type
class LateResolverQuery:
    secret: str = strawberry.field(resolver=get_secret)


LateSecret = AdminOnly[str]


@pytest.mark.raises_strawberry_exception(
    MultipleStrawberryFieldsError,
    match=r"Field `secret` on type `LateResolverQuery` is defined both by the resolver and by",
)
def test_overridden_resolver_annotation_is_checked_after_the_alias_is_defined():
    strawberry.Schema(query=LateResolverQuery)
