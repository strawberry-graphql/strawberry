---
title: Unresolved Strawberry Field Error
---

# Unresolved Strawberry Field Error

## Description

This error is raised when Strawberry can't read the `strawberry.field()` options
in a field's annotation when the type is created:

- on Python 3.11 to 3.13, when the annotation uses a type that isn't defined
  yet;
- on every Python version, when the options themselves use names that aren't
  defined yet, like a permission class defined after the type.

For example, a type defined further down the module, in a module with
`from __future__ import annotations`:

```python
from __future__ import annotations

from typing import Annotated

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


@strawberry.type
class User:
    account: Annotated[Account, strawberry.field(permission_classes=[IsAdmin])]


@strawberry.type
class Account:
    iban: str
```

Strawberry reads the `strawberry.field()` options when the type is created, but
before Python 3.14 it can't evaluate an annotation that uses names that aren't
defined yet. The type itself is resolved later, when the schema is built, so
instead of silently ignoring options like the permissions above, Strawberry
raises this error.

The same applies to a shared field, like `Annotated[Account, ADMIN_ONLY_FIELD]`,
and to an `Annotated` alias with `strawberry.field()`, like
`AdminOnly[Account]`.

If the alias itself is defined later, Strawberry can only detect the field
options when it resolves the alias, usually while building the schema.

```python
from typing import Annotated

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


@strawberry.type
class User:
    phone: "AdminOnlyPhone"


AdminOnlyPhone = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]


@strawberry.type
class Query:
    user: User


schema = strawberry.Schema(query=Query)  # raises UnresolvedStrawberryFieldError
```

## How to fix this error

Pass the options as the field's default instead of in `Annotated`. This works
for any type, including types that reference themselves:

```python
from __future__ import annotations

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


@strawberry.type
class User:
    account: Account = strawberry.field(permission_classes=[IsAdmin])


@strawberry.type
class Account:
    iban: str
```

Or define the types the annotation uses before the type that uses them:

```python
from __future__ import annotations

from typing import Annotated

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


@strawberry.type
class Account:
    iban: str


@strawberry.type
class User:
    account: Annotated[Account, strawberry.field(permission_classes=[IsAdmin])]
```

Or use `strawberry.lazy()` for the type, for example for types only imported
under `TYPE_CHECKING`. It works together with `strawberry.field()`:

```python
from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

import strawberry
from strawberry.permission import BasePermission

if TYPE_CHECKING:
    from .accounts import Account


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


@strawberry.type
class User:
    account: Annotated[
        Account,
        strawberry.lazy(".accounts"),
        strawberry.field(permission_classes=[IsAdmin]),
    ]
```

Python 3.14 and newer read the options of these annotations without any change.

On every Python version, define permission classes and other names used in field
options before the class that uses them. The same applies to `Annotated` aliases
that carry field options.

Define the alias first so Strawberry can read the permissions when it processes
the class.

```python
from typing import Annotated

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


AdminOnly = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]


@strawberry.type
class User:
    phone: AdminOnly
```
