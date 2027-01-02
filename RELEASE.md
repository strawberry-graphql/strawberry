---
release type: patch
---

This release fixes the error raised for resolver arguments that use a Pydantic
model without a Strawberry type.

Strawberry now raises `UnregisteredPydanticTypeError`, which asks for
`@strawberry.pydantic.input`, instead of a generic
`TypeError: ... fields cannot be resolved ...`, like it already does for the
fields of input types.
