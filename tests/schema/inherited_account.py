from __future__ import annotations

import strawberry

HiddenStr = str


@strawberry.type
class BaseAccount:
    name: HiddenStr
    secret: HiddenStr
