import asyncio

import pytest

from strawberry.subscriptions import GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL
from tests.views.schema import schema


@pytest.mark.parametrize(
    "protocol", [GRAPHQL_TRANSPORT_WS_PROTOCOL, GRAPHQL_WS_PROTOCOL]
)
@pytest.mark.parametrize(
    "error_type", [KeyError, TypeError, RuntimeError, asyncio.CancelledError]
)
@pytest.mark.parametrize("source", ["decoder", "connection-hook"])
async def test_application_errors_are_not_malformed_messages(
    protocol: str, error_type: type[BaseException], source: str
):
    from asgiref.testing import ApplicationCommunicator

    from strawberry.asgi import GraphQL

    class FailingView(GraphQL):
        def decode_json(self, data: str | bytes) -> object:
            if source == "decoder":
                raise error_type("Application error")
            return super().decode_json(data)

        async def on_ws_connect(self, context: object) -> None:
            raise error_type("Application error")

    communicator = ApplicationCommunicator(
        FailingView(schema),
        {
            "type": "websocket",
            "path": "/graphql",
            "headers": [],
            "subprotocols": [protocol],
        },
    )
    try:
        await communicator.send_input({"type": "websocket.connect"})
        assert (await communicator.receive_output(timeout=2))[
            "type"
        ] == "websocket.accept"
        await communicator.send_input(
            {"type": "websocket.receive", "text": '{"type":"connection_init"}'}
        )
        done, _ = await asyncio.wait({communicator.future}, timeout=2)
        assert done
        with pytest.raises(error_type, match="Application error"):
            communicator.future.result()
        assert communicator.output_queue.empty()
    finally:
        # The expected application exception was already retrieved above.
        communicator.stop(exceptions=False)
