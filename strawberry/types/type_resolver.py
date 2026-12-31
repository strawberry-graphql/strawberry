from __future__ import annotations

import copy
import dataclasses
import sys
from typing import TYPE_CHECKING, Any, TypeVar

from strawberry.annotation import StrawberryAnnotation
from strawberry.exceptions import (
    ConflictingInheritedFieldsError,
    FieldWithResolverAndDefaultFactoryError,
    FieldWithResolverAndDefaultValueError,
    GuardedFieldOverrideError,
    PrivateStrawberryFieldError,
)
from strawberry.types.base import has_object_definition
from strawberry.types.field import StrawberryField
from strawberry.types.private import is_private
from strawberry.types.unset import UNSET

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

FieldT = TypeVar("FieldT", bound=dataclasses.Field)


def _has_guards(field: dataclasses.Field) -> bool:
    """Whether the field has permission classes or extensions.

    They decide who can read the field and what it returns. Directives don't:
    they describe the field in the schema, like the ones of Apollo Federation,
    so a plain annotation can replace a field that only has directives.
    """
    return isinstance(field, StrawberryField) and bool(
        field.permission_classes or field.extensions
    )


def _get_guards(field: dataclasses.Field) -> tuple[tuple[type, ...], object]:
    """The permission classes of the field, and the field declaring its extensions.

    Two fields guard the same way when these are the same: permission classes
    are compared as classes, and extensions by the field declaring them, so
    the same declaration inherited through two parents is the same.
    """
    if not isinstance(field, StrawberryField):
        return (), None

    return tuple(field.permission_classes), field._extensions_declared_by


def _get_nearest_declarations(
    declared: Iterable[tuple[type, FieldT]], mro: Sequence[type]
) -> list[tuple[type, FieldT]]:
    """The declarations no other declaration overrides, in MRO order.

    The first one is the one Python gives the class.
    """
    declared = list(declared)

    return sorted(
        (
            (base, field)
            for base, field in declared
            if not any(
                other is not base and issubclass(other, base) for other, _ in declared
            )
        ),
        key=lambda declaration: mro.index(declaration[0]),
    )


def _get_inherited_declarations(
    cls: type[Any],
) -> tuple[dict[str, list[tuple[type, dataclasses.Field]]], dict[int, type]]:
    """The declarations of each field `cls` inherits that nothing overrides.

    For each field, this returns the declarations that no other inherited
    declaration overrides, in MRO order, so the first one is the one Python
    gives the class. It also returns the class declaring each inherited field,
    by the id of the field.
    """
    declarations: dict[str, list[tuple[type, dataclasses.Field]]] = {}
    declared_on: dict[int, type] = {}

    # going from the root, a field is declared on the first class it shows up on
    for base in reversed(cls.__mro__[1:]):
        if "__dataclass_fields__" not in vars(base):
            continue

        for field in dataclasses.fields(base):
            if id(field) not in declared_on:
                declared_on[id(field)] = base
                declarations.setdefault(field.name, []).append((base, field))

    return {
        name: _get_nearest_declarations(declared, cls.__mro__)
        for name, declared in declarations.items()
    }, declared_on


def _is_private_declaration(cls: type, field: dataclasses.Field) -> bool:
    # Explicit Strawberry fields cannot be private.
    if isinstance(field, StrawberryField):
        return False

    annotation = field.type
    if isinstance(annotation, str):
        annotation = _evaluate_annotation(
            annotation, sys.modules[cls.__module__].__dict__
        )

    return is_private(annotation)


def _get_field_declarations(
    cls: type,
) -> Iterator[tuple[type, dataclasses.Field, list[tuple[type, dataclasses.Field]]]]:
    """Yield the declaring class, effective field and inherited declarations.

    Dataclasses copy entire field tables in reverse MRO order. In a diamond
    the first base can therefore supply a grandparent's field even though
    the second base overrides it. Keep the dataclass field for resolvers
    and defaults, unless the nearest declaration changes its visibility.
    Check both declarations for conflicting guards in either case.
    """
    inherited, declared_on = _get_inherited_declarations(cls)

    for field in dataclasses.fields(cls):
        declarations = inherited.get(field.name, [])
        if id(field) not in declared_on:
            yield cls, field, declarations
            continue

        origin = declared_on[id(field)]
        if all(declaration is not field for _, declaration in declarations):
            nearest, override = declarations[0]
            declarations = [(origin, field), *declarations]
            if _is_private_declaration(origin, field) != _is_private_declaration(
                nearest, override
            ):
                yield nearest, override, declarations
                continue

        yield origin, field, declarations


