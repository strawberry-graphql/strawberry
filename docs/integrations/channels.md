---
title: Channels
---

# Channels

Strawberry provides support for [Channels](https://channels.readthedocs.io/)
with
[Consumers](https://channels.readthedocs.io/en/stable/topics/consumers.html) to
provide GraphQL support over WebSockets and HTTP.

## Introduction

While Channels does require Django to be installed as a dependency, you can
actually run this integration without using Django's request handler. However,
the most common use case will be to run a normal Django project with GraphQL
subscriptions support, typically taking advantage of the Channel Layers
functionality which is exposed through the Strawberry integration.

---

## Tutorial

In this tutorial we build a small chat server from scratch: a Django project
where GraphQL clients subscribe to chat rooms over WebSockets and post messages
with a mutation over HTTP. You don't need to have completed the Channels
tutorial first; everything you need is on this page.

By the end you will have:

- a Django project served by Channels,
- a Strawberry schema with a query, a mutation and a subscription,
- messages delivered between clients through a Channels layer,
- an automated test for the subscription.

Before you start, it helps to have read our
[Subscriptions](../general/subscriptions.md) documentation. The
[Channels documentation](https://channels.readthedocs.io/en/stable/introduction.html)
explains the concepts used here (ASGI applications, consumers, scopes and
channel layers) in more depth.

### Installation

Create a virtual environment, then install Strawberry with the Channels extra,
plus [Daphne](https://github.com/django/daphne), the ASGI server maintained by
the Channels project:

```shell
pip install 'strawberry-graphql[channels]' daphne
```

### Creating the project

Create a Django project called `mysite` and an app called `chat` in it:

```shell
django-admin startproject mysite .
python manage.py startapp chat
```

You should now have this layout:

```text
manage.py
mysite/
    __init__.py
    asgi.py
    settings.py
    urls.py
    wsgi.py
chat/
    __init__.py
    ...
```

### Configuring Django and Channels

Open `mysite/settings.py` and add `daphne` and `chat` to `INSTALLED_APPS`.
`daphne` must come first: it replaces Django's `runserver` command with one that
serves the ASGI application.

```python
# mysite/settings.py

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "chat",
]
```

At the bottom of the same file, tell Channels where the ASGI application lives
and configure a
[channel layer](https://channels.readthedocs.io/en/stable/topics/channel_layers.html):

```python
# mysite/settings.py

ASGI_APPLICATION = "mysite.asgi.application"

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels.layers.InMemoryChannelLayer",
    },
}
```

The channel layer is what lets different connections talk to each other: a
mutation running on one connection sends a message to a _group_, and every
subscription that joined that group receives it.

<Note>

`InMemoryChannelLayer` only works inside a single process, which is fine for
development and tests. In production, or when you run more than one server
process, use a shared backend such as
[`channels_redis`](https://github.com/django/channels_redis). The schema code
below works unchanged with any layer backend.

</Note>

### Writing the schema

Create `chat/schema.py`. We start with the types: an input to pick a room and
the message type that subscribers receive.

```python
# chat/schema.py

from collections.abc import AsyncGenerator

import strawberry
from channels.layers import get_channel_layer


@strawberry.input
class ChatRoom:
    room_name: str


@strawberry.type
class ChatRoomMessage:
    room_name: str
    current_user: str
    message: str


def group_name(room: ChatRoom) -> str:
    return f"chat_{room.room_name}"
```

Every room maps to a channel layer group, `chat_<room name>`, built by
`group_name`.

A Strawberry schema always needs a `Query` type, so add a minimal one:

```python
# chat/schema.py


@strawberry.type
class Query:
    @strawberry.field
    def hello(self) -> str:
        return "Hello from the chat app!"
```

#### The mutation

The mutation sends a message to a room's group. `get_channel_layer()` returns
the layer configured in `CHANNEL_LAYERS`, so the mutation works on any
connection, HTTP or WebSocket. The `type` key of the event decides which
listeners receive it; we use `chat.message` throughout.

```python
# chat/schema.py


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def send_chat_message(self, room: ChatRoom, user: str, message: str) -> bool:
        channel_layer = get_channel_layer()

        await channel_layer.group_send(
            group_name(room),
            {
                "type": "chat.message",
                "room_name": room.room_name,
                "user": user,
                "message": message,
            },
        )

        return True
```

#### The subscription

The subscription joins one or more rooms and yields every message sent to them:

```python
# chat/schema.py


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def join_chat_rooms(
        self,
        info: strawberry.Info,
        rooms: list[ChatRoom],
        user: str,
    ) -> AsyncGenerator[ChatRoomMessage, None]:
        ws = info.context["ws"]
        groups = [group_name(room) for room in rooms]
        room_names = {room.room_name for room in rooms}

        async with ws.listen_to_channel("chat.message", groups=groups) as messages:
            for room in rooms:
                await ws.channel_layer.group_send(
                    group_name(room),
                    {
                        "type": "chat.message",
                        "room_name": room.room_name,
                        "user": user,
                        "message": f"{user} joined the room",
                    },
                )

            async for message in messages:
                if message["room_name"] in room_names:
                    yield ChatRoomMessage(
                        room_name=message["room_name"],
                        current_user=message["user"],
                        message=message["message"],
                    )


schema = strawberry.Schema(query=Query, mutation=Mutation, subscription=Subscription)
```

Here is what happens:

1. `info.context["ws"]` is the [`ChannelsConsumer`](#channelsconsumer) that
   handles this WebSocket connection. It gives us access to the channel layer.
2. [`ws.listen_to_channel`](#channelsconsumer) adds the consumer to the given
   groups and returns an async iterator of every `chat.message` event sent to
   the consumer. When the subscription ends, it leaves the groups again, so we
   never need to call `group_add` or `group_discard` ourselves.
3. Inside the `async with` block we are already listening, so the "joined"
   announcement we send to each room reaches this subscription too, as well as
   anyone else in the room.
4. Each event is turned into a `ChatRoomMessage` and yielded to the client.

<Note>

One `ChannelsConsumer` instance is shared by all subscriptions on a WebSocket
connection. `ws.listen_to_channel` returns every message of the given `type`
sent to the consumer, including messages for groups joined by _other_
subscriptions on the same connection. That's why we check
`message["room_name"] in room_names` before yielding: each subscription only
gets messages for the rooms it asked for.

</Note>

### Routing requests to Strawberry

Finally, replace the contents of `mysite/asgi.py` so that requests to `/graphql`
go to Strawberry and everything else goes to Django:

```python
# mysite/asgi.py

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mysite.settings")
django_asgi_app = get_asgi_application()

# Import the schema after Django is set up, so it can safely use the ORM.
from chat.schema import schema  # noqa: E402
from strawberry.channels import GraphQLProtocolTypeRouter  # noqa: E402

application = GraphQLProtocolTypeRouter(
    schema,
    django_application=django_asgi_app,
)
```

[`GraphQLProtocolTypeRouter`](#graphqlprotocoltyperouter) routes both HTTP and
WebSocket connections for `/graphql` to Strawberry's consumers. See
[Custom routing](#custom-routing) if you need more control.

### Running the server

Create Django's default database tables, then start the development server:

```shell
python manage.py migrate
python manage.py runserver
```

Because `daphne` is in `INSTALLED_APPS`, `runserver` now serves the ASGI
application; the output says
`Starting ASGI/Daphne version ... development server`.

Open [http://localhost:8000/graphql/](http://localhost:8000/graphql/) in two
browser tabs. GraphiQL supports subscriptions over WebSockets out of the box.

In the first tab, join two rooms:

```graphql
subscription JoinChatRooms {
  joinChatRooms(
    rooms: [{ roomName: "room1" }, { roomName: "room2" }]
    user: "alice"
  ) {
    roomName
    currentUser
    message
  }
}
```

You'll immediately get one "alice joined the room" message per room:

```json
{
  "data": {
    "joinChatRooms": {
      "roomName": "room1",
      "currentUser": "alice",
      "message": "alice joined the room"
    }
  }
}
```

In the second tab, send a message to `room1`:

```graphql
mutation SendMessage {
  sendChatMessage(
    room: { roomName: "room1" }
    user: "bob"
    message: "hello room 1"
  )
}
```

The first tab now shows the message:

```json
{
  "data": {
    "joinChatRooms": {
      "roomName": "room1",
      "currentUser": "bob",
      "message": "hello room 1"
    }
  }
}
```

The mutation also works from any HTTP client:

```shell
curl http://localhost:8000/graphql/ \
  -H 'Content-Type: application/json' \
  -d '{"query": "mutation { sendChatMessage(room: {roomName: \"room1\"}, user: \"bob\", message: \"hi\") }"}'
```

For another example, the
[Strawberry Examples repo](https://github.com/strawberry-graphql/examples)
contains an app demonstrating subscriptions with Channels.

### Confirming GraphQL Subscriptions

By default no message is sent to the GraphQL client once the subscription has
started. Sending one is useful to synchronize actions and detect communication
errors. The version below yields `None` as soon as the subscription has joined
its channel layer groups, which tells the client that the subscription is ready
to receive messages:

```python
# chat/schema.py


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def join_chat_rooms(
        self,
        info: strawberry.Info,
        rooms: list[ChatRoom],
        user: str,
    ) -> AsyncGenerator[ChatRoomMessage | None, None]:
        ...
        async with ws.listen_to_channel("chat.message", groups=groups) as messages:
            yield None
            ...
```

Note the change in the return type and the `yield None` right after entering the
`listen_to_channel` context manager.

## Testing

Strawberry provides `GraphQLWebsocketCommunicator`, a minimal client that runs
your ASGI application in-process, so you can test subscriptions without starting
a server. The test below uses [pytest](https://docs.pytest.org/) and
[pytest-asyncio](https://pytest-asyncio.readthedocs.io/):

```shell
pip install pytest pytest-asyncio
```

It connects two clients: Alice subscribes to a room and Bob posts a message to
it.

```python
# chat/tests.py

import pytest
from strawberry.channels.testing import GraphQLWebsocketCommunicator

from mysite.asgi import application

SUBSCRIPTION = """
subscription JoinChatRooms {
  joinChatRooms(rooms: [{ roomName: "lobby" }], user: "alice") {
    roomName
    currentUser
    message
  }
}
"""

SEND_MESSAGE = """
mutation SendMessage {
  sendChatMessage(room: { roomName: "lobby" }, user: "bob", message: "Hi Alice!")
}
"""


@pytest.mark.asyncio
async def test_chat_messages_reach_subscribers():
    alice = GraphQLWebsocketCommunicator(application=application, path="/graphql/")
    bob = GraphQLWebsocketCommunicator(application=application, path="/graphql/")

    async with alice, bob:
        subscription = alice.subscribe(SUBSCRIPTION)

        result = await anext(subscription)
        assert result.data == {
            "joinChatRooms": {
                "roomName": "lobby",
                "currentUser": "alice",
                "message": "alice joined the room",
            }
        }

        async for result in bob.subscribe(SEND_MESSAGE):
            assert result.data == {"sendChatMessage": True}

        result = await anext(subscription)
        assert result.data == {
            "joinChatRooms": {
                "roomName": "lobby",
                "currentUser": "bob",
                "message": "Hi Alice!",
            }
        }

        await subscription.aclose()
```

Run it with:

```shell
python -m pytest chat/tests.py
```

Importing `mysite.asgi` sets `DJANGO_SETTINGS_MODULE` and sets up Django, so no
extra pytest configuration is needed. `subscribe()` works for queries and
mutations too, which is how Bob sends the message above.

<Note>

The test expects the subscription from [The subscription](#the-subscription). If
you added the `yield None` from
[Confirming GraphQL Subscriptions](#confirming-graphql-subscriptions), the first
result is `{"joinChatRooms": None}`. Consume it with an extra
`await anext(subscription)` before checking the "joined" message.

</Note>

### Passing connection params

Connection parameters can be passed using the `connection_params` parameter of
the `GraphQLWebsocketCommunicator` class. This is particularly useful to test
websocket authentication.

```python
GraphQLWebsocketCommunicator(
    application=application,
    path="/graphql/",
    connection_params={"token": "strawberry"},
)
```

## Custom routing

`GraphQLProtocolTypeRouter` covers the common case, but it takes away some of
Channels' flexibility. If you want to serve several ASGI applications on
different URLs and protocols, as described in the
[Channels routing documentation](https://channels.readthedocs.io/en/stable/topics/routing.html),
build your own
[`ProtocolTypeRouter`](https://channels.readthedocs.io/en/stable/topics/routing.html#protocoltyperouter)
with Strawberry's consumers.

This version of `mysite/asgi.py` serves the same chat schema, and also wraps
both consumers in Channels' `AuthMiddlewareStack`, so the logged-in Django user
and session are available in the GraphQL context:

```python
# mysite/asgi.py

import os

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter
from django.core.asgi import get_asgi_application
from django.urls import re_path

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mysite.settings")
django_asgi_app = get_asgi_application()

# Import the schema after Django is set up, so it can safely use the ORM.
from chat.schema import schema  # noqa: E402
from strawberry.channels import GraphQLHTTPConsumer, GraphQLWSConsumer  # noqa: E402

gql_http_consumer = AuthMiddlewareStack(GraphQLHTTPConsumer.as_asgi(schema=schema))
gql_ws_consumer = AuthMiddlewareStack(GraphQLWSConsumer.as_asgi(schema=schema))

application = ProtocolTypeRouter(
    {
        "http": URLRouter(
            [
                re_path(r"^graphql", gql_http_consumer),
                re_path(r"^", django_asgi_app),
            ]
        ),
        "websocket": URLRouter(
            [
                re_path(r"^graphql", gql_ws_consumer),
            ]
        ),
    }
)
```

You could also add other WebSocket consumers to the `"websocket"` router next to
the GraphQL one. There's no reason you couldn't run a Channels server without a
Django ASGI application at all; in that case call `django.setup()` instead of
`get_asgi_application()` if you need the Django ORM or other Django features in
Strawberry.

## GraphQLHTTPConsumer (HTTP)

### Options

`GraphQLHTTPConsumer` supports the same options as all other integrations:

- `schema`: mandatory, the schema created by `strawberry.Schema`.
- `graphql_ide`: optional, defaults to `"graphiql"`, allows to choose the
  GraphQL IDE interface (one of `graphiql`, `apollo-sandbox` or `pathfinder`) or
  to disable it by passing `None`.
- `allow_queries_via_get`: optional, defaults to `True`, whether to enable
  queries via `GET` requests
- `subscription_protocols`: optional, defaults to
  `(GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL)`, the enabled
  subscription protocols. Include `MULTIPART_SUBSCRIPTION_PROTOCOL` to enable
  multipart subscriptions or `GRAPHQL_SSE_PROTOCOL` to enable SSE. For both
  protocols, `GraphQLHTTPConsumer` stops the subscription when the ASGI server
  reports that the client disconnected.
- `multipart_uploads_enabled`: optional, defaults to `False`, controls whether
  to enable multipart uploads. Please make sure to consider the
  [security implications mentioned in the GraphQL Multipart Request Specification](https://github.com/jaydenseric/graphql-multipart-request-spec/blob/master/readme.md#security)
  when enabling this feature.

### Extending the consumer

The base `GraphQLHTTPConsumer` class can be extended by overriding any of the
following methods:

- `async def get_context(self, request: ChannelsRequest, response: TemporalResponse) -> Context`
- `async def get_root_value(self, request: ChannelsRequest) -> Optional[RootValue]`
- `async def process_result(self, request: Request, result: ExecutionResult) -> GraphQLHTTPResponse`
- `def decode_json(self, data: Union[str, bytes]) -> object`
- `def encode_json(self, data: object) -> str | bytes`
- `async def render_graphql_ide(self, request: ChannelsRequest) -> ChannelsResponse`

#### Context

The default context returned by `get_context()` is a `dict` that includes the
following keys by default:

- `request`: A `ChannelsRequest` object with the following fields and methods:
  - `consumer`: The `GraphQLHTTPConsumer` instance for this connection
  - `body`: The request body
  - `headers`: A dict containing the headers of the request
  - `method`: The HTTP method of the request
  - `content_type`: The content type of the request
- `response` A `TemporalResponse` object, that can be used to influence the HTTP
  response:
  - `status_code`: The status code of the response, if there are no execution
    errors (defaults to `200`)
  - `headers`: Any additional headers that should be send with the response

#### render_graphql_ide

In case you need more control over the rendering of the GraphQL IDE than the
`graphql_ide` option provides, you can override the `render_graphql_ide` method.

```python
from strawberry.channels import GraphQLHTTPConsumer, ChannelsRequest, ChannelsResponse


class MyGraphQLHTTPConsumer(GraphQLHTTPConsumer):
    async def render_graphql_ide(self, request: ChannelsRequest) -> ChannelsResponse:
        custom_html = """<html><body><h1>Custom GraphQL IDE</h1></body></html>"""

        return ChannelsResponse(content=custom_html, content_type="text/html")
```

## GraphQLWSConsumer (WebSockets / Subscriptions)

### Options

- `schema`: mandatory, the schema created by `strawberry.Schema`.
- `debug`: optional, defaults to `False`, whether to enable debug mode.
- `keep_alive`: optional, defaults to `False`, whether to enable keep alive mode
  for websockets.
- `keep_alive_interval`: optional, defaults to `1`, the interval in seconds for
  keep alive messages.
- `subscription_protocols`: optional, defaults to
  `(GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL)`, the allowed WebSocket
  subscription protocols.
- `connection_init_wait_timeout`: optional, defaults to `timedelta(minutes=1)`,
  the maximum time to wait for the connection initialization message on a
  WebSocket connection, for both the `graphql-transport-ws`
  [protocol](https://github.com/enisdenjo/graphql-ws/blob/master/PROTOCOL.md#connectioninit)
  and the legacy `graphql-ws` protocol. A connection that does not send it in
  time is closed with code `4408`.
- `allowed_origins`: optional, defaults to `()`, the origins of browser pages
  other than your own that may open WebSocket connections, such as
  `["https://app.example.com"]`. Same-origin pages and clients that don't send
  an `Origin` header are always allowed. See
  [Restricting WebSocket origins](/docs/general/subscriptions#restricting-websocket-origins).

### Extending the consumer

The base `GraphQLWSConsumer` class can be extended by overriding any of the
following methods:

- `async def get_context(self, request: GraphQLWSConsumer, response: GraphQLWSConsumer) -> Context`
- `async def get_root_value(self, request: GraphQLWSConsumer) -> Optional[RootValue]`
- `def decode_json(self, data: Union[str, bytes]) -> object`
- `def encode_json(self, data: object) -> str | bytes`
- `async def on_ws_connect(self, context: Context) -> Union[UnsetType, None, Dict[str, object]]`

### on_ws_connect

By overriding `on_ws_connect` you can customize the behavior when a `graphql-ws`
or `graphql-transport-ws` connection is established. This is particularly useful
for authentication and authorization. By default, all connections are accepted.

To manually accept a connection, return `strawberry.UNSET` or a connection
acknowledgment payload. The acknowledgment payload will be sent to the client.

Note that the legacy protocol does not support `None`/`null` acknowledgment
payloads, while the new protocol does. Our implementation will treat
`None`/`null` payloads the same as `strawberry.UNSET` in the context of the
legacy protocol.

To reject a connection, raise a `ConnectionRejectionError`. You can optionally
provide a custom error payload that will be sent to the client when the legacy
GraphQL over WebSocket protocol is used.

```python
from typing import Dict
from strawberry.exceptions import ConnectionRejectionError
from strawberry.channels import GraphQLWSConsumer


class MyGraphQLWSConsumer(GraphQLWSConsumer):
    async def on_ws_connect(self, context: Dict[str, object]):
        connection_params = context["connection_params"]

        if not isinstance(connection_params, dict):
            # Reject without a custom graphql-ws error payload
            raise ConnectionRejectionError()

        if connection_params.get("password") != "secret":
            # Reject with a custom graphql-ws error payload
            raise ConnectionRejectionError({"reason": "Invalid password"})

        if username := connection_params.get("username"):
            # Accept with a custom acknowledgment payload
            return {"message": f"Hello, {username}!"}

        # Accept without a acknowledgment payload
        return await super().on_ws_connect(context)
```

### Context

The default context returned by `get_context()` is a `dict` and it includes the
following keys by default:

- `request`: The `GraphQLWSConsumer` instance of the current connection. It can
  be used to access the connection scope, e.g. `info.context["ws"].headers`
  allows access to any headers.
- `ws`: The same as `request`
- `connection_params`: Any `connection_params`, see
  [Authenticating Subscriptions](/docs/general/subscriptions#authenticating-subscriptions)

## Example for defining a custom context

Here is an example for extending the base classes to offer a different context
object in your resolvers. For the HTTP integration, you can also have properties
to access the current user and the session. Both properties depend on the
`AuthMiddlewareStack` wrapper.

```python
from django.contrib.auth.models import AnonymousUser

from strawberry.channels import ChannelsConsumer, ChannelsRequest
from strawberry.channels import GraphQLHTTPConsumer as BaseGraphQLHTTPConsumer
from strawberry.channels import GraphQLWSConsumer as BaseGraphQLWSConsumer
from strawberry.http.temporal_response import TemporalResponse


@dataclass
class ChannelsContext:
    request: ChannelsRequest
    response: TemporalResponse

    @property
    def user(self):
        # Depends on Channels' AuthMiddlewareStack
        if "user" in self.request.consumer.scope:
            return self.request.consumer.scope["user"]

        return AnonymousUser()

    @property
    def session(self):
        # Depends on Channels' SessionMiddleware / AuthMiddlewareStack
        if "session" in self.request.consumer.scope:
            return self.request.consumer.scope["session"]

        return None


@dataclass
class ChannelsWSContext:
    request: ChannelsConsumer
    connection_params: Optional[Dict[str, Any]] = None

    @property
    def ws(self) -> ChannelsConsumer:
        return self.request


class GraphQLHTTPConsumer(BaseGraphQLHTTPConsumer):
    @override
    async def get_context(
        self, request: ChannelsRequest, response: TemporalResponse
    ) -> ChannelsContext:
        return ChannelsContext(
            request=request,
            response=response,
        )


class GraphQLWSConsumer(BaseGraphQLWSConsumer):
    @override
    async def get_context(
        self, request: ChannelsConsumer, connection_params: Any
    ) -> ChannelsWSContext:
        return ChannelsWSContext(
            request=request,
            connection_params=connection_params,
        )
```

You can import and use the extended `GraphQLHTTPConsumer` and
`GraphQLWSConsumer` classes in your `myproject.asgi.py` file as shown before.

---

## API

### GraphQLProtocolTypeRouter

A helper for creating a common strawberry-django
[`ProtocolTypeRouter`](https://channels.readthedocs.io/en/stable/topics/routing.html#protocoltyperouter)
Implementation.

Example usage:

```python
from strawberry.channels import GraphQLProtocolTypeRouter
from django.core.asgi import get_asgi_application

django_asgi = get_asgi_application()

from myapi import schema

application = GraphQLProtocolTypeRouter(
    schema,
    django_application=django_asgi,
)
```

This will route all requests to /graphql on either HTTP or websockets to us, and
everything else to the Django application.

Pass `allowed_origins` to let browser pages on other origins open WebSocket
connections. See
[Restricting WebSocket origins](/docs/general/subscriptions#restricting-websocket-origins).

### ChannelsConsumer

Strawberries extended
[`AsyncConsumer`](https://channels.readthedocs.io/en/stable/topics/consumers.html#consumers).

Every graphql session will have an instance of this class inside
`info.context["ws"]` (WebSockets) or `info.context["request"].consumer` (HTTP).

#### properties

```python
@contextlib.asynccontextmanager
async def listen_to_channel(
    self,
    type: str,
    *,
    timeout: float | None = None,
    groups: Sequence[str] | None = None,
) -> AsyncGenerator[Any, None]: ...
```

- `type` - The type of the message to wait for, equivalent to `scope['type']`
- `timeout` - An optional timeout to wait for each subsequent message.
- `groups` - list of groups to yield messages from threw channel layer.
