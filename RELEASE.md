---
release type: patch
---

This release fixes `strawberry codegen` crashing with a `RecursionError` when an
operation variable uses an input type that refers to itself, directly or through
other input types, like
`input IssueFilter { title: String, anyOf: [IssueFilter!] }`.

The input type is now generated once. In the Python output, references to a class
that is defined further down (or to the class itself) are quoted, so the generated
module can be imported:

```python
class IssueFilter:
    title: Optional[str] = None
    any_of: Optional[list["IssueFilter"]] = None
```

Input types referenced with `strawberry.lazy` are now supported in operation
variables too. Generic input types are now generated with their schema name, so
`Comparator[str]` and `Comparator[int]` become `StrComparator` and
`IntComparator` instead of two types called `Comparator`.

Generated types now come out in the same order on every Python version.
