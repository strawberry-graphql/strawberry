from __future__ import annotations

import abc
import inspect
from functools import cached_property
from inspect import iscoroutinefunction
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
)

from strawberry.exceptions import (
    PermissionReturnedAwaitableInSyncContextError,
    PermissionReturnedNonBooleanError,
    StrawberryGraphQLError,
)
from strawberry.exceptions.permission_fail_silently_requires_optional import (
    PermissionFailSilentlyRequiresOptionalError,
)
from strawberry.extensions import FieldExtension
from strawberry.schema_directive import Location, StrawberrySchemaDirective
from strawberry.types.base import StrawberryList, StrawberryOptional
from strawberry.utils.await_maybe import await_maybe

if TYPE_CHECKING:
    from collections.abc import Awaitable

    from graphql import GraphQLError, GraphQLErrorExtensions

    from strawberry.extensions.field_extension import (
        AsyncExtensionResolver,
        SyncExtensionResolver,
    )
    from strawberry.types import Info
    from strawberry.types.field import StrawberryField


class BasePermission(abc.ABC):
    """Base class for permissions. All permissions should inherit from this class.

    Example:

    ```python
    from strawberry.permission import BasePermission


    class IsAuthenticated(BasePermission):
        message = "User is not authenticated"

        def has_permission(self, source, info, **kwargs):
            return info.context["user"].is_authenticated
    ```
    """

    message: str | None = None

    error_extensions: GraphQLErrorExtensions | None = None

    error_class: type[GraphQLError] = StrawberryGraphQLError

    _schema_directive: ClassVar[object | None] = None
    _auto_schema_directive: ClassVar[object]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)

        # Every instance of one permission class must use the same directive
        # definition; otherwise two uses look like conflicting definitions with
        # the same GraphQL name during schema collection. Build it when the
        # permission subclass is created rather than lazily, which also avoids
        # concurrent schema construction racing to create two definitions. Keep
        # it separate from `_schema_directive` so instance, class, and inherited
        # overrides work.
        class AutoDirective:
            __strawberry_directive__ = StrawberrySchemaDirective(
                cls.__name__,
                cls.__name__,
                [Location.FIELD_DEFINITION],
                [],
            )

        # Without this metadata a collision would report the local
        # `AutoDirective` class twice. Make diagnostics point to the permission
        # classes that users can actually rename.
        AutoDirective.__name__ = cls.__name__
        AutoDirective.__qualname__ = cls.__qualname__
        AutoDirective.__module__ = cls.__module__
        cls._auto_schema_directive = AutoDirective()

    @abc.abstractmethod
    def has_permission(
        self, source: Any, info: Info, **kwargs: Any
    ) -> bool | Awaitable[bool]:
        """Check if the permission should be accepted.

        This method should be overridden by the subclasses.
        """
        raise NotImplementedError(
            "Permission classes should override has_permission method"
        )

    def on_unauthorized(self) -> None:
        """Default error raising for permissions.

        This method can be overridden to customize the error raised when the permission is not granted.

        Example:

        ```python
        from strawberry.permission import BasePermission


        class CustomPermissionError(PermissionError):
            pass


        class IsAuthenticated(BasePermission):
            message = "User is not authenticated"

            def has_permission(self, source, info, **kwargs):
                return info.context["user"].is_authenticated

            def on_unauthorized(self) -> None:
                raise CustomPermissionError(self.message)
        ```
        """
        # Instantiate error class
        error = self.error_class(self.message or "")

        if self.error_extensions:
            # Add our extensions to the error
            if not error.extensions:
                error.extensions = {}
            error.extensions.update(self.error_extensions)

        raise error

    @property
    def schema_directive(self) -> object:
        return self._schema_directive or self._auto_schema_directive


