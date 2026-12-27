---
title: Duplicated Field Error
---

# Duplicated Field Error

## Description

This error is raised when a type defines the same field more than once or when
two fields on a type map to the same GraphQL field name.

The first case happens when a class declares both a type annotation and a
decorated resolver with the same name:

```python
import strawberry


@strawberry.type
class Example:
    id: int
    slot_info: str

    @strawberry.field
    async def slot_info(self) -> str | None:  # raises DuplicatedFieldError
        return None
```

The second case happens when two fields convert to the same GraphQL field name,
either through `strawberry.field(name=...)` or through name conversion such as
`auto_camel_case`:

```python
import strawberry


@strawberry.type
class Example:
    a: int = strawberry.field(name="abc")
    b: str = strawberry.field(name="abc")  # raises DuplicatedFieldError
```

## How to fix this error

Remove either the type annotation or the duplicate field definition when a field
is declared twice on the same class:

```python
import strawberry


@strawberry.type
class Example:
    id: int

    @strawberry.field
    async def slot_info(self) -> str | None:
        return None
```

When two fields share the same GraphQL field name, rename one of the fields or
give it a distinct name with `strawberry.field(name=...)`:

```python
import strawberry


@strawberry.type
class Example:
    a: int = strawberry.field(name="first")
    b: str = strawberry.field(name="second")
```
