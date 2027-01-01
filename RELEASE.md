---
release type: minor
---

This release adds `TemporalResponse.set_cookie` so resolvers using the Sanic,
Django Channels, and Chalice integrations can emit one or more `Set-Cookie`
headers without overwriting entries in `response.headers`.

```python
import strawberry
from strawberry.http.temporal_response import TemporalResponse


@strawberry.type
class Mutation:
    @strawberry.mutation
    def login(self, info: strawberry.Info) -> bool:
        response: TemporalResponse = info.context["response"]
        response.set_cookie("session", "abc", httponly=True, secure=True)
        return True
```
