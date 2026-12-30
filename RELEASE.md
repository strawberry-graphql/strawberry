---
release type: patch
---

This release fixes how `QueryDepthLimiter` handles aliased fields. The
`should_ignore` callback now receives the schema field name in `field_name`,
even when the query uses an alias. The alias remains available through
`node.alias`.
