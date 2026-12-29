---
release type: patch
---

This release fixes the compatibility with graphql-core 3.3.3 and makes checking
for awaitable results faster for objects.

Strawberry now detects awaitable values in the same way as graphql-core 3.3.3,
with a single attribute lookup for ordinary objects. The results are the same for
all ordinary values.

graphql-core 3.3.3 adds the validation rule `MaxFragmentReuseRule` to its default
rules, so it's also used by Strawberry when this version is installed. The rule
limits how much work an operation can cause by using the same fragments
repeatedly. Operations above the limit get the error "Maximum fragment reuse
exceeded". The default limit is high enough for ordinary operations, and it can
be changed for the whole process:

```python
from graphql.validation import validation_context

validation_context.MAX_FRAGMENT_REUSE_WORK = 100_000
```
