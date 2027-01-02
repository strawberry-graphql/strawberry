---
release type: patch
---

This release caches dynamically created `ValidationRule` subclasses in `QueryDepthLimiter` and `MaxAliasesLimiter` using `@lru_cache(maxsize=128)` so `ValidationCache` hits across per-request extension instances.

Previously, calling `create_validator` on every request returned a fresh validator class object whose unique identity caused `ValidationCache` to miss on every request. Identical configurations now return the same validator class, with a fallback to uncached creation when `QueryDepthLimiter` receives unhashable callables.
