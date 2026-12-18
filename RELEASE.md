---
release type: patch
---

This release fixes types that refer to types defined later in their module on
Python 3.14 without `from __future__ import annotations`.

Python 3.14 evaluates annotations lazily, so a field, a resolver's return type
or a resolver's argument may name a type defined further down the module:

```python
@strawberry.type
class User:
    account: Account

    @strawberry.field
    def backup(self, kind: AccountKind) -> Account: ...


@strawberry.input
class AccountKind:
    prefix: str


@strawberry.type
class Account:
    iban: str
```

Strawberry evaluated these annotations when the type was decorated and raised
`NameError`. It now reads them as forward references and resolves them when the
schema is built, as it already does with `from __future__ import annotations`.
