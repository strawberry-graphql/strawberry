import warnings
from collections import Counter
from collections.abc import Sequence
from itertools import chain

import strawberry
from strawberry.types.base import has_object_definition


def merge_types(
    name: str,
    types: tuple[type, ...],
    *,
    description: str | None = None,
    directives: Sequence[object] | None = (),
    extend: bool = False,
) -> type:
    """Merge multiple Strawberry types into one.

    For example, given two queries `A` and `B`, one can merge them into a
    super type as follows:

        merge_types("SuperQuery", (B, A))

    This is essentially the same as:

        class SuperQuery(B, A):
            ...

    Metadata such as `description`, `directives`, and `extend` is not inherited
    from the source types and can be provided explicitly for the merged type.

    Args:
        name: The GraphQL name of the merged type.
        types: The Strawberry types to merge.
        description: The GraphQL description of the merged type.
        directives: The directives to attach to the merged type.
        extend: Whether the merged type is an extension.
    """
    if not types:
        raise ValueError("Can't merge types if none are supplied")

    fields = chain(
        *(t.__strawberry_definition__.fields for t in types if has_object_definition(t))
    )
    counter = Counter(f.name for f in fields)
    dupes = [f for f, c in counter.most_common() if c > 1]
    if dupes:
        warnings.warn(
            "{} has overridden fields: {}".format(name, ", ".join(dupes)), stacklevel=2
        )

    return strawberry.type(
        type(name, types, {}),
        description=description,
        directives=directives,
        extend=extend,
    )


__all__ = ["merge_types"]
