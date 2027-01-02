---
release type: patch
---

This release fixes federation `@requires` fields typed as an interface.
The entity representation now builds the concrete type named by its
`__typename` instead of the bare interface, so the resolver receives the
implementing type with its own fields.
