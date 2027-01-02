---
release type: patch
---

This release fixes executing `@stream` queries on schemas that also define custom operation directives.

`DirectivesExtension` now skips built-in incremental delivery directives when
`enable_experimental_incremental_execution` is enabled instead of failing with
`Directive stream not found`.
