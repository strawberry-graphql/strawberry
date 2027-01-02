from __future__ import annotations

import contextlib
import copy
import dataclasses
import sys
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from functools import cached_property
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    NoReturn,
    TypeAlias,
    TypeVar,
    Union,
    get_args,
    get_origin,
    overload,
)

from strawberry.annotation import StrawberryAnnotation
from strawberry.exceptions import (
    InvalidArgumentTypeError,
    InvalidDefaultFactoryError,
    InvalidStrawberryFieldAnnotationError,
    MultipleStrawberryFieldsError,
    UnresolvedStrawberryFieldError,
)
from strawberry.types.base import (
    StrawberryType,
    WithStrawberryObjectDefinition,
    copy_object_type_with,
    has_object_definition,
)
from strawberry.types.private import is_private
from strawberry.types.union import StrawberryUnion

from .fields.resolver import StrawberryResolver

if TYPE_CHECKING:
    import builtins
    from typing import Literal, Self

    from strawberry.extensions.field_extension import FieldExtension
    from strawberry.permission import BasePermission
    from strawberry.types.arguments import StrawberryArgument
    from strawberry.types.base import StrawberryObjectDefinition
    from strawberry.types.info import Info

T = TypeVar("T")

_RESOLVER_TYPE_SYNC: TypeAlias = Union[
    StrawberryResolver[T],
    Callable[..., T],
    "staticmethod[Any, T]",
    "classmethod[Any, Any, T]",
]

_RESOLVER_TYPE_ASYNC: TypeAlias = (
    Callable[..., Coroutine[Any, Any, T]] | Callable[..., Awaitable[T]]
)

_RESOLVER_TYPE: TypeAlias = _RESOLVER_TYPE_SYNC[T] | _RESOLVER_TYPE_ASYNC[T]


class UNRESOLVED:
    def __new__(cls) -> NoReturn:
        raise TypeError("UNRESOLVED is a sentinel and cannot be instantiated.")


FieldType: TypeAlias = (
    StrawberryType | type[WithStrawberryObjectDefinition | UNRESOLVED]
)


def _is_generic(resolver_type: StrawberryType | type) -> bool:
    """Returns True if `resolver_type` is generic else False."""
    if isinstance(resolver_type, StrawberryType):
        return resolver_type.is_graphql_generic

    # solves the Generic subclass case
    if has_object_definition(resolver_type):
        return resolver_type.__strawberry_definition__.is_graphql_generic

    return False


