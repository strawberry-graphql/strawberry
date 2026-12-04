from __future__ import annotations

import functools
import importlib
import inspect
import json
from pathlib import Path  # noqa: TC003
from typing import cast

import rich
import typer

from strawberry.cli.app import app
from strawberry.cli.utils import load_schema
from strawberry.codegen import ConsolePlugin, QueryCodegen, QueryCodegenPlugin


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


def _load_scalar_map(
    config_path: Path | None,
    scalar_args: list[str] | None,
) -> dict[str, str]:
    scalar_map: dict[str, str] = {}

    if config_path is not None:
        suffix = config_path.suffix.lower()
        try:
            raw_text = config_path.read_text(encoding="utf-8")
        except OSError as exc:
            rich.print(f"[red]Error reading config file {config_path}: {exc}")
            raise typer.Exit(1) from exc

        data: object
        if suffix == ".json":
            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                rich.print(f"[red]Error parsing JSON config {config_path}: {exc}")
                raise typer.Exit(1) from exc
        elif suffix == ".toml":
            import tomllib

            try:
                data = tomllib.loads(raw_text)
            except tomllib.TOMLDecodeError as exc:
                rich.print(f"[red]Error parsing TOML config {config_path}: {exc}")
                raise typer.Exit(1) from exc
        elif suffix in {".yaml", ".yml"}:
            try:
                import yaml  # type: ignore[import-untyped]
            except ImportError as exc:
                rich.print("[red]Error: PyYAML is required to read YAML config files")
                raise typer.Exit(1) from exc
            try:
                data = yaml.safe_load(raw_text)
            except yaml.YAMLError as exc:
                rich.print(f"[red]Error parsing YAML config {config_path}: {exc}")
                raise typer.Exit(1) from exc
            if data is None:
                data = {}
        else:
            rich.print(
                f"[red]Error: Unsupported config format {config_path.suffix!r} "
                "(expected .json, .toml, .yaml, or .yml)"
            )
            raise typer.Exit(1)

        if not isinstance(data, dict):
            rich.print(f"[red]Error: Config root in {config_path} must be a mapping")
            raise typer.Exit(1)

        scalars = data.get("scalars", {})
        if not isinstance(scalars, dict):
            rich.print(
                f"[red]Error: Config 'scalars' in {config_path} must be a mapping"
            )
            raise typer.Exit(1)
        for k, v in scalars.items():
            key = str(k).strip()
            val = str(v).strip()
            if not key or not val:
                rich.print(
                    f"[red]Error: Empty scalar name or annotation in {config_path}"
                )
                raise typer.Exit(1)
            scalar_map[key] = val

    for entry in scalar_args or ():
        if "=" not in entry:
            rich.print(
                f"[red]Error: Invalid --scalar value {entry!r}; expected NAME=TYPE"
            )
            raise typer.Exit(1)
        name, annotation = entry.split("=", 1)
        name = name.strip()
        annotation = annotation.strip()
        if not name or not annotation:
            rich.print(
                f"[red]Error: Invalid --scalar value {entry!r}; expected non-empty NAME=TYPE"
            )
            raise typer.Exit(1)
        scalar_map[name] = annotation

    return scalar_map


def _load_plugins(
    plugin_ids: list[str],
    query: Path,
    scalar_map: dict[str, str] | None = None,
) -> list[QueryCodegenPlugin | ConsolePlugin]:
    plugins = []
    for ptype_id in plugin_ids:
        ptype = _load_plugin(ptype_id)
        if scalar_map and "scalar_map" in inspect.signature(ptype.__init__).parameters:
            plugin = ptype(query, scalar_map=scalar_map)  # type: ignore[call-arg]
        else:
            plugin = ptype(query)
        plugins.append(plugin)

    return plugins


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
    config: Path | None = typer.Option(
        None,
        "-c",
        "--config",
        exists=True,
        file_okay=True,
        dir_okay=False,
        help="Path to a JSON, TOML, or YAML (requires PyYAML) config file with a `scalars` mapping.",
    ),
    scalar: list[str] | None = typer.Option(
        None,
        "-s",
        "--scalar",
        help="Map a custom scalar to a Python type annotation (e.g. JSONObject=dict[str,typing.Any]).",
    ),
) -> None:
    if not query:
        return

    scalar_map = _load_scalar_map(config, scalar)
    schema_symbol = load_schema(schema, app_dir)

    console_plugin_type = _load_plugin(cli_plugin) if cli_plugin else ConsolePlugin
    console_plugin = console_plugin_type(output_dir)
    assert isinstance(console_plugin, ConsolePlugin)
    console_plugin.before_any_start()

    for q in query:
        plugins = cast(
            "list[QueryCodegenPlugin]",
            _load_plugins(selected_plugins, q, scalar_map=scalar_map),
        )

        code_generator = QueryCodegen(
            schema_symbol, plugins=plugins, console_plugin=console_plugin
        )
        code_generator.run(q.read_text())

    console_plugin.after_all_finished()
