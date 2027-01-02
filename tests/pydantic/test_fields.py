import subprocess
import sys
import textwrap
import warnings
from typing import Annotated, Any, Generic, Optional, TypeVar, Union

import pydantic
import pytest
from inline_snapshot import snapshot

import strawberry
from strawberry.exceptions import (
    GuardedFieldOverrideError,
    InvalidStrawberryFieldAnnotationError,
    MultipleStrawberryFieldsError,
    UndecoratedSubclassError,
)
from strawberry.permission import PermissionExtension
from strawberry.pydantic.exceptions import (
    MisplacedFieldError,
    UnregisteredPydanticTypeError,
)
from strawberry.scalars import JSON
from strawberry.schema_directive import Location
from strawberry.types.base import get_object_definition


@pytest.mark.parametrize(
    "annotation", ["Book", "list[Book]", "Book | None", "list[Book | None] | None"]
)
@pytest.mark.parametrize("preload", [False, True])
@pytest.mark.parametrize("mapped", [False, True])
def test_regular_fields_diagnose_unregistered_models(annotation, preload, mapped):
    # Each invocation starts without the optional integration, unlike the test
    # process itself. Import order must not determine schema diagnostics.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            textwrap.dedent(f"""
            import sys
            import pydantic
            import strawberry
            from strawberry.schema.config import StrawberryConfig

            assert "strawberry.pydantic" not in sys.modules
            if {preload!r}:
                import strawberry.pydantic

            class Book(pydantic.BaseModel):
                title: str

            @strawberry.type
            class Query:
                @strawberry.field
                def book(self) -> {annotation}:
                    raise NotImplementedError

            if {mapped!r}:
                schema = strawberry.Schema(
                    query=Query,
                    config=StrawberryConfig(scalar_map={{
                        Book: strawberry.scalar(name="BookScalar", serialize=lambda book: book.title)
                    }}),
                )
                assert "BookScalar" in str(schema)
            else:
                try:
                    strawberry.Schema(query=Query)
                except Exception as error:
                    from strawberry.pydantic.exceptions import UnregisteredPydanticTypeError
                    assert isinstance(error, UnregisteredPydanticTypeError), repr(error)
                    assert error.cls is Query
                    assert error.type is Book
                    assert error.field_name == "book"
                    assert "@strawberry.pydantic.type" in str(error)
                else:
                    raise AssertionError("Schema accepted an undecorated model")
        """),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_regular_fields_do_not_gain_pydantic_scalar_fallbacks():
    @strawberry.type
    class Query:
        url: pydantic.AnyUrl

    with pytest.raises(TypeError, match="Unexpected type"):
        strawberry.Schema(query=Query)


def test_regular_schema_does_not_import_pydantic():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            textwrap.dedent("""
            import sys
            import strawberry

            @strawberry.type
            class Query:
                hello: str

            strawberry.Schema(query=Query)
            assert "pydantic" not in sys.modules
            assert "strawberry.pydantic" not in sys.modules
        """),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_pydantic_field_descriptions():
    """Test that Pydantic field descriptions are preserved."""

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        age: Annotated[int, pydantic.Field(description="The user's age")]
        name: Annotated[str, pydantic.Field(description="The user's name")]

    definition = get_object_definition(User, strict=True)

    age_field = next(f for f in definition.fields if f.python_name == "age")
    name_field = next(f for f in definition.fields if f.python_name == "name")

    assert age_field.description == "The user's age"
    assert name_field.description == "The user's name"


def test_pydantic_field_aliases():
    """Test that Pydantic field aliases aren't used as GraphQL names."""

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        age: Annotated[int, pydantic.Field(alias="userAge")]
        name: Annotated[str, pydantic.Field(alias="userName")]

    definition = get_object_definition(User, strict=True)

    age_field = next(f for f in definition.fields if f.python_name == "age")
    name_field = next(f for f in definition.fields if f.python_name == "name")

    assert age_field.graphql_name is None
    assert name_field.graphql_name is None


