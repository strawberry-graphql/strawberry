---
release type: patch
---

This release fixes a hang in `DataLoader` when the batch loading function is
cancelled. Pending loads now receive `asyncio.CancelledError`, and subsequent
loads of the same keys can retry.
