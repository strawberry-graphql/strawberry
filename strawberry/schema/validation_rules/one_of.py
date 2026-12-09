from typing import Any

from graphql import (
    FragmentDefinitionNode,
    GraphQLNamedType,
    ObjectValueNode,
    OperationDefinitionNode,
    ValidationContext,
    ValidationRule,
    VariableDefinitionNode,
    get_named_type,
)

from strawberry.exceptions import StrawberryInputCoercionError


class OneOfInputValidationRule(ValidationRule):
    def __init__(self, validation_context: ValidationContext) -> None:
        super().__init__(validation_context)
        self.variable_definitions: dict[str, VariableDefinitionNode] = {}
        self._current_fragment: str | None = None
        self._fragment_operations: dict[str, list[OperationDefinitionNode]] = {}

        for definition in self.context.document.definitions:
            if isinstance(definition, OperationDefinitionNode):
                for fragment in self.context.get_recursively_referenced_fragments(
                    definition
                ):
                    self._fragment_operations.setdefault(
                        fragment.name.value, []
                    ).append(definition)

    def enter_operation_definition(
        self, node: OperationDefinitionNode, *_args: Any
    ) -> None:
        self.variable_definitions = {
            var_def.variable.name.value: var_def
            for var_def in (node.variable_definitions or ())
        }

    def leave_operation_definition(
        self, node: OperationDefinitionNode, *_args: Any
    ) -> None:
        self.variable_definitions = {}

    def enter_fragment_definition(
        self, node: FragmentDefinitionNode, *_args: Any
    ) -> None:
        self._current_fragment = node.name.value

    def leave_fragment_definition(
        self, node: FragmentDefinitionNode, *_args: Any
    ) -> None:
        self._current_fragment = None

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
        is_variable = value.kind == "variable"

        if is_null_literal:
            self.report_error(
                StrawberryInputCoercionError(
                    f"Field '{type.name}.{keys[0]}' must be non-null.",
                    nodes=[node],
                )
            )

            return

        if is_variable:
            variable_name = value.name.value  # type: ignore

            if self._current_fragment is not None:
                definitions = [
                    var_def
                    for op in self._fragment_operations.get(self._current_fragment, [])
                    for var_def in (op.variable_definitions or ())
                    if var_def.variable.name.value == variable_name
                ]
            else:
                definition = self.variable_definitions.get(variable_name)
                definitions = [definition] if definition is not None else []

            for definition in definitions:
                if definition.type.kind != "non_null_type":
                    self.report_error(
                        StrawberryInputCoercionError(
                            f"Variable '{variable_name}' must be non-nullable to be used for OneOf Input Object '{type.name}'.",
                            nodes=[node],
                        )
                    )
                    break


__all__ = ["OneOfInputValidationRule"]
