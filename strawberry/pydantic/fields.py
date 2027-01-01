"""Read the fields of Pydantic models as Strawberry fields."""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import functools
import sys
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ForwardRef,
    Literal,
    Optional,
    TypeGuard,
    TypeVar,
    get_args,
    get_origin,
)
from typing_extensions import Format, get_annotations

import pydantic
import pydantic.networks
import pydantic_core
from graphql.type.directives import DEFAULT_DEPRECATION_REASON
from pydantic import (
    AwareDatetime,
    BaseModel,
    FutureDate,
    FutureDatetime,
    NaiveDatetime,
    PastDate,
    PastDatetime,
    PlainSerializer,
    RootModel,
    WrapSerializer,
)
from pydantic_core import PydanticUndefined

from strawberry.annotation import StrawberryAnnotation
from strawberry.exceptions import (
    MaybeFieldOnOutputTypeError,
    ResolverFieldOnInputError,
)
from strawberry.scalars import is_scalar
from strawberry.types.base import (
    StrawberryList,
    StrawberryObjectDefinition,
    StrawberryOptional,
)
from strawberry.types.field import StrawberryField, get_annotated_field
from strawberry.types.lazy_type import LazyType, StrawberryLazyReference
from strawberry.types.maybe import _annotation_is_maybe
from strawberry.types.private import StrawberryPrivate, is_private
from strawberry.types.type_resolver import (
    _check_guards_agree,
    _get_nearest_declarations,
    _inherit_guards,
)
from strawberry.types.union import StrawberryUnion
from strawberry.types.unresolved_annotations import find_unresolved_options
from strawberry.utils.inspect import get_generic_arguments

from .exceptions import (
    IgnoredSerializerError,
    MaybeFieldError,
    MisplacedFieldError,
    UnregisteredPydanticTypeError,
    UnresolvedAnnotatedFieldError,
    UnsupportedFieldOverrideError,
    UnsupportedInheritedFieldError,
    UnsupportedRootModelError,
)
from .resolver_field import get_resolver_field, is_field_decorator

if TYPE_CHECKING:
    from collections.abc import (
        Callable,
        Collection,
        Iterable,
        Iterator,
        Mapping,
        Sequence,
    )

    from pydantic.fields import FieldInfo

    from strawberry.exceptions import StrawberryException
    from strawberry.types.base import StrawberryType
    from strawberry.types.scalar import ScalarDefinition, ScalarWrapper


def _is_subclass(annotation: object, base: type | tuple[type, ...]) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, base)


def _get_field_origins(cls: type[BaseModel]) -> dict[str, type]:
    """Map each annotated name to the class in the MRO that declares it."""
    origins: dict[str, type] = {}

    for base in cls.__mro__:
        for name in get_annotations(base, format=Format.FORWARDREF):
            origins.setdefault(name, base)

    return origins


def _get_strawberry_base_field(origin: type, field_name: str) -> StrawberryField | None:
    """Return the field declared on a regular Strawberry type or interface.

    Pydantic collects fields declared on non-pydantic bases too, but it doesn't
    know about their `strawberry.field()` configuration (e.g. permissions), so we
    reuse the Strawberry field, like `@strawberry.type` does for its bases.
    """
    if issubclass(origin, BaseModel):
        return None

    # only the class's own definition, not one inherited from its bases
    definition = vars(origin).get("__strawberry_definition__")

    if not isinstance(definition, StrawberryObjectDefinition):
        return None

    return definition.get_field(field_name)


def _get_declarations(
    bases: Sequence[type], field_name: str
) -> list[tuple[type, StrawberryField]]:
    """The fields named `field_name` that the classes in `bases` declare.

    These include undecorated models and mixins, whose resolver, computed and
    `Annotated` fields can have permissions and extensions too.
    Only the declarations no other one overrides are returned, in the order of
    `bases`, which is an MRO. A class only declares the fields it annotates or
    defines a resolver for, not the ones it inherits.

    Normalize each class's declaration once within this lookup. Repeated
    overrides otherwise resolve the same ancestors exponentially many times.
    The cache stays local so schemas don't share normalized fields.
    """

    def collect(bases: Sequence[type]) -> list[tuple[type, StrawberryField]]:
        declared = [
            (base, field)
            for base in bases
            if (field := get_declaration(base)) is not None
        ]

        return _get_nearest_declarations(declared, bases)

    @functools.cache
    def get_declaration(base: type) -> StrawberryField | None:
        if field_name not in vars(base) and field_name not in get_annotations(
            base, format=Format.FORWARDREF
        ):
            return None

        definition = vars(base).get("__strawberry_definition__")

        if isinstance(definition, StrawberryObjectDefinition):
            return definition.get_field(field_name)

        value = vars(base).get(field_name)
        field = get_resolver_field(value)

        if field is None:
            if not issubclass(base, BaseModel):
                return None

            if field_info := base.model_fields.get(field_name):
                annotation = (
                    Annotated[(field_info.annotation, *field_info.metadata)]
                    if field_info.metadata
                    else field_info.annotation
                )
                _, field = get_annotated_field(
                    annotation, cls=base, field_name=field_name
                )
            elif _is_computed_field(base, field_name, value):
                _, field = _get_computed_field_annotation(base, base, field_name)
            else:
                return None

        # Undecorated declarations haven't inherited their guards yet.
        # Work on a copy so resolving one subclass doesn't change its bases
        # or siblings, including the identity used to compare extensions.
        plain = field is None
        field = copy.copy(field) if field is not None else StrawberryField()
        _inherit_guards(
            None if plain else field,
            field_name,
            base,
            collect(base.__mro__[1:]),
        )

        return field

    return collect(bases)


