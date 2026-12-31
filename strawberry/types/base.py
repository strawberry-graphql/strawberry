from __future__ import annotations

import dataclasses
import functools
import math
from abc import ABC, abstractmethod
from collections.abc import AsyncIterable, AsyncIterator, Iterable, Iterator, Mapping
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    Generic,
    Literal,
    NamedTuple,
    Self,
    TypeGuard,
    TypeVar,
    cast,
    get_args,
    get_origin,
    overload,
)
from typing_extensions import Protocol
from uuid import UUID

from strawberry.scalars import ID, JSON
from strawberry.types.lazy_type import LazyType
from strawberry.utils.inspect import (
    get_generic_arguments,
    get_specialized_type_var_map,
)
from strawberry.utils.typing import is_concrete_generic
from strawberry.utils.typing import is_generic as is_type_generic

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from graphql import GraphQLAbstractType, GraphQLObjectType, GraphQLResolveInfo

    from strawberry.schema.types.concrete_type import ConcreteType
    from strawberry.types.arguments import InputContext
    from strawberry.types.field import StrawberryField


class StrawberryType(ABC):
    """The base class for all types that Strawberry uses.

    Every type that is decorated by strawberry should have a dunder
    `__strawberry_definition__` with an instance of a StrawberryType that contains
    the parsed information that strawberry created.

    NOTE: ATM this is only true for @type @interface @input follow
    https://github.com/strawberry-graphql/strawberry/issues/2841 to see progress.
    """

    @property
    def type_params(self) -> list[TypeVar]:
        return []

    @property
    def is_one_of(self) -> bool:
        return False

    @abstractmethod
    def copy_with(
        self,
        type_var_map: Mapping[
            str, StrawberryType | type[WithStrawberryObjectDefinition]
        ],
    ) -> StrawberryType | type[WithStrawberryObjectDefinition]:
        raise NotImplementedError

    @property
    @abstractmethod
    def is_graphql_generic(self) -> bool:
        raise NotImplementedError

    def has_generic(self, type_var: TypeVar) -> bool:
        return False

    def __eq__(self, other: object) -> bool:
        from strawberry.annotation import StrawberryAnnotation

        if isinstance(other, StrawberryType):
            return self is other

        if isinstance(other, StrawberryAnnotation):
            return self == other.resolve()

        # This could be simplified if StrawberryAnnotation.resolve() always returned
        # a StrawberryType
        resolved = StrawberryAnnotation(other).resolve()
        if isinstance(resolved, StrawberryType):
            return self == resolved
        return NotImplemented

    def __hash__(self) -> int:
        # TODO: Is this a bad idea? __eq__ objects are supposed to have the same hash
        return id(self)


class StrawberryContainer(StrawberryType):
    def __init__(
        self, of_type: StrawberryType | type[WithStrawberryObjectDefinition] | type
    ) -> None:
        self.of_type = of_type

    def __hash__(self) -> int:
        return hash((self.__class__, self.of_type))

    def __eq__(self, other: object) -> bool:
        if isinstance(other, StrawberryType):
            if isinstance(other, StrawberryContainer):
                return self.of_type == other.of_type
            return False

        return super().__eq__(other)

    @property
    def type_params(self) -> list[TypeVar]:
        if has_object_definition(self.of_type):
            parameters = getattr(self.of_type, "__parameters__", None)

            return list(parameters) if parameters else []

        if isinstance(self.of_type, StrawberryType):
            return self.of_type.type_params

        return []

    def copy_with(
        self,
        type_var_map: Mapping[
            str, StrawberryType | type[WithStrawberryObjectDefinition]
        ],
    ) -> Self:
        of_type_copy = self.of_type

        if has_object_definition(self.of_type):
            type_definition = self.of_type.__strawberry_definition__

            if type_definition.is_graphql_generic:
                of_type_copy = copy_object_type_with(self.of_type, type_var_map)

        elif (
            isinstance(self.of_type, StrawberryType) and self.of_type.is_graphql_generic
        ):
            of_type_copy = self.of_type.copy_with(type_var_map)

        if get_origin(of_type_copy) is Annotated:
            from strawberry.annotation import StrawberryAnnotation

            of_type_copy = StrawberryAnnotation(of_type_copy).resolve()

        return type(self)(of_type_copy)

    @property
    def is_graphql_generic(self) -> bool:
        from strawberry.schema.compat import is_graphql_generic

        type_ = self.of_type

        return is_graphql_generic(type_)

    def has_generic(self, type_var: TypeVar) -> bool:
        if isinstance(self.of_type, StrawberryType):
            return self.of_type.has_generic(type_var)
        return False


