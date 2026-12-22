from __future__ import annotations

import copy
import dataclasses
import inspect
import sys
from typing import (
    TYPE_CHECKING,
    Any,
    NamedTuple,
    cast,
)

from strawberry.experimental.pydantic._compat import (
    CompatModelField,
    PydanticCompat,
    is_model_instance,
    smart_deepcopy,
)
from strawberry.experimental.pydantic.exceptions import (
    AutoFieldsNotInBaseModelError,
    BothDefaultAndDefaultFactoryDefinedError,
    UnregisteredTypeException,
)
from strawberry.types.private import is_private
from strawberry.types.type_resolver import _evaluate_annotation
from strawberry.types.unset import UNSET
from strawberry.utils.typing import (
    get_list_annotation,
    get_optional_annotation,
    is_list,
    is_optional,
)

if TYPE_CHECKING:
    from pydantic import BaseModel
    from pydantic.typing import NoArgAnyCallable


def normalize_type(type_: type) -> Any:
    if is_list(type_):
        return list[normalize_type(get_list_annotation(type_))]  # type: ignore

    if is_optional(type_):
        return get_optional_annotation(type_)

    return type_


def get_strawberry_type_from_model(type_: Any) -> Any:
    if hasattr(type_, "_strawberry_type"):
        return type_._strawberry_type
    raise UnregisteredTypeException(type_)


def get_private_fields(cls: type) -> list[dataclasses.Field]:
    private_fields = []

    for field in dataclasses.fields(cls):
        annotation = field.type

        # a string annotation, as written with `from __future__ import
        # annotations`, is evaluated in the module of the class that declares
        # the field, which can be a parent type. The field is copied with the
        # evaluated annotation, as the class built from it can be in another
        # module
        if isinstance(annotation, str):
            origin = next(
                base
                for base in cls.__mro__
                if field.name in inspect.get_annotations(base)
            )
            annotation = _evaluate_annotation(
                annotation, sys.modules[origin.__module__].__dict__
            )

        if not is_private(annotation):
            continue

        if annotation is not field.type:
            field = copy.copy(field)  # noqa: PLW2901
            field.type = annotation

        private_fields.append(field)

    return private_fields


class DataclassCreationFields(NamedTuple):
    """Fields required for the fields parameter of make_dataclass."""

    name: str
    field_type: type
    field: dataclasses.Field

    def to_tuple(self) -> tuple[str, type, dataclasses.Field]:
        # fields parameter wants (name, type, Field)
        return self.name, self.field_type, self.field


def get_default_factory_for_field(
    field: CompatModelField,
    compat: PydanticCompat,
) -> NoArgAnyCallable | dataclasses._MISSING_TYPE:
    """Gets the default factory for a pydantic field.

    Handles mutable defaults when making the dataclass by
    using pydantic's smart_deepcopy

    Returns optionally a NoArgAnyCallable representing a default_factory parameter
    """
    # replace dataclasses.MISSING with our own UNSET to make comparisons easier
    default_factory = field.default_factory if field.has_default_factory else UNSET
    default = field.default if field.has_default else UNSET

    has_factory = default_factory is not None and default_factory is not UNSET
    has_default = default is not None and default is not UNSET

    # defining both default and default_factory is not supported

    if has_factory and has_default:
        default_factory = cast("NoArgAnyCallable", default_factory)

        raise BothDefaultAndDefaultFactoryDefinedError(
            default=default, default_factory=default_factory
        )

    # if we have a default_factory, we should return it

    if has_factory:
        return cast("NoArgAnyCallable", default_factory)

    # if we have a default, we should return it
    if has_default:
        # if the default value is a pydantic base model
        # we should return the serialized version of that default for
        # printing the value.
        if is_model_instance(default):
            return lambda: compat.model_dump(default)
        return lambda: smart_deepcopy(default)

    # if we don't have default or default_factory, but the field is not required,
    # we should return a factory that returns None

    if not field.required:
        return lambda: None

    return dataclasses.MISSING


def ensure_all_auto_fields_in_pydantic(
    model: type[BaseModel],
    auto_fields: set[str],
    cls_name: str,
    include_computed: bool = False,
) -> None:
    compat = PydanticCompat.from_model(model)
    # Raise error if user defined a strawberry.auto field not present in the model
    non_existing_fields = list(
        auto_fields
        - compat.get_model_fields(model, include_computed=include_computed).keys()
    )

    if non_existing_fields:
        raise AutoFieldsNotInBaseModelError(
            fields=non_existing_fields, cls_name=cls_name, model=model
        )
