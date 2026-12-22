---
paths:
  - "strawberry/http/**"
  - "strawberry/subscriptions/**"
  - "strawberry/aiohttp/**"
  - "strawberry/asgi/**"
  - "strawberry/chalice/**"
  - "strawberry/channels/**"
  - "strawberry/django/**"
  - "strawberry/fastapi/**"
  - "strawberry/flask/**"
  - "strawberry/litestar/**"
  - "strawberry/quart/**"
  - "strawberry/sanic/**"
  - "tests/http/**"
  - "tests/websockets/**"
---

# HTTP and subscriptions

- Put behavior in `strawberry/http/` or `strawberry/subscriptions/`. An
  integration only adapts its framework's request, response and WebSocket.
- A new option means the same, and has the same default, in every integration that
  supports it. Document it in each page of `docs/integrations/`. Some older
  options differ. Changing their default is a breaking change of its own.
- Test through the `http_client` and `http_client_class` fixtures, so the test
  runs against every integration.
- A new integration needs a client in `tests/http/clients/`, registered in
  `tests/http/conftest.py`, and in `tests/websockets/conftest.py` if it supports
  WebSockets. Add its name to the rules and utils in `.ast-grep/` too.
- Fix a bug in one WebSocket protocol in the other when it has the same bug.
  `graphql-ws` is legacy: no new features.

## Security

Everything a client sends is untrusted. `.oss-scanner/threat_model.md` lists the
entry points and what counts as a vulnerability.

- Risky features are off by default, such as multipart uploads and batching.
- Bound anything a client can grow: operations per connection, batch size, time
  to initialise a connection.
- Refuse input that doesn't parse, such as a malformed `Origin`, instead of
  letting the exception escape (#4769).
- Always release a finished or cancelled operation.
