---
title: Guarded Field Override Error
---

# Guarded Field Override Error

## Description

This error is raised when a type re-declares a field it inherits with a plain
annotation, and the inherited field has permission classes or extensions. For
example, the following code will throw this error:

```python
import strawberry


@strawberry.interface
class Account:
    name: str
    email: str = strawberry.field(permission_classes=[IsStaff])


@strawberry.type
class Company(Account):
    name: str
    email: str  # raises GuardedFieldOverrideError
    vat_number: str
```

A plain annotation replaces the inherited field with a new one, like it does for
dataclasses, and the new field has no permission classes or extensions. The
`email` of a `Company` would be readable by anyone, while the `email` of other
types implementing `Account` is only readable by staff.

The new field has none of the directives of the inherited field either, but this
isn't an error: directives describe the field in the schema, and types often
re-declare the fields of an interface, like the ones using the directives of
Apollo Federation. Use `strawberry.field()` to keep them.

## How to fix this error

Override the field with `strawberry.field()`, passing the permission classes and
extensions it should have. This makes the override explicit:

```python
@strawberry.type
class Company(Account):
    name: str
    email: str = strawberry.field(permission_classes=[IsStaff])
    vat_number: str
```

Or remove the annotation to inherit the field as it is:

```python
@strawberry.type
class Company(Account):
    vat_number: str
```
