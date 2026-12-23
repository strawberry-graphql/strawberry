from collections import defaultdict
from typing import Any

from graphql import (
    DocumentNode,
    ExecutableDefinitionNode,
    FragmentDefinitionNode,
    GraphQLNamedType,
    ObjectValueNode,
    OperationDefinitionNode,
    ValidationContext,
    ValidationRule,
    VariableNode,
    get_named_type,
)

from strawberry.exceptions import StrawberryInputCoercionError


class OneOfInputValidationRule(ValidationRule):
    def __init__(self, validation_context: ValidationContext) -> None:
        super().__init__(validation_context)
        self._operations: list[OperationDefinitionNode] = []
        self._current_definition: ExecutableDefinitionNode | None = None
        self._variable_usages: dict[
            int, list[tuple[ObjectValueNode, GraphQLNamedType, str]]
        ] = defaultdict(list)

    def enter_operation_definition(
        self, node: OperationDefinitionNode, *_args: Any
    ) -> None:
        self._operations.append(node)
        self._current_definition = node

    def leave_operation_definition(
        self, node: OperationDefinitionNode, *_args: Any
    ) -> None:
        self._current_definition = None

    def enter_fragment_definition(
        self, node: FragmentDefinitionNode, *_args: Any
    ) -> None:
        self._current_definition = node

    def leave_fragment_definition(
        self, node: FragmentDefinitionNode, *_args: Any
    ) -> None:
        self._current_definition = None

    def enter_object_value(self, node: ObjectValueNode, *_args: Any) -> None:
        type_ = get_named_type(self.context.get_input_type())

        if not type_:
            return

        strawberry_type = type_.extensions.get("strawberry-definition")

        if strawberry_type and strawberry_type.is_one_of:
            self.validate_one_of(node, type_)

    def validate_one_of(self, node: ObjectValueNode, type: GraphQLNamedType) -> None:
        field_node_map = {field.name.value: field for field in node.fields}
        keys = list(field_node_map.keys())
        is_not_exactly_one_field = len(keys) != 1

        if is_not_exactly_one_field:
            self.report_error(
                StrawberryInputCoercionError(
                    f"OneOf Input Object '{type.name}' must specify exactly one key.",
                    nodes=[node],
                )
            )

            return

        value = field_node_map[keys[0]].value
        is_null_literal = not value or value.kind == "null_value"

        if is_null_literal:
            self.report_error(
                StrawberryInputCoercionError(
                    f"Field '{type.name}.{keys[0]}' must be non-null.",
                    nodes=[node],
                )
            )

            return

        if isinstance(value, VariableNode) and self._current_definition is not None:
            self._variable_usages[id(self._current_definition)].append(
                (node, type, value.name.value)
            )

    def leave_document(self, _node: DocumentNode, *_args: Any) -> None:
        for operation in self._operations:
            variable_definitions = {
                var_def.variable.name.value: var_def
                for var_def in operation.variable_definitions or ()
            }
            definitions: list[ExecutableDefinitionNode] = [
                operation,
                *self.context.get_recursively_referenced_fragments(operation),
            ]

            for definition in definitions:
                for object_node, input_type, variable_name in self._variable_usages.get(
                    id(definition), ()
                ):
                    variable_definition = variable_definitions.get(variable_name)
                    if variable_definition is None:
                        continue

                    if variable_definition.type.kind != "non_null_type":
                        self.report_error(
                            StrawberryInputCoercionError(
                                f"Variable '{variable_name}' must be non-nullable to be used for OneOf Input Object '{input_type.name}'.",
                                nodes=[object_node],
                            )
                        )


__all__ = ["OneOfInputValidationRule"]
