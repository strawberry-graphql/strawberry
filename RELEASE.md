---
release type: patch
---

This release fixes `GlobalID.resolve_node_sync` and `GlobalID.resolve_type` in Relay.

`GlobalID.resolve_node_sync` now enforces `ensure_type` even when a node resolver
returns `None` (matching the async `GlobalID.resolve_node` behavior), and
`GlobalID.resolve_type` now invokes `resolve_type()` when a type definition has a
`LazyType` origin instead of passing the bound method to `issubclass()`.
