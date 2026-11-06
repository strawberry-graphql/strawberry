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
  from typing import Annotated, TypeVar

  import strawberry

  T = TypeVar("T")

  AdminOnly = Annotated[T, strawberry.field(permission_classes=[IsAdmin])]


  @strawberry.type
  class User:
      @strawberry.field
      def iban(self) -> AdminOnly[str]:  # raises IgnoredStrawberryFieldError
          return "GB33BUKB20201555555555"
  ```

- an `Annotated` alias defined after the type that uses it:

  ```python
  @strawberry.type
  class User:
      phone: "AdminOnlyPhone"  # raises IgnoredStrawberryFieldError


  AdminOnlyPhone = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]
  ```

- a type argument given to a generic type, in a base class or in an annotation:

  ```python
  @strawberry.type
  class Setting(Generic[T]):
      name: str
      value: T


  @strawberry.type
  class SecretSetting(Setting[AdminOnly[str]]):  # raises IgnoredStrawberryFieldError
      pass
  ```

## How to fix this error

Declare the options on the field itself: pass them to the `strawberry.field()`
assigned to the attribute, or to the `@strawberry.field()` decorator of the
resolver, and define `Annotated` aliases before the types that use them.

```python
@strawberry.type
class User:
    email: AdminOnly[str]
    phone: str = strawberry.field(permission_classes=[IsAdmin])

    @strawberry.field(permission_classes=[IsAdmin])
    def iban(self) -> str:
        return "GB33BUKB20201555555555"
```

For a generic type, declare the options on the field of the generic type, or
re-declare the field on the type extending it:

```python
@strawberry.type
class Setting(Generic[T]):
    name: str
    value: T


@strawberry.type
class SecretSetting(Setting[str]):
    value: AdminOnly[str]
```
