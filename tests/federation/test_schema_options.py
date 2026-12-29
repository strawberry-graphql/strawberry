import warnings

import pytest

import strawberry
from strawberry.schema.config import StrawberryConfig

DEPRECATION_MATCH = "Passing `config=StrawberryConfig"


def test_accepts_direct_options():
    @strawberry.federation.type
    class Query:
        hello_world: str

    schema = strawberry.federation.Schema(query=Query, auto_camel_case=False)

    assert "hello_world" in str(schema)
    assert schema.config.name_converter.auto_camel_case is False


def test_no_deprecation_warning_by_default():
    @strawberry.federation.type
    class Query:
        hello: str

    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)

        strawberry.federation.Schema(query=Query)


def test_no_deprecation_warning_when_using_direct_options():
    @strawberry.federation.type
    class Query:
        hello: str

    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)

        strawberry.federation.Schema(query=Query, auto_camel_case=False)


def test_config_is_still_supported_but_deprecated():
    @strawberry.federation.type
    class Query:
        hello_world: str

    with pytest.warns(DeprecationWarning, match=DEPRECATION_MATCH) as records:
        schema = strawberry.federation.Schema(
            query=Query, config=StrawberryConfig(auto_camel_case=False)
        )

    assert len(records) == 1
    assert records[0].filename == __file__
    assert "hello_world" in str(schema)


def test_config_together_with_direct_options_raises():
    @strawberry.federation.type
    class Query:
        hello: str

    with pytest.raises(TypeError, match="auto_camel_case"):
        strawberry.federation.Schema(
            query=Query,
            config=StrawberryConfig(),
            auto_camel_case=False,
        )
