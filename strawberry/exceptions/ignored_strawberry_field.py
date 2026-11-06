from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from strawberry.types.fields.resolver import StrawberryResolver

    from .exception_source import ExceptionSource


class IgnoredStrawberryFieldError(StrawberryException):
    """A `strawberry.field()` in an annotation that configures no field.

    Strawberry reads the options of a `strawberry.field()`, like permission
    classes, from the annotation of a class attribute when the type is
    created. In the return annotation of a resolver, in an `Annotated` alias
    defined after the type using it, or in a type argument of a generic type,
    they configure no field, so they'd silently be ignored.

    `field_name` and `resolver` are set for a field's annotation, and
    `type_parameter` and `generic` for a type argument of `generic`.
    """

    def __init__(
        self,
        cls: type,
        *,
        field_name: str | None = None,
        resolver: StrawberryResolver | None = None,
        type_parameter: str | None = None,
        generic: type | None = None,
    ) -> None:
        self.cls = cls
        self.field_name = field_name
        self.resolver = resolver
        self.type_parameter = type_parameter
        self.generic = generic

        if type_parameter is not None and generic is not None:
            argument = (
                "the argument given"
                if cls is generic
                else f"the argument `{cls.__name__}` gives"
            )
            rich_argument = (
                "the argument given"
                if cls is generic
                else f"the argument `[underline]{cls.__name__}[/]` gives"
            )
            where = (
                f"{argument} to the type parameter `{type_parameter}` of "
                f"`{generic.__name__}`"
            )
            rich_where = (
                f"{rich_argument} to the type parameter "
                f"`[underline]{type_parameter}[/]` of "
                f"`[underline]{generic.__name__}[/]`"
            )
            self.suggestion = (
                "To fix this error, declare the options on the field of the "
                "generic type, or on a field of the type extending it."
            )
        else:
            where = f"the annotation of field `{field_name}` on type `{cls.__name__}`"
            rich_where = (
                f"the annotation of field `[underline]{field_name}[/]` on type "
                f"`[underline]{cls.__name__}[/]`"
            )
            self.suggestion = (
                "To fix this error, pass the options to the `strawberry.field()` "
                "assigned to the attribute, or to the `@strawberry.field()` "
                "decorator of the resolver, and define `Annotated` aliases "
                "before the types using them."
            )

        self.message = (
            f"`strawberry.field()` in {where} configures no field, so its options "
            "would be ignored"
        )
        self.rich_message = (
            f"`strawberry.field()` in {rich_where} configures no field, so its "
            "options would be ignored"
        )
        self.annotation_message = "strawberry.field() configures no field"

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        source_finder = SourceFinder()

        if self.resolver is not None and (
            source := source_finder.find_function_from_object(
                self.resolver._unbound_wrapped_func
            )
        ):
            return source

        if self.field_name is not None and (
            source := source_finder.find_class_attribute_from_object(
                self.cls, self.field_name
            )
        ):
            return source

        return source_finder.find_class_from_object(self.cls)
