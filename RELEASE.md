---
release type: patch
---

This release fixes `OneOfInputValidationRule` crashing on fragments and undefined variables.

`OneOfInputValidationRule` now checks `@oneOf` variable nullability per operation across all recursively referenced fragments after visiting the document, preventing `AttributeError` when fragments are declared before operations, `KeyError` on undefined variables, and stale variable lookups in multi-operation documents.
