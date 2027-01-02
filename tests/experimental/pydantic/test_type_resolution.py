"""Tests for resolving the type of pydantic model instances in unions and interfaces."""

from typing import Any

import pydantic
import pytest

import strawberry
from strawberry.permission import BasePermission


class HasClearance(BasePermission):
    message = "Clearance required"

    def has_permission(self, source: Any, info: strawberry.Info, **kwargs: Any) -> bool:
        return False


class DocumentModel(pydantic.BaseModel):
    id: int
    body: str


class ConfidentialDocumentModel(DocumentModel):
    clearance: int


class PublicDocumentModel(DocumentModel):
    pass


@strawberry.experimental.pydantic.interface(DocumentModel)
class DocumentInterface:
    id: strawberry.auto


@strawberry.experimental.pydantic.type(DocumentModel)
class Document(DocumentInterface):
    id: strawberry.auto
    body: strawberry.auto


@strawberry.experimental.pydantic.type(ConfidentialDocumentModel)
class ConfidentialDocument(DocumentInterface):
    id: strawberry.auto
    clearance: strawberry.auto
    body: strawberry.auto = strawberry.field(permission_classes=[HasClearance])


@pytest.mark.parametrize("field", ["union", "interface"])
def test_sub_model_instances_resolve_to_their_own_type(field: str):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Document | ConfidentialDocument:
            return ConfidentialDocumentModel(id=2, body="secret", clearance=3)  # type: ignore[return-value]

        @strawberry.field
        def interface(self) -> DocumentInterface:
            return ConfidentialDocumentModel(id=2, body="secret", clearance=3)  # type: ignore[return-value]

    schema = strawberry.Schema(query=Query, types=[Document, ConfidentialDocument])

    result = schema.execute_sync(
        f"""{{
            {field} {{
                __typename
                ... on Document {{ body }}
                ... on ConfidentialDocument {{ body }}
            }}
        }}"""
    )

    assert result.data is None
    assert result.errors is not None
    assert result.errors[0].message == "Clearance required"
    assert "secret" not in str(result)


@pytest.mark.parametrize("field", ["union", "interface"])
def test_sub_model_instances_without_a_type_resolve_to_their_parents(field: str):
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Document | ConfidentialDocument:
            return PublicDocumentModel(id=1, body="public")  # type: ignore[return-value]

        @strawberry.field
        def interface(self) -> DocumentInterface:
            return PublicDocumentModel(id=1, body="public")  # type: ignore[return-value]

    schema = strawberry.Schema(query=Query, types=[Document, ConfidentialDocument])

    result = schema.execute_sync(f"{{ {field} {{ __typename }} }}")

    assert not result.errors
    assert result.data == {field: {"__typename": "Document"}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_sub_model_instances_resolve_to_their_parents_where_their_type_is_not_possible(
    field: str,
):
    class PageModel(pydantic.BaseModel):
        id: int

    class DraftPageModel(PageModel):
        author: str

    class ArchivedDraftPageModel(DraftPageModel):
        pass

    @strawberry.interface
    class Result:
        id: int

    @strawberry.experimental.pydantic.type(PageModel)
    class PageResult(Result):
        id: strawberry.auto

    @strawberry.type
    class Failure(Result):
        message: str

    # the type of the sub-model is in the schema, but it's not a possible type
    # of the union or of the interface
    @strawberry.experimental.pydantic.type(DraftPageModel)
    class DraftPage:
        id: strawberry.auto
        author: strawberry.auto

    @strawberry.type
    class Query:
        draft: DraftPage

        @strawberry.field
        def union(self) -> list[PageResult | Failure]:
            return [  # type: ignore[list-item]
                DraftPageModel(id=2, author="ada"),
                ArchivedDraftPageModel(id=3, author="ada"),
            ]

        @strawberry.field
        def interface(self) -> list[Result]:
            return [  # type: ignore[list-item]
                DraftPageModel(id=2, author="ada"),
                ArchivedDraftPageModel(id=3, author="ada"),
            ]

    schema = strawberry.Schema(query=Query, types=[PageResult, Failure])

    result = schema.execute_sync(
        f"{{ {field} {{ __typename ... on PageResult {{ id }} }} }}"
    )

    assert not result.errors
    assert result.data == {
        field: [
            {"__typename": "PageResult", "id": 2},
            {"__typename": "PageResult", "id": 3},
        ]
    }


def test_model_instances_resolve_to_their_type_in_any_order():
    @strawberry.type
    class Query:
        @strawberry.field
        def documents(self) -> list[Document | ConfidentialDocument]:
            return [  # type: ignore[list-item]
                DocumentModel(id=1, body="public"),
                ConfidentialDocumentModel(id=2, body="secret", clearance=3),
            ]

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ documents { __typename } }")

    assert not result.errors
    assert result.data == {
        "documents": [
            {"__typename": "Document"},
            {"__typename": "ConfidentialDocument"},
        ]
    }


