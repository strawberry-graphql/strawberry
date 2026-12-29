---
release type: patch
---

This release fixes Strawberry on Python 3.16, where `import strawberry` failed
with an `ImportError` because `asyncio.iscoroutinefunction` was removed, and the
aiohttp integration failed with an `AttributeError` because
`asyncio.coroutines._is_coroutine` was removed.

Extension hooks now use `inspect.iscoroutinefunction`, and the aiohttp
`GraphQLView` is marked with `inspect.markcoroutinefunction` on Python 3.12+. On
Python 3.14 and 3.15 this also removes the `asyncio.iscoroutinefunction`
deprecation warning from async extension hooks and the "Bare functions are
deprecated" warning that aiohttp 3.14 raised when registering the view.
Resolving lazy annotations no longer triggers the `ast.Index` deprecation
warning added in Python 3.16.
