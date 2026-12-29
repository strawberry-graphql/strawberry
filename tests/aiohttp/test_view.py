import warnings

from aiohttp import web

import strawberry
from strawberry.aiohttp.views import GraphQLView


def test_view_is_registered_as_a_coroutine_handler():
    @strawberry.type
    class Query:
        hello: str = "world"

    view = GraphQLView(schema=strawberry.Schema(query=Query))
    app = web.Application()

    with warnings.catch_warnings():
        warnings.filterwarnings("error", category=DeprecationWarning)
        route = app.router.add_route("*", "/graphql", view)

    assert route.handler is view
