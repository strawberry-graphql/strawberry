---
release type: patch
---

This release fixes sharing a `PermissionExtension` with `fail_silently=True` across list and scalar fields.

Previously, applying a single `PermissionExtension(..., fail_silently=True)` instance to both an optional list field and an optional scalar field mutated `return_empty_list` on the shared instance, causing denied scalar fields to return `[]` and fail with a GraphQL error. Strawberry now resolves the fallback value from `info.return_type` when available while keeping `return_empty_list` as a fallback when `info` is omitted.
