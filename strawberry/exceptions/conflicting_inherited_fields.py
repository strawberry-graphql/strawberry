from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from .exception_source import ExceptionSource


class ConflictingInheritedFieldsError(StrawberryException):
    """A type inherits a field from parents that guard it differently.

    With `class Both(Left, Right)`, where `Left` and `Right` declare `body`
    with different permission classes or extensions, which of them `Both`
    gets would depend on the order of its bases, so the type has to say which
    permission classes and extensions the field has.
    """

    def __init__(
        self, field_name: str, cls: type, inherited_from: tuple[type, type]
    ) -> None:
        self.cls = cls
        self.field_name = field_name
        self.inherited_from = inherited_from

        first, second = (base.__name__ for base in inherited_from)

        self.message = (
            f"Field `{field_name}` on type `{cls.__name__}` is inherited from "
            f"`{first}` and from `{second}`, which declare it with different "
            "permission classes or extensions"
        )
        self.rich_message = (
            f"Field `[underline]{field_name}[/]` on type `[underline]{cls.__name__}[/]` "
            f"is inherited from `[underline]{first}[/]` and from "
            f"`[underline]{second}[/]`, which declare it with different "
            "permission classes or extensions"
        )
        self.annotation_message = "type inheriting conflicting fields"
        self.suggestion = (
            f"To fix this error, declare `{field_name}` on `{cls.__name__}` with "
            "`strawberry.field()`, passing the `permission_classes` and "
            "`extensions` it should have."
        )

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        source_finder = SourceFinder()

        return source_finder.find_class_attribute_from_object(
            self.cls, self.field_name
        ) or source_finder.find_class_from_object(self.cls)
