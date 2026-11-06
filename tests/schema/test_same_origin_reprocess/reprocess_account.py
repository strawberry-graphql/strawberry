import strawberry

from .type_account import Account


@strawberry.type
class Vault:
    account: Account
