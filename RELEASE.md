---
release type: patch
---

This release fixes slow async execution in schemas that define custom
directives.

When a schema has a custom directive, Strawberry adds `DirectivesExtension`,
whose async `resolve` wrapped every field of the response in a coroutine, even
fields without a directive. That forced graphql-core off its synchronous path
for the whole response. Fields that only use `@include`/`@skip`, or no directive
at all, now resolve as they would without the extension. On a 10,000-item
query, execution went from about 1.2 s to 160 ms.
