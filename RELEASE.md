---
release type: patch
---

This release fixes the return type of `strawberry.field`, `strawberry.mutation`,
`strawberry.subscription` and `strawberry.federation.field` when they are used as
decorators with options.

Type checkers see a `StrawberryField`, the same type as the decorator without options:

```python
import strawberry


@strawberry.type
class Query:
    name: str = strawberry.field(description="Name")

    @strawberry.field(description="Greeting")
    def greeting(self) -> str:
        return "Hello"


reveal_type(Query.greeting)  # StrawberryField
```

Annotated attributes such as `name: str = strawberry.field(...)` keep their type.