def _inherit_base_guards(
    cls: type[BaseModel],
    origin: type,
    field_name: str,
    field: StrawberryField,
    *,
    plain: bool,
) -> None:
    """Give a field the guards of the fields it overrides, like `_get_fields`.

    `origin` is the model or mixin declaring the field, and `plain` whether
    it's declared without `strawberry.field()`. Fields declared by regular
    Strawberry types already have their guards. A field can't be inherited from
    parents that don't override each other and guard it differently.
    """
    if issubclass(origin, BaseModel) or not isinstance(
        vars(origin).get("__strawberry_definition__"), StrawberryObjectDefinition
    ):
        _inherit_guards(
            None if plain else field,
            field_name,
            origin,
            _get_declarations(origin.__mro__[1:], field_name),
        )

    if origin is not cls:
        other_declarations = [
            (base, declaration)
            for base, declaration in _get_declarations(cls.__mro__[1:], field_name)
            if not issubclass(origin, base)
        ]

        if other_declarations:
            _check_guards_agree(field_name, cls, [(origin, field), *other_declarations])


def _is_strawberry_resolver_field(value: object) -> TypeGuard[StrawberryField]:
    """Whether `value` is a `strawberry.field()` with a resolver."""
    return isinstance(value, StrawberryField) and value.base_resolver is not None


def _get_strawberry_base_resolver_fields(base: type) -> list[StrawberryField] | None:
    """Return the fields with a resolver of a regular Strawberry type or interface.

    Returns `None` for other classes. Strawberry keeps the resolvers of its types
    on the class as plain functions, so only the type's definition knows that
    they're fields.
    """
    if issubclass(base, BaseModel):
        return None

    # only the class's own definition, not one inherited from its bases
    definition = vars(base).get("__strawberry_definition__")

    if not isinstance(definition, StrawberryObjectDefinition):
        return None

    return [field for field in definition.fields if field.base_resolver is not None]


def _get_annotated_metadata(annotation: object) -> Iterator[object]:
    """Yield the metadata of the `Annotated` types in `annotation`, at any depth."""
    if get_origin(annotation) is Annotated:
        annotation, *metadata = get_args(annotation)

        yield from metadata
        yield from _get_annotated_metadata(annotation)
    else:
        for arg in get_args(annotation):
            yield from _get_annotated_metadata(arg)


# Strawberry reads these from the type when it resolves it, while other metadata,
# like `strawberry.field()` or Pydantic's `Field()`, configures the field
_TYPE_METADATA = (StrawberryLazyReference, StrawberryPrivate, StrawberryUnion)


def _is_option(value: object) -> bool:
    return not isinstance(value, _TYPE_METADATA)


def _check_annotated_is_resolved(
    annotation: object, *, cls: type, model: type, field_name: str
) -> None:
    """Fail when pydantic couldn't read the `Annotated` options of a field yet.

    Pydantic keeps an annotation that uses names that aren't defined yet, like a
    model defined further down the module, as a string, and only reads its
    `Annotated` metadata once the model is rebuilt. Strawberry reads the field
    when the model is decorated, so options like the permissions of
    `strawberry.field()` or `Field(exclude=True)` would silently be lost.
    """
    if isinstance(annotation, ForwardRef):
        annotation = annotation.__forward_arg__

    if not isinstance(annotation, str):
        return

    module = sys.modules.get(cls.__module__)
    namespace = vars(module) if module is not None else {}

    if (
        find_unresolved_options(
            annotation, namespace, cls=cls, field_name=field_name, is_option=_is_option
        )
        is not None
    ):
        raise UnresolvedAnnotatedFieldError(field_name=field_name, cls=cls, model=model)