class StrawberryField(dataclasses.Field):
    type_annotation: StrawberryAnnotation | None
    default_resolver: Callable[[Any, str], object] = getattr

    def __init__(  # noqa: PLR0917
        self,
        python_name: str | None = None,
        graphql_name: str | None = None,
        type_annotation: StrawberryAnnotation | None = None,
        origin: type | Callable | staticmethod | classmethod | None = None,
        is_subscription: bool = False,
        description: str | None = None,
        base_resolver: StrawberryResolver | None = None,
        permission_classes: list[type[BasePermission]] | None = None,
        default: object = dataclasses.MISSING,
        default_factory: Callable[[], Any] | object = dataclasses.MISSING,
        metadata: Mapping[Any, Any] | None = None,
        deprecation_reason: str | None = None,
        directives: Sequence[object] = (),
        extensions: list[FieldExtension] | None = None,
    ) -> None:
        # basic fields are fields with no provided resolver
        is_basic_field = not base_resolver

        kwargs: Any = {
            "kw_only": True,
        }

        # doc was added to python 3.14 and it is required
        if sys.version_info >= (3, 14):
            kwargs["doc"] = None

        super().__init__(
            default=default,
            default_factory=default_factory,  # type: ignore
            init=is_basic_field,
            repr=is_basic_field,
            compare=is_basic_field,
            hash=None,
            metadata=metadata or {},
            **kwargs,
        )

        self.graphql_name = graphql_name
        if python_name is not None:
            self.python_name = python_name

        self.type_annotation = type_annotation
        # Cache the exact annotation object after successful validation and
        # resolution so replacing `type_annotation` automatically revalidates it.
        self._validated_type_annotation: StrawberryAnnotation | None = None

        self.description: str | None = description
        self.origin = origin

        self._arguments: list[StrawberryArgument] | None = None
        self._base_resolver: StrawberryResolver | None = None
        self._resolver_from_extension = False
        if base_resolver is not None:
            self.base_resolver = base_resolver

        # Note: StrawberryField.default is the same as
        # StrawberryField.default_value except that `.default` uses
        # `dataclasses.MISSING` to represent an "undefined" value and
        # `.default_value` uses `UNSET`
        self.default_value = default
        if callable(default_factory):
            try:
                self.default_value = default_factory()
            except TypeError as exc:
                raise InvalidDefaultFactoryError from exc

        self.is_subscription = is_subscription

        self.directives = list(directives)
        self.extensions: list[FieldExtension] = []
        self._permission_extension: FieldExtension | None = None
        self._set_guards(list(permission_classes or ()), list(extensions or ()))

        # A field overriding an inherited one keeps the permission classes and
        # extensions of that field unless it passes its own, see `_get_fields`
        self._permission_classes_given = permission_classes is not None
        self._set_own_extensions(extensions)
        self.deprecation_reason = deprecation_reason

    def _set_own_extensions(self, extensions: list[FieldExtension] | None) -> None:
        """Set the extensions the field declares, `None` when it doesn't pass any.

        They're told apart from the ones added for the field, like the
        permission extension or the one of `relay.connection()`, which an
        override doesn't inherit. `_extensions_declared_by` is the field that
        declares them, so the same declaration inherited through two parents
        counts once.
        """
        self._own_extensions: list[FieldExtension] | None = (
            list(extensions) if extensions is not None else None
        )
        self._extensions_declared_by: StrawberryField | None = (
            self if extensions else None
        )

    def _set_guards(
        self,
        permission_classes: list[type[BasePermission]],
        extensions: list[FieldExtension],
    ) -> None:
        permission_extension: FieldExtension | None = None

        # Automatically add the permissions extension, before changing the
        # field, so a permission class that fails to instantiate leaves it as
        # it was
        if permission_classes:
            from strawberry.permission import PermissionExtension

            permission_instances = [
                permission_class() for permission_class in permission_classes
            ]
            permission_extension = PermissionExtension(
                permission_instances, use_directives=False
            )
            # Append to make it run first (last is outermost)
            extensions = [*extensions, permission_extension]

        self.permission_classes: list[type[BasePermission]] = permission_classes
        self.extensions = extensions
        self._permission_extension = permission_extension

    def _replace_guards(
        self,
        permission_classes: list[type[BasePermission]],
        extensions: list[FieldExtension],
        extensions_declared_by: StrawberryField | None,
    ) -> None:
        """Replace the permission classes and the extensions the field declares.

        The extensions added for the field, like the one of
        `relay.connection()`, are kept.
        """
        own_extensions = self._own_extensions or []
        added_extensions = [
            extension
            for extension in self.extensions
            if extension is not self._permission_extension
            and all(extension is not own for own in own_extensions)
        ]

        self._set_guards(list(permission_classes), [*extensions, *added_extensions])
        self._own_extensions = list(extensions)
        self._extensions_declared_by = extensions_declared_by

    def _copy_guards(self, other: StrawberryField) -> None:
        """Give the field the permission classes and extensions of `other`."""
        self.permission_classes = other.permission_classes[:]
        self.extensions = other.extensions[:]
        self._permission_extension = other._permission_extension
        self._permission_classes_given = other._permission_classes_given
        self._own_extensions = (
            other._own_extensions[:] if other._own_extensions is not None else None
        )
        self._extensions_declared_by = other._extensions_declared_by

    def __copy__(self) -> Self:
        new_field = type(self)(
            python_name=self.python_name,
            graphql_name=self.graphql_name,
            type_annotation=self.type_annotation,
            origin=self.origin,
            is_subscription=self.is_subscription,
            description=self.description,
            base_resolver=self.base_resolver,
            default=self.default,
            default_factory=self.default_factory,
            metadata=self.metadata.copy() if self.metadata is not None else None,
            deprecation_reason=self.deprecation_reason,
            directives=self.directives[:] if self.directives is not None else [],
        )
        new_field._copy_guards(self)
        new_field._resolver_from_extension = self._resolver_from_extension
        new_field._arguments = (
            self._arguments[:] if self._arguments is not None else None
        )
        return new_field

    def __call__(self, resolver: _RESOLVER_TYPE) -> Self:
        """Add a resolver to the field."""
        # Allow for StrawberryResolvers or bare functions to be provided
        if not isinstance(resolver, StrawberryResolver):
            resolver = StrawberryResolver(resolver)

        for argument in resolver.arguments:
            if isinstance(argument.type_annotation.annotation, str):
                continue

            try:
                argument_type = argument.type
            except NameError:
                # Python 3.14: a type defined later in the module, resolved
                # when the schema is built, as a string annotation is.
                continue

            if is_private(argument_type) or isinstance(argument_type, StrawberryUnion):
                raise InvalidArgumentTypeError(
                    resolver,
                    argument,
                )

            if (
                has_object_definition(argument_type)
                and argument_type.__strawberry_definition__.is_interface
            ):
                raise InvalidArgumentTypeError(
                    resolver,
                    argument,
                )

        self.base_resolver = resolver

        return self

    def get_result(
        self, source: Any, info: Info | None, args: list[Any], kwargs: Any
    ) -> Awaitable[Any] | Any:
        """Calls the resolver defined for the StrawberryField.

        If the field doesn't have a resolver defined we default
        to using the default resolver specified in StrawberryConfig.
        """
        if self.base_resolver:
            return self.base_resolver(*args, **kwargs)

        return self.default_resolver(source, self.python_name)

    @property
    def is_basic_field(self) -> bool:
        """Returns a boolean indicating if the field is a basic field.

        A "basic" field us a field that has no resolver or
        permission classes, i.e. it just returns the relevant attribute from
        the source object. If it is a basic field we can avoid constructing
        an `Info` object and running any permission checks in the resolver
        which improves performance.
        """
        return not self.base_resolver and not self.extensions

    @property
    def arguments(self) -> list[StrawberryArgument]:
        if self._arguments is None:
            self._arguments = self.base_resolver.arguments if self.base_resolver else []

        return self._arguments

    @arguments.setter
    def arguments(self, value: list[StrawberryArgument]) -> None:
        self._arguments = value

    @property
    def is_graphql_generic(self) -> bool:
        if self.base_resolver:
            return self.base_resolver.is_graphql_generic or _is_generic(self.type)

        return _is_generic(self.type)

    def _python_name(self) -> str | None:
        if self.name:
            return self.name

        if self.base_resolver:
            return self.base_resolver.name

        return None

    def _set_python_name(self, name: str) -> None:
        self.name = name

    python_name: str = property(_python_name, _set_python_name)  # type: ignore[assignment]

    @property
    def base_resolver(self) -> StrawberryResolver | None:
        return self._base_resolver

    @base_resolver.setter
    def base_resolver(self, resolver: StrawberryResolver) -> None:
        self._base_resolver = resolver
        self._resolver_from_extension = False

        # Don't add field to __init__, __repr__ and __eq__ once it has a resolver
        self.init = False
        self.compare = False
        self.repr = False

        # TODO: See test_resolvers.test_raises_error_when_argument_annotation_missing
        #       (https://github.com/strawberry-graphql/strawberry/blob/8e102d3/tests/types/test_resolvers.py#L89-L98)
        #
        #       Currently we expect the exception to be thrown when the StrawberryField
        #       is constructed, but this only happens if we explicitly retrieve the
        #       arguments.
        #
        #       If we want to change when the exception is thrown, this line can be
        #       removed.
        _ = resolver.arguments

    @property
    def type(self) -> FieldType:
        return self.resolve_type()

    @type.setter
    def type(self, type_: Any) -> None:
        # Note: we aren't setting a namespace here for the annotation. That
        # happens in the `_get_fields` function in `types/type_resolver` so
        # that we have access to the correct namespace for the object type
        # the field is attached to.
        self.type_annotation = StrawberryAnnotation.from_annotation(
            type_, namespace=None
        )

    # TODO: add this to arguments (and/or move it to StrawberryType)
    @property
    def type_params(self) -> list[TypeVar]:
        if has_object_definition(self.type):
            parameters = getattr(self.type, "__parameters__", None)

            return list(parameters) if parameters else []

        # TODO: Consider making leaf types always StrawberryTypes, maybe a
        #       StrawberryBaseType or something
        if isinstance(self.type, StrawberryType):
            return self.type.type_params
        return []

    def resolve_type(
        self,
        *,
        type_definition: StrawberryObjectDefinition | None = None,
    ) -> FieldType:
        # We return UNRESOLVED by default, which means this case will raise a
        # MissingReturnAnnotationError exception in _check_field_annotations
        resolved: FieldType = UNRESOLVED  # type: ignore[assignment]

        # We are catching NameError because dataclasses tries to fetch the type
        # of the field from the class before the class is fully defined.
        # This triggers a NameError error when using forward references because
        # our `type` property tries to find the field type from the global namespace
        # but it is not yet defined.
        with contextlib.suppress(NameError):
            # Prioritise the field type over the resolver return type
            if self.type_annotation is not None:
                type_annotation = self.type_annotation
                validated = type_annotation is self._validated_type_annotation
                if not validated:
                    validated = self._validate_type_annotation(
                        type_annotation._evaluated_annotation
                    )

                resolved = type_annotation.resolve(
                    type_definition=type_definition,
                    origin=self.origin if isinstance(self.origin, type) else None,
                )
                if validated:
                    self._validated_type_annotation = type_annotation
            elif self.base_resolver is not None and self.base_resolver.type is not None:
                # Handle unannotated functions (such as lambdas)
                # Generics will raise MissingTypesForGenericError later
                # on if we let it be returned. So use `type_annotation` instead
                # which is the same behaviour as having no type information.
                resolved = self.base_resolver.type

        return resolved

    def _validate_type_annotation(self, annotation: object) -> bool:
        """Fail when a `strawberry.field()` is left in the annotation of the field.

        The options of a `strawberry.field()` are only read from the annotation
        of a class attribute when the type is created, so one found when the
        type of the field is resolved, in the return annotation of a resolver
        or in an alias defined after the type, would be ignored.

        Returns whether the check ran: it needs the name of the field and the
        type it belongs to, which aren't set while the dataclass is created.
        """
        if self.python_name is None or not isinstance(self.origin, type):
            return False

        resolver = self.base_resolver
        resolver_annotation = resolver.type_annotation if resolver else None
        self._check_annotation_has_no_field(
            annotation,
            resolver=resolver if resolver_annotation is self.type_annotation else None,
        )

        # the return annotation of the resolver, when the annotation of the
        # attribute replaces it, like `a: str = strawberry.field(resolver=fn)`
        if (
            resolver_annotation is not None
            and resolver_annotation is not self.type_annotation
        ):
            # this annotation isn't the type of the field, so one that can't be
            # evaluated, e.g. because it names a type that doesn't exist, is
            # left alone, like it is when the type of the field is resolved
            try:
                evaluated = resolver_annotation._evaluated_annotation
            except Exception:  # noqa: BLE001
                # A forward reference may resolve when the schema is built.
                return False

            self._check_annotation_has_no_field(evaluated, resolver=resolver)

        return True

    def _check_annotation_has_no_field(
        self, annotation: object, *, resolver: StrawberryResolver | None
    ) -> None:
        if not _contains_strawberry_field(annotation, at_field_annotation_root=False):
            return

        assert self.python_name is not None
        assert isinstance(self.origin, type)

        # nested in a wrapper, like `list[Annotated[str, strawberry.field()]]`
        if _contains_strawberry_field(annotation):
            raise InvalidStrawberryFieldAnnotationError(
                field_name=self.python_name,
                cls=self.origin,
            )

        # A resolver or an explicit field (e.g. graphql_type=...) already
        # defines this field. A plain attribute only gets a StrawberryField
        # later, when the class is processed.
        if resolver is not None or (
            dataclasses.is_dataclass(self.origin)
            and isinstance(
                self.origin.__dataclass_fields__.get(self.python_name), StrawberryField
            )
        ):
            raise MultipleStrawberryFieldsError(
                self.python_name, self.origin, resolver=resolver
            )

        # A plain attribute can still contain field options if the alias
        # wasn't defined when the class was processed.
        raise UnresolvedStrawberryFieldError(
            self.python_name, self.origin, undefined_names=()
        )

    def copy_with(
        self, type_var_map: Mapping[str, StrawberryType | builtins.type]
    ) -> Self:
        new_field = copy.copy(self)

        override_type: StrawberryType | type[WithStrawberryObjectDefinition] | None = (
            None
        )
        type_ = self.resolve_type()
        if has_object_definition(type_):
            type_definition = type_.__strawberry_definition__

            if type_definition.is_graphql_generic:
                override_type = copy_object_type_with(type_, type_var_map)
        elif isinstance(type_, StrawberryType):
            override_type = type_.copy_with(type_var_map)

        if override_type is not None:
            new_field.type_annotation = StrawberryAnnotation(
                override_type,
                namespace=(
                    self.type_annotation.namespace if self.type_annotation else None
                ),
            )

        if self.base_resolver is not None:
            new_field.base_resolver = self.base_resolver.copy_with(type_var_map)

        return new_field

    @property
    def _has_async_base_resolver(self) -> bool:
        return self.base_resolver is not None and self.base_resolver.is_async

    @cached_property
    def is_async(self) -> bool:
        return self._has_async_base_resolver


