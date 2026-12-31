import ast
import importlib
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from strawberry.exceptions import StrawberryException
from tests.http.clients import HTTP_CLIENTS, WEBSOCKET_CLIENTS

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"

INTEGRATIONS = {
    "aiohttp",
    "asgi",
    "chalice",
    "channels",
    "django",
    "fastapi",
    "flask",
    "litestar",
    "quart",
    "sanic",
}
ALLOWED_INTEGRATIONS = {
    **{name: {name} for name in INTEGRATIONS},
    "fastapi": {"fastapi", "asgi"},
    "cli": {"asgi"},
}

# The Strawberry packages that these may import when they load
ALLOWED_LAYERS = {
    "utils": {"utils"},
    "exceptions": {"exceptions", "utils"},
}
# The Strawberry packages that these must not import when they load
HIGHER_LAYERS = {"schema", "http", "extensions", "relay", "federation", "pydantic"}
FORBIDDEN_LAYERS = {"types": HIGHER_LAYERS, "annotation": HIGHER_LAYERS}

# The import names of every package that isn't a base dependency
OPTIONAL_PACKAGES = {
    "aiohttp": {"aiohttp"},
    "asgiref": {"asgiref"},
    "chalice": {"chalice"},
    "channels": {"channels"},
    "ddtrace": {"ddtrace"},
    "django": {"django"},
    "fastapi": {"fastapi"},
    "flask": {"flask"},
    "libcst": {"libcst"},
    "litestar": {"litestar"},
    "mypy": {"mypy"},
    "opentelemetry-api": {"opentelemetry"},
    "opentelemetry-sdk": {"opentelemetry"},
    "protobuf": {"google"},
    "pydantic": {"pydantic"},
    "pygments": {"pygments"},
    "pyinstrument": {"pyinstrument"},
    "python-multipart": {"python_multipart", "multipart"},
    "quart": {"quart"},
    "rich": {"rich"},
    "sanic": {"sanic"},
    "starlette": {"starlette"},
    "typer": {"typer"},
    "uvicorn": {"uvicorn"},
    "websockets": {"websockets"},
}
# Modules that only load when their optional package is installed
OPTIONAL_MODULES = (
    *(f"strawberry/{name}" for name in sorted(INTEGRATIONS)),
    "strawberry/__main__.py",
    "strawberry/cli",
    "strawberry/codegen",
    "strawberry/codemods",
    "strawberry/exceptions/syntax.py",
    "strawberry/experimental/pydantic",
    "strawberry/ext",
    "strawberry/extensions/pyinstrument.py",
    "strawberry/extensions/tracing/datadog.py",
    "strawberry/extensions/tracing/opentelemetry.py",
    "strawberry/pydantic",
    "strawberry/schema_codegen",
)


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


def _find_imports(
    node: ast.AST, package: list[str], is_lazy: bool = False
) -> Iterator[tuple[str, bool]]:
    """Yield the absolute name of each import, and whether it runs lazily."""
    if isinstance(node, ast.Import):
        yield from ((alias.name, is_lazy) for alias in node.names)
    elif isinstance(node, ast.ImportFrom):
        parents = package[: len(package) - node.level + 1] if node.level else []
        module = [*parents, *([node.module] if node.module else [])]
        yield from ((".".join([*module, alias.name]), is_lazy) for alias in node.names)

    for field, value in ast.iter_fields(node):
        is_type_checking = (
            isinstance(node, ast.If)
            and field == "body"
            and re.fullmatch(r"(\w+\.)?TYPE_CHECKING", ast.unparse(node.test))
            is not None
        )
        is_function = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, ast.AST):
                yield from _find_imports(
                    child, package, is_lazy or is_function or is_type_checking
                )


def _is_optional_module(path: str) -> bool:
    return any(Path(path).is_relative_to(module) for module in OPTIONAL_MODULES)


def _find_forbidden_imports(path: str, source: str) -> list[str]:
    area = Path(path).parts[1].removesuffix(".py")
    is_optional = _is_optional_module(path)
    optional_names = set().union(*OPTIONAL_PACKAGES.values())
    # `from strawberry import Schema` loads `strawberry.schema`
    exports = {
        f"strawberry.{name.rpartition('.')[2]}": name
        for name, _ in _find_imports(
            ast.parse(_read(ROOT / "strawberry/__init__.py")), ["strawberry"]
        )
    }
    forbidden = []

    for name, is_lazy in _find_imports(ast.parse(source), [*Path(path).parts[:-1]]):
        root, _, rest = exports.get(name, name).partition(".")
        target = rest.partition(".")[0]

        if root == "strawberry" and target:
            is_forbidden = target in INTEGRATIONS - ALLOWED_INTEGRATIONS.get(
                area, set()
            ) or (
                not is_lazy
                and (
                    target in FORBIDDEN_LAYERS.get(area, set())
                    or target not in ALLOWED_LAYERS.get(area, {target})
                )
            )
        else:
            is_forbidden = not is_lazy and not is_optional and root in optional_names

        if is_forbidden:
            forbidden.append(name)

    return forbidden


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
    tested = {
        name.split(".")[1]
        for _, module, _ in HTTP_CLIENTS
        for name, _ in _find_imports(
            ast.parse(_read(ROOT / f"tests/http/clients/{module}.py")),
            ["tests", "http", "clients"],
        )
        if name.startswith("strawberry.")
    }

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


