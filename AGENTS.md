# AGENTS.md

Strawberry is a Python library for building GraphQL APIs from type annotations.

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
- **ast-grep rules:** `uv run pre-commit run ast-grep --all-files`
- **Docs and test coverage checks:** `uv run pytest tests/test_repo_contracts.py`
- **Run all pre-commit hooks:** `uv run pre-commit run --all-files`

Run focused tests while iterating, then run the relevant broader test suite.
The CI test matrix is defined in `noxfile.py`; list its sessions with
`uv run nox -t tests -l`.

## Structure

- `strawberry/` - Core library
  - `schema/` - Schema definition/execution
  - `types/` - GraphQL type definitions
  - `extensions/` - Built-in extensions
  - `http/`, `subscriptions/` - Code shared by the framework integrations
  - `django/`, `fastapi/`, `flask/`, etc. - Framework integrations. Support for
    Django models lives in the separate `strawberry-django` repository
- `tests/` - pytest suite with integration markers (`django`, `fastapi`,
  `pydantic`, etc.)
- `docs/` - Documentation published on the website

## Boundaries

- Never edit the version or `CHANGELOG.md` by hand. The release does it.
- Never use the `major` release type. Strawberry is pre-1.0.
- Never weaken a check to make it pass. Change the import bans in `pyproject.toml` and
  the `ruff.toml` files, or the rules in `.ast-grep/rules/`, only when a maintainer
  agreed to the exception.
- Ask before adding a base dependency, breaking the public API, or going against a
  decision in this file. A new integration dependency is an extra.
- Keep one concern per PR.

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
- Narrow with `assert x is not None` or a `TypeGuard` before reaching for `cast`,
  and use `cast` before `# type: ignore`.
- Compare `UNSET` and `MISSING` with `is`.
- Use `get_object_definition` and `has_object_definition` instead of reading
  `__strawberry_definition__`.

## Architecture

Ruff checks the imports of integrations and optional packages, and ast-grep the ones
between layers. An import inside a function or under `TYPE_CHECKING` doesn't run when
the module loads.

- Core never imports a framework integration, not even inside a function.
- Integrations share code through `strawberry.http` and `strawberry.subscriptions`,
  and never import each other.
- The only exceptions are `strawberry.fastapi` and `strawberry.cli`, which may import
  `strawberry.asgi`.
- When they load, `strawberry.types` and `strawberry.annotation` don't import
  `schema`, `http`, `extensions`, `relay`, `federation` or `pydantic`.
- When they load, `strawberry.utils` imports no other Strawberry package, and
  `strawberry.exceptions` only imports `strawberry.utils`.
- `import strawberry` works with only the base dependencies, so core imports
  optional packages inside the function that needs them.

Import inside a function only for these reasons or to break a cycle.

Sync and async execution stay equivalent. A change to `execute` usually needs the
same change in `execute_sync`, and one to `AsyncBaseHTTPView` in
`SyncBaseHTTPView`. Subscriptions are async only.

## Errors and Cancellation

- Raise on a misconfiguration instead of ignoring it. Use a `StrawberryException`
  subclass, with a page in `docs/errors/`, when the error points at the user's
  schema code.
- Never suppress `BaseException`, also not with a bare `except:` (#4319).
- To wait for a task you cancelled, use
  `asyncio.gather(task, return_exceptions=True)`. Suppressing `CancelledError`
  around `await task` also hides the cancellation of the caller (#4941).

## Public API

These apply to new code. Older code doesn't always follow them, and changing it is a
separate breaking change.

- Make boolean flags and optional parameters keyword-only.
- Accept `Sequence` rather than `list`, which is invariant.
- Extend behavior through a schema extension, a field extension or
  `StrawberryConfig` before adding a parameter to `strawberry.field`.
- Follow the GraphQL specification. Draft features are opt-in through the config.
- mypy, pyright and ty must all understand the public API. Cover typing changes in
  `tests/typecheckers/`.
- Deprecate before removing. Pass `DeprecationWarning` and a `stacklevel` that points
  at the user's code to `warnings.warn`.
- A breaking change is a `minor` release with a page in `docs/breaking-changes/`.

## Features

- Pass schema extensions as classes or factories, so each request gets a new
  instance. Passing an instance is deprecated (#4392).
- Field extensions are instances shared by every request. Don't keep state from a
  request on them.
- Relay connections take `first`, `last`, `before` and `after`. There is no `offset`
  (#4784).
- `strawberry.experimental.pydantic` and the `graphql-ws` protocol are legacy: fix
  bugs, don't add features.

## HTTP and Security

- Put behavior in `strawberry/http/` or `strawberry/subscriptions/`. An integration
  only adapts its framework's request, response and WebSocket.
- A new option has the same meaning and default in every integration that supports
  it, and is documented in each page of `docs/integrations/`.
- Fix a bug in one WebSocket protocol in the other when it has the same bug.
- Everything a client sends is untrusted. Bound what it can grow, refuse input that
  doesn't parse, and keep risky features off by default.
  `.oss-scanner/threat_model.md` lists what counts as a vulnerability.

## Tests

- A test must fail without the change it covers.
- Test through the public API: build a `strawberry.Schema` and execute a query, or
  use the `http_client` fixtures, which run against every installed integration.
- For a new integration, register its client in `tests/http/clients/__init__.py`, and
  ban it in `pyproject.toml` and in the `ruff.toml` of the other integrations.
- Write functions, not classes, in the test file that owns the feature. Use
  `pytest.mark.parametrize` for cases that only differ in their input.
- Test an error in the user's schema with
  `@pytest.mark.raises_strawberry_exception`.
- Wait for an event with a timeout rather than sleeping a fixed time.

## Documentation

- Update the docs in the PR that changes the behavior.
- Python examples must run: include the imports and define every type used.
- Start a page about an extension or an error from the `_template.md` in its folder.
- Link a new page from `docs/README.md`, or from `docs/breaking-changes.md` for a
  breaking change. Error and extension pages need no link.

## Pull Requests

Fill in every section of `.github/pull_request_template.md` and keep its headings,
because a script checks them. `gh pr create --body` skips the template, so copy it into
the body yourself. Say what you ran and saw, not what you expect to happen. Leave the
checkbox for the person who submits the pull request: they confirm that they read the
diff.

## Release file (RELEASE.md)

Merging a `RELEASE.md` publishes to PyPI. Include it when the PR changes what users
of the package get: behavior in `strawberry/**`, or the dependencies, supported Python
versions and commands in `pyproject.toml`. Leave it out for tests, docs, CI, development
dependencies, and internal changes that don't need a release of their own. The
release check then fails if the PR touches `strawberry/**` or `pyproject.toml`, but it
isn't required to merge. Don't add the file only to make it pass.

- `patch` fixes a bug. `minor` adds a feature or changes behavior, including breaking
  changes.
- Start with `This release adds ...` or `This release fixes ...`, and lead with the
  user-visible behavior. Add an example for a new feature.

```markdown
---
release type: patch
---

This release fixes schema printing for nullable input defaults.

Strawberry now preserves explicit `None` values in printed nested input
defaults.
```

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
- Intentional behavior that was already documented, or is decided in this file
- Extra logging, monitoring or defensive code without a case that needs it
- Compatibility with Python versions below the `requires-python` floor
- Style that ruff already checks
- A missing test before searching for an existing one