def _get_strawberry_field_override(
    field_info: FieldInfo, cls: type, field_name: str, *, model: type
) -> StrawberryField | None:
    """Return the `strawberry.field()` from `Annotated[T, strawberry.field()]`.

    `cls` is the class that declares the field, and `model` the decorated model.
    """
    # Pydantic treats a `strawberry.field()` assigned as the default like a
    # dataclass field: it keeps its default and discards everything else. The
    # original object is only kept on a private attribute, so this check is best
    # effort.
    if isinstance(getattr(field_info, "_original_assignment", None), StrawberryField):
        raise MisplacedFieldError(field_name=field_name, cls=cls, usage="default")

    _check_annotated_is_resolved(
        field_info.annotation, cls=cls, model=model, field_name=field_name
    )

    # `strawberry.pydantic.field` is only for fields with a resolver
    if is_field_decorator(field_info.default) or any(
        is_field_decorator(item)
        for item in (
            *field_info.metadata,
            *_get_annotated_metadata(field_info.annotation),
        )
    ):
        raise MisplacedFieldError(field_name=field_name, cls=cls, usage="model_field")

    # pydantic keeps the metadata of the field's `Annotated` apart from its type
    annotation = (
        Annotated[(field_info.annotation, *field_info.metadata)]
        if field_info.metadata
        else field_info.annotation
    )
    _, strawberry_field = get_annotated_field(
        annotation, cls=cls, field_name=field_name
    )

    if strawberry_field is not None and (
        strawberry_field.default is not dataclasses.MISSING
        or strawberry_field.default_factory is not dataclasses.MISSING
    ):
        raise TypeError(
            f"Define the default for `{model.__name__}.{field_name}` on the "
            "Pydantic field, not in `Annotated[..., strawberry.field(...)]`. "
            "Use an assigned default or `pydantic.Field(default_factory=...)` "
            "so Pydantic and GraphQL use the same default."
        )

    return strawberry_field


# pydantic types that only add validation to a date or datetime
_CONSTRAINED_DATE_TYPES: dict[type, type] = {
    AwareDatetime: dt.datetime,
    NaiveDatetime: dt.datetime,
    PastDatetime: dt.datetime,
    FutureDatetime: dt.datetime,
    PastDate: dt.date,
    FutureDate: dt.date,
}

# pydantic types exposed with the GraphQL type of their python equivalent. The
# values of the ones exposed as strings are serialized with `str()`, and
# validated from strings by pydantic
# (type checkers see the `IPvAny*` types as unions of `ipaddress` types)
_PYDANTIC_TYPES: dict[object, type] = {
    pydantic.EmailStr: str,
    pydantic.NameEmail: str,
    pydantic.IPvAnyAddress: str,
    pydantic.IPvAnyInterface: str,
    pydantic.IPvAnyNetwork: str,
    pydantic.SecretStr: str,
}

# pydantic's URL types, like `HttpUrl` or `MongoDsn`, and the ones defined by
# users, are exposed as strings. Multi-host URLs, like `PostgresDsn`, don't
# extend `AnyUrl`, and their base class is private
_URL_TYPES: tuple[type, ...] = (
    pydantic.AnyUrl,
    pydantic_core.Url,
    pydantic_core.MultiHostUrl,
    *(
        (base,)
        if (base := getattr(pydantic.networks, "_BaseMultiHostUrl", None))
        else ()
    ),
)


def _get_scalar_fallback(type_: object) -> object:
    """Return a scalar's Python equivalent without erasing its registry key."""
    if not isinstance(type_, type):
        return type_

    if type_ in _CONSTRAINED_DATE_TYPES:
        return _CONSTRAINED_DATE_TYPES[type_]

    if type_ in _PYDANTIC_TYPES:
        return _PYDANTIC_TYPES[type_]

    if _is_subclass(type_, _URL_TYPES):
        return str

    return type_


def _set_input_default(field: StrawberryField, field_info: FieldInfo) -> None:
    # Let Strawberry's schema converter handle explicit defaults, including
    # None and model instances, using the field's actual GraphQL type.
    default = (
        dataclasses.MISSING
        if field_info.default is PydanticUndefined
        else field_info.default
    )

    # `StrawberryField.__copy__` builds `default_value` from `default`
    field.default = default
    field.default_factory = dataclasses.MISSING
    field.default_value = default

    # Factories belong to Pydantic: they run for each input and may need the
    # other validated fields. Nullable GraphQL fields allow clients to omit them.
    if field_info.default_factory is not None:
        assert field.type_annotation is not None

        field.type_annotation = StrawberryAnnotation(
            Optional[field.type_annotation.raw_annotation],  # noqa: UP045
            namespace=field.type_annotation.namespace,
        )