def test_every_integration_is_covered_by_the_import_rules() -> None:
    assert _find_integrations() == INTEGRATIONS


def test_every_optional_dependency_is_covered_by_the_import_rules() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))["project"]
    extras = {
        re.split(r"[^\w-]", dependency, maxsplit=1)[0].lower()
        for dependencies in project["optional-dependencies"].values()
        for dependency in dependencies
    }

    assert extras - OPTIONAL_PACKAGES.keys() == set()


def test_every_optional_module_exists() -> None:
    assert [path for path in OPTIONAL_MODULES if not (ROOT / path).exists()] == []


def test_core_loads_without_the_optional_packages() -> None:
    modules = [
        ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
        for path in sorted((ROOT / "strawberry").rglob("*.py"))
        if not _is_optional_module(path.relative_to(ROOT).as_posix())
    ]
    blocked = sorted(set().union(*OPTIONAL_PACKAGES.values()))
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

    assert "strawberry" in modules
    assert result.returncode == 0, result.stderr


def test_modules_only_import_what_their_layer_allows() -> None:
    forbidden = {
        path.relative_to(ROOT).as_posix(): imports
        for path in (ROOT / "strawberry").rglob("*.py")
        if (
            imports := _find_forbidden_imports(
                path.relative_to(ROOT).as_posix(), _read(path)
            )
        )
    }

    assert forbidden == {}


@pytest.mark.parametrize(
    ("path", "source", "forbidden"),
    [
        ("http/base.py", "from strawberry import relay, flask as f", ["flask"]),
        ("http/base.py", "from .. import flask", ["flask"]),
        ("http/base.py", "def f():\n    import strawberry.flask", ["flask"]),
        ("schema/base.py", "from .flask import a", []),
        ("config.py", "from .django import a", ["django.a"]),
        ("fastapi/router.py", "from strawberry import asgi, relay", []),
        ("fastapi/router.py", "from strawberry import asgi, django", ["django"]),
        ("flask/views.py", "import strawberry.flask, strawberry.quart", ["quart"]),
        ("cli/app.py", "from strawberry.asgi import GraphQL", []),
        ("types/base.py", "from ..schema import Schema", ["schema.Schema"]),
        ("types/base.py", "from .schema import Schema", []),
        ("types/base.py", "from strawberry import Schema", ["Schema"]),
        ("types/base.py", "from strawberry import field", []),
        ("types/base.py", "def f():\n    from strawberry import schema", []),
        ("types/base.py", "if TYPE_CHECKING:\n    from strawberry import schema", []),
        ("types/base.py", "if t.TYPE_CHECKING:\n    from strawberry import schema", []),
        (
            "types/base.py",
            "if TYPE_CHECKING:\n    pass\nelse:\n    from strawberry import schema",
            ["schema"],
        ),
        ("annotation.py", "class A:\n    from strawberry import relay", ["relay"]),
        ("utils/aio.py", "from strawberry import utils, types", ["types"]),
        ("exceptions/base.py", "import strawberry.utils, strawberry.types", ["types"]),
    ],
)
def test_forbidden_strawberry_imports_are_found(
    path: str, source: str, forbidden: list[str]
) -> None:
    assert _find_forbidden_imports(f"strawberry/{path}", source) == [
        f"strawberry.{name}" for name in forbidden
    ]


@pytest.mark.parametrize(
    ("path", "source", "forbidden"),
    [
        ("http/base.py", "import python_multipart", ["python_multipart"]),
        (
            "http/base.py",
            "from multipart import MultipartParser",
            ["multipart.MultipartParser"],
        ),
        (
            "schema/base.py",
            "try:\n    import pydantic as p\nexcept ImportError:\n    pass",
            ["pydantic"],
        ),
        ("schema/base.py", "async def f():\n    import pydantic", []),
        ("schema/base.py", "import graphql", []),
        ("extensions/pyinstrument.py", "import pyinstrument", []),
    ],
)
def test_optional_packages_imported_at_module_level_are_found(
    path: str, source: str, forbidden: list[str]
) -> None:
    assert _find_forbidden_imports(f"strawberry/{path}", source) == forbidden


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
        {path.name for path in (ROOT / ".ast-grep" / folder).glob("*.yml")}
        for folder in ("rules", "tests")
    )

    assert rules
    assert rules == tests
