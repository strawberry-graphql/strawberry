import base64

import strawberry
from strawberry.extensions import MaskErrors
from strawberry.extensions.tracing import ApolloFederationTracingExtensionSync

from .clients.base import HttpClient

SECRET = "private database address"


@strawberry.type
class Query:
    @strawberry.field
    def orders(self) -> str:
        raise RuntimeError(f"could not connect to {SECRET}")


# The resolver is sync, so the sync extension works on both execution paths
schema = strawberry.Schema(
    query=Query, extensions=[MaskErrors, ApolloFederationTracingExtensionSync]
)


async def test_ftv1_trace_does_not_contain_masked_errors(
    http_client_class: type[HttpClient],
):
    response = await http_client_class(schema).query(
        "{ orders }", headers={"apollo-federation-include-trace": "ftv1"}
    )

    error = response.json["errors"][0]
    assert error["message"] == "Unexpected error."
    trace = base64.b64decode(response.json["extensions"]["ftv1"])
    assert SECRET.encode() not in trace
    # FTV1 carries the message both directly and in the error's JSON.
    assert trace.count(error["message"].encode()) == 2
