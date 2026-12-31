import ast
import importlib
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from strawberry.exceptions import StrawberryException
from tests.http.clients import HTTP_CLIENTS, WEBSOCKET_CLIENTS

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _find_modules_subclassing(name: str) -> list[Path]:
    return [
        path.relative_to(ROOT)
        for path in (ROOT / "strawberry").rglob("*.py")
        if any(
            re.search(rf"\b{name}\b", ast.unparse(base))
            for node in ast.walk(ast.parse(_read(path)))
            if isinstance(node, ast.ClassDef)
            for base in node.bases
        )
    ]


def _find_integrations() -> set[str]:
    integrations = {
        path.parts[1] for path in _find_modules_subclassing("(Sync|Async)BaseHTTPView")
    }
    assert {"chalice", "django"} <= integrations

    return integrations


def _get_banned_integrations(config: dict[str, Any]) -> set[str]:
    banned = config["lint"]["flake8-tidy-imports"]["banned-api"]

    return {name.removeprefix("strawberry.") for name in banned}


@pytest.mark.parametrize(
    "is_pydantic", [False, pytest.param(True, marks=pytest.mark.pydantic)]
)
def test_every_exception_has_a_documentation_page(is_pydantic: bool) -> None:
    if is_pydantic:
        pytest.importorskip("pydantic", minversion="2.11")

    modules = {
        ".".join(path.with_suffix("").parts).removesuffix(".__init__")
        for path in _find_modules_subclassing("StrawberryException")
        if ("pydantic" in path.parts) is is_pydantic
    }
    for module in modules:
        importlib.import_module(module)

    pending = [StrawberryException]
    missing = set()
    while pending:
        exception = pending.pop()
        pending.extend(exception.__subclasses__())

        if exception.__module__ in modules and exception is not StrawberryException:
            # `documentation_path` is a property, and doesn't need the arguments of
            # `__init__`
            path = exception.__new__(exception).documentation_path
            if not (DOCS / f"errors/{path}.md").exists():
                missing.add(exception.__name__)

    assert modules
    assert missing == set()


def test_every_integration_runs_the_http_tests() -> None:
    clients = "".join(
        _read(ROOT / f"tests/http/clients/{module}.py") for _, module, _ in HTTP_CLIENTS
    )
    tested = set(re.findall(r"^from strawberry\.(\w+)", clients, re.MULTILINE))

    assert _find_integrations() - tested == set()


def test_every_http_client_is_registered() -> None:
    defined = {
        (node.name, path.stem)
        for path in (ROOT / "tests/http/clients").glob("*.py")
        for node in ast.walk(ast.parse(_read(path)))
        if isinstance(node, ast.ClassDef)
        and any(ast.unparse(base).endswith("HttpClient") for base in node.bases)
    }

    assert defined == {(name, module) for name, module, _ in HTTP_CLIENTS}


def test_every_websocket_client_is_registered() -> None:
    defined = {
        (node.name, path.stem)
        for path in (ROOT / "tests/http/clients").glob("*.py")
        for node in ast.walk(ast.parse(_read(path)))
        if isinstance(node, ast.ClassDef)
        and node.name != "HttpClient"
        and any(getattr(child, "name", None) == "ws_connect" for child in node.body)
    }

    assert defined == {(name, module) for name, module, _ in WEBSOCKET_CLIENTS}


def test_ruff_bans_every_integration() -> None:
    integrations = _find_integrations()
    allowed = {"fastapi": {"fastapi", "asgi"}}

    assert _get_banned_integrations(PYPROJECT["tool"]["ruff"]) == integrations
    for name in integrations:
        config = tomllib.loads(_read(ROOT / f"strawberry/{name}/ruff.toml"))
        expected = integrations - allowed.get(name, {name})
        assert _get_banned_integrations(config) == expected


def test_ruff_bans_every_optional_dependency() -> None:
    import_names = {
        "protobuf": "google",
        "opentelemetry-api": "opentelemetry",
        "opentelemetry-sdk": "opentelemetry",
        "python-multipart": "python_multipart",
    }
    extras = {
        re.split(r"[^\w-]", dependency, maxsplit=1)[0].lower()
        for dependencies in PYPROJECT["project"]["optional-dependencies"].values()
        for dependency in dependencies
    }
    banned = PYPROJECT["tool"]["ruff"]["lint"]["flake8-tidy-imports"][
        "banned-module-level-imports"
    ]

    assert {import_names.get(name, name) for name in extras} - {*banned} == set()


def test_core_loads_without_the_optional_packages() -> None:
    lint = PYPROJECT["tool"]["ruff"]["lint"]
    blocked = lint["flake8-tidy-imports"]["banned-module-level-imports"]
    # `python -m strawberry` needs the CLI
    optional = {ROOT / "strawberry/__main__.py"} | {
        path
        for pattern, codes in lint["per-file-ignores"].items()
        if "TID253" in codes and not pattern.startswith("!")
        for path in ROOT.glob(pattern.replace("/*", "/**/*.py"))
    }
    modules = [
        ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
        for path in sorted({*(ROOT / "strawberry").rglob("*.py")} - optional)
    ]
    code = f"""
import importlib
import sys

sys.modules.update(dict.fromkeys({blocked}))
for module in {modules}:
    importlib.import_module(module)
"""

    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        timeout=60,
    )

    assert "strawberry.schema" in modules
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("index", "pages"),
    [("README.md", "**/*.md"), ("breaking-changes.md", "breaking-changes/*.md")],
)
def test_every_documentation_page_is_linked_from_its_index(
    index: str, pages: str
) -> None:
    listed_elsewhere = {"breaking-changes", "errors", "extensions"}
    unlisted = {
        "README.md",
        "_test.md",
        "errors.md",
        "extensions.md",
        "integrations/index.md",
    }
    links = set(re.findall(r"\]\(\./([^)]+\.md)\)", _read(DOCS / index)))

    missing = {
        path.relative_to(DOCS).as_posix()
        for path in DOCS.glob(pages)
        if index != "README.md"
        or path.relative_to(DOCS).parts[0] not in listed_elsewhere
    } - links

    assert missing - unlisted == set()


def test_every_ast_grep_rule_has_a_test() -> None:
    rules, tests = (
        re.findall(
            r"^id: (.+)$",
            "\n".join(map(_read, (ROOT / ".ast-grep" / folder).glob("*.yml"))),
            re.MULTILINE,
        )
        for folder in ("rules", "tests")
    )

    assert rules
    assert sorted(rules) == sorted(tests)


def test_every_path_of_an_ast_grep_rule_exists() -> None:
    paths = {
        path
        for rule in (ROOT / ".ast-grep/rules").glob("*.yml")
        for path in re.findall(r'^  - "(.+)"$', _read(rule), re.MULTILINE)
    }

    assert paths
    assert [path for path in paths if not any(ROOT.glob(path))] == []
