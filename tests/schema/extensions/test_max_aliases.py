from pytest_mock import MockerFixture

import strawberry
from strawberry.extensions import max_aliases
from strawberry.extensions.max_aliases import MaxAliasesLimiter


@strawberry.type
class Human:
    name: str
    email: str


@strawberry.type
class Query:
    @strawberry.field
    def user(self, name: str | None = None, email: str | None = None) -> Human:
        return Human(name="Jane Doe", email="jane@example.com")

    version: str
    user1: Human
    user2: Human
    user3: Human


def test_2_aliases_same_content():
    query = """
    {
      matt: user(name: "matt") {
        email
      }
      matt_alias: user(name: "matt") {
        email
      }
    }
    """

    result = _execute_with_max_aliases(query, 1)

    assert len(result.errors) == 1
    assert result.errors[0].message == "2 aliases found. Allowed: 1"


def test_2_aliases_different_content():
    query = """
    query read {
      matt: user(name: "matt") {
        email
      }
      matt_alias: user(name: "matt42") {
        email
      }
    }
    """

    result = _execute_with_max_aliases(query, 1)

    assert len(result.errors) == 1
    assert result.errors[0].message == "2 aliases found. Allowed: 1"


def test_multiple_aliases_some_overlap_in_content():
    query = """
    query read {
      matt: user(name: "matt") {
        email
      }
      jane: user(name: "jane") {
        email
      }
      matt_alias: user(name: "matt") {
        email
      }
    }
    """

    result = _execute_with_max_aliases(query, 1)

    assert len(result.errors) == 1
    assert result.errors[0].message == "3 aliases found. Allowed: 1"


def test_multiple_arguments():
    query = """
    query read {
      matt: user(name: "matt", email: "matt@example.com") {
        email
      }
      jane: user(name: "jane") {
        email
      }
      matt_alias: user(name: "matt", email: "matt@example.com") {
        email
      }
    }
    """

    result = _execute_with_max_aliases(query, 1)

    assert len(result.errors) == 1
    assert result.errors[0].message == "3 aliases found. Allowed: 1"


def test_alias_in_nested_field():
    query = """
    query read {
      matt: user(name: "matt") {
        email_address: email
      }
    }
    """

    result = _execute_with_max_aliases(query, 1)

    assert len(result.errors) == 1
    assert result.errors[0].message == "2 aliases found. Allowed: 1"


def test_alias_in_fragment():
    query = """
    fragment humanInfo on Human {
      email_address: email
    }
    query read {
      matt: user(name: "matt") {
        ...humanInfo
      }
    }
    """

    result = _execute_with_max_aliases(query, 1)

    assert len(result.errors) == 1
    assert result.errors[0].message == "2 aliases found. Allowed: 1"


def test_repeated_fragment_spreads_count_expanded_aliases():
    query = """
    fragment humanInfo on Human {
      email_address: email
      full_name: name
    }
    query read {
      matt: user(name: "matt") {
        ...humanInfo
      }
      jane: user(name: "jane") {
        ...humanInfo
      }
    }
    """

    result = _execute_with_max_aliases(query, 4)

    assert result.errors is not None
    assert len(result.errors) == 1
    assert result.errors[0].message == "6 aliases found. Allowed: 4"


def test_circular_fragment_spreads_do_not_recurse_forever():
    query = """
    fragment A on Human {
      email_address: email
      ...B
    }
    fragment B on Human {
      ...A
    }
    query read {
      user(name: "matt") {
        ...A
      }
    }
    """

    result = _execute_with_max_aliases(query, 10)

    assert result.errors is not None
    assert any(
        error.message == "Cannot spread fragment 'A' within itself via 'B'."
        for error in result.errors
    )


def test_2_top_level_1_nested():
    query = """{
      matt: user(name: "matt") {
        email_address: email
      }
      matt_alias: user(name: "matt") {
        email
      }
    }
    """
    result = _execute_with_max_aliases(query, 2)

    assert len(result.errors) == 1
    assert result.errors[0].message == "3 aliases found. Allowed: 2"


def test_no_error_one_aliased_one_without():
    query = """
    {
      user(name: "matt") {
        email
      }
      matt_alias: user(name: "matt") {
        email
      }
    }
    """

    result = _execute_with_max_aliases(query, 1)

    assert not result.errors


def test_no_error_for_multiple_but_not_too_many_aliases():
    query = """{
      matt: user(name: "matt") {
        email
      }
      matt_alias: user(name: "matt") {
        email
      }
    }
    """

    result = _execute_with_max_aliases(query, 2)

    assert not result.errors


def _execute_with_max_aliases(query: str, max_alias_count: int):
    schema = strawberry.Schema(
        Query,
        extensions=[lambda: MaxAliasesLimiter(max_alias_count=max_alias_count)],
    )

    return schema.execute_sync(query)


def test_nested_fragment_spreads_are_counted_once_per_fragment(
    mocker: MockerFixture,
):
    # every fragment spreads the next one twice, so expanding the spreads
    # naively would walk the last fragment 2 ** 20 times
    levels = 20
    fragments = "\n".join(
        f"fragment F{i} on Human {{ ...F{i + 1} ...F{i + 1} }}" for i in range(levels)
    )
    query = f"""
    query read {{
      user(name: "matt") {{
        ...F0
      }}
    }}
    {fragments}
    fragment F{levels} on Human {{
      email_address: email
    }}
    """
    spy = mocker.spy(max_aliases, "count_fields_with_alias")

    result = _execute_with_max_aliases(query, 15)

    assert result.errors is not None
    assert len(result.errors) == 1
    # aliases inside a fragment still count once per spread
    assert result.errors[0].message == f"{2**levels} aliases found. Allowed: 15"
    # the operation plus one walk per fragment definition
    assert spy.call_count <= 2 * (levels + 2)


def test_fragment_shared_by_many_operations_is_counted_once(mocker: MockerFixture):
    operations = "\n".join(
        f'query read{i} {{ user(name: "matt") {{ ...humanInfo }} }}' for i in range(50)
    )
    query = f"""
    fragment humanInfo on Human {{
      email_address: email
    }}
    {operations}
    """
    spy = mocker.spy(max_aliases, "count_fields_with_alias")

    result = _execute_with_max_aliases(query, 15)

    assert result.errors is not None
    assert result.errors[0].message == "50 aliases found. Allowed: 15"
    # one walk per operation, its `user` field and a single walk of the fragment
    assert spy.call_count <= 2 * 50 + 1