class StrawberryList(StrawberryContainer): ...


class StrawberryOptional(StrawberryContainer):
    def __init__(
        self,
        of_type: StrawberryType | type[WithStrawberryObjectDefinition] | type,
    ) -> None:
        super().__init__(of_type)


class StrawberryMaybe(StrawberryOptional):
    pass


class StrawberryTypeVar(StrawberryType):
    def __init__(self, type_var: TypeVar) -> None:
        self.type_var = type_var

    def copy_with(
        self, type_var_map: Mapping[str, StrawberryType | type]
    ) -> StrawberryType | type:
        return type_var_map[self.type_var.__name__]

    @property
    def is_graphql_generic(self) -> bool:
        return True

    def has_generic(self, type_var: TypeVar) -> bool:
        return self.type_var == type_var

    @property
    def type_params(self) -> list[TypeVar]:
        return [self.type_var]

    def __eq__(self, other: object) -> bool:
        if isinstance(other, StrawberryTypeVar):
            return self.type_var == other.type_var
        if isinstance(other, TypeVar):
            return self.type_var == other

        return super().__eq__(other)

    def __hash__(self) -> int:
        return hash(self.type_var)


StrawberryDefinitionType = TypeVar("StrawberryDefinitionType")


class WithStrawberryDefinition(Protocol, Generic[StrawberryDefinitionType]):
    __strawberry_definition__: ClassVar[StrawberryDefinitionType]


WithStrawberryObjectDefinition = WithStrawberryDefinition["StrawberryObjectDefinition"]


def has_strawberry_definition(
    obj: Any,
) -> TypeGuard[type[WithStrawberryDefinition]]:
    if hasattr(obj, "__strawberry_definition__"):
        return True

    # TODO: Generics remove dunder members here, so we inject it here.
    #  Would be better to avoid it somehow.
    # https://github.com/python/cpython/blob/3a314f7c3df0dd7c37da7d12b827f169ee60e1ea/Lib/typing.py#L1152
    if is_concrete_generic(obj):
        concrete = obj.__origin__
        if hasattr(concrete, "__strawberry_definition__"):
            obj.__strawberry_definition__ = concrete.__strawberry_definition__
            return True

    return False


def has_object_definition(obj: Any) -> TypeGuard[type[WithStrawberryObjectDefinition]]:
    if has_strawberry_definition(obj):
        return isinstance(obj.__strawberry_definition__, StrawberryObjectDefinition)

    return False


@overload
def get_object_definition(
    obj: Any,
    *,
    strict: Literal[True],
) -> StrawberryObjectDefinition: ...


@overload
def get_object_definition(
    obj: Any,
    *,
    strict: bool = False,
) -> StrawberryObjectDefinition | None: ...


def get_object_definition(
    obj: Any,
    *,
    strict: bool = False,
) -> StrawberryObjectDefinition | None:
    definition = obj.__strawberry_definition__ if has_object_definition(obj) else None
    if strict and definition is None:
        raise TypeError(f"{obj!r} does not have a StrawberryObjectDefinition")

    return definition


def _check_type_argument_has_no_field(
    cls: type, generic: type, parameter: TypeVar, argument: object
) -> None:
    """Fail when a type argument carries a `strawberry.field()`.

    The options of a `strawberry.field()` in an `Annotated` alias given to a
    type parameter, like `Setting[StaffOnlyStr]`, configure no field, so they
    would silently be ignored.
    """
    from strawberry.exceptions import InvalidStrawberryFieldAnnotationError
    from strawberry.types.field import _contains_strawberry_field

    if _contains_strawberry_field(argument, at_field_annotation_root=False):
        raise InvalidStrawberryFieldAnnotationError(
            parameter.__name__, cls, generic=generic
        )


