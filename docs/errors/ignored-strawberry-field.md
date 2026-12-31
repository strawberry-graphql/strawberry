---
title: Ignored Strawberry Field Error
---

# Ignored Strawberry Field Error

## Description

This error is raised when a `strawberry.field()` is found in an annotation where
it configures no field, so its options, like permission classes, would silently
be ignored.

Strawberry reads the options of a `strawberry.field()` from the annotation of a
class attribute when the type is created. They are not read from:

- the return annotation of a resolver or a mutation, including a resolver passed
  to `strawberry.field(resolver=...)` or a `graphql_type` argument:

  ```python
  from typing import Annotated

  import strawberry
  from strawberry.permission import BasePermission


  class IsAdmin(BasePermission):
      def has_permission(self, source, info, **kwargs) -> bool:
          return info.context["is_admin"]


  AdminOnly = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]


  @strawberry.type  # raises IgnoredStrawberryFieldError
  class User:
      @strawberry.field
      def iban(self) -> AdminOnly:
          return "GB33BUKB20201555555555"
  ```

- an `Annotated` alias defined after the type that uses it:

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


  schema = strawberry.Schema(query=Query)  # raises IgnoredStrawberryFieldError
  ```

- a type argument given to a generic type, in a base class or in an annotation:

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


  schema = strawberry.Schema(query=Query)  # raises IgnoredStrawberryFieldError
  ```

## How to fix this error

Declare the options on the field itself: pass them to the `strawberry.field()`
assigned to the attribute, or to the `@strawberry.field()` decorator of the
resolver, and define `Annotated` aliases before the types that use them.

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
    email: AdminOnly
    phone: str = strawberry.field(permission_classes=[IsAdmin])

    @strawberry.field(permission_classes=[IsAdmin])
    def iban(self) -> str:
        return "GB33BUKB20201555555555"
```

For a generic type, declare the options on the field of the generic type, or
re-declare the field on the type extending it:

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
