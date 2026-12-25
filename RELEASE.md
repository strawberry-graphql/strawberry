---
release type: minor
---

This release adds support for passing instances of Strawberry object types as `query`, `mutation`, and `subscription` roots on `strawberry.Schema` and `strawberry.federation.Schema`.

When an instance is provided, the GraphQL schema is still built from its type while the instance is bound as the default `root_value` for that operation type across `execute`, `execute_sync`, `subscribe`, and `stream`. Passing an explicit `root_value` at execution time overrides the schema default, and passing root classes continues to behave unchanged.
