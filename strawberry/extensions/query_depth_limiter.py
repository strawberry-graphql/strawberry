# This is a Python port of https://github.com/stems/graphql-depth-limit
# which is licensed under the terms of the MIT license, reproduced below.
#
# -----------
#
# MIT License
#
# Copyright (c) 2017 Stem
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import (
    TYPE_CHECKING,
    TypeAlias,
)

from graphql import GraphQLError
from graphql.language import (
    BooleanValueNode,
    DefinitionNode,
    FieldNode,
    FloatValueNode,
    FragmentDefinitionNode,
    FragmentSpreadNode,
    InlineFragmentNode,
    IntValueNode,
    ListValueNode,
    Node,
    ObjectValueNode,
    OperationDefinitionNode,
    StringValueNode,
    ValueNode,
)
from graphql.validation import ValidationContext, ValidationRule

from strawberry.extensions import AddValidationRules
from strawberry.extensions.utils import is_introspection_key

if TYPE_CHECKING:
    from collections.abc import Iterable

IgnoreType: TypeAlias = Callable[[str], bool] | re.Pattern | str

FieldArgumentType: TypeAlias = (
    bool
    | int
    | float
    | str
    | list["FieldArgumentType"]
    | dict[str, "FieldArgumentType"]
)
FieldArgumentsType: TypeAlias = dict[str, FieldArgumentType]


@dataclass
class IgnoreContext:
    field_name: str
    field_args: FieldArgumentsType
    node: FieldNode
    context: ValidationContext


ShouldIgnoreType = Callable[[IgnoreContext], bool]


@dataclass
class _FragmentDepths:
    """The fragments measured so far in a document, by (name, depth spread at)."""

    depths: dict[tuple[str, int], int] = field(default_factory=dict)
    # the operation that was being measured when a fragment was found too deep
    too_deep_in: dict[tuple[str, int], str] = field(default_factory=dict)
    # how many times the limit was found exceeded so far
    violations: int = 0


class QueryDepthLimiter(AddValidationRules):
    """Add a validator to limit the query depth of GraphQL operations.

    Example:

    ```python
    import strawberry
    from strawberry.extensions import QueryDepthLimiter

    schema = strawberry.Schema(
        Query,
        extensions=[QueryDepthLimiter(max_depth=4)],
    )
    ```
    """

    def __init__(
        self,
        max_depth: int,
        callback: Callable[[dict[str, int]], None] | None = None,
        should_ignore: ShouldIgnoreType | None = None,
    ) -> None:
        """Initialize the QueryDepthLimiter.

        Args:
            max_depth: The maximum allowed depth for any operation in a GraphQL document.
            callback: Called each time validation runs.
                Receives an Object which is a map of the depths for each operation.
            should_ignore: Stops recursive depth checking based on a field name and arguments.
                A function that returns a boolean and conforms to the ShouldIgnoreType function signature.
        """
        if should_ignore is not None and not callable(should_ignore):
            raise TypeError(
                "The `should_ignore` argument to "
                "`QueryDepthLimiter` must be a callable."
            )
        validator = create_validator(max_depth, should_ignore, callback)
        super().__init__([validator])


def _build_validator(
    max_depth: int,
    should_ignore: ShouldIgnoreType | None,
    callback: Callable[[dict[str, int]], None] | None = None,
) -> type[ValidationRule]:
    class DepthLimitValidator(ValidationRule):
        def __init__(self, validation_context: ValidationContext) -> None:
            document = validation_context.document
            definitions = document.definitions

            fragments = get_fragments(definitions)
            queries = get_queries_and_mutations(definitions)
            query_depths = {}
            # A fragment spread at a given depth always measures the same, so
            # its depth is computed once per document and reused by every
            # spread (and every operation) that reaches it at that depth
            fragment_depths = _FragmentDepths()

            for query in queries:
                query_depths[query] = determine_depth(
                    node=queries[query],
                    fragments=fragments,
                    depth_so_far=0,
                    max_depth=max_depth,
                    context=validation_context,
                    operation_name=query,
                    should_ignore=should_ignore,
                    fragment_depths=fragment_depths,
                )

            if callable(callback):
                callback(query_depths)
            super().__init__(validation_context)

    return DepthLimitValidator