def copy_object_type_with(
    type_: type[WithStrawberryObjectDefinition],
    type_var_map: Mapping[str, StrawberryType | type],
) -> type[WithStrawberryObjectDefinition]:
    """Return the specialization of the generic object type `type_` for `type_var_map`.

    `type_var_map` has the arguments of the type parameters of the generic
    type using `type_` in one of its fields. When `type_` is an alias with
    type parameters of that type, like `Edge[U]` in `edges: list[Edge[U]]`,
    they're replaced with their arguments, which are then given to the type
    parameters of `Edge`, as they can have other names, like `T`, or be in
    another order.
    """
    from strawberry.annotation import StrawberryAnnotation

    origin = get_origin(type_)

    if origin is not None:
        arguments: list[StrawberryType | type] = []

        for argument in get_args(type_):
            resolved = StrawberryAnnotation(argument).resolve()

            if has_object_definition(resolved):
                if resolved.__strawberry_definition__.is_graphql_generic:
                    resolved = copy_object_type_with(resolved, type_var_map)
            elif isinstance(resolved, StrawberryType) and resolved.is_graphql_generic:
                resolved = resolved.copy_with(type_var_map)

            arguments.append(resolved)

        type_var_map = dict(
            zip(
                (parameter.__name__ for parameter in origin.__parameters__),
                arguments,
                strict=True,
            )
        )

    return type_.__strawberry_definition__.copy_with(type_var_map)


def check_is_not_undecorated_subclass(type_: object) -> None:
    """Raise if `type_` only inherits its object definition from a base class.

    Python inherits `__strawberry_definition__`, so an undecorated subclass of a
    Strawberry type passes `has_object_definition`, and would be published as its
    parent type. This is meant for types used in the schema (annotations, root
    types, `types=[...]`), not for runtime values: resolvers can return instances
    of undecorated subclasses of the type they're annotated with.

    Generic aliases like `Edge[int]` aren't classes, so they're left alone, and
    the classes they're resolved to have their own definition.
    """
    if not isinstance(type_, type):
        return

    # Reading a descriptor may give an integration's subclass its own definition.
    definition = get_object_definition(type_)
    if definition is None or definition.origin is type_:
        return

    from strawberry.exceptions import UndecoratedSubclassError

    raise UndecoratedSubclassError(type_, definition.origin, definition)


NO_MATCH = math.inf
"""The distance of a value to a type it definitely doesn't belong to."""


class _Match(NamedTuple):
    """How close an object is to a type it can be of, the smallest is the closest.

    An object naming the type, as an instance of its class or one created from
    the specialization, like `Page[Article](...)`, is closer than one that is
    only known by the values of its generic fields. Among those, the fewer
    values that say nothing the closer, e.g. a `str` is closer to `Box[str]`,
    which it's compared with, than to `Box[strawberry.ID]`, which accepts any
    value. Then comes the number of classes between the values and the type
    arguments.
    """

    undeclared: bool
    undecided: int
    distance: int


_NOT_LISTS = (str, bytes, bytearray, memoryview, Mapping)
"""The iterables that aren't the value of a list field, as in GraphQL-core."""

_DECLARED = _Match(undeclared=False, undecided=0, distance=0)
_EXACT_VALUES = _Match(undeclared=True, undecided=0, distance=0)


def _subclass_distance(cls: type, base: type) -> int:
    """How far `base` is from `cls` in its MRO, 0 when they're the same class.

    A virtual subclass, registered on an ABC, is further than any real base.
    """
    try:
        return cls.__mro__.index(base)
    except ValueError:
        return len(cls.__mro__)


def _is_untyped_object(value: object) -> bool:
    """An untyped row can stand in for an object, unlike a scalar or collection."""
    return value is not None and not isinstance(
        value,
        (str, bytes, int, float, UUID, Mapping, list, tuple, Iterator, AsyncIterator),
    )


