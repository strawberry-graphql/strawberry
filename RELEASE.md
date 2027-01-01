---
release type: patch
---

This release fixes Relay connection resolver return annotation validation for union and `Annotated` types.

`strawberry.relay.connection` resolvers annotated with `None | list[T]`, `Union[None, list[T]]`, unions of iterable types (such as `list[T] | Iterator[T]` or `NodeIterableType[T]`), or `Annotated` wrappers around iterable types are now accepted, and invalid union return annotations (such as `int | str` or `list[T] | int | None`) now raise `RelayWrongResolverAnnotationError` instead of an `AssertionError` or being silently accepted.
