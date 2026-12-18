---
release type: minor
---

This release adds optional `description`, `directives`, and `extend` keyword
arguments to `strawberry.tools.merge_types`.

Because `merge_types` does not implicitly inherit type-level metadata from the
source types, callers can now pass `description`, `directives`, and `extend`
explicitly to configure the merged GraphQL object type, matching `create_type`
and `@strawberry.type`.
