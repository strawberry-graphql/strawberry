---
title: Deployment
---

# Deployment

A schema that is convenient to explore during development exposes more than it
should in production. Before deploying your GraphQL app go through the checklist
below; each item links to the page that explains the option in detail.

## Production checklist

### Turn off the GraphQL IDE

GraphiQL, Apollo Sandbox and Pathfinder are useful during development but should
not be served in production. They reveal your schema to anyone who can reach the
endpoint, and they load their code from third party CDNs. Only the GraphiQL page
pins its assets to exact versions with subresource integrity hashes. The Apollo
Sandbox page loads Apollo's script from the `v2` path of Apollo's CDN, which is
pinned to a major version and is not integrity-checked, and Pathfinder is loaded
as ES modules from esm.sh, which are not integrity-checked either. Use GraphiQL
if you need SRI.

Turn the IDE off by setting the `graphql_ide` option of your view to `None`. See
the options of the integration you are using:

- [AIOHTTP](../integrations/aiohttp.md#options)
- [ASGI](../integrations/asgi.md#options)
- [Django](../integrations/django.md#options)
- [FastAPI](../integrations/fastapi.md#options)
- [Flask](../integrations/flask.md#options)
- [Quart](../integrations/quart.md#options)
- [Sanic](../integrations/sanic.md#options)
- [Chalice](../integrations/chalice.md#options)
- [Starlette](../integrations/starlette.md)
- [Litestar](../integrations/litestar.md#options)

### Disable introspection

Introspection is a discovery tool for development. In production it makes it
easier for malicious parties to reverse engineer your API and can reveal
internal business logic. Add the
[`DisableIntrospection`](../extensions/disable-introspection.md) extension to
your schema.

[See more on this topic](https://www.apollographql.com/blog/graphql/security/why-you-should-disable-graphql-introspection-in-production/)

### Disable field suggestions

When a query names a field that does not exist, the error message suggests
similar field names, which leaks parts of the schema even with introspection
disabled. Set
[`disable_field_suggestions`](../types/schema-configurations.md#disable_field_suggestions)
in your `StrawberryConfig`.

### Authenticate and authorize access

Authentication establishes who the caller is, while authorization decides which
operations and objects that caller may access. Authenticate requests in your web
integration or context as described in the [authentication guide](../guides/authentication.md),
then enforce field-level checks with [permissions](../guides/permissions.md) and
object-level rules in your resolvers. Apply the same authorization checks to
queries, mutations and subscriptions; hiding a field or disabling introspection
does not protect it from direct requests.

### Mask unexpected errors

By default the message of any exception raised while executing an operation is
returned to the client. Add the [`MaskErrors`](../extensions/mask-errors.md)
extension so that unexpected errors are replaced with a generic message, while
the original error is still logged on the server.

### Limit the cost of a document

A single document can be made arbitrarily expensive to validate and execute.
Strawberry provides extensions that reject a document before it is executed:

- [`QueryDepthLimiter`](../extensions/query-depth-limiter.md) limits how deeply
  selections can be nested
- [`MaxAliasesLimiter`](../extensions/max-aliases-limiter.md) limits how many
  times a field can be requested through aliases
- [`MaxTokensLimiter`](../extensions/max-tokens-limiter.md) limits the size of
  the document

If you use relay connections, keep
[`relay_max_results`](../types/schema-configurations.md#relay_max_results) at a
value that your resolvers can serve, and cap the length of list arguments that
your resolvers pass to a [DataLoader](../guides/dataloaders.md).

### Restrict WebSocket origins

Browsers do not apply CORS to WebSocket connections, so Strawberry checks the
`Origin` header of every WebSocket handshake itself. By default a handshake from
a page on another origin is refused with a 403 response; same-origin pages and
clients that send no `Origin` header are accepted. If your frontend is served
from a different origin than your GraphQL endpoint, list that origin in
[`allowed_origins`](../general/subscriptions.md#restricting-websocket-origins).
Avoid `allowed_origins=["*"]`, which turns the check off and lets any website
open a connection with your users' cookies.

### Decide whether queries via GET are needed

The `allow_queries_via_get` option of every view accepts queries in the query
string of a GET request, which is convenient for caching but lets a query be
triggered by a link or an image tag. Set it to `False` unless you rely on it;
mutations are never accepted over GET.

### Keep query batching bounded

[Query batching](../guides/query-batching.md) lets a client send many operations
in one request. It is disabled by default; if you enable it, set
`max_operations` to the smallest number your clients need, since every operation
in a batch is validated and executed, and the limits above apply per operation.

### Configure logging

Errors raised while executing an operation are logged through the
`strawberry.execution` logger. Make sure that logger has a handler in production
and that its output goes to a place you monitor: with `MaskErrors` the client
only sees a generic message, so the log is where the original error can be
found. Keep the log level at `WARNING` or above for the request path and be
aware that error messages can contain values sent by the client.

## More resources

See the documentation for the integration you are using for more information on
deployment:

- [AIOHTTP](https://docs.aiohttp.org/en/stable/deployment.html)
- [Chalice](https://aws.github.io/chalice/quickstart.html#deploying)
- [Django](https://docs.djangoproject.com/en/4.0/howto/deployment/)
- [FastAPI](https://fastapi.tiangolo.com/deployment/)
- [Flask](https://flask.palletsprojects.com/en/2.0.x/deploying/)
- [Litestar](https://docs.litestar.dev/latest/topics/deployment/index.html)
- [Sanic](https://sanic.dev/en/guide/deployment/configuration.html)

The docs for [ASGI](https://asgi.readthedocs.io/en/latest/index.html) and
[Starlette](https://www.starlette.io/) do not provide an official deployment
guide, but you may find the documentation for other frameworks that use ASGI
servers useful (e.g. [FastAPI](https://fastapi.tiangolo.com/deployment/))
