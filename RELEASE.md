---
release type: minor
---

This release adds `description`, `directives` and `extend` parameters to
`merge_types`, so the metadata of a merged type can be set explicitly:

```python
Query = merge_types(
    "Query",
    (ProductQueries, AccountQueries),
    description="Product queries",
    directives=[CacheControl(max_age=60)],
)
```

The metadata of the merged types is still dropped by default, as before.
