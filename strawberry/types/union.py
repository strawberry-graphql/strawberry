from __future__ import annotations

import itertools
import sys
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    NoReturn,
    TypeVar,
    cast,
    get_origin,
)

from graphql import GraphQLNamedType, GraphQLObjectType, GraphQLUnionType

from strawberry.annotation import StrawberryAnnotation
from strawberry.exceptions import (
    AmbiguousSpecializationError,
    InvalidTypeForUnionMergeError,
    UnallowedReturnTypeForUnion,
    WrongReturnTypeForUnion,
)
from strawberry.exceptions.handler import should_use_rich_exceptions
from strawberry.types.base import (
    StrawberryOptional,
    StrawberryType,
    get_implemented_type,
    get_specializations,
    has_object_definition,
)
from strawberry.types.cast import get_cast_type_name
from strawberry.types.lazy_type import LazyType

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from graphql import (
        GraphQLAbstractType,
        GraphQLResolveInfo,
        GraphQLType,
        GraphQLTypeResolver,
    )

    from strawberry.schema.types.concrete_type import TypeMap


class StrawberryUnion(StrawberryType):
    # used for better error messages
    _source_file: str | None = None
    _source_line: int | None = None

    def __init__(
        self,
        name: str | None = None,
        type_annotations: tuple[StrawberryAnnotation, ...] = (),
        description: str | None = None,
        directives: Iterable[object] = (),
        print_definition: bool = True,
    ) -> None:
        self.graphql_name = name
        self.type_annotations = type_annotations
        self.description = description
        self.directives = tuple(directives)
        self.print_definition = print_definition
        self._source_file = None
        self._source_line = None
        self.concrete_of: StrawberryUnion | None = None

    def __eq__(self, other: object) -> bool:
        if isinstance(other, StrawberryType):
            if isinstance(other, StrawberryUnion):
                return (
                    self.graphql_name == other.graphql_name
                    and self.type_annotations == other.type_annotations
                    and self.description == other.description
                    and self.print_definition == other.print_definition
                )
            return False

        return super().__eq__(other)

    def __hash__(self) -> int:
        return hash(
            (
                self.graphql_name,
                self.type_annotations,
                self.description,
                self.print_definition,
            )
        )

    def __or__(self, other: StrawberryType | type) -> StrawberryType:
        # TODO: this will be removed in future versions, you should
        # use Annotated[Union[...], strawberry.union(...)] instead

        if other is None:
            # Return the correct notation when using `StrawberryUnion | None`.
            return StrawberryOptional(of_type=self)

        raise InvalidTypeForUnionMergeError(self, other)

    @property
    def types(self) -> tuple[StrawberryType, ...]:
        return tuple(
            cast("StrawberryType", annotation.resolve())
            for annotation in self.type_annotations
        )

    @property
    def type_params(self) -> list[TypeVar]:
        def _get_type_params(type_: StrawberryType) -> list[TypeVar]:
            if isinstance(type_, LazyType):
                type_ = cast("StrawberryType", type_.resolve_type())

            if has_object_definition(type_):
                parameters = getattr(type_, "__parameters__", None)

                return list(parameters) if parameters else []

            return type_.type_params

        # TODO: check if order is important:
        # https://github.com/strawberry-graphql/strawberry/issues/445
        return list(
            set(itertools.chain(*(_get_type_params(type_) for type_ in self.types)))
        )

    @property
    def is_graphql_generic(self) -> bool:
        def _is_generic(type_: object) -> bool:
            if has_object_definition(type_):
                type_ = type_.__strawberry_definition__

            if isinstance(type_, StrawberryType):
                return type_.is_graphql_generic

            return False

        return any(map(_is_generic, self.types))

    def copy_with(
        self, type_var_map: Mapping[str, StrawberryType | type]
    ) -> StrawberryType:
        if not self.is_graphql_generic:
            return self

        new_types = []

        for type_ in self.types:
            new_type: StrawberryType | type = type_

            if has_object_definition(type_):
                type_definition = type_.__strawberry_definition__

                if type_definition.is_graphql_generic:
                    new_type = type_definition.copy_with(type_var_map)
            elif isinstance(type_, StrawberryType) and type_.is_graphql_generic:
                new_type = type_.copy_with(type_var_map)

            new_types.append(new_type)

        new_union = StrawberryUnion(
            type_annotations=tuple(map(StrawberryAnnotation, new_types)),
            description=self.description,
            directives=self.directives,
            print_definition=self.print_definition,
        )
        new_union.concrete_of = self

        return new_union

    def __call__(self, *args: str, **kwargs: Any) -> NoReturn:
        """Do not use.

        Used to bypass
        https://github.com/python/cpython/blob/5efb1a77e75648012f8b52960c8637fc296a5c6d/Lib/typing.py#L148-L149
        """
        raise ValueError("Cannot use union type directly")

    def get_type_resolver(self, type_map: TypeMap) -> GraphQLTypeResolver:
        def _resolve_union_type(
            root: Any, info: GraphQLResolveInfo, type_: GraphQLAbstractType
        ) -> str:
            assert isinstance(type_, GraphQLUnionType)

            # objects cast with `strawberry.cast` resolve to the type they're cast
            # to, as they're usually not instances of it. A cast to none of the
            # union's types (e.g. a cast to an interface) is ignored
            if (
                cast_type_name := get_cast_type_name(
                    root, type_.types, type_map, info.field_name
                )
            ) is not None:
                return cast_type_name

            # If the type given is not an Object type, try resolving using `is_type_of`
            # defined on the union's inner types
            if not has_object_definition(root):
                for inner_type in type_.types:
                    if inner_type.is_type_of is not None and inner_type.is_type_of(
                        root, info
                    ):
                        return inner_type.name

                # Couldn't resolve using `is_type_of`
                raise WrongReturnTypeForUnion(info.field_name, str(type(root)))

            # Find the concrete type that implements the type, the closest one
            # when the object matches several specializations of a generic type.
            # We prioritise checking types named in the Union in case a nested
            # generic object matches against more than one type.
            concrete_type = get_implemented_type(
                root, (type_map[x.name] for x in type_.types)
            ) or get_implemented_type(root, type_map.values())

            return_type: GraphQLType | None = (
                concrete_type.implementation if concrete_type is not None else None
            )

            # If we couldn't resolve from type matching, try using is_type_of
            if return_type is None:
                possible_types: Iterable[GraphQLObjectType] = type_.types

                # the values of an instance of a generic type match none of its
                # specializations in the union, e.g. because they're ORM objects.
                # Their `is_type_of` accepts any instance of the generic type, so
                # it can only decide when there's a single one
                specializations = get_specializations(
                    root, (type_map[x.name] for x in type_.types)
                )

                if specializations is not None:
                    possible_types = [
                        cast("GraphQLObjectType", x.implementation)
                        for x in specializations
                    ]

                    if len(possible_types) > 1:
                        raise AmbiguousSpecializationError(
                            info.field_name,
                            type(root),
                            [x.name for x in possible_types],
                        )

                for inner_type in possible_types:
                    if inner_type.is_type_of is not None and inner_type.is_type_of(
                        root, info
                    ):
                        return inner_type.name

            # Make sure the found type is expected by the Union
            if return_type is None or return_type not in type_.types:
                raise UnallowedReturnTypeForUnion(
                    info.field_name, str(type(root)), set(type_.types)
                )

            assert isinstance(return_type, GraphQLNamedType)

            return return_type.name

        return _resolve_union_type

    @staticmethod
    def is_valid_union_type(type_: object) -> bool:
        # Usual case: Union made of @strawberry.types
        if has_object_definition(type_):
            return True

        # Can't confidently assert that these types are valid/invalid within Unions
        # until full type resolving stage is complete

        ignored_types = (LazyType, TypeVar)

        if isinstance(type_, ignored_types):
            return True

        if isinstance(type_, StrawberryUnion):
            return True

        return get_origin(type_) is Annotated


def union(
    name: str,
    *,
    description: str | None = None,
    directives: Iterable[object] = (),
    print_definition: bool = True,
) -> StrawberryUnion:
    """Creates a new named Union type.

    Args:
        name: The GraphQL name of the Union type.
        description: The GraphQL description of the Union type.
        directives: The directives to attach to the Union type.
        print_definition: Whether the type is printed in the SDL. It stays part of the schema, available to introspection and execution, when it is False.

    Example usages:

    ```python
    import strawberry
    from typing import Annotated


    @strawberry.type
    class A: ...


    @strawberry.type
    class B: ...


    MyUnion = Annotated[A | B, strawberry.union("Name")]
    ```
    """
    strawberry_union = StrawberryUnion(
        name=name,
        description=description,
        directives=directives,
        print_definition=print_definition,
    )

    if should_use_rich_exceptions():
        frame = sys._getframe(1)

        strawberry_union._source_file = frame.f_code.co_filename
        strawberry_union._source_line = frame.f_lineno

        # TODO: here strawberry_union._source_file could be "<string>"
        # (when using future annotations)
        # we should find a better way to handle this

    return strawberry_union


__all__ = ["StrawberryUnion", "union"]
