from __future__ import annotations

import textwrap
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from strawberry.codegen import CodegenFile, QueryCodegenPlugin
from strawberry.codegen.types import (
    GraphQLEnum,
    GraphQLEnumValue,
    GraphQLFragmentType,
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
        shared_fragments: bool = False,
        shared_fragment_types: dict[str, GraphQLType] | None = None,
    ) -> None:
        self.imports: dict[str, set[str]] = defaultdict(set)
        # Names of the classes printed so far. A reference to a class that
        # isn't defined yet (a type that refers to itself, directly or through
        # other types) is quoted, so the generated module can be imported.
        self.defined_types: set[str] = set()
        self.outfile_name: str = query.with_suffix(".py").name
        self.query = query
        self.shared_fragments = shared_fragments
        self.shared_fragment_types = shared_fragment_types

    def _collect_deps(self, type_: GraphQLType, seen: set[int]) -> list[GraphQLType]:
        tid = id(type_)
        if tid in seen:
            return []
        seen.add(tid)
        deps: list[GraphQLType] = []
        if isinstance(type_, GraphQLObjectType):
            for fld in type_.fields:
                deps.extend(self._collect_deps(fld.type, seen))
        elif isinstance(type_, (GraphQLOptional, GraphQLList)):
            deps.extend(self._collect_deps(type_.of_type, seen))
        elif isinstance(type_, GraphQLUnion):
            for member in type_.types:
                deps.extend(self._collect_deps(member, seen))
        deps.append(type_)
        return deps

    def generate_code(
        self, types: list[GraphQLType], operation: GraphQLOperation
    ) -> list[CodegenFile]:
        if not self.shared_fragments:
            printed_types = list(
                filter(None, (self._print_type(type) for type in types))
            )
            imports = self._print_imports()

            code = imports + "\n\n" + "\n\n".join(printed_types)

            return [CodegenFile(self.outfile_name, code.strip())]

        fragment_types = [t for t in types if isinstance(t, GraphQLFragmentType)]
        operation_types = [t for t in types if not isinstance(t, GraphQLFragmentType)]

        if not fragment_types and not self.shared_fragment_types:
            printed_types = list(
                filter(None, (self._print_type(type) for type in operation_types))
            )
            imports = self._print_imports()
            code = imports + "\n\n" + "\n\n".join(printed_types)
            return [CodegenFile(self.outfile_name, code.strip())]

        # Collect all fragment types and their dependencies for fragments.py
        frag_seen: set[int] = set()
        frag_deps: list[GraphQLType] = []
        for frag in fragment_types:
            frag_deps.extend(self._collect_deps(frag, frag_seen))

        if self.shared_fragment_types is not None:
            for dep in frag_deps:
                if hasattr(dep, "name"):
                    self.shared_fragment_types.setdefault(dep.name, dep)
            all_frag_types = list(self.shared_fragment_types.values())
        else:
            all_frag_types = frag_deps

        shared_names = {
            dep.name
            for dep in all_frag_types
            if isinstance(
                dep,
                (GraphQLFragmentType, GraphQLObjectType, GraphQLEnum, GraphQLUnion),
            )
            or (
                isinstance(dep, GraphQLScalar)
                and dep.name not in self.SCALARS_TO_PYTHON_TYPES
            )
        }

        local_operation_types = [
            t
            for t in operation_types
            if not (hasattr(t, "name") and t.name in shared_names)
        ]

        # Import only shared types/fragments directly referenced by local operation types
        op_dep_names: set[str] = set()
        stack: list[GraphQLType] = list(local_operation_types)
        op_seen: set[int] = set()
        while stack:
            cur = stack.pop()
            if id(cur) in op_seen:
                continue
            op_seen.add(id(cur))
            if hasattr(cur, "name") and cur.name in shared_names:
                op_dep_names.add(cur.name)
                continue
            if isinstance(cur, GraphQLObjectType):
                stack.extend(fld.type for fld in cur.fields)
            elif isinstance(cur, (GraphQLOptional, GraphQLList)):
                stack.append(cur.of_type)
            elif isinstance(cur, GraphQLUnion):
                stack.extend(cur.types)

        printed_op_types = list(
            filter(None, (self._print_type(type) for type in local_operation_types))
        )
        for frag_name in sorted(op_dep_names):
            self.imports["fragments"].add(frag_name)
        op_imports = self._print_imports()
        op_code = (op_imports + "\n\n" + "\n\n".join(printed_op_types)).strip()

        files: list[CodegenFile] = []
        if all_frag_types:
            frag_plugin = PythonPlugin(
                self.query.with_name("fragments.py"),
                shared_fragments=False,
            )
            printed_frags = list(
                filter(None, (frag_plugin._print_type(t) for t in all_frag_types))
            )
            frag_imports = frag_plugin._print_imports()
            frag_code = (frag_imports + "\n\n" + "\n\n".join(printed_frags)).strip()
            files.append(CodegenFile("fragments.py", frag_code))

        files.append(CodegenFile(self.outfile_name, op_code))
        return files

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

        if isinstance(type_, GraphQLEnum):
            self.imports["enum"].add("Enum")

            return type_.name

        if isinstance(type_, GraphQLObjectType):
            if type_.name not in self.defined_types:
                return f'"{type_.name}"'

            return type_.name

        if (
            isinstance(type_, GraphQLScalar)
            and type_.name in self.SCALARS_TO_PYTHON_TYPES
        ):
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

        self.defined_types.add(type_.name)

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
        if type_.name in self.SCALARS_TO_PYTHON_TYPES:
            return ""

        assert type_.python_type is not None, (
            f"Scalar type must have a python type: {type_.name}"
        )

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
