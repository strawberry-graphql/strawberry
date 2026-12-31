---
release type: minor
---

A class can now add fields to an object or input type with the same name, by using
`extend=True` and being passed to `Schema(types=[...])`. This lets an optional
module extend a type without the type knowing about it:

```python
@strawberry.type
class Book:
    title: str


@strawberry.type(name="Book", extend=True)
class BookReviews:
    @strawberry.field
    def rating(self) -> int:
        return 5


schema = strawberry.Schema(query=Query, types=[BookReviews])
```

`Book` then has both fields in this schema, and only there. `strawberry.input` has
the same option.
