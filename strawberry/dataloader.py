from __future__ import annotations

import asyncio
import contextlib
import dataclasses
from abc import ABC, abstractmethod
from asyncio import create_task, gather, get_event_loop
from asyncio.futures import Future
from collections.abc import Mapping
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    TypeVar,
    overload,
)

from .exceptions import WrongNumberOfResultsReturned

if TYPE_CHECKING:
    from asyncio.events import AbstractEventLoop
    from collections.abc import (
        Awaitable,
        Callable,
        Hashable,
        Iterable,
        Sequence,
    )


T = TypeVar("T")
K = TypeVar("K")


@dataclass(slots=True)
class LoaderTask(Generic[K, T]):
    key: K
    future: Future
    _batch: Batch[K, T] | None = dataclasses.field(default=None, repr=False)

    @property
    def _is_abandoned(self) -> bool:
        """Whether no caller is waiting for the task's result anymore.

        Waiters are checked directly, as their cancellation only reaches
        `future` once their callbacks run, in a later loop iteration.
        """
        if self.future.cancelled():
            return True
        return isinstance(self.future, _CachedFuture) and all(
            w.cancelled() for w in self.future.waiters
        )

    def _on_future_done(self, future: Future) -> None:
        if future.cancelled() and self._batch is not None:
            self._batch._on_task_cancelled()
        self._batch = None


class _Waiter(Future[T]):
    """Notify the shared future only on cancellation, not on every result."""

    __slots__ = ("shared",)

    shared: _CachedFuture[T]

    def cancel(self, msg: Any = None) -> bool:
        if not super().cancel(msg):
            return False
        if not self.shared.done():
            # A new caller can still join this load in the same loop turn.
            self.get_loop().call_soon(self.shared.remove_waiter, self)
        del self.shared
        return True


class _CachedFuture(Future[T]):
    """Deliver results directly, without scheduling a callback per caller."""

    __slots__ = ("batch", "waiters")

    batch: Batch[Any, T] | None
    # An ordered set allows constant-time removal of cancelled callers.
    waiters: dict[_Waiter[T], None]

    def add_waiter(self) -> _Waiter[T]:
        waiter: _Waiter[T] = _Waiter(loop=self.get_loop())
        waiter.shared = self
        self.waiters[waiter] = None
        return waiter

    def remove_waiter(self, waiter: _Waiter[T]) -> None:
        if not self.done():
            del self.waiters[waiter]
            if not self.waiters:
                self.cancel()

    def set_result(self, result: T, /) -> None:
        super().set_result(result)
        self.batch = None
        for waiter in self.waiters:
            if not waiter.done():
                waiter.set_result(result)
        self.waiters.clear()

    def set_exception(self, exception: type | BaseException, /) -> None:
        super().set_exception(exception)
        self.batch = None
        # Only the callers await their futures, not the cache entry itself.
        self.exception()
        for waiter in self.waiters:
            if not waiter.done():
                waiter.set_exception(exception)
        self.waiters.clear()

    def cancel(self, msg: Any = None) -> bool:
        if not super().cancel(msg):
            return False
        if self.batch is not None:
            self.batch._on_task_cancelled()
            self.batch = None
        for waiter in self.waiters:
            waiter.cancel(msg)
        self.waiters.clear()
        return True


@dataclass(slots=True)
class Batch(Generic[K, T]):
    tasks: list[LoaderTask] = dataclasses.field(default_factory=list)
    dispatched: bool = False
    _dispatch_task: asyncio.Task[None] | None = dataclasses.field(
        default=None, repr=False
    )
    # Number of tasks whose future isn't cancelled
    _live_tasks: int = dataclasses.field(default=0, repr=False)

    def add_task(self, key: Any, future: Future) -> LoaderTask[K, T]:
        task: LoaderTask[K, T] = LoaderTask(key, future)
        self.tasks.append(task)
        self._live_tasks += 1
        if isinstance(future, _CachedFuture):
            future.batch = self
        else:
            task._batch = self
            future.add_done_callback(task._on_future_done)
        return task

    def _remove_done_tasks(self) -> None:
        tasks = []
        for task in self.tasks:
            if task.future.done():
                # Its pending callback must not update this batch anymore
                task._batch = None
            else:
                tasks.append(task)
        self.tasks = tasks
        self._live_tasks = len(tasks)

    def _abandon(self) -> None:
        """Give up on the batch, as no caller is waiting for any of its keys.

        The batch is closed to new loads and its futures are cancelled, so
        that new loads of its keys start a new batch instead of waiting for
        this one.
        """
        self.dispatched = True
        for task in self.tasks:
            if not task.future.done():
                task.future.cancel()

    def _on_task_cancelled(self) -> None:
        self._live_tasks -= 1
        # Cancel the dispatch task if no caller is waiting for the batch.
        if (
            self._live_tasks == 0
            and self._dispatch_task is not None
            and not self._dispatch_task.done()
        ):
            self._abandon()
            self._dispatch_task.cancel()

    def __len__(self) -> int:
        return len(self.tasks)


