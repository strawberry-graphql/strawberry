from sys import modules, version_info
from types import ModuleType

import pytest

import strawberry
from strawberry.exceptions import UnresolvedFieldTypeError

deferred_module_source = """
from __future__ import annotations

import strawberry

@strawberry.type
class User:
    username: str
    email: str

@strawberry.interface
class UserContent:
    created_by: User
"""


def test_deferred_other_module():
    mod = ModuleType("tests.deferred_module")
    modules[mod.__name__] = mod

    try:
        exec(deferred_module_source, mod.__dict__)  # noqa: S102

        @strawberry.type
        class Post(mod.UserContent):
            title: str
            body: str

        definition = Post.__strawberry_definition__
        assert definition.fields[0].type == mod.User
    finally:
        del modules[mod.__name__]


# No `from __future__ import annotations`: on Python 3.14 the annotations are
# evaluated lazily, so they may name types defined further down the module.
later_types_module_source = """
import strawberry


@strawberry.type
class User:
    account: Account
    accounts: list[Account]
    backup: Account | None

    @strawberry.field
    def primary(self, kind: AccountKind) -> Account:
        return Account(iban=kind.prefix)


@strawberry.input
class AccountKind:
    prefix: str


@strawberry.type
class Account:
    iban: str


@strawberry.type
class Query:
    @strawberry.field
    def user(self) -> User:
        account = Account(iban="GB00")
        return User(account=account, accounts=[account], backup=None)
"""


@pytest.mark.skipif(
    version_info < (3, 14),
    reason="annotations are evaluated lazily from Python 3.14",
)
def test_types_defined_later_without_future_annotations():
    mod = ModuleType("tests.later_types_module")
    modules[mod.__name__] = mod

    try:
        exec(later_types_module_source, mod.__dict__)  # noqa: S102

        schema = strawberry.Schema(query=mod.Query)
        result = schema.execute_sync(
            """
            {
              user {
                account { iban }
                accounts { iban }
                backup { iban }
                primary(kind: { prefix: "DE00" }) { iban }
              }
            }
            """
        )

        assert not result.errors
        assert result.data == {
            "user": {
                "account": {"iban": "GB00"},
                "accounts": [{"iban": "GB00"}],
                "backup": None,
                "primary": {"iban": "DE00"},
            }
        }
    finally:
        del modules[mod.__name__]


@pytest.mark.skipif(
    version_info < (3, 14),
    reason="annotations are evaluated lazily from Python 3.14",
)
def test_type_never_defined_without_future_annotations():
    mod = ModuleType("tests.undefined_type_module")
    modules[mod.__name__] = mod

    try:
        exec(  # noqa: S102
            """
import strawberry


@strawberry.type
class Query:
    user: User
""",
            mod.__dict__,
        )

        with pytest.raises(UnresolvedFieldTypeError):
            strawberry.Schema(query=mod.Query)
    finally:
        del modules[mod.__name__]