def _check_maybe_field(
    cls: type[BaseModel],
    origin: type,
    field_name: str,
    field_info: FieldInfo,
    *,
    is_input: bool,
    is_interface: bool,
) -> bool:
    """Check a `strawberry.Maybe` field, and make it optional like on `@strawberry.input`.

    `origin` is the class that declares the field. Pydantic validates the field
    with the core schema of `Maybe`, see `strawberry.pydantic.maybe`, which gives
    it a `None` default that isn't validated, so the field doesn't need one.

    Returns whether the field was given a default, which is in the schema of the
    model once it's built again.
    """
    if not is_input:
        raise MaybeFieldOnOutputTypeError(
            field_name=field_name,
            cls=origin,
            kind="interface" if is_interface else "type",
        )

    if field_info.default_factory is not None or (
        field_info.default is not PydanticUndefined and field_info.default is not None
    ):
        raise MaybeFieldError(field_name=field_name, cls=origin, reason="default")

    # pydantic applies the metadata of a field to its value, which is a `Some`
    # here, so e.g. `Annotated[Maybe[int], Field(ge=0)]` fails for every value
    if any(
        not isinstance(item, (StrawberryField, *_TYPE_METADATA))
        for item in field_info.metadata
    ):
        raise MaybeFieldError(field_name=field_name, cls=origin, reason="metadata")

    # pydantic runs the field validators of a field on its value too: an `after`
    # validator gets the `Some`, and a `plain` one replaces the validation of the
    # `Maybe`, so the field is never wrapped
    for decorator in cls.__pydantic_decorators__.field_validators.values():
        if field_name in decorator.info.fields and decorator.info.mode in (
            "after",
            "plain",
        ):
            raise MaybeFieldError(field_name=field_name, cls=origin, reason="validator")

    if field_info.default is PydanticUndefined:
        # pydantic's view of the field matches its schema: it isn't required by
        # `model_construct()` or in the model's signature, and a field validator
        # around the schema of the `Maybe` doesn't make it required. The default
        # isn't validated, even with `validate_default` in the model's config
        field_info.default = None
        field_info.validate_default = False

        return True

    if (
        field_info.validate_default
        if field_info.validate_default is not None
        else cls.model_config.get("validate_default", False)
    ):
        # pydantic would validate the explicit `None` default as a value
        raise MaybeFieldError(
            field_name=field_name, cls=origin, reason="validate_default"
        )

    return False


def _is_registered(model: type[BaseModel]) -> bool:
    """Whether `model` has a GraphQL type of its own.

    The definition is inherited by subclasses, which would otherwise be the
    GraphQL type of their decorated base. Generic models give one to their
    parametrizations, like `Page[User]`, when it's read.
    """
    definition = getattr(model, "__strawberry_definition__", None)

    if not isinstance(definition, StrawberryObjectDefinition):
        return False

    if definition.origin is model:
        return True

    # e.g. `Page[T]` in another generic model, which is specialized with it
    metadata = model.__pydantic_generic_metadata__

    return metadata["origin"] is definition.origin and bool(metadata["parameters"])


def _find_unregistered_model(
    type_: Any,
    model: type[BaseModel] | None,
    scalar_registry: dict[object, ScalarDefinition | ScalarWrapper],
) -> type[BaseModel] | None:
    """Register scalar fallbacks and find models without a GraphQL type."""
    if isinstance(type_, LazyType):
        type_ = type_.resolve_type()

    if is_scalar(type_, scalar_registry):
        return None

    if model is not None:
        fallback = _get_scalar_fallback(type_)
        if fallback is not type_:
            scalar_registry[type_] = scalar_registry[fallback]
            return None

    if isinstance(type_, type) and issubclass(type_, BaseModel):
        # Ordinary Strawberry fields already diagnose undecorated subclasses
        # of registered models during type conversion.
        if model is None and getattr(type_, "__strawberry_definition__", None):
            return None
        # `model` can reference itself, but it's only registered after its
        # fields
        if type_ is model or _is_registered(type_):
            return None

        return type_

    args = (
        (type_.of_type,)
        if isinstance(type_, (StrawberryList, StrawberryOptional))
        else type_.types
        if isinstance(type_, StrawberryUnion)
        else get_args(type_)
    )
    return next(
        (
            unregistered
            for arg in args
            if (unregistered := _find_unregistered_model(arg, model, scalar_registry))
            is not None
        ),
        None,
    )


def validate_field_type(
    field: StrawberryField,
    type_: Any,
    scalar_registry: dict[object, ScalarDefinition | ScalarWrapper],
    *,
    is_input: bool,
) -> None:
    """Resolve Pydantic field types against the schema's scalar map."""
    origin = field.origin
    if not isinstance(origin, type):
        return

    pydantic_origin = origin if issubclass(origin, BaseModel) else None
    if (
        model := _find_unregistered_model(type_, pydantic_origin, scalar_registry)
    ) is not None:
        raise _unregistered_model_error(
            model,
            cls=origin,
            field_name=field.python_name or field.name,
            is_input=is_input,
        )


def _has_recursive_reference(type_: Any) -> bool:
    """Whether `type_` has a reference to a generic model that's being created.

    Pydantic types the fields of a parametrized generic model that reference the
    parametrization itself, like `children: list[Tree[T]]` in `Tree[int]`, with a
    placeholder. It isn't public, so it's recognized by its name.
    """
    if type(type_).__name__ == "PydanticRecursiveRef":
        return True

    return any(_has_recursive_reference(arg) for arg in get_args(type_))


