---
release type: patch
---

This release fixes custom directives being ignored when a field is selected
more than once under the same response key, for example directly and through a
fragment.

Strawberry only looked at the directives on the first of the merged field
selections, so a directive written on a later selection, such as one inside a
fragment spread after the field, had no effect. Directives on all of the merged
selections are now applied, in both sync and async execution.
