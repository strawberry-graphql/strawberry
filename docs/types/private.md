---
title: Private Fields
---

# Private Fields

Private (external) fields can provide local context for later resolution. These
fields will act as plain fields so will not be exposed in the GraphQL API.

Some uses include:

- Context that relies upon field inputs.
- Avoiding fully materializing an object hierarchy (lazy resolution)

# Defining a private field

Specifying a field with `strawberry.Private[...]` will desigate it as internal
and not for GraphQL.

# Example

Consider the following type, which can accept any Python object and handle
converting it to string, representation, or templated output:

```python
@strawberry.type
class Stringable:
    value: strawberry.Private[object]

    @strawberry.field
    def string(self) -> str:
        return str(self.value)

    @strawberry.field
    def repr(self) -> str:
        return repr(self.value)

    @strawberry.field
    def format(self, template: str) -> str:
        return template.format(my=self.value)
```

The `Private[...]` type lets Strawberry know that this field is not a GraphQL
field. "value" is a regular field on the class, but it is not exposed on the
GraphQL API.

A field inherited from a parent type can be hidden the same way, by declaring it
again as `strawberry.Private`. The field is then removed from the type, and from
the types extending it, on object types as well as input types:

```python
import strawberry


@strawberry.type
class Account:
    name: str
    api_key: str


@strawberry.type
class PublicAccount(Account):
    api_key: strawberry.Private[str]
```

```graphql
type PublicAccount {
  name: String!
}
```

In diamond inheritance, Strawberry uses the nearest declaration in Python's
method resolution order to decide whether a field is private. If both parents
expose the field, Strawberry keeps the resolver and default selected by
dataclasses. Conflicting permissions or extensions still require an explicit
override.

When Strawberry constructs an input, clients can only provide its public fields.
Give private input fields a default value or a default factory. If the
constructor requires a private field, schema construction raises
[`RequiredPrivateInputFieldError`](https://errors.strawberry.rocks/required-private-input-field).

A field an interface declares can't be hidden on a type implementing it, as the
type would no longer implement the interface.

```python
@strawberry.type
class Query:
    @strawberry.field
    def now(self) -> Stringable:
        return Stringable(value=datetime.datetime.now())
```

Queries can then select the fields and formats desired, but formatting only
happens as requested:

<CodeGrid>

```graphql
{
  now {
    format(template: "{my.year}")
    string
    repr
  }
}
```

```json
{
  "data": {
    "now": {
      "format": "2022",
      "string": "2022-09-03 17:03:04.923068",
      "repr": "datetime.datetime(2022, 9, 3, 17, 3, 4, 923068)"
    }
  }
}
```

</CodeGrid>
