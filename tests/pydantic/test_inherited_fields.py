"""Tests for fields that pydantic types inherit from their parents."""

from typing import Annotated, Any, Literal

import pydantic
import pytest
from pytest_mock import MockerFixture

import strawberry
from strawberry.exceptions import (
    ConflictingInheritedFieldsError,
    GuardedFieldOverrideError,
)
from strawberry.extensions import FieldExtension
from strawberry.extensions.field_extension import (
    AsyncExtensionResolver,
    SyncExtensionResolver,
)
from strawberry.permission import BasePermission
from strawberry.pydantic import fields as pydantic_fields


class IsStaff(BasePermission):
    message = "Staff only"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


@strawberry.pydantic.type
class Account(pydantic.BaseModel):
    email: Annotated[str, strawberry.field(permission_classes=[IsStaff])] = "a@b.c"


def _schema(type_: type) -> strawberry.Schema:
    @strawberry.type
    class Query:
        @strawberry.field(graphql_type=type_)
        def value(self) -> Any:
            return type_()

    return strawberry.Schema(query=Query)


def _query(type_: type, field: str) -> Any:
    result = _schema(type_).execute_sync(f"{{ value {{ {field} }} }}")

    return result.errors[0].message if result.errors else result.data


def test_plain_annotations_cannot_override_guarded_fields():
    with pytest.raises(
        GuardedFieldOverrideError,
        match=(
            "Field `email` on type `Company` overrides a field inherited from "
            "`Account` that has permission classes or extensions"
        ),
    ):

        @strawberry.pydantic.type
        class Company(Account):
            email: str = "a@b.c"


def test_overrides_keep_the_permission_classes():
    @strawberry.pydantic.type
    class Organization(Account):
        email: Annotated[str, strawberry.field(description="Work email")] = "a@b.c"

    @strawberry.pydantic.type
    class Company(Organization):
        name: str = "Acme"

    assert _query(Organization, "email") == "Staff only"
    assert _query(Company, "email") == "Staff only"


def test_overrides_can_remove_the_permission_classes():
    @strawberry.pydantic.type
    class Company(Account):
        email: Annotated[str, strawberry.field(permission_classes=[])] = "a@b.c"

    assert _query(Company, "email") == {"value": {"email": "a@b.c"}}


def test_resolver_overrides_keep_the_permission_classes():
    @strawberry.pydantic.type
    class Base(pydantic.BaseModel):
        @strawberry.pydantic.field(permission_classes=[IsStaff])
        def label(self) -> str:
            return "base"

    @strawberry.pydantic.type
    class Child(Base):
        @strawberry.pydantic.field(description="Label")
        def label(self) -> str:
            return "child"

    assert _query(Child, "label") == "Staff only"


def test_unrelated_parents_with_different_guards_conflict():
    @strawberry.pydantic.type
    class PublicProfile(pydantic.BaseModel):
        email: str = "a@b.c"

    with pytest.raises(ConflictingInheritedFieldsError, match="Field `email`"):

        @strawberry.pydantic.type
        class Company(PublicProfile, Account):
            pass


def test_input_types_can_override_guarded_fields():
    @strawberry.pydantic.input
    class BaseInput(pydantic.BaseModel):
        role: Annotated[str, strawberry.field(permission_classes=[IsStaff])] = "a"

    @strawberry.pydantic.input
    class ChildInput(BaseInput):
        role: str = "member"

    assert ChildInput().role == "member"


class UndecoratedAccount(pydantic.BaseModel):
    email: Annotated[str, strawberry.field(permission_classes=[IsStaff])] = "a@b.c"


class UndecoratedCompany(UndecoratedAccount):
    email: str = "a@b.c"


@pytest.mark.parametrize("base", [UndecoratedAccount, UndecoratedCompany])
def test_plain_annotations_cannot_override_guarded_fields_of_models(base: type):
    with pytest.raises(GuardedFieldOverrideError, match="Field `email` on type"):

        @strawberry.pydantic.type
        class Company(base):  # type: ignore[misc,valid-type]
            email: str = "a@b.c"


def test_overrides_keep_the_permission_classes_of_models():
    @strawberry.pydantic.type
    class Company(UndecoratedAccount):
        email: Annotated[str, strawberry.field(description="Work email")] = "a@b.c"

    assert _query(Company, "email") == "Staff only"