class AbstractCache(ABC, Generic[K, T]):
    @abstractmethod
    def get(self, key: K) -> Future[T] | None:
        pass

    @abstractmethod
    def set(self, key: K, value: Future[T]) -> None:
        pass

    @abstractmethod
    def delete(self, key: K) -> None:
        pass

    @abstractmethod
    def clear(self) -> None:
        pass


class AbstractValueCache(ABC, Generic[K, T]):
    """A cache storing resolved values instead of pending futures.

    Use this when the cache is backed by a persistent store such as Redis.
    `get` returns `None` on a cache miss.
    """

    @abstractmethod
    def get(self, key: K) -> T | None:
        pass

    @abstractmethod
    def set(self, key: K, value: T) -> None:
        pass

    @abstractmethod
    def delete(self, key: K) -> None:
        pass

    @abstractmethod
    def clear(self) -> None:
        pass

    def cache_key(self, key: K) -> Hashable:
        """Return the canonical identity used to track `key` in memory.

        Override when the backing cache normalizes keys (for example storing
        strings lowercased), so pending loads are tracked under the same
        identity as the stored entries.
        """
        return key


_MAPPING_KEY_TAG = object()
_LIST_KEY_TAG = object()
_TUPLE_KEY_TAG = object()
_SET_KEY_TAG = object()
_FROZENSET_KEY_TAG = object()


class _EqualityKey:
    """Hashable wrapper that preserves equality for unhashable keys."""

    __slots__ = ("value",)

    def __init__(self, value: Any) -> None:
        self.value = value

    def __hash__(self) -> int:
        return 0

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _EqualityKey):
            return NotImplemented
        result = self.value == other.value
        if result is NotImplemented:
            return False
        return bool(result)


def _freeze_cache_key(value: Any) -> Hashable:
    try:
        hash(value)
    except TypeError:
        pass
    else:
        return value

    if isinstance(value, Mapping):
        return (
            _MAPPING_KEY_TAG,
            frozenset(
                (_freeze_cache_key(key), _freeze_cache_key(item))
                for key, item in value.items()
            ),
        )
    if isinstance(value, list):
        return (_LIST_KEY_TAG, tuple(_freeze_cache_key(item) for item in value))
    if isinstance(value, tuple):
        return (_TUPLE_KEY_TAG, tuple(_freeze_cache_key(item) for item in value))
    if isinstance(value, set):
        return (_SET_KEY_TAG, frozenset(_freeze_cache_key(item) for item in value))
    if isinstance(value, frozenset):
        return (
            _FROZENSET_KEY_TAG,
            frozenset(_freeze_cache_key(item) for item in value),
        )

    return _EqualityKey(value)


class _ValueCacheAdapter(AbstractCache[K, T]):
    """Adapt a value-based cache to the future-based internal cache contract."""

    def __init__(
        self,
        cache_map: AbstractValueCache[K, T],
        get_loop: Callable[[], AbstractEventLoop],
    ) -> None:
        self.cache_map = cache_map
        self._get_loop = get_loop
        self._pending: dict[Hashable, Future[T]] = {}

    def _pending_key(self, key: K) -> Hashable:
        return _freeze_cache_key(self.cache_map.cache_key(key))

    def get(self, key: K) -> Future[T] | None:
        pending_key = self._pending_key(key)
        pending = self._pending.get(pending_key)
        if pending is not None:
            if not pending.done():
                return pending
            if pending.cancelled() or pending.exception() is not None:
                self._pending.pop(pending_key, None)
            else:
                return pending

        value = self.cache_map.get(key)
        if value is None:
            return None

        future: Future[T] = self._get_loop().create_future()
        future.set_result(value)
        return future

    def set(self, key: K, value: Future[T]) -> None:
        pending_key = self._pending_key(key)
        if value.done():
            self._pending.pop(pending_key, None)
            self._store_result(key, value)
            return

        self._pending[pending_key] = value

        def _on_done(future: Future[T]) -> None:
            if self._pending.get(pending_key) is not future:
                return
            self._pending.pop(pending_key, None)
            self._store_result(key, future)

        value.add_done_callback(_on_done)

    def _store_result(self, key: K, future: Future[T]) -> None:
        if future.cancelled():
            return
        try:
            result = future.result()
        except BaseException:  # noqa: BLE001
            return
        self.cache_map.set(key, result)

    def delete(self, key: K) -> None:
        pending_key = self._pending_key(key)
        self._pending.pop(pending_key, None)
        with contextlib.suppress(KeyError):
            self.cache_map.delete(key)

    def clear(self) -> None:
        self._pending.clear()
        self.cache_map.clear()


