---
release type: patch
---

This release fixes `DataLoader.prime()` and `DataLoader.prime_many()` when a key has a cancelled future.

Previously, priming a key with a cancelled pending future raised `asyncio.InvalidStateError` when setting the result on the batch task, and priming with `force=False` treated a cancelled cached future as a cache hit instead of replacing it. `prime_many()` now replaces cancelled cache entries (matching `DataLoader.load()`) and skips setting results on already-done batch futures while removing them from the pending batch.
