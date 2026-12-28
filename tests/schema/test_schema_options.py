import warnings
from typing import NewType

import pytest

import strawberry
from strawberry.printer import print_schema
from strawberry.schema.config import StrawberryConfig
from strawberry.schema.name_converter import NameConverter
from strawberry.types.info import Info

DEPRECATION_MATCH = "Passing `config=StrawberryConfig"


def test_defaults_match_an_empty_config():
    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(query=Query)
    defaults = StrawberryConfig()

    assert schema.config.relay_max_results == defaults.relay_max_results
    assert schema.config.info_class is defaults.info_class
    assert schema.config.batching_config is None
    assert schema.config.name_converter.auto_camel_case is True


def test_auto_camel_case():
    @strawberry.type
    class Query:
        hello_world: str

    schema = strawberry.Schema(query=Query, auto_camel_case=False)

    assert "hello_world" in str(schema)
    assert schema.config.name_converter.auto_camel_case is False


def test_name_converter():
    class UpperCaseNameConverter(NameConverter):
        def get_graphql_name(self, obj) -> str:
            return super().get_graphql_name(obj).upper()

    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(query=Query, name_converter=UpperCaseNameConverter())

    assert "HELLO" in str(schema)


def test_default_resolver():
    def custom_resolver(obj, field):
        return "from custom resolver"

    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(query=Query, default_resolver=custom_resolver)

    assert schema.config.default_resolver is custom_resolver

    result = schema.execute_sync("{ hello }", root_value=object())

    assert not result.errors
    assert result.data == {"hello": "from custom resolver"}


def test_relay_max_results():
    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(query=Query, relay_max_results=10)

    assert schema.config.relay_max_results == 10


def test_relay_use_legacy_global_id():
    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(query=Query, relay_use_legacy_global_id=True)

    assert schema.config.relay_use_legacy_global_id is True


def test_disable_field_suggestions():
    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(query=Query, disable_field_suggestions=True)
    result = schema.execute_sync("{ hell }")

    assert result.errors
    assert "Did you mean" not in result.errors[0].message


def test_info_class():
    class CustomInfo(Info):
        @property
        def custom_value(self) -> str:
            return "custom"

    seen_info = None

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self, info: Info) -> str:
            nonlocal seen_info
            seen_info = info
            return "world"

    schema = strawberry.Schema(query=Query, info_class=CustomInfo)
    result = schema.execute_sync("{ hello }")

    assert not result.errors
    assert isinstance(seen_info, CustomInfo)
    assert seen_info.custom_value == "custom"


def test_enable_experimental_incremental_execution():
    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(
        query=Query, enable_experimental_incremental_execution=True
    )

    assert schema.config.enable_experimental_incremental_execution is True


def test_scalar_map():
    MyString = NewType("MyString", str)

    @strawberry.type
    class Query:
        @strawberry.field
        def shout(self) -> MyString:
            return MyString("hello")

    schema = strawberry.Schema(
        query=Query,
        scalar_map={
            MyString: strawberry.scalar(
                name="MyString",
                serialize=lambda v: v.upper(),
                parse_value=lambda v: v.lower(),
            )
        },
    )

    result = schema.execute_sync("{ shout }")

    assert not result.errors
    assert result.data == {"shout": "HELLO"}


def test_max_batch_operations():
    @strawberry.type
    class Query:
        hello: str

    schema = strawberry.Schema(query=Query, max_batch_operations=5)

    assert schema.config.batching_config == {"max_operations": 5}


def test_sort_schema():
    @strawberry.type
    class Query:
        c_field: str
        a_field: str

    schema = strawberry.Schema(query=Query, sort_schema=True)
    printed = print_schema(schema)

    assert printed.index("aField") < printed.index("cField")


def test_several_options_together():
    @strawberry.type
    class Query:
        hello_world: str

    schema = strawberry.Schema(
        query=Query,
        auto_camel_case=False,
        relay_max_results=50,
        max_batch_operations=3,
    )

    assert schema.config.name_converter.auto_camel_case is False
    assert schema.config.relay_max_results == 50
    assert schema.config.batching_config == {"max_operations": 3}


def test_no_deprecation_warning_when_using_direct_options():
    @strawberry.type
    class Query:
        hello: str

    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)

        strawberry.Schema(query=Query, auto_camel_case=False)


def test_config_is_still_supported_but_deprecated():
    @strawberry.type
    class Query:
        hello_world: str

    with pytest.warns(DeprecationWarning, match=DEPRECATION_MATCH):
        schema = strawberry.Schema(
            query=Query, config=StrawberryConfig(auto_camel_case=False)
        )

    assert "hello_world" in str(schema)


def test_deprecation_warning_points_at_the_caller():
    @strawberry.type
    class Query:
        hello: str

    with pytest.warns(DeprecationWarning, match=DEPRECATION_MATCH) as records:
        strawberry.Schema(query=Query, config=StrawberryConfig())

    assert records[0].filename == __file__


def test_batching_config_deprecation_points_at_max_batch_operations():
    @strawberry.type
    class Query:
        hello: str

    with pytest.warns(DeprecationWarning, match="`max_batch_operations=10`") as records:
        schema = strawberry.Schema(
            query=Query,
            config=StrawberryConfig(batching_config={"max_operations": 10}),
        )

    assert len(records) == 1
    assert schema.config.batching_config == {"max_operations": 10}


def test_config_together_with_direct_options_raises():
    @strawberry.type
    class Query:
        hello: str

    with pytest.raises(TypeError, match="auto_camel_case"):
        strawberry.Schema(
            query=Query,
            config=StrawberryConfig(),
            auto_camel_case=False,
        )
