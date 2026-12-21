---
paths:
  - "docs/**"
  - "RELEASE.md"
  - "CONTRIBUTING.md"
---

# Docs and releases

## Docs

- Update the docs in the PR that changes the behavior.
- Python examples must run: include the imports and define every type used.
- Start a page about an extension or an error from the `_template.md` in
  `docs/extensions/` or `docs/errors/`.
- Link a new page from `docs/README.md`. Breaking-change pages go in
  `docs/breaking-changes.md` instead, and error and extension pages need no link.

## `RELEASE.md`

- Add it when the PR changes `strawberry/**`, or what `pyproject.toml` gives to
  users. Merging it publishes to PyPI, so leave it out of PRs that only touch
  tests, docs, CI or development dependencies (#4869, #2705). The release check
  fails for that last case, but it isn't required to merge.
- Choose the type by what changes for users. `patch` fixes a bug. `minor` adds a
  feature or changes behavior, even when the change is small (#4423). Breaking
  changes are `minor` too: Strawberry is pre-1.0, so never use `major`.
- Start with `This release adds ...` or `This release fixes ...`, and lead with
  what users can see. Leave internals out (#4321).
- Add an example for a new feature.
- Never edit the version or `CHANGELOG.md` by hand.

Example:

```markdown
---
release type: patch
---

This release fixes schema printing for nullable input defaults.

Strawberry now preserves explicit `None` values in printed nested input
defaults.
```
