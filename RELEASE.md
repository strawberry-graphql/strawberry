---
release type: patch
---

This release fixes `ListConnection` pagination when `after` is at or past `before`.

Previously, passing equal cursors (`after == before`) produced `expected = -1` in `SliceMetadata`, causing `ListConnection` to report `hasNextPage: true` on an empty result (even for an empty source). Passing `after > before` produced an inverted slice (`start > overfetch`), causing sync iterators to consume `start` items before returning nothing. `SliceMetadata.from_arguments` now returns an empty `0:0` slice without overfetching when `after` is at or past `before`.
