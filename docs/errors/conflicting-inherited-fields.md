---
title: Conflicting Inherited Fields Error
---

# Conflicting Inherited Fields Error

## Description

This error is raised when a type inherits a field from two parents that share an
ancestor, and only one of them re-declares the field. For example, the following
code will throw this error:

```python
import strawberry


@strawberry.interface
class Document:
    title: str
    body: str


@strawberry.interface
class Versioned(Document):
    version: int


@strawberry.interface
class Restricted(Document):
    body: str = strawberry.field(permission_classes=[IsStaff])


@strawberry.type
class Contract(Versioned, Restricted):  # raises ConflictingInheritedFieldsError
    pass
```

Python's method resolution order puts `Restricted` before `Document`, so the
`body` of a `Contract` should be the one `Restricted` declares, with its
permission classes. Dataclasses pick fields differently: they copy the whole
field table of each base, so `Contract` gets the `body` that `Versioned`
inherits from `Document`, without the permission classes. Which declaration wins
would depend on the order of the bases, so Strawberry raises instead. It raises
even when the two declarations have the same options.

## How to fix this error

Declare the field on the type itself, with the permission classes, extensions,
directives or resolver it should have:

```python
@strawberry.type
class Contract(Versioned, Restricted):
    body: str = strawberry.field(permission_classes=[IsStaff])
```

To publish the field without them on purpose, declare it with an empty
`strawberry.field()`. A plain annotation like `body: str` isn't enough here, as
it would drop the permission classes `Restricted` declares and raises
[`GuardedFieldOverrideError`](./guarded-field-override.md):

```python
@strawberry.type
class Contract(Versioned, Restricted):
    body: str = strawberry.field()
```