class DefaultCache(AbstractCache[K, T]):
    def __init__(self, cache_key_fn: Callable[[K], Hashable] | None = None) -> None:
        self.cache_key_fn: Callable[[K], Hashable] = (
            cache_key_fn if cache_key_fn is not None else lambda x: x
        )
        self.cache_map: dict[Hashable, Future[T]] = {}

    def get(self, key: K) -> Future[T] | None:
        return self.cache_map.get(self.cache_key_fn(key))

    def set(self, key: K, value: Future[T]) -> None:
        self.cache_map[self.cache_key_fn(key)] = value

    def delete(self, key: K) -> None:
        del self.cache_map[self.cache_key_fn(key)]

    def clear(self) -> None:
        self.cache_map.clear()


class DataLoader(Generic[K, T]):
    batch: Batch[K, T] | None = None
    cache: bool = False
    cache_map: AbstractCache[K, T]

    @overload
    def __init__(
        self,
        # any BaseException is rethrown in 'load', so should be excluded from the T type
        load_fn: Callable[[list[K]], Awaitable[Sequence[T | BaseException]]],
        max_batch_size: int | None = None,
        cache: bool = True,
        loop: AbstractEventLoop | None = None,
        cache_map: AbstractCache[K, T] | AbstractValueCache[K, T] | None = None,
        cache_key_fn: Callable[[K], Hashable] | None = None,
    ) -> None: ...

    # fallback if load_fn is untyped and there's no other info for inference
    @overload
    def __init__(
        self: DataLoader[K, Any],
        load_fn: Callable[[list[K]], Awaitable[list[Any]]],
        max_batch_size: int | None = None,
        cache: bool = True,
        loop: AbstractEventLoop | None = None,
        cache_map: AbstractCache[K, T] | AbstractValueCache[K, T] | None = None,
        cache_key_fn: Callable[[K], Hashable] | None = None,
    ) -> None: ...

    def __init__(  # noqa: PLR0917
        self,
        load_fn: Callable[[list[K]], Awaitable[Sequence[T | BaseException]]],
        max_batch_size: int | None = None,
        cache: bool = True,
        loop: AbstractEventLoop | None = None,
        cache_map: AbstractCache[K, T] | AbstractValueCache[K, T] | None = None,
        cache_key_fn: Callable[[K], Hashable] | None = None,
    ):
        self.load_fn = load_fn
        self.max_batch_size = max_batch_size

        self._loop = loop

        self.cache = cache

        if self.cache:
            if cache_map is None:
                self.cache_map = DefaultCache(cache_key_fn)
            elif isinstance(cache_map, AbstractValueCache):
                self.cache_map = _ValueCacheAdapter(cache_map, lambda: self.loop)
            else:
                self.cache_map = cache_map

    @property
    def loop(self) -> AbstractEventLoop:
        if self._loop is None:
            self._loop = get_event_loop()

        return self._loop

    def load(self, key: K) -> Awaitable[T]:
        if not self.cache:
            uncached = self.loop.create_future()
            get_current_batch(self).add_task(key, uncached)
            return uncached

        return self._load_cached(key)

    def _load_cached(
        self, key: K, waiters: dict[Future[T], Future[T]] | None = None
    ) -> Future[T]:
        cached = self.cache_map.get(key)

        if cached is None or cached.cancelled():
            cached = _CachedFuture(loop=self.loop)
            cached.batch = None
            cached.waiters = {}
            # Cache the future first, so that nothing is loaded if this fails.
            self.cache_map.set(key, cached)
            get_current_batch(self).add_task(key, cached)
        elif cached.done():
            return cached
        elif not isinstance(cached, _CachedFuture):
            # A custom cache can supply a pending future owned by someone else.
            return asyncio.shield(cached)
        elif waiters is not None and cached in waiters:
            return waiters[cached]

        waiter = cached.add_waiter()
        if waiters is not None:
            waiters[cached] = waiter
        return waiter

    def load_many(self, keys: Iterable[K]) -> Awaitable[list[T]]:
        if not self.cache or type(self).load is not DataLoader.load:
            return gather(*map(self.load, keys))

        # Only duplicates in this gather are cancelled together. Key by the
        # cache entry so custom cache keys and unhashable inputs work too.
        waiters: dict[Future[T], Future[T]] = {}
        return gather(*(self._load_cached(key, waiters) for key in keys))

    def clear(self, key: K) -> None:
        if self.cache:
            self.cache_map.delete(key)

    def clear_many(self, keys: Iterable[K]) -> None:
        if self.cache:
            for key in keys:
                self.cache_map.delete(key)

    def clear_all(self) -> None:
        if self.cache:
            self.cache_map.clear()

    def prime(self, key: K, value: T, force: bool = False) -> None:
        self.prime_many({key: value}, force)

    def prime_many(self, data: Mapping[K, T], force: bool = False) -> None:
        # Populate the cache with the specified values
        if self.cache:
            for key, value in data.items():
                cached = self.cache_map.get(key)
                if not cached or cached.cancelled() or force:
                    future: Future = Future(loop=self.loop)
                    future.set_result(value)
                    self.cache_map.set(key, future)

        # For keys that are pending on the current batch, but the
        # batch hasn't started fetching yet: Remove it from the
        # batch and set to the specified value
        if self.batch is not None and not self.batch.dispatched and data:
            batch_updated = False
            if (
                self.cache
                and isinstance(self.cache_map, DefaultCache)
                and type(self.cache_map).get is DefaultCache.get
                and type(self.cache_map).set is DefaultCache.set
            ):
                cache_key_fn = self.cache_map.cache_key_fn
                pending_tasks: dict[Hashable, list[LoaderTask]] = {}
                for task in self.batch.tasks:
                    pending_tasks.setdefault(cache_key_fn(task.key), []).append(task)
                if pending_tasks:
                    primed: dict[Hashable, T] = {}
                    for key, value in data.items():
                        cache_key = cache_key_fn(key)
                        if cache_key in pending_tasks and (
                            force or cache_key not in primed
                        ):
                            primed[cache_key] = value
                    for cache_key, value in primed.items():
                        batch_updated = True
                        for task in pending_tasks[cache_key]:
                            if not task.future.done():
                                task.future.set_result(value)
            else:
                for task in self.batch.tasks:
                    if task.key in data:
                        batch_updated = True
                        if not task.future.done():
                            task.future.set_result(data[task.key])
            if batch_updated:
                self.batch._remove_done_tasks()