BaseKind = Literal[
    "model_resolver",
    "mixin_resolver",
    "computed",
    "decorated_resolver",
    "decorated_computed",
]
FieldKind = Literal["resolver", "computed", "plain_computed", "plain_data"]
BASE_KINDS: tuple[BaseKind, ...] = (
    "model_resolver",
    "mixin_resolver",
    "computed",
    "decorated_resolver",
    "decorated_computed",
)
UNDECORATED_BASE_KINDS = BASE_KINDS[:3]


class PrefixExtension(FieldExtension):
    def resolve(
        self,
        next_: SyncExtensionResolver,
        source: Any,
        info: strawberry.Info,
        **kwargs: Any,
    ) -> Any:
        return f"guarded:{next_(source, info, **kwargs)}"

    async def resolve_async(
        self,
        next_: AsyncExtensionResolver,
        source: Any,
        info: strawberry.Info,
        **kwargs: Any,
    ) -> Any:
        return f"guarded:{await next_(source, info, **kwargs)}"


def _declare_label(
    kind: FieldKind,
    bases: tuple[type, ...],
    *,
    permission_classes: list[type[BasePermission]] | None = None,
    extensions: list[FieldExtension] | None = None,
) -> type:
    if kind == "resolver":

        class Child(*bases):
            @strawberry.pydantic.field(
                description="Label",
                permission_classes=permission_classes,
                extensions=extensions,
            )
            def label(self) -> str:
                return "value"

    elif kind == "computed":

        class Child(*bases):
            @pydantic.computed_field
            @property
            def label(
                self,
            ) -> Annotated[
                str,
                strawberry.field(
                    description="Label",
                    permission_classes=permission_classes,
                    extensions=extensions,
                ),
            ]:
                return "value"

    elif kind == "plain_computed":

        class Child(*bases):
            @pydantic.computed_field
            @property
            def label(self) -> str:
                return "value"

    else:

        class Child(*bases):
            label: str = "value"

    return Child


def _base_with_guards(
    kind: BaseKind,
    *,
    permission_classes: list[type[BasePermission]] | None = None,
    extensions: list[FieldExtension] | None = None,
) -> type:
    base = _declare_label(
        "computed" if "computed" in kind else "resolver",
        (object,) if kind == "mixin_resolver" else (pydantic.BaseModel,),
        permission_classes=permission_classes,
        extensions=extensions,
    )
    return strawberry.pydantic.type(base) if kind.startswith("decorated_") else base


@pytest.mark.parametrize("base_kind", BASE_KINDS)
@pytest.mark.parametrize("override", ["inherit", "resolver", "computed"])
@pytest.mark.parametrize("execution", ["sync", "async"])
async def test_resolver_and_computed_overrides_keep_permissions(
    base_kind: BaseKind,
    override: Literal["inherit", "resolver", "computed"],
    execution: str,
) -> None:
    base = _base_with_guards(base_kind, permission_classes=[IsStaff])
    if override == "inherit":

        class Child(base, pydantic.BaseModel):
            pass

    else:
        Child = _declare_label(override, (base, pydantic.BaseModel))

    schema = _schema(strawberry.pydantic.type(Child))
    query = "{ value { label } }"
    result = (
        schema.execute_sync(query)
        if execution == "sync"
        else await schema.execute(query)
    )

    assert result.data is None
    assert result.errors
    assert [error.message for error in result.errors] == ["Staff only"]


@pytest.mark.parametrize("base_kind", UNDECORATED_BASE_KINDS)
@pytest.mark.parametrize("middle_kind", ["resolver", "computed"])
@pytest.mark.parametrize("override_kind", ["inherit", "resolver", "computed"])
def test_undecorated_override_chains_keep_permissions(
    base_kind: BaseKind,
    middle_kind: FieldKind,
    override_kind: Literal["inherit", "resolver", "computed"],
) -> None:
    base = _base_with_guards(base_kind, permission_classes=[IsStaff])
    middle_bases = (
        (base,)
        if base_kind == "mixin_resolver" and middle_kind == "resolver"
        else (base, pydantic.BaseModel)
    )
    middle = _declare_label(middle_kind, middle_bases)
    if override_kind == "inherit":

        class Child(middle, pydantic.BaseModel):
            pass

    else:
        Child = _declare_label(override_kind, (middle, pydantic.BaseModel))

    assert _query(strawberry.pydantic.type(Child), "label") == "Staff only"


