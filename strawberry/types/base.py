from __future__ import annotations

import dataclasses
import math
from abc import ABC, abstractmethod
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
    get_origin,
    overload,
)
from typing_extensions import Protocol

from strawberry.types.lazy_type import LazyType
from strawberry.utils.inspect import (
    get_generic_arguments,
    get_specialized_type_var_map,
)
from strawberry.utils.typing import is_concrete_generic
from strawberry.utils.typing import is_generic as is_type_generic

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from graphql import GraphQLAbstractType, GraphQLResolveInfo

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
                of_type_copy = type_definition.copy_with(type_var_map)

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


def _subclass_distance(cls: type, base: type) -> int:
    """How far `base` is from `cls` in its MRO, 0 when they're the same class.

    A virtual subclass, registered on an ABC, is further than any real base.
    """
    try:
        return cls.__mro__.index(base)
    except ValueError:
        return len(cls.__mro__)


def _type_argument_distance(
    expected: StrawberryType | type, value: object
) -> float | None:
    """How far `value` is from `expected`, the type argument of a specialization.

    It's 0 when the value is exactly of that type, grows with the number of
    classes between its class and the type, and is `NO_MATCH` when the value
    belongs to another type. It's `None` when the value says nothing about
    its type: `None`, an empty list, or a value of a type the comparison
    can't check, like a custom scalar.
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

        return _type_argument_distance(expected.of_type, value)

    if isinstance(expected, StrawberryList):
        # an iterator can't be looked at without consuming it
        if not isinstance(value, (list, tuple)):
            return None

        # the first item that says something decides, like a single value does
        for item in value:
            if (
                distance := _type_argument_distance(expected.of_type, item)
            ) is not None:
                return distance

        return None

    if isinstance(expected, StrawberryUnion):
        distances = [_type_argument_distance(type_, value) for type_ in expected.types]

        if all(distance is None for distance in distances):
            return None

        return min(distance for distance in distances if distance is not None)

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
            if type_cast is definition.origin or (
                definition.concrete_of is not None
                and type_cast is definition.concrete_of.origin
            ):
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

        # e.g. an ORM object, which can't be told apart from another type's
        if not has_object_definition(value):
            return NO_MATCH

        if definition.concrete_of is not None:
            distance = definition.get_implementation_distance(value)

            return NO_MATCH if distance is None else distance

        if not isinstance(value, definition.origin):
            return NO_MATCH

        return _subclass_distance(type(value), definition.origin)

    if isinstance(expected, type):
        if not isinstance(value, expected):
            return NO_MATCH

        return _subclass_distance(type(value), expected)

    # e.g. a custom scalar, or a `NewType` like `strawberry.ID`
    return None


def get_implemented_type(
    root: Any, candidates: Iterable[ConcreteType]
) -> ConcreteType | None:
    """Return the type in `candidates` that `root`, a Strawberry object, is of.

    When several specializations of a generic type match, like `Hit[Article]`
    and `Hit[Draft]` for an object holding a `Draft(Article)`, the closest one
    wins, so a type argument is matched exactly before its subclasses are. The
    first of equally close candidates wins.
    """
    best: ConcreteType | None = None
    best_distance: int | None = None

    for candidate in candidates:
        definition = candidate.definition

        if not isinstance(definition, StrawberryObjectDefinition):
            continue

        distance = definition.get_implementation_distance(root)

        if distance is None:
            continue

        if distance == 0:
            return candidate

        if best_distance is None or distance < best_distance:
            best, best_distance = candidate, distance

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
        for passed_type in passed_types:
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
        type the comparison can't check, like a custom scalar, says nothing,
        and fields with a resolver aren't looked at, as they hold no value.
        """
        return self.get_implementation_distance(root) is not None

    def get_implementation_distance(
        self, root: type[WithStrawberryObjectDefinition]
    ) -> int | None:
        """How far `root`, an instance of a Strawberry type, is from this type.

        It's `None` when `root` isn't of this type (see `is_implemented_by`),
        0 when it is exactly, and, for a specialization of a generic type,
        the number of classes between the values of its generic fields and the
        type arguments, so that `Hit[Draft]` is closer than `Hit[Article]` to
        an object holding a `Draft(Article)`.
        """
        # TODO: Support dicts
        if isinstance(root, dict):
            raise NotImplementedError

        type_definition = root.__strawberry_definition__

        if type_definition is self:
            # No generics involved. Exact type match
            return 0

        if type_definition is not self.concrete_of:
            # Either completely different type, or concrete type of a different generic
            return None

        distance = 0

        # the fields of this specialization have the type arguments in place of
        # the type parameters, in the same order as the fields of the generic type
        for generic_field, field in zip(
            type_definition.fields, self.fields, strict=True
        ):
            if (
                not generic_field.is_graphql_generic
                or generic_field.base_resolver is not None
            ):
                continue

            value = getattr(root, generic_field.python_name)
            field_distance = _type_argument_distance(field.type, value)

            if field_distance == NO_MATCH:
                return None

            if field_distance is not None:
                distance += int(field_distance)

        # No field holds a value of another type. This is a match
        return distance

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
    "get_implemented_type",
    "get_object_definition",
    "has_object_definition",
]