@lru_cache(maxsize=128)
def _create_validator_cached(
    max_depth: int,
    should_ignore: ShouldIgnoreType | None,
    callback: Callable[[dict[str, int]], None] | None = None,
) -> type[ValidationRule]:
    return _build_validator(max_depth, should_ignore, callback)


def create_validator(
    max_depth: int,
    should_ignore: ShouldIgnoreType | None,
    callback: Callable[[dict[str, int]], None] | None = None,
) -> type[ValidationRule]:
    try:
        hash((max_depth, should_ignore, callback))
    except TypeError:
        return _build_validator(max_depth, should_ignore, callback)

    return _create_validator_cached(max_depth, should_ignore, callback)


def get_fragments(
    definitions: Iterable[DefinitionNode],
) -> dict[str, FragmentDefinitionNode]:
    fragments = {}
    for definition in definitions:
        if isinstance(definition, FragmentDefinitionNode):
            fragments[definition.name.value] = definition

    return fragments


# This will actually get both queries and mutations.
# We can basically treat those the same
def get_queries_and_mutations(
    definitions: Iterable[DefinitionNode],
) -> dict[str, OperationDefinitionNode]:
    operations = {}

    for definition in definitions:
        if isinstance(definition, OperationDefinitionNode):
            operation = definition.name.value if definition.name else "anonymous"
            operations[operation] = definition

    return operations


def get_field_name(
    node: FieldNode,
) -> str:
    # Always the name of the field in the schema: the alias is chosen by the
    # client, so it must not decide whether a field is ignored. It stays
    # available to `should_ignore` through `IgnoreContext.node.alias`.
    return node.name.value


def resolve_field_value(
    value: ValueNode,
) -> FieldArgumentType:
    if isinstance(value, StringValueNode):
        return value.value
    if isinstance(value, IntValueNode):
        return int(value.value)
    if isinstance(value, FloatValueNode):
        return float(value.value)
    if isinstance(value, BooleanValueNode):
        return value.value
    if isinstance(value, ListValueNode):
        return [resolve_field_value(v) for v in value.values]
    if isinstance(value, ObjectValueNode):
        return {v.name.value: resolve_field_value(v.value) for v in value.fields}
    return {}


def get_field_arguments(
    node: FieldNode,
) -> FieldArgumentsType:
    args_dict: FieldArgumentsType = {}
    for arg in node.arguments or ():
        args_dict[arg.name.value] = resolve_field_value(arg.value)
    return args_dict