def _contains_strawberry_field(
    annotation: object,
    *,
    at_field_annotation_root: bool = True,
) -> bool:
    if get_origin(annotation) is Annotated:
        annotation, *metadata = get_args(annotation)
        if not at_field_annotation_root and any(
            isinstance(item, StrawberryField) for item in metadata
        ):
            return True

        return _contains_strawberry_field(
            annotation,
            at_field_annotation_root=at_field_annotation_root,
        )

    return any(
        _contains_strawberry_field(arg, at_field_annotation_root=False)
        for arg in get_args(annotation)
    )


def get_annotated_field(
    annotation: object, *, cls: type, field_name: str
) -> tuple[object, StrawberryField | None]:
    """Split an annotation into its type and its `strawberry.field()`, if any.

    For `Annotated[int, strawberry.field(name="age"), Doc("...")]` that's
    `Annotated[int, Doc("...")]` and the field, as the rest of the metadata, like
    `strawberry.lazy()`, is kept. A `strawberry.field()` can only be used once,
    in the outermost `Annotated`.
    """
    if get_origin(annotation) is Annotated:
        type_, *metadata = get_args(annotation)
    else:
        type_, metadata = annotation, []

    fields = [item for item in metadata if isinstance(item, StrawberryField)]

    if len(fields) > 1:
        raise MultipleStrawberryFieldsError(field_name=field_name, cls=cls)

    if _contains_strawberry_field(annotation):
        raise InvalidStrawberryFieldAnnotationError(field_name=field_name, cls=cls)

    if not fields:
        return annotation, None

    metadata = [item for item in metadata if not isinstance(item, StrawberryField)]

    return (Annotated[(type_, *metadata)] if metadata else type_), fields[0]