def _holds_object(expected: StrawberryType | type, value: object) -> bool:
    """Whether inferring a scalar would treat an object as its serialized value."""
    from strawberry.types.cast import get_strawberry_type_cast

    if has_object_definition(value) or get_strawberry_type_cast(value) is not None:
        return True

    if isinstance(value, (list, tuple)):
        return any(_holds_object(expected, item) for item in value)

    # An ORM row has no Strawberry definition. ID would stringify it and
    # JSON would pass it through unchanged. Neither is evidence for choosing
    # the scalar over an object type. Leave iterators untouched.
    return (expected is ID or expected is JSON) and _is_untyped_object(value)


def _type_argument_distance(
    expected: StrawberryType | type, value: object, *, allow_untyped: bool
) -> float | None:
    """How far `value` is from `expected`, the type argument of a specialization.

    It's 0 when the value is exactly of that type, grows with the number of
    classes between its class and the type, and is `NO_MATCH` when the value
    belongs to another type. It's `None` when the value says nothing about
    its type: `None`, an empty list, or a value of a type the comparison
    can't check, like a custom scalar. Objects of a Strawberry type are never
    the value of a scalar, so they're `NO_MATCH` for one.
    """
    # these modules import this one
    from strawberry.types.cast import get_strawberry_type_cast
    from strawberry.types.enum import StrawberryEnumDefinition, has_enum_definition
    from strawberry.types.union import StrawberryUnion

    if isinstance(expected, LazyType):
        expected = expected.resolve_type()

    if isinstance(expected, StrawberryOptional):
        if value is None:
            return None

        return _type_argument_distance(
            expected.of_type, value, allow_untyped=allow_untyped
        )

    if isinstance(expected, StrawberryList):
        if not isinstance(value, (list, tuple)):
            # a string or a mapping is never served as a list
            if isinstance(value, _NOT_LISTS) or not isinstance(
                value, (Iterable, AsyncIterable)
            ):
                return NO_MATCH

            # an iterator can't be looked at without consuming it
            return None

        # An exact match for one item can be too narrow for the next.
        # Keep the worst distance so the length of a list doesn't give it
        # more weight than the other generic fields.
        distance = None
        for item in value:
            item_distance = _type_argument_distance(
                expected.of_type, item, allow_untyped=allow_untyped
            )
            if item_distance == NO_MATCH:
                return NO_MATCH
            if item_distance is not None:
                distance = max(distance or 0, item_distance)

        return distance

    if isinstance(expected, StrawberryUnion):
        distances = [
            _type_argument_distance(type_, value, allow_untyped=allow_untyped)
            for type_ in expected.types
        ]

        # A member with inconclusive values (e.g. an empty page) is still
        # possible when the other members are ruled out.
        return min(
            (
                distance
                for distance in distances
                if distance is not None and distance != NO_MATCH
            ),
            default=None if None in distances else NO_MATCH,
        )

    if isinstance(expected, StrawberryEnumDefinition):
        value_type = type(value)

        if has_enum_definition(value_type):
            return 0 if value_type.__strawberry_definition__ is expected else NO_MATCH

        return NO_MATCH

    if has_object_definition(expected):
        definition = expected.__strawberry_definition__

        # objects cast with `strawberry.cast` belong to the type they're cast
        # to, or to a specialization of it when it's a generic type
        if (type_cast := get_strawberry_type_cast(value)) is not None:
            if type_cast is definition.origin:
                return 0

            if definition.concrete_of is not None:
                if type_cast is definition.concrete_of.origin:
                    # A cast to the generic class names no specialization.
                    # Let the fallback reject a tie between several of them.
                    return None if allow_untyped else NO_MATCH

                if _is_declared_specialization(definition, type_cast):
                    return 0

            # an object cast to a type implementing the interface is one of
            # its values, like an instance of that type. Object types only
            # accept the objects cast to them, as their `is_type_of` does
            if (
                definition.is_interface
                and isinstance(type_cast, type)
                and issubclass(type_cast, definition.origin)
            ):
                return _subclass_distance(type_cast, definition.origin)

            return NO_MATCH

        # An ORM row can be served as an object, but can't decide between
        # different object types. Only consider it in the fallback pass.
        if not has_object_definition(value):
            return None if allow_untyped and _is_untyped_object(value) else NO_MATCH

        if definition.concrete_of is not None:
            match = definition._get_implementation_match(
                value, allow_untyped=allow_untyped
            )

            if match is None:
                return NO_MATCH

            # a nested object whose values say nothing says nothing either
            return None if match.undecided else match.distance

        if not isinstance(value, definition.origin):
            return NO_MATCH

        return _subclass_distance(type(value), definition.origin)

    if isinstance(expected, type):
        # GraphQL Float accepts integers. Prefer an exact Int match if
        # both specializations are available.
        if expected is float and type(value) is int:
            return 1

        if not isinstance(value, expected):
            return NO_MATCH

        return _subclass_distance(type(value), expected)

    # A custom scalar or NewType supplies no positive evidence for a match.
    if value is None or _holds_object(expected, value):
        return NO_MATCH

    return None


