import inspect
import weakref
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NewType,
    Optional,
    Union,
    cast,
)

from graphql import GraphQLError, GraphQLUnionType, Undefined

from strawberry.annotation import StrawberryAnnotation
from strawberry.exceptions import WrongReturnTypeForUnion
from strawberry.printer import print_schema
from strawberry.schema import Schema as BaseSchema
from strawberry.schema.config import StrawberryConfig
from strawberry.schema.name_converter import NameConverter
from strawberry.types.base import (
    StrawberryContainer,
    StrawberryObjectDefinition,
    WithStrawberryObjectDefinition,
    check_is_not_undecorated_subclass,
    get_object_definition,
    has_object_definition,
)
from strawberry.types.info import Info
from strawberry.types.scalar import ScalarDefinition, ScalarWrapper, scalar
from strawberry.types.union import StrawberryUnion
from strawberry.utils.inspect import get_func_args

from .schema_directive import StrawberryFederationSchemaDirective
from .versions import format_version, parse_version

if TYPE_CHECKING:
    from graphql import (
        GraphQLAbstractType,
        GraphQLResolveInfo,
        GraphQLTypeResolver,
    )
    from graphql.execution import Executor as GraphQLExecutionContext
    from graphql.pyutils import AwaitableOrValue

    from strawberry.extensions import SchemaExtension
    from strawberry.federation.schema_directives import ComposeDirective
    from strawberry.schema.exception_handlers import ExceptionHandler
    from strawberry.schema.types.concrete_type import TypeMap
    from strawberry.schema_directive import StrawberrySchemaDirective
    from strawberry.types.enum import StrawberryEnumDefinition
    from strawberry.types.field import StrawberryField


FederationAny = NewType("FederationAny", object)
"""Represents the _Any scalar type used in federation entity resolution."""