@pytest.mark.parametrize("base_kind", BASE_KINDS)
@pytest.mark.parametrize("override_kind", ["resolver", "computed"])
def test_resolver_and_computed_overrides_can_explicitly_remove_guards(
    base_kind: BaseKind, override_kind: FieldKind
) -> None:
    base = _base_with_guards(
        base_kind, permission_classes=[IsStaff], extensions=[PrefixExtension()]
    )
    child = _declare_label(
        override_kind,
        (base, pydantic.BaseModel),
        permission_classes=[],
        extensions=[],
    )

    assert _query(strawberry.pydantic.type(child), "label") == {
        "value": {"label": "value"}
    }

    @strawberry.pydantic.type
    class Sibling(base, pydantic.BaseModel):
        pass

    assert _query(Sibling, "label") == "Staff only"


@pytest.mark.parametrize(
    ("base_kind", "override"),
    [(kind, "inherit") for kind in BASE_KINDS]
    + [("computed", "computed"), ("decorated_computed", "computed")],
)
@pytest.mark.parametrize("execution", ["sync", "async"])
async def test_inherited_resolver_and_computed_extensions(
    base_kind: BaseKind, override: Literal["inherit", "computed"], execution: str
) -> None:
    base = _base_with_guards(base_kind, extensions=[PrefixExtension()])
    if override == "inherit":

        class Child(base, pydantic.BaseModel):
            pass

    else:
        Child = _declare_label(override, (base,))

    schema = _schema(strawberry.pydantic.type(Child))
    query = "{ value { label } }"
    result = (
        schema.execute_sync(query)
        if execution == "sync"
        else await schema.execute(query)
    )

    assert not result.errors
    assert result.data == {"value": {"label": "guarded:value"}}


@pytest.mark.parametrize(
    ("base_kind", "override_kind"),
    [
        (kind, override)
        for kind in BASE_KINDS
        for override in ("resolver", "computed")
        if not ("computed" in kind and override == "computed")
    ],
)
@pytest.mark.raises_strawberry_exception(
    GuardedFieldOverrideError,
    match="Field `label` .* changes the resolver .* that has extensions",
)
def test_resolver_changes_must_explicitly_specify_extensions(
    base_kind: BaseKind, override_kind: FieldKind
) -> None:
    base = _base_with_guards(base_kind, extensions=[PrefixExtension()])
    child = _declare_label(override_kind, (base, pydantic.BaseModel))
    strawberry.pydantic.type(child)


@pytest.mark.parametrize(
    ("base_kind", "override_kind"),
    [(kind, "plain_computed") for kind in BASE_KINDS]
    + [(kind, "plain_data") for kind in BASE_KINDS if "computed" not in kind],
)
@pytest.mark.parametrize("guard", ["permission", "extension"])
@pytest.mark.parametrize("undecorated_middle", [False, True])
@pytest.mark.raises_strawberry_exception(
    GuardedFieldOverrideError, match="Field `label`"
)
def test_plain_overrides_cannot_drop_resolver_or_computed_guards(
    base_kind: BaseKind,
    override_kind: FieldKind,
    guard: str,
    undecorated_middle: bool,
) -> None:
    base = _base_with_guards(
        base_kind,
        permission_classes=[IsStaff] if guard == "permission" else None,
        extensions=[PrefixExtension()] if guard == "extension" else None,
    )
    middle = _declare_label(override_kind, (base, pydantic.BaseModel))
    if undecorated_middle:

        class Child(middle):
            pass

    else:
        Child = middle

    strawberry.pydantic.type(Child)


@pytest.mark.parametrize("first_kind", UNDECORATED_BASE_KINDS)
@pytest.mark.parametrize("second_kind", UNDECORATED_BASE_KINDS)
@pytest.mark.parametrize("guard", ["permission", "extension"])
@pytest.mark.parametrize("guarded_first", [False, True])
@pytest.mark.raises_strawberry_exception(
    ConflictingInheritedFieldsError, match="Field `label`"
)
def test_unrelated_resolver_and_computed_guards_conflict_in_both_base_orders(
    first_kind: BaseKind, second_kind: BaseKind, guard: str, guarded_first: bool
) -> None:
    guarded = _base_with_guards(
        first_kind,
        permission_classes=[IsStaff] if guard == "permission" else None,
        extensions=[PrefixExtension()] if guard == "extension" else None,
    )
    public = _base_with_guards(second_kind)
    bases = (guarded, public) if guarded_first else (public, guarded)

    @strawberry.pydantic.type
    class Child(*bases, pydantic.BaseModel):
        pass


