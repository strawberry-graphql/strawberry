---
release type: patch
---

This release makes `strawberry schema-codegen` keep enum descriptions and
`@deprecated` directives, which were silently dropped from the generated code.

For example, this schema:

```graphql
"A colour"
enum Colour {
  "Like a rose"
  RED
  BLUE @deprecated(reason: "Use RED")
}

type Query {
  colour: Colour @deprecated(reason: "Use colours")
}
```

now generates:

```python
@strawberry.enum(description="A colour")
class Colour(Enum):
    RED = strawberry.enum_value("RED", description="Like a rose")
    BLUE = strawberry.enum_value("BLUE", deprecation_reason="Use RED")


@strawberry.type
class Query:
    colour: Colour | None = strawberry.field(deprecation_reason="Use colours")
```