def _is_same_type_argument(
    first: StrawberryType | type, second: StrawberryType | type
) -> bool:
    """Whether two resolved type arguments are the same type.

    Resolving an alias like `Edge[Article]` creates a new class every time, so
    specializations are the same when they have the same type arguments.
    """
    from strawberry.types.union import StrawberryUnion

    if isinstance(first, LazyType):
        first = first.resolve_type()

    if isinstance(second, LazyType):
        second = second.resolve_type()

    if first is second:
        return True

    if isinstance(first, StrawberryContainer):
        return type(first) is type(second) and _is_same_type_argument(
            first.of_type,
            second.of_type,
        )

    if isinstance(first, StrawberryUnion):
        return (
            isinstance(second, StrawberryUnion)
            and len(first.types) == len(second.types)
            and all(
                _is_same_type_argument(first_member, second_member)
                for first_member, second_member in zip(
                    first.types, second.types, strict=True
                )
            )
        )

    first_definition = get_object_definition(first)
    second_definition = get_object_definition(second)

    return (
        first_definition is not None
        and second_definition is not None
        and first_definition.concrete_of is not None
        and first_definition.concrete_of is second_definition.concrete_of
        and _have_same_type_arguments(
            first_definition.type_var_map, second_definition.type_var_map
        )
    )


def _have_same_type_arguments(
    first: Mapping[str, StrawberryType | type],
    second: Mapping[str, StrawberryType | type],
) -> bool:
    return first.keys() == second.keys() and all(
        _is_same_type_argument(argument, second[name])
        for name, argument in first.items()
    )


def _is_declared_specialization(
    definition: StrawberryObjectDefinition, alias: Any
) -> bool:
    """Whether `alias`, like `Page[Article]`, is the specialization `definition`.

    Python keeps the alias an instance of a generic class is created from, as
    in `Page[Article](items=[])`, in its `__orig_class__` attribute.
    """
    from strawberry.annotation import StrawberryAnnotation

    origin = get_origin(alias)

    if definition.concrete_of is None or origin is not definition.concrete_of.origin:
        return False

    try:
        declared = {
            parameter.__name__: StrawberryAnnotation(argument).resolve()
            for parameter, argument in zip(
                origin.__parameters__, get_args(alias), strict=True
            )
        }
    except Exception:  # noqa: BLE001
        # e.g. a forward reference that can't be evaluated from here, so the
        # values of the object are compared instead
        return False

    return _have_same_type_arguments(declared, definition.type_var_map)


def resolve_specialization(
    root: Any, candidates: Iterable[ConcreteType], info: GraphQLResolveInfo
) -> str | None:
    """Resolve a generic instance when its stored values were inconclusive.

    Allow untyped rows in object fields, but keep rejecting incompatible
    values, including an object in a scalar field or a mismatched list item.
    The default `is_type_of` cannot distinguish specializations of the same
    generic class, so only use it when one candidate is left.
    """
    from strawberry.exceptions import AmbiguousSpecializationError

    definition = get_object_definition(root, strict=True)
    possible = [
        cast("GraphQLObjectType", candidate.implementation)
        for candidate in candidates
        if isinstance(candidate.definition, StrawberryObjectDefinition)
        and candidate.definition.concrete_of is definition
        and candidate.definition._get_implementation_match(root, allow_untyped=True)
        is not None
    ]

    if len(possible) > 1:
        raise AmbiguousSpecializationError(
            info.field_name, type(root), [candidate.name for candidate in possible]
        )

    if not possible:
        return None

    [specialization] = possible
    if specialization.is_type_of is None or specialization.is_type_of(root, info):
        return specialization.name

    return None


