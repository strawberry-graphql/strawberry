from typing import Literal

import pytest

from tests.views.schema import schema

from .clients.base import HttpClient


@pytest.mark.parametrize("header_value", ["text/html", "*/*"])
@pytest.mark.parametrize("graphql_ide", ["graphiql", "apollo-sandbox", "pathfinder"])
async def test_renders_graphql_ide(
    header_value: str,
    http_client_class: type[HttpClient],
    graphql_ide: Literal["graphiql", "apollo-sandbox", "pathfinder"],
):
    http_client = http_client_class(schema, graphql_ide=graphql_ide)

    response = await http_client.get("/graphql", headers={"Accept": header_value})
    content_type = response.headers.get(
        "content-type", response.headers.get("Content-Type", "")
    )

    assert response.status_code == 200
    assert "text/html" in content_type
    assert "<title>Strawberry" in response.text

    if graphql_ide == "apollo-sandbox":
        assert (
            "embeddable-sandbox.cdn.apollographql.com/v2/embeddable-sandbox"
            in response.text
        )

    if graphql_ide == "pathfinder":
        assert (
            '"react-dom": "https://esm.sh/react-dom@18.2.0'
            '?deps=react@18.2.0,scheduler@0.23.0"'
        ) in response.text
        assert (
            '"@pathfinder-ide/react": "https://esm.sh/@pathfinder-ide/react@0.2.6'
            '?deps=react@18.2.0,react-dom@18.2.0,scheduler@0.23.0"'
        ) in response.text

    if graphql_ide == "graphiql":
        assert "unpkg.com/graphiql" in response.text


async def test_renders_graphiql_with_a_custom_subscription_url(
    http_client_class: type[HttpClient],
):
    http_client = http_client_class(
        schema,
        graphql_ide="graphiql",
        subscription_url="wss://example.com/ws/graphql",
    )

    response = await http_client.get("/graphql", headers={"Accept": "text/html"})

    assert response.status_code == 200
    assert (
        'const customSubscriptionUrl = "wss://example.com/ws/graphql";' in response.text
    )


async def test_does_not_render_graphiql_if_wrong_accept(
    http_client_class: type[HttpClient],
):
    http_client = http_client_class(schema)
    response = await http_client.get("/graphql", headers={"Accept": "text/xml"})

    # THIS might need to be changed to 404

    assert response.status_code == 400


@pytest.mark.parametrize("graphql_ide", [False, None])
async def test_renders_graphiql_disabled(
    http_client_class: type[HttpClient],
    graphql_ide: bool | None,
):
    http_client = http_client_class(schema, graphql_ide=graphql_ide)
    response = await http_client.get("/graphql", headers={"Accept": "text/html"})

    assert response.status_code == 404
