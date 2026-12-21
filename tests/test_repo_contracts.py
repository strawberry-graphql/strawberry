import ast
import importlib
import json
import re
from pathlib import Path

import pytest

from strawberry.exceptions import StrawberryException

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
RULES = sorted((ROOT / ".claude/rules").glob("*.md"))
AST_GREP_RULES = sorted((ROOT / ".ast-grep/rules").glob("*.yml"))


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


def _get_ast_grep_ids(folder: str) -> set[str]:
    return {
        rule_id
        for path in (ROOT / ".ast-grep" / folder).glob("*.yml")
        for rule_id in re.findall(r"^id: (.+)$", _read(path), re.MULTILINE)
    }


def _get_rule_paths(rule: Path) -> list[str]:
    return re.findall(r'^  - "(.+)"$', _read(rule).split("---")[1], re.MULTILINE)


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
    conftest = _read(ROOT / "tests/http/conftest.py")
    registered = set(re.findall(r'"(\w+)",\s+\[pytest', conftest))
    clients = "".join(
        _read(ROOT / f"tests/http/clients/{name}.py") for name in registered
    )
    tested = set(re.findall(r"from strawberry\.(\w+)", clients))

    assert _find_integrations() - tested == set()


def test_every_integration_is_covered_by_the_import_rules() -> None:
    matcher = _read(ROOT / ".ast-grep/utils/imports-integration.yml")
    core_rule = _read(ROOT / ".ast-grep/rules/core-does-not-import-integrations.yml")
    rule_ids = _get_ast_grep_ids("rules")

    missing = {
        name
        for name in _find_integrations()
        if not re.search(rf"\b{name}\b", matcher)
        or f'"strawberry/{name}/**"' not in core_rule
        or f"{name}-does-not-import-other-integrations" not in rule_ids
    }

    assert missing == set()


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


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.stem)
def test_every_rule_file_is_listed_in_agents_md(rule: Path) -> None:
    assert f"`{rule.relative_to(ROOT).as_posix()}`" in _read(ROOT / "AGENTS.md")


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.stem)
def test_every_rule_file_has_the_same_scope_in_greptile(rule: Path) -> None:
    files = json.loads(_read(ROOT / ".greptile/files.json"))["files"]
    scopes = {file["path"]: file.get("scope") for file in files}

    assert scopes[rule.relative_to(ROOT).as_posix()] == _get_rule_paths(rule)


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.stem)
def test_every_path_of_a_rule_file_matches_something(rule: Path) -> None:
    # RELEASE.md only exists while a release is pending
    paths = [path for path in _get_rule_paths(rule) if path != "RELEASE.md"]

    assert [path for path in paths if not any(ROOT.glob(path))] == []


def test_every_ast_grep_rule_has_a_test() -> None:
    assert _get_ast_grep_ids("rules") == _get_ast_grep_ids("tests")


@pytest.mark.parametrize("rule", AST_GREP_RULES, ids=lambda rule: rule.stem)
def test_every_path_of_an_ast_grep_rule_matches_something(rule: Path) -> None:
    paths = re.findall(r'^  - "(strawberry/.+)"$', _read(rule), re.MULTILINE)

    assert paths
    assert [path for path in paths if not any(ROOT.glob(path))] == []