class Schema(BaseSchema):
    def __init__(  # noqa: PLR0917
        self,
        query: type | None = None,
        mutation: type | None = None,
        subscription: type | None = None,
        # TODO: we should update directives' type in the main schema
        directives: Iterable[type] = (),
        types: Iterable[type] = (),
        extensions: Iterable[
            type["SchemaExtension"] | Callable[[], "SchemaExtension"]
        ] = (),
        execution_context_class: type["GraphQLExecutionContext"] | None = None,
        config: Optional["StrawberryConfig"] = None,
        scalar_overrides: dict[object, Union[type, "ScalarWrapper", "ScalarDefinition"]]
        | None = None,
        schema_directives: Iterable[object] = (),
        federation_version: Literal[
            "2.0",
            "2.1",
            "2.2",
            "2.3",
            "2.4",
            "2.5",
            "2.6",
            "2.7",
            "2.8",
            "2.9",
            "2.10",
            "2.11",
        ] = "2.11",
        exception_handlers: Iterable["ExceptionHandler[Any]"] = (),
    ) -> None:
        # Convert version string (e.g., "2.5") to version tuple (e.g., (2, 5))
        self.federation_version = parse_version(federation_version)
        self._entity_type_hints: dict[int, defaultdict[int, deque[str]]] = {}

        config = config or StrawberryConfig()

        query = self._get_federation_query_type(
            query, mutation, subscription, types, config.name_converter
        )

        # Add FederationAny to types so it appears in the schema
        types = [*types, FederationAny]

        # _Any belongs to Federation's entity resolver rather than a directive,
        # so this schema installs its scalar mapping. Directive support types
        # such as _FieldSet carry their definitions on the annotations themselves;
        # that lets both Schema classes register attached Federation directives.
        federation_scalar_overrides: dict[
            object, type | ScalarDefinition | ScalarWrapper
        ] = {
            FederationAny: scalar(
                name="_Any", serialize=lambda v: v, parse_value=lambda v: v
            ),
        }
        if scalar_overrides:
            federation_scalar_overrides.update(scalar_overrides)

        super().__init__(
            query=query,
            mutation=mutation,
            subscription=subscription,
            directives=directives,  # type: ignore
            types=types,
            extensions=extensions,
            execution_context_class=execution_context_class,
            config=config,
            scalar_overrides=federation_scalar_overrides,
            schema_directives=schema_directives,
            exception_handlers=exception_handlers,
        )

    def _get_federation_query_type(
        self,
        query: type[WithStrawberryObjectDefinition] | None,
        mutation: type[WithStrawberryObjectDefinition] | None,
        subscription: type[WithStrawberryObjectDefinition] | None,
        additional_types: Iterable[type[WithStrawberryObjectDefinition]],
        name_converter: NameConverter,
    ) -> type:
        """Returns a new query type that includes the _service field.

        If the query type is provided, it will be used as the base for the new
        query type. Otherwise, a new query type will be created.

        Federation needs the following two fields to be present in the query type:
        - _service: This field is used by the gateway to query for the capabilities
            of the federated service.
        - _entities: This field is used by the gateway to query for the entities
            that are part of the federated service.

        The _service field is added by default, but the _entities field is only
        added if the schema contains an entity type. If the query type already
        defines one of these fields, its own field is used instead.
        """
        import strawberry
        from strawberry.tools.create_type import create_type

        @strawberry.type(name="_Service")
        class Service:
            sdl: str = strawberry.field(
                resolver=lambda: print_schema(self),
            )

        @strawberry.field(name="_service")
        def _service() -> Service:
            return Service()

        fields: list[StrawberryField] = [_service]

        entity_type = _get_entity_type(
            query,
            mutation,
            subscription,
            additional_types,
            entity_type_hints=self._entity_type_hints,
        )

        if entity_type:
            self.entities_resolver.__annotations__["return"] = list[
                entity_type | None  # type: ignore
            ]

            entities_field = cast(
                "StrawberryField",
                strawberry.field(name="_entities", resolver=self.entities_resolver),
            )
            entities_field.python_name = "_entities"

            fields.insert(0, entities_field)

        if query is None:
            return create_type(name="Query", fields=fields)

        # The query type is subclassed below, so the base schema can't tell if it
        # was decorated
        check_is_not_undecorated_subclass(query)

        query_definition = query.__strawberry_definition__
        query_field_names = {
            name_converter.from_field(field) for field in query_definition.fields
        }
        fields = [
            field
            for field in fields
            if name_converter.from_field(field) not in query_field_names
        ]

        # Subclassing merges fields by Python name, so the federation fields
        # need Python names that don't shadow any of the query type's fields
        query_python_names = {field.python_name for field in query_definition.fields}

        for field in fields:
            while field.python_name in query_python_names:
                field.python_name = f"_{field.python_name}"

        bases: tuple[type, ...] = (query,)

        if fields:
            bases = (create_type(name="Query", fields=fields), query)

        # Subclassing merges the fields, but the type's description, directives
        # and extend flag have to be passed on, or they'd be lost
        return strawberry.type(
            type("Query", bases, {}),
            description=query_definition.description,
            directives=query_definition.directives,
            extend=query_definition.extend,
        )

    def _record_entity_type_hint(
        self,
        raw_info: "GraphQLResolveInfo",
        obj: Any,
        type_name: str,
    ) -> None:
        info_id = id(raw_info)
        bucket = self._entity_type_hints.get(info_id)
        if bucket is None:
            bucket = defaultdict(deque)
            self._entity_type_hints[info_id] = bucket
        bucket[id(obj)].append(type_name)

    async def _resolve_async_entity(
        self,
        awaitable: Awaitable[Any],
        raw_info: "GraphQLResolveInfo",
        type_name: str,
    ) -> Any:
        resolved = await awaitable
        if (
            resolved is not None
            and resolved is not Undefined
            and not isinstance(resolved, Exception)
            and not has_object_definition(resolved)
        ):
            self._record_entity_type_hint(raw_info, resolved, type_name)
        return resolved

    def entities_resolver(
        self, info: Info, representations: list[FederationAny]
    ) -> list[FederationAny]:
        results = _EntityResults()
        sync_hints: list[tuple[Any, str]] = []
        # Clear any stale bucket if Python reused id(raw_info) from an aborted execution
        self._entity_type_hints.pop(id(info._raw_info), None)

        for index, representation in enumerate(representations):
            type_name = representation.pop("__typename")  # type: ignore[attr-defined]
            type_ = self.schema_converter.type_map[type_name]

            definition = cast("StrawberryObjectDefinition", type_.definition)

            if hasattr(definition.origin, "resolve_reference"):
                resolve_reference = definition.origin.resolve_reference

                func_args = get_func_args(resolve_reference)
                kwargs = representation

                # TODO: use the same logic we use for other resolvers
                if "info" in func_args:
                    kwargs["info"] = info  # type: ignore[index]

                try:
                    result = resolve_reference(**kwargs)  # type: ignore[arg-type]
                except Exception as e:  # noqa: BLE001
                    result = e
                else:
                    if inspect.isawaitable(result):
                        result = self._resolve_async_entity(
                            result, info._raw_info, type_name
                        )
                    elif (
                        result is not None
                        and result is not Undefined
                        and not isinstance(result, Exception)
                        and not has_object_definition(result)
                    ):
                        sync_hints.append((result, type_name))
            else:
                from strawberry.types.arguments import convert_argument

                config = info.schema.config
                scalar_registry = info.schema.schema_converter.scalar_registry

                try:
                    result = convert_argument(
                        representation,
                        type_=definition.origin,
                        scalar_registry=scalar_registry,
                        config=config,
                        info=info,
                        path=("representations", index),
                    )
                except GraphQLError as error:
                    # e.g. raised on purpose by input types that validate their
                    # value, so the client gets the reason
                    result = error
                except Exception:  # noqa: BLE001
                    result = TypeError(f"Unable to resolve reference for {type_name}")

            results.append(result)

        if sync_hints:
            for obj, type_name in sync_hints:
                self._record_entity_type_hint(info._raw_info, obj, type_name)
            weakref.finalize(
                results, self._entity_type_hints.pop, id(info._raw_info), None
            )

        return results

    @property
    def schema_directives_in_use(self) -> list[object]:
        # Federation needs this list to generate @link and @composeDirective
        # applications before the GraphQLSchema exists. The base collector tracks
        # it while traversing the same definitions used for schema construction,
        # including argument and nested input definitions that the old post-build
        # GraphQL type-map scan could not see.
        return self._schema_directives_in_use

    def _add_link_for_composed_directive(
        self,
        directive: "StrawberrySchemaDirective",
        directive_by_url: Mapping[str, set[str]],
    ) -> None:
        if not isinstance(directive, StrawberryFederationSchemaDirective):
            return

        if not directive.compose_options:
            return

        import_url = directive.compose_options.import_url
        name = self.config.name_converter.from_directive(directive)

        # import url is required by Apollo Federation, this might change in
        # future to be optional, so for now, when it is not passed we
        # define a mock one. The URL isn't used for validation anyway.
        if import_url is None:
            import_url = f"https://directives.strawberry.rocks/{name}/v0.1"

        directive_by_url[import_url].add(f"@{name}")

    def _add_link_for_federation_directive(
        self,
        directive: object,
        directive_by_url: Mapping[str, set[str]],
    ) -> None:
        from .schema_directives import FederationDirective

        if not isinstance(directive, FederationDirective):
            return

        # Use the schema's federation version to construct the URL
        url = f"https://specs.apollo.dev/federation/{format_version(self.federation_version)}"
        name = directive.imported_from.name
        directive_by_url[url].add(f"@{name}")

    def _add_link_directives(
        self, additional_directives: Iterable[object] | None = None
    ) -> None:
        from .schema_directives import Link

        directive_by_url: defaultdict[str, set[str]] = defaultdict(set)

        additional_directives = list(additional_directives or ())

        for directive in self.schema_directives_in_use + additional_directives:
            definition = directive.__strawberry_directive__  # type: ignore

            self._add_link_for_composed_directive(definition, directive_by_url)
            self._add_link_for_federation_directive(directive, directive_by_url)

        link_directives: list[object] = [
            Link(
                url=url,
                import_=sorted(directives),  # type: ignore[arg-type]
            )
            for url, directives in directive_by_url.items()
        ]

        self.schema_directives = self.schema_directives + link_directives

    def _add_compose_directives(self) -> list["ComposeDirective"]:
        from .schema_directives import ComposeDirective

        compose_directives: list[ComposeDirective] = []
        composed_names: set[str] = set()

        for directive in self.schema_directives_in_use:
            definition = directive.__strawberry_directive__  # type: ignore

            is_federation_schema_directive = isinstance(
                definition, StrawberryFederationSchemaDirective
            )

            if is_federation_schema_directive and definition.compose_options:
                name = self.config.name_converter.from_directive(definition)

                # schema_directives_in_use has one entry per application, but
                # each directive only needs to be composed once
                if name in composed_names:
                    continue

                composed_names.add(name)
                compose_directives.append(
                    ComposeDirective(
                        name=f"@{name}",
                    )
                )

        self.schema_directives = self.schema_directives + compose_directives

        return compose_directives

    def _validate_directive_compatibility(self) -> None:
        """Validate that all federation directives are compatible with the schema's federation version."""
        from .schema_directives import FederationDirective
        from .versions import format_version

        for directive in self.schema_directives_in_use:
            if isinstance(directive, FederationDirective) and hasattr(
                directive.__class__, "minimum_version"
            ):
                min_version = directive.__class__.minimum_version
                if self.federation_version < min_version:
                    raise ValueError(
                        f"Directive @{directive.imported_from.name} requires "
                        f"federation version {format_version(min_version)} or higher, "
                        f"but schema uses version {format_version(self.federation_version)}"
                    )

    def _warn_for_federation_directives(self) -> None:
        # this is used in the main schema to raise if there's a directive
        # that's for federation, but in this class we don't want to warn,
        # since it is expected to have federation directives

        pass

    def _prepare_schema_directives(self) -> None:
        # This hook runs inside the base collector, before GraphQLSchema is built.
        # Generated directives are therefore included in that single schema
        # construction and in the validation of the schema that will be served.
        self._validate_directive_compatibility()
        composed_directives = self._add_compose_directives()
        self._add_link_directives(composed_directives)


