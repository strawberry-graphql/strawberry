---
release type: patch
---

This release fixes federated queries returning no data when multiple `_entities`
fields use the same variable.

Apollo Router sends queries like this one when the entities it fetches get
different values for an argument that uses `@fromContext`:

```graphql
query (
  $representations: [_Any!]!
  $currency_0: String
  $currency_1: String
) {
  _0: _entities(representations: $representations) {
    ... on Product {
      price(currency: $currency_0)
    }
  }
  _1: _entities(representations: $representations) {
    ... on Product {
      price(currency: $currency_1)
    }
  }
}
```

Resolving an entity removed `__typename` from its representation in the variables
of the request, so only the first field could be resolved and the others failed
with a `'__typename'` error.

The variables are now left unchanged, so extensions reading
`execution_context.variables` after an operation also get the representations as
they were sent. Previously these had no `__typename`, and included the `Info`
object when `resolve_reference` uses it, so they couldn't be logged as JSON.
