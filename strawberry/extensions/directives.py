from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphql import DirectiveNode, GraphQLResolveInfo, get_argument_values

from strawberry.extensions import SchemaExtension
from strawberry.types.arguments import _has_input_object_arguments, convert_arguments
from strawberry.utils.await_maybe import await_maybe

if TYPE_CHECKING:
    from collections.abc import Callable

    from strawberry.directive import StrawberryDirective
    from strawberry.schema.schema import Schema
    from strawberry.types.field import StrawberryField
    from strawberry.utils.await_maybe import AwaitableOrValue


SPECIFIED_DIRECTIVES = {"include", "skip"}


def _get_field_directives(info: GraphQLResolveInfo) -> list[DirectiveNode]:
    """Return the custom directives on every field node of the resolved field.

    A field can be selected more than once under the same response key, for
    example directly and through a fragment. graphql-core merges those
    selections and lists all of their field nodes in ``info.field_nodes``, so
    the directives of each of them apply to the field.
    """
    return [
        directive
        for node in info.field_nodes
        for directive in node.directives or ()
        if directive.name.value not in SPECIFIED_DIRECTIVES
    ]


class DirectivesExtension(SchemaExtension):
    async def resolve(
        self,
        _next: Callable,
        root: Any,
        info: GraphQLResolveInfo,
        *args: str,
        **kwargs: Any,
    ) -> AwaitableOrValue[Any]:
        value = await await_maybe(_next(root, info, *args, **kwargs))

        for directive in _get_field_directives(info):
            strawberry_directive, arguments = process_directive(directive, value, info)
            value = await await_maybe(strawberry_directive.resolver(**arguments))

        return value


class DirectivesExtensionSync(SchemaExtension):
    def resolve(
        self,
        _next: Callable,
        root: Any,
        info: GraphQLResolveInfo,
        *args: str,
        **kwargs: Any,
    ) -> AwaitableOrValue[Any]:
        value = _next(root, info, *args, **kwargs)

        for directive in _get_field_directives(info):
            strawberry_directive, arguments = process_directive(directive, value, info)
            value = strawberry_directive.resolver(**arguments)

        return value


def process_directive(
    directive: DirectiveNode,
    value: Any,
    info: GraphQLResolveInfo,
) -> tuple[StrawberryDirective, dict[str, Any]]:
    """Get a `StrawberryDirective` from ``directive` and prepare its arguments."""
    directive_name = directive.name.value
    schema: Schema = info.schema._strawberry_schema  # type: ignore

    strawberry_directive = schema.get_directive_by_name(directive_name)
    assert strawberry_directive is not None, f"Directive {directive_name} not found"

    directive_definition = info.schema.get_directive(directive_name)
    assert directive_definition is not None, f"Directive {directive_name} not found"

    variable_values: Any = info.variable_values
    if not hasattr(variable_values, "coerced"):
        # Strawberry exposes a plain dict, while graphql-core expects its
        # VariableValues container when coercing arguments.
        from graphql.execution import values as execution_values

        variable_values_type = vars(execution_values)["VariableValues"]
        variable_values = variable_values_type({}, variable_values)

    resolver = strawberry_directive.resolver
    info_parameter = resolver.info_parameter
    value_parameter = resolver.value_parameter

    # the info is only built when it can be used: by the resolver, or by input
    # types that build their own value
    strawberry_info = None
    if info_parameter or _has_input_object_arguments(strawberry_directive):
        field: StrawberryField = schema.get_field_for_type(  # type: ignore
            field_name=info.field_name,
            type_name=info.parent_type.name,
        )
        strawberry_info = schema.config.info_class(_raw_info=info, _field=field)

    arguments = get_argument_values(directive_definition, directive, variable_values)
    arguments = convert_arguments(
        arguments,
        strawberry_directive.arguments,
        scalar_registry=schema.schema_converter.scalar_registry,
        config=schema.config,
        info=strawberry_info,
    )

    if info_parameter:
        arguments[info_parameter.name] = strawberry_info
    if value_parameter:
        arguments[value_parameter.name] = value
    return strawberry_directive, arguments


__all__ = ["DirectivesExtension", "DirectivesExtensionSync"]
