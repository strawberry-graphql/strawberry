---
release type: patch
---

This release fixes connections using the legacy `graphql-ws` protocol staying open
forever on Quart when a client stopped a subscription and disconnected right after.