class _EntityResults(list[Any]):
    """List subclass supporting weakref finalization for entity type hints."""


class _EntityUnion(StrawberryUnion):
    def __init__(
        self,
        name: str,
        type_annotations: tuple[StrawberryAnnotation, ...],
        entity_type_hints: dict[int, defaultdict[int, deque[str]]],
    ) -> None:
        super().__init__(name=name, type_annotations=type_annotations)
        self._entity_type_hints = entity_type_hints

    def get_type_resolver(self, type_map: "TypeMap") -> "GraphQLTypeResolver":
        base_resolver = super().get_type_resolver(type_map)

        def _resolve_entity_type(
            root: Any, info: "GraphQLResolveInfo", type_: "GraphQLAbstractType"
        ) -> "AwaitableOrValue[str | None]":
            info_id = id(info)
            obj_id = id(root)
            hint: str | None = None
            bucket = self._entity_type_hints.get(info_id)
            if bucket is not None:
                hints = bucket.get(obj_id)
                if hints:
                    hint = hints.popleft()
                    if not hints:
                        del bucket[obj_id]
                if not bucket:
                    del self._entity_type_hints[info_id]

            try:
                return base_resolver(root, info, type_)
            except WrongReturnTypeForUnion:
                if hint is not None and isinstance(type_, GraphQLUnionType):
                    target_type = next(
                        (
                            inner_type
                            for inner_type in type_.types
                            if inner_type.name == hint
                        ),
                        None,
                    )
                    # Only fall back when the target entity did not explicitly reject root via is_type_of
                    if target_type is not None and target_type.is_type_of is None:
                        return hint
                raise

        return _resolve_entity_type