def _with_strawberry_metadata(annotation: Any, metadata: Iterable[object]) -> Any:
    """Add back the Strawberry metadata of `Annotated`.

    Pydantic keeps the metadata of a field's `Annotated` apart from its type, but
    the type needs `strawberry.union()`, and `strawberry.lazy()` to resolve a
    quoted type from another module.
    """
    strawberry_metadata = [
        item
        for item in metadata
        if isinstance(item, (StrawberryUnion, StrawberryLazyReference))
    ]

    if not strawberry_metadata:
        return annotation

    return Annotated[(annotation, *strawberry_metadata)]


def _get_computed_field_annotation(
    cls: type[BaseModel], origin: type, field_name: str
) -> tuple[Any, StrawberryField | None]:
    """Return the type of a computed field and its `strawberry.field()`, if any."""
    computed_field_info = cls.model_computed_fields[field_name]
    annotation = computed_field_info.return_type

    if annotation is PydanticUndefined:
        # pydantic couldn't resolve a forward reference yet, Strawberry resolves
        # the annotation when the schema is built
        wrapped_property = computed_field_info.wrapped_property
        getter = (
            wrapped_property.fget
            if isinstance(wrapped_property, property)
            else wrapped_property.func
        )
        annotation = get_annotations(getter, format=Format.FORWARDREF)["return"]
        _check_annotated_is_resolved(
            annotation, cls=origin, model=cls, field_name=field_name
        )

    # `strawberry.pydantic.field` is only for fields with a resolver
    if any(is_field_decorator(item) for item in _get_annotated_metadata(annotation)):
        raise MisplacedFieldError(
            field_name=field_name, cls=origin, usage="model_field"
        )

    return get_annotated_field(annotation, cls=origin, field_name=field_name)


def _create_strawberry_field(
    cls: type[BaseModel],
    origin: type,
    field_name: str,
    field_info: FieldInfo | None,
    *,
    is_input: bool,
) -> StrawberryField:
    # computed fields don't have a FieldInfo
    if field_info is not None:
        annotation = _with_strawberry_metadata(
            field_info.annotation, field_info.metadata
        )
        description = field_info.description
        strawberry_override = _get_strawberry_field_override(
            field_info, origin, field_name, model=cls
        )
    else:
        annotation, strawberry_override = _get_computed_field_annotation(
            cls, origin, field_name
        )
        description = cls.model_computed_fields[field_name].description

    # Start from the user's `strawberry.field()`, so all of its options are
    # kept, and fill in what pydantic knows about the field
    strawberry_field = (
        copy.copy(strawberry_override)
        if strawberry_override is not None
        else StrawberryField()
    )
    # pydantic aliases describe the model's own (de)serialization, so like with
    # `@strawberry.type` the GraphQL name comes from the python name, unless set
    # with `strawberry.field(name=...)`
    strawberry_field.python_name = field_name
    strawberry_field.origin = cls

    if strawberry_field.description is None:
        strawberry_field.description = description

    deprecated_field_info = (
        field_info
        if field_info is not None
        else cls.model_computed_fields.get(field_name)
    )

    # like `strawberry.field(deprecation_reason=...)`, deprecating a required
    # input field fails schema validation, as GraphQL doesn't allow it
    if (
        strawberry_field.deprecation_reason is None
        and deprecated_field_info is not None
        and deprecated_field_info.deprecated
    ):
        strawberry_field.deprecation_reason = (
            DEFAULT_DEPRECATION_REASON
            if deprecated_field_info.deprecated is True
            else deprecated_field_info.deprecation_message
        )

    # types are resolved in the module declaring the field
    module = sys.modules.get(origin.__module__)
    namespace = vars(module) if module is not None else None

    if strawberry_field.type_annotation is None:
        if _has_recursive_reference(annotation):
            raise TypeError(
                f"`{cls.__name__}.{field_name}` references a parametrized generic "
                f"model while it's created, like `children: list[Tree[T]]` in a "
                "`Tree[T]`, which isn't supported yet"
            )

        strawberry_field.type_annotation = StrawberryAnnotation(
            annotation, namespace=namespace
        )
    else:
        # set by `strawberry.field(graphql_type=...)`, whose annotation can be
        # shared with other types, e.g. through a type alias, so each field gets
        # its own, instead of setting the namespace of the shared one
        strawberry_field.type_annotation = StrawberryAnnotation(
            strawberry_field.type_annotation.raw_annotation, namespace=namespace
        )

    # pydantic applies defaults when it builds the model
    strawberry_field.default = dataclasses.MISSING
    strawberry_field.default_factory = dataclasses.MISSING
    strawberry_field.default_value = dataclasses.MISSING

    # permission classes and extensions don't do anything on input fields
    if not is_input:
        _inherit_base_guards(
            cls,
            origin,
            field_name,
            strawberry_field,
            plain=strawberry_override is None,
        )

    return strawberry_field


