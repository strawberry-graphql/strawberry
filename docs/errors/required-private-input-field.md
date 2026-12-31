---
title: Required Private Input Field Error
---

# Required Private Input Field Error

## Description

Strawberry raises this error when an input type requires a private field in its
constructor. Clients cannot supply a field marked with `strawberry.Private`.
This also applies when a subclass hides an inherited field.

Building the following schema raises `RequiredPrivateInputFieldError` because
`SignupInput` still requires a `role`.

```python
import strawberry


@strawberry.input
class AccountInput:
    name: str
    role: str


@strawberry.input
class SignupInput(AccountInput):
    role: strawberry.Private[str]


@strawberry.type
class Query:
    @strawberry.field
    def greeting(self, account: SignupInput) -> str:
        return f"Hello {account.name}"


schema = strawberry.Schema(query=Query)
```

## How to fix this error

Give the private field a default value or use a `dataclasses.field` with a
`default_factory`. For example, replace the `SignupInput` definition above with
the following one to give every new account the same initial role.

```python
import strawberry


@strawberry.input
class AccountInput:
    name: str
    role: str


@strawberry.input
class SignupInput(AccountInput):
    role: strawberry.Private[str] = "member"
```
