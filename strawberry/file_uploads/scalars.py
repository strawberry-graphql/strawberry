from __future__ import annotations

from typing import TYPE_CHECKING, Any, NewType, NoReturn

from graphql.language import print_ast

from strawberry.exceptions import StrawberryInputCoercionError
from strawberry.types.scalar import scalar

if TYPE_CHECKING:
    from graphql.language import ValueNode

Upload = NewType("Upload", bytes)


def _is_upload_value(value: object) -> bool:
    if isinstance(value, (bytes, bytearray)):
        return True

    if callable(getattr(value, "read", None)):
        return True

    # sanic.request.File is a NamedTuple with (type, body, name) and no .read() method
    return isinstance(getattr(value, "body", None), (bytes, bytearray)) and hasattr(
        value, "name"
    )


def parse_upload_value(value: object) -> Any:
    if not _is_upload_value(value):
        raise StrawberryInputCoercionError(
            f'Value cannot represent an Upload: "{value}". Expected a file upload.'
        )
    return value


def parse_upload_literal(
    node: ValueNode, _variables: dict[str, Any] | None = None
) -> NoReturn:
    raise StrawberryInputCoercionError(
        f"Upload scalar cannot be specified as a literal, found: {print_ast(node)}.",
        nodes=node,
    )


UploadDefinition = scalar(
    name="Upload",
    description="Represents a file upload.",
    serialize=lambda v: v,
    parse_value=parse_upload_value,
    parse_literal=parse_upload_literal,
)

__all__ = ["Upload", "UploadDefinition"]
