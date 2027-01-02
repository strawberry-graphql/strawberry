---
release type: patch
---

This release fixes federation entity resolution so values in entity
representations are coerced using their GraphQL types.

Custom scalars and enums now reach `resolve_reference` as parsed Python values
(for example, a `DateTime` field is a `datetime` instead of an ISO string), and
entities resolved without a custom `resolve_reference` no longer fail when
their representation contains a custom scalar.
