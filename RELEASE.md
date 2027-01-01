---
release type: patch
---

This release fixes inherited permissions and field extensions on Pydantic
resolver and computed fields.

Overrides now preserve guards declared on undecorated base models and resolver
mixins. Plain overrides that would drop guards and conflicting declarations
from unrelated bases raise the existing schema errors. Computed-field overrides
retain inherited extensions when supported; overrides that change a resolver
must explicitly specify their extensions.

Guard resolution also avoids exponential ancestor traversal in deep override
chains during schema construction.
