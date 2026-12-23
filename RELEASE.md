---
release type: patch
---

This release fixes WebSocket origin validation edge cases in `normalize_origin`, `normalize_allowed_origins`, and `is_same_origin`.

Previously, `normalize_origin` and `is_same_origin` accepted origins or `Host` headers containing extra URL components (userinfo, path, query, or fragment) or embedded control characters, `normalize_allowed_origins` accepted password-only or empty userinfo (such as `https://:pass@example.com`) and empty query/fragment markers, and `is_same_origin` matched scheme-less origins (`//example.com`) and treated port `0` as the scheme's default port. Malformed origins and `Host` values are now rejected consistently and explicit port `0` is compared literally.
