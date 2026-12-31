from __future__ import annotations

import inspect
from functools import cached_property
from typing import TYPE_CHECKING, Any

from graphql import GraphQLError

from .conflicting_arguments import ConflictingArgumentsError
from .conflicting_inherited_fields import ConflictingInheritedFieldsError
from .duplicated_type_name import DuplicatedTypeName
from .exception import StrawberryException, UnableToFindExceptionSource
from .guarded_field_override import GuardedFieldOverrideError
from .handler import setup_exception_handler
from .ignored_strawberry_field import IgnoredStrawberryFieldError
from .invalid_argument_type import InvalidArgumentTypeError
from .invalid_one_of_input_field import InvalidOneOfInputFieldError
from .invalid_strawberry_field_annotation import InvalidStrawberryFieldAnnotationError
from .invalid_superclass_interface import InvalidSuperclassInterfaceError
from .invalid_union_type import InvalidTypeForUnionMergeError, InvalidUnionTypeError
from .maybe_field_on_output_type import MaybeFieldOnOutputTypeError
from .missing_arguments_annotations import MissingArgumentsAnnotationsError
from .missing_dependencies import MissingOptionalDependenciesError
from .missing_field_annotation import MissingFieldAnnotationError
from .missing_return_annotation import MissingReturnAnnotationError
from .multiple_strawberry_fields import MultipleStrawberryFieldsError
from .object_is_not_a_class import ObjectIsNotClassError
from .object_is_not_an_enum import ObjectIsNotAnEnumError
from .private_strawberry_field import PrivateStrawberryFieldError
from .required_private_input_field import RequiredPrivateInputFieldError
from .resolver_field_on_input import ResolverFieldOnInputError
from .scalar_already_registered import ScalarAlreadyRegisteredError
from .undecorated_subclass import UndecoratedSubclassError
from .unresolved_field_type import UnresolvedFieldTypeError
from .unresolved_strawberry_field import UnresolvedStrawberryFieldError

if TYPE_CHECKING:
    from graphql import GraphQLInputObjectType, GraphQLObjectType

    from strawberry.types.base import StrawberryType

    from .exception_source import ExceptionSource

setup_exception_handler()


# TODO: this doesn't seem to be tested
class WrongReturnTypeForUnion(Exception):
    """The Union type cannot be resolved because it's not a field."""

    def __init__(self, field_name: str, result_type: str) -> None:
        message = (
            f'The type "{result_type}" cannot be resolved for the field "{field_name}" '
            ", are you using a strawberry.field?"
        )

        super().__init__(message)


class UnallowedReturnTypeForUnion(Exception):
    """The return type is not in the list of Union types."""

    def __init__(
        self, field_name: str, result_type: str, allowed_types: set[GraphQLObjectType]
    ) -> None:
        formatted_allowed_types = sorted(type_.name for type_ in allowed_types)

        message = (
            f'The type "{result_type}" of the field "{field_name}" '
            f'is not in the list of the types of the union: "{formatted_allowed_types}"'
        )

        super().__init__(message)


class AmbiguousSpecializationError(Exception):
    """An instance of a generic type can't be told to be of one of its specializations.

    The values of its generic fields match none of them, like an ORM object
    returned in place of an instance of the type argument, and several of
    them are possible types of the field.
    """

    def __init__(
        self, field_name: str, generic_type: type, type_names: list[str]
    ) -> None:
        formatted_type_names = ", ".join(sorted(type_names))

        message = (
            f'The object returned for the field "{field_name}" is an instance of '
            f'the generic type "{generic_type.__name__}", but its values don\'t tell '
            "which of its specializations it belongs to, and more than one is "
            f"possible: {formatted_type_names}. Create the object from its "
            f"specialization, like `{generic_type.__name__}[...](...)`, return "
            "instances of the type arguments, or cast the values with "
            "`strawberry.cast`."
        )

        super().__init__(message)


class AmbiguousCastError(Exception):
    """An object cast with `strawberry.cast` matches more than one possible type."""

    def __init__(self, field_name: str, cast_type: type, type_names: list[str]) -> None:
        formatted_type_names = ", ".join(sorted(type_names))

        message = (
            f'The object returned for the field "{field_name}" is cast to '
            f'"{cast_type.__name__}", which matches more than one of its possible '
            f"types: {formatted_type_names}. Return an instance of one of these "
            "types instead."
        )

        super().__init__(message)


# TODO: this doesn't seem to be tested
class InvalidTypeInputForUnion(Exception):
    def __init__(self, annotation: GraphQLInputObjectType) -> None:
        message = f"Union for {annotation} is not supported because it is an Input type"
        super().__init__(message)


# TODO: this doesn't seem to be tested
class MissingTypesForGenericError(Exception):
    """Raised when a generic types was used without passing any type."""

    def __init__(self, annotation: StrawberryType | type) -> None:
        message = f'The type "{annotation!r}" is generic, but no type has been passed'

        super().__init__(message)


class MissingListItemTypeError(Exception):
    """Raised when a list annotation does not say what the list contains."""

    def __init__(self, annotation: Any) -> None:
        name = getattr(annotation, "__name__", annotation)
        message = (
            f"The list annotation `{name}` must specify the type of its items, "
            "for example `list[int]`"
        )

        super().__init__(message)


