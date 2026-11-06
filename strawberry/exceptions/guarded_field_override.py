from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from .exception_source import ExceptionSource


class GuardedFieldOverrideError(StrawberryException):
    """A plain annotation re-declares an inherited field that has guards.

    A plain annotation, like `email: str`, replaces the field it overrides
    with a new one, so the permission classes and extensions of the inherited
    field would be dropped. Overriding such a field needs an explicit
    `strawberry.field()`, which says which options the field has.
    """

    def __init__(self, field_name: str, cls: type, inherited_from: type) -> None:
        self.cls = cls
        self.field_name = field_name
        self.inherited_from = inherited_from

        self.message = (
            f"Field `{field_name}` on type `{cls.__name__}` overrides a field "
            f"inherited from `{inherited_from.__name__}` that has permission "
            "classes or extensions, which a plain annotation would drop"
        )
        self.rich_message = (
            f"Field `[underline]{field_name}[/]` on type `[underline]{cls.__name__}[/]` "
            f"overrides a field inherited from `[underline]{inherited_from.__name__}[/]` "
            "that has permission classes or extensions, which a plain annotation "
            "would drop"
        )
        self.annotation_message = "plain annotation overriding a guarded field"
        self.suggestion = (
            "To fix this error, override the field with `strawberry.field(...)`, "
            "passing the permission classes and extensions it should have, or "
            "remove the annotation to inherit the field as it is."
        )

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        source_finder = SourceFinder()

        return source_finder.find_class_attribute_from_object(
            self.cls, self.field_name
        ) or source_finder.find_class_from_object(self.cls)
