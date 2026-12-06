---
release type: patch
---

This release fixes `ListConnection` edge skipping for async sources and custom field naming.

When resolving an `AsyncIterable` or `AsyncIterator` in an async context, `ListConnection.resolve_connection` now checks whether `edges` or `page_info` were selected before slicing or iterating the source, matching the synchronous path.

`should_resolve_list_connection_edges` also now resolves field names through the schema's `NameConverter` instead of hardcoding `edges` and `pageInfo`, so queries with `auto_camel_case=False` or custom `NameConverter` / field names still resolve `page_info` accurately.