def _unregistered_model_error(
    model: type[BaseModel], *, cls: type, field_name: str, is_input: bool
) -> StrawberryException:
    """The error for a field using a model without a GraphQL definition."""
    if issubclass(model, RootModel):
        return UnsupportedRootModelError(model, cls=cls, field_name=field_name)

    return UnregisteredPydanticTypeError(
        model, cls=cls, field_name=field_name, is_input=is_input
    )


def _split_pydantic_base(base: Any) -> tuple[Any, tuple[Any, ...]]:
    """Return the class and the arguments of a base of a pydantic model.

    Pydantic parametrizes generic models with subclasses, like `Page[int]`, and
    returns the model itself for `Page[T]` when `T` is its own type parameter,
    like in `class Wrapper(Page[T], Generic[T])`.
    """
    metadata = getattr(base, "__pydantic_generic_metadata__", None)

    if metadata is None:
        return get_origin(base) or base, get_args(base)

    if metadata["origin"] is None:
        return base, tuple(metadata["parameters"])

    return metadata["origin"], tuple(metadata["args"])


def _get_type_var_map(
    cls: type[BaseModel], arguments: Mapping[TypeVar, Any]
) -> dict[str, StrawberryType | type]:
    """Map the type parameters of a generic model to the arguments `cls` gives them.

    The arguments are converted like the types of data fields, so fields with a
    resolver typed with a type parameter get the same GraphQL type. Scalar
    identity is preserved until the schema's registry is available.
    """
    type_var_map: dict[str, StrawberryType | type] = {}

    for parameter, argument in arguments.items():
        # e.g. the type parameter of a generic model that isn't parametrized
        if isinstance(argument, TypeVar):
            continue

        type_var_map[parameter.__name__] = StrawberryAnnotation(argument).resolve()

    return type_var_map


def _is_computed_field(base: type, attribute: str, value: object) -> bool:
    """Whether `value` is the computed field `attribute` defined by `base`.

    The computed fields of a model include the inherited ones, even when a
    subclass overrides them with something else, so the attribute is compared
    to the computed field itself.
    """
    decorators = vars(base).get("__pydantic_decorators__")

    if decorators is None or attribute not in decorators.computed_fields:
        return False

    if isinstance(value, property):
        getter = value.fget
    elif isinstance(value, functools.cached_property):
        getter = value.func
    else:
        return False

    return getter is decorators.computed_fields[attribute].func


def check_serializers(
    cls: type[BaseModel], *, field_names: Sequence[str], decorator: str
) -> None:
    """Raise if pydantic serializes the fields of `cls` in a way GraphQL doesn't.

    GraphQL resolves the fields of output types from the model's attributes, not
    from `model_dump()`, so serializers, which can hide or redact values, would
    silently be ignored. `field_names` are the fields of the GraphQL type.
    """
    decorators = cls.__pydantic_decorators__

    # e.g. a serializer that leaves out some fields, or reshapes the model
    if decorators.model_serializers:
        model_serializer = next(iter(decorators.model_serializers.values()))

        raise IgnoredSerializerError(
            cls, decorator=decorator, serializer=model_serializer.func
        )

    # the serialized fields, with their `@field_serializer` if they have one
    serializers: dict[str, Callable[..., Any] | None] = {}

    for serializer in decorators.field_serializers.values():
        names = field_names if "*" in serializer.info.fields else serializer.info.fields

        for name in names:
            serializers.setdefault(name, serializer.func)

    for name, field_info in cls.model_fields.items():
        metadata = [
            *field_info.metadata,
            *_get_annotated_metadata(field_info.annotation),
        ]

        if any(
            isinstance(item, (PlainSerializer, WrapSerializer)) for item in metadata
        ) or (
            # only in pydantic 2.12 and later
            getattr(field_info, "exclude_if", None) is not None
        ):
            serializers.setdefault(name, None)

    for name, computed_field in cls.model_computed_fields.items():
        if any(
            isinstance(item, (PlainSerializer, WrapSerializer))
            for item in _get_annotated_metadata(computed_field.return_type)
        ):
            serializers.setdefault(name, None)

    if serialized := [name for name in field_names if name in serializers]:
        raise IgnoredSerializerError(
            cls,
            decorator=decorator,
            field_names=serialized,
            serializer=serializers[serialized[0]],
        )


def get_type_var_map(cls: type[BaseModel]) -> dict[str, StrawberryType | type]:
    """Map the type parameters of the generic model `cls` parametrizes.

    `cls` is a parametrization like `Page[User]`. The arguments are converted like
    the types of fields, so the specialized type is named after their GraphQL
    types.
    """
    metadata = cls.__pydantic_generic_metadata__
    assert metadata["origin"] is not None

    parameters = metadata["origin"].__pydantic_generic_metadata__["parameters"]
    return _get_type_var_map(cls, dict(zip(parameters, metadata["args"], strict=True)))


