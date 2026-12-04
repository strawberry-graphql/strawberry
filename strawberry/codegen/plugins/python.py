from __future__ import annotations

import ast
import textwrap
import warnings
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from strawberry.codegen import CodegenFile, QueryCodegenPlugin
from strawberry.codegen.types import (
    GraphQLEnum,
    GraphQLEnumValue,
    GraphQLList,
    GraphQLNullValue,
    GraphQLObjectType,
    GraphQLOptional,
    GraphQLScalar,
    GraphQLUnion,
)

if TYPE_CHECKING:
    from pathlib import Path

    from strawberry.codegen.types import (
        GraphQLArgumentValue,
        GraphQLField,
        GraphQLOperation,
        GraphQLType,
    )


@dataclass
class PythonType:
    type: str
    module: str | None = None


class PythonPlugin(QueryCodegenPlugin):
    SCALARS_TO_PYTHON_TYPES: ClassVar[dict[str, PythonType]] = {
        "ID": PythonType("str"),
        "Int": PythonType("int"),
        "String": PythonType("str"),
        "Float": PythonType("float"),
        "Boolean": PythonType("bool"),
        "UUID": PythonType("UUID", "uuid"),
        "Date": PythonType("date", "datetime"),
        "DateTime": PythonType("datetime", "datetime"),
        "Time": PythonType("time", "datetime"),
        "Decimal": PythonType("Decimal", "decimal"),
    }

    def __init__(
        self,
        query: Path,
        scalar_map: dict[str, str] | None = None,
    ) -> None:
        self.imports: dict[str, set[str]] = defaultdict(set)
        self._import_aliases: dict[tuple[str, str], str] = {}
        self._used_symbols: set[str] = set()
        self.outfile_name: str = query.with_suffix(".py").name
        self.query = query
        self.scalar_map: dict[str, str] = scalar_map or {}

    def _register_import(self, module: str, symbol: str) -> str:
        key = (module, symbol)
        if key in self._import_aliases:
            return self._import_aliases[key]

        alias = symbol
        if alias in self._used_symbols:
            suffix = 2
            while f"{symbol}_{suffix}" in self._used_symbols:
                suffix += 1
            alias = f"{symbol}_{suffix}"
            self.imports[module].add(f"{symbol} as {alias}")
        else:
            self.imports[module].add(symbol)

        self._used_symbols.add(alias)
        self._import_aliases[key] = alias
        return alias

    def _transform_type_ast(self, node: ast.AST, annotation: str) -> ast.expr:
        if isinstance(node, ast.Name):
            if node.id == "Any":
                self._register_import("typing", "Any")
            return ast.Name(id=node.id, ctx=ast.Load())

        if isinstance(node, ast.Constant) and (
            node.value is None or isinstance(node.value, str) or node.value is Ellipsis
        ):
            return ast.Constant(value=node.value)

        if isinstance(node, ast.Attribute):
            parts: list[str] = []
            cur: ast.AST = node
            while isinstance(cur, ast.Attribute):
                parts.append(cur.attr)
                cur = cur.value
            if not isinstance(cur, ast.Name):
                raise ValueError(  # noqa: TRY004
                    f"Unsupported scalar type annotation: {annotation!r}"
                )
            parts.append(cur.id)
            parts.reverse()
            module = ".".join(parts[:-1])
            symbol = parts[-1]
            alias = self._register_import(module, symbol)
            return ast.Name(id=alias, ctx=ast.Load())

        if isinstance(node, ast.Subscript):
            return ast.Subscript(
                value=self._transform_type_ast(node.value, annotation),
                slice=self._transform_type_ast(node.slice, annotation),
                ctx=ast.Load(),
            )

        if isinstance(node, ast.Tuple):
            return ast.Tuple(
                elts=[self._transform_type_ast(el, annotation) for el in node.elts],
                ctx=ast.Load(),
            )

        if isinstance(node, ast.List):
            return ast.List(
                elts=[self._transform_type_ast(el, annotation) for el in node.elts],
                ctx=ast.Load(),
            )

        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return ast.BinOp(
                left=self._transform_type_ast(node.left, annotation),
                op=ast.BitOr(),
                right=self._transform_type_ast(node.right, annotation),
            )

        raise ValueError(f"Unsupported scalar type annotation: {annotation!r}")

    def _resolve_scalar_annotation(self, annotation: str) -> str:
        stripped = annotation.strip()
        if not stripped:
            raise ValueError("Scalar type annotation cannot be empty")
        try:
            tree = ast.parse(stripped, mode="eval")
        except SyntaxError as exc:
            raise ValueError(
                f"Invalid scalar type annotation: {annotation!r}"
            ) from exc
        transformed = self._transform_type_ast(tree.body, annotation)
        return ast.unparse(transformed)

    def generate_code(
        self, types: list[GraphQLType], operation: GraphQLOperation
    ) -> list[CodegenFile]:
        printed_types = list(filter(None, (self._print_type(type) for type in types)))
        imports = self._print_imports()

        code = imports + "\n\n" + "\n\n".join(printed_types)

        return [CodegenFile(self.outfile_name, code.strip())]

    def _print_imports(self) -> str:
        imports = [
            f"from {import_} import {', '.join(sorted(types))}"
            for import_, types in self.imports.items()
        ]

        return "\n".join(imports)

    def _get_type_name(self, type_: GraphQLType) -> str:
        if isinstance(type_, GraphQLOptional):
            self.imports["typing"].add("Optional")

            return f"Optional[{self._get_type_name(type_.of_type)}]"

        if isinstance(type_, GraphQLList):
            return f"list[{self._get_type_name(type_.of_type)}]"

        if isinstance(type_, GraphQLUnion):
            # TODO: wrong place for this
            self.imports["typing"].add("Union")

            return type_.name

        if isinstance(type_, (GraphQLObjectType, GraphQLEnum)):
            if isinstance(type_, GraphQLEnum):
                self.imports["enum"].add("Enum")

            return type_.name

        if isinstance(type_, GraphQLScalar):
            if type_.name in self.scalar_map:
                return self._resolve_scalar_annotation(self.scalar_map[type_.name])

            if type_.name in self.SCALARS_TO_PYTHON_TYPES:
                python_type = self.SCALARS_TO_PYTHON_TYPES[type_.name]

                if python_type.module is not None:
                    self.imports[python_type.module].add(python_type.type)

                return python_type.type

        self.imports["typing"].add("NewType")

        return type_.name

    def _print_field(self, field: GraphQLField) -> str:
        name = field.name

        if field.alias:
            name = f"# alias for {field.name}\n{field.alias}"

        default_value = ""
        if field.default_value is not None:
            default_value = f" = {self._print_argument_value(field.default_value)}"
        return f"{name}: {self._get_type_name(field.type)}{default_value}"

    def _print_argument_value(self, argval: GraphQLArgumentValue) -> str:
        if hasattr(argval, "values"):
            if isinstance(argval.values, list):
                return (
                    "["
                    + ", ".join(self._print_argument_value(v) for v in argval.values)
                    + "]"
                )
            if isinstance(argval.values, dict):
                return (
                    "{"
                    + ", ".join(
                        f"{k!r}: {self._print_argument_value(v)}"
                        for k, v in argval.values.items()
                    )
                    + "}"
                )
            raise TypeError(f"Unrecognized values type: {argval}")
        if isinstance(argval, GraphQLEnumValue):
            # This is an enum.  It needs the namespace alongside the name.
            if argval.enum_type is None:
                raise ValueError(
                    "GraphQLEnumValue must have a type for python code gen. {argval}"
                )
            return f"{argval.enum_type}.{argval.name}"
        if isinstance(argval, GraphQLNullValue):
            return "None"
        if not hasattr(argval, "value"):
            raise TypeError(f"Unrecognized values type: {argval}")
        return repr(argval.value)

    def _print_enum_value(self, value: str) -> str:
        return f'{value} = "{value}"'

    def _print_object_type(self, type_: GraphQLObjectType) -> str:
        fields = "\n".join(
            self._print_field(field)
            for field in type_.fields
            if field.name != "__typename"
        )

        indent = 4 * " "
        lines = [
            f"class {type_.name}:",
        ]
        if type_.graphql_typename:
            lines.append(
                textwrap.indent(f"# typename: {type_.graphql_typename}", indent)
            )
        lines.append(textwrap.indent(fields, indent))

        return "\n".join(lines)

    def _print_enum_type(self, type_: GraphQLEnum) -> str:
        values = "\n".join(self._print_enum_value(value) for value in type_.values)

        return "\n".join(
            [
                f"class {type_.name}(Enum):",
                textwrap.indent(values, " " * 4),
            ]
        )

    def _print_scalar_type(self, type_: GraphQLScalar) -> str:
        if type_.name in self.scalar_map or type_.name in self.SCALARS_TO_PYTHON_TYPES:
            return ""

        if type_.python_type is None:
            warnings.warn(
                f"Scalar type {type_.name!r} has no Python type; falling back to Any",
                stacklevel=2,
            )
            self.imports["typing"].add("Any")
            return f'{type_.name} = NewType("{type_.name}", Any)'

        return f'{type_.name} = NewType("{type_.name}", {type_.python_type.__name__})'

    def _print_union_type(self, type_: GraphQLUnion) -> str:
        return f"{type_.name} = Union[{', '.join([t.name for t in type_.types])}]"

    def _print_type(self, type_: GraphQLType) -> str:
        if isinstance(type_, GraphQLUnion):
            return self._print_union_type(type_)

        if isinstance(type_, GraphQLObjectType):
            return self._print_object_type(type_)

        if isinstance(type_, GraphQLEnum):
            return self._print_enum_type(type_)

        if isinstance(type_, GraphQLScalar):
            return self._print_scalar_type(type_)

        raise ValueError(f"Unknown type: {type}")  # pragma: no cover


__all__ = ["PythonPlugin"]
