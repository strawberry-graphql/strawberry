from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any, NamedTuple
from weakref import WeakKeyDictionary

from graphql import (
    FragmentDefinitionNode,
    OperationDefinitionNode,
    get_argument_values,
)
from graphql.execution.values import get_variable_values

from strawberry.execution import optimized_is_awaitable
from strawberry.extensions import SchemaExtension
from strawberry.schema._graphql_core import GraphQLIncrementalExecutionResults
from strawberry.types.arguments import convert_arguments
from strawberry.types.base import StrawberryContainer, has_object_definition
from strawberry.types.execution import ExecutionResult
from strawberry.types.lazy_type import LazyType
from strawberry.utils.await_maybe import await_maybe

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator

    from graphql import DirectiveNode, GraphQLResolveInfo, GraphQLSchema
    from graphql.execution.values import VariableValues

    from strawberry.directive import StrawberryDirective, StrawberryDirectiveResolver
    from strawberry.schema.schema import Schema
    from strawberry.types.base import StrawberryType
    from strawberry.types.execution import ExecutionContext, StreamExecutionResult
    from strawberry.types.field import StrawberryField
    from strawberry.types.info import Info
    from strawberry.utils.await_maybe import AwaitableOrValue


SPECIFIED_DIRECTIVES = {"include", "skip"}


class _OperationResolveInfo(NamedTuple):
    field_name: str
    field_nodes: list[Any]
    return_type: Any
    parent_type: Any
    path: Any
    schema: GraphQLSchema
    fragments: dict[str, FragmentDefinitionNode]
    root_value: Any
    operation: OperationDefinitionNode
    variable_values: dict[str, Any]
    context: Any
    is_awaitable: Callable[[Any], bool]
    abort_signal: Any
    async_helpers: Any
    operation_extensions: dict[str, Any] | None


class DirectivesExtension(SchemaExtension):
    def __init__(self, *, execution_context: ExecutionContext | None = None) -> None:
        super().__init__(execution_context=execution_context)
        self._subscription_post_directives: (
            tuple[OperationDefinitionNode, list[DirectiveNode], VariableValues] | None
        ) = None

    async def on_execute(self) -> AsyncIterator[None]:
        self._subscription_post_directives = None

        operation = _get_current_operation(self.execution_context)
        if operation is None or not operation.directives:
            yield
            return

        pre_directives, post_directives = _split_operation_directives(
            self.execution_context, operation
        )
        if not pre_directives and not post_directives:
            yield
            return

        variable_values = _coerce_operation_variables(self.execution_context, operation)
        if variable_values is None:
            yield
            return

        for directive in pre_directives:
            strawberry_directive, arguments = process_operation_directive(
                directive, None, self.execution_context, operation, variable_values
            )
            await await_maybe(strawberry_directive.resolver(**arguments))

        if post_directives and operation.operation.value == "subscription":
            self._subscription_post_directives = (
                operation,
                post_directives,
                variable_values,
            )

        yield

        if post_directives and self._subscription_post_directives is None:
            result = self.execution_context.result
            target = (
                result.initial_result
                if isinstance(result, GraphQLIncrementalExecutionResults)
                else result
            )
            if (
                target is not None
                and hasattr(target, "data")
                and target.data is not None
            ):
                value = target.data
                for directive in post_directives:
                    strawberry_directive, arguments = process_operation_directive(
                        directive,
                        value,
                        self.execution_context,
                        operation,
                        variable_values,
                    )
                    value = await await_maybe(
                        strawberry_directive.resolver(**arguments)
                    )
                target.data = value

    async def on_stream_result(
        self, result: StreamExecutionResult
    ) -> AsyncIterator[None]:
        if (
            self._subscription_post_directives is not None
            and isinstance(result, ExecutionResult)
            and result.data is not None
        ):
            operation, post_directives, variable_values = (
                self._subscription_post_directives
            )
            value: Any = result.data
            for directive in post_directives:
                strawberry_directive, arguments = process_operation_directive(
                    directive,
                    value,
                    self.execution_context,
                    operation,
                    variable_values,
                )
                value = await await_maybe(strawberry_directive.resolver(**arguments))
            result.data = value

        yield

    async def resolve(
        self,
        _next: Callable,
        root: Any,
        info: GraphQLResolveInfo,
        *args: str,
        **kwargs: Any,
    ) -> AwaitableOrValue[Any]:
        value = await await_maybe(_next(root, info, *args, **kwargs))

        nodes = list(info.field_nodes)

        for directive in nodes[0].directives or ():
            if directive.name.value in SPECIFIED_DIRECTIVES:
                continue
            strawberry_directive, arguments = process_directive(directive, value, info)
            value = await await_maybe(strawberry_directive.resolver(**arguments))

        return value


class DirectivesExtensionSync(SchemaExtension):
    def on_execute(self) -> Iterator[None]:
        operation = _get_current_operation(self.execution_context)
        if operation is None or not operation.directives:
            yield
            return

        pre_directives, post_directives = _split_operation_directives(
            self.execution_context, operation
        )
        if not pre_directives and not post_directives:
            yield
            return

        variable_values = _coerce_operation_variables(self.execution_context, operation)
        if variable_values is None:
            yield
            return

        for directive in pre_directives:
            strawberry_directive, arguments = process_operation_directive(
                directive, None, self.execution_context, operation, variable_values
            )
            _ensure_sync_result(strawberry_directive.resolver(**arguments))

        yield

        if post_directives:
            result = self.execution_context.result
            if (
                result is not None
                and hasattr(result, "data")
                and result.data is not None
            ):
                value = result.data
                for directive in post_directives:
                    strawberry_directive, arguments = process_operation_directive(
                        directive,
                        value,
                        self.execution_context,
                        operation,
                        variable_values,
                    )
                    value = _ensure_sync_result(
                        strawberry_directive.resolver(**arguments)
                    )
                result.data = value

    def resolve(
        self,
        _next: Callable,
        root: Any,
        info: GraphQLResolveInfo,
        *args: str,
        **kwargs: Any,
    ) -> AwaitableOrValue[Any]:
        value = _next(root, info, *args, **kwargs)

        nodes = list(info.field_nodes)

        for directive in nodes[0].directives or ():
            if directive.name.value in SPECIFIED_DIRECTIVES:
                continue
            strawberry_directive, arguments = process_directive(directive, value, info)
            value = strawberry_directive.resolver(**arguments)

        return value


