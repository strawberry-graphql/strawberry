# AGENTS.md

Strawberry GraphQL

- Docs: https://strawberry.rocks/docs
- Repo: https://github.com/strawberry-graphql/strawberry

## Setup

```shell
$ uv sync
$ uv run pre-commit install
```

The default uv dependency groups include both `dev` and `integrations`, so a
plain `uv sync` installs everything needed for local development.

## Commands

- **Test:** `uv run pytest`
- **Focused test:** `uv run pytest path/to/test.py -q`
- **Type check:** `uv run mypy --config-file mypy.ini`
- **Lint:** `uv run ruff check .`
- **Format:** `uv run ruff format .`
- **Check formatting:** `uv run ruff format --check .`
- **Architecture rules:** `uv run pre-commit run ast-grep --all-files`
- **Run all pre-commit hooks:** `uv run pre-commit run --all-files`

Run focused tests while iterating, then run the relevant broader test suite.
The CI test matrix is defined in `noxfile.py`; list its sessions with
`uv run nox -t tests -l`.

## Rules

Read the matching file before changing or reviewing code in its area. The
`paths` at the top of each file list what it covers.

| File | Covers |
| --- | --- |
| `.claude/rules/architecture.md` | Layers, optional packages, error handling and execution paths |
| `.claude/rules/public-api.md` | Signatures, naming, typing, deprecations and breaking changes |
| `.claude/rules/http.md` | HTTP views, WebSocket protocols and framework integrations |
| `.claude/rules/features.md` | Decisions about extensions, permissions, relay, federation and pydantic |
| `.claude/rules/tests.md` | How tests are written and where they go |
| `.claude/rules/docs-and-releases.md` | Documentation pages, release notes and release types |

The rules that can be checked automatically live in `.ast-grep/rules/`, each with
a test in `.ast-grep/tests/`, and run in pre-commit. Fix the code when one fails.
Change `ignores` in a rule only when a maintainer agreed to the exception.

## Engineering Principles

- Write code as if we will maintain it for years. Prefer clear, cohesive
  implementations over the quickest local patch, solve root causes, and leave
  the surrounding code easier to understand.
- Think about features end to end before changing them. As relevant, trace the
  public API through schema construction and execution, sync and async paths,
  typing, framework integrations, error behavior, backwards compatibility, and
  performance.
- A feature is complete when its implementation, tests, documentation, error
  messages, and release note tell the same coherent story. Cover important edge
  cases and the user-visible behavior, not only the happy-path implementation.
- Before finishing, review the diff from both a user's and a maintainer's
  perspective: does it fit Strawberry's existing design, is its behavior
  unsurprising, and would we be happy to support it long term?

## Code Style

- Ruff for linting/formatting (line length 88, Python 3.11 target)
- Keep production code fully typed. The repository's mypy configuration is not
  globally strict, so follow the surrounding code and avoid introducing new
  untyped definitions.
- Decorator-based schema: `@strawberry.type`, `@strawberry.field`,
  `@strawberry.mutation`

## Structure

- `strawberry/` - Core library
  - `schema/` - Schema definition/execution
  - `types/` - GraphQL type definitions
  - `extensions/` - Built-in extensions
  - `django/`, `fastapi/`, `flask/`, etc. - Framework integrations. Support for
    Django models lives in the separate `strawberry-django` repository
- `tests/` - pytest suite with integration markers (`django`, `fastapi`,
  `pydantic`, etc.)

## PR Requirements

- Keep one concern per PR
- Include a `RELEASE.md` file when the PR changes `strawberry/**` or the
  dependencies users install, as described in `.claude/rules/docs-and-releases.md`
- Add tests for behavior changes and keep affected code covered
- Update documentation when user-facing behavior changes

## Code Review Rules

Report a problem only when the PR introduces it or makes it worse, and say which
input or state triggers it.

Look for:

- State shared between requests, connections or schemas
- Permissions or field options lost through inheritance, overrides or generics
- Options or invalid input ignored silently instead of raising
- A fix applied to only one of the sync and async paths, WebSocket protocols or
  integrations
- Tests that still pass when the change is reverted
- Documentation examples that don't run, and release notes that claim more than
  the change does

Don't report:

- Behavior that existed before the PR
- Intentional behavior that was already documented, or is decided in
  `.claude/rules/`
- Extra logging, monitoring or defensive code without a case that needs it
- Compatibility with Python versions below the `requires-python` floor
- Style that ruff already checks
- A missing test before searching for an existing one
