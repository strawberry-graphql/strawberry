from __future__ import annotations

import asyncio
import contextvars
import weakref
from collections.abc import Callable, Coroutine
from contextvars import Context
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from types import TracebackType

# Tasks created while an operation is executing. The set object is shared
# with child tasks through the context they inherit at creation time, so
# membership identifies tasks owned by this operation -- not merely tasks
# that happen to exist on the same event loop.
_operation_tasks: contextvars.ContextVar[set[asyncio.Task[Any]] | None] = (
    contextvars.ContextVar("strawberry_operation_tasks", default=None)
)

_TaskFactory = Callable[..., asyncio.Task[Any]]


class _FactoryState:
    __slots__ = ("count", "factory", "previous")

    def __init__(self, previous: _TaskFactory | None) -> None:
        self.previous = previous
        self.count = 0
        self.factory: _TaskFactory | None = None


# One wrapping task factory per event loop, reference counted so that
# concurrent operations share it and the previous factory is restored
# when the last operation finishes.
_factory_states: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _FactoryState] = (
    weakref.WeakKeyDictionary()
)


def _make_factory(previous: _TaskFactory | None) -> _TaskFactory:
    def factory(
        loop: asyncio.AbstractEventLoop,
        coro: Coroutine[Any, Any, Any],
        context: Context | None = None,
    ) -> asyncio.Task[Any]:
        if previous is None:
            task = (
                asyncio.Task(coro, loop=loop, context=context)
                if context is not None
                else asyncio.Task(coro, loop=loop)
            )
        elif context is not None:
            task = previous(loop, coro, context)
        else:
            task = previous(loop, coro)
        owned = (
            context.get(_operation_tasks, None)
            if context is not None
            else _operation_tasks.get()
        )
        if owned is not None:
            owned.add(task)
            task.add_done_callback(owned.discard)
        return task

    return factory


def track_current_task() -> None:
    # Field resolver tasks may be created directly by the executor,
    # bypassing the task factory, so resolvers register themselves.
    owned = _operation_tasks.get()
    task = asyncio.current_task()
    if owned is not None and task is not None and task not in owned:
        owned.add(task)
        task.add_done_callback(owned.discard)


class OperationTaskScope:
    # Track tasks created by one operation and cancel leftovers on exit.
    #
    # Exiting the scope cancels and awaits every still-pending task the
    # operation created, including when the operation itself was cancelled,
    # so sibling resolver tasks never outlive the extension context.
    # Tasks from concurrent operations or unrelated work are not tracked
    # and are left alone.

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._token: contextvars.Token[set[asyncio.Task[Any]] | None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    async def __aenter__(self) -> Self:
        loop = asyncio.get_running_loop()
        state = _factory_states.get(loop)
        if state is None:
            state = _FactoryState(loop.get_task_factory())
            state.factory = _make_factory(state.previous)
            _factory_states[loop] = state
            loop.set_task_factory(state.factory)
        state.count += 1
        self._loop = loop
        self._token = _operation_tasks.set(self._tasks)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            await self._cancel_pending(exc_type)
        finally:
            if self._token is not None:
                _operation_tasks.reset(self._token)
            self._release_factory()

    def _release_factory(self) -> None:
        loop = self._loop
        if loop is None:
            return
        state = _factory_states.get(loop)
        if state is None:
            return
        state.count -= 1
        if state.count <= 0:
            del _factory_states[loop]
            if loop.get_task_factory() is state.factory:
                loop.set_task_factory(state.previous)

    async def _cancel_pending(self, exc_type: type[BaseException] | None) -> None:
        current = asyncio.current_task()
        cancelled_during_cleanup = False
        while True:
            pending = [
                task for task in self._tasks if task is not current and not task.done()
            ]
            if not pending:
                break
            for task in pending:
                task.cancel()
            gathered = asyncio.gather(*pending, return_exceptions=True)
            while not gathered.done():
                try:
                    await asyncio.shield(gathered)
                except asyncio.CancelledError:
                    if gathered.done():
                        break
                    # The operation is being cancelled while siblings are
                    # still cleaning up. Keep waiting for them; the
                    # cancellation is re-raised below (or propagates as
                    # the original exception) once they have finished.
                    cancelled_during_cleanup = True
        if cancelled_during_cleanup and exc_type is not asyncio.CancelledError:
            raise asyncio.CancelledError
