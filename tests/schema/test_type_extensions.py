import textwrap

import pytest

import strawberry
from strawberry.schema_directive import Location


@strawberry.type
class Book:
    title: str


@strawberry.type(name="Book", extend=True)
class BookReviews:
    @strawberry.field
    def rating(self) -> int:
        return len(self.title)


@strawberry.type
class Query:
    @strawberry.field
    def book(self) -> Book:
        return Book(title="Dune")

    @strawberry.field
    def books(self) -> list[Book]:
        return [Book(title="Dune")]


def test_adds_fields_to_the_type():
    schema = strawberry.Schema(Query, types=[BookReviews])

    assert str(schema) == textwrap.dedent(
        """\
        type Book {
          title: String!
          rating: Int!
        }

        type Query {
          book: Book!
          books: [Book!]!
        }"""
    )
    result = schema.execute_sync("{ book { title rating } books { rating } }")
    assert not result.errors
    assert result.data == {
        "book": {"title": "Dune", "rating": 4},
        "books": [{"rating": 4}],
    }


def test_only_changes_the_schema_that_has_the_extension():
    strawberry.Schema(Query, types=[BookReviews])

    assert "rating" not in str(strawberry.Schema(Query))


def test_extends_the_query():
    @strawberry.type(name="Query", extend=True)
    class More:
        @strawberry.field
        def answer(self) -> int:
            return 42

    schema = strawberry.Schema(Query, types=[More])

    assert schema.execute_sync("{ answer }").data == {"answer": 42}


def test_several_extensions():
    @strawberry.type(name="Book", extend=True)
    class Shop:
        @strawberry.field
        def price(self) -> int:
            return 10

    schema = strawberry.Schema(Query, types=[Shop, BookReviews])

    result = schema.execute_sync("{ book { price rating } }")
    assert result.data == {"book": {"price": 10, "rating": 4}}


def test_adds_interfaces():
    @strawberry.interface
    class Titled:
        title: str

    @strawberry.type(name="Book", extend=True)
    class TitledBook(Titled):
        pass

    schema = strawberry.Schema(Query, types=[TitledBook])

    assert "type Book implements Titled {" in str(schema)
    assert str(schema).count("title: String!") == 2


def test_adds_directives():
    @strawberry.schema_directive(locations=[Location.OBJECT])
    class Live:
        pass

    @strawberry.type(name="Book", extend=True, directives=[Live()])
    class LiveBook(BookReviews):
        pass

    schema = strawberry.Schema(Query, types=[LiveBook])

    assert "type Book @live {" in str(schema)


def test_refuses_a_field_the_type_already_has():
    @strawberry.type(name="Book", extend=True)
    class Again:
        title: str

    with pytest.raises(TypeError, match="Again can't add the field 'title' to Book"):
        strawberry.Schema(Query, types=[Again])


def test_extension_of_a_type_the_schema_does_not_define():
    @strawberry.type(name="Author", extend=True)
    class AuthorBooks:
        books: list[Book]

    schema = strawberry.Schema(Query, types=[AuthorBooks])

    assert "extend type Author {" in str(schema)


@strawberry.input
class Filter:
    title: str = ""
    both: "list[Filter] | None" = None


@strawberry.input(name="Filter", extend=True)
class RatingFilter:
    rating: int
    stars: int = 3


@strawberry.type
class Search:
    @strawberry.field
    def search(self, where: Filter) -> str:
        return f"{type(where).__name__} {vars(where)}"

    @strawberry.field
    def ratings(self, where: Filter) -> list[int]:
        assert isinstance(where, Filter)
        return [where.rating, where.stars, *(w.rating for w in where.both or [])]


def test_adds_fields_to_an_input():
    schema = strawberry.Schema(Search, types=[RatingFilter])

    assert textwrap.dedent(
        """\
            input Filter {
              title: String! = ""
              both: [Filter!] = null
              rating: Int!
              stars: Int! = 3
            }"""
    ) in str(schema)
    result = schema.execute_sync(
        "query ($w: Filter!) { ratings(where: $w) }",
        variable_values={"w": {"rating": 4, "both": [{"rating": 5}]}},
    )
    assert not result.errors
    assert result.data == {"ratings": [4, 3, 5]}
    assert schema.execute_sync("{ ratings(where: {rating: 1, stars: 2}) }").data == {
        "ratings": [1, 2]
    }


def test_input_extension_only_changes_its_own_schema():
    strawberry.Schema(Search, types=[RatingFilter])
    plain = strawberry.Schema(Search)

    assert "rating:" not in str(plain)
    assert "rating" not in plain.execute_sync("{ search(where: {}) }").data["search"]


def test_extends_a_one_of_input():
    @strawberry.input(one_of=True)
    class Target:
        note: str | None = strawberry.UNSET

    @strawberry.input(name="Target", extend=True)
    class FolderTarget:
        folder: str | None = strawberry.UNSET

    @strawberry.type
    class Query:
        @strawberry.field
        def show(self, target: Target) -> str:
            return target.folder or target.note

    schema = strawberry.Schema(Query, types=[FolderTarget])

    result = schema.execute_sync('{ show(target: {folder: "a"}) }')
    assert result.data == {"show": "a"}
    assert schema.execute_sync('{ show(target: {folder: "a", note: "b"}) }').errors


def test_refuses_to_extend_a_missing_input():
    @strawberry.input(name="Missing", extend=True)
    class Extra:
        a: int

    with pytest.raises(TypeError, match="Extra extends the input Missing"):
        strawberry.Schema(Query, types=[Extra])
