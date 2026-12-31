---
release type: minor
---

This release adds support for custom DataLoader caches that store resolved values.

`AbstractValueCache` can be used for persistent caches such as Redis, which
cannot store pending `Future` objects. Pending loads are still deduplicated in
memory while resolved values are written to the cache.
