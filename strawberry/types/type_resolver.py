from __future__ import annotations

import dataclasses
import sys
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

    mro = cls.__mro__

    return {
        name: sorted(
            (
                (base, field)
                for base, field in declared
                if not any(
                    other is not base and issubclass(other, base)
                    for other, _ in declared
                )
            ),
            key=lambda declaration: mro.index(declaration[0]),
        )
        for name, declared in declarations.items()
    }, declared_on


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

    # Find the class the each field was originally defined on so we can use
    # that scope later when resolving the type, as it may have different names
    # available to it.
    origins: dict[str, type] = dict.fromkeys(cls.__annotations__, cls)

    for base in cls.__mro__:
        if has_object_definition(base):
            for field in base.__strawberry_definition__.fields:
                if field.python_name in base.__annotations__:
                    origins.setdefault(field.name, base)

    inherited, declared_on = _get_inherited_declarations(cls)

    # then we can proceed with finding the fields for the current class
    for field in dataclasses.fields(cls):  # type: ignore
        declarations = inherited.get(field.name, [])

        # Dataclasses copy the whole field table of each base, in reverse MRO
        # order, so with `class Contract(Versioned, Restricted)`, where both
        # extend `Document`, the `body` that `Versioned` only inherits from
        # `Document` is written last and wins over the one `Restricted`
        # declares, which is the one Python gives the class. Which declaration
        # the type gets would depend on the order of its bases, so the type has
        # to declare the field itself.
        if id(field) in declared_on and field is not declarations[0][1]:
            raise ConflictingInheritedFieldsError(
                field.name,
                cls,
                chosen_from=declared_on[id(field)],
                declared_on=declarations[0][0],
            )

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

            # a plain annotation on the class replaces the fields it overrides
            # with one without permission classes or extensions, so overriding
            # a field that has them needs an explicit `strawberry.field()`
            if id(field) not in declared_on:
                for base, declaration in declarations:
                    if isinstance(declaration, StrawberryField) and _has_guards(
                        declaration
                    ):
                        raise GuardedFieldOverrideError(
                            field.name, cls, inherited_from=base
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
