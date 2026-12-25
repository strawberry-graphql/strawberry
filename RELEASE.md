---
release type: patch
---

This release fixes `strawberry.experimental.pydantic` types losing the methods
and properties defined on them.

The `type`, `input` and `interface` decorators rebuild the decorated class, and
only kept `from_pydantic`, `to_pydantic`, `resolve_reference` and the fields. A
static method, class method, regular method, property or cached property defined
on the class was gone afterwards, so calling it raised an `AttributeError`. They
are now kept, and a zero-argument `super()` inside them refers to the rebuilt
class. `__init__` still comes from `dataclasses`, so that it accepts the model
fields, and so do the other generated methods of a class that already was a
dataclass.
