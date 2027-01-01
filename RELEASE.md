---
release type: patch
---

This release fixes WebSocket origin comparisons accepting malformed origins and
`Host` headers, and treating explicit port `0` as a default port.

The built-in same-host and allowlist origin comparisons now reject missing
schemes, credentials, paths, query strings, fragments and embedded ASCII control
characters, including empty query or fragment markers. Invalid `allowed_origins`
entries raise `ValueError` when the view is created. A trailing `/` is still
accepted in configuration, and surrounding ASCII spaces are still ignored.