def determine_depth(  # noqa: PLR0917
    node: Node,
    fragments: dict[str, FragmentDefinitionNode],
    depth_so_far: int,
    max_depth: int,
    context: ValidationContext,
    operation_name: str,
    should_ignore: ShouldIgnoreType | None,
    visited_fragments: frozenset[str] | None = None,
    fragment_depths: _FragmentDepths | None = None,
) -> int:
    """Measure the depth of ``node`` and report it when it exceeds ``max_depth``.

    ``visited_fragments`` holds the fragments on the current path and stops
    cyclic documents from recursing forever; ``fragment_depths`` memoises the
    depth of every (fragment, depth) pair walked so far, so a fragment that is
    spread many times at the same depth is walked once. A fragment that is too
    deep is reported once for every operation that spreads it at that depth.

    Fragments that spread each other in a cycle are measured up to the point
    where the cycle closes, so the depth memoised for them depends on where
    the walk entered the cycle. Such documents are invalid and are rejected by
    graphql-core's ``NoFragmentCyclesRule``; the depths passed to the callback
    for them are a lower bound.
    """
    if visited_fragments is None:
        visited_fragments = frozenset()

    if fragment_depths is None:
        fragment_depths = _FragmentDepths()

    if depth_so_far > max_depth:
        fragment_depths.violations += 1
        context.report_error(
            GraphQLError(
                f"'{operation_name}' exceeds maximum operation depth of {max_depth}",
                [node],
            )
        )
        return depth_so_far

    if isinstance(node, FieldNode):
        # by default, ignore the introspection fields which begin
        # with double underscores
        should_ignore_field = is_introspection_key(node.name.value) or (
            should_ignore(
                IgnoreContext(
                    get_field_name(node),
                    get_field_arguments(node),
                    node,
                    context,
                )
            )
            if should_ignore is not None
            else False
        )

        if should_ignore_field or not node.selection_set:
            return 0

        return 1 + max(
            determine_depth(
                node=selection,
                fragments=fragments,
                depth_so_far=depth_so_far + 1,
                max_depth=max_depth,
                context=context,
                operation_name=operation_name,
                should_ignore=should_ignore,
                visited_fragments=visited_fragments,
                fragment_depths=fragment_depths,
            )
            for selection in node.selection_set.selections
        )
    if isinstance(node, FragmentSpreadNode):
        fragment_name = node.name.value
        if fragment_name in visited_fragments:
            return 0

        fragment = fragments.get(fragment_name)
        if fragment is None:
            # Spreading an unknown fragment selects nothing; the
            # KnownFragmentNamesRule reports it as a validation error
            return 0

        key = (fragment_name, depth_so_far)
        if key not in fragment_depths.depths:
            violations = fragment_depths.violations
            fragment_depths.depths[key] = determine_depth(
                node=fragment,
                fragments=fragments,
                depth_so_far=depth_so_far,
                max_depth=max_depth,
                context=context,
                operation_name=operation_name,
                should_ignore=should_ignore,
                visited_fragments=visited_fragments | {fragment_name},
                fragment_depths=fragment_depths,
            )
            if fragment_depths.violations > violations:
                fragment_depths.too_deep_in[key] = operation_name
        elif key in fragment_depths.too_deep_in:
            # Counted again so that a fragment spreading this one is marked as
            # too deep as well, wherever it is first walked from
            fragment_depths.violations += 1
            if fragment_depths.too_deep_in[key] != operation_name:
                # The fragment was reported while measuring another operation:
                # this one exceeds the limit through it just the same
                fragment_depths.too_deep_in[key] = operation_name
                context.report_error(
                    GraphQLError(
                        f"'{operation_name}' exceeds maximum operation depth "
                        f"of {max_depth}",
                        [node],
                    )
                )

        return fragment_depths.depths[key]
    if isinstance(
        node, (InlineFragmentNode, FragmentDefinitionNode, OperationDefinitionNode)
    ):
        return max(
            determine_depth(
                node=selection,
                fragments=fragments,
                depth_so_far=depth_so_far,
                max_depth=max_depth,
                context=context,
                operation_name=operation_name,
                should_ignore=should_ignore,
                visited_fragments=visited_fragments,
                fragment_depths=fragment_depths,
            )
            for selection in node.selection_set.selections
        )
    raise TypeError(f"Depth crawler cannot handle: {node.kind}")  # pragma: no cover


def is_ignored(node: FieldNode, ignore: list[IgnoreType] | None = None) -> bool:
    if ignore is None:
        return False

    for rule in ignore:
        field_name = node.name.value
        if isinstance(rule, str):
            if field_name == rule:
                return True
        elif isinstance(rule, re.Pattern):
            if rule.match(field_name):
                return True
        elif callable(rule):
            if rule(field_name):
                return True
        else:
            raise TypeError(f"Invalid ignore option: {rule}")

    return False


__all__ = ["QueryDepthLimiter"]
