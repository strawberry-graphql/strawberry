from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING, Literal

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from .exception_source import ExceptionSource


class GuardedFieldOverrideError(StrawberryException):
    """A field can't keep the guards of the inherited field it overrides.

    A plain annotation, like `email: str`, replaces the field it overrides
    with a new one, so it would drop the permission classes and extensions of
    the inherited field. A `strawberry.field()` keeps them, but it can't keep
    the extensions of a field when it changes its resolver, as they can depend
    on it.
    """

    def __init__(
        self,
        field_name: str,
        cls: type,
        inherited_from: type,
        reason: Literal["annotation", "resolver"] = "annotation",
    ) -> None:
        self.cls = cls
        self.field_name = field_name
        self.inherited_from = inherited_from
        self.reason = reason

        field = f"Field `{field_name}` on type `{cls.__name__}`"
        rich_field = (
            f"Field `[underline]{field_name}[/]` on type `[underline]{cls.__name__}[/]`"
        )

        if reason == "annotation":
            problem = (
                f"overrides a field inherited from `{inherited_from.__name__}` "
                "that has permission classes or extensions, which a plain "
                "annotation would drop"
            )
            self.annotation_message = "plain annotation overriding a guarded field"
            self.suggestion = (
                "To fix this error, override the field with `strawberry.field()`, "
                "which keeps its permission classes and extensions, or remove the "
                "annotation to inherit the field as it is."
            )
        else:
            problem = (
                f"changes the resolver of a field inherited from "
                f"`{inherited_from.__name__}` that has extensions, which can "
                "depend on the resolver"
            )
            self.annotation_message = "resolver change on a field with extensions"
            self.suggestion = (
                "To fix this error, pass the `extensions` the field should have, "
                "or `extensions=[]` to remove them."
            )

        self.message = f"{field} {problem}"
        self.rich_message = f"{rich_field} {problem}"

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        source_finder = SourceFinder()

        return source_finder.find_class_attribute_from_object(
            self.cls, self.field_name
        ) or source_finder.find_class_from_object(self.cls)
