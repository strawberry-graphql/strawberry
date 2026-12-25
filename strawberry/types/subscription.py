from collections.abc import AsyncGenerator
from typing import TypeAlias, TypeVar

T = TypeVar("T")

SubscriptionResult: TypeAlias = AsyncGenerator[T, None]
"""The result of a subscription resolver.

Subscriptions return an async generator, so their return annotation is
normally written as ``AsyncGenerator[T, None]``. ``SubscriptionResult[T]`` is
a shorthand for that, and can be used anywhere an async generator annotation
is accepted:

Example:

```python
import strawberry


@strawberry.type
class Subscription:
    @strawberry.subscription
    async def count(self, target: int = 100) -> strawberry.SubscriptionResult[int]:
        for i in range(target):
            yield i
```
"""