def get_resolver_fields(
    cls: type[BaseModel], *, is_input: bool, include_computed: bool
) -> list[StrawberryField]:
    """Collect the fields with a resolver of `cls` and of its bases.

    Computed fields override inherited resolver fields only when they're
    included in the type, otherwise the field would be removed.
    """
    for field_name, field_info in cls.model_fields.items():
        default = field_info.default

        # pydantic uses a method that overrides a field as the field's default,
        # and removes it from the class. A field that overrides an inherited
        # method uses it as default too, but the method is still in its class
        if get_resolver_field(default) is not None and not any(
            vars(base).get(field_name) is default for base in cls.__mro__
        ):
            raise UnsupportedFieldOverrideError(
                field_name=field_name, cls=cls, overridden="model_field"
            )

    if is_input:
        # resolvers inherited from e.g. a base shared with an output type are
        # ignored, as input types only hold the values sent by the client
        for attribute, value in vars(cls).items():
            # e.g. a `@strawberry.field` method in a model that makes pydantic
            # ignore `StrawberryField`
            resolver_field = (
                value
                if _is_strawberry_resolver_field(value)
                else get_resolver_field(value)
            )

            if resolver_field is not None:
                raise ResolverFieldOnInputError(
                    field_name=attribute, cls=cls, resolver_field=resolver_field
                )

        return []

    resolver_fields: dict[str, StrawberryField] = {}
    # the model declaring each resolver, whose type parameters it uses
    declared_in: dict[str, type] = {}
    computed_fields: set[str] = set()
    # fields overridden by an attribute that isn't a field, like a method
    # without `strawberry.pydantic.field`, with the base defining it and the
    # kind of field it overrides
    overridden_by: dict[
        str, tuple[type, Literal["resolver_field", "computed_field"]]
    ] = {}

    # bases first, so that subclasses can override their fields
    for base in reversed(cls.__mro__):
        # e.g. a data field that overrides an inherited resolver field
        for name in get_annotations(base, format=Format.FORWARDREF):
            resolver_fields.pop(name, None)
            computed_fields.discard(name)
            overridden_by.pop(name, None)

        # e.g. the `@strawberry.field` methods of a regular Strawberry interface
        if (base_fields := _get_strawberry_base_resolver_fields(base)) is not None:
            for base_field in base_fields:
                assert base_field.python_name is not None

                resolver_fields[base_field.python_name] = base_field
                declared_in[base_field.python_name] = base
                computed_fields.discard(base_field.python_name)
                overridden_by.pop(base_field.python_name, None)

            continue

        for attribute, value in list(vars(base).items()):
            # pydantic types only read `strawberry.field()` from Strawberry types,
            # but a model that makes pydantic ignore `StrawberryField`, or a class
            # that isn't decorated, can still have one
            if _is_strawberry_resolver_field(value):
                raise MisplacedFieldError(
                    field_name=attribute, cls=base, usage="resolver", field=value
                )

            if (resolver_field := get_resolver_field(value)) is not None:
                resolver_fields[attribute] = resolver_field
                declared_in[attribute] = base
                computed_fields.discard(attribute)
                overridden_by.pop(attribute, None)
            elif include_computed and _is_computed_field(base, attribute, value):
                # computed fields replace resolver fields, like data fields
                resolver_fields.pop(attribute, None)
                computed_fields.add(attribute)
                overridden_by.pop(attribute, None)
            elif attribute in resolver_fields:
                del resolver_fields[attribute]
                overridden_by[attribute] = (base, "resolver_field")
            # a property only changes the value of a computed field, but pydantic
            # would use e.g. a method itself as the value
            elif attribute in computed_fields and not isinstance(
                value, (property, functools.cached_property)
            ):
                computed_fields.discard(attribute)
                overridden_by[attribute] = (base, "computed_field")

    # checked once the bases have been walked, as a subclass can define the
    # field again
    if overridden_by:
        attribute, (base, overridden) = next(iter(overridden_by.items()))

        raise UnsupportedFieldOverrideError(
            field_name=attribute, cls=base, overridden=overridden
        )

    generic_arguments = get_generic_arguments(cls, _split_pydantic_base)
    fields = []

    for attribute, resolver_field in resolver_fields.items():
        # e.g. `label = strawberry.pydantic.field(get_label)` is named `label`.
        # It's set before copying, as copying reads the name, which falls back
        # to the resolver's `__name__`, and `functools.partial` doesn't have one
        resolver_field.python_name = attribute
        field = copy.copy(resolver_field)
        field.origin = cls

        _inherit_base_guards(cls, declared_in[attribute], attribute, field, plain=False)

        resolver = field.base_resolver
        assert resolver is not None

        # like `@strawberry.type`, static and class methods are bound to the
        # class, also when they're inherited from a regular Strawberry type
        field.base_resolver = resolver = resolver.bind(cls)

        if (
            field.type_annotation is not None
            and field.type_annotation.namespace is None
        ):
            # set by `graphql_type=...`, which is resolved like the resolver's
            # own annotations
            field.type_annotation.namespace = resolver._namespace

        if field.is_graphql_generic:
            type_var_map = _get_type_var_map(
                cls, generic_arguments.get(declared_in[attribute], {})
            )
            type_params = [type_var.__name__ for type_var in field.type_params]

            # e.g. a resolver of a generic model that isn't parametrized
            if all(name in type_var_map for name in type_params):
                field = field.copy_with(type_var_map)

        fields.append(field)

    return fields