# NOTE: we are separating the sync and async resolvers because using both
# in the same function will cause mypy to raise an error. Not sure if it is a bug


@overload
def field(
    *,
    resolver: _RESOLVER_TYPE_ASYNC[T],
    name: str | None = None,
    is_subscription: bool = False,
    description: str | None = None,
    init: Literal[False] = False,
    permission_classes: list[type[BasePermission]] | None = None,
    deprecation_reason: str | None = None,
    default: Any = dataclasses.MISSING,
    default_factory: Callable[..., object] | object = dataclasses.MISSING,
    metadata: Mapping[Any, Any] | None = None,
    directives: Sequence[object] | None = (),
    extensions: list[FieldExtension] | None = None,
    graphql_type: Any | None = None,
) -> T: ...


@overload
def field(
    *,
    resolver: _RESOLVER_TYPE_SYNC[T],
    name: str | None = None,
    is_subscription: bool = False,
    description: str | None = None,
    init: Literal[False] = False,
    permission_classes: list[type[BasePermission]] | None = None,
    deprecation_reason: str | None = None,
    default: Any = dataclasses.MISSING,
    default_factory: Callable[..., object] | object = dataclasses.MISSING,
    metadata: Mapping[Any, Any] | None = None,
    directives: Sequence[object] | None = (),
    extensions: list[FieldExtension] | None = None,
    graphql_type: Any | None = None,
) -> T: ...


