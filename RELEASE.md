---
release type: minor
---

This release fixes `DataLoader` requests that could never complete, and stops
cancelling every caller of a cached key when only one of them is cancelled.

graphql-core 3.3 cancels the sibling resolvers of a field that fails in a
non-null position. That cancellation caused these problems with `DataLoader`:

- When every load of a batch was cancelled before the batch was dispatched,
  later loads joined that abandoned batch and never resolved, so the request
  never answered.
- Callers loading the same key shared a single future, so cancelling one of
  them made all the others raise `CancelledError`, which then failed the whole
  request. graphql-core 3.2 didn't cancel those resolvers, it let them finish
  and discarded their results, so this only showed up after upgrading to
  graphql-core 3.3.
- Cancelling a batch with thousands of pending loads blocked the event loop
  for seconds, as each cancelled load scanned the whole batch.

While a key is loading, each `load` call now gets its own future: cancelling it
no longer affects other callers, and the load of a key is cancelled only once
all of its callers are. As before, when all callers of a batch are cancelled,
the batch load function is skipped or cancelled.

Note that `loader.load(key)` called twice for a key that is still loading now
returns two different awaitables, both resolving to the same value. Once the key
is loaded, `load` returns the cached future, which can't be cancelled anymore.
As each call has its own awaitable, one that is never awaited (e.g. to prefetch
a key) keeps the load of its key going even if all other callers are cancelled,
and if the load fails, asyncio reports its exception as never retrieved, like
for any other future that is never awaited.

Thanks to @rcybulski1122012 for the per-caller futures and the fix for loads
that never resolved.
