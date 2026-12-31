from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

from .exception import StrawberryException
from .utils.source_finder import SourceFinder

if TYPE_CHECKING:
    from strawberry.types.fields.resolver import StrawberryResolver

    from .exception_source import ExceptionSource


class MultipleStrawberryFieldsError(StrawberryException):
    def __init__(
        self, field_name: str, cls: type, *, resolver: StrawberryResolver | None = None
    ) -> None:
        self.cls = cls
        self.field_name = field_name
        self.resolver = resolver

        if resolver is not None:
            reason = (
                "is defined both by the resolver and by `strawberry.field()` "
                "in its return annotation"
            )
            self.message = f"Field `{field_name}` on type `{cls.__name__}` {reason}"
            self.rich_message = (
                f"Field `[underline]{field_name}[/]` on type "
                f"`[underline]{cls.__name__}[/]` {reason}"
            )
            self.annotation_message = "second field definition"
            self.suggestion = (
                "Move the field options to the resolver decorator or the "
                "`strawberry.field(resolver=...)` call and use the underlying "
                "return type."
            )
        else:
            self.message = (
                f"Annotation for field `{field_name}` on type `{cls.__name__}` "
                "cannot have multiple `strawberry.field`s"
            )
            self.rich_message = (
                f"Field `[underline]{self.field_name}[/]` on type "
                f"`[underline]{self.cls.__name__}[/]` cannot have multiple "
                "`strawberry.field`s"
            )
            self.annotation_message = "field with multiple strawberry.field annotations"
            self.suggestion = (
                "Combine the options in one `strawberry.field()` call, either "
                "in the `Annotated` metadata or on the class attribute."
            )

        super().__init__(self.message)

    @cached_property
    def exception_source(self) -> ExceptionSource | None:
        if self.cls is None:
            return None  # pragma: no cover

        source_finder = SourceFinder()

        if self.resolver is not None and (
            source := source_finder.find_function_from_object(
                self.resolver._unbound_wrapped_func, return_annotation=True
            )
        ):
            return source

        return source_finder.find_class_attribute_from_object(self.cls, self.field_name)
