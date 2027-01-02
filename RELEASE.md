---
release type: minor
---

This release adds `strawberry.SubscriptionResult`, a shorthand for the
`AsyncGenerator[T, None]` annotation used by subscription resolvers.

Subscription resolvers can now be annotated with, for example,
`strawberry.SubscriptionResult[int]` instead of
`AsyncGenerator[int, None]`. The two annotations are equivalent.
