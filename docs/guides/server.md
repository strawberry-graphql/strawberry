---
title: Builtin server
---

# Builtin server

Sometimes you need to quickly prototype an API and don’t really need to use a
framework like Flask or Django.

Strawberry’s built in server helps with this use case. It allows to quickly have
a development server by running the following command:

```shell
strawberry dev package.module:schema
```

where `schema` is the name of a Strawberry schema symbol and `package.module` is
the qualified name of the module containing the symbol. The symbol name defaults
to `schema` if not specified.

When running that command you should be able to see a GraphiQL playground at
this url [http://127.0.0.1:8000/graphql](http://127.0.0.1:8000/graphql).

## Network interface and port

The server only listens on the loopback interface (`127.0.0.1`) by default, so
it is reachable from your machine only. It also runs with debugging enabled and
accepts requests from any origin, so it is not meant to be exposed to a network.
If you do need to reach it from another machine, for example from a container or
a phone on your local network, bind it to all interfaces explicitly:

```shell
strawberry dev package.module:schema --host 0.0.0.0 --port 8000
```

## Automatic reloading

Strawberry's built in server automatically reloads when changes to the module
containing the `schema` are detected. This way you can spend more time
prototyping your API rather than restarting development servers.