def test_can_use_strawberry_types():
    """Test that Pydantic models can use Strawberry types."""

    @strawberry.type
    class Address:
        street: str
        city: str

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str
        address: Address

    definition = get_object_definition(User, strict=True)

    address_field = next(f for f in definition.fields if f.python_name == "address")

    assert address_field.type is Address

    @strawberry.type
    class Query:
        @strawberry.field
        @staticmethod
        def user() -> User:
            return User(
                name="Rabbit", address=Address(street="123 Main St", city="Wonderland")
            )

    schema = strawberry.Schema(query=Query)

    query = """query {
        user {
            name
            address {
                street
                city
            }
        }
    }"""

    result = schema.execute_sync(query)

    assert not result.errors
    assert result.data == snapshot(
        {
            "user": {
                "name": "Rabbit",
                "address": {"street": "123 Main St", "city": "Wonderland"},
            }
        }
    )


@pytest.mark.raises_strawberry_exception(
    UnregisteredPydanticTypeError,
    match=(
        r"`User\.address` uses `Address`, which isn't a Strawberry type: "
        r"decorate it with `@strawberry\.pydantic\.type`"
    ),
)
def test_all_models_need_to_marked_as_strawberry_types():
    class Address(pydantic.BaseModel):
        street: str
        city: str

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str
        address: Address

    strawberry.Schema(query=User)


@pytest.mark.raises_strawberry_exception(
    UnregisteredPydanticTypeError,
    match=(
        r"`Owner\.dog` uses `Dog`, which isn't a Strawberry type, even though it "
        r"extends `Animal`: decorate it with `@strawberry\.pydantic\.type`"
    ),
)
def test_subclasses_of_decorated_models_need_to_be_decorated():
    @strawberry.pydantic.type
    class Animal(pydantic.BaseModel):
        name: str

    class Dog(Animal):
        breed: str

    @strawberry.pydantic.type
    class Owner(pydantic.BaseModel):
        dog: Dog

    strawberry.Schema(query=Owner)


@pytest.mark.raises_strawberry_exception(
    UnregisteredPydanticTypeError,
    match=(
        r"`OwnerInput\.dog` uses `DogInput`, which isn't a Strawberry type, even "
        r"though it extends `AnimalInput`: decorate it with "
        r"`@strawberry\.pydantic\.input`"
    ),
)
def test_subclasses_of_decorated_inputs_need_to_be_decorated():
    @strawberry.pydantic.input
    class AnimalInput(pydantic.BaseModel):
        name: str

    class DogInput(AnimalInput):
        breed: str

    @strawberry.pydantic.input
    class OwnerInput(pydantic.BaseModel):
        dog: DogInput

    @strawberry.type
    class Query:
        ok: bool

    strawberry.Schema(query=Query, types=[OwnerInput])


def test_undecorated_subclasses_of_inputs_cant_be_arguments():
    # they'd be published as their parent, but validated as themselves
    @strawberry.pydantic.input
    class FilterInput(pydantic.BaseModel):
        term: str

    class NoSpacesFilterInput(FilterInput):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def search(self, filter: NoSpacesFilterInput) -> str:
            return ""

    with pytest.raises(UndecoratedSubclassError) as exc_info:
        strawberry.Schema(query=Query)

    assert exc_info.value.suggestion == (
        "Decorate `NoSpacesFilterInput` with `@strawberry.pydantic.input`, or use "
        "`FilterInput` instead of `NoSpacesFilterInput` in your annotations. "
        "Otherwise `NoSpacesFilterInput` would be published as `FilterInput`, "
        "without the fields it declares itself."
    )


@pytest.mark.raises_strawberry_exception(
    UnregisteredPydanticTypeError,
    match=(
        r"`Query\.search` uses `Filter`, which isn't a Strawberry type: "
        r"decorate it with `@strawberry\.pydantic\.input`"
    ),
)
def test_unregistered_models_as_arguments_need_to_be_decorated():
    class Filter(pydantic.BaseModel):
        term: str

    @strawberry.type
    class Query:
        @strawberry.field
        def search(self, filter: Filter) -> str:
            return ""

    strawberry.Schema(query=Query)


def test_undecorated_subclasses_of_types_cant_be_field_types():
    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str

    class Admin(User):
        pass

    @strawberry.type
    class Query:
        admin: Admin | None = None

    with pytest.raises(UndecoratedSubclassError) as exc_info:
        strawberry.Schema(query=Query)

    assert "`@strawberry.pydantic.type`" in exc_info.value.suggestion


