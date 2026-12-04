Release type: patch

This release fixes `TypeVar` resolution for nested generic fields (e.g. `Box[T]`) and field arguments (e.g. `value: T`) on specialized generic subclasses.
