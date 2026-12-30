import asyncio
import time
from collections.abc import Callable


async def wait_until(condition: Callable[[], object], timeout: float = 10) -> None:
    """Poll until the condition is true.

    Some test clients run the server in another thread, where setting an
    `asyncio.Event` doesn't wake up the event loop of the test.
    """
    deadline = time.monotonic() + timeout

    while not condition():
        assert time.monotonic() < deadline, f"condition not met within {timeout}s"
        await asyncio.sleep(0.01)
