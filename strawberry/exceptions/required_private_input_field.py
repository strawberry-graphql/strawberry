from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from .exception_source import ExceptionSource


class RequiredPrivateInputFieldError(StrawberryException):
    """The input constructor requires a field that clients cannot supply."""

    def __init__(self, cls: type, field_name: str) -> None:
        self.cls = cls
        self.field_name = field_name
        message = (
            f"Private field `{field_name}` on input type `{cls.__name__}` "
            "requires a default value"
        )
        self.rich_message = message
        self.annotation_message = "required private field"
        self.suggestion = (
            "Clients cannot supply private fields. Give this field a default "
            "value or a default factory."
        )
        super().__init__(message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        finder = SourceFinder()
        return finder.find_class_attribute_from_object(
            self.cls, self.field_name
        ) or finder.find_class_from_object(self.cls)
