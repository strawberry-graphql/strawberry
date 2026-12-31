"""Abstraction layer for graphql-core field nodes.

Call `convert_sections` on a list of GraphQL `FieldNode`s,
such as in `info.field_nodes`.

If a node has only one useful value, it's value is inlined.

If a list of nodes have unique names, it's transformed into a mapping.
Note Python dicts maintain ordering (for all supported versions).
"""

from __future__ import annotations

import dataclasses
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, Union

from graphql import get_argument_values
from graphql.language import FieldNode as GQLFieldNode
from graphql.language import FragmentSpreadNode as GQLFragmentSpreadNode
from graphql.language import InlineFragmentNode as GQLInlineFragmentNode
from graphql.language import ListValueNode as GQLListValueNode
from graphql.language import ObjectValueNode as GQLObjectValueNode
from graphql.language import VariableNode as GQLVariableNode

from strawberry.types.arguments import _has_input_object_arguments, convert_argument

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from graphql import GraphQLResolveInfo
    from graphql.language import ArgumentNode as GQLArgumentNode
    from graphql.language import DirectiveNode as GQLDirectiveNode
    from graphql.language import ValueNode as GQLValueNode

    from strawberry.schema.schema import Schema
Arguments = dict[str, Any]
Directives = dict[str, Arguments]
Selection = Union["SelectedField", "FragmentSpread", "InlineFragment"]

_ACTIVE_DIRECTIVE_CONVERSIONS: ContextVar[frozenset[int]] = ContextVar(
    "_ACTIVE_DIRECTIVE_CONVERSIONS", default=frozenset()
)


def get_variable_values(info: GraphQLResolveInfo) -> dict[str, Any]:
    """Return the coerced variable values of the operation.

    Strawberry's executor exposes the plain coerced dict, while graphql-core's
    own executor (e.g. a custom `execution_context_class` not based on
    Strawberry's) passes its `VariableValues` container.
    """
    variable_values: Any = info.variable_values
    return getattr(variable_values, "coerced", variable_values)


def convert_value(info: GraphQLResolveInfo, node: GQLValueNode) -> Any:
    """Return useful value from any node."""
    if isinstance(node, GQLVariableNode):
        # Look up variable
        name = node.name.value
        return get_variable_values(info).get(name)
    if isinstance(node, GQLListValueNode):
        return [convert_value(info, value) for value in node.values]
    if isinstance(node, GQLObjectValueNode):
        return {
            field.name.value: convert_value(info, field.value) for field in node.fields
        }
    return getattr(node, "value", None)


def convert_arguments(
    info: GraphQLResolveInfo, nodes: Iterable[GQLArgumentNode] | None
) -> Arguments:
    """Return mapping of arguments."""
    return {node.name.value: convert_value(info, node.value) for node in nodes or ()}


def _convert_directive_arguments(
    info: GraphQLResolveInfo, node: GQLDirectiveNode
) -> Arguments:
    directive_name = node.name.value
    schema: Schema | None = getattr(info.schema, "_strawberry_schema", None)

    if schema is not None:
        strawberry_directive = schema.get_directive_by_name(directive_name)
        if strawberry_directive is not None:
            directive_definition = info.schema.get_directive(directive_name)
            if directive_definition is not None:
                if not strawberry_directive.arguments:
                    return {}

                variable_values: Any = info.variable_values
                if not hasattr(variable_values, "coerced"):
                    from graphql.execution import values as execution_values

                    variable_values_type = vars(execution_values).get("VariableValues")
                    if variable_values_type is not None:
                        variable_values = variable_values_type(
                            {}, variable_values or {}
                        )

                info_id = id(info)
                active = _ACTIVE_DIRECTIVE_CONVERSIONS.get()
                if info_id in active:
                    return convert_arguments(info, node.arguments)

                token = _ACTIVE_DIRECTIVE_CONVERSIONS.set(active | {info_id})
                try:
                    coerced_arguments = get_argument_values(
                        directive_definition, node, variable_values
                    )

                    strawberry_info = None
                    is_current_field_directive = any(
                        directive is node
                        for field_node in info.field_nodes
                        for directive in field_node.directives or ()
                    )
                    if (
                        coerced_arguments
                        and is_current_field_directive
                        and info.parent_type is not None
                        and _has_input_object_arguments(strawberry_directive)
                    ):
                        field = schema.get_field_for_type(
                            field_name=info.field_name,
                            type_name=info.parent_type.name,
                        )
                        if field is not None:
                            strawberry_info = schema.config.info_class(
                                _raw_info=info, _field=field
                            )

                    converted = {
                        graphql_name: convert_argument(
                            value=coerced_arguments[graphql_name],
                            type_=argument.type,
                            scalar_registry=schema.schema_converter.scalar_registry,
                            config=schema.config,
                            info=strawberry_info,
                            path=(graphql_name,),
                        )
                        for argument in strawberry_directive.arguments
                        if (
                            graphql_name := schema.config.name_converter.from_argument(
                                argument
                            )
                        )
                        in coerced_arguments
                    }
                except Exception:  # noqa: BLE001
                    return convert_arguments(info, node.arguments)
                else:
                    return converted
                finally:
                    _ACTIVE_DIRECTIVE_CONVERSIONS.reset(token)

    return convert_arguments(info, node.arguments)


