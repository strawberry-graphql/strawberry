---
title: Multiple Strawberry Fields Error
---

# Multiple Strawberry Fields Error

## Description

This error is raised when using multiple `strawberry.field()` annotations inside
an `Annotated` type. For example, the following code will raise this error:

```python
from typing import Annotated

import strawberry


@strawberry.type
class Query:
    name: Annotated[
        str,
        strawberry.field(description="First"),
        strawberry.field(description="Second"),
    ]


schema = strawberry.Schema(query=Query)
```

Strawberry accepts one field definition per attribute. The same error occurs if
you put `strawberry.field()` in both the annotation and the assignment.

A resolver decorator already defines a field. Here, `AdminOnly` supplies a
second field definition in the return annotation. Strawberry raises
`MultipleStrawberryFieldsError` when `@strawberry.type` processes `User`.

```python
from typing import Annotated

import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


AdminOnly = Annotated[str, strawberry.field(permission_classes=[IsAdmin])]


@strawberry.type  # raises MultipleStrawberryFieldsError
class User:
    @strawberry.field
    def iban(self) -> AdminOnly:
        return "GB33BUKB20201555555555"
```

This also applies to mutations, resolvers passed to
`strawberry.field(resolver=...)`, and aliases passed to `graphql_type`.

## How to fix this error

You can fix this error by using only one `strawberry.field()` in your
`Annotated` type annotation. Combine all the options you need into a single
`strawberry.field()` call:

```python
from typing import Annotated

import strawberry


@strawberry.type
class Query:
    name: Annotated[
        str,
        strawberry.field(
            description="The name",
            deprecation_reason="Use fullName instead",
        ),
    ]


schema = strawberry.Schema(query=Query)
```

For a resolver, put the permissions on its decorator and use the underlying
return type. If you pass a resolver to `strawberry.field(resolver=...)`, put the
permissions on that call.

```python
import strawberry
from strawberry.permission import BasePermission


class IsAdmin(BasePermission):
    def has_permission(self, source, info, **kwargs) -> bool:
        return info.context["is_admin"]


@strawberry.type
class User:
    @strawberry.field(permission_classes=[IsAdmin])
    def iban(self) -> str:
        return "GB33BUKB20201555555555"
```
