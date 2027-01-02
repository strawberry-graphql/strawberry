from __future__ import annotations

import contextlib
import dataclasses
import inspect
import sys
import typing
from collections.abc import Mapping
from enum import Enum
from functools import partial, reduce
from types import FunctionType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Generic,
    Literal,
    TypeVar,
    cast,
)
from typing_extensions import Protocol

from graphql import (
    GraphQLAbstractType,
    GraphQLArgument,
    GraphQLDirective,
    GraphQLEnumType,
    GraphQLEnumValue,
    GraphQLField,
    GraphQLID,
    GraphQLInputField,
    GraphQLInputObjectType,
    GraphQLInterfaceType,
    GraphQLList,
    GraphQLNonNull,
    GraphQLObjectType,
    GraphQLScalarType,
    GraphQLUnionType,
    Undefined,
    ValueNode,
    default_type_resolver,
)
from graphql.language.directive_locations import DirectiveLocation

from strawberry.annotation import StrawberryAnnotation
from strawberry.exceptions import (
    DuplicatedTypeName,
    InvalidOneOfInputFieldError,
    InvalidTypeInputForUnion,
    InvalidUnionTypeError,
    MaybeFieldOnOutputTypeError,
    MissingTypesForGenericError,
    RequiredPrivateInputFieldError,
    ScalarAlreadyRegisteredError,
    StrawberryInputCoercionError,
    UnresolvedFieldTypeError,
)
from strawberry.extensions.field_extension import (
    FieldExtension,
    build_field_extension_resolvers,
)
from strawberry.permission import BasePermission, PermissionExtension
from strawberry.relay.types import GlobalID
from strawberry.schema.exception_handlers import (
    get_error_type,
    get_exception_types,
)
from strawberry.schema.types.scalar import (
    DEFAULT_SCALAR_REGISTRY,
    _make_scalar_type,
)
from strawberry.types.arguments import StrawberryArgument, convert_arguments
from strawberry.types.base import (
    StrawberryContainer,
    StrawberryList,
    StrawberryMaybe,
    StrawberryObjectDefinition,
    StrawberryOptional,
    StrawberryType,
    check_is_not_undecorated_subclass,
    get_object_definition,
    has_object_definition,
    resolve_specialization,
)
from strawberry.types.cast import get_cast_type_name, get_strawberry_type_cast
from strawberry.types.enum import StrawberryEnumDefinition, has_enum_definition
from strawberry.types.field import UNRESOLVED
from strawberry.types.lazy_type import LazyType
from strawberry.types.maybe import Some
from strawberry.types.private import is_private
from strawberry.types.scalar import ScalarDefinition, ScalarWrapper, scalar
from strawberry.types.union import StrawberryUnion
from strawberry.types.unset import UNSET
from strawberry.utils.await_maybe import await_maybe

from . import compat
from .types.concrete_type import ConcreteType

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterable

    from graphql import (
        GraphQLInputType,
        GraphQLNullableType,
        GraphQLOutputType,
        GraphQLResolveInfo,
    )
    from graphql.language import ConstValueNode

    from strawberry.directive import StrawberryDirective
    from strawberry.schema.config import StrawberryConfig
    from strawberry.schema.exception_handlers import ExceptionHandler
    from strawberry.schema_directive import StrawberrySchemaDirective
    from strawberry.types.enum import EnumValue
    from strawberry.types.field import StrawberryField
    from strawberry.types.fields.resolver import StrawberryResolver
    from strawberry.types.info import Info


UNHANDLED = object()

# `Py_TPFLAGS_HEAPTYPE`, set on the classes created by a `class` statement
_HEAP_TYPE = 1 << 9


def resolve_lazy_type(type_: object) -> object:
    if isinstance(type_, LazyType):
        return type_.resolve_type()

    if isinstance(type_, StrawberryOptional) and isinstance(type_.of_type, LazyType):
        return StrawberryOptional(type_.of_type.resolve_type())

    return type_


def is_same_type(left: object, right: object) -> bool:
    """Compare field type references, including types from reimported modules."""
    left = resolve_lazy_type(left)
    right = resolve_lazy_type(right)
    if left is right:
        return True

    if isinstance(left, ScalarWrapper):
        left = left._scalar_definition
    if isinstance(right, ScalarWrapper):
        right = right._scalar_definition

    if type(left) is not type(right):
        return False

    if isinstance(left, StrawberryContainer):
        assert isinstance(right, StrawberryContainer)
        return is_same_type(left.of_type, right.of_type)

    if isinstance(left, StrawberryUnion):
        assert isinstance(right, StrawberryUnion)
        return (
            left.graphql_name == right.graphql_name
            and len(left.types) == len(right.types)
            and all(
                is_same_type(a, b) for a, b in zip(left.types, right.types, strict=True)
            )
        )

    if isinstance(left, StrawberryEnumDefinition):
        assert isinstance(right, StrawberryEnumDefinition)
        return left.name == right.name and [v.name for v in left.values] == [
            v.name for v in right.values
        ]

    if isinstance(left, ScalarDefinition):
        assert isinstance(right, ScalarDefinition)
        return left.name == right.name

    left_definition = get_object_definition(left)
    right_definition = get_object_definition(right)
    if left_definition is not None or right_definition is not None:
        if left_definition is None or right_definition is None:
            return False
        if left_definition.type_var_map.keys() != right_definition.type_var_map.keys():
            return False
        if not all(
            is_same_type(argument, right_definition.type_var_map[name])
            for name, argument in left_definition.type_var_map.items()
        ):
            return False
        left, right = left_definition.origin, right_definition.origin

    if isinstance(left, type):
        assert isinstance(right, type)
        return (
            left.__module__ == right.__module__
            and left.__qualname__ == right.__qualname__
        )

    return left == right


def _is_same_default(first: object, second: object) -> bool:
    """Whether two default values are the same, even from reimported modules.

    Enum members and instances of reimported classes don't compare equal to
    the originals, so they're compared by name and field by field.
    """
    if first is second:
        return True

    if not is_same_type(type(first), type(second)):
        return False

    if isinstance(first, type):
        return is_same_type(first, second)

    if isinstance(first, FunctionType):
        assert isinstance(second, FunctionType)
        # Distinct captured functions can have identical code but different state.
        return (
            not (first.__closure__ or second.__closure__)
            and first.__code__ == second.__code__
            and _is_same_default(first.__defaults__, second.__defaults__)
            and _is_same_default(first.__kwdefaults__, second.__kwdefaults__)
        )

    if isinstance(first, Enum):
        return first.name == second.name  # type: ignore[attr-defined]

    if dataclasses.is_dataclass(first) and not isinstance(first, type):
        return all(
            _is_same_default(getattr(first, field.name), getattr(second, field.name))
            for field in dataclasses.fields(first)
        )

    if isinstance(first, (list, tuple)):
        assert isinstance(second, (list, tuple))
        return len(first) == len(second) and all(
            _is_same_default(a, b) for a, b in zip(first, second, strict=True)
        )

    if isinstance(first, dict):
        assert isinstance(second, dict)
        return first.keys() == second.keys() and all(
            _is_same_default(value, second[key]) for key, value in first.items()
        )

    try:
        if first == second:
            return True
    except Exception:  # noqa: BLE001
        return False

    # instances of a class that doesn't define `__eq__` are only equal to
    # themselves, and each type gets its own from a `default_factory`
    if _keeps_state_in_dict(type(first)) and _keeps_state_in_dict(type(second)):
        return _is_same_default(vars(first), vars(second))

    return False


def _keeps_state_in_dict(cls: type) -> bool:
    """Whether the `__dict__` of the instances of `cls` says all they hold.

    It does for classes written in Python that don't use `__slots__` and
    leave `__eq__` to `object`, unlike built-in ones, like `functools.partial`,
    which keep their values elsewhere.
    """
    if cls is object:
        return False

    return cls.__eq__ is object.__eq__ and all(
        base is object
        or (base.__flags__ & _HEAP_TYPE and "__slots__" not in vars(base))
        for base in cls.__mro__
    )


