---
release type: patch
---

This release fixes input validation for the `Upload` scalar.

`Upload` inputs now reject inline GraphQL literals (such as integers, strings, or list literals like `[$file]`) and non-file variable values with a `StrawberryInputCoercionError` instead of passing invalid values through to resolvers.
