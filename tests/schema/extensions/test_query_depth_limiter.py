import pytest
from graphql import (
    GraphQLError,
    get_introspection_query,
    parse,
    specified_rules,
    validate,
)
from pytest_mock import MockerFixture

import strawberry
from strawberry.extensions import QueryDepthLimiter, query_depth_limiter
from strawberry.extensions.query_depth_limiter import (
    IgnoreContext,
    ShouldIgnoreType,
    create_validator,
)


@strawberry.interface
class Pet:
    name: str
    owner: "Human"


@strawberry.type
class Cat(Pet):
    pass


@strawberry.type
class Dog(Pet):
    pass


@strawberry.type
class Address:
    street: str
    number: int
    city: str
    country: str


@strawberry.type
class Human:
    name: str
    email: str
    address: Address
    pets: list[Pet]


@strawberry.input
class Biography:
    name: str
    owner_name: str


@strawberry.type
class Query:
    @strawberry.field
    def user(
        self,
        name: str | None,
        id: int | None,
        age: float | None,
        is_cool: bool | None,
    ) -> Human:
        pass

    @strawberry.field
    def users(self, names: list[str] | None) -> list[Human]:
        pass

    @strawberry.field
    def cat(bio: Biography) -> Cat:
        pass

    version: str
    user1: Human
    user2: Human
    user3: Human


schema = strawberry.Schema(Query)


def run_query(
    query: str,
    max_depth: int,
    should_ignore: ShouldIgnoreType = None,
    include_specified_rules: bool = True,
) -> tuple[list[GraphQLError], dict[str, int] | None]:
    document = parse(query)

    result = None

    def callback(query_depths):
        nonlocal result
        result = query_depths

    validation_rule = create_validator(max_depth, should_ignore, callback)
    rules = (
        (*specified_rules, validation_rule)
        if include_specified_rules
        else (validation_rule,)
    )

    errors = validate(
        schema._schema,
        document,
        rules=rules,
    )

    return errors, result


def test_should_count_depth_without_fragment():
    query = """
    query read0 {
      version
    }
    query read1 {
      version
      user {
        name
      }
    }
    query read2 {
      matt: user(name: "matt") {
        email
      }
      andy: user(name: "andy") {
        email
        address {
          city
        }
      }
    }
    query read3 {
      matt: user(name: "matt") {
        email
      }
      andy: user(name: "andy") {
        email
        address {
          city
        }
        pets {
          name
          owner {
            name
          }
        }
      }
    }
    """

    expected = {"read0": 0, "read1": 1, "read2": 2, "read3": 3}

    errors, result = run_query(query, 10)
    assert not errors
    assert result == expected


def test_should_count_with_fragments():
    query = """
    query read0 {
      ... on Query {
        version
      }
    }
    query read1 {
      version
      user {
        ... on Human {
          name
        }
      }
    }
    fragment humanInfo on Human {
      email
    }
    fragment petInfo on Pet {
      name
      owner {
        name
      }
    }
    query read2 {
      matt: user(name: "matt") {
        ...humanInfo
      }
      andy: user(name: "andy") {
        ...humanInfo
        address {
          city
        }
      }
    }
    query read3 {
      matt: user(name: "matt") {
        ...humanInfo
      }
      andy: user(name: "andy") {
        ... on Human {
          email
        }
        address {
          city
        }
        pets {
          ...petInfo
        }
      }
    }
  """

    expected = {"read0": 0, "read1": 1, "read2": 2, "read3": 3}

    errors, result = run_query(query, 10)
    assert not errors
    assert result == expected


def test_circular_fragments_do_not_recurse_forever():
    query = """
    fragment A on Human {
      ...B
    }
    fragment B on Human {
      ...A
    }
    query Crash {
      user {
        ...A
      }
    }
    """

    errors, result = run_query(query, 10, include_specified_rules=False)

    assert not errors
    assert result == {"Crash": 1}


