---
release type: patch
---

This release fixes `DataLoader.prime()` and `DataLoader.prime_many()` when matching pending batch loads with a custom `cache_key_fn`.

Previously, the pending-batch loop checked `task.key in data` directly, bypassing `DefaultCache.cache_key_fn`. That caused pending loads to miss primed values when two keys mapped to the same cache key (and diverge from the cache when `force=True`), and raised `TypeError` for unhashable pending keys. Pending tasks are now matched by cache key, with duplicate cache keys in `data` following the same `force` precedence as the cache.