def _is_same_function(first: object, second: object) -> bool:
    """Whether two functions run the same code over the same values.

    The functions of a reimported module are new objects with equal code, and
    the ones a function creates on every call, like the resolvers of the types
    it returns, share their code but can close over different values.
    """
    # static and class methods, as they're declared or bound to a type
    first = getattr(first, "__func__", first)
    second = getattr(second, "__func__", second)

    if first is second:
        return True

    if not isinstance(first, FunctionType) or not isinstance(second, FunctionType):
        return _is_same_default(first, second)

    return (
        first.__code__ == second.__code__
        and _is_same_default(first.__defaults__, second.__defaults__)
        and _is_same_default(first.__kwdefaults__, second.__kwdefaults__)
        and _is_same_default(_get_closure(first), _get_closure(second))
    )


def _get_closure(function: FunctionType) -> list[object]:
    """The values `function` closes over."""
    values: list[object] = []

    for cell in function.__closure__ or ():
        try:
            values.append(cell.cell_contents)
        except ValueError:
            # a name that isn't assigned yet
            values.append(UNSET)

    return values


def _is_same_guard(first: object, second: object) -> bool:
    """Whether two permissions or extensions guard a field in the same way.

    They do when they have the same class and were set up with the same
    values: `HasRole("viewer")` isn't `HasRole("admin")`. Only the values both
    have are compared, as extensions can keep more of them once a schema
    uses them, like what they cache or what `apply` finds on the field.
    """
    if isinstance(first, (list, tuple)):
        return (
            isinstance(second, (list, tuple))
            and len(first) == len(second)
            and all(_is_same_guard(a, b) for a, b in zip(first, second, strict=True))
        )

    if isinstance(first, FunctionType):
        return _is_same_function(first, second)

    if not isinstance(first, (BasePermission, FieldExtension)):
        return _is_same_default(first, second)

    # A factory can create distinct guards with identical qualified names
    # but different class attributes or closures. Only share the same class.
    if type(first) is not type(second) and "<locals>" in type(first).__qualname__:
        return False

    if not is_same_type(type(first), type(second)):
        return False

    first_state = getattr(first, "__dict__", None)
    second_state = getattr(second, "__dict__", None)

    if first_state is None or second_state is None:
        return _is_same_default(first, second)

    return all(
        _is_same_guard(value, second_state[name])
        for name, value in first_state.items()
        if name in second_state
    )


def _get_declared_directives(field: StrawberryField) -> list[object]:
    """The directives of `field`, without the ones its permissions add.

    `PermissionExtension` adds them when the schema converts the field, so one
    of two fields declared in the same way can have them and the other not.
    They're compared with the extensions.
    """
    added = [
        permission.schema_directive
        for extension in field.extensions
        if isinstance(extension, PermissionExtension) and extension.use_directives
        for permission in extension.permissions
    ]

    return [
        directive
        for directive in field.directives
        if not any(directive is added_directive for added_directive in added)
    ]


def _have_same_guards(first: StrawberryField, second: StrawberryField) -> bool:
    """Whether two fields are guarded in the same way.

    They are when they have the same permissions, extensions, directives and
    resolver, so that serving one as the other changes nothing.
    """
    if (
        len(first.permission_classes) != len(second.permission_classes)
        or not all(
            is_same_type(a, b)
            for a, b in zip(
                first.permission_classes, second.permission_classes, strict=True
            )
        )
        or not _is_same_guard(first.extensions, second.extensions)
        or not _is_same_default(
            _get_declared_directives(first), _get_declared_directives(second)
        )
    ):
        return False

    if first.base_resolver is None or second.base_resolver is None:
        # an extension can give a field its resolver when the schema converts
        # it, like the one of `relay.node()`, and only one of the two fields
        # may have been converted
        return (
            first.base_resolver is second.base_resolver
            or first._resolver_from_extension
            or second._resolver_from_extension
        )

    return _is_same_function(
        first.base_resolver.wrapped_func, second.base_resolver.wrapped_func
    )


def _have_same_fields(
    first_type_definition: StrawberryObjectDefinition,
    second_type_definition: StrawberryObjectDefinition,
) -> bool:
    """Whether two definitions have the same fields.

    The fields have the same names, types and defaults, and are guarded in the
    same way: merging a type whose field has permission classes into one whose
    field has none would serve the field without them.
    """
    if len(first_type_definition.fields) != len(second_type_definition.fields):
        return False

    try:
        return all(
            first.python_name == second.python_name
            and first.graphql_name == second.graphql_name
            and is_same_type(first.type, second.type)
            and (
                _is_same_default(first.default_value, second.default_value)
                # Factories like uuid4 produce a new value for each field.
                or (
                    callable(first.default_factory)
                    and callable(second.default_factory)
                    and _is_same_function(first.default_factory, second.default_factory)
                )
            )
            and _have_same_guards(first, second)
            for first, second in zip(
                first_type_definition.fields,
                second_type_definition.fields,
                strict=True,
            )
        )
    except RecursionError:
        # values referring to themselves can't be compared
        return False


def is_same_type_definition(
    first_type_definition: StrawberryObjectDefinition | StrawberryType,
    second_type_definition: StrawberryObjectDefinition | StrawberryType,
) -> bool:
    # TODO: maybe move this on the StrawberryType class
    if not isinstance(
        first_type_definition, StrawberryObjectDefinition
    ) or not isinstance(second_type_definition, StrawberryObjectDefinition):
        return False

    if first_type_definition.origin is second_type_definition.origin:
        return True

    # When sys.modules is cleared (e.g. by test runners or Django reloaders)
    # and a module is reimported, Python creates brand-new class objects.
    # The identity check above fails, so fall back to comparing the
    # fully-qualified class name which survives reimports. The name alone
    # isn't enough: classes created dynamically, by `InputMutationExtension`,
    # `create_type` or inside a function, share it even when they're
    # unrelated, so the fields have to be the same too. Otherwise the second
    # type would silently be replaced by the first one, and its values
    # validated against the wrong fields
    first_origin = first_type_definition.origin
    second_origin = second_type_definition.origin
    if (
        first_origin.__qualname__ == second_origin.__qualname__
        and first_origin.__module__ == second_origin.__module__
        and _have_same_fields(first_type_definition, second_type_definition)
    ):
        return True

    if (
        first_type_definition.concrete_of is None
        or first_type_definition.concrete_of != second_type_definition.concrete_of
        or (
            first_type_definition.type_var_map.keys()
            != second_type_definition.type_var_map.keys()
        )
    ):
        return False

    for type_var, type1 in first_type_definition.type_var_map.items():
        type2 = second_type_definition.type_var_map[type_var]

        resolved_type1 = resolve_lazy_type(type1)
        resolved_type2 = resolve_lazy_type(type2)

        same_type = resolved_type1 == resolved_type2
        # If both types have object definitions, we are handling a nested generic
        # type like `Foo[Foo[int]]`, meaning we need to compare their type definitions
        # as they will actually be different instances of the type.
        if (
            not same_type
            and has_object_definition(resolved_type1)
            and has_object_definition(resolved_type2)
        ):
            same_type = is_same_type_definition(
                resolved_type1.__strawberry_definition__,
                resolved_type2.__strawberry_definition__,
            )

        if not same_type:
            return False

    return True


