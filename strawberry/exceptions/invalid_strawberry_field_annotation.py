from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from .exception_source import ExceptionSource


class InvalidStrawberryFieldAnnotationError(StrawberryException):
    def __init__(
        self, field_name: str, cls: type, *, generic: type | None = None
    ) -> None:
        self.cls = cls
        self.field_name = field_name
        self.generic = generic

        if generic is not None:
            where = "" if cls is generic else f" in `{cls.__name__}`"
            self.message = (
                f"Type argument `{field_name}` of `{generic.__name__}`{where} "
                "cannot contain `strawberry.field()`"
            )
            self.rich_message = self.message
            self.annotation_message = "field options on a type argument"
            self.suggestion = (
                "Declare the options on the field of the generic type or "
                "redeclare the field on the subclass."
            )
        else:
            self.message = (
                f"`strawberry.field()` for field `{field_name}` on type `{cls.__name__}` "
                "must be placed at the top level of the field annotation"
            )
            self.rich_message = (
                f"`strawberry.field()` for field `[underline]{field_name}[/]` on type "
                f"`[underline]{cls.__name__}[/]` cannot be nested inside another type"
            )
            self.annotation_message = "strawberry.field() is nested inside another type"
            self.suggestion = (
                "Move the field options to the outermost `Annotated` metadata "
                "of the class attribute or to the resolver decorator."
            )

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        source_finder = SourceFinder()

        if self.generic is not None:
            return source_finder.find_class_from_object(self.cls)

        return source_finder.find_class_attribute_from_object(self.cls, self.field_name)