def get_implemented_type(
    root: Any, candidates: Iterable[ConcreteType]
) -> ConcreteType | None:
    """Return the type in `candidates` that `root`, a Strawberry object, is of.

    When several specializations of a generic type match, the closest one
    wins (see `_Match`): the one the object was created from, like
    `Hit[Article](...)`, then the ones its values were compared with before
    the ones accepting any value, like `Hit[strawberry.ID]`, then an exact type
    argument before its subclasses, like `Hit[Draft]` before `Hit[Article]`
    for an object holding a `Draft(Article)`. The first of equally close
    candidates wins.
    """
    best: ConcreteType | None = None
    best_match: _Match | None = None

    # nothing is closer than the type the object names, and, when it names
    # none, than a specialization all its values match exactly
    closest = _DECLARED if hasattr(root, "__orig_class__") else _EXACT_VALUES

    for candidate in candidates:
        definition = candidate.definition

        if not isinstance(definition, StrawberryObjectDefinition):
            continue

        match = definition._get_implementation_match(root)

        if match is None:
            continue

        if match <= closest:
            return candidate

        if best_match is None or match < best_match:
            best, best_match = candidate, match

    return best


@dataclasses.dataclass(eq=False)
class StrawberryObjectDefinition(StrawberryType):
    """Encapsulates definitions for Input / Object / interface GraphQL Types.

    In order get the definition from a decorated object you can use
    `has_object_definition` or `get_object_definition` as a shortcut.
    """

    name: str
    is_input: bool
    is_interface: bool
    origin: type[Any]
    description: str | None
    interfaces: list[StrawberryObjectDefinition]
    extend: bool
    directives: Sequence[object] | None
    is_type_of: Callable[[Any, GraphQLResolveInfo], bool] | None
    resolve_type: Callable[[Any, GraphQLResolveInfo, GraphQLAbstractType], str] | None

    fields: list[StrawberryField]

    concrete_of: StrawberryObjectDefinition | None = None
    """Concrete implementations of Generic TypeDefinitions fill this in"""
    type_var_map: Mapping[str, StrawberryType | type] = dataclasses.field(
        default_factory=dict
    )

    from_input: Callable[[type, Mapping[str, Any], InputContext], Any] | None = None
    """Builds a value of this type from a GraphQL input value.

    It's meant for integrations that create their own type definitions, like
    `strawberry.pydantic`, which pass it when they create the definition.

    It's called with the class to build, which can be a subclass of `origin`, and
    the whole input value, keyed by GraphQL field names, so it's also responsible
    for converting the values of the fields (see `InputContext.convert`), which
    includes a null for a `Maybe` field, as Strawberry doesn't validate those in
    the document for types that set it. Fields
    the client omitted contain their default when it's published in the schema,
    and are missing otherwise, e.g. when they default to `UNSET`. Defaults of
    arguments and input fields are built with it too, as Strawberry converts them
    to input values when it builds the schema.

    When it's not set, the fields are converted first and passed to the class as
    keyword arguments.
    """

    to_input: Callable[[Any], Mapping[str, Any]] | None = None
    """Returns the fields of an instance of this type that make its input value.

    It's the counterpart of `from_input`, meant for integrations that create
    their own type definitions, like `strawberry.pydantic`, which pass it when
    they create the definition.

    Strawberry calls it when it converts an instance to a GraphQL input value,
    which it does for argument and input field defaults when it builds the
    schema. It returns the values of the fields, keyed by their python names,
    as it doesn't know the names the schema gives them. Every field it returns
    is part of the input value, with `None` as an explicit null, unless its
    value is `UNSET`, and nested instances are converted with their own type's
    hook.

    The fields it leaves out aren't part of the input value, so `from_input`
    doesn't get them when the default is used, even when their default is
    published in the schema, as GraphQL only fills those in for values sent by
    clients.

    When it's not set, all the fields of the instance are used.
    """

    print_definition: bool = True
    """Whether the type is printed in the SDL. It stays part of the schema,
    available to introspection and execution, when it is False."""

    def __post_init__(self) -> None:
        # resolve `Self` annotation with the origin type
        for index, field in enumerate(self.fields):
            if isinstance(field.type, StrawberryType) and field.type.has_generic(Self):  # type: ignore
                self.fields[index] = field.copy_with({Self.__name__: self.origin})  # type: ignore

    def resolve_generic(self, wrapped_cls: type) -> type:
        from strawberry.annotation import StrawberryAnnotation

        passed_types = wrapped_cls.__args__  # type: ignore
        params = wrapped_cls.__origin__.__parameters__  # type: ignore

        # Make sure all passed_types are turned into StrawberryTypes
        resolved_types = []
        for param, passed_type in zip(params, passed_types, strict=True):
            _check_type_argument_has_no_field(
                self.origin, self.origin, param, passed_type
            )
            resolved_type = StrawberryAnnotation(passed_type).resolve()
            resolved_types.append(resolved_type)

        type_var_map = dict(
            zip((param.__name__ for param in params), resolved_types, strict=True)
        )

        return self.copy_with(type_var_map)

    def copy_with(
        self, type_var_map: Mapping[str, StrawberryType | type]
    ) -> type[WithStrawberryObjectDefinition]:
        fields = [field.copy_with(type_var_map) for field in self.fields]

        new_type_definition = StrawberryObjectDefinition(
            name=self.name,
            is_input=self.is_input,
            origin=self.origin,
            is_interface=self.is_interface,
            directives=self.directives and self.directives[:],
            interfaces=self.interfaces and self.interfaces[:],
            description=self.description,
            extend=self.extend,
            is_type_of=self.is_type_of,
            resolve_type=self.resolve_type,
            fields=fields,
            concrete_of=self,
            type_var_map=type_var_map,
            from_input=self.from_input,
            to_input=self.to_input,
            print_definition=self.print_definition,
        )

        new_type = type(
            new_type_definition.name,
            (self.origin,),
            {"__strawberry_definition__": new_type_definition},
        )

        new_type_definition.origin = new_type

        return new_type

    def get_field(self, python_name: str) -> StrawberryField | None:
        return next(
            (field for field in self.fields if field.python_name == python_name), None
        )

    @property
    def is_graphql_generic(self) -> bool:
        if not is_type_generic(self.origin):
            return False

        # here we are checking if any exposed field is generic
        # a Strawberry class can be "generic", but not expose any
        # generic field to GraphQL
        return any(field.is_graphql_generic for field in self.fields)

    @property
    def is_specialized_generic(self) -> bool:
        return self.is_graphql_generic and not getattr(
            self.origin, "__parameters__", None
        )

    @property
    def specialized_type_var_map(self) -> dict[str, type] | None:
        return get_specialized_type_var_map(self.origin)

    def get_base_type_var_map(
        self, base: type
    ) -> dict[str, StrawberryType | type] | None:
        """Return the arguments this type gives to the type parameters of `base`.

        `base` is a generic class this type extends, like `Page` for a field
        inherited from `Page[int]`. Unlike `specialized_type_var_map`, the type
        parameters of other bases aren't mixed in, even when they have the same
        name.

        Like the arguments of `Page[int]` used in an annotation, they're resolved
        to Strawberry types, so that fields wrapping a type parameter, like
        `list[T]`, get them too.
        """
        from strawberry.annotation import StrawberryAnnotation

        arguments = get_generic_arguments(self.origin).get(base)

        if not arguments:
            return None

        for parameter, argument in arguments.items():
            _check_type_argument_has_no_field(self.origin, base, parameter, argument)

        return {
            parameter.__name__: StrawberryAnnotation(argument).resolve()
            for parameter, argument in arguments.items()
            if not isinstance(argument, TypeVar)
        }

    @property
    def is_object_type(self) -> bool:
        return not self.is_input and not self.is_interface

    @property
    def type_params(self) -> list[TypeVar]:
        type_params: list[TypeVar] = []
        for field in self.fields:
            type_params.extend(field.type_params)

        return type_params

    def is_implemented_by(self, root: type[WithStrawberryObjectDefinition]) -> bool:
        """Whether `root`, an instance of a Strawberry type, is of this type.

        For a specialization of a generic type, like `Edge[User]`, the values
        of the generic fields of `root` are compared with the type arguments.
        The object is rejected only when one of them definitely belongs to
        another type: a field holding `None`, an empty list, or a value of a
        type the comparison can't check, like a custom scalar, says nothing.
        Fields with a resolver aren't looked at, as they hold no value, so an
        object whose other generic fields say nothing can't be told to be of
        this type, as the resolvers can return values of any type argument.
        An object created from the specialization, like `Edge[User](...)`,
        is of this type whatever its values say.
        """
        return self._get_implementation_match(root) is not None

    def _get_implementation_match(
        self, root: type[WithStrawberryObjectDefinition], *, allow_untyped: bool = False
    ) -> _Match | None:
        """How close `root` is to this type, `None` when it isn't of this type."""
        # TODO: Support dicts
        if isinstance(root, dict):
            raise NotImplementedError

        type_definition = root.__strawberry_definition__

        if type_definition is self:
            # No generics involved. Exact type match
            return _DECLARED

        if type_definition is not self.concrete_of:
            # Either completely different type, or concrete type of a different generic
            return None

        # an object created from this specialization, like `Page[Article](...)`,
        # names it, whatever its values say, e.g. when its lists are empty
        if self._is_declared_by(root):
            return _DECLARED

        distance = 0
        decided = False
        undecided = 0
        has_resolver_fields = False

        # the fields of this specialization have the type arguments in place of
        # the type parameters, in the same order as the fields of the generic type
        for generic_field, field in zip(
            type_definition.fields, self.fields, strict=True
        ):
            if not generic_field.is_graphql_generic:
                continue

            # a resolver holds no value to look at
            if generic_field.base_resolver is not None:
                has_resolver_fields = True
                continue

            value = getattr(root, generic_field.python_name)
            field_distance = _type_argument_distance(
                field.type, value, allow_untyped=allow_untyped
            )

            if field_distance == NO_MATCH:
                return None

            if field_distance is None:
                undecided += 1
            else:
                decided = True
                distance += int(field_distance)

        # the resolvers can return values of any type argument, and no stored
        # value tells which one, so the object can't be told to be of this type
        if has_resolver_fields and not decided and not allow_untyped:
            return None

        # No field holds a value of another type. This is a match
        return _Match(undeclared=True, undecided=undecided, distance=distance)

    @functools.cached_property
    def _declared_aliases(self) -> dict[Any, bool]:
        """Whether each alias seen by `_is_declared_by` is this specialization."""
        return {}

    def _is_declared_by(self, root: object) -> bool:
        """Whether `root` was created from this specialization of a generic type."""
        alias = getattr(root, "__orig_class__", None)

        if alias is None:
            return False

        # the alias is the same for every instance created from it, so the
        # comparison is done once. The definition remembers it, so that
        # nothing outlives the schema
        try:
            declared = self._declared_aliases.get(alias)
        except TypeError:
            # an alias with unhashable arguments can't be remembered
            return False

        if declared is None:
            declared = _is_declared_specialization(self, alias)
            self._declared_aliases[alias] = declared

        return declared

    @property
    def is_one_of(self) -> bool:
        from strawberry.schema_directives import OneOf

        if not self.is_input or not self.directives:
            return False

        return any(isinstance(directive, OneOf) for directive in self.directives)


__all__ = [
    "StrawberryContainer",
    "StrawberryList",
    "StrawberryObjectDefinition",
    "StrawberryOptional",
    "StrawberryType",
    "StrawberryTypeVar",
    "WithStrawberryObjectDefinition",
    "check_is_not_undecorated_subclass",
    "copy_object_type_with",
    "get_implemented_type",
    "get_object_definition",
    "has_object_definition",
    "resolve_specialization",
]