def _check_guards_agree(
    field_name: str,
    cls: type,
    declarations: Sequence[tuple[type, dataclasses.Field]],
    *,
    permission_classes: bool = True,
    extensions: bool = True,
) -> None:
    """Raise when the inherited declarations of a field guard it differently.

    Which of them the type gets would depend on the order of its bases, so the
    type has to say which permission classes and extensions the field has.
    Only the guards selected by `permission_classes` and `extensions` are
    compared.
    """
    first_base, first = declarations[0]
    first_permission_classes, first_extensions = _get_guards(first)

    for base, declaration in declarations[1:]:
        other_permission_classes, other_extensions = _get_guards(declaration)

        if (
            permission_classes and other_permission_classes != first_permission_classes
        ) or (extensions and other_extensions is not first_extensions):
            raise ConflictingInheritedFieldsError(
                field_name, cls, inherited_from=(first_base, base)
            )


def _inherit_guards(
    field: StrawberryField | None,
    field_name: str,
    cls: type,
    declarations: Sequence[tuple[type, dataclasses.Field]],
) -> None:
    """Give a field the guards of the inherited fields it overrides.

    `field` is `None` for a plain annotation, like `email: str`, which can't
    override a field with permission classes or extensions. A
    `strawberry.field()` keeps the permission classes of the field it
    overrides unless it passes `permission_classes`, and its extensions unless
    it passes `extensions`. Extensions can depend on the resolver, so they're
    only kept when the resolver stays the same.
    """
    if not declarations:
        return

    if field is None:
        for base, declaration in declarations:
            if _has_guards(declaration):
                raise GuardedFieldOverrideError(field_name, cls, inherited_from=base)

        return

    inherit_permission_classes = not field._permission_classes_given
    inherit_extensions = field._own_extensions is None

    if not inherit_permission_classes and not inherit_extensions:
        return

    _check_guards_agree(
        field_name,
        cls,
        declarations,
        permission_classes=inherit_permission_classes,
        extensions=inherit_extensions,
    )

    base, parent = declarations[0]

    if not isinstance(parent, StrawberryField):
        return

    permission_classes = (
        parent.permission_classes
        if inherit_permission_classes
        else field.permission_classes
    )
    extensions = field._own_extensions or []
    extensions_declared_by = field._extensions_declared_by

    if inherit_extensions and parent._own_extensions:
        # e.g. a field with a resolver whose extension changes its result
        if field.base_resolver is not None or parent.base_resolver is not None:
            raise GuardedFieldOverrideError(
                field_name, cls, inherited_from=base, reason="resolver"
            )

        # extensions keep state about the field they're applied to
        extensions = [copy.copy(extension) for extension in parent._own_extensions]
        extensions_declared_by = parent._extensions_declared_by
    elif permission_classes == field.permission_classes:
        return

    field._replace_guards(permission_classes, extensions, extensions_declared_by)


def _evaluate_annotation(annotation: str, namespace: dict[str, Any]) -> object:
    """Evaluate a string annotation, returning it as it is when it can't be yet.

    It can name a type that is defined later, which is found when the type of
    the field is resolved.
    """
    try:
        return StrawberryAnnotation(annotation, namespace=namespace).evaluate()
    except Exception:  # noqa: BLE001
        return annotation


