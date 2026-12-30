---
release type: patch
---

This release fixes operation tracking on `graphql-transport-ws` when a client
reuses a subscription ID or disconnects during cleanup.

Strawberry keeps replacement subscriptions active, counts operations toward
`max_subscriptions_per_connection` until they finish, and waits for cleanup on
disconnect.