def _ensure_sync_result(result: Any) -> Any:
    if optimized_is_awaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise RuntimeError("GraphQL execution failed to complete synchronously.")
    return result


def _get_current_operation(
    execution_context: ExecutionContext,
) -> OperationDefinitionNode | None:
    document = execution_context.graphql_document
    if document is None:
        return None

    operations = [
        definition
        for definition in document.definitions
        if isinstance(definition, OperationDefinitionNode)
    ]
    operation_name = execution_context.operation_name
    if operation_name is not None:
        for operation in operations:
            if operation.name and operation.name.value == operation_name:
                return operation
        return None

    if len(operations) == 1:
        return operations[0]

    return None


def _split_operation_directives(
    execution_context: ExecutionContext,
    operation: OperationDefinitionNode,
) -> tuple[list[DirectiveNode], list[DirectiveNode]]:
    pre_directives: list[DirectiveNode] = []
    post_directives: list[DirectiveNode] = []
    schema = execution_context.schema

    for directive in operation.directives or ():
        directive_name = directive.name.value
        if directive_name in SPECIFIED_DIRECTIVES:
            continue
        strawberry_directive = schema.get_directive_by_name(directive_name)
        if strawberry_directive is None:
            continue
        if strawberry_directive.resolver.value_parameter is not None:
            post_directives.append(directive)
        else:
            pre_directives.append(directive)

    return pre_directives, post_directives


def _coerce_operation_variables(
    execution_context: ExecutionContext,
    operation: OperationDefinitionNode,
) -> VariableValues | None:
    coerced = get_variable_values(
        execution_context.schema._schema,
        operation.variable_definitions or (),
        execution_context.variables or {},
    )
    if isinstance(coerced, list):
        return None

    return coerced


def _build_operation_info(
    execution_context: ExecutionContext,
    operation: OperationDefinitionNode,
    variable_values: VariableValues,
) -> Info[Any, Any]:
    schema = execution_context.schema
    graphql_schema = schema._schema
    document = execution_context.graphql_document
    fragments = (
        {
            definition.name.value: definition
            for definition in document.definitions
            if isinstance(definition, FragmentDefinitionNode)
        }
        if document is not None
        else {}
    )
    root_type_map = {
        "query": graphql_schema.query_type,
        "mutation": graphql_schema.mutation_type,
        "subscription": graphql_schema.subscription_type,
    }
    parent_type = root_type_map.get(operation.operation.value)

    raw_info = _OperationResolveInfo(
        field_name="",
        field_nodes=[],
        return_type=parent_type,
        parent_type=parent_type,
        path=None,
        schema=graphql_schema,
        fragments=fragments,
        root_value=execution_context.root_value,
        operation=operation,
        variable_values=variable_values.coerced,
        context=execution_context.context,
        is_awaitable=optimized_is_awaitable,
        abort_signal=None,
        async_helpers=None,
        operation_extensions=execution_context.operation_extensions,
    )
    return schema.config.info_class(
        _raw_info=raw_info,  # type: ignore[arg-type]
        _field=None,  # type: ignore[arg-type]
    )


def process_operation_directive(
    directive: DirectiveNode,
    value: Any,
    execution_context: ExecutionContext,
    operation: OperationDefinitionNode,
    variable_values: VariableValues,
) -> tuple[StrawberryDirective[Any], dict[str, Any]]:
    """Get a `StrawberryDirective` and prepare its arguments for an operation."""
    directive_name = directive.name.value
    schema = execution_context.schema

    strawberry_directive = schema.get_directive_by_name(directive_name)
    assert strawberry_directive is not None, f"Directive {directive_name} not found"

    directive_definition = schema._schema.get_directive(directive_name)
    assert directive_definition is not None, f"Directive {directive_name} not found"

    resolver = strawberry_directive.resolver
    info_parameter = resolver.info_parameter
    value_parameter = resolver.value_parameter

    strawberry_info = None
    if info_parameter or _has_input_object_arguments(strawberry_directive):
        strawberry_info = _build_operation_info(
            execution_context, operation, variable_values
        )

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


# the answer never changes for a directive, and checking it on every use of the
# directive would slow down queries that use many directives
_input_object_arguments: WeakKeyDictionary[StrawberryDirectiveResolver[Any], bool] = (
    WeakKeyDictionary()
)


def _has_input_object_arguments(directive: StrawberryDirective) -> bool:
    if (cached := _input_object_arguments.get(directive.resolver)) is not None:
        return cached

    result = any(_is_input_object(argument.type) for argument in directive.arguments)
    _input_object_arguments[directive.resolver] = result

    return result


def _is_input_object(type_: StrawberryType | type) -> bool:
    while isinstance(type_, StrawberryContainer):
        type_ = type_.of_type

    if isinstance(type_, LazyType):
        return _is_input_object(type_.resolve_type())

    return has_object_definition(type_)


__all__ = ["DirectivesExtension", "DirectivesExtensionSync"]
