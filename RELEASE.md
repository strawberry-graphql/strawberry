---
release type: patch
---

This release fixes the query codegen `PrintOperationPlugin` for `null`, float
and string literal arguments.

`null` and float values no longer raise `ValueError: not supported`, and string
values are now escaped, so quotes, backslashes and newlines in a string argument
no longer produce an invalid `query.graphql`.