@pytest.mark.raises_strawberry_exception(
    UnregisteredPydanticTypeError,
    match=(
        r"`Holder\.page` uses `Page\[.*User\]`, a parametrized generic model of "
        r"`Page`, which isn't a Strawberry type: decorate `Page` with "
        r"`@strawberry\.pydantic\.type`"
    ),
)
def test_parametrized_generic_models_need_a_decorated_generic_model():
    T = TypeVar("T")

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str

    class Page(pydantic.BaseModel, Generic[T]):
        items: list[T]

    @strawberry.pydantic.type
    class Holder(pydantic.BaseModel):
        page: Page[User]

    strawberry.Schema(query=Holder)


def test_unregistered_generic_model_names_are_rendered():
    rich_console = pytest.importorskip("rich.console")

    T = TypeVar("T")

    class Box(pydantic.BaseModel, Generic[T]):
        value: T

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        box: Box[str]

    with pytest.raises(UnregisteredPydanticTypeError) as exc_info:
        strawberry.Schema(query=User)

    console = rich_console.Console(width=200, color_system=None)

    with console.capture() as capture:
        console.print(exc_info.value)

    assert "`User.box` uses `Box[str]`" in capture.get()


def test_union_names():
    @strawberry.type
    class Cat:
        name: str

    @strawberry.type
    class Dog:
        name: str

    Pet = Annotated[Union[Cat, Dog], strawberry.union("Pet")]

    @strawberry.pydantic.type
    class Owner(pydantic.BaseModel):
        model_config = pydantic.ConfigDict(arbitrary_types_allowed=True)

        pet: Pet
        previous_pet: Annotated[
            Optional[Union[Cat, Dog]], strawberry.union("PreviousPet")
        ] = None
        pets: list[Pet] = []

        @pydantic.computed_field
        @property
        def favorite_pet(self) -> Pet:
            return self.pet

    @strawberry.type
    class Query:
        @strawberry.field
        def owner(self) -> Owner:
            return Owner(pet=Dog(name="Rex"))

    schema = strawberry.Schema(query=Query)

    assert str(schema) == snapshot("""\
type Cat {
  name: String!
}

type Dog {
  name: String!
}

type Owner {
  pet: Pet!
  previousPet: PreviousPet
  pets: [Pet!]!
  favoritePet: Pet!
}

union Pet = Cat | Dog

union PreviousPet = Cat | Dog

type Query {
  owner: Owner!
}\
""")

    result = schema.execute_sync(
        "{ owner { pet { __typename } favoritePet { __typename } } }"
    )

    assert not result.errors
    assert result.data == {
        "owner": {"pet": {"__typename": "Dog"}, "favoritePet": {"__typename": "Dog"}}
    }


def test_field_directives_basic():
    """Test that strawberry.field() directives work with Pydantic models using Annotated."""

    @strawberry.schema_directive(locations=[Location.FIELD_DEFINITION])
    class Sensitive:
        reason: str

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str
        age: Annotated[int, strawberry.field(directives=[Sensitive(reason="PII")])]

    definition = get_object_definition(User, strict=True)

    name_field = next(f for f in definition.fields if f.python_name == "name")
    age_field = next(f for f in definition.fields if f.python_name == "age")

    # Name field should have no directives
    assert len(name_field.directives) == 0

    # Age field should have the Sensitive directive
    assert len(age_field.directives) == 1
    assert isinstance(age_field.directives[0], Sensitive)
    assert age_field.directives[0].reason == "PII"


def test_field_directives_multiple():
    """Test multiple directives on a single field."""

    @strawberry.schema_directive(locations=[Location.FIELD_DEFINITION])
    class Sensitive:
        reason: str

    @strawberry.schema_directive(locations=[Location.FIELD_DEFINITION])
    class Tag:
        name: str

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str
        email: Annotated[
            str,
            strawberry.field(directives=[Sensitive(reason="PII"), Tag(name="contact")]),
        ]

    definition = get_object_definition(User, strict=True)

    email_field = next(f for f in definition.fields if f.python_name == "email")

    # Email field should have both directives
    assert len(email_field.directives) == 2

    sensitive_directive = next(
        d for d in email_field.directives if isinstance(d, Sensitive)
    )
    tag_directive = next(d for d in email_field.directives if isinstance(d, Tag))

    assert sensitive_directive.reason == "PII"
    assert tag_directive.name == "contact"


