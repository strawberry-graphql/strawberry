---
release type: patch
---

This release fixes schema codegen for input fields with negative numbers or
lists as default values.

Negative defaults, such as `offset: Int! = -1`, made `strawberry schema-codegen`
fail with `Number is not a valid integer.`. List defaults, such as
`values: [Int!]! = [1, 2]`, generated a file that could not be imported, because
dataclasses do not allow mutable defaults. They now use `default_factory`:

```python
@strawberry.input
class Config:
    offset: int = -1
    values: list[int] = strawberry.field(default_factory=lambda: [1, 2])
```