def get_pydantic_fields(
    cls: type[BaseModel],
    is_input: bool = False,
    is_interface: bool = False,
    include_computed: bool = False,
    resolver_field_names: Collection[str] = (),
) -> list[StrawberryField]:
    """Return the Strawberry fields of a Pydantic model.

    Pydantic is the source of truth for which fields exist: its `model_fields`
    already resolved string annotations and merged inherited fields. Fields are
    excluded from the schema when they are marked with `strawberry.Private` or,
    for output types, with pydantic's `Field(exclude=True)`.

    Fields can be customized using `Annotated`, like with `@strawberry.type`:

    @strawberry.pydantic.type
    class User(BaseModel):
        name: str
        age: Annotated[int, strawberry.field(directives=[SomeDirective()])]

    `resolver_field_names` are the names of the resolver fields of `cls`, which
    replace the computed fields with the same name.
    """
    fields: list[StrawberryField] = []
    rebuild_schema = False

    field_names = list(cls.model_fields)

    if include_computed:
        # replaced computed fields are left out before their type is resolved,
        # as it doesn't have to be a Strawberry type
        field_names.extend(
            name
            for name in cls.model_computed_fields
            if name not in resolver_field_names
        )

    origins = _get_field_origins(cls)

    for field_name in field_names:
        # computed fields don't have a FieldInfo
        field_info = cls.model_fields.get(field_name)

        if field_info is None:
            # computed fields are properties, not annotations
            origin = next(
                (base for base in cls.__mro__ if field_name in vars(base)), cls
            )
        else:
            origin = origins.get(field_name, cls)

        if field_info is None:
            # e.g. `-> strawberry.Private[int]` on a computed field
            if is_private(cls.model_computed_fields[field_name].return_type):
                continue
        else:
            if is_private(field_info.rebuild_annotation()):
                continue

            # `exclude=True` hides a field from pydantic's serialization, so we
            # hide it from the GraphQL output too
            if field_info.exclude is True and not is_input:
                continue

            if _annotation_is_maybe(field_info.annotation):
                rebuild_schema |= _check_maybe_field(
                    cls,
                    origin,
                    field_name,
                    field_info,
                    is_input=is_input,
                    is_interface=is_interface,
                )

        if (base_field := _get_strawberry_base_field(origin, field_name)) is not None:
            # pydantic sees the annotation of a field with a resolver, like
            # `label: str = strawberry.field(resolver=get_label)`, and makes it a
            # field of the model, with the resolver as its default value
            if base_field.base_resolver is not None:
                raise UnsupportedInheritedFieldError(
                    field_name=field_name, cls=cls, base=origin, reason="resolver"
                )

            # dataclasses don't keep a default factory on the class, so pydantic
            # doesn't see it and requires the field, which clients can omit when
            # it's nullable
            if (
                is_input
                and field_info is not None
                and field_info.is_required()
                and base_field.default_factory is not dataclasses.MISSING
            ):
                raise UnsupportedInheritedFieldError(
                    field_name=field_name,
                    cls=cls,
                    base=origin,
                    reason="default_factory",
                )

            # inputs replace the field's default with pydantic's below
            strawberry_field = copy.copy(base_field) if is_input else base_field

            if not is_input:
                _inherit_base_guards(
                    cls, origin, field_name, strawberry_field, plain=False
                )
        else:
            strawberry_field = _create_strawberry_field(
                cls, origin, field_name, field_info, is_input=is_input
            )

        if is_input and field_info is not None:
            _set_input_default(strawberry_field, field_info)

        fields.append(strawberry_field)

    if rebuild_schema:
        # the defaults of the `Maybe` fields are in the schema once it's built
        # again: without them, a field validator around the schema of a `Maybe`,
        # like `field_validator("*")`, makes pydantic require the field
        cls.model_rebuild(force=True)

    return fields


__all__ = [
    "check_serializers",
    "get_pydantic_fields",
    "get_resolver_fields",
    "get_type_var_map",
]
