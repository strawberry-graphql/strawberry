from __future__ import annotations

from typing import TYPE_CHECKING

from chalice.app import Request, Response
from cross_web import ChaliceHTTPRequestAdapter, HTTPException

from strawberry.http.sync_base_view import SyncBaseHTTPView
from strawberry.http.temporal_response import TemporalResponse
from strawberry.http.typevars import Context, RootValue

if TYPE_CHECKING:
    from strawberry.http import GraphQLHTTPResponse
    from strawberry.http.ides import GraphQL_IDE
    from strawberry.schema import BaseSchema


class GraphQLView(
    SyncBaseHTTPView[Request, Response, TemporalResponse, Context, RootValue]
):
    allow_queries_via_get: bool = True
    request_adapter_class = ChaliceHTTPRequestAdapter

    def __init__(
        self,
        schema: BaseSchema,
        graphql_ide: GraphQL_IDE | None = "graphiql",
        allow_queries_via_get: bool = True,
    ) -> None:
        self.allow_queries_via_get = allow_queries_via_get
        self.schema = schema
        self.graphql_ide = graphql_ide

    def get_root_value(self, request: Request) -> RootValue | None:
        return None

    def render_graphql_ide(self, request: Request) -> Response:
        return Response(
            self.graphql_ide_html,
            headers={"Content-Type": "text/html"},
        )

    def get_sub_response(self, request: Request) -> TemporalResponse:
        return TemporalResponse()

    def get_context(self, request: Request, response: TemporalResponse) -> Context:
        return {"request": request, "response": response}  # type: ignore

    def create_response(
        self,
        response_data: GraphQLHTTPResponse | list[GraphQLHTTPResponse],
        sub_response: TemporalResponse,
    ) -> Response:
        status_code = 200

        if sub_response.status_code != 200:
            status_code = sub_response.status_code

        encoded_data = self.encode_json(response_data)
        if isinstance(encoded_data, bytes):
            encoded_data = encoded_data.decode()
        response_headers: dict[str, str | list[str]] = {
            "Content-Type": "application/json",
            **sub_response.headers,
        }
        if sub_response.cookies:
            existing_cookies = [
                value
                for key, value in response_headers.items()
                if key.lower() == "set-cookie"
            ]
            response_headers = {
                key: value
                for key, value in response_headers.items()
                if key.lower() != "set-cookie"
            }
            all_cookies = [
                cookie
                for item in existing_cookies
                for cookie in (item if isinstance(item, list) else [item])
            ] + sub_response.cookies
            response_headers["Set-Cookie"] = (
                all_cookies[0] if len(all_cookies) == 1 else all_cookies
            )

        # Chalice expects str or objects for body unless the content type has been added to the chalice app
        # list of binary content types
        return Response(
            body=encoded_data,
            status_code=status_code,
            headers=response_headers,
        )

    def execute_request(self, request: Request) -> Response:
        try:
            return self.run(request=request)
        except HTTPException as e:
            return Response(
                body=e.reason,
                status_code=e.status_code,
                headers={"Content-Type": "text/plain"},
            )


__all__ = ["GraphQLView"]
