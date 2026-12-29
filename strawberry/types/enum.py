import contextlib
import dataclasses
from collections.abc import Callable, Iterable, Mapping
from enum import EnumMeta
from typing import Any, Literal, TypeGuard, TypeVar, overload

from strawberry.exceptions import ObjectIsNotAnEnumError
from strawberry.types.base import (
    StrawberryType,
    WithStrawberryDefinition,
    has_strawberry_definition,
)

GraphqlEnumNameFrom = Literal["key", "value"]


@dataclasses.dataclass
class EnumValue:
    name: str
    value: Any
    deprecation_reason: str | None = None
    directives: Iterable[object] = ()
    description: str | None = None
    # Whether the name comes from neither `strawberry.enum_value(name=...)` nor
    # `strawberry.enum(graphql_name_from=...)`, so that the schema can choose it.
    has_default_name: bool = False

    def __post_init__(self) -> None:
        # Directives are read by several consumers (schema construction,
        # federation, the SDL printer), so one-shot iterables are materialized.
        self.directives = tuple(self.directives)


@dataclasses.dataclass
class StrawberryEnumDefinition(StrawberryType):
    wrapped_cls: EnumMeta
    name: str
    values: list[EnumValue]
    description: str | None
    directives: Iterable[object] = ()
    print_definition: bool = True

    def __post_init__(self) -> None:
        self.directives = tuple(self.directives)

    def __hash__(self) -> int:
        # TODO: Is this enough for unique-ness?
        return hash(self.name)

    def get_values(self, default_name_from: GraphqlEnumNameFrom) -> list[EnumValue]:
        """Return the enum values with the names to use in a schema.

        Enums can be shared between schemas with different configurations, so this
        returns copies instead of changing the values of this definition.

        Args:
            default_name_from: Whether values without an explicit name should be
                named after the names (key) or the values of the Python enum.
        """
        if default_name_from == "key":
            return self.values

        return [
            dataclasses.replace(value, name=value.value)
            if value.has_default_name
            else value
            for value in self.values
        ]

    def copy_with(
        self, type_var_map: Mapping[str, StrawberryType | type]
    ) -> StrawberryType | type:
        # enum don't support type parameters, so we can safely return self
        return self

    @property
    def is_graphql_generic(self) -> bool:
        return False

    @property
    def origin(self) -> type:
        return self.wrapped_cls


# TODO: remove duplication of EnumValueDefinition and EnumValue
@dataclasses.dataclass
class EnumValueDefinition:
    value: Any
    graphql_name: str | None = None
    deprecation_reason: str | None = None
    directives: Iterable[object] = ()
    description: str | None = None

    def __int__(self) -> int:
        return self.value


def enum_value(
    value: Any,
    name: str | None = None,
    deprecation_reason: str | None = None,
    directives: Iterable[object] = (),
    description: str | None = None,
) -> EnumValueDefinition:
    """Function to customise an enum value, for example to add a description or deprecation reason.

    Args:
        value: The value of the enum member.
        name: The GraphQL name of the enum member.
        deprecation_reason: The deprecation reason of the enum member,
            setting this will mark the enum member as deprecated.
        directives: The directives to attach to the enum member.
        description: The GraphQL description of the enum member.

    Returns:
        An EnumValueDefinition object that can be used to customise an enum member.

    Example:
    ```python
    from enum import Enum
    import strawberry


    @strawberry.enum
    class MyEnum(Enum):
        FIRST_VALUE = strawberry.enum_value(description="The first value")
        SECOND_VALUE = strawberry.enum_value(description="The second value")
    ```
    """
    return EnumValueDefinition(
        value=value,
        graphql_name=name,
        deprecation_reason=deprecation_reason,
        directives=directives,
        description=description,
    )


EnumType = TypeVar("EnumType", bound=EnumMeta)


@dataclasses.dataclass(frozen=True)
class EnumAnnotation:
    name: str | None = None
    description: str | None = None
    directives: Iterable[object] = ()
    graphql_name_from: GraphqlEnumNameFrom | None = None
    print_definition: bool = True

    def __call__(self, cls: EnumType) -> EnumType:
        return _process_enum(
            cls,
            self.name,
            self.description,
            directives=self.directives,
            graphql_name_from=self.graphql_name_from,
            print_definition=self.print_definition,
        )


