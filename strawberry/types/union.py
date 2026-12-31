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

from graphql import GraphQLNamedType, GraphQLUnionType

from strawberry.annotation import StrawberryAnnotation
from strawberry.exceptions import (
    InvalidTypeForUnionMergeError,
    UnallowedReturnTypeForUnion,
    WrongReturnTypeForUnion,
)
from strawberry.exceptions.handler import should_use_rich_exceptions
from strawberry.types.base import (
    StrawberryOptional,
    StrawberryType,
    copy_object_type_with,
    get_implemented_type,
    get_object_definition,
    has_object_definition,
    resolve_specialization,
)
from strawberry.types.cast import get_cast_type_name
from strawberry.types.lazy_type import LazyType

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from graphql import (
        GraphQLAbstractType,
        GraphQLResolveInfo,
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
                    new_type = copy_object_type_with(type_, type_var_map)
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

            definition = get_object_definition(root)
            if definition is not None and definition.is_graphql_generic:
                name = resolve_specialization(
                    root, [type_map[t.name] for t in type_.types], info
                )
                if name is not None:
                    return name
            else:
                concrete = None
                if definition is not None:
                    members = (type_map[t.name] for t in type_.types)
                    concrete = get_implemented_type(
                        root, itertools.chain(members, type_map.values())
                    )

                if concrete is None:
                    for member in type_.types:
                        if member.is_type_of is not None and member.is_type_of(
                            root, info
                        ):
                            return member.name
                elif concrete.implementation in type_.types:
                    assert isinstance(concrete.implementation, GraphQLNamedType)
                    return concrete.implementation.name

            if definition is None:
                raise WrongReturnTypeForUnion(info.field_name, str(type(root)))

            raise UnallowedReturnTypeForUnion(
                info.field_name, str(type(root)), set(type_.types)
            )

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
