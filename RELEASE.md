---
release type: patch
---

This release fixes directive argument conversion on `info.selected_fields`.

Custom `@strawberry.directive` arguments exposed on `SelectedField`,
`InlineFragment`, and `FragmentSpread` are now coerced and converted into
their corresponding Strawberry input, enum, and scalar Python types instead of
raw AST dictionaries and strings.