def test_nested_fragment_spreads_are_walked_once_per_depth(mocker: MockerFixture):
    # every fragment spreads the next one twice, so expanding the spreads
    # naively would walk the last fragment 2 ** 10 times
    levels = 10
    fragments = "\n".join(
        f"fragment F{i} on Human {{ ...F{i + 1} ...F{i + 1} }}" for i in range(levels)
    )
    query = f"""
    query read {{
      user {{
        ...F0
      }}
    }}
    {fragments}
    fragment F{levels} on Human {{
      address {{
        city
      }}
    }}
    """
    spy = mocker.spy(query_depth_limiter, "determine_depth")

    errors, result = run_query(query, 10)

    assert not errors
    assert result == {"read": 2}
    # the operation and its fields, plus two walks per fragment (one per spread
    # of the previous fragment, both of which share the memoised result)
    assert spy.call_count <= 4 * (levels + 2)


def test_fragment_shared_by_many_operations_is_walked_once(mocker: MockerFixture):
    operations = "\n".join(
        f"query read{i} {{ user {{ ...humanInfo }} }}" for i in range(50)
    )
    query = f"""
    fragment humanInfo on Human {{
      address {{
        city
      }}
    }}
    {operations}
    """
    spy = mocker.spy(query_depth_limiter, "determine_depth")

    errors, result = run_query(query, 10)

    assert not errors
    assert result == {f"read{i}": 2 for i in range(50)}
    # the operations and their `user` field, and a single walk of the fragment
    assert spy.call_count <= 3 * 50 + 4


def test_too_deep_fragment_is_reported_once_per_depth():
    query = """
    query read {
      user {
        ...addressInfo
        ...addressInfo
      }
    }
    fragment addressInfo on Human {
      address {
        city
      }
    }
    """

    errors, _result = run_query(query, 1)

    assert [error.message for error in errors] == [
        "'read' exceeds maximum operation depth of 1"
    ]


def test_too_deep_fragment_is_reported_for_every_operation_spreading_it():
    # `second` reaches `addressInfo` through `userInfo`, which `first` already
    # measured at the same depth
    query = """
    query first {
      user {
        ...userInfo
      }
    }
    query second {
      user {
        ...userInfo
        ...userInfo
      }
    }
    query shallow {
      user {
        name
      }
    }
    fragment userInfo on Human {
      ...addressInfo
    }
    fragment addressInfo on Human {
      address {
        city
      }
    }
    """

    errors, _result = run_query(query, 1)

    assert [error.message for error in errors] == [
        "'first' exceeds maximum operation depth of 1",
        "'second' exceeds maximum operation depth of 1",
    ]


def test_too_deep_fragment_reached_through_another_fragment_names_the_operation():
    # `first` measures `addressInfo` directly, then `userInfo`, which only
    # reuses that result; `second` reuses `userInfo` in turn
    query = """
    query first {
      user {
        ...addressInfo
        ...userInfo
      }
    }
    query second {
      user {
        ...userInfo
      }
    }
    fragment userInfo on Human {
      ...addressInfo
    }
    fragment addressInfo on Human {
      address {
        city
      }
    }
    """

    errors, _result = run_query(query, 1)

    assert [error.message for error in errors] == [
        "'first' exceeds maximum operation depth of 1",
        "'second' exceeds maximum operation depth of 1",
    ]


def test_unknown_fragment_spread_is_reported_as_validation_error():
    query = """
    query read {
      user {
        ...missing
      }
    }
    """

    errors, result = run_query(query, 10)

    assert result == {"read": 1}
    assert [error.message for error in errors] == ["Unknown fragment 'missing'."]


def test_unknown_fragment_spread_as_extension():
    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> Human:
            return Human(name="matt", email="", address=None, pets=[])  # type: ignore[arg-type]

    schema = strawberry.Schema(
        Query, extensions=[lambda: QueryDepthLimiter(max_depth=10)]
    )

    result = schema.execute_sync("{ user { ...missing } }")

    assert result.data is None
    assert result.errors is not None
    assert [error.message for error in result.errors] == ["Unknown fragment 'missing'."]


def test_should_ignore_the_introspection_query():
    errors, result = run_query(get_introspection_query(), 10)
    assert not errors
    assert result == {"IntrospectionQuery": 0}


def test_should_catch_query_thats_too_deep():
    query = """{
    user {
      pets {
        owner {
          pets {
            owner {
              pets {
                name
              }
            }
          }
        }
      }
    }
    }
    """
    errors, _result = run_query(query, 4)

    assert len(errors) == 1
    assert errors[0].message == "'anonymous' exceeds maximum operation depth of 4"


