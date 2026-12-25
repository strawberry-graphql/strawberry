---
release type: patch
---

This release fixes `strawberry.asdict()` failing on non-deepcopyable field values such as `Upload` file handles.

Strawberry now converts objects and nested containers directly without calling `copy.deepcopy()` on leaf values, while preserving `UNSET` exclusion, absent `Maybe[T]` handling, and `Some(value)` unwrapping.
