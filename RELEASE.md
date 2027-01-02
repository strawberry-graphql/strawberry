---
release type: patch
---

This release fixes handling of malformed WebSocket messages across the supported
integrations.

The `graphql-transport-ws` protocol closes malformed messages with code `4400`
and stops processing further frames. The legacy `graphql-ws` protocol ignores
malformed operation messages without disrupting active operations or preventing
later valid messages. Operation IDs, payloads, queries, variables and operation
names are checked before changing operation state. Transport ping and pong
payloads are also validated. The handlers accept valid optional `null` fields.

JSON decoding errors from integer digit limits or excessive nesting now follow
each protocol's invalid-JSON behavior instead of escaping as server errors.
