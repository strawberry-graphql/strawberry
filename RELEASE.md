---
release type: minor
---

This release fixes the WebSocket origin check accepting every origin when an
override of `is_websocket_origin_allowed` returns something other than a
boolean.

Strawberry treated any truthy result as allowing the origin. An override written
as an `async def` that uses `yield` returns an async generator, which is always
truthy and isn't awaitable, so it slipped past the check for awaitables added in
0.344.0 and every cross-origin handshake was accepted, whatever the rule said.

Strawberry now allows the origin only when `is_websocket_origin_allowed` returns
`True`. `False` rejects it as before, and any other result rejects it and logs
an error naming the method and the type it returned.

This is a breaking change for overrides that return other truthy values, such as
a string or an object, which now reject the origin:

```python
# Before
def is_websocket_origin_allowed(self, request, origin: str):
    return self.tenants.get(origin)


# After
def is_websocket_origin_allowed(self, request, origin: str) -> bool:
    return self.tenants.get(origin) is not None
```

See the [0.346.0 breaking changes](https://strawberry.rocks/docs/breaking-changes/0.346.0)
for more details.
