---
release type: minor
---

This release fixes the AIOHTTP and Quart views enabling `keep_alive` by default,
unlike every other integration. Both now default to `keep_alive=False`.

The option only affects the legacy `graphql-ws` protocol. If you rely on its keep
alive messages, for example to stop a proxy from closing idle connections, turn
them back on:

```python
from api.schema import schema
from strawberry.aiohttp.views import GraphQLView

view = GraphQLView(schema=schema, keep_alive=True)
```