@pytest.mark.parametrize("base_kind", UNDECORATED_BASE_KINDS)
@pytest.mark.parametrize("guard", ["permission", "extension"])
@pytest.mark.parametrize("guarded_first", [False, True])
def test_explicit_overrides_resolve_inherited_guard_conflicts(
    base_kind: BaseKind, guard: str, guarded_first: bool
) -> None:
    guarded = _base_with_guards(
        base_kind,
        permission_classes=[IsStaff] if guard == "permission" else None,
        extensions=[PrefixExtension()] if guard == "extension" else None,
    )
    public = _base_with_guards(base_kind)
    bases = (guarded, public) if guarded_first else (public, guarded)
    child = _declare_label(
        "resolver", (*bases, pydantic.BaseModel), permission_classes=[], extensions=[]
    )

    assert _query(strawberry.pydantic.type(child), "label") == {
        "value": {"label": "value"}
    }


@pytest.mark.parametrize("base_kind", BASE_KINDS)
async def test_async_resolver_overrides_keep_inherited_permissions(
    base_kind: BaseKind,
) -> None:
    base = _base_with_guards(base_kind, permission_classes=[IsStaff])

    @strawberry.pydantic.type
    class Child(base, pydantic.BaseModel):
        @strawberry.pydantic.field(description="Async label")
        async def label(self) -> str:
            return "value"

    result = await _schema(Child).execute("{ value { label } }")

    assert result.data is None
    assert result.errors
    assert [error.message for error in result.errors] == ["Staff only"]


@pytest.mark.parametrize("base_kind", BASE_KINDS)
async def test_async_resolver_overrides_can_explicitly_replace_extensions(
    base_kind: BaseKind,
) -> None:
    base = _base_with_guards(base_kind, extensions=[PrefixExtension()])

    @strawberry.pydantic.type
    class Child(base, pydantic.BaseModel):
        @strawberry.pydantic.field(extensions=[PrefixExtension()])
        async def label(self) -> str:
            return "value"

    result = await _schema(Child).execute("{ value { label } }")

    assert not result.errors
    assert result.data == {"value": {"label": "guarded:value"}}


@pytest.mark.parametrize("base_kind", BASE_KINDS)
@pytest.mark.parametrize("guard", ["permission", "extension"])
def test_diamond_inheritance_preserves_a_shared_guard_declaration(
    base_kind: BaseKind, guard: str
) -> None:
    base = _base_with_guards(
        base_kind,
        permission_classes=[IsStaff] if guard == "permission" else None,
        extensions=[PrefixExtension()] if guard == "extension" else None,
    )

    class Left(base):
        pass

    class Right(base):
        pass

    @strawberry.pydantic.type
    class Child(Left, Right, pydantic.BaseModel):
        pass

    assert _query(Child, "label") == (
        "Staff only" if guard == "permission" else {"value": {"label": "guarded:value"}}
    )


@pytest.mark.parametrize("base_kind", UNDECORATED_BASE_KINDS)
@pytest.mark.raises_strawberry_exception(
    ConflictingInheritedFieldsError, match="Field `label`"
)
def test_independently_declared_extensions_conflict_even_with_the_same_class(
    base_kind: BaseKind,
) -> None:
    first = _base_with_guards(base_kind, extensions=[PrefixExtension()])
    second = _base_with_guards(base_kind, extensions=[PrefixExtension()])

    @strawberry.pydantic.type
    class Child(first, second, pydantic.BaseModel):
        pass


@pytest.mark.parametrize("base_kind", UNDECORATED_BASE_KINDS)
@pytest.mark.parametrize("guarded", [False, True])
def test_deep_undecorated_override_chains_have_bounded_work(
    base_kind: BaseKind, guarded: bool, mocker: MockerFixture
) -> None:
    base = _base_with_guards(
        base_kind, permission_classes=[IsStaff] if guarded else None
    )
    declarations = [base]
    for _ in range(12):
        base = _declare_label(
            "computed" if base_kind == "computed" else "resolver", (base,)
        )
        declarations.append(base)

    lookup = mocker.spy(pydantic_fields, "get_resolver_field")
    label_ids = {id(vars(declaration)["label"]) for declaration in declarations}

    @strawberry.pydantic.type
    class Child(base, pydantic.BaseModel):
        pass

    assert _query(Child, "label") == (
        "Staff only" if guarded else {"value": {"label": "value"}}
    )

    # Allow the normal MRO attribute scans without relying on wall-clock timing.
    # Each declaration must take bounded work, including unguarded declarations.
    label_lookups = sum(id(call.args[0]) in label_ids for call in lookup.call_args_list)
    assert label_lookups <= 8 * len(declarations)
