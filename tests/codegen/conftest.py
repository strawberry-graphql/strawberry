import datetime as dt
import decimal
import enum
import random
from typing import (
    TYPE_CHECKING,
    Annotated,
    Generic,
    NewType,
    TypeVar,
)
from uuid import UUID

import pytest

import strawberry

if TYPE_CHECKING:
    from .lazy_type import LaziestType, LazyFilter

JSON = strawberry.scalar(NewType("JSON", str))


@strawberry.enum
class Color(enum.Enum):
    RED = "red"
    GREEN = "green"
    BLUE = "blue"


@strawberry.enum(name="SortOrder")
class Order(enum.Enum):
    ASCENDING = strawberry.enum_value("asc", name="ASC")
    DESCENDING = strawberry.enum_value("desc", name="DESC")


@strawberry.input
class SearchInput:
    order: Order = Order.DESCENDING


@strawberry.type
class Person:
    name: str
    age: int


@strawberry.type
class Animal:
    name: str
    age: int


LivingThing1 = TypeVar("LivingThing1")
LivingThing2 = TypeVar("LivingThing2")


@strawberry.type
class LifeContainer(Generic[LivingThing1, LivingThing2]):
    items1: list[LivingThing1]
    items2: list[LivingThing2]


PersonOrAnimal = Annotated[Person | Animal, strawberry.union("PersonOrAnimal")]


@strawberry.interface
class Node:
    id: str


@strawberry.type
class BlogPost(Node):
    title: str

    def __init__(self, id: str, title: str) -> None:
        self.id = id
        self.title = title


@strawberry.type
class Image(Node):
    url: str


@strawberry.input
class PersonInput:
    name: str
    age: int | None = strawberry.UNSET


@strawberry.input
class ExampleInput:
    id: strawberry.ID
    name: str
    age: int
    person: PersonInput | None
    people: list[PersonInput]
    optional_people: list[PersonInput] | None


@strawberry.input
class PostFilter:
    title: str | None = None
    any_of: list["PostFilter"] | None = None
    author: "AuthorFilter | None" = None


@strawberry.input
class AuthorFilter:
    name: str | None = None
    posts: PostFilter | None = None


T = TypeVar("T")


@strawberry.input
class Comparator(Generic[T]):
    eq: T | None = None


@strawberry.input
class PersonFilter:
    name: Comparator[str] | None = None
    age: Comparator[int] | None = None


@strawberry.type
class Query:
    id: strawberry.ID
    integer: int
    float: float
    boolean: bool
    uuid: UUID
    date: dt.date
    datetime: dt.datetime
    time: dt.time
    decimal: decimal.Decimal
    optional_int: int | None
    list_of_int: list[int]
    list_of_optional_int: list[int | None]
    optional_list_of_optional_int: list[int | None] | None
    person: Person
    optional_person: Person | None
    list_of_people: list[Person]
    optional_list_of_people: list[Person] | None
    enum: Color
    json: JSON
    union: PersonOrAnimal
    optional_union: PersonOrAnimal | None
    interface: Node
    lazy: Annotated["LaziestType", strawberry.lazy("tests.codegen.lazy_type")]

    @strawberry.field
    def with_inputs(self, id: strawberry.ID | None, input: ExampleInput) -> bool:
        return True

    @strawberry.field
    def filter_posts(self, filter: PostFilter | None = None) -> bool:
        return True

    @strawberry.field
    def filter_people(self, filter: PersonFilter | None = None) -> bool:
        return True

    @strawberry.field
    def filter_lazy(
        self,
        filter: Annotated["LazyFilter", strawberry.lazy("tests.codegen.lazy_type")],
    ) -> bool:
        return True

    @strawberry.field
    def get_person_or_animal(self) -> Person | Animal:
        """Randomly get a person or an animal."""
        p_or_a = random.choice([Person, Animal])()  # noqa: S311
        p_or_a.name = "Howard"
        p_or_a.age = 7
        return p_or_a

    @strawberry.field
    def list_life() -> LifeContainer[Person, Animal]:
        """Get lists of living things."""
        person = Person(name="Henry", age=10)
        dinosaur = Animal(name="rex", age=66_000_000)
        return LifeContainer([person], [dinosaur])

    @strawberry.field
    def order(self, input: SearchInput) -> Order:
        return input.order


@strawberry.input
class BlogPostInput:
    title: str = "I replaced my doorbell.  You wouldn't believe what happened next!"
    color: Color = Color.RED
    pi: float = 3.14159
    a_bool: bool = True
    an_int: int = 42
    an_optional_int: int | None = None


@strawberry.input
class AddBlogPostsInput:
    posts: list[BlogPostInput]


@strawberry.type
class AddBlogPostsOutput:
    posts: list[BlogPost]


@strawberry.input
class UpdateBlogPostInput:
    title: strawberry.Maybe[str]
    subtitle: strawberry.Maybe[str | None]
    tags: strawberry.Maybe[list[str] | None]


@strawberry.type
class Mutation:
    @strawberry.mutation
    def add_book(self, name: str) -> BlogPost:
        return BlogPost(id="c6f1c3ce-5249-4570-9182-c2836b836d14", name=name)

    @strawberry.mutation
    def add_blog_posts(self, input: AddBlogPostsInput) -> AddBlogPostsOutput:
        output = AddBlogPostsOutput()
        output.posts = []
        for i, title in enumerate(input.posts):
            output.posts.append(BlogPost(str(i), title))
        return output

    @strawberry.mutation
    def update_blog_post(self, input: UpdateBlogPostInput) -> bool:
        return True


@pytest.fixture
def schema() -> strawberry.Schema:
    return strawberry.Schema(query=Query, mutation=Mutation, types=[BlogPost, Image])
