---
release type: patch
---

This release fixes operation directives on `QUERY`, `MUTATION`, and `SUBSCRIPTION` operations not being executed.

Operation directives without a `value` parameter now execute before field resolution with an operation-level `Info` object (including `info.context` and coerced variables), while operation directives with a `value` parameter execute after resolution to transform `result.data`.
