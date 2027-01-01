---
release type: minor
---

This release fixes OneOf input types not being marked as such on the underlying
graphql-core schema.

`strawberry.input(one_of=True)` now sets `is_one_of=True` on the generated
`GraphQLInputObjectType`, so tools that inspect the schema through
graphql-core see the marker:

- `graphql.print_schema(schema._schema)` prints the `@oneOf` directive on the
  input.
- `schema._schema.type_map[name].is_one_of` is `True`.
- Schema exports and code generators that read the graphql-core schema see
  OneOf inputs correctly.

OneOf input validation is now handled by graphql-core's built-in rules
(`ValuesOfCorrectTypeRule`, `VariablesInAllowedPositionRule`, and the coercion
checks in `validate_input_value`). Strawberry's redundant
`OneOfInputValidationRule` and `check_one_of` input coercer have been removed.

The errors reported for invalid OneOf usage now come from graphql-core and
have slightly different wording. Semantics are unchanged: the same documents
that failed validation before still fail, and successful queries are
unaffected.
