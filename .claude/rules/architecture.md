---
paths:
  - "strawberry/**"
---

# Architecture

## Layers

ast-grep enforces the imports below. "At module level" means anything that runs
when the module loads. An import inside a function or under `TYPE_CHECKING` is
fine.

- Core never imports a web framework integration.
- Integrations never import each other. They share code through
  `strawberry.http` and `strawberry.subscriptions`. The one exception is
  `strawberry.fastapi`, which builds on `strawberry.asgi`.
- `strawberry.types` and `strawberry.annotation` don't import `schema`, `http`,
  `extensions`, `relay`, `federation` or `pydantic` at module level.
- At module level, `strawberry.utils` imports no other Strawberry package, and
  `strawberry.exceptions` only imports `strawberry.utils`.
- Core imports optional packages (`pydantic`, `rich`, `libcst`, web frameworks)
  lazily. `import strawberry` must work with only the base dependencies. Modules
  that only exist for an optional package, such as
  `strawberry/extensions/pyinstrument.py`, may import it at the top. The rule's
  `ignores` lists them.
- Import inside a function only to break a cycle, to defer an optional package, or
  to respect the layers above (#4196).

## Design

- Keep the base dependencies to a minimum. A new integration dependency is an
  extra (#2942).
- Keep the sync and async paths equivalent. A change to `execute` usually needs
  the same change in `execute_sync`, and one to `AsyncBaseHTTPView` in
  `SyncBaseHTTPView`. Subscriptions are async only.
- Raise on a misconfiguration instead of ignoring it (#4664, #4797, #4837). Use a
  `StrawberryException` subclass, with a page in `docs/errors/`, when the error
  points at the user's schema code.
- Reuse the existing helpers: `get_object_definition` and
  `has_object_definition` instead of reading `__strawberry_definition__` through
  `hasattr` (#3525), and `is UNSET` to check for `UNSET`.
- Never suppress `BaseException`, also not with a bare `except:` (#4319). When
  awaiting a task you cancelled, suppress `Exception` and
  `asyncio.CancelledError`.
- Report a graphql-core bug upstream instead of working around it here (#4683).
- Show that a performance change helps (#3724), for example with a benchmark from
  `tests/benchmarks/`.
- Don't rely on private members of other libraries (#3955).
