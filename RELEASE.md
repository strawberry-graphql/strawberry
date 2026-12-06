---
release type: patch
---

This release fixes interfaces in schemas with a custom `NameConverter`.

An interface's default `resolve_type` returned its implementation's definition
name rather than the name the converter gives it in the schema, so a field
typed as an interface failed with "Abstract type ... was resolved to a type
... that does not exist inside the schema" whenever the converter renamed the
implementation. It now returns the converted name, as unions already did.
