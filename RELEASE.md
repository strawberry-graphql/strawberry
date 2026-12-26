---
release type: minor
---

This release adds `enum_graphql_name_from` to `StrawberryConfig`, to name the
values of all the enums in a schema after the values of the Python enums, instead
of adding `graphql_name_from="value"` to each one:

```python
@strawberry.enum
class IceCreamFlavour(Enum):
    VANILLA = "vanilla"


schema = strawberry.Schema(
    query=Query, config=StrawberryConfig(enum_graphql_name_from="value")
)
```

```graphql
enum IceCreamFlavour {
  vanilla
}
```

Enums that set `graphql_name_from`, which `strawberry.federation.enum` now accepts
too, and values with a custom name keep their names.

Query codegen now applies `NameConverter.from_enum_value` to the names of the enum
values too.