def _get_entity_type(
    query: type[WithStrawberryObjectDefinition] | None,
    mutation: type[WithStrawberryObjectDefinition] | None,
    subscription: type[WithStrawberryObjectDefinition] | None,
    additional_types: Iterable[type[WithStrawberryObjectDefinition]],
    entity_type_hints: dict[int, defaultdict[int, deque[str]]],
) -> StrawberryUnion | None:
    # recursively iterate over the schema to find all types annotated with @key
    # if no types are annotated with @key, then the _Entity union and Query._entities
    # field should not be added to the schema

    entity_types = set()

    # need a stack to keep track of the types we need to visit
    stack: list[Any] = [query, mutation, subscription, *additional_types]

    seen = set()

    while stack:
        type_ = stack.pop()

        if type_ is None:
            continue

        while isinstance(type_, StrawberryContainer):
            type_ = type_.of_type

        type_definition = get_object_definition(type_, strict=False)

        if type_definition is None:
            continue

        if type_definition.is_object_type and _has_federation_keys(type_definition):
            entity_types.add(type_)

        for field in type_definition.fields:
            if field.type and field.type in seen:
                continue

            seen.add(field.type)
            stack.append(field.type)

    if not entity_types:
        return None

    sorted_types = sorted(entity_types, key=lambda t: t.__strawberry_definition__.name)

    return _EntityUnion(
        "_Entity",
        type_annotations=tuple(StrawberryAnnotation(type_) for type_ in sorted_types),
        entity_type_hints=entity_type_hints,
    )


def _is_key(directive: Any) -> bool:
    from .schema_directives import Key

    return isinstance(directive, Key)


def _has_federation_keys(
    definition: Union[
        StrawberryObjectDefinition,
        "ScalarDefinition",
        "StrawberryEnumDefinition",
        "StrawberryUnion",
    ],
) -> bool:
    if isinstance(definition, StrawberryObjectDefinition):
        return any(_is_key(directive) for directive in definition.directives or [])

    return False


__all__ = ["Schema"]
