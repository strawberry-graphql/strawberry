---
release type: minor
---

This release adds validation that raises `DuplicatedFieldError` when a type defines a field more than once or when two fields map to the same GraphQL field name.

Previously, pairing a field annotation with a `@strawberry.field` resolver of the same name silently let the annotation override the resolver return type, and two fields mapping to the same GraphQL name silently dropped the earlier field. Strawberry now raises `DuplicatedFieldError` in both cases, covering explicit `strawberry.field(name=...)` collisions and name conversion collisions such as `auto_camel_case` across object, interface, and input types while preserving subclass overrides.
