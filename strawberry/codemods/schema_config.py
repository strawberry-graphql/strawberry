from __future__ import annotations

from typing import TYPE_CHECKING

import libcst as cst
import libcst.matchers as m
from libcst.codemod import VisitorBasedCodemodCommand
from libcst.codemod.visitors import RemoveImportsVisitor

if TYPE_CHECKING:
    from collections.abc import Sequence

# `batching_config` takes a mapping, the direct option takes the number itself
_BATCHING_CONFIG = "batching_config"
_MAX_BATCH_OPERATIONS = "max_batch_operations"
_MAX_OPERATIONS = "max_operations"

# private, so it has no direct equivalent: calls using it are left alone
_UNSUPPORTED_OPTIONS = frozenset({"_unsafe_disable_same_type_validation"})

# only a schema takes these options: other callables, such as
# `convert_arguments`, keep taking a config object
_SCHEMA_CALL = m.Call(func=m.Name("Schema") | m.Attribute(attr=m.Name("Schema")))

_CONFIG_CALL = m.Call(
    func=m.Name("StrawberryConfig") | m.Attribute(attr=m.Name("StrawberryConfig"))
)
_BATCHING_CONFIG_CALL = m.Call(
    func=m.Name("BatchingConfig") | m.Attribute(attr=m.Name("BatchingConfig"))
)


def _keyword_arg(name: str, value: cst.BaseExpression) -> cst.Arg:
    return cst.Arg(
        value=value,
        keyword=cst.Name(name),
        equal=cst.AssignEqual(
            whitespace_before=cst.SimpleWhitespace(""),
            whitespace_after=cst.SimpleWhitespace(""),
        ),
    )


class ConvertSchemaConfigToOptions(VisitorBasedCodemodCommand):
    DESCRIPTION: str = (
        "Converts Schema(config=StrawberryConfig(...)) to Schema(...), passing "
        "the schema options directly"
    )

    def leave_Call(  # noqa: N802
        self, original_node: cst.Call, updated_node: cst.Call
    ) -> cst.BaseExpression:
        if not m.matches(updated_node, _SCHEMA_CALL):
            return updated_node

        config_index = next(
            (
                index
                for index, arg in enumerate(updated_node.args)
                if arg.keyword is not None and arg.keyword.value == "config"
            ),
            None,
        )

        if config_index is None:
            return updated_node

        config_arg = updated_node.args[config_index]

        if not m.matches(config_arg.value, _CONFIG_CALL):
            return updated_node

        options = self._convert_options(
            cst.ensure_type(config_arg.value, cst.Call).args
        )

        if options is None:
            return updated_node

        RemoveImportsVisitor.remove_unused_import(
            self.context, "strawberry.schema.config", "StrawberryConfig"
        )
        RemoveImportsVisitor.remove_unused_import(
            self.context, "strawberry.schema.config", "BatchingConfig"
        )

        args_before = list(updated_node.args[:config_index])
        args_after = list(updated_node.args[config_index + 1 :])

        args = [
            *args_before,
            *self._with_separators(options, args_before, config_arg),
            *args_after,
        ]

        # the replaced argument was the last one, so whatever now ends the call
        # has to inherit how it was terminated
        if not args_after and args:
            args[-1] = self._terminate(args[-1], config_arg)

        return updated_node.with_changes(args=args)

    def _convert_options(self, args: Sequence[cst.Arg]) -> list[cst.Arg] | None:
        options: list[cst.Arg] = []

        for arg in args:
            if arg.keyword is None or arg.star:
                return None

            name = arg.keyword.value

            if name in _UNSUPPORTED_OPTIONS:
                return None

            if name == _BATCHING_CONFIG:
                max_operations = self._find_max_operations(arg.value)

                if max_operations is None:
                    return None

                options.append(_keyword_arg(_MAX_BATCH_OPERATIONS, max_operations))
                continue

            options.append(_keyword_arg(name, arg.value))

        return options

    def _find_max_operations(
        self, value: cst.BaseExpression
    ) -> cst.BaseExpression | None:
        if m.matches(value, _BATCHING_CONFIG_CALL):
            return next(
                (
                    arg.value
                    for arg in cst.ensure_type(value, cst.Call).args
                    if arg.keyword is not None and arg.keyword.value == _MAX_OPERATIONS
                ),
                None,
            )

        if isinstance(value, cst.Dict):
            return next(
                (
                    element.value
                    for element in value.elements
                    if isinstance(element, cst.DictElement)
                    and isinstance(element.key, cst.SimpleString)
                    and element.key.raw_value == _MAX_OPERATIONS
                ),
                None,
            )

        return None

    def _with_separators(
        self,
        options: Sequence[cst.Arg],
        args_before: Sequence[cst.Arg],
        config_arg: cst.Arg,
    ) -> list[cst.Arg]:
        # the comma of the preceding argument carries the layout between
        # arguments, so reusing it keeps a multi-line call multi-line
        if args_before and isinstance(args_before[-1].comma, cst.Comma):
            separator = args_before[-1].comma
        elif isinstance(config_arg.comma, cst.Comma):
            separator = config_arg.comma
        else:
            separator = cst.Comma(whitespace_after=cst.SimpleWhitespace(" "))

        last = len(options) - 1

        return [
            option.with_changes(comma=separator)
            if index != last
            else self._terminate(option, config_arg)
            for index, option in enumerate(options)
        ]

    def _terminate(self, arg: cst.Arg, config_arg: cst.Arg) -> cst.Arg:
        # `whitespace_after_arg` holds what comes before the closing parenthesis,
        # so without it the call would lose its final line break
        return arg.with_changes(
            comma=config_arg.comma,
            whitespace_after_arg=config_arg.whitespace_after_arg,
        )
