---
title: Input Mutation Extension
summary: Automatically create Input types for mutations
tags: QoL
---

# `InputMutationExtension`

The pattern of defining a mutation that receives a single
[input type](../types/input-types.md) argument called `input` is a common
practice in GraphQL. It helps to keep the mutation signatures clean and makes it
easier to manage complex mutations with multiple arguments.

The `InputMutationExtension` is a Strawberry field extension that allows you to
define a mutation with multiple arguments without having to manually create an
input type for it. Instead, it generates an input type based on the arguments of
the mutation resolver.

## Usage example:

```python
import strawberry
from strawberry.field_extensions import InputMutationExtension


@strawberry.type
class User:
    username: str


@strawberry.type
class Query:
    hello: str


@strawberry.type
class Mutation:
    @strawberry.mutation(extensions=[InputMutationExtension()])
    def register_user(
        self,
        username: str,
        password: str,
    ) -> User:
        user = User(username=username)
        # maybe persist the user in a database
        return user


schema = strawberry.Schema(query=Query, mutation=Mutation)
```

The Strawberry schema above and the usage of the `InputMutationExtension` will
result in the following GraphQL schema:

```graphql
type User {
  username: String!
}

input RegisterUserInput {
  username: String!
  password: String!
}

type Mutation {
  registerUser(input: RegisterUserInput!): User!
}

type Query {
  hello: String!
}
```

## Mutations with the same name

The input type is named after the mutation, so two input mutations with the same
name, like a `delete` mutation on two namespace types, get input types with the
same name. When their arguments are the same they share one input type. When
they differ, Strawberry raises a `DuplicatedTypeName` error when the schema is
built, instead of validating one mutation's input against the other's. Pass a
`name` to one of the mutations to give it its own input type:

```python
import strawberry
from strawberry.field_extensions import InputMutationExtension


@strawberry.type
class UserMutations:
    users: strawberry.Private[set[int]]

    @strawberry.mutation(name="deleteUser", extensions=[InputMutationExtension()])
    def delete(self, id: int) -> bool:
        if id not in self.users:
            return False

        self.users.remove(id)
        return True
```

## API reference:

_No arguments_
