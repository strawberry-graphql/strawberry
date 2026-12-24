---
release type: minor
---

This release adds `print_definition` to `@strawberry.type`, `@strawberry.input`,
`@strawberry.interface` and `strawberry.union`, so support types can be kept out
of the printed SDL while remaining available to introspection and execution.

It is similar to what already exists for scalars, enums and schema directives:

```python
@strawberry.input(print_definition=False)
class HiddenConfig:
    reason: str
```

A hidden type that is referenced by a visible definition is still printed, so
the emitted SDL stays valid.
