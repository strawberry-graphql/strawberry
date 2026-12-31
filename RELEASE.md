---
release type: minor
---

This release fixes several cases where a field was served without the permission
classes it was declared with, or a field hidden with `strawberry.Private` was
still published. Some schemas that built before now fail to build, see the
[breaking changes](https://strawberry.rocks/docs/breaking-changes/0.351.0).

When a union or interface field returns an instance of a generic type, every
generic field is now compared with the type arguments of each specialization,
and an exact type match takes precedence over a subclass match. Before, one
matching field was enough, so a
`Change(author=user, target=memo)` returned for
`Change[User, Article] | Change[User, Memo]` was served as `UserArticleChange`,
without the permission classes of `Memo`'s fields. An object whose values match
none of the specializations now raises `AmbiguousSpecializationError` when more
than one is possible, instead of being served as the first one, and an object
cast to an interface with `strawberry.cast` is no longer accepted by every type
implementing it.

An explicit specialization such as `Item[Article]` keeps its field
permissions even inside a generic container. When comparing specializations,
Strawberry checks every item in a list or tuple and avoids inferring
`strawberry.ID` or `JSON` from an ORM row. A nested value cast to a generic
class raises `AmbiguousSpecializationError` when several specializations
are possible.

A generic type using another generic type with its own type parameters, like
`attachments: list[Edge[U]]` in `Thread(Generic[T, U])`, now gives the inner
type the arguments written in the alias. `Thread[Article, Memo]` publishes
`node: Memo!` where it used to publish `node: Article!`, and the inner type is
named after its own arguments: `IntEdge` instead of `IntStrEdge`.

A resolver with `strawberry.field()` in the outermost `Annotated` of its
return type now raises `MultipleStrawberryFieldsError`. Put permissions and
other field options on the resolver decorator. Strawberry also reports field
options in aliases defined too late or passed as generic type arguments.

Re-declaring an inherited field as `strawberry.Private` now removes it from the
schema, on object and input types. If the input constructor requires a private
field, give it a default or default factory. Strawberry now reports this error
when building the schema.

With `strawberry.experimental.pydantic.type(..., all_fields=True)`, fields a
parent type hides with `strawberry.Private` stay hidden, including private
annotations written as strings or under `from __future__ import annotations`.

In diamond inheritance, Strawberry uses the nearest declaration to decide
whether a field is private. Public fields keep the resolvers selected by
dataclasses, and input defaults now match the dataclass constructor.

A `PermissionExtension(fail_silently=True)` shared by several fields now returns
`[]` or `None` based on the field being resolved, so a denied nullable object
field no longer resolves to `[]` and runs the resolvers beneath it. The private
`_on_unauthorized` method now receives the resolve info.

In the experimental pydantic integration, an instance of a model extending
another model now resolves to the type defined for its own model in unions and
interfaces, even if another schema registers a different type for that model.

Same-named types from one module, like the inputs `InputMutationExtension`
generates for two mutations with the same name, are only merged when their
fields are the same, and raise `DuplicatedTypeName` otherwise. Copies of the
same field can share a default factory such as `uuid.uuid4` even when it
produces a different value each time.
