from collections.abc import Iterable
from typing import Any, Optional

import strawberry
from strawberry import relay
from strawberry.permission import BasePermission, PermissionExtension


class IsOwner(BasePermission):
    message = "Owners only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


@strawberry.type
class Account(relay.Node):
    id: relay.NodeID[int]
    email: str = strawberry.field(permission_classes=[IsOwner])
    # the extension adds the directive of the permission when the field is
    # converted
    phone: str = strawberry.field(extensions=[PermissionExtension([IsOwner()])])
    # the extension gives the field its resolver when the field is converted
    parent: Optional["Account"] = relay.node()

    @strawberry.field
    def masked_email(self) -> str:
        return "***"

    @classmethod
    def resolve_nodes(
        cls,
        *,
        info: strawberry.Info,
        node_ids: Iterable[str],
        required: bool = False,
    ) -> list["Account"]:
        return []
