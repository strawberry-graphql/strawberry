---
release type: patch
---

This release fixes enums and unions in schemas created with
`StrawberryConfig(sort_schema=True)`.

Resolvers now receive enum members for enum arguments, returning an enum member
or a union member (including federation `_entities`) works again, and printing a
schema with an enum default value no longer fails. The sorted SDL and
introspection output is unchanged.
