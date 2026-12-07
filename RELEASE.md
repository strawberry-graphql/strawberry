---
release type: patch
---

This release fixes `strawberry.experimental.pydantic` types losing the methods
and properties defined on them.

The decorators rebuild the decorated class, and only kept `from_pydantic`,
`to_pydantic`, `resolve_reference` and the fields. A static method, class
method, regular method or property defined on the class was gone afterwards, so
calling it raised an `AttributeError`. They are now kept.
