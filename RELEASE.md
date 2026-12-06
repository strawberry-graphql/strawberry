---
release type: patch
---

This release fixes `ListConnection` iterating async sources when neither `edges` nor `pageInfo` is selected.

When resolving an `AsyncIterable` or `AsyncIterator` in an async context, `ListConnection.resolve_connection` now checks whether `edges` or `pageInfo` were selected before slicing or iterating the source, matching the synchronous path.
