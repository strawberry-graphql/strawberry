from __future__ import annotations

import warnings
from dataclasses import InitVar, dataclass, field
from typing import TYPE_CHECKING, Any, TypedDict

from strawberry.types.info import Info

from .name_converter import NameConverter

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from strawberry.types.scalar import ScalarDefinition


class BatchingConfig(TypedDict):
    max_operations: int


@dataclass
class StrawberryConfig:
    """Configuration for a Strawberry GraphQL schema.

    Attributes:
        auto_camel_case: Whether to automatically convert field names to camelCase.
        name_converter: The name converter to use for type/field names.
        default_resolver: The default resolver function for fields.
        relay_max_results: Maximum results for Relay connections.
        relay_use_legacy_global_id: Use legacy GlobalID format for Relay.
        disable_field_suggestions: Disable field suggestions in error messages.
        info_class: Custom Info class to use.
        enable_experimental_incremental_execution: Enable @defer/@stream support.
        scalar_map: A mapping of types to their scalar definitions. This allows
            any type (including NewType) to be used as a GraphQL scalar with
            proper type checking support.
        batching_config: Configuration for operation batching.
        sort_schema: Sort the GraphQL schema lexicographically, affecting
            both introspection and exported schemas.
    """

    auto_camel_case: InitVar[bool] = None  # pyright: reportGeneralTypeIssues=false
    name_converter: NameConverter = field(default_factory=NameConverter)
    default_resolver: Callable[[Any, str], object] = getattr
    relay_max_results: int = 100
    relay_use_legacy_global_id: bool = False
    disable_field_suggestions: bool = False
    info_class: type[Info] = Info
    enable_experimental_incremental_execution: bool = False
    _unsafe_disable_same_type_validation: bool = False
    scalar_map: Mapping[object, ScalarDefinition] = field(default_factory=dict)
    batching_config: BatchingConfig | None = None
    sort_schema: bool = False

    def __post_init__(
        self,
        auto_camel_case: bool,
    ) -> None:
        if auto_camel_case is not None:
            self.name_converter.auto_camel_case = auto_camel_case

        if not issubclass(self.info_class, Info):
            raise TypeError("`info_class` must be a subclass of strawberry.Info")


_CONFIG_DEPRECATION = (
    "Passing `config=StrawberryConfig(...)` is deprecated and will be removed in "
    "Strawberry 1.0. Pass the options directly to `Schema(...)` instead, e.g. "
    "`Schema(Query, auto_camel_case=False)`. Run "
    "`strawberry upgrade schema-config .` for an automated migration."
)


def normalize_schema_options(
    config: StrawberryConfig | None,
    *,
    auto_camel_case: bool | None = None,
    name_converter: NameConverter | None = None,
    default_resolver: Callable[[Any, str], object] | None = None,
    relay_max_results: int | None = None,
    relay_use_legacy_global_id: bool | None = None,
    disable_field_suggestions: bool | None = None,
    info_class: type[Info] | None = None,
    enable_experimental_incremental_execution: bool | None = None,
    scalar_map: Mapping[object, ScalarDefinition] | None = None,
    max_batch_operations: int | None = None,
    sort_schema: bool | None = None,
) -> StrawberryConfig:
    options: dict[str, Any] = {
        "auto_camel_case": auto_camel_case,
        "name_converter": name_converter,
        "default_resolver": default_resolver,
        "relay_max_results": relay_max_results,
        "relay_use_legacy_global_id": relay_use_legacy_global_id,
        "disable_field_suggestions": disable_field_suggestions,
        "info_class": info_class,
        "enable_experimental_incremental_execution": (
            enable_experimental_incremental_execution
        ),
        "scalar_map": scalar_map,
        "sort_schema": sort_schema,
    }
    provided = {name: value for name, value in options.items() if value is not None}

    if max_batch_operations is not None:
        provided["batching_config"] = BatchingConfig(
            max_operations=max_batch_operations
        )

    if config is not None:
        if provided:
            raise TypeError(
                "Cannot pass `config` together with individual schema options "
                f"({', '.join(sorted(provided))}). Pass the options directly to "
                "`Schema(...)` and drop `config`."
            )

        message = _CONFIG_DEPRECATION
        if config.batching_config is not None:
            max_operations = config.batching_config["max_operations"]
            message += (
                f" `batching_config={{'max_operations': {max_operations}}}` is now "
                f"`max_batch_operations={max_operations}`."
            )

        warnings.warn(message, DeprecationWarning, stacklevel=3)

        return config

    return StrawberryConfig(**provided)


__all__ = ["StrawberryConfig", "normalize_schema_options"]
