---
release type: patch
---

This release fixes `MultipartSubscriptionTransport.accepts()` and `accepts_content_type()` when handling multi-value `Accept` headers or custom boundaries.

Previously, `MultipartSubscriptionTransport.accepts()` passed the full `Accept` header directly to `parse_content_type()` without splitting comma-separated media ranges, rejecting valid headers where `multipart/mixed` was not listed first or where `boundary` appeared last before another media type. `accepts_content_type()` also compared the `boundary` parameter against `MULTIPART_SUBSCRIPTION_BOUNDARY` instead of `self.separator`.
