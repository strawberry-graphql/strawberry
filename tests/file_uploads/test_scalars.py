from io import BytesIO
from typing import NamedTuple

import pytest

import strawberry
from strawberry.exceptions import StrawberryInputCoercionError
from strawberry.file_uploads import Upload


class _SanicLikeFile(NamedTuple):
    type: str
    body: bytes
    name: str


@strawberry.input
class FolderInput:
    files: list[Upload]


@strawberry.type
class Query:
    @strawberry.field
    def read_upload(self, file: Upload) -> str:
        if isinstance(file, (bytes, bytearray)):
            return bytes(file).decode()
        if hasattr(file, "read"):
            return file.read().decode()
        return file.body.decode()

    @strawberry.field
    def read_optional_upload(self, file: Upload | None = None) -> str:
        if file is None:
            return "empty"
        return file.read().decode()

    @strawberry.field
    def read_folder(self, folder: FolderInput) -> list[str]:
        return [f.read().decode() for f in folder.files]


schema = strawberry.Schema(query=Query)


@pytest.mark.parametrize(
    "file_value",
    [
        BytesIO(b"hello"),
        b"hello",
        bytearray(b"hello"),
        _SanicLikeFile(type="text/plain", body=b"hello", name="hello.txt"),
    ],
)
def test_upload_accepts_valid_file_values(file_value: object):
    result = schema.execute_sync(
        "query($file: Upload!) { readUpload(file: $file) }",
        variable_values={"file": file_value},
    )

    assert result.errors is None
    assert result.data == {"readUpload": "hello"}


def test_optional_upload_accepts_null_literal_and_none_variable():
    literal_null = schema.execute_sync("{ readOptionalUpload(file: null) }")
    assert literal_null.errors is None
    assert literal_null.data == {"readOptionalUpload": "empty"}

    default_omitted = schema.execute_sync("{ readOptionalUpload }")
    assert default_omitted.errors is None
    assert default_omitted.data == {"readOptionalUpload": "empty"}

    variable_null = schema.execute_sync(
        "query($file: Upload = null) { readOptionalUpload(file: $file) }",
        variable_values={"file": None},
    )
    assert variable_null.errors is None
    assert variable_null.data == {"readOptionalUpload": "empty"}


@pytest.mark.parametrize(
    ("query", "variables", "expected_literal"),
    [
        ("query { readUpload(file: 1) }", None, "1"),
        ('query { readUpload(file: "text.txt") }', None, '"text.txt"'),
        ("query { readUpload(file: true) }", None, "true"),
        ("query { readUpload(file: {}) }", None, "{  }"),
        (
            "query($file: Upload!) { readUpload(file: [$file]) }",
            {"file": BytesIO(b"hello")},
            "[$file]",
        ),
    ],
)
def test_upload_rejects_query_literals(
    query: str, variables: dict[str, object] | None, expected_literal: str
):
    result = schema.execute_sync(query, variable_values=variables)

    assert result.errors is not None
    (error,) = result.errors
    assert isinstance(error, StrawberryInputCoercionError)
    assert (
        error.message
        == f"Upload scalar cannot be specified as a literal, found: {expected_literal}."
    )
    assert error.locations is not None


@pytest.mark.parametrize(
    "invalid_value",
    [
        1,
        1.5,
        True,
        "not-a-file",
        [BytesIO(b"hello")],
        {"file": "not-a-file"},
    ],
)
def test_upload_rejects_invalid_variable_values(invalid_value: object):
    result = schema.execute_sync(
        "query($file: Upload!) { readUpload(file: $file) }",
        variable_values={"file": invalid_value},
    )

    assert result.errors is not None
    (error,) = result.errors
    assert isinstance(error.original_error, StrawberryInputCoercionError)
    assert "Value cannot represent an Upload:" in error.message
    assert "Expected a file upload." in error.message


def test_upload_rejects_invalid_item_in_nested_input_list():
    result = schema.execute_sync(
        "query($folder: FolderInput!) { readFolder(folder: $folder) }",
        variable_values={"folder": {"files": [BytesIO(b"ok"), "not-a-file"]}},
    )

    assert result.errors is not None
    (error,) = result.errors
    assert isinstance(error.original_error, StrawberryInputCoercionError)
    assert "Value cannot represent an Upload:" in error.message
