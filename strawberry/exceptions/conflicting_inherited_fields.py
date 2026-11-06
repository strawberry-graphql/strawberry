from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from .exception_source import ExceptionSource


class ConflictingInheritedFieldsError(StrawberryException):
    """A type inherits two declarations of a field with different guards.

    With a diamond, like `class Contract(Versioned, Restricted)` where both
    parents extend `Document`, dataclasses pick the field of the first parent
    even when it only inherits it from `Document`, while the first class in
    the MRO declaring the field is `Restricted`. When the two declarations
    differ in permission classes, extensions, directives or in having a
    resolver, which one the type gets depends on the order of its bases, so
    the type has to declare the field itself.
    """

    def __init__(
        self, field_name: str, cls: type, chosen_from: type, declared_on: type
    ) -> None:
        self.cls = cls
        self.field_name = field_name
        self.chosen_from = chosen_from
        self.declared_on = declared_on

        self.message = (
            f"Field `{field_name}` on type `{cls.__name__}` is inherited from "
            f"`{chosen_from.__name__}` and from `{declared_on.__name__}` with "
            "different permission classes, extensions, directives or resolvers"
        )
        self.rich_message = (
            f"Field `[underline]{field_name}[/]` on type `[underline]{cls.__name__}[/]` "
            f"is inherited from `[underline]{chosen_from.__name__}[/]` and from "
            f"`[underline]{declared_on.__name__}[/]` with different permission "
            "classes, extensions, directives or resolvers"
        )
        self.annotation_message = "type inheriting conflicting fields"
        self.suggestion = (
            f"To fix this error, declare `{field_name}` on `{cls.__name__}` with "
            "the permission classes, extensions, directives or resolver it "
            "should have, so that it doesn't depend on the order of the bases."
        )

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        source_finder = SourceFinder()

        return source_finder.find_class_from_object(self.cls)