def should_create_new_batch(loader: DataLoader, batch: Batch) -> bool:
    return bool(
        batch.dispatched
        or (loader.max_batch_size and len(batch.tasks) >= loader.max_batch_size)
    )


def get_current_batch(loader: DataLoader) -> Batch:
    batch = loader.batch
    if batch is not None and batch.tasks and not should_create_new_batch(loader, batch):
        return batch

    batch = loader.batch = Batch()

    dispatch(loader, batch)

    return batch


def dispatch(loader: DataLoader, batch: Batch) -> None:
    def _schedule() -> None:
        batch._dispatch_task = create_task(dispatch_batch(loader, batch))
        batch._dispatch_task.add_done_callback(
            lambda _: setattr(batch, "_dispatch_task", None)
        )

    loader.loop.call_soon(_schedule)


async def dispatch_batch(loader: DataLoader, batch: Batch) -> None:
    batch.dispatched = True

    keys = [task.key for task in batch.tasks]
    if len(keys) == 0:
        # Ensure batch is not empty
        # Unlikely, but could happen if the tasks are
        # overridden with preset values
        return

    # Skip the batch entirely if no caller is waiting for the results.
    # This avoids calling load_fn (e.g. a database query) for nothing.
    if all(task._is_abandoned for task in batch.tasks):
        batch._abandon()
        return

    # TODO: check if load_fn return an awaitable and it is a list

    try:
        values = await loader.load_fn(keys)
        values = list(values)

        if len(values) != len(batch):
            raise WrongNumberOfResultsReturned(  # noqa: TRY301
                expected=len(batch), received=len(values)
            )

        for task, value in zip(batch.tasks, values, strict=True):
            # Trying to set_result in a cancelled future would raise
            # asyncio.exceptions.InvalidStateError
            if task.future.cancelled():
                continue

            if isinstance(value, BaseException):
                task.future.set_exception(value)
            else:
                task.future.set_result(value)
    except Exception as e:  # noqa: BLE001
        for task in batch.tasks:
            if task.future.cancelled():
                continue
            task.future.set_exception(e)


__all__ = [
    "AbstractCache",
    "AbstractValueCache",
    "Batch",
    "DataLoader",
    "DefaultCache",
    "LoaderTask",
    "dispatch",
    "dispatch_batch",
    "get_current_batch",
    "should_create_new_batch",
]