def _get_fields(
    cls: type[Any],
    original_type_annotations: dict[str, type[Any]],
    *,
    is_input: bool = False,
) -> list[StrawberryField]:
    """Get all the strawberry fields off a strawberry.type cls.

    This function returns a list of StrawberryFields (one for each field item), while
    also paying attention the name and typing of the field.

    StrawberryFields can be defined on a strawberry.type class as either a dataclass-
    style field or using strawberry.field as a decorator.

    ```python
    import strawberry


    @strawberry.type
    class Query:
        type_1a: int = 5
        type_1b: int = strawberry.field(...)
        type_1c: int = strawberry.field(resolver=...)

        @strawberry.field
        def type_2(self) -> int: ...
    ```

    Type #1:
        A pure dataclass-style field. Will not have a StrawberryField; one will need to
        be created in this function. Type annotation is required.

    Type #2:
        A field defined using @strawberry.field as a decorator around the resolver. The
        resolver must be type-annotated.

    The StrawberryField.python_name value will be assigned to the field's name on the
    class if one is not set by either using an explicit strawberry.field(name=...) or by
    passing a named function (i.e. not an anonymous lambda) to strawberry.field
    (typically as a decorator).
    """
    fields: dict[str, StrawberryField] = {}

    # before trying to find any fields, let's first add the fields defined in
    # parent classes, we do this by checking if parents have a type definition
    for base in cls.__bases__:
        if has_object_definition(base):
            base_fields = {
                field.python_name: field
                for field in base.__strawberry_definition__.fields
            }

            # Add base's fields to cls' fields
            fields = {**fields, **base_fields}

    for declaring_class, field, declarations in _get_field_declarations(cls):
        if (
            isinstance(field, StrawberryField)
            and field.type_annotation is None
            and field.name is not None
            and field.name in cls.__annotations__
        ):
            # ``dataclasses`` assigns annotations through ``StrawberryField.type``.
            # A literal ``None`` is otherwise mistaken for its initialization value.
            field.type_annotation = StrawberryAnnotation(
                annotation=cls.__annotations__[field.name]
            )

        # permission classes and extensions don't do anything on input fields,
        # so input types can override fields that have them
        if is_input:
            pass
        elif declaring_class is cls:
            # a field the type declares, which can override inherited ones. A
            # `strawberry.Private` annotation hides the inherited field instead,
            # see below
            annotation = field.type
            if isinstance(annotation, str) and declarations:
                annotation = _evaluate_annotation(
                    annotation, sys.modules[cls.__module__].__dict__
                )

            if isinstance(field, StrawberryField) or not is_private(annotation):
                _inherit_guards(
                    field if isinstance(field, StrawberryField) else None,
                    field.name,
                    cls,
                    declarations,
                )
        else:
            _check_guards_agree(field.name, cls, declarations)

        if isinstance(field, StrawberryField):
            # Check that the field type is not Private
            if is_private(field.type):
                raise PrivateStrawberryFieldError(field.python_name, cls)

            # Check that default is not set if a resolver is defined
            if (
                field.default is not dataclasses.MISSING
                and field.default is not UNSET
                and field.base_resolver is not None
            ):
                raise FieldWithResolverAndDefaultValueError(
                    field.python_name, cls.__name__
                )

            # Check that default_factory is not set if a resolver is defined
            # Note: using getattr because of this issue:
            # https://github.com/python/mypy/issues/6910
            default_factory = getattr(field, "default_factory", None)
            if (
                default_factory is not dataclasses.MISSING
                and default_factory is not UNSET
                and field.base_resolver is not None
            ):
                raise FieldWithResolverAndDefaultFactoryError(
                    field.python_name, cls.__name__
                )

            # we make sure that the origin is either the field's resolver when
            # called as:
            #
            # >>> @strawberry.field
            # ... def x(self): ...
            #
            # or the class where this field was defined, so we always have
            # the correct origin for determining field types when resolving
            # the types.
            field.origin = field.origin or cls

            # Set the correct namespace for annotations if a namespace isn't
            # already set
            # Note: We do this here rather in the `Strawberry.type` setter
            # function because at that point we don't have a link to the object
            # type that the field as attached to.
            if (
                isinstance(field.type_annotation, StrawberryAnnotation)
                and field.type_annotation.namespace is None
            ):
                field.type_annotation.set_namespace_from_field(field)

        # Create a StrawberryField for fields that didn't use strawberry.field
        else:
            # A Private override is absent from the parent's GraphQL fields,
            # but its dataclass field still identifies the declaring module.
            module = sys.modules[declaring_class.__module__]
            annotation = field.type

            if isinstance(annotation, str) and declarations:
                annotation = _evaluate_annotation(annotation, module.__dict__)

            # Only ignore Private fields that weren't defined using StrawberryFields
            if is_private(annotation):
                # the private field may hide a field inherited from a parent
                # type, which must not stay in the schema
                fields.pop(field.name, None)
                continue

            field = StrawberryField(  # noqa: PLW2901
                python_name=field.name,
                graphql_name=None,
                type_annotation=StrawberryAnnotation(
                    annotation=field.type,
                    namespace=module.__dict__,
                ),
                # A plain dataclass supplies the annotation, not a GraphQL type.
                origin=declaring_class
                if has_object_definition(declaring_class)
                else cls,
                # Class lookup can find a different base's default than the
                # one the dataclass constructor uses in a diamond.
                default=field.default,
                default_factory=field.default_factory
                if is_input
                else dataclasses.MISSING,
            )

        field_name = field.python_name

        assert_message = "Field must have a name by the time the schema is generated"
        assert field_name is not None, assert_message

        if field.name in original_type_annotations:
            field.type = original_type_annotations[field.name]
            field.type_annotation = StrawberryAnnotation(annotation=field.type)

        # TODO: Raise exception if field_name already in fields
        fields[field_name] = field

    return list(fields.values())


__all__ = ["_get_fields"]
