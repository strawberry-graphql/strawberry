from __future__ import annotations

import dataclasses
from abc import ABC, abstractmethod
from collections.abc import AsyncIterable, AsyncIterator, Iterable, Iterator, Mapping
from inspect import isawaitable
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    Generic,
    Literal,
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
from strawberry.utils.await_maybe import AwaitableOrValue, await_maybe
from strawberry.utils.inspect import (
    get_generic_arguments,
    get_specialized_type_var_map,
)
from strawberry.utils.typing import is_concrete_generic
from strawberry.utils.typing import is_generic as is_type_generic

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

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
                return type(self) is type(other) and self.of_type == other.of_type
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
    """Bind the variables of an alias such as Edge[U] in the enclosing type."""
    definition = get_object_definition(type_, strict=True)
    if get_origin(type_) is None:
        return definition.copy_with(type_var_map)

    alias: Any = type_
    args = tuple(type_var_map[p.__name__] for p in alias.__parameters__)
    return definition.resolve_generic(alias[args])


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


@dataclasses.dataclass(order=True, frozen=True)
class _Match:
    """Prefer named specializations, then known values, then closer classes."""

    fallback: bool = False
    unmatched_aliases: int = 0
    undecided: int = 0
    distance: int = 0
    unknown_fields: tuple[tuple[str, object], ...] = dataclasses.field(
        default=(), compare=False
    )


_EXACT = _Match()
_UNKNOWN = _Match(undecided=1)
_FALLBACK = _Match(fallback=True)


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

    # ID and JSON also accept untyped rows, which may have guarded fields.
    return (expected is ID or expected is JSON) and _is_untyped_object(value)


def _match_type_argument(
    expected: StrawberryType | type, value: object
) -> _Match | None:
    """None rules out a type. An unknown value leaves it possible."""
    from strawberry.types.cast import get_strawberry_type_cast
    from strawberry.types.enum import StrawberryEnumDefinition
    from strawberry.types.union import StrawberryUnion

    if isinstance(expected, LazyType):
        expected = expected.resolve_type()

    if isinstance(expected, StrawberryOptional):
        return (
            _UNKNOWN if value is None else _match_type_argument(expected.of_type, value)
        )

    if isinstance(expected, StrawberryList):
        if isinstance(value, (str, bytes, bytearray, memoryview, Mapping)):
            return None
        if not isinstance(value, (list, tuple)):
            # Don't consume iterators to choose a type.
            return _FALLBACK if isinstance(value, (Iterable, AsyncIterable)) else None

        # All items must fit, regardless of their order.
        weakest = None
        for item in value:
            match = _match_type_argument(expected.of_type, item)
            if match is None:
                return None
            if match != _UNKNOWN:
                weakest = max(weakest or _EXACT, match)
        return weakest or _UNKNOWN

    if isinstance(expected, StrawberryUnion):
        matches = (_match_type_argument(member, value) for member in expected.types)
        return min((match for match in matches if match is not None), default=None)

    if isinstance(expected, StrawberryEnumDefinition):
        return _EXACT if isinstance(value, expected.wrapped_cls) else None

    actual = type(value)
    if definition := get_object_definition(expected):
        if cast_type := get_strawberry_type_cast(value):
            if (
                cast_type is definition.origin
                or cast_type == definition._specialization
            ):
                return _EXACT
            if definition.concrete_of and cast_type is definition.concrete_of.origin:
                return _FALLBACK
            if not definition.is_interface:
                return None
            actual = get_origin(cast_type) or cast_type
        elif not has_object_definition(value):
            return _FALLBACK if _is_untyped_object(value) else None
        elif definition.concrete_of:
            return definition._match(value)

        expected = definition.origin

    if not isinstance(expected, type):
        return None if value is None or _holds_object(expected, value) else _UNKNOWN

    if actual is expected:
        return _EXACT
    if expected is float and actual is int:
        return _Match(distance=1)
    if not issubclass(actual, expected):
        return None

    # Virtual subclasses of an ABC have no entry in the MRO.
    mro = actual.__mro__
    return _Match(distance=mro.index(expected) if expected in mro else len(mro))


def _type_argument_key(type_: object) -> object:
    if isinstance(type_, StrawberryContainer):
        return type(type_), _type_argument_key(type_.of_type)
    if definition := get_object_definition(type_):
        return definition._specialization or definition.origin
    return type_