def field_contains_type(field: StrawberryField, type_: Any) -> bool:
    field_type = resolve_lazy_type(field.type)

    if typing.get_origin(field_type) is Annotated:
        field_type = StrawberryAnnotation(field_type).resolve()

    if isinstance(field_type, StrawberryOptional):
        field_type = resolve_lazy_type(field_type.of_type)
        if typing.get_origin(field_type) is Annotated:
            field_type = StrawberryAnnotation(field_type).resolve()

    if not isinstance(field_type, StrawberryUnion):
        return False

    # Resolve the target the same way the union members were resolved at schema
    # build time. A concrete generic error type (e.g. ``Error[int]``) otherwise
    # collapses to the bare generic definition and silently never matches the
    # ``Error[int]`` member of the union.
    target_type = resolve_lazy_type(type_)
    if typing.get_origin(target_type) is not None:
        target_type = StrawberryAnnotation(target_type).resolve()

    target_definition = get_object_definition(target_type)
    return target_definition is not None and any(
        is_same_type_definition(definition, target_definition)
        for union_type in field_type.types
        if (definition := get_object_definition(resolve_lazy_type(union_type)))
        is not None
    )


FieldType = TypeVar(
    "FieldType",
    bound=GraphQLField | GraphQLInputField,
    covariant=True,
)


class FieldConverterProtocol(Protocol, Generic[FieldType]):
    def __call__(  # pragma: no cover
        self,
        field: StrawberryField,
        *,
        type_definition: StrawberryObjectDefinition | None = None,
    ) -> FieldType: ...


def _has_maybe(type_: StrawberryType | type | None) -> bool:
    """Whether `type_` is a `strawberry.Maybe`, also inside a list or an optional."""
    if isinstance(type_, StrawberryMaybe):
        return True
    if isinstance(type_, (StrawberryList, StrawberryOptional)):
        return _has_maybe(type_.of_type)
    return False


def _resolver_returns_maybe(resolver: StrawberryResolver) -> bool:
    # like `StrawberryField.resolve_type`, the annotation can name a type the
    # module doesn't define yet
    with contextlib.suppress(NameError):
        return _has_maybe(resolver.type)
    return False


def _get_thunk_mapping(
    type_definition: StrawberryObjectDefinition,
    name_converter: Callable[[StrawberryField], str],
    field_converter: FieldConverterProtocol[FieldType],
    get_fields: Callable[[StrawberryObjectDefinition], list[StrawberryField]],
) -> dict[str, FieldType]:
    """Create a GraphQL core `ThunkMapping` mapping of field names to field types.

    This method filters out remaining `strawberry.Private` annotated fields that
    could not be filtered during the initialization of a `TypeDefinition` due to
    postponed type-hint evaluation (PEP-563). Performing this filtering now (at
    schema conversion time) ensures that all types to be included in the schema
    should have already been resolved.

    Raises:
        TypeError: If the type of a field in ``fields`` is `UNRESOLVED`
    """
    thunk_mapping: dict[str, FieldType] = {}

    fields = get_fields(type_definition)

    for field in fields:
        field_type = field.type

        if field_type is UNRESOLVED:
            raise UnresolvedFieldTypeError(type_definition, field)

        if not is_private(field_type):
            thunk_mapping[name_converter(field)] = field_converter(
                field,
                type_definition=type_definition,
            )

    return thunk_mapping


