---
release type: patch
---

This release fixes subscriptions sent over plain HTTP returning an internal
`Cannot return null for non-nullable field ...` error instead of a clear
rejection.

HTTP integrations now return a `400` response with the existing
`subscriptions are not allowed when using GET`/`POST` message when a
subscription is requested without a streaming transport. Subscriptions continue
to work over WebSocket, SSE and multipart protocols.