def test_field_directives_with_pydantic_features():
    """Test that strawberry.field() directives work alongside Pydantic field features."""

    @strawberry.schema_directive(locations=[Location.FIELD_DEFINITION])
    class Range:
        min: int
        max: int

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: Annotated[str, pydantic.Field(description="The user's name")]
        age: Annotated[
            int,
            pydantic.Field(alias="userAge", description="The user's age"),
            strawberry.field(directives=[Range(min=0, max=150)]),
        ]

    definition = get_object_definition(User, strict=True)

    name_field = next(f for f in definition.fields if f.python_name == "name")
    age_field = next(f for f in definition.fields if f.python_name == "age")

    # Name field should preserve Pydantic description
    assert name_field.description == "The user's name"
    assert len(name_field.directives) == 0

    # Age field should have both Pydantic features and Strawberry directive
    assert age_field.description == "The user's age"
    assert age_field.graphql_name is None
    assert len(age_field.directives) == 1
    assert isinstance(age_field.directives[0], Range)
    assert age_field.directives[0].min == 0
    assert age_field.directives[0].max == 150


def test_field_directives_override_description():
    """Test that strawberry.field() description overrides Pydantic description."""

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: Annotated[str, pydantic.Field(description="Pydantic description")]
        age: Annotated[
            int,
            pydantic.Field(description="Pydantic age description"),
            strawberry.field(description="Strawberry description override"),
        ]

    definition = get_object_definition(User, strict=True)

    name_field = next(f for f in definition.fields if f.python_name == "name")
    age_field = next(f for f in definition.fields if f.python_name == "age")

    # Name field should use Pydantic description
    assert name_field.description == "Pydantic description"

    # Age field should use strawberry.field() description override
    assert age_field.description == "Strawberry description override"


def test_field_directives_with_permissions():
    """Test that strawberry.field() permissions work with Pydantic models."""

    class IsAuthenticated(strawberry.BasePermission):
        message = "User is not authenticated"

        def has_permission(self, source, info, **kwargs):  # noqa: ANN003
            return True  # Simplified for testing

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str
        email: Annotated[str, strawberry.field(permission_classes=[IsAuthenticated])]

    definition = get_object_definition(User, strict=True)

    name_field = next(f for f in definition.fields if f.python_name == "name")
    email_field = next(f for f in definition.fields if f.python_name == "email")

    # Name field should have no permissions
    assert len(name_field.permission_classes) == 0

    # Email field should have the permission
    assert len(email_field.permission_classes) == 1
    assert email_field.permission_classes[0] == IsAuthenticated


def test_field_directives_with_deprecation():
    """Test that strawberry.field() deprecation works with Pydantic models."""

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str
        old_field: Annotated[
            str, strawberry.field(deprecation_reason="Use name instead")
        ]

    definition = get_object_definition(User, strict=True)

    name_field = next(f for f in definition.fields if f.python_name == "name")
    old_field = next(f for f in definition.fields if f.python_name == "old_field")

    # Name field should not be deprecated
    assert name_field.deprecation_reason is None

    # Old field should be deprecated
    assert old_field.deprecation_reason == "Use name instead"


def test_field_directives_input_types():
    """Test that field directives work with Pydantic input types."""

    @strawberry.schema_directive(locations=[Location.INPUT_FIELD_DEFINITION])
    class Validate:
        pattern: str

    @strawberry.pydantic.input
    class CreateUserInput(pydantic.BaseModel):
        name: str
        email: Annotated[
            str, strawberry.field(directives=[Validate(pattern=r"^[^@]+@[^@]+\.[^@]+")])
        ]

    definition = get_object_definition(CreateUserInput, strict=True)

    name_field = next(f for f in definition.fields if f.python_name == "name")
    email_field = next(f for f in definition.fields if f.python_name == "email")

    # Name field should have no directives
    assert len(name_field.directives) == 0

    # Email field should have the validation directive
    assert len(email_field.directives) == 1
    assert isinstance(email_field.directives[0], Validate)
    assert email_field.directives[0].pattern == r"^[^@]+@[^@]+\.[^@]+"


