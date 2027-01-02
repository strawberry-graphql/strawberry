from __future__ import annotations

import functools
import importlib
import inspect
from pathlib import Path  # noqa: TC003
from typing import TYPE_CHECKING, cast

import rich
import typer
from rich.markup import escape

from strawberry.cli.app import app
from strawberry.cli.utils import load_schema
from strawberry.codegen import ConsolePlugin, QueryCodegen, QueryCodegenPlugin
from strawberry.codegen.exceptions import InvalidOperationError


def _is_codegen_plugin(obj: object) -> bool:
    return (
        inspect.isclass(obj)
        and issubclass(obj, (QueryCodegenPlugin, ConsolePlugin))
        and obj is not QueryCodegenPlugin
    )


def _import_plugin(plugin: str) -> type[QueryCodegenPlugin] | None:
    module_name = plugin
    symbol_name: str | None = None

    if ":" in plugin:
        module_name, symbol_name = plugin.split(":", 1)

    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError:
        return None

    if symbol_name:
        obj = getattr(module, symbol_name)

        assert _is_codegen_plugin(obj)
        return obj

    symbols = {
        key: value for key, value in module.__dict__.items() if not key.startswith("__")
    }

    if "__all__" in module.__dict__:
        symbols = {
            name: symbol
            for name, symbol in symbols.items()
            if name in module.__dict__["__all__"]
        }

    for obj in symbols.values():
        if _is_codegen_plugin(obj):
            return obj

    return None


@functools.lru_cache
def _load_plugin(
    plugin_path: str,
) -> type[QueryCodegenPlugin | ConsolePlugin]:
    # try to import plugin_name from current folder
    # then try to import from strawberry.codegen.plugins

    plugin = _import_plugin(plugin_path)

    if plugin is None and "." not in plugin_path:
        plugin = _import_plugin(f"strawberry.codegen.plugins.{plugin_path}")

    if plugin is None:
        rich.print(f"[red]Error: Plugin {plugin_path} not found")
        raise typer.Exit(1)

    return plugin


if TYPE_CHECKING:
    from strawberry.codegen.types import GraphQLType


def _load_plugins(
    plugin_ids: list[str],
    query: Path,
    shared_fragments: bool = False,
    shared_fragment_types: dict[str, GraphQLType] | None = None,
) -> list[QueryCodegenPlugin | ConsolePlugin]:
    plugins = []
    for ptype_id in plugin_ids:
        ptype = _load_plugin(ptype_id)
        params = inspect.signature(ptype.__init__).parameters
        kwargs: dict[str, object] = {}
        if shared_fragments and "shared_fragments" in params:
            kwargs["shared_fragments"] = True
        if shared_fragment_types is not None and "shared_fragment_types" in params:
            kwargs["shared_fragment_types"] = shared_fragment_types
        plugin = ptype(query, **kwargs)  # type: ignore[arg-type]
        plugins.append(plugin)

    return plugins


def _printable(text: str) -> str:
    """Escape control characters, so a file name can't send escape sequences to the terminal."""
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode()
        for char in text
    )


@app.command(help="Generate code from a query")
def codegen(  # noqa: PLR0917
    query: list[Path] | None = typer.Argument(
        default=None, exists=True, dir_okay=False
    ),
    schema: str = typer.Option(..., help="Python path to the schema file"),
    app_dir: str = typer.Option(
        ".",
        "--app-dir",
        show_default=True,
        help=(
            "Look for the module in the specified directory, by adding this to the "
            "PYTHONPATH. Defaults to the current working directory. "
            "Works the same as `--app-dir` in uvicorn."
        ),
    ),
    output_dir: Path = typer.Option(
        ...,
        "-o",
        "--output-dir",
        exists=True,
        file_okay=False,
        dir_okay=True,
        writable=True,
        resolve_path=True,
    ),
    selected_plugins: list[str] = typer.Option(
        ...,
        "-p",
        "--plugins",
    ),
    cli_plugin: str | None = None,
    shared_fragments: bool = typer.Option(
        False,
        "--shared-fragments",
        help="Emit fragment classes once in `fragments.py` and import them from operation modules.",
    ),
) -> None:
    if not query:
        return

    schema_symbol = load_schema(schema, app_dir)

    console_plugin_type = _load_plugin(cli_plugin) if cli_plugin else ConsolePlugin
    console_plugin = console_plugin_type(output_dir)
    assert isinstance(console_plugin, ConsolePlugin)
    console_plugin.before_any_start()

    shared_fragment_types: dict[str, GraphQLType] | None = (
        {} if shared_fragments else None
    )

    for q in query:
        plugins = cast(
            "list[QueryCodegenPlugin]",
            _load_plugins(
                selected_plugins,
                q,
                shared_fragments=shared_fragments,
                shared_fragment_types=shared_fragment_types,
            ),
        )

        code_generator = QueryCodegen(
            schema_symbol, plugins=plugins, console_plugin=console_plugin
        )
        try:
            code_generator.run(q.read_text())
        except InvalidOperationError as error:
            for message in error.messages:
                rich.print(f"[red]Error: {escape(_printable(f'{q}:{message}'))}")
            raise typer.Exit(1) from error

    console_plugin.after_all_finished()