def _process_enum(
    cls: EnumType,
    name: str | None = None,
    description: str | None = None,
    directives: Iterable[object] = (),
    graphql_name_from: GraphqlEnumNameFrom | None = None,
    *,
    print_definition: bool = True,
) -> EnumType:
    if not isinstance(cls, EnumMeta):
        raise ObjectIsNotAnEnumError(cls)

    if not name:
        name = cls.__name__

    values = []
    for item in cls:  # type: ignore
        graphql_name = None
        item_value = item.value
        item_name = item.name
        deprecation_reason = None
        item_directives: Iterable[object] = ()
        enum_value_description = None

        if isinstance(item_value, EnumValueDefinition):
            item_directives = item_value.directives
            enum_value_description = item_value.description
            deprecation_reason = item_value.deprecation_reason

            # update _value2member_map_ so that doing `MyEnum.MY_VALUE` and
            # `MyEnum['MY_VALUE']` both work
            # unhashable values are only found by Enum's linear search
            with contextlib.suppress(TypeError):
                cls._value2member_map_[item_value.value] = item
            cls._member_map_[item_name]._value_ = item_value.value

            graphql_name = item_value.graphql_name
            item_value = item_value.value

        has_default_name = not graphql_name and graphql_name_from is None

        if not graphql_name:
            if graphql_name_from is None or graphql_name_from == "key":
                graphql_name = item_name
            elif graphql_name_from == "value":
                graphql_name = item_value
            else:
                raise ValueError(f"Invalid mode: {graphql_name_from}")

        value = EnumValue(
            graphql_name,
            item_value,
            deprecation_reason=deprecation_reason,
            directives=item_directives,
            description=enum_value_description,
            has_default_name=has_default_name,
        )
        values.append(value)

    cls.__strawberry_definition__ = StrawberryEnumDefinition(  # type: ignore
        wrapped_cls=cls,
        name=name,
        values=values,
        description=description,
        directives=directives,
        print_definition=print_definition,
    )

    return cls


@overload
def enum(
    cls: EnumType,
    *,
    name: str | None = None,
    description: str | None = None,
    directives: Iterable[object] = (),
    graphql_name_from: GraphqlEnumNameFrom | None = None,
    print_definition: bool = True,
) -> EnumType: ...


@overload
def enum(
    cls: None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    directives: Iterable[object] = (),
    graphql_name_from: GraphqlEnumNameFrom | None = None,
    print_definition: bool = True,
) -> Callable[[EnumType], EnumType]: ...


def enum(  # noqa: D417
    cls: EnumType | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    directives: Iterable[object] = (),
    graphql_name_from: GraphqlEnumNameFrom | None = None,
    print_definition: bool = True,
) -> EnumType | Callable[[EnumType], EnumType]:
    """Annotates an Enum class a GraphQL enum.

    GraphQL enums only have names, while Python enums have names and values,
    Strawberry will by default use the names of the Python enum as the names of the
    GraphQL enum values. You can use the values instead by using
    `graphql_name_from="value"`, or by setting `enum_graphql_name_from="value"` in
    `StrawberryConfig` to do it for all the enums in a schema.

    Args:
        cls: The Enum class to be annotated.
        name: The name of the GraphQL enum.
        description: The description of the GraphQL enum.
        directives: The directives to attach to the GraphQL enum.
        graphql_name_from: Whether to use the names (key) or values of the Python enums in GraphQL.
            Defaults to the `enum_graphql_name_from` setting of the schema.

    Returns:
        The decorated Enum class.

    Example:
    ```python
    from enum import Enum
    import strawberry


    @strawberry.enum
    class MyEnum(Enum):
        FIRST_VALUE = "first_value"
        SECOND_VALUE = "second_value"
    ```

    The above code will generate the following GraphQL schema:

    ```graphql
    enum MyEnum {
        FIRST_VALUE
        SECOND_VALUE
    }
    ```

    If name is passed, the name of the GraphQL type will be
    the value passed of name instead of the Enum class name.
    """
    wrapper = EnumAnnotation(
        name=name,
        description=description,
        directives=directives,
        graphql_name_from=graphql_name_from,
        print_definition=print_definition,
    )

    if not cls:
        return wrapper

    return wrapper(cls)


WithStrawberryEnumDefinition = WithStrawberryDefinition["StrawberryEnumDefinition"]


def has_enum_definition(obj: Any) -> TypeGuard[type[WithStrawberryEnumDefinition]]:
    if has_strawberry_definition(obj):
        return isinstance(obj.__strawberry_definition__, StrawberryEnumDefinition)

    return False


__all__ = [
    "EnumAnnotation",
    "EnumValue",
    "EnumValueDefinition",
    "StrawberryEnumDefinition",
    "enum",
    "enum_value",
]