def convert_directives(
    info: GraphQLResolveInfo, nodes: Iterable[GQLDirectiveNode] | None
) -> Directives:
    """Return mapping of directives."""
    return {
        node.name.value: _convert_directive_arguments(info, node)
        for node in nodes or ()
    }


FragmentSelections = dict[str, list[Selection]]


def convert_selections(
    info: GraphQLResolveInfo,
    field_nodes: Collection[GQLFieldNode],
    fragments: FragmentSelections | None = None,
) -> list[Selection]:
    """Return typed `Selection` based on node type.

    `fragments` memoises the converted selections of every named fragment met
    so far, so a fragment is converted once per call and shared by all of its
    spreads. Converting it again for every spread would take exponential time
    on a document whose fragments spread each other more than once.
    """
    if fragments is None:
        fragments = {}

    selections: list[Selection] = []
    for node in field_nodes:
        if isinstance(node, GQLFieldNode):
            selections.append(SelectedField.from_node(info, node, fragments))
        elif isinstance(node, GQLInlineFragmentNode):
            selections.append(InlineFragment.from_node(info, node, fragments))
        elif isinstance(node, GQLFragmentSpreadNode):
            selections.append(FragmentSpread.from_node(info, node, fragments))
        else:
            raise TypeError(f"Unknown node type: {node}")

    return selections


@dataclasses.dataclass
class FragmentSpread:
    """Wrapper for a FragmentSpreadNode."""

    name: str
    type_condition: str
    directives: Directives
    selections: list[Selection]

    @classmethod
    def from_node(
        cls,
        info: GraphQLResolveInfo,
        node: GQLFragmentSpreadNode,
        fragments: FragmentSelections | None = None,
    ) -> FragmentSpread:
        if fragments is None:
            fragments = {}

        # Look up fragment
        name = node.name.value
        fragment = info.fragments[name]
        if name not in fragments:
            # Validation rejects fragment cycles, so this recursion terminates
            fragments[name] = convert_selections(
                info, getattr(fragment.selection_set, "selections", []), fragments
            )
        return cls(
            name=name,
            directives=convert_directives(info, node.directives),
            type_condition=fragment.type_condition.name.value,
            selections=fragments[name],
        )


@dataclasses.dataclass
class InlineFragment:
    """Wrapper for a InlineFragmentNode."""

    # `None` for inline fragments without a type condition, e.g.
    # `... @include(if: $flag) { field }`.
    type_condition: str | None
    selections: list[Selection]
    directives: Directives

    @classmethod
    def from_node(
        cls,
        info: GraphQLResolveInfo,
        node: GQLInlineFragmentNode,
        fragments: FragmentSelections | None = None,
    ) -> InlineFragment:
        return cls(
            type_condition=(
                node.type_condition.name.value if node.type_condition else None
            ),
            selections=convert_selections(
                info, getattr(node.selection_set, "selections", []), fragments
            ),
            directives=convert_directives(info, node.directives),
        )


@dataclasses.dataclass
class SelectedField:
    """Wrapper for a FieldNode."""

    name: str
    directives: Directives
    arguments: Arguments
    selections: list[Selection]
    alias: str | None = None

    @classmethod
    def from_node(
        cls,
        info: GraphQLResolveInfo,
        node: GQLFieldNode,
        fragments: FragmentSelections | None = None,
    ) -> SelectedField:
        return cls(
            name=node.name.value,
            directives=convert_directives(info, node.directives),
            alias=getattr(node.alias, "value", None),
            arguments=convert_arguments(info, node.arguments),
            selections=convert_selections(
                info, getattr(node.selection_set, "selections", []), fragments
            ),
        )


__all__ = ["FragmentSpread", "InlineFragment", "SelectedField", "convert_selections"]