@overload
def field(
    *,
    name: str | None = None,
    is_subscription: bool = False,
    description: str | None = None,
    init: Literal[True] = True,
    permission_classes: list[type[BasePermission]] | None = None,
    deprecation_reason: str | None = None,
    default: Any = dataclasses.MISSING,
    default_factory: Callable[..., object] | object = dataclasses.MISSING,
    metadata: Mapping[Any, Any] | None = None,
    directives: Sequence[object] | None = (),
    extensions: list[FieldExtension] | None = None,
    graphql_type: Any | None = None,
) -> Any: ...


@overload
def field(
    resolver: _RESOLVER_TYPE_ASYNC[T],
    *,
    name: str | None = None,
    is_subscription: bool = False,
    description: str | None = None,
    permission_classes: list[type[BasePermission]] | None = None,
    deprecation_reason: str | None = None,
    default: Any = dataclasses.MISSING,
    default_factory: Callable[..., object] | object = dataclasses.MISSING,
    metadata: Mapping[Any, Any] | None = None,
    directives: Sequence[object] | None = (),
    extensions: list[FieldExtension] | None = None,
    graphql_type: Any | None = None,
) -> StrawberryField: ...


@overload
def field(
    resolver: _RESOLVER_TYPE_SYNC[T],
    *,
    name: str | None = None,
    is_subscription: bool = False,
    description: str | None = None,
    permission_classes: list[type[BasePermission]] | None = None,
    deprecation_reason: str | None = None,
    default: Any = dataclasses.MISSING,
    default_factory: Callable[..., object] | object = dataclasses.MISSING,
    metadata: Mapping[Any, Any] | None = None,
    directives: Sequence[object] | None = (),
    extensions: list[FieldExtension] | None = None,
    graphql_type: Any | None = None,
) -> StrawberryField: ...


