---
title: Generics
---

# Generics

Strawberry supports using Python's `Generic` typing to dynamically create
reusable types.

Strawberry will automatically generate the correct GraphQL schema from the
combination of the generic type and the type arguments. Generics are supported
in Object types, Input types, and Arguments to queries, mutations, and scalars.

Let's take a look at an example:

# Object Types

```python
from typing import Generic, List, TypeVar

import strawberry

T = TypeVar("T")


@strawberry.type
class Page(Generic[T]):
    number: int
    items: List[T]
```

This example defines a generic type `Page` that can be used to represent a page
of any type. For example, we can create a page of `User` objects:

<CodeGrid>

```python
import strawberry


@strawberry.type
class User:
    name: str


@strawberry.type
class Query:
    users: Page[User]
```

```graphql
type Query {
  users: UserPage!
}

type User {
  name: String!
}

type UserPage {
  number: Int!
  items: [User!]!
}
```

</CodeGrid>

It is also possible to use a specialized generic type directly. For example, the
same example above could be written like this:

<CodeGrid>

```python
import strawberry


@strawberry.type
class User:
    name: str


@strawberry.type
class UserPage(Page[User]): ...


@strawberry.type
class Query:
    users: UserPage
```

```graphql
type Query {
  users: UserPage!
}

type User {
  name: String!
}

type UserPage {
  number: Int!
  items: [User!]!
}
```

</CodeGrid>

# Input and Argument Types

Arguments to queries and mutations can also be made generic by creating Generic
Input types. Here we'll define an input type that can serve as a collection of
anything, then create a specialization by using as a filled-in argument on a
mutation.

<CodeGrid>

```python
import strawberry
from typing import Generic, List, Optional, TypeVar

T = TypeVar("T")


@strawberry.input
class CollectionInput(Generic[T]):
    values: List[T]


@strawberry.input
class PostInput:
    name: str


@strawberry.type
class Post:
    id: int
    name: str


@strawberry.type
class Mutation:
    @strawberry.mutation
    def add_posts(self, posts: CollectionInput[PostInput]) -> bool:
        return True


@strawberry.type
class Query:
    most_recent_post: Optional[Post] = None


schema = strawberry.Schema(query=Query, mutation=Mutation)
```

```graphql
input PostInputCollectionInput {
  values: [PostInput!]!
}

input PostInput {
  name: String!
}

type Post {
  id: Int!
  name: String!
}

type Query {
  mostRecentPost: Post
}

type Mutation {
  addPosts(posts: PostInputCollectionInput!): Boolean!
}
```

</CodeGrid>

> **Note**: Pay attention to the fact that both `CollectionInput` and
> `PostInput` are Input types. Providing `posts: CollectionInput[Post]` to
> `add_posts` (i.e. using the non-input `Post` type) would have resulted in an
> error:
>
> ```
> PostCollectionInput fields cannot be resolved. Input field type must be a
> GraphQL input type
> ```

# Multiple Specializations

Using multiple specializations of a Generic type will work as expected. Here we
define a `Point2D` type and then specialize it for both `int`s and `float`s.

<CodeGrid>

```python
from typing import Generic, TypeVar

import strawberry

T = TypeVar("T")


@strawberry.input
class Point2D(Generic[T]):
    x: T
    y: T


@strawberry.type
class Mutation:
    @strawberry.mutation
    def store_line_float(self, a: Point2D[float], b: Point2D[float]) -> bool:
        return True

    @strawberry.mutation
    def store_line_int(self, a: Point2D[int], b: Point2D[int]) -> bool:
        return True
```

```graphql
type Mutation {
  storeLineFloat(a: FloatPoint2D!, b: FloatPoint2D!): Boolean!
  storeLineInt(a: IntPoint2D!, b: IntPoint2D!): Boolean!
}

input FloatPoint2D {
  x: Float!
  y: Float!
}

input IntPoint2D {
  x: Int!
  y: Int!
}
```

</CodeGrid>

## Returning specializations from unions and interfaces

When a union or interface can return several specializations, Strawberry
compares the values of the generic fields with their type arguments. For
example, `search` returns a page whose items identify the specialization. For an
empty page, `empty_page` makes the choice explicit.

```python
from typing import Generic, TypeVar

import strawberry

T = TypeVar("T")


@strawberry.type
class Article:
    title: str


@strawberry.type
class Draft:
    title: str


@strawberry.type
class Page(Generic[T]):
    items: list[T]


@strawberry.type
class Query:
    @strawberry.field
    def search(self, drafts: bool) -> Page[Article] | Page[Draft]:
        if drafts:
            return Page(items=[Draft(title="WIP")])  # a `DraftPage`

        return Page(items=[Article(title="Hello")])  # an `ArticlePage`

    @strawberry.field
    def empty_page(self, drafts: bool) -> Page[Article] | Page[Draft]:
        if drafts:
            return Page[Draft](items=[])

        return Page[Article](items=[])


schema = strawberry.Schema(query=Query)
```

Some values give no information about the type. These include `None`, an empty
list, a field with a resolver, and values of unchecked scalars. If several
specializations match equally well, Strawberry picks the first. If Strawberry
cannot distinguish between several possible specializations of an untyped row or
a value cast to a generic class, it raises `AmbiguousSpecializationError`.

Strawberry checks every item in a list or tuple. If `Draft` extends `Article`, a
page containing a draft followed by a regular article matches `Page[Article]`.
Strawberry leaves iterators untouched. When matching candidates require
different item types, use an explicit specialization to avoid
`AmbiguousSpecializationError`. When they require the same item type, Strawberry
can use the other fields to choose the specialization.

An ORM row can stand in for an object type. Strawberry avoids inferring
`strawberry.ID` or `JSON` from the row itself. If more than one object
specialization is possible, use the explicit specialization as above.

When a value names a specialization available in the union or interface,
Strawberry uses it. This applies inside other generic types too. For example, a
`Page[Article]` of drafts keeps the fields and permissions of `Article` even
when it appears inside a list.

For values without a matching declaration, Strawberry prefers types it can
check, then exact matches over parent classes. If no specialization fits, an
unrelated type can explicitly accept the object through `is_type_of`.

# Variadic Generics

Variadic Generics, introduced in [PEP-646][pep-646], are currently unsupported.

[pep-646]: https://peps.python.org/pep-0646/
