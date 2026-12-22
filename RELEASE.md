---
release type: patch
---

This release fixes three small inconsistencies:

- The default of a schema directive field is no longer dropped when the value's
  `__eq__` reports it as equal to `dataclasses.MISSING`.
- The legacy `graphql-ws` protocol no longer hides exceptions that don't inherit
  from `Exception`, other than `asyncio.CancelledError`, when an operation raises
  one while it's being cancelled. The exception now ends the connection, after its
  other operations are cancelled.
- Reading an attribute deprecated with `DeprecatedDescriptor`, such as
  `_django_type` in Strawberry Django, now emits a `DeprecationWarning` that
  points at your code, instead of a `UserWarning` pointing at Strawberry. Python
  hides these warnings by default outside of `__main__` and test runners. Run it
  with `-W default` to see them.
