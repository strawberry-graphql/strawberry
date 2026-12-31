---
title: Invalid Strawberry Field Annotation Error
---

# Invalid Strawberry Field Annotation Error

## Description

This error is raised when `strawberry.field()` is nested inside another type in
a class-field annotation. For example, this attempts to configure a list item,
which is not a GraphQL field:

```python
from typing import Annotated

import strawberry


@strawberry.type
class Query:
    names: list[Annotated[str, strawberry.field(description="A name")]]
```

Strawberry only uses `strawberry.field()` metadata from the outermost
`Annotated` type because that node represents the class field.

A type argument can also contain a field definition through an alias. In this
example, `AdminOnly` supplies a type argument to `Setting`. Strawberry cannot
apply its permissions to `value`.

```python
from typing import Annotated, Generic, TypeVar

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


T = TypeVar("T")
AdminOnly = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]


@strawberry.type
class Setting(Generic[T]):
    name: str
    value: T


@strawberry.type
class SecretSetting(Setting[AdminOnly]):
    pass


@strawberry.type
class Query:
    setting: SecretSetting


schema = strawberry.Schema(query=Query)  # raises InvalidStrawberryFieldAnnotationError
```

## How to fix this error

Move `strawberry.field()` to the outermost `Annotated` metadata for the field:

```python
from typing import Annotated

import strawberry


@strawberry.type
class Query:
    names: Annotated[list[str], strawberry.field(description="The names")]
```

For a generic type, declare the options on the field of the generic type or
redeclare the field on the subclass.

```python
from typing import Annotated, Generic, TypeVar

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


T = TypeVar("T")
AdminOnly = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]


@strawberry.type
class Setting(Generic[T]):
    name: str
    value: T


@strawberry.type
class SecretSetting(Setting[str]):
    value: AdminOnly


@strawberry.type
class Query:
    setting: SecretSetting


schema = strawberry.Schema(query=Query)
```
