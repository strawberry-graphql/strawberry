---
paths:
  - "strawberry/**"
---

# Public API

These apply to new and changed code. Older code doesn't always follow them, and
changing it is a separate breaking change.

- Make boolean flags and optional parameters keyword-only (#3670, #3554).
- Accept `Sequence` rather than `list`, which is invariant (#3818, #4196).
- Match the names and behavior of the closest existing API.
- Extend behavior through a schema extension, a field extension or
  `StrawberryConfig` before adding a parameter to `strawberry.field`.
- Follow the GraphQL specification. Draft features are opt-in through the
  config.

## Typing

- mypy, pyright and ty all have to understand the public API. Cover typing
  changes in `tests/typecheckers/`.
- Narrow with `assert x is not None` or a `TypeGuard` before reaching for `cast`,
  and use `cast` before `# type: ignore`.

## Deprecations and breaking changes

- Deprecate before removing, and keep one deprecation or removal per PR (#4189).
- Pass `DeprecationWarning` and a `stacklevel` that points at the user's code to
  `warnings.warn`.
- Strawberry is pre-1.0: a breaking change is a `minor` release with a page in
  `docs/breaking-changes/`, linked from `docs/breaking-changes.md`.
