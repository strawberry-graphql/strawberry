---
release type: patch
---

This release fixes federation entity resolution when `resolve_reference` returns non-Strawberry objects.

Strawberry now falls back to the entity representation's `__typename` when `resolve_reference` returns plain Python objects (such as `SimpleNamespace`, `dict`, or ORM models), matching the automatic object resolution behavior of regular field resolvers.
