---
paths:
  - "strawberry/extensions/**"
  - "strawberry/field_extensions/**"
  - "strawberry/permission.py"
  - "strawberry/relay/**"
  - "strawberry/federation/**"
  - "strawberry/pydantic/**"
  - "strawberry/experimental/**"
  - "strawberry/directive.py"
  - "strawberry/schema_directive.py"
  - "strawberry/schema_directives.py"
  - "strawberry/schema/schema.py"
  - "strawberry/types/field.py"
  - "strawberry/types/type_resolver.py"
---

# Feature decisions

A contribution that goes against one of these needs a maintainer's agreement
first.

## Extensions

- Schema extensions are passed as classes or factories, and each request gets a
  new instance. Passing an instance is deprecated (#4392). Don't use context
  variables to keep their state (#4381).
- Field extensions are passed as instances, which every request shares. Don't
  keep state from a request on them.
- Errors raised by extensions and by resolvers are handled the same way (#3204).

## Permissions

- Permissions are field extensions. An inherited or overridden field must not
  lose its permissions silently (#4837, #4840).

## Relay

- Connections take `first`, `last`, `before` and `after`, as in the
  specification. There is no `offset` (#4784).
- `GlobalID` as a scalar name is legacy. `ID` is the default.
- Clients can forge a global ID, and they choose the page size. Check the type an
  ID resolves to, and keep pages within `max_results`, which defaults to
  `relay_max_results`. See `.oss-scanner/threat_model.md`.

## Directives

- Don't add a directive without the runtime behavior it promises (#2560).

## Pydantic

- `strawberry.pydantic` is the supported integration.
  `strawberry.experimental.pydantic` is legacy: fix bugs, don't add features.
- Pydantic stays optional.
