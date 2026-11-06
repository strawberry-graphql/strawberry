from __future__ import annotations

import dataclasses
import sys
from functools import cached_property
from typing import Any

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


def _has_guards(field: StrawberryField) -> bool:
    """Whether the field has permission classes or extensions.

    They decide who can read the field and what it returns. Directives don't:
    they describe the field in the schema, like the ones of Apollo Federation,
    so a plain annotation can replace a field that only has directives.
    """
    return bool(field.permission_classes or field.extensions)


def _is_same_guard(first: object, second: object) -> bool:
    """Whether two permissions or extensions guard a field in the same way.

    Each declaration of a field usually creates its own instances, so they're
    the same when they have the same class and were set up with the same
    values: `HasRole("viewer")` isn't `HasRole("admin")`. Instances whose
    values can't be compared are only the same when they're equal.
    """
    from strawberry.extensions import FieldExtension
    from strawberry.permission import BasePermission

    if first is second:
        return True

    if isinstance(first, (list, tuple)):
        return (
            isinstance(second, (list, tuple))
            and len(first) == len(second)
            and all(_is_same_guard(a, b) for a, b in zip(first, second, strict=True))
        )

    if type(first) is not type(second):
        return False

    # instances without a `__dict__`, like the ones of a class using
    # `__slots__`, are compared like any other value
    if isinstance(first, (BasePermission, FieldExtension)) and hasattr(
        first, "__dict__"
    ):
        first_state, second_state = _get_state(first), _get_state(second)

        return first_state.keys() == second_state.keys() and all(
            _is_same_guard(value, second_state[name])
            for name, value in first_state.items()
        )

    try:
        return bool(first == second)
    except Exception:  # noqa: BLE001
        return False


def _get_state(guard: object) -> dict[str, object]:
    """The values an instance was set up with, without the ones it caches."""
    return {
        name: value
        for name, value in vars(guard).items()
        if not isinstance(getattr(type(guard), name, None), cached_property)
    }


def _have_same_guards(first: dataclasses.Field, second: dataclasses.Field) -> bool:
    """Whether two declarations of a field are guarded in the same way.

    They are when they have the same permissions, extensions and directives,
    and both or neither have a resolver. Such declarations are
    interchangeable, like the ones of a diamond's parents re-declaring a field
    in the same way. Which resolver is used isn't compared: the schema and the
    Python class pick the resolver of a diamond's parents in the same way.
    """
    if not isinstance(first, StrawberryField):
        first = StrawberryField()

    if not isinstance(second, StrawberryField):
        second = StrawberryField()

    return (
        list(first.permission_classes) == list(second.permission_classes)
        and _is_same_guard(first.extensions, second.extensions)
        and list(first.directives) == list(second.directives)
        and (first.base_resolver is None) == (second.base_resolver is None)
    )


def _check_inherited_fields_agree(cls: type[Any]) -> None:
    """Fail when a field inherited through a diamond is declared in two ways.

    Dataclasses copy the whole field table of each base, in reverse MRO
    order, so with `class Contract(Versioned, Restricted)` the field of
    `Document` that `Versioned` inherits is written after the one `Restricted`
    declares, and wins. The first class in the MRO declaring the field is
    `Restricted`, so when the two declarations have different guards, which
    one the type gets depends on the order of its bases: the type has to
    declare the field itself.
    """
    # the field dataclasses picked for each name, and the class declaring it
    chosen: dict[str, dataclasses.Field] = {
        field.name: field for field in dataclasses.fields(cls)
    }
    declared_on: dict[int, type] = {}
    # the first declaration in the MRO: going from the root, the fields a
    # class declares replace the ones it inherits, which were already seen
    first_declared: dict[str, dataclasses.Field] = {}

    for base in reversed(cls.__mro__):
        if "__dataclass_fields__" not in vars(base):
            continue

        for field in dataclasses.fields(base):
            if id(field) not in declared_on:
                declared_on[id(field)] = base
                first_declared[field.name] = field

    for name, field in chosen.items():
        declared = first_declared.get(name)

        if declared is None or declared is field:
            continue

        if not _have_same_guards(field, declared):
            raise ConflictingInheritedFieldsError(
                name,
                cls,
                chosen_from=declared_on[id(field)],
                declared_on=declared_on[id(declared)],
            )


def _get_fields(
    cls: type[Any], original_type_annotations: dict[str, type[Any]]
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
    # the base each inherited field comes from
    inherited_from: dict[str, type] = {}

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
            inherited_from.update(dict.fromkeys(base_fields, base))

    # Find the class the each field was originally defined on so we can use
    # that scope later when resolving the type, as it may have different names
    # available to it.
    origins: dict[str, type] = dict.fromkeys(cls.__annotations__, cls)

    for base in cls.__mro__:
        if has_object_definition(base):
            for field in base.__strawberry_definition__.fields:
                if field.python_name in base.__annotations__:
                    origins.setdefault(field.name, base)

    _check_inherited_fields_agree(cls)

    # then we can proceed with finding the fields for the current class
    for field in dataclasses.fields(cls):  # type: ignore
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
            # Only ignore Private fields that weren't defined using StrawberryFields
            if is_private(field.type):
                continue

            # a plain annotation on the class replaces the field it overrides
            # with one without permission classes or extensions, so overriding
            # a field that has them needs an explicit `strawberry.field()`
            if (
                field.name in cls.__annotations__
                and (inherited_field := fields.get(field.name)) is not None
                and _has_guards(inherited_field)
            ):
                raise GuardedFieldOverrideError(
                    field.name, cls, inherited_from=inherited_from[field.name]
                )

            origin = origins.get(field.name, cls)
            module = sys.modules[origin.__module__]

            field = StrawberryField(  # noqa: PLW2901
                python_name=field.name,
                graphql_name=None,
                type_annotation=StrawberryAnnotation(
                    annotation=field.type,
                    namespace=module.__dict__,
                ),
                origin=origin,
                default=getattr(cls, field.name, dataclasses.MISSING),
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
