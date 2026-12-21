from inline_snapshot import snapshot

from .utils.marks import requires_mypy, requires_pyright, requires_ty, skip_on_windows
from .utils.typecheck import Result, typecheck

pytestmark = [skip_on_windows, requires_pyright, requires_mypy, requires_ty]


CODE = """
import strawberry


@strawberry.type
class User:
    name: str = strawberry.field(description="Name")
    is_admin: bool = strawberry.field(description="Admin")
    age: int | None = strawberry.field(description="Age")

    @strawberry.field(description="Greeting")
    def greeting(self) -> str:
        return f"Hi {self.name}"

    @strawberry.field(description="Async greeting")
    async def async_greeting(self) -> str:
        return f"Hi {self.name}"


@strawberry.type
class Mutation:
    @strawberry.mutation(description="Double")
    def double(self, value: int) -> int:
        return value * 2


@strawberry.federation.type
class Product:
    @strawberry.federation.field(description="Upc")
    def upc(self) -> str:
        return "1"


user = User(name="Patrick", is_admin=True, age=None)

reveal_type(user.name)
reveal_type(user.is_admin)
reveal_type(user.age)
reveal_type(User.greeting)
reveal_type(User.async_greeting)
reveal_type(Mutation.double)
reveal_type(Product.upc)
"""


def test():
    results = typecheck(CODE)

    assert results.pyright == snapshot(
        [
            Result(
                type="information",
                message='Type of "user.name" is "str"',
                line=36,
                column=13,
            ),
            Result(
                type="information",
                message='Type of "user.is_admin" is "bool"',
                line=37,
                column=13,
            ),
            Result(
                type="information",
                message='Type of "user.age" is "int | None"',
                line=38,
                column=13,
            ),
            Result(
                type="information",
                message='Type of "User.greeting" is "StrawberryField"',
                line=39,
                column=13,
            ),
            Result(
                type="information",
                message='Type of "User.async_greeting" is "StrawberryField"',
                line=40,
                column=13,
            ),
            Result(
                type="information",
                message='Type of "Mutation.double" is "StrawberryField"',
                line=41,
                column=13,
            ),
            Result(
                type="information",
                message='Type of "Product.upc" is "StrawberryField"',
                line=42,
                column=13,
            ),
        ]
    )
    assert results.mypy == snapshot(
        [
            Result(type="note", message='Revealed type is "str"', line=36, column=13),
            Result(type="note", message='Revealed type is "bool"', line=37, column=13),
            Result(
                type="note", message='Revealed type is "int | None"', line=38, column=13
            ),
            Result(
                type="note",
                message='Revealed type is "strawberry.types.field.StrawberryField"',
                line=39,
                column=13,
            ),
            Result(
                type="note",
                message='Revealed type is "strawberry.types.field.StrawberryField"',
                line=40,
                column=13,
            ),
            Result(
                type="note",
                message='Revealed type is "strawberry.types.field.StrawberryField"',
                line=41,
                column=13,
            ),
            Result(
                type="note",
                message='Revealed type is "strawberry.types.field.StrawberryField"',
                line=42,
                column=13,
            ),
        ]
    )
    assert results.ty == snapshot(
        [
            Result(
                type="information", message="Revealed type: `str`", line=36, column=13
            ),
            Result(
                type="information", message="Revealed type: `bool`", line=37, column=13
            ),
            Result(
                type="information",
                message="Revealed type: `int | None`",
                line=38,
                column=13,
            ),
            Result(
                type="information",
                message="Revealed type: `StrawberryField`",
                line=39,
                column=13,
            ),
            Result(
                type="information",
                message="Revealed type: `StrawberryField`",
                line=40,
                column=13,
            ),
            Result(
                type="information",
                message="Revealed type: `StrawberryField`",
                line=41,
                column=13,
            ),
            Result(
                type="information",
                message="Revealed type: `StrawberryField`",
                line=42,
                column=13,
            ),
        ]
    )