def test_field_directives_graphql_name_override():
    """Test that strawberry.field() can override Pydantic field aliases for GraphQL names."""

    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: Annotated[
            str,
            pydantic.Field(alias="pydantic_name"),
            strawberry.field(name="strawberry_name"),
        ]

    definition = get_object_definition(User, strict=True)

    name_field = next(f for f in definition.fields if f.python_name == "name")

    # strawberry.field() graphql_name should override Pydantic alias
    assert name_field.graphql_name == "strawberry_name"


class IsAdmin(strawberry.BasePermission):
    message = "Admins only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


def _query_email(user_type: type, user: object) -> strawberry.types.ExecutionResult:
    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> user_type:  # type: ignore[valid-type]
            return user

    schema = strawberry.Schema(query=Query, types=[user_type])

    return schema.execute_sync("{ user { email } }")


def test_annotated_permissions_are_attached_once():
    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        email: Annotated[str, strawberry.field(permission_classes=[IsAdmin])]

    [email_field] = get_object_definition(User, strict=True).fields

    assert email_field.permission_classes == [IsAdmin]
    assert [type(extension) for extension in email_field.extensions] == [
        PermissionExtension
    ]


def test_annotated_permissions_declared_on_a_base_model_are_enforced():
    class UserBase(pydantic.BaseModel):
        email: Annotated[str, strawberry.field(permission_classes=[IsAdmin])]

    @strawberry.pydantic.type
    class User(UserBase):
        name: str

    result = _query_email(User, User(name="Ada", email="ada@example.com"))

    assert result.data is None
    assert result.errors
    assert result.errors[0].message == "Admins only"


def test_annotated_permissions_declared_on_a_pydantic_interface_are_enforced():
    @strawberry.pydantic.interface
    class Account(pydantic.BaseModel):
        email: Annotated[str, strawberry.field(permission_classes=[IsAdmin])]

    @strawberry.pydantic.type
    class User(Account):
        name: str

    result = _query_email(User, User(name="Ada", email="ada@example.com"))

    assert result.data is None
    assert result.errors
    assert result.errors[0].message == "Admins only"


def test_fields_declared_on_a_strawberry_interface_keep_their_configuration():
    @strawberry.interface
    class Account:
        email: str = strawberry.field(permission_classes=[IsAdmin])

    @strawberry.pydantic.type
    class User(pydantic.BaseModel, Account):
        name: str

    result = _query_email(User, User(name="Ada", email="ada@example.com"))

    assert result.data is None
    assert result.errors
    assert result.errors[0].message == "Admins only"


def test_redeclared_fields_override_the_strawberry_interface_configuration():
    # same as @strawberry.type: a plain annotation can't drop the permission
    # classes of the inherited field, `permission_classes=[]` does
    @strawberry.interface
    class Account:
        email: str = strawberry.field(permission_classes=[IsAdmin])

    with pytest.raises(GuardedFieldOverrideError, match="Field `email` on type"):

        @strawberry.pydantic.type
        class PlainUser(pydantic.BaseModel, Account):
            name: str
            email: str

    @strawberry.pydantic.type
    class User(pydantic.BaseModel, Account):
        name: str
        email: Annotated[str, strawberry.field(permission_classes=[])]

    result = _query_email(User, User(name="Ada", email="ada@example.com"))

    assert not result.errors
    assert result.data == {"user": {"email": "ada@example.com"}}


def test_annotated_graphql_type_is_used():
    @strawberry.pydantic.type
    class Settings(pydantic.BaseModel):
        values: Annotated[dict[str, Any], strawberry.field(graphql_type=JSON)]

    @strawberry.type
    class Query:
        @strawberry.field
        def settings(self) -> Settings:
            return Settings(values={"theme": "dark"})

    schema = strawberry.Schema(query=Query)

    assert "values: JSON!" in str(schema)

    result = schema.execute_sync("{ settings { values } }")

    assert not result.errors
    assert result.data == {"settings": {"values": {"theme": "dark"}}}


