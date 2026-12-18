---
release type: patch
---

This release fixes `info.selected_fields` returning integer and float literal
arguments as strings.

An argument written inline, like `items(first: 10, ratio: 0.5)`, was reported as
`{"first": "10", "ratio": "0.5"}`, while the same values passed as variables
were reported as `{"first": 10, "ratio": 0.5}`. Integer and float literals are
now converted to `int` and `float`, including inside lists and input objects, so
a number has the same type whether it is written inline or passed as a variable.
