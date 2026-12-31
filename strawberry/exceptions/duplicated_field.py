from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from .exception_source import ExceptionSource


class DuplicatedFieldError(StrawberryException):
    """Raised when a type defines a field or GraphQL field name more than once."""

    def __init__(
        self,
        field_name: str,
        cls: type,
        field_names: tuple[str, str] | None = None,
    ) -> None:
        self.cls = cls
        self.field_name = field_name
        self.field_names = field_names

        if field_names is None:
            self.message = (
                f"Field `{field_name}` is defined multiple times on type "
                f"`{cls.__name__}`"
            )
            self.rich_message = (
                f"Field `[underline]{field_name}[/]` is defined multiple times on "
                f"type `[underline]{cls.__name__}[/]`"
            )
            self.annotation_message = "duplicated field"
            self.suggestion = (
                "To fix this error, remove either the type annotation or the "
                "duplicate field definition."
            )
        else:
            first, second = field_names
            self.message = (
                f"Fields `{first}` and `{second}` on type `{cls.__name__}` both "
                f"map to the GraphQL field name `{field_name}`"
            )
            self.rich_message = (
                f"Fields `[underline]{first}[/]` and `[underline]{second}[/]` on "
                f"type `[underline]{cls.__name__}[/]` both map to the GraphQL "
                f"field name `[underline]{field_name}[/]`"
            )
            self.annotation_message = "duplicated GraphQL field name"
            self.suggestion = (
                "To fix this error, rename one of the fields or give it a "
                "different GraphQL name with `strawberry.field(name=...)`."
            )

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        if self.cls is None:
            return None  # pragma: no cover

        source_finder = SourceFinder()

        if self.field_names is None:
            return source_finder.find_class_attribute_from_object(
                self.cls, self.field_name
            ) or source_finder.find_class_from_object(self.cls)

        return (
            source_finder.find_class_attribute_from_object(
                self.cls, self.field_names[1]
            )
            or source_finder.find_class_attribute_from_object(
                self.cls, self.field_names[0]
            )
            or source_finder.find_class_from_object(self.cls)
        )