def test_should_raise_invalid_ignore():
    with pytest.raises(
        TypeError,
        match=r"The `should_ignore` argument to `QueryDepthLimiter` must be a callable.",
    ):
        QueryDepthLimiter(max_depth=10, should_ignore=True)  # type: ignore[arg-type]


def test_should_ignore_field_by_name():
    query = """
    query read1 {
      user { address { city } }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_name in ("user1", "user2", "user3")

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 2, "read2": 0}
    assert not errors
    assert result == expected


def test_alias_does_not_make_a_field_ignored():
    query = """
    query read {
      user1: user { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_name == "user1"

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    assert not errors
    assert result == {"read": 2}


def test_aliased_ignored_field_is_still_ignored():
    query = """
    query read {
      someone: user1 { address { city } }
    }
    """
    seen: list[tuple[str, str | None]] = []

    def should_ignore(ignore: IgnoreContext) -> bool:
        # `node` is typed as a `FieldNode`, so the alias needs no narrowing
        alias = ignore.node.alias.value if ignore.node.alias else None
        seen.append((ignore.field_name, alias))
        return ignore.field_name == "user1"

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    assert not errors
    assert result == {"read": 0}
    # the alias stays available to the callback through the node
    assert seen == [("user1", "someone")]


def test_alias_cannot_bypass_depth_limit():
    query = """
    query read {
      shopInfo: user { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_name == "shopInfo"

    errors, _result = run_query(query, 1, should_ignore=should_ignore)

    assert [error.message for error in errors] == [
        "'read' exceeds maximum operation depth of 1"
    ]


def test_should_ignore_field_by_str_argument():
    query = """
    query read1 {
      user(name:"matt") { address { city } }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_args.get("name") == "matt"

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 0, "read2": 2}
    assert not errors
    assert result == expected


def test_should_ignore_field_by_int_argument():
    query = """
    query read1 {
      user(id:1) { address { city } }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_args.get("id") == 1

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 0, "read2": 2}
    assert not errors
    assert result == expected


def test_should_ignore_field_by_float_argument():
    query = """
    query read1 {
      user(age:10.5) { address { city } }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_args.get("age") == 10.5

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 0, "read2": 2}
    assert not errors
    assert result == expected


def test_should_ignore_field_by_bool_argument():
    query = """
    query read1 {
      user(isCool:false) { address { city } }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_args.get("isCool") is False

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 0, "read2": 2}
    assert not errors
    assert result == expected


def test_should_ignore_field_by_name_and_str_argument():
    query = """
    query read1 {
      user(name:"matt") { address { city } }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_args.get("name") == "matt"

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 0, "read2": 2}
    assert not errors
    assert result == expected


def test_should_ignore_field_by_list_argument():
    query = """
    query read1 {
      users(names:["matt","andy"]) { address { city } }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return "matt" in ignore.field_args.get("names", [])

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 0, "read2": 2}
    assert not errors
    assert result == expected


def test_should_ignore_field_by_object_argument():
    query = """
    query read1 {
      cat(bio:{
        name:"Momo",
        ownerName:"Tommy"
      }) { name }
    }
    query read2 {
      user1 { address { city } }
      user2 { address { city } }
      user3 { address { city } }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return ignore.field_args.get("bio", {}).get("name") == "Momo"

    errors, result = run_query(query, 10, should_ignore=should_ignore)

    expected = {"read1": 0, "read2": 2}
    assert not errors
    assert result == expected


def test_should_work_as_extension():
    query = """{
    user {
      pets {
        owner {
          pets {
            owner {
              pets {
                name
              }
            }
          }
        }
      }
    }
    }
    """

    def should_ignore(ignore: IgnoreContext) -> bool:
        return False

    schema = strawberry.Schema(
        Query,
        extensions=[
            lambda: QueryDepthLimiter(max_depth=4, should_ignore=should_ignore)
        ],
    )

    result = schema.execute_sync(query)

    assert len(result.errors) == 1
    assert (
        result.errors[0].message == "'anonymous' exceeds maximum operation depth of 4"
    )