def resolve_specialization(
    root: Any, candidates: Sequence[ConcreteType], info: GraphQLResolveInfo
) -> AwaitableOrValue[str | None]:
    """Pick the best match, requiring a unique candidate for untyped rows."""
    from strawberry.exceptions import AmbiguousSpecializationError

    definition = get_object_definition(root, strict=True)
    best: _Match | None = None
    best_name: str | None = None
    custom = []
    uncertain: list[tuple[str, tuple[tuple[str, object], ...]]] = []

    for candidate in candidates:
        target = candidate.definition
        if not isinstance(target, StrawberryObjectDefinition):
            continue

        implementation = cast("GraphQLObjectType", candidate.implementation)
        if target.concrete_of is not definition:
            if target.is_type_of is not None:
                custom.append(implementation)
            continue

        match = target._match(root)
        if match is None:
            continue
        if match == _EXACT:
            return implementation.name
        if match.fallback:
            uncertain.append((implementation.name, match.unknown_fields))
        if best is None or match < best:
            best, best_name = match, implementation.name

    if best is not None:
        # Rank known fields only when every unresolved field has the same type.
        if best.fallback and any(fields != uncertain[0][1] for _, fields in uncertain):
            raise AmbiguousSpecializationError(
                info.field_name, type(root), [name for name, _ in uncertain]
            )
        return best_name

    predicates = (
        (obj.name, obj.is_type_of(root, info)) for obj in custom if obj.is_type_of
    )

    async def finish(name: str, result: Awaitable[bool]) -> str | None:
        if await result:
            return name
        for other_name, other in predicates:
            if await await_maybe(other):
                return other_name
        return None

    for name, result in predicates:
        if isawaitable(result):
            return finish(name, result)
        if result:
            return name
    return None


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

    # Keep the original alias to compare against the instance's __orig_class__.
    _specialization: type | None = dataclasses.field(default=None, init=False)

    def __post_init__(self) -> None:
        # resolve `Self` annotation with the origin type
        for index, field in enumerate(self.fields):
            if isinstance(field.type, StrawberryType) and field.type.has_generic(Self):  # type: ignore
                self.fields[index] = field.copy_with({Self.__name__: self.origin})  # type: ignore

    def resolve_generic(self, wrapped_cls: type) -> type:
        from strawberry.annotation import StrawberryAnnotation

        arguments = {}
        for param, arg in zip(
            self.origin.__parameters__, get_args(wrapped_cls), strict=True
        ):
            _check_type_argument_has_no_field(self.origin, self.origin, param, arg)
            arguments[param.__name__] = StrawberryAnnotation(arg).resolve()

        result = self.copy_with(arguments)
        get_object_definition(result, strict=True)._specialization = wrapped_cls
        return result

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
        match = self._match(root)
        return match is not None and not match.fallback

    def _match(self, root: type[WithStrawberryObjectDefinition]) -> _Match | None:
        definition = get_object_definition(root, strict=True)
        if definition is self:
            return _EXACT
        if definition is not self.concrete_of:
            return None

        alias = getattr(root, "__orig_class__", None)
        if alias is not None:
            from strawberry.annotation import StrawberryAnnotation

            # Evaluate lazy references the same way as the field annotation.
            if (
                alias == self._specialization
                or StrawberryAnnotation(alias).annotation == self._specialization
            ):
                return _EXACT

        # Only stored generic fields tell us anything about the type arguments.
        matches = []
        unknown_fields = []
        has_resolver = False
        for generic, field in zip(definition.fields, self.fields, strict=True):
            if not generic.is_graphql_generic:
                continue
            if generic.base_resolver:
                has_resolver = True
                unknown_fields.append((generic.name, _type_argument_key(field.type)))
                continue

            match = _match_type_argument(field.type, getattr(root, generic.name))
            if match is None:
                return None
            matches.append(match)
            if match.fallback:
                unknown_fields.append((generic.name, _type_argument_key(field.type)))

        return _Match(
            fallback=any(m.fallback for m in matches)
            or (has_resolver and all(m.undecided for m in matches)),
            unknown_fields=tuple(unknown_fields),
            unmatched_aliases=int(alias is not None)
            + sum(m.unmatched_aliases for m in matches),
            undecided=sum(m.undecided for m in matches),
            distance=sum(m.distance for m in matches),
        )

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
    "get_object_definition",
    "has_object_definition",
    "resolve_specialization",
]
