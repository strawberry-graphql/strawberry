release type: minor
---

This release adds support for nullable `strawberry.auto` annotations (such as `strawberry.auto | None` and `Optional[strawberry.auto]`) in the experimental Pydantic integration.

The type of the field still comes from the Pydantic model, but the field is
always nullable in GraphQL, which is useful for partial update inputs:

```python
import strawberry
from pydantic import BaseModel


class User(BaseModel):
    name: str
    age: int


@strawberry.experimental.pydantic.input(model=User)
class UpdateUserInput:
    name: strawberry.auto | None
    age: strawberry.auto | None
```

```graphql
input UpdateUserInput {
  name: String
  age: Int
}
```