class UnsupportedTypeError(StrawberryException):
    def __init__(self, annotation: StrawberryType | type) -> None:
        message = f"{annotation} conversion is not supported"

        super().__init__(message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        return None


class MultipleStrawberryArgumentsError(Exception):
    def __init__(self, argument_name: str) -> None:
        message = (
            f"Annotation for argument `{argument_name}` cannot have multiple "
            f"`strawberry.argument`s"
        )

        super().__init__(message)


class WrongNumberOfResultsReturned(Exception):
    def __init__(self, expected: int, received: int) -> None:
        message = (
            "Received wrong number of results in dataloader, "
            f"expected: {expected}, received: {received}"
        )

        super().__init__(message)


class FieldWithResolverAndDefaultValueError(Exception):
    def __init__(self, field_name: str, type_name: str) -> None:
        message = (
            f'Field "{field_name}" on type "{type_name}" cannot define a default '
            "value and a resolver."
        )

        super().__init__(message)


class FieldWithResolverAndDefaultFactoryError(Exception):
    def __init__(self, field_name: str, type_name: str) -> None:
        message = (
            f'Field "{field_name}" on type "{type_name}" cannot define a '
            "default_factory and a resolver."
        )

        super().__init__(message)


class MissingQueryError(Exception):
    def __init__(self) -> None:
        message = 'Request data is missing a "query" value'

        super().__init__(message)


class InvalidDefaultFactoryError(Exception):
    def __init__(self) -> None:
        message = "`default_factory` must be a callable that requires no arguments"

        super().__init__(message)


class InvalidCustomContext(Exception):
    """Raised when a custom context object is of the wrong python type."""

    def __init__(self) -> None:
        message = (
            "The custom context must be either a class "
            "that inherits from BaseContext or a dictionary"
        )
        super().__init__(message)


class StrawberryGraphQLError(GraphQLError):
    """Use it when you want to override the graphql.GraphQLError in custom extensions."""


class StrawberryInputCoercionError(StrawberryGraphQLError):
    """Raised when Strawberry cannot coerce a client-provided input value."""


class ConnectionRejectionError(Exception):
    """Use it when you want to reject a WebSocket connection."""

    def __init__(self, payload: dict[str, object] | None = None) -> None:
        if payload is None:
            payload = {}
        self.payload = payload


class PermissionReturnedAwaitableInSyncContextError(Exception):
    """A permission returned an awaitable while being resolved synchronously.

    Raised when a permission's ``has_permission`` returns an awaitable (for
    example a plain ``def`` that returns a coroutine) but the field is being
    resolved on the synchronous path, where the awaitable cannot be awaited.
    Returning it as-is would be truthy and silently grant access, so we fail
    closed instead.
    """

    def __init__(self, permission: object) -> None:
        self.permission = permission
        permission_name = type(permission).__name__
        message = (
            f"Permission {permission_name!r} returned an awaitable from "
            "`has_permission` but is being resolved synchronously, so the "
            "result cannot be awaited. Declare `has_permission` as "
            "`async def` so Strawberry runs it on the asynchronous path, or "
            "return a plain boolean."
        )
        super().__init__(message)


class PermissionReturnedNonBooleanError(Exception):
    """A permission's ``has_permission`` returned something other than a bool.

    Strawberry only grants access when ``has_permission`` returns (or, for an
    asynchronous permission, resolves to) ``True``. Any other value is
    rejected rather than evaluated for truthiness, so that results Strawberry
    cannot evaluate, such as an async generator from an ``async def`` that
    ``yield``s, never grant access by accident.
    """

    def __init__(self, permission: object, result: object) -> None:
        self.permission = permission
        self.result = result
        permission_name = type(permission).__name__
        result_type = type(result).__name__
        message = (
            f"Permission {permission_name!r} returned a value of type "
            f"{result_type!r} from `has_permission`, but permissions must "
            "return a boolean. Return `True` to grant access or `False` to "
            "deny it."
        )

        if inspect.isasyncgen(result) or inspect.isgenerator(result):
            message += (
                " `has_permission` must not use `yield`; declare it as "
                "`async def` (or `def`) and `return` a boolean instead."
            )

        super().__init__(message)


__all__ = [
    "AmbiguousCastError",
    "AmbiguousSpecializationError",
    "ConflictingArgumentsError",
    "ConflictingInheritedFieldsError",
    "DuplicatedTypeName",
    "FieldWithResolverAndDefaultFactoryError",
    "FieldWithResolverAndDefaultValueError",
    "GuardedFieldOverrideError",
    "IgnoredStrawberryFieldError",
    "InvalidArgumentTypeError",
    "InvalidCustomContext",
    "InvalidDefaultFactoryError",
    "InvalidOneOfInputFieldError",
    "InvalidStrawberryFieldAnnotationError",
    "InvalidSuperclassInterfaceError",
    "InvalidTypeForUnionMergeError",
    "InvalidUnionTypeError",
    "MaybeFieldOnOutputTypeError",
    "MissingArgumentsAnnotationsError",
    "MissingFieldAnnotationError",
    "MissingListItemTypeError",
    "MissingOptionalDependenciesError",
    "MissingQueryError",
    "MissingReturnAnnotationError",
    "MissingTypesForGenericError",
    "MultipleStrawberryArgumentsError",
    "MultipleStrawberryFieldsError",
    "ObjectIsNotAnEnumError",
    "ObjectIsNotClassError",
    "PermissionReturnedAwaitableInSyncContextError",
    "PermissionReturnedNonBooleanError",
    "PrivateStrawberryFieldError",
    "RequiredPrivateInputFieldError",
    "ResolverFieldOnInputError",
    "ScalarAlreadyRegisteredError",
    "StrawberryException",
    "StrawberryGraphQLError",
    "StrawberryInputCoercionError",
    "UnableToFindExceptionSource",
    "UnallowedReturnTypeForUnion",
    "UndecoratedSubclassError",
    "UnresolvedFieldTypeError",
    "UnresolvedStrawberryFieldError",
    "UnsupportedTypeError",
    "WrongNumberOfResultsReturned",
    "WrongReturnTypeForUnion",
]