# graphql-core expects a resolver for an Enum type to return
# the enum's *value* (not its name or an instance of the enum). We have to
# subclass the GraphQLEnumType class to enable returning Enum members from
# resolvers.
class CustomGraphQLEnumType(GraphQLEnumType):
    def __init__(
        self,
        enum: StrawberryEnumDefinition,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.wrapped_cls = enum.wrapped_cls

    def serialize(self, output_value: Any) -> str:
        return self.coerce_output_value(output_value)

    def coerce_output_value(self, output_value: Any) -> str:
        if isinstance(output_value, self.wrapped_cls):
            for name, value in self.values.items():
                if output_value.value == value.value:
                    return name

            raise ValueError(
                f"Invalid value for enum {self.name}: {output_value}"
            )  # pragma: no cover

        return super().coerce_output_value(output_value)

    def parse_value(self, input_value: str, hide_suggestions: bool = False) -> Any:
        return self.coerce_input_value(input_value, hide_suggestions)

    # The optional parameters of the coercion methods depend on the version of
    # graphql-core, so they are passed on unchanged.
    def coerce_input_value(self, input_value: str, *args: Any, **kwargs: Any) -> Any:
        return self.wrapped_cls(
            super().coerce_input_value(input_value, *args, **kwargs)
        )

    def parse_literal(
        self,
        value_node: ValueNode,
        _variables: dict[str, Any] | None = None,
        hide_suggestions: bool = False,
    ) -> Any:
        # Variables are resolved before literals reach the enum type.
        return self.coerce_input_literal(
            cast("ConstValueNode", value_node), hide_suggestions
        )

    def coerce_input_literal(
        self, value_node: ConstValueNode, *args: Any, **kwargs: Any
    ) -> Any:
        return self.wrapped_cls(
            super().coerce_input_literal(value_node, *args, **kwargs)
        )


def get_arguments(
    *,
    field: StrawberryField,
    source: Any,
    info: Info,
    kwargs: Any,
    config: StrawberryConfig,
    scalar_registry: Mapping[object, ScalarWrapper | ScalarDefinition],
) -> tuple[list[Any], dict[str, Any]]:
    type_definition = None
    if info is not None:
        parent_type = getattr(info._raw_info, "parent_type", None)
        if parent_type is not None and hasattr(parent_type, "extensions"):
            type_definition = parent_type.extensions.get(
                GraphQLCoreConverter.DEFINITION_BACKREF
            )
    if type_definition is None and has_object_definition(source):
        type_definition = source.__strawberry_definition__

    kwargs = convert_arguments(
        kwargs,
        field.arguments,
        scalar_registry=scalar_registry,
        config=config,
        info=info,
        type_definition=type_definition,
        origin=field.origin if isinstance(field.origin, type) else None,
    )

    # Let field extensions reshape the converted arguments before the resolver
    # is called (e.g. ``InputMutationExtension`` unpacks its ``input`` object
    # into the resolver's individual keyword arguments). This only runs when
    # conversion succeeds; on the conversion-error path the resolver is never
    # called and the extensions run with the raw arguments instead.
    for extension in field.extensions:
        kwargs = extension.map_arguments(kwargs)

    # the following code allows to omit info and root arguments
    # by inspecting the original resolver arguments,
    # if it asks for self, the source will be passed as first argument
    # if it asks for root or parent, the source will be passed as kwarg
    # if it asks for info, the info will be passed as kwarg

    args = []

    if field.base_resolver:
        if field.base_resolver.self_parameter:
            args.append(source)

        if parent_parameter := field.base_resolver.parent_parameter:
            kwargs[parent_parameter.name] = source

        if root_parameter := field.base_resolver.root_parameter:
            kwargs[root_parameter.name] = source

        if info_parameter := field.base_resolver.info_parameter:
            kwargs[info_parameter.name] = info

    return args, kwargs


class GraphQLCoreConverter:
    # TODO: Make abstract

    # Extension key used to link a GraphQLType back into the Strawberry definition
    DEFINITION_BACKREF = "strawberry-definition"

    def __init__(
        self,
        config: StrawberryConfig,
        scalar_overrides: Mapping[object, ScalarWrapper | ScalarDefinition],
        scalar_map: Mapping[object, ScalarDefinition],
        get_fields: Callable[[StrawberryObjectDefinition], list[StrawberryField]],
        exception_handlers: Iterable[ExceptionHandler[Any]] = (),
    ) -> None:
        self.type_map: dict[str, ConcreteType] = {}
        self.config = config
        self.scalar_registry = self._get_scalar_registry(scalar_overrides, scalar_map)
        self.get_fields = get_fields
        self.exception_handlers = tuple(exception_handlers)
        # Resolving the exception and error types validates each handler, so a
        # misconfigured one fails at schema creation instead of silently never
        # matching.
        self._exception_handler_specs: tuple[
            tuple[tuple[type[Exception], ...], Any, ExceptionHandler[Any]], ...
        ] = tuple(
            (get_exception_types(handler), get_error_type(handler), handler)
            for handler in self.exception_handlers
        )

    def _get_scalar_registry(
        self,
        scalar_overrides: Mapping[object, ScalarWrapper | ScalarDefinition],
        scalar_map: Mapping[object, ScalarDefinition],
    ) -> dict[object, ScalarWrapper | ScalarDefinition]:
        scalar_registry: dict[object, ScalarWrapper | ScalarDefinition] = {
            **DEFAULT_SCALAR_REGISTRY
        }

        global_id_name = "GlobalID" if self.config.relay_use_legacy_global_id else "ID"

        scalar_registry[GlobalID] = scalar(
            name=global_id_name,
            description=GraphQLID.description,
            parse_value=lambda v: v,
            serialize=str,
            specified_by_url="https://relay.dev/graphql/objectidentification.htm",
        )

        if scalar_map:
            scalar_registry.update(scalar_map)

        if scalar_overrides:
            scalar_registry.update(scalar_overrides)

        return scalar_registry

    def from_argument(
        self,
        argument: StrawberryArgument,
        *,
        type_definition: StrawberryObjectDefinition | None = None,
        origin: type | None = None,
    ) -> GraphQLArgument:
        resolved_type = argument.resolve_type(
            type_definition=type_definition,
            origin=origin,
        )
        argument_type = cast(
            "GraphQLInputType", self.from_maybe_optional(resolved_type)
        )
        if argument.is_maybe or isinstance(resolved_type, StrawberryMaybe):
            default_value: Any = Undefined
        else:
            default_value = (
                Undefined
                if argument.default is UNSET
                else self._to_input_value(argument.default, resolved_type)
            )

        return GraphQLArgument(
            type_=argument_type,
            default_value=default_value,
            description=argument.description,
            deprecation_reason=argument.deprecation_reason,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: argument,
            },
        )

    def from_enum(self, enum: StrawberryEnumDefinition) -> CustomGraphQLEnumType:
        enum_name = self.config.name_converter.from_type(enum)

        assert enum_name is not None

        # Don't reevaluate known types
        cached_type = self.type_map.get(enum_name, None)
        if cached_type:
            self.validate_same_type_definition(enum_name, enum, cached_type)
            graphql_enum = cached_type.implementation
            assert isinstance(graphql_enum, CustomGraphQLEnumType)  # For mypy
            return graphql_enum

        graphql_enum = CustomGraphQLEnumType(
            enum=enum,
            name=enum_name,
            values={
                self.config.name_converter.from_enum_value(
                    enum, item
                ): self.from_enum_value(item)
                for item in enum.values
            },
            description=enum.description,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: enum,
            },
        )

        self.type_map[enum_name] = ConcreteType(
            definition=enum, implementation=graphql_enum
        )

        return graphql_enum

    def from_enum_value(self, enum_value: EnumValue) -> GraphQLEnumValue:
        return GraphQLEnumValue(
            enum_value.value,
            deprecation_reason=enum_value.deprecation_reason,
            description=enum_value.description,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: enum_value,
            },
        )

    def from_directive(self, directive: StrawberryDirective) -> GraphQLDirective:
        graphql_arguments = {}

        for argument in directive.arguments:
            argument_name = self.config.name_converter.from_argument(argument)
            graphql_arguments[argument_name] = self.from_argument(argument)

        directive_name = self.config.name_converter.from_type(directive)

        return GraphQLDirective(
            name=directive_name,
            locations=directive.locations,
            args=graphql_arguments,
            description=directive.description,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: directive,
            },
        )

    def from_schema_directive(self, cls: type) -> GraphQLDirective:
        strawberry_directive = cast(
            "StrawberrySchemaDirective",
            cls.__strawberry_directive__,  # type: ignore[attr-defined]
        )

        args: dict[str, GraphQLArgument] = {}
        for field in strawberry_directive.fields:
            default = field.default
            if default is dataclasses.MISSING:
                default = UNSET

            # Attached schema directives are now converted during schema
            # construction instead of only when SDL happens to be printed.
            # Resolve their annotations at the Strawberry boundary so unresolved
            # forward references raise the usual actionable Strawberry error
            # instead of surfacing later as a graphql-core type error.
            field_type = field.resolve_type()
            if field_type is UNRESOLVED:
                raise UnresolvedFieldTypeError(strawberry_directive, field)

            name = self.config.name_converter.get_graphql_name(field)
            args[name] = self.from_argument(
                StrawberryArgument(
                    python_name=field.python_name or field.name,
                    graphql_name=None,
                    type_annotation=StrawberryAnnotation(
                        annotation=field_type,
                    ),
                    default=default,
                )
            )

        return GraphQLDirective(
            name=self.config.name_converter.from_directive(strawberry_directive),
            locations=[
                DirectiveLocation(loc.value) for loc in strawberry_directive.locations
            ],
            args=args,
            is_repeatable=strawberry_directive.repeatable,
            description=strawberry_directive.description,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: strawberry_directive,
            },
        )

    def _validate_pydantic_field(
        self, field: StrawberryField, resolved_type: Any, *, is_input: bool
    ) -> None:
        integration = sys.modules.get("strawberry.pydantic.fields")
        if integration is None:
            # A model can be used without importing Strawberry's integration.
            # Don't import Pydantic for ordinary schemas, or load the new
            # integration for applications using an older supported legacy one.
            pydantic = sys.modules.get("pydantic")
            if pydantic is None:
                return

            if isinstance(resolved_type, LazyType):
                resolved_type = resolved_type.resolve_type()
            if compat.is_scalar(resolved_type, self.scalar_registry):
                return
            if isinstance(resolved_type, (StrawberryList, StrawberryOptional)):
                self._validate_pydantic_field(
                    field, resolved_type.of_type, is_input=is_input
                )
                return
            if isinstance(resolved_type, StrawberryUnion):
                for member in resolved_type.types:
                    self._validate_pydantic_field(field, member, is_input=is_input)
                return
            if not (
                isinstance(resolved_type, type)
                and issubclass(resolved_type, pydantic.BaseModel)
                and tuple(map(int, pydantic.VERSION.split(".")[:2])) >= (2, 11)
            ):
                return

            from strawberry.pydantic import fields

            integration = fields

        integration.validate_field_type(
            field, resolved_type, self.scalar_registry, is_input=is_input
        )

    def from_field(
        self,
        field: StrawberryField,
        *,
        type_definition: StrawberryObjectDefinition | None = None,
    ) -> GraphQLField:
        # self.from_resolver needs to be called before accessing field.type because
        # in there a field extension might want to change the type during its apply
        resolver = self.from_resolver(field)
        resolved_type = field.resolve_type(type_definition=type_definition)

        if _has_maybe(resolved_type):
            # `Maybe` is for inputs: the `Some` would be serialized as its repr
            cls = (
                field.origin
                if isinstance(field.origin, type)
                # the field is one of the type's fields
                else cast("StrawberryObjectDefinition", type_definition).origin
            )
            # e.g. a field inherited from an interface
            definition = get_object_definition(cls)

            raise MaybeFieldOnOutputTypeError(
                field_name=field.python_name,
                cls=cls,
                kind="interface"
                if definition is not None and definition.is_interface
                else "type",
                # the field's annotation wins over the resolver's, so the
                # resolver is only to blame when it returns the `Maybe` itself
                resolver=field.base_resolver._unbound_wrapped_func
                if field.base_resolver is not None
                and _resolver_returns_maybe(field.base_resolver)
                else None,
            )

        self._validate_pydantic_field(field, resolved_type, is_input=False)
        field_type = cast(
            "GraphQLOutputType",
            self.from_maybe_optional(resolved_type),
        )
        subscribe = None

        if field.is_subscription:
            subscribe = resolver
            resolver = lambda event, *_, **__: event  # noqa: E731

        graphql_arguments = {}
        field_origin = field.origin if isinstance(field.origin, type) else None
        for argument in field.arguments:
            argument_name = self.config.name_converter.from_argument(argument)
            graphql_arguments[argument_name] = self.from_argument(
                argument,
                type_definition=type_definition,
                origin=field_origin,
            )

        return GraphQLField(
            type_=field_type,
            args=graphql_arguments,
            resolve=resolver,
            subscribe=subscribe,
            description=field.description,
            deprecation_reason=field.deprecation_reason,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: field,
            },
        )

    def _to_input_value(self, value: Any, type_: StrawberryType | type) -> Any:
        """Convert a default value of `type_` to a GraphQL input value.

        graphql-core expects defaults as GraphQL input values, with dicts keyed by
        GraphQL field names for input types. It uses them for introspection and
        passes them to resolvers when the client omits the value, and Strawberry
        builds the input type from them like from values sent by clients, so each
        request gets its own instance of it. Input types can be given as
        instances, converted with their type's `to_input` hook when it has one,
        or as dicts keyed by GraphQL or python names.
        """
        if isinstance(value, Some):
            value = value.value

        if value is None or value is UNSET:
            return value

        # global IDs are sent as their encoded string
        if isinstance(value, GlobalID):
            return str(value)

        if isinstance(type_, LazyType):
            type_ = type_.resolve_type()

        if isinstance(type_, StrawberryOptional):
            return self._to_input_value(value, type_.of_type)

        if isinstance(type_, StrawberryList) and isinstance(value, (list, tuple)):
            return [self._to_input_value(item, type_.of_type) for item in value]

        if compat.is_scalar(type_, self.scalar_registry):
            return value

        if has_object_definition(type_) and (
            has_object_definition(value) or isinstance(value, Mapping)
        ):
            return self._to_input_object_value(value, type_.__strawberry_definition__)

        return value

    def _to_input_object_value(
        self, value: Any, type_definition: StrawberryObjectDefinition
    ) -> dict[str, Any]:
        python_values: Mapping[str, Any] | None = None

        # e.g. only the fields that were set on the instance
        if type_definition.to_input is not None and has_object_definition(value):
            python_values = type_definition.to_input(value)

        field_values = []

        for field in type_definition.fields:
            graphql_name = self.config.name_converter.from_field(field)

            if python_values is not None:
                field_value = python_values.get(field.python_name, dataclasses.MISSING)
            elif isinstance(value, Mapping):
                field_value = value.get(
                    graphql_name, value.get(field.python_name, dataclasses.MISSING)
                )
            else:
                field_value = getattr(value, field.python_name, dataclasses.MISSING)

            if field_value is not dataclasses.MISSING:
                field_values.append((field, graphql_name, field_value))

        input_value = {}

        for field, graphql_name, field_value in field_values:
            if field_value is UNSET:
                continue

            # a field of a OneOf input type can't be null, so `None` means it isn't set
            if field_value is None and type_definition.is_one_of:
                continue

            field_type = field.resolve_type(type_definition=type_definition)

            # the fields `to_input` returns are all kept, explicit nulls included
            if field_value is None and python_values is None:
                if isinstance(field_type, StrawberryMaybe):
                    # a `Maybe` attribute set to `None` wasn't provided, while
                    # `None` in a dict is an explicit null, like `Some(None)`
                    if not isinstance(value, Mapping):
                        continue
                elif field.default_value is None:
                    # omitting it gives the same value, and keeps the printed
                    # default short
                    continue

            input_value[graphql_name] = self._to_input_value(field_value, field_type)

        return input_value

    def from_input_field(
        self,
        field: StrawberryField,
        *,
        type_definition: StrawberryObjectDefinition | None = None,
    ) -> GraphQLInputField:
        resolved_type = field.resolve_type(type_definition=type_definition)
        self._validate_pydantic_field(field, resolved_type, is_input=True)
        field_type = cast("GraphQLInputType", self.from_maybe_optional(resolved_type))
        default_value: object
        if isinstance(field.type, StrawberryMaybe):
            default_value = Undefined
        elif field.default_value is UNSET or field.default_value is dataclasses.MISSING:
            default_value = Undefined
        else:
            default_value = self._to_input_value(field.default_value, resolved_type)

        return GraphQLInputField(
            type_=field_type,
            default_value=default_value,
            description=field.description,
            deprecation_reason=field.deprecation_reason,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: field,
            },
        )

    def get_graphql_fields(
        self, type_definition: StrawberryObjectDefinition
    ) -> dict[str, GraphQLField]:
        return _get_thunk_mapping(
            type_definition=type_definition,
            name_converter=self.config.name_converter.from_field,
            field_converter=self.from_field,
            get_fields=self.get_fields,
        )

    def get_graphql_input_fields(
        self, type_definition: StrawberryObjectDefinition
    ) -> dict[str, GraphQLInputField]:
        return _get_thunk_mapping(
            type_definition=type_definition,
            name_converter=self.config.name_converter.from_field,
            field_converter=self.from_input_field,
            get_fields=self.get_fields,
        )

    def from_input_object(self, object_type: type) -> GraphQLInputObjectType:
        type_definition = object_type.__strawberry_definition__  # type: ignore

        type_name = self.config.name_converter.from_type(type_definition)

        # Don't reevaluate known types
        cached_type = self.type_map.get(type_name, None)
        if cached_type:
            self.validate_same_type_definition(type_name, type_definition, cached_type)
            graphql_object_type = self.type_map[type_name].implementation
            assert isinstance(graphql_object_type, GraphQLInputObjectType)  # For mypy
            return graphql_object_type

        if type_definition.from_input is None and dataclasses.is_dataclass(object_type):
            self.validate_private_input_fields(type_definition)

        if type_definition.is_input and type_definition.is_one_of:
            self.validate_one_of_fields(type_definition, type_name)

        def check_one_of(value: dict[str, Any]) -> dict[str, Any]:
            if len(value) != 1:
                raise StrawberryInputCoercionError(
                    f"OneOf Input Object '{type_name}' must specify exactly one key."
                )

            first_key, first_value = next(iter(value.items()))

            if first_value is None or first_value is UNSET:
                raise StrawberryInputCoercionError(
                    f"Value for member field '{first_key}' must be non-null"
                )

            return value

        out_type = (
            check_one_of
            if type_definition.is_input and type_definition.is_one_of
            else None
        )

        graphql_object_type = GraphQLInputObjectType(
            name=type_name,
            fields=lambda: self.get_graphql_input_fields(type_definition),
            description=type_definition.description,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: type_definition,
            },
            out_type=out_type,
        )

        self.type_map[type_name] = ConcreteType(
            definition=type_definition, implementation=graphql_object_type
        )

        return graphql_object_type

    @staticmethod
    def validate_private_input_fields(
        type_definition: StrawberryObjectDefinition,
    ) -> None:
        """Check that the input can be constructed without its private fields."""
        cls = type_definition.origin
        public_fields = {
            field.python_name
            for field in type_definition.fields
            if not is_private(field.type)
        }
        for field in dataclasses.fields(cls):
            if field.name in public_fields or not field.init:
                continue

            # A custom constructor may supply the value itself. The signature
            # also accounts for dataclass defaults and default factories.
            parameter = inspect.signature(cls).parameters.get(field.name)
            if (
                parameter is not None
                and parameter.kind
                not in (inspect.Parameter.VAR_KEYWORD, inspect.Parameter.VAR_POSITIONAL)
                and parameter.default is inspect.Parameter.empty
            ):
                raise RequiredPrivateInputFieldError(cls, field.name)

    def validate_one_of_fields(
        self, type_definition: StrawberryObjectDefinition, type_name: str
    ) -> None:
        """Check that clients can set each field of a OneOf input type on its own.

        GraphQL requires them to be nullable and without a default value: a
        default would be filled in when a client sets another field.
        """
        # the fields the type publishes, see `_get_thunk_mapping`, which also
        # reports the ones whose type can't be resolved
        for field in self.get_fields(type_definition):
            if field.type is UNRESOLVED or is_private(field.type):
                continue

            field_type = field.resolve_type(type_definition=type_definition)
            problem: Literal["required", "default"]

            if not isinstance(field_type, StrawberryOptional):
                problem = "required"
            # like the default `from_input_field` publishes
            elif not isinstance(field.type, StrawberryMaybe) and (
                field.default_value is not UNSET
                and field.default_value is not dataclasses.MISSING
            ):
                problem = "default"
            else:
                continue

            raise InvalidOneOfInputFieldError(
                field_name=field.python_name,
                # e.g. a field inherited from another class
                cls=field.origin
                if isinstance(field.origin, type)
                else type_definition.origin,
                type_name=type_name,
                problem=problem,
            )

    def from_interface(
        self, interface: StrawberryObjectDefinition
    ) -> GraphQLInterfaceType:
        interface_name = self.config.name_converter.from_type(interface)

        # Don't re-evaluate known types
        cached_type = self.type_map.get(interface_name, None)
        if cached_type:
            self.validate_same_type_definition(interface_name, interface, cached_type)
            graphql_interface = cached_type.implementation
            assert isinstance(graphql_interface, GraphQLInterfaceType)  # For mypy
            return graphql_interface

        def _get_resolve_type() -> Callable[
            [Any, GraphQLResolveInfo, GraphQLAbstractType],
            Awaitable[str | None] | str | None,
        ]:
            if interface.resolve_type:
                return interface.resolve_type

            def resolve_type(
                obj: Any, info: GraphQLResolveInfo, abstract_type: GraphQLAbstractType
            ) -> Awaitable[str | None] | str | None:
                possible_types = info.schema.get_possible_types(abstract_type)
                cast_type_name = get_cast_type_name(
                    obj, possible_types, self.type_map, info.field_name
                )
                if cast_type_name is not None:
                    return cast_type_name

                if isinstance(obj, interface.origin):
                    definition = get_object_definition(obj, strict=True)
                    if not definition.is_graphql_generic:
                        return self.config.name_converter.from_type(definition)

                    return resolve_specialization(
                        obj, [self.type_map[t.name] for t in possible_types], info
                    )

                # Revert to calling is_type_of for cases where a direct subclass
                # of the interface is not returned (i.e. an ORM object)
                return default_type_resolver(obj, info, abstract_type)

            return resolve_type

        graphql_interface = GraphQLInterfaceType(
            name=interface_name,
            fields=lambda: self.get_graphql_fields(interface),
            interfaces=list(map(self.from_interface, interface.interfaces)),
            description=interface.description,
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: interface,
            },
            resolve_type=_get_resolve_type(),
        )

        self.type_map[interface_name] = ConcreteType(
            definition=interface, implementation=graphql_interface
        )

        return graphql_interface

    def from_list(self, type_: StrawberryList) -> GraphQLList:
        of_type = self.from_maybe_optional(type_.of_type)

        return GraphQLList(of_type)

    def from_object(self, object_type: StrawberryObjectDefinition) -> GraphQLObjectType:
        # TODO: Use StrawberryObjectType when it's implemented in another PR
        object_type_name = self.config.name_converter.from_type(object_type)

        # Don't reevaluate known types
        cached_type = self.type_map.get(object_type_name, None)
        if cached_type:
            self.validate_same_type_definition(
                object_type_name, object_type, cached_type
            )
            graphql_object_type = cached_type.implementation
            assert isinstance(graphql_object_type, GraphQLObjectType)  # For mypy
            return graphql_object_type

        def _get_is_type_of() -> Callable[[Any, GraphQLResolveInfo], bool] | None:
            if object_type.is_type_of:
                return object_type.is_type_of

            if not object_type.interfaces:
                return None

            # this allows returning interfaces types as well as the actual object type
            # this is useful in combination with `resolve_type` in interfaces
            possible_types = (
                *tuple(interface.origin for interface in object_type.interfaces),
                object_type.origin,
            )

            # objects can be cast to a generic type, like `strawberry.cast(Edge, row)`,
            # to return them as one of its specializations
            possible_cast_types = (
                (
                    object_type.origin,
                    object_type.concrete_of.origin,
                    object_type._specialization,
                )
                if object_type.concrete_of
                else (object_type.origin,)
            )
            interface_origins = possible_types[:-1]

            def is_type_of(obj: Any, _info: GraphQLResolveInfo) -> bool:
                if (type_cast := get_strawberry_type_cast(obj)) is not None:
                    if type_cast in possible_cast_types:
                        return True

                    # a cast to one of the type's interfaces names no object
                    # type, so the object is checked like one that isn't cast,
                    # instead of matching every type implementing the interface
                    if type_cast not in interface_origins:
                        return False

                if object_type.concrete_of and (
                    has_object_definition(obj)
                    and obj.__strawberry_definition__.origin
                    is object_type.concrete_of.origin
                ):
                    return True

                return isinstance(obj, possible_types)

            return is_type_of

        graphql_object_type = GraphQLObjectType(
            name=object_type_name,
            fields=lambda: self.get_graphql_fields(object_type),
            interfaces=list(map(self.from_interface, object_type.interfaces)),
            description=object_type.description,
            is_type_of=_get_is_type_of(),
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: object_type,
            },
        )

        self.type_map[object_type_name] = ConcreteType(
            definition=object_type, implementation=graphql_object_type
        )

        return graphql_object_type

    def _get_field_exception_handlers(
        self, field: StrawberryField
    ) -> tuple[tuple[tuple[type[Exception], ...], ExceptionHandler[Any]], ...]:
        """Handlers that can apply to ``field``, resolved once at build time.

        Each entry pairs a handler with its pre-computed exception-type tuple so
        the request path only needs an ``isinstance`` check. Subscriptions never
        convert exceptions into union results.
        """
        if not self._exception_handler_specs or field.is_subscription:
            return ()

        return tuple(
            (exception_types, handler)
            for exception_types, error_type, handler in self._exception_handler_specs
            if field_contains_type(field, error_type)
        )

    def from_resolver(
        self, field: StrawberryField
    ) -> Callable:  # TODO: Take StrawberryResolver
        field.default_resolver = self.config.default_resolver

        # Apply field extensions before anything reads ``field.type``. An
        # extension's ``apply`` may change the return type (for example widening
        # ``Success`` to ``Success | ErrorPayload``), and both the
        # exception-handler matching below and the SDL type resolved by
        # ``from_field`` must see that final type — otherwise a handler whose
        # error type the extension just added would be silently skipped.
        had_resolver = field.base_resolver is not None
        for extension in field.extensions:
            extension.apply(field)

        if not had_resolver and field.base_resolver is not None:
            field._resolver_from_extension = True

        # Handlers whose ``error_type`` is part of this field's return union,
        # computed once at schema-build time. ``field_contains_type`` only
        # depends on the field type and the handler, so the request path is left
        # with the cheap ``isinstance`` check below. When this is empty (no
        # handler can ever apply — including for subscriptions) the resolver
        # takes the pre-feature fast paths, so existing schemas pay no overhead.
        field_exception_handlers = self._get_field_exception_handlers(field)

        if field.is_basic_field and not field_exception_handlers:

            def _get_basic_result(_source: Any, *args: str, **kwargs: Any) -> Any:
                # Call `get_result` without an info object or any args or
                # kwargs because this is a basic field with no resolver.
                return field.get_result(_source, info=None, args=[], kwargs={})

            _get_basic_result._is_default = True  # type: ignore

            return _get_basic_result

        def _strawberry_info_from_graphql(info: GraphQLResolveInfo) -> Info:
            return self.config.info_class(
                _raw_info=info,
                _field=field,
            )

        def _get_result(
            _source: Any,
            info: Info,
            field_args: list[Any],
            field_kwargs: dict[str, Any],
        ) -> Any:
            return field.get_result(
                _source, info=info, args=field_args, kwargs=field_kwargs
            )

        def _find_handler(exc: Exception) -> ExceptionHandler[Any] | None:
            for exception_types, handler in field_exception_handlers:
                if isinstance(exc, exception_types):
                    return handler

            return None

        def _handle_exception(exc: Exception, info: Info) -> Any:
            handler = _find_handler(exc)
            if handler is None:
                return UNHANDLED

            return handler.handle(exc, field=field, info=info)

        def _deliver_handled(handled: Any, exc: Exception) -> Any:
            # Deliver a handler result with the same sync/async shape the
            # resolver would have produced. The outer async resolver awaits the
            # result below, which is also where an async ``handle`` implementation
            # is awaited.
            #
            # A handler may decline an individual exception by returning ``None``
            # (or an awaitable resolving to ``None``). Declining re-raises the
            # original exception so it propagates as a normal GraphQL error,
            # exactly as if no handler had matched.
            if field.is_async:

                async def _resolve_handled() -> Any:
                    resolved = await await_maybe(handled)
                    if resolved is None:
                        raise exc
                    return resolved

                return _resolve_handled()

            if handled is None:
                raise exc

            return handled

        def _call_with_exception_handling(
            info: Info, get_result: Callable[[], Any]
        ) -> Any:
            try:
                result = get_result()
            except Exception as exc:
                handled = _handle_exception(exc, info)
                if handled is UNHANDLED:
                    raise
                return _deliver_handled(handled, exc)

            if inspect.isawaitable(result):

                async def await_result(result: Any) -> Any:
                    try:
                        return await result
                    except Exception as exc:
                        handled = _handle_exception(exc, info)
                        if handled is UNHANDLED:
                            raise
                        # A handler may decline by returning ``None`` (or an
                        # awaitable resolving to ``None``); re-raise the original
                        # exception so it propagates as a normal GraphQL error.
                        resolved = await await_maybe(handled)
                        if resolved is None:
                            raise
                        return resolved

                return await_result(result)

            return result

        def wrap_field_extensions() -> Callable[..., Any]:
            """Wrap the provided field resolver with the middleware."""
            # ``extension.apply`` already ran at the top of ``from_resolver`` so
            # that type-changing extensions are reflected before handlers are
            # matched; here we only need to build the resolver chain.
            extension_functions = build_field_extension_resolvers(field)

            def extension_resolver(
                _source: Any,
                info: Info,
                **kwargs: Any,
            ) -> Any:
                # parse field arguments into Strawberry input types and convert
                # field names to Python equivalents
                field_args, field_kwargs = get_arguments(
                    field=field,
                    source=_source,
                    info=info,
                    kwargs=kwargs,
                    config=self.config,
                    scalar_registry=self.scalar_registry,
                )

                resolver_requested_info = False
                if "info" in field_kwargs:
                    resolver_requested_info = True
                    # remove info from field_kwargs because we're passing it
                    # explicitly to the extensions
                    field_kwargs.pop("info")

                # `_get_result` expects `field_args` and `field_kwargs` as
                # separate arguments so we have to wrap the function so that we
                # can pass them in
                def wrapped_get_result(_source: Any, info: Info, **kwargs: Any) -> Any:
                    # if the resolver function requested the info object
                    # then put it back in the kwargs dictionary
                    if resolver_requested_info:
                        kwargs["info"] = info

                    return _get_result(
                        _source,
                        info,
                        field_args=field_args,
                        field_kwargs=kwargs,
                    )

                # combine all the extension resolvers
                return reduce(
                    lambda chained_fn, next_fn: partial(next_fn, chained_fn),
                    extension_functions,
                    wrapped_get_result,
                )(_source, info, **field_kwargs)

            return extension_resolver

        _get_result_with_extensions = wrap_field_extensions()

        def _resolver(_source: Any, info: GraphQLResolveInfo, **kwargs: Any) -> Any:
            strawberry_info = _strawberry_info_from_graphql(info)

            if not field_exception_handlers:
                return _get_result_with_extensions(
                    _source,
                    strawberry_info,
                    **kwargs,
                )

            return _call_with_exception_handling(
                strawberry_info,
                lambda: _get_result_with_extensions(
                    _source,
                    strawberry_info,
                    **kwargs,
                ),
            )

        async def _async_resolver(
            _source: Any, info: GraphQLResolveInfo, **kwargs: Any
        ) -> Any:
            strawberry_info = _strawberry_info_from_graphql(info)

            if not field_exception_handlers:
                return await await_maybe(
                    _get_result_with_extensions(
                        _source,
                        strawberry_info,
                        **kwargs,
                    )
                )

            return await await_maybe(
                _call_with_exception_handling(
                    strawberry_info,
                    lambda: _get_result_with_extensions(
                        _source,
                        strawberry_info,
                        **kwargs,
                    ),
                )
            )

        if field.is_async:
            _async_resolver._is_default = not field.base_resolver  # type: ignore
            return _async_resolver
        _resolver._is_default = not field.base_resolver  # type: ignore
        return _resolver

    def from_scalar(self, scalar: type) -> GraphQLScalarType:
        from strawberry.relay.types import GlobalID

        if not self.config.relay_use_legacy_global_id and scalar is GlobalID:
            from strawberry import ID

            return self.from_scalar(ID)

        scalar_definition: ScalarDefinition

        if scalar not in self.scalar_registry:
            origin = typing.get_origin(scalar)
            if origin is not None and origin in self.scalar_registry:
                scalar = origin

        if scalar in self.scalar_registry:
            _scalar_definition = self.scalar_registry[scalar]
            # TODO: check why we need the cast and we are not trying with getattr first
            if isinstance(_scalar_definition, ScalarWrapper):
                scalar_definition = _scalar_definition._scalar_definition
            else:
                scalar_definition = _scalar_definition
        else:
            scalar_definition = scalar._scalar_definition  # type: ignore[attr-defined]

        scalar_name = self.config.name_converter.from_type(scalar_definition)

        if scalar_name not in self.type_map:
            implementation = (
                scalar_definition.implementation
                if scalar_definition.implementation is not None
                else _make_scalar_type(scalar_definition)
            )

            self.type_map[scalar_name] = ConcreteType(
                definition=scalar_definition, implementation=implementation
            )
        else:
            other_definition = self.type_map[scalar_name].definition

            # TODO: the other definition might not be a scalar, we should
            # handle this case better, since right now we assume it is a scalar

            if other_definition != scalar_definition:
                other_definition = cast("ScalarDefinition", other_definition)

                raise ScalarAlreadyRegisteredError(scalar_definition, other_definition)

            implementation = cast(
                "GraphQLScalarType", self.type_map[scalar_name].implementation
            )

        return implementation

    def from_maybe_optional(
        self, type_: StrawberryType | type
    ) -> GraphQLNullableType | GraphQLNonNull:
        NoneType = type(None)
        if type_ is None or type_ is NoneType:
            return self.from_type(type_)
        if isinstance(type_, StrawberryMaybe):
            # StrawberryMaybe should always generate optional types
            # because Maybe[T] = Union[Some[T], None] (field can be absent)
            # But we need to handle the case where of_type is itself optional
            if isinstance(type_.of_type, StrawberryOptional):
                return self.from_type(type_.of_type.of_type)
            return self.from_type(type_.of_type)
        if isinstance(type_, StrawberryOptional):
            return self.from_type(type_.of_type)
        return GraphQLNonNull(self.from_type(type_))

    def from_type(self, type_: StrawberryType | type) -> GraphQLNullableType:
        if compat.is_scalar(type_, self.scalar_registry):
            return self.from_scalar(type_)

        # Every type used in the schema is converted here, so this covers fields,
        # arguments, union members, lazy types and `Schema(types=[...])`
        check_is_not_undecorated_subclass(type_)

        if compat.is_graphql_generic(type_):
            raise MissingTypesForGenericError(type_)

        if isinstance(type_, StrawberryEnumDefinition):
            return self.from_enum(type_)
        if compat.is_input_type(type_):  # TODO: Replace with StrawberryInputObject
            return self.from_input_object(type_)
        if isinstance(type_, StrawberryList):
            return self.from_list(type_)
        if compat.is_interface_type(type_):  # TODO: Replace with StrawberryInterface
            type_definition: StrawberryObjectDefinition = (
                type_.__strawberry_definition__  # type: ignore
            )
            return self.from_interface(type_definition)
        if has_object_definition(type_):
            return self.from_object(type_.__strawberry_definition__)
        if has_enum_definition(type_):
            enum_definition: StrawberryEnumDefinition = type_.__strawberry_definition__
            return self.from_enum(enum_definition)
        if isinstance(type_, StrawberryObjectDefinition):
            return self.from_object(type_)
        if isinstance(type_, StrawberryUnion):
            return self.from_union(type_)
        if isinstance(type_, LazyType):
            resolved = type_.resolve_type()
            # If the resolved type is an Annotated type (e.g., a union defined with
            # the new syntax), run it through StrawberryAnnotation to properly
            # resolve it. This ensures unions get their type_annotations populated.
            if typing.get_origin(resolved) is Annotated:
                return self.from_type(StrawberryAnnotation(resolved).resolve())
            return self.from_type(resolved)
        raise TypeError(f"Unexpected type '{type_}'")

    def from_union(self, union: StrawberryUnion) -> GraphQLUnionType:
        union_name = self.config.name_converter.from_type(union)

        for type_ in union.types:
            # This check also occurs in the Annotation resolving, but because of
            # TypeVars, Annotations, LazyTypes, etc it can't perfectly detect issues at
            # that stage
            if not StrawberryUnion.is_valid_union_type(type_):
                raise InvalidUnionTypeError(union_name, type_, union_definition=union)

        graphql_types: list[GraphQLObjectType] = []

        for type_ in union.types:
            graphql_type = self.from_type(type_)

            if isinstance(graphql_type, GraphQLInputObjectType):
                raise InvalidTypeInputForUnion(graphql_type)
            assert isinstance(graphql_type, (GraphQLObjectType, GraphQLUnionType))

            # If the graphql_type is a GraphQLUnionType, merge its child types
            if isinstance(graphql_type, GraphQLUnionType):
                # Add the child types of the GraphQLUnionType to the list of graphql_types,
                # filter out any duplicates
                for child_type in graphql_type.types:
                    if child_type not in graphql_types:
                        graphql_types.append(child_type)
            else:
                graphql_types.append(graphql_type)

        # Don't re-evaluate known types. The types of the union are converted
        # first, so that a type with the same name as one in the known union
        # raises an error instead of being silently replaced
        if union_name in self.type_map:
            graphql_union = self.type_map[union_name].implementation
            assert isinstance(graphql_union, GraphQLUnionType)  # For mypy

            # e.g. an explicitly named union with the name generated for another
            if not self.config._unsafe_disable_same_type_validation and {
                type_.name for type_ in graphql_union.types
            } != {type_.name for type_ in graphql_types}:
                raise DuplicatedTypeName(None, None, union_name)

            # Two accepted forms (e.g. an inferred union and an explicitly
            # named one) can resolve to the same GraphQL union while carrying
            # different `print_definition` values. Reconcile them instead of
            # letting registration order decide: hidden wins here, and the
            # printer still prints the union when a visible type reaches it.
            # Keep the reconciled value on a converter-local copy: the cached
            # definition can be the very object an annotation resolved to, so
            # mutating it would leak this schema's visibility into later
            # schemas built from the same annotation.
            cached_definition = self.type_map[union_name].definition
            if isinstance(cached_definition, StrawberryUnion):
                reconciled = (
                    cached_definition.print_definition and union.print_definition
                )
                if reconciled != cached_definition.print_definition:
                    definition = StrawberryUnion(
                        name=cached_definition.graphql_name,
                        type_annotations=cached_definition.type_annotations,
                        description=cached_definition.description,
                        directives=cached_definition.directives,
                        print_definition=reconciled,
                    )
                    definition.concrete_of = cached_definition.concrete_of
                    definition._source_file = cached_definition._source_file
                    definition._source_line = cached_definition._source_line
                    graphql_union.extensions[
                        GraphQLCoreConverter.DEFINITION_BACKREF
                    ] = definition
                    self.type_map[union_name] = ConcreteType(
                        definition=definition, implementation=graphql_union
                    )

            return graphql_union

        graphql_union = GraphQLUnionType(
            name=union_name,
            types=graphql_types,
            description=union.description,
            resolve_type=union.get_type_resolver(self.type_map),
            extensions={
                GraphQLCoreConverter.DEFINITION_BACKREF: union,
            },
        )

        self.type_map[union_name] = ConcreteType(
            definition=union, implementation=graphql_union
        )

        return graphql_union

    def _get_is_type_of(
        self,
        object_type: StrawberryObjectDefinition,
    ) -> Callable[[Any, GraphQLResolveInfo], bool] | None:
        if object_type.is_type_of:
            return object_type.is_type_of

        if object_type.interfaces:

            def is_type_of(obj: Any, _info: GraphQLResolveInfo) -> bool:
                if (type_cast := get_strawberry_type_cast(obj)) is not None:
                    return type_cast is object_type.origin

                if object_type.concrete_of and (
                    has_object_definition(obj)
                    and obj.__strawberry_definition__.origin
                    is object_type.concrete_of.origin
                ):
                    return True

                return isinstance(obj, object_type.origin)

            return is_type_of

        return None

    def validate_same_type_definition(
        self, name: str, type_definition: StrawberryType, cached_type: ConcreteType
    ) -> None:
        # Skip validation if _unsafe_disable_same_type_validation is True
        if (
            self.config._unsafe_disable_same_type_validation
            or cached_type.definition == type_definition
        ):
            return

        # otherwise we need to check if we are dealing with different instances
        # of the same type generic type. This happens when using the same generic
        # type in different places in the schema, like in the following example:

        # >>> @strawberry.type
        # >>> class A(Generic[T]):
        # >>>     a: T

        # >>> @strawberry.type
        # >>> class Query:
        # >>>     first: A[int]
        # >>>     second: A[int]

        # in theory we won't ever have duplicated definitions for the same generic,
        # but we are doing the check in an exhaustive way just in case we missed
        # something.

        # we only do this check for TypeDefinitions, as they are the only ones
        # that can be generic.
        # of they are of the same generic type, we need to check if the type
        # var map is the same, in that case we can return

        first_type_definition = cached_type.definition
        second_type_definition = type_definition

        if is_same_type_definition(
            first_type_definition,
            second_type_definition,
        ):
            return

        if isinstance(second_type_definition, StrawberryObjectDefinition):
            first_origin = second_type_definition.origin
        elif isinstance(second_type_definition, StrawberryEnumDefinition):
            first_origin = second_type_definition.wrapped_cls
        else:
            first_origin = None

        if isinstance(first_type_definition, StrawberryObjectDefinition):
            second_origin = first_type_definition.origin
        elif isinstance(first_type_definition, StrawberryEnumDefinition):
            second_origin = first_type_definition.wrapped_cls
        else:
            second_origin = None

        raise DuplicatedTypeName(first_origin, second_origin, name)


__all__ = ["GraphQLCoreConverter"]
