---
release type: minor
social_messages:
  x: >-
    {project_name} {version} is out! Schema options can now be passed directly
    to `strawberry.Schema(...)`, with no `StrawberryConfig` wrapper. 🍓
    https://strawberry.rocks/release/{version}
  linkedin: >-
    {project_name} {version} is out. Schema options such as `auto_camel_case`
    and `relay_max_results` can now be passed directly to
    `strawberry.Schema(...)` instead of being wrapped in `StrawberryConfig`, and
    a codemod is included to migrate existing code.
---

This release adds schema options directly on `strawberry.Schema`, so they no
longer have to be wrapped in `StrawberryConfig`:

```python
schema = strawberry.Schema(Query, auto_camel_case=False, relay_max_results=50)
```

The options are `auto_camel_case`, `name_converter`, `default_resolver`,
`relay_max_results`, `relay_use_legacy_global_id`, `disable_field_suggestions`,
`info_class`, `enable_experimental_incremental_execution`, `scalar_map`,
`max_batch_operations` and `sort_schema`. They work the same way on
`strawberry.federation.Schema`.

`batching_config={"max_operations": 10}` is now `max_batch_operations=10`.

Passing `config=StrawberryConfig(...)` keeps working but emits a
`DeprecationWarning`, and will be removed in Strawberry 1.0. Passing `config`
together with direct options raises `TypeError`.

A codemod migrates existing code:

```shell
strawberry upgrade schema-config .
```

Run your formatter afterwards, since dropping the `StrawberryConfig(...)`
wrapper can leave a call that fits on a single line.