class PermissionExtension(FieldExtension):
    """Handles permissions for a field.

    Instantiate this as a field extension with all of the permissions you want to apply.

    Note:
        Currently, this is automatically added to the field, when using field.permission_classes

    This is deprecated behaviour, please manually add the extension to field.extensions
    """

    def __init__(
        self,
        permissions: list[BasePermission],
        use_directives: bool = True,
        fail_silently: bool = False,
    ) -> None:
        """Initialize the permission extension.

        Args:
            permissions: List of permissions to apply.
            fail_silently: If True, return None or [] instead of raising an exception.
                This is only valid for optional or list fields.
            use_directives: If True, add schema directives to the field.
        """
        self.permissions = permissions
        self.fail_silently = fail_silently
        self.return_empty_list = False
        self.use_directives = use_directives

    def apply(self, field: StrawberryField) -> None:
        """Applies all of the permission directives (deduped) to the schema and sets up silent permissions."""
        if self.use_directives:
            permission_directives = [
                perm.schema_directive
                for perm in self.permissions
                if perm.schema_directive
            ]
            # Iteration, because we want to keep order
            for perm_directive in permission_directives:
                # Dedupe multiple directives
                if perm_directive in field.directives:
                    continue
                field.directives.append(perm_directive)
        # We can only fail silently if the field is optional or a list
        if self.fail_silently:
            if isinstance(field.type, StrawberryOptional):
                if isinstance(field.type.of_type, StrawberryList):
                    self.return_empty_list = True
            elif isinstance(field.type, StrawberryList):
                self.return_empty_list = True
            else:
                raise PermissionFailSilentlyRequiresOptionalError(field)

    def _on_unauthorized(
        self, permission: BasePermission, info: Info | None = None
    ) -> Any:
        if self.fail_silently:
            if info is not None:
                field_type = info.return_type
                if isinstance(field_type, StrawberryOptional):
                    field_type = field_type.of_type
                return [] if isinstance(field_type, StrawberryList) else None
            return [] if self.return_empty_list else None
        return permission.on_unauthorized()

    def resolve(
        self,
        next_: SyncExtensionResolver,
        source: Any,
        info: Info,
        **kwargs: dict[str, Any],
    ) -> Any:
        """Checks if the permission should be accepted and raises an exception if not."""
        for permission in self.permissions:
            has_permission = permission.has_permission(source, info, **kwargs)

            # A permission whose `has_permission` returns an awaitable (e.g. a
            # plain `def` returning a coroutine) cannot be resolved here: the
            # awaitable is truthy regardless of what it resolves to, so trusting
            # it would silently grant access. `supports_sync` only detects
            # `async def` via `iscoroutinefunction`, so this case reaches the
            # sync path. Fail closed instead of leaking the field.
            if inspect.isawaitable(has_permission):
                # Close the coroutine so we don't leak a "coroutine was never
                # awaited" warning on top of the error we are about to raise.
                if inspect.iscoroutine(has_permission):
                    has_permission.close()

                raise PermissionReturnedAwaitableInSyncContextError(permission)

            # Only a real boolean decides access. Anything else, such as the
            # truthy async generator returned by an `async def` that `yield`s,
            # is rejected rather than evaluated for truthiness.
            if not isinstance(has_permission, bool):
                raise PermissionReturnedNonBooleanError(permission, has_permission)

            if not has_permission:
                return self._on_unauthorized(permission, info)

        return next_(source, info, **kwargs)

    async def resolve_async(
        self,
        next_: AsyncExtensionResolver,
        source: Any,
        info: Info,
        **kwargs: dict[str, Any],
    ) -> Any:
        for permission in self.permissions:
            has_permission = await await_maybe(
                permission.has_permission(source, info, **kwargs)
            )

            if not isinstance(has_permission, bool):
                # e.g. an `async def` returning a coroutine; close it so it
                # doesn't also warn about never being awaited.
                if inspect.iscoroutine(has_permission):
                    has_permission.close()

                raise PermissionReturnedNonBooleanError(permission, has_permission)

            if not has_permission:
                return self._on_unauthorized(permission, info)
        next = next_(source, info, **kwargs)
        if inspect.isasyncgen(next):
            return next
        return await next

    @cached_property
    def supports_sync(self) -> bool:
        """Whether this extension can be resolved synchronously or not.

        The Permission extension always supports async checking using await_maybe,
        but only supports sync checking if there are no async permissions.
        """
        async_permissions = [
            True
            for permission in self.permissions
            if iscoroutinefunction(permission.has_permission)
        ]
        return len(async_permissions) == 0


__all__ = [
    "BasePermission",
    "PermissionExtension",
]
