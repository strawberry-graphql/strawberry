---
release type: patch
---

This release fixes `strawberry.asdict` raising a `TypeError` when an object
contains a namedtuple, for example as the value of a JSON field or inside a
list.

`strawberry.asdict` rebuilt namedtuples the same way as plain tuples, passing
a generator to their constructor, which namedtuples don't accept. Namedtuples
are now kept as namedtuples of the same type, like `dataclasses.asdict` does,
and `Some` values inside them are still unwrapped.
