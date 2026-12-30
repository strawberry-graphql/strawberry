---
release type: patch
---

This release fixes how `QueryDepthLimiter` handles aliased fields. The
`should_ignore` callback now receives the schema field name in `field_name`,
even when the query uses an alias. You can still read the alias through
`node.alias`.