def test_fields_typed_with_the_parent_type_accept_sub_model_instances():
    @strawberry.type
    class Query:
        @strawberry.field
        def document(self) -> Document:
            return ConfidentialDocumentModel(id=2, body="body", clearance=3)  # type: ignore[return-value]

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ document { __typename body } }")

    assert not result.errors
    assert result.data == {"document": {"__typename": "Document", "body": "body"}}


def test_converted_instances_still_resolve():
    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Document | ConfidentialDocument:
            return ConfidentialDocument.from_pydantic(
                ConfidentialDocumentModel(id=2, body="secret", clearance=3)
            )

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ union { __typename } }")

    assert not result.errors
    assert result.data == {"union": {"__typename": "ConfidentialDocument"}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_plain_subclasses_do_not_claim_model_instances(field: str):
    class UserModel(pydantic.BaseModel):
        id: int
        name: str
        password_hash: str

    @strawberry.experimental.pydantic.interface(UserModel)
    class Account:
        id: strawberry.auto

    @strawberry.experimental.pydantic.type(UserModel)
    class User(Account):
        id: strawberry.auto
        name: strawberry.auto

    @strawberry.type
    class StaffUser(User):
        password_hash: str

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> StaffUser | User:
            return UserModel(id=1, name="ada", password_hash="secret")  # type: ignore[return-value]

        @strawberry.field
        def interface(self) -> Account:
            return UserModel(id=1, name="ada", password_hash="secret")  # type: ignore[return-value]

    schema = strawberry.Schema(query=Query, types=[StaffUser, User])

    result = schema.execute_sync(
        f"{{ {field} {{ __typename ... on StaffUser {{ passwordHash }} }} }}"
    )

    assert not result.errors
    assert result.data == {field: {"__typename": "User"}}


def test_plain_subclasses_claim_model_instances_where_their_base_is_not_possible():
    class UserModel(pydantic.BaseModel):
        id: int
        email: str

    @strawberry.experimental.pydantic.type(UserModel)
    class User:
        id: strawberry.auto
        email: strawberry.auto

    @strawberry.type
    class PublicUser(User):
        pass

    @strawberry.type
    class Missing:
        reason: str

    @strawberry.type
    class Query:
        @strawberry.field
        def user(self) -> PublicUser | Missing:
            return UserModel(id=1, email="ada@example.com")  # type: ignore[return-value]

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ user { __typename ... on PublicUser { id } } }")

    assert not result.errors
    assert result.data == {"user": {"__typename": "PublicUser", "id": 1}}


@pytest.mark.parametrize("field", ["union", "interface"])
def test_other_registrations_do_not_change_an_existing_schema(field: str):
    class PostModel(pydantic.BaseModel):
        id: int

    class DraftModel(PostModel):
        pass

    @strawberry.interface
    class Result:
        id: int

    @strawberry.experimental.pydantic.type(PostModel, all_fields=True)
    class Post(Result):
        pass

    @strawberry.experimental.pydantic.type(DraftModel, all_fields=True)
    class Draft(Result):
        pass

    @strawberry.type
    class Query:
        @strawberry.field
        def union(self) -> Post | Draft:
            return DraftModel(id=1)  # type: ignore[return-value]

        @strawberry.field
        def interface(self) -> Result:
            return DraftModel(id=1)  # type: ignore[return-value]

    schema = strawberry.Schema(query=Query, types=[Post, Draft])
    query = f"{{ {field} {{ __typename }} }}"
    expected = {field: {"__typename": "Draft"}}
    assert schema.execute_sync(query).data == expected

    @strawberry.experimental.pydantic.type(DraftModel, all_fields=True)
    class OtherDraft:
        pass

    assert schema.execute_sync(query).data == expected


async def test_custom_interface_resolver_can_choose_the_parent_model():
    @strawberry.interface
    class Named:
        id: int

        @classmethod
        def resolve_type(cls, obj: Any, info: Any, abstract_type: Any) -> str:
            return "Parent"

    @strawberry.experimental.pydantic.type(DocumentModel)
    class Parent(Named):
        id: strawberry.auto

    @strawberry.experimental.pydantic.type(ConfidentialDocumentModel)
    class Child(Named):
        id: strawberry.auto

    @strawberry.type
    class Query:
        @strawberry.field
        def document(self) -> Named:
            return ConfidentialDocumentModel(id=2, body="secret", clearance=3)  # type: ignore[return-value]

    schema = strawberry.Schema(query=Query, types=[Parent, Child])
    query = "{ document { __typename id } }"
    for result in (schema.execute_sync(query), await schema.execute(query)):
        assert not result.errors
        assert result.data == {"document": {"__typename": "Parent", "id": 2}}
