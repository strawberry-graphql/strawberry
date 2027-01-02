Release type: patch

Validate incoming WebSocket message structure before dispatch in `graphql-transport-ws` and `graphql-ws` so malformed JSON values, non-dict payloads, unhashable IDs, and missing fields do not raise unhandled `TypeError` or `KeyError` exceptions.
