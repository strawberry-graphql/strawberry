from __future__ import annotations

import base64
import dataclasses
import sys
from typing import TYPE_CHECKING, Any, Self, assert_never

from graphql import FieldNode, FragmentSpreadNode, InlineFragmentNode

from strawberry.types.base import StrawberryObjectDefinition, get_object_definition

if TYPE_CHECKING:
    from collections.abc import Collection

    from graphql import SelectionSetNode

    import strawberry


def from_base64(value: str) -> tuple[str, str]:
    """Parse the base64 encoded relay value.

    Args:
        value:
            The value to be parsed

    Returns:
        A tuple of (TypeName, NodeID).

    Raises:
        ValueError:
            If the value is not in the expected format

    """
    try:
        res = base64.b64decode(value.encode()).decode().split(":", 1)
    except Exception as e:
        raise ValueError(str(e)) from e

    if len(res) != 2:
        raise ValueError(f"{res} expected to contain only 2 items")

    return res[0], res[1]


def to_base64(type_: str | type | StrawberryObjectDefinition, node_id: Any) -> str:
    """Encode the type name and node id to a base64 string.

    Args:
        type_:
            The GraphQL type, type definition or type name.
        node_id:
            The node id itself

    Returns:
        A GlobalID, which is a string resulting from base64 encoding <TypeName>:<NodeID>.

    Raises:
        ValueError:
            If the value is not a valid GraphQL type or name

    """
    try:
        if isinstance(type_, str):
            type_name = type_
        elif isinstance(type_, StrawberryObjectDefinition):
            type_name = type_.name
        elif isinstance(type_, type):
            type_name = type_.__strawberry_definition__.name  # type:ignore
        else:  # pragma: no cover
            assert_never(type_)
    except Exception as e:
        raise ValueError(f"{type_} is not a valid GraphQL type or name") from e

    return base64.b64encode(f"{type_name}:{node_id}".encode()).decode()


def should_resolve_list_connection_edges(
    info: strawberry.Info,
    *,
    field_names: Collection[str] | None = None,
) -> bool:
    """Check if the user requested to resolve the `edges` field of a connection.

    Everything selected below the field is inspected directly on the document
    nodes, at any depth, following inline fragments and fragment spreads (each
    fragment once), so a connection built by hand and returned several levels
    below the resolver is still found. The walk is linear in the size of the
    selection and stops at the first match. `info.selected_fields` is not used:
    it converts everything nested under the field, and would do so again for
    every object the connection is resolved on.

    Args:
        info:
            The strawberry execution info resolve the type name from
        field_names:
            GraphQL field names that require resolving connection edges. Defaults
            to the converted names of `ListConnection.edges` and
            `ListConnection.page_info` for `info.schema`.

    Returns:
        True if the user requested to resolve the `edges` field of a connection, False otherwise.

    """
    if field_names is None:
        from strawberry.relay.types import ListConnection

        type_def = get_object_definition(ListConnection, strict=True)
        name_converter = info.schema.config.name_converter
        edges_field = type_def.get_field("edges")
        page_info_field = type_def.get_field("page_info")
        assert edges_field
        assert page_info_field
        resolve_for_field_names: Collection[str] = (
            name_converter.from_field(edges_field),
            name_converter.from_field(page_info_field),
        )
    else:
        resolve_for_field_names = field_names
    raw_info = info._raw_info

    stack: list[SelectionSetNode | None] = [
        field_node.selection_set for field_node in raw_info.field_nodes
    ]
    # A fragment selects the same fields wherever it is spread, so it is
    # inspected once no matter how many times it is spread
    visited_fragments: set[str] = set()

    while stack:
        selection_set = stack.pop()
        if selection_set is None:
            continue

        for selection in selection_set.selections:
            if isinstance(selection, FieldNode):
                if selection.name.value in resolve_for_field_names:
                    return True
                stack.append(selection.selection_set)
            elif isinstance(selection, InlineFragmentNode):
                stack.append(selection.selection_set)
            elif isinstance(selection, FragmentSpreadNode):
                fragment_name = selection.name.value
                if fragment_name in visited_fragments:
                    continue
                visited_fragments.add(fragment_name)

                fragment = raw_info.fragments.get(fragment_name)
                if fragment is not None:
                    stack.append(fragment.selection_set)

    return False


# `sys.maxsize` is used as the "unbounded" end marker for `last`, and slicing
# iterators fails above it, so leave plenty of room for `start + max_results`
_MAX_CURSOR_OFFSET = sys.maxsize // 2


def _parse_cursor_offset(cursor: str, *, prefix: str, argument: str) -> int:
    """Parse the offset from a `ListConnection` cursor.

    Raises:
        TypeError:
            If the cursor is malformed, has a different prefix or doesn't
            point to a non-negative offset that fits in a slice index.

    """
    try:
        cursor_type, offset = from_base64(cursor)
    except ValueError:
        cursor_type, offset = None, ""

    # Only accept the plain digits produced by `to_base64`, so that negative
    # offsets can't turn into Python's negative indexing when slicing
    error = TypeError(f"Argument '{argument}' contains a non-existing value.")
    if cursor_type != prefix or not (offset.isascii() and offset.isdigit()):
        raise error

    try:
        value = int(offset)
    except ValueError:  # more digits than Python's int conversion limit
        raise error from None

    if value > _MAX_CURSOR_OFFSET:
        raise error

    return value


@dataclasses.dataclass
class SliceMetadata:
    start: int
    end: int
    expected: int | None
    overfetch_next: bool = dataclasses.field(default=True, kw_only=True)

    @property
    def overfetch(self) -> int:
        # Overfetch by 1 to check if we have a next result
        if not self.overfetch_next or self.end == sys.maxsize:
            return self.end
        return self.end + 1

    @classmethod
    def from_arguments(
        cls,
        info: strawberry.Info,
        *,
        before: str | None = None,
        after: str | None = None,
        first: int | None = None,
        last: int | None = None,
        max_results: int | None = None,
        prefix: str | None = None,
    ) -> Self:
        """Get the slice metadata to use on ListConnection."""
        from strawberry.relay.types import PREFIX

        if prefix is None:
            prefix = PREFIX

        max_results = (
            max_results
            if max_results is not None
            else info.schema.config.relay_max_results
        )
        start = 0
        end: int | None = None

        if after:
            start = _parse_cursor_offset(after, prefix=prefix, argument="after") + 1
        if before:
            end = _parse_cursor_offset(before, prefix=prefix, argument="before")

        if not isinstance(first, int) and not isinstance(last, int):
            # Return at most `max_results` items, also when only `before` is given
            first = max_results

        if isinstance(first, int):
            if first < 0:
                raise ValueError("Argument 'first' must be a non-negative integer.")

            if first > max_results:
                raise ValueError(
                    f"Argument 'first' cannot be higher than {max_results}."
                )

            end = min(end, start + first) if end is not None else start + first
        if isinstance(last, int):
            if last < 0:
                raise ValueError("Argument 'last' must be a non-negative integer.")

            if last > max_results:
                raise ValueError(
                    f"Argument 'last' cannot be higher than {max_results}."
                )

            if end is not None:
                start = max(start, end - last)
            else:
                end = sys.maxsize

        assert end is not None  # `first` defaults to `max_results` above
        if end < start:
            return cls(start=0, end=0, expected=0, overfetch_next=False)

        expected = end - start if end != sys.maxsize else None

        return cls(
            start=start,
            end=end,
            expected=expected,
        )


__all__ = [
    "SliceMetadata",
    "from_base64",
    "should_resolve_list_connection_edges",
    "to_base64",
]
