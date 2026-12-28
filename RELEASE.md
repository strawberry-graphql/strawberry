---
release type: patch
---

This release fixes an issue where `DataLoader` loads remain pending when the batch loading function is
cancelled. Pending loads now receive `asyncio.CancelledError`, and subsequent
loads of the same keys can retry.
