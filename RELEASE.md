---
release type: patch
---

This release fixes validation of explicit `null` values on `strawberry.Maybe` input fields when using `auto_camel_case=False`, a custom `NameConverter`, or specialized generic input subclasses.

Explicit `null` literals on non-nullable `Maybe[T]` input fields are now rejected during GraphQL validation (with the GraphQL field name and source location, before any sibling mutations execute) instead of failing later during execution, and `snake_case` and `camelCase` input fields with distinct nullability are no longer conflated. Valid `null` values on specialized nullable generic input subclasses (such as `GenericBox[str | None]`) are also now accepted instead of being wrongly rejected.
