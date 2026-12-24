---
release type: minor
---

This release adds `ignore_exceptions` to `OpenTelemetryExtension` and
`OpenTelemetryExtensionSync`.

You can now pass an exception class, an iterable of exception classes, or a
predicate (`Callable[[BaseException], bool]`) to `ignore_exceptions` so expected
exceptions such as `StrawberryGraphQLError` permission denials close the resolver
span without recording an exception event or marking the span status as `ERROR`,
while still propagating the GraphQL error normally.