def test_multiple_strawberry_fields_in_annotated_raise_an_error():
    with pytest.raises(MultipleStrawberryFieldsError):

        @strawberry.pydantic.type
        class User(pydantic.BaseModel):
            name: Annotated[
                str,
                strawberry.field(description="first"),
                strawberry.field(description="second"),
            ]


def test_nested_strawberry_field_in_annotated_raises_an_error():
    with pytest.raises(InvalidStrawberryFieldAnnotationError):

        @strawberry.pydantic.type
        class User(pydantic.BaseModel):
            tags: list[Annotated[str, strawberry.field(description="nested")]]


@pytest.mark.raises_strawberry_exception(
    MisplacedFieldError,
    match=(
        r"`strawberry.field\(\)` can't be used as the default value of field "
        r"`email` on pydantic model `User`"
    ),
)
def test_strawberry_field_as_default_value_raises_an_error():
    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        email: str = strawberry.field(permission_classes=[IsAdmin])


def test_deprecated_fields():
    @strawberry.pydantic.type
    class User(pydantic.BaseModel):
        name: str
        old_name: str = pydantic.Field(default="", deprecated="Use name")
        nickname: Annotated[
            str, strawberry.field(deprecation_reason="Use name, really")
        ] = pydantic.Field(default="", deprecated="Use name")
        alias: str = pydantic.Field(default="", deprecated=True)

        @pydantic.computed_field(deprecated="Use name")
        @property
        def display_name(self) -> str:
            return self.name

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> User:
            return User(name="Ada", old_name="ada", nickname="A")

    schema = strawberry.Schema(query=Query)

    assert str(schema) == snapshot("""\
type Query {
  user: User!
}

type User {
  name: String!
  oldName: String! @deprecated(reason: "Use name")
  nickname: String! @deprecated(reason: "Use name, really")
  alias: String! @deprecated
  displayName: String! @deprecated(reason: "Use name")
}\
""")

    with warnings.catch_warnings():
        # pydantic warns when deprecated fields are read
        warnings.simplefilter("ignore", DeprecationWarning)

        result = schema.execute_sync("{ user { oldName nickname displayName } }")

    assert not result.errors
    assert result.data == {
        "user": {"oldName": "ada", "nickname": "A", "displayName": "Ada"}
    }


def test_deprecated_input_fields():
    @strawberry.pydantic.input
    class UserInput(pydantic.BaseModel):
        name: str
        full_name: str = pydantic.Field(default="", deprecated="Use name")
        nickname: str | None = pydantic.Field(deprecated=True)

    @strawberry.type
    class Query:
        @strawberry.field
        def user(
            self,
            data: UserInput = UserInput(name="Ada", full_name="A", nickname=None),
        ) -> str:
            return f"{data.name} {sorted(data.model_fields_set)}"

    with warnings.catch_warnings():
        # reading the default's deprecated fields would emit pydantic's warning
        warnings.simplefilter("error", DeprecationWarning)

        schema = strawberry.Schema(query=Query)

    assert str(schema) == snapshot("""\
type Query {
  user(data: UserInput! = { name: "Ada", fullName: "A", nickname: null }): String!
}

input UserInput {
  name: String!
  fullName: String! = "" @deprecated(reason: "Use name")
  nickname: String @deprecated
}\
""")

    with warnings.catch_warnings():
        # building the models from the input doesn't read them either
        warnings.simplefilter("error", DeprecationWarning)

        result = schema.execute_sync(
            '{ default: user custom: user(data: { name: "Bob", fullName: "B" }) }'
        )

    assert not result.errors
    assert result.data == {
        "default": "Ada ['full_name', 'name', 'nickname']",
        "custom": "Bob ['full_name', 'name', 'nickname']",
    }


def test_deprecating_required_input_fields_fails_like_on_strawberry_inputs():
    @strawberry.pydantic.input
    class UserInput(pydantic.BaseModel):
        name: str = pydantic.Field(deprecated="Use full_name")

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self, data: UserInput) -> str:
            return ""

    with pytest.raises(
        ValueError, match=r"Required input field UserInput\.name cannot be deprecated"
    ):
        strawberry.Schema(query=Query)