def field(
    resolver: _RESOLVER_TYPE[Any] | None = None,
    *,
    name: str | None = None,
    is_subscription: bool = False,
    description: str | None = None,
    permission_classes: list[type[BasePermission]] | None = None,
    deprecation_reason: str | None = None,
    default: Any = dataclasses.MISSING,
    default_factory: Callable[..., object] | object = dataclasses.MISSING,
    metadata: Mapping[Any, Any] | None = None,
    directives: Sequence[object] | None = (),
    extensions: list[FieldExtension] | None = None,
    graphql_type: Any | None = None,
    # This init parameter is used by PyRight to determine whether this field
    # is added in the constructor or not. It is not used to change
    # any behavior at the moment.
    init: Literal[True, False] | None = None,
) -> Any:
    """Annotates a method or property as a GraphQL field.

    Args:
        resolver: The resolver for the field. This can be a function or a `StrawberryResolver`.
        name: The GraphQL name of the field.
        is_subscription: Whether the field is a subscription field.
        description: The GraphQL description of the field.
        permission_classes: The permission classes required to access the field.
        deprecation_reason: The deprecation reason for the field.
        default: The default value for the field.
        default_factory: The default factory for the field.
        metadata: The metadata for the field.
        directives: The directives for the field.
        extensions: The extensions for the field.
        graphql_type: The GraphQL type for the field, useful when you want to use a
            different type in the resolver than the one in the schema.
        init: This parameter is used by PyRight to determine whether this field is
            added in the constructor or not. It is not used to change any behavior
            at the moment.

    Returns:
        The field.

    This is normally used inside a type declaration:

    ```python
    import strawberry


    @strawberry.type
    class X:
        field_abc: str = strawberry.field(description="ABC")

        @strawberry.field(description="ABC")
        def field_with_resolver(self) -> str:
            return "abc"
    ```

    it can be used both as decorator and as a normal function.
    """
    type_annotation = StrawberryAnnotation.from_annotation(graphql_type)

    field_ = StrawberryField(
        python_name=None,
        graphql_name=name,
        type_annotation=type_annotation,
        description=description,
        is_subscription=is_subscription,
        permission_classes=permission_classes,
        deprecation_reason=deprecation_reason,
        default=default,
        default_factory=default_factory,
        metadata=metadata,
        directives=directives or (),
        extensions=extensions,
    )

    if resolver:
        assert init is not True, "Can't set init as True when passing a resolver."
        return field_(resolver)
    return field_


__all__ = ["StrawberryField", "field", "get_annotated_field"]
