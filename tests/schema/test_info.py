import dataclasses
import datetime as dt
import json
from enum import Enum
from typing import Annotated, Any, Optional

import pytest
from pytest_mock import MockerFixture

import strawberry
from strawberry.directive import DirectiveLocation, DirectiveValue
from strawberry.schema.config import StrawberryConfig
from strawberry.types import nodes
from strawberry.types.arguments import InputContext
from strawberry.types.base import StrawberryOptional, get_object_definition
from strawberry.types.nodes import FragmentSpread, InlineFragment, SelectedField
from strawberry.types.unset import UNSET


def test_info_has_the_correct_shape():
    my_context = "123"
    root_value = "ABC"

    @strawberry.type
    class Result:
        field_name: str
        python_name: str
        selected_field: str
        operation: str
        path: str
        variable_values: str
        context_equal: bool
        root_equal: bool
        return_type: str
        schema_print: str

    @strawberry.type
    class Query:
        @strawberry.field
        def hello_world(self, info: strawberry.Info[str, str]) -> Result:
            return Result(
                path="".join([str(p) for p in info.path.as_list()]),
                operation=str(info.operation),
                field_name=info.field_name,
                python_name=info.python_name,
                selected_field=json.dumps(dataclasses.asdict(*info.selected_fields)),
                variable_values=str(info.variable_values),
                context_equal=info.context == my_context,
                root_equal=info.root_value == root_value,
                return_type=str(info.return_type),
                schema_print=info.schema.as_str(),
            )

    schema = strawberry.Schema(query=Query)

    query = """{
        helloWorld {
            fieldName
            pythonName
            selectedField
            contextEqual
            operation
            path
            rootEqual
            variableValues
            returnType
            schemaPrint
        }
    }"""

    result = schema.execute_sync(query, context_value=my_context, root_value=root_value)

    assert not result.errors
    assert result.data
    info = result.data["helloWorld"]
    assert info.pop("operation").startswith("OperationDefinitionNode at")
    field = json.loads(info.pop("selectedField"))
    selections = {selection["name"] for selection in field.pop("selections")}
    assert selections == {
        "selectedField",
        "path",
        "rootEqual",
        "operation",
        "contextEqual",
        "variableValues",
        "returnType",
        "fieldName",
        "pythonName",
        "schemaPrint",
    }
    assert field == {
        "name": "helloWorld",
        "directives": {},
        "alias": None,
        "arguments": {},
    }
    assert info == {
        "fieldName": "helloWorld",
        "pythonName": "hello_world",
        "path": "helloWorld",
        "contextEqual": True,
        "rootEqual": True,
        "variableValues": "{}",
        "returnType": "<class 'tests.schema.test_info.test_info_has_the_correct_shape.<locals>.Result'>",
        "schemaPrint": schema.as_str(),
    }


def test_info_field_fragments():
    @strawberry.type
    class Result:
        ok: bool

    selected_fields = None

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self, info: strawberry.Info[str, str]) -> Result:
            nonlocal selected_fields
            selected_fields = info.selected_fields
            return Result(ok=True)

    schema = strawberry.Schema(query=Query)
    query = """{
        hello {
            ... on Result {
                k: ok @include(if: true)
            }
            ...frag
        }
    }

    fragment frag on Result {
        ok
    }
    """
    result = schema.execute_sync(query)

    assert not result.errors
    assert selected_fields == [
        SelectedField(
            name="hello",
            directives={},
            alias=None,
            arguments={},
            selections=[
                InlineFragment(
                    type_condition="Result",
                    directives={},
                    selections=[
                        SelectedField(
                            name="ok",
                            alias="k",
                            arguments={},
                            directives={
                                "include": {
                                    "if": True,
                                },
                            },
                            selections=[],
                        )
                    ],
                ),
                FragmentSpread(
                    name="frag",
                    directives={},
                    type_condition="Result",
                    selections=[
                        SelectedField(
                            name="ok",
                            directives={},
                            arguments={},
                            selections=[],
                        )
                    ],
                ),
            ],
        )
    ]


def test_info_selected_fields_converts_each_fragment_once(mocker: MockerFixture):
    selected_fields = None

    @strawberry.type
    class Result:
        ok: bool

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self, info: strawberry.Info[str, str]) -> Result:
            nonlocal selected_fields
            selected_fields = info.selected_fields
            return Result(ok=True)

    schema = strawberry.Schema(query=Query)
    spy = mocker.spy(nodes, "convert_selections")

    # every fragment spreads the next one twice: converting a fragment again
    # for every spread would build 2 ** 10 selections
    levels = 10
    fragments = "\n".join(
        f"fragment F{i} on Result {{ ...F{i + 1} ...F{i + 1} }}" for i in range(levels)
    )
    query = f"""
    {{ hello {{ ...F0 }} }}
    {fragments}
    fragment F{levels} on Result {{ ok }}
    """
    result = schema.execute_sync(query)

    assert not result.errors
    assert result.data == {"hello": {"ok": True}}
    # the top-level selection, the field's own selection set and one
    # conversion per fragment definition (F0 to F10)
    assert spy.call_count == levels + 3

    assert selected_fields is not None
    (hello,) = selected_fields
    (f0,) = hello.selections
    assert isinstance(f0, FragmentSpread)
    first, second = f0.selections
    assert isinstance(first, FragmentSpread)
    assert isinstance(second, FragmentSpread)
    # both spreads share the converted fragment
    assert first.selections is second.selections
    assert first == second


def test_info_arguments():
    @strawberry.input
    class TestInput:
        name: str
        age: int | None = UNSET

    selected_fields = None

    @strawberry.type
    class Query:
        @strawberry.field
        def test_arg(
            self,
            info: strawberry.Info[str, str],
            input: TestInput,
            another_arg: bool = True,
        ) -> str:
            nonlocal selected_fields
            selected_fields = info.selected_fields
            return "Hi"

    schema = strawberry.Schema(query=Query)

    query = """{
        testArg(input: {name: "hi"})
    }
    """
    result = schema.execute_sync(query)

    assert not result.errors
    assert selected_fields == [
        SelectedField(
            name="testArg",
            directives={},
            arguments={
                "input": {
                    "name": "hi",
                },
            },
            selections=[],
        )
    ]

    query = """query TestQuery($input: TestInput!) {
        testArg(input: $input)
    }
    """
    result = schema.execute_sync(
        query,
        variable_values={
            "input": {
                "name": "hi",
                "age": 10,
            },
        },
    )
    assert not result.errors
    assert selected_fields == [
        SelectedField(
            name="testArg",
            directives={},
            arguments={
                "input": {
                    "name": "hi",
                    "age": 10,
                },
            },
            selections=[],
        )
    ]


def test_info_inline_fragment_without_type_condition():
    @strawberry.type
    class Result:
        ok: bool

    selected_fields = None

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self, info: strawberry.Info[str, str]) -> Result:
            nonlocal selected_fields
            selected_fields = info.selected_fields
            return Result(ok=True)

    schema = strawberry.Schema(query=Query)
    query = """
    query ($flag: Boolean!) {
        hello {
            ... @include(if: $flag) {
                ok
            }
        }
    }
    """
    result = schema.execute_sync(query, variable_values={"flag": True})

    assert not result.errors
    assert selected_fields == [
        SelectedField(
            name="hello",
            directives={},
            alias=None,
            arguments={},
            selections=[
                InlineFragment(
                    type_condition=None,
                    directives={"include": {"if": True}},
                    selections=[
                        SelectedField(
                            name="ok",
                            directives={},
                            arguments={},
                            selections=[],
                        )
                    ],
                ),
            ],
        )
    ]


def test_info_selected_fields_undefined_variable():
    @strawberry.type
    class Result:
        ok: bool

    selected_fields = None

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(
            self, info: strawberry.Info[str, str], optional_input: str | None = "hi"
        ) -> Result:
            nonlocal selected_fields
            selected_fields = info.selected_fields
            return Result(ok=True)

    schema = strawberry.Schema(query=Query)
    query = """
    query MyQuery($optionalInput: String) {
        hello(optionalInput: $optionalInput) {
            ok
        }
    }
    """
    result = schema.execute_sync(query, variable_values={})

    assert not result.errors
    assert selected_fields == [
        SelectedField(
            name="hello",
            directives={},
            alias=None,
            arguments={
                "optionalInput": None,
            },
            selections=[
                SelectedField(
                    name="ok",
                    alias=None,
                    arguments={},
                    directives={},
                    selections=[],
                )
            ],
        )
    ]


@pytest.mark.parametrize(
    ("return_type", "return_value"),
    [
        (str, "text"),
        (list[str], ["text"]),
        (Optional[list[int]], None),
    ],
)
def test_return_type_from_resolver(return_type, return_value):
    @strawberry.type
    class Query:
        @strawberry.field
        def field(self, info: strawberry.Info) -> return_type:
            assert info.return_type == return_type
            return return_value

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ field }")

    assert not result.errors
    assert result.data
    assert result.data["field"] == return_value


def test_return_type_from_field():
    def resolver(info: strawberry.Info):
        assert info.return_type is int
        return 0

    @strawberry.type
    class Query:
        field: int = strawberry.field(resolver=resolver)

    schema = strawberry.Schema(query=Query)

    result = schema.execute_sync("{ field }")

    assert not result.errors
    assert result.data
    assert result.data["field"] == 0


def test_get_argument_defintion_helper():
    @strawberry.input
    class TestInput:
        foo: str

    arg_1_def = None
    arg_2_def = None
    missing_arg_def = None

    @strawberry.type
    class Query:
        @strawberry.field
        def field(
            self,
            info: strawberry.Info,
            arg_1: Annotated[str, strawberry.argument(description="Some description")],
            arg_2: TestInput | None = None,
        ) -> str:
            nonlocal arg_1_def, arg_2_def, missing_arg_def
            arg_1_def = info.get_argument_definition("arg_1")
            arg_2_def = info.get_argument_definition("arg_2")
            missing_arg_def = info.get_argument_definition("missing_arg_def")

            return "bar"

    schema = strawberry.Schema(query=Query)
    result = schema.execute_sync('{ field(arg1: "hi") }')

    assert not result.errors
    assert arg_1_def
    assert arg_1_def.type is str
    assert arg_1_def.python_name == "arg_1"
    assert arg_1_def.description == "Some description"

    assert arg_2_def
    assert arg_2_def.python_name == "arg_2"
    assert arg_2_def.default is None
    assert isinstance(arg_2_def.type, StrawberryOptional)
    assert arg_2_def.type.of_type is TestInput

    assert missing_arg_def is None


def test_selected_fields_directives_converts_strawberry_input_types():
    @strawberry.enum
    class FilterMode(Enum):
        EXACT = "exact"
        PREFIX = "prefix"

    @strawberry.input
    class NestedFilterInput:
        case_sensitive: bool

    @strawberry.input
    class FilterDirectiveInput:
        a: str
        b: dt.datetime
        mode: FilterMode
        nested: NestedFilterInput

    @strawberry.directive(
        locations=[
            DirectiveLocation.FIELD,
            DirectiveLocation.INLINE_FRAGMENT,
            DirectiveLocation.FRAGMENT_SPREAD,
        ],
        description="Filter directive",
    )
    def filters(
        value: DirectiveValue[str],
        filter_input: FilterDirectiveInput,
        limit: int = 10,
    ) -> str:
        return value

    captured_fields = None

    @strawberry.type
    class Item:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def item(self, info: strawberry.Info) -> Item:
            nonlocal captured_fields
            captured_fields = info.selected_fields
            return Item(name="ok")

    schema = strawberry.Schema(query=Query, directives=[filters])
    expected_input = FilterDirectiveInput(
        a="1",
        b=dt.datetime(2023, 10, 12, 0, 0),
        mode=FilterMode.EXACT,
        nested=NestedFilterInput(case_sensitive=True),
    )

    result = schema.execute_sync(
        """
        query ($f: FilterDirectiveInput!) {
            item @filters(filterInput: {
                a: "1",
                b: "2023-10-12T00:00:00",
                mode: EXACT,
                nested: { caseSensitive: true }
            }) {
                ... on Item @filters(filterInput: $f, limit: 5) {
                    name @include(if: true)
                }
                ...ItemFrag @filters(filterInput: $f)
            }
        }

        fragment ItemFrag on Item {
            name
        }
        """,
        variable_values={
            "f": {
                "a": "1",
                "b": "2023-10-12T00:00:00",
                "mode": "EXACT",
                "nested": {"caseSensitive": True},
            }
        },
    )

    assert not result.errors
    assert captured_fields is not None
    (item_field,) = captured_fields
    assert item_field.directives == {
        "filters": {"filterInput": expected_input, "limit": 10}
    }

    inline_fragment, fragment_spread = item_field.selections
    assert isinstance(inline_fragment, InlineFragment)
    assert inline_fragment.directives == {
        "filters": {"filterInput": expected_input, "limit": 5}
    }
    (name_field,) = inline_fragment.selections
    assert isinstance(name_field, SelectedField)
    assert name_field.directives == {"include": {"if": True}}

    assert isinstance(fragment_spread, FragmentSpread)
    assert fragment_spread.directives == {
        "filters": {"filterInput": expected_input, "limit": 10}
    }


def test_selected_fields_directives_without_arguments():
    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def marker(value: DirectiveValue[str]) -> str:
        return value

    captured_directives = None

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self, info: strawberry.Info) -> str:
            nonlocal captured_directives
            captured_directives = info.selected_fields[0].directives
            return "ok"

    schema = strawberry.Schema(query=Query, directives=[marker])
    result = schema.execute_sync("query { hello @marker }")

    assert not result.errors
    assert captured_directives == {"marker": {}}


def test_selected_fields_directives_omitted_vs_null_arguments():
    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def tag(
        value: DirectiveValue[str],
        label: str | None = UNSET,
        fallback: str | None = "default",
    ) -> str:
        return value

    captured_directives = None

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self, info: strawberry.Info) -> str:
            nonlocal captured_directives
            captured_directives = info.selected_fields[0].directives
            return "ok"

    schema = strawberry.Schema(query=Query, directives=[tag])

    result = schema.execute_sync("query { hello @tag }")
    assert not result.errors
    assert captured_directives == {"tag": {"fallback": "default"}}

    result = schema.execute_sync("query { hello @tag(label: null, fallback: null) }")
    assert not result.errors
    assert captured_directives == {"tag": {"label": None, "fallback": None}}


@pytest.mark.asyncio
async def test_selected_fields_directives_converts_list_of_inputs_async():
    @strawberry.input
    class FilterItem:
        key: str
        count: int

    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def filter_many(
        value: DirectiveValue[str],
        items: list[FilterItem],
    ) -> str:
        return value

    captured_directives = None

    @strawberry.type
    class Query:
        @strawberry.field
        async def hello(self, info: strawberry.Info) -> str:
            nonlocal captured_directives
            captured_directives = info.selected_fields[0].directives
            return "ok"

    schema = strawberry.Schema(query=Query, directives=[filter_many])
    result = await schema.execute(
        """
        query ($items: [FilterItem!]!) {
            hello @filterMany(items: $items)
        }
        """,
        variable_values={
            "items": [{"key": "a", "count": 1}, {"key": "b", "count": 2}],
        },
    )

    assert not result.errors
    assert captured_directives == {
        "filterMany": {
            "items": [FilterItem(key="a", count=1), FilterItem(key="b", count=2)]
        }
    }


def test_selected_fields_directives_from_input_and_custom_info_class():
    @strawberry.input
    class Options:
        suffix: str

    calls: list[InputContext] = []

    def from_input(cls: type, value: Any, context: InputContext) -> Any:
        calls.append(context)
        return cls(**value)

    get_object_definition(Options, strict=True).from_input = from_input

    info_creations = 0

    class CustomInfo(strawberry.Info):
        def __post_init__(self) -> None:
            nonlocal info_creations
            info_creations += 1

    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def decorate(value: DirectiveValue[str], options: Options) -> str:
        return value + options.suffix

    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def repeat(value: DirectiveValue[str], times: int) -> str:
        return value * times

    captured_input_directives = None
    captured_scalar_directives = None
    selected_fields_call: InputContext | None = None

    @strawberry.type
    class Query:
        @strawberry.field
        def decorated(self, info: CustomInfo) -> str:
            nonlocal captured_input_directives, selected_fields_call
            captured_input_directives = info.selected_fields[0].directives
            (selected_fields_call,) = calls
            return "jam"

        @strawberry.field
        def repeated(self, info: CustomInfo) -> str:
            nonlocal captured_scalar_directives
            before = info_creations
            captured_scalar_directives = info.selected_fields[0].directives
            assert info_creations == before
            return "jam"

    schema = strawberry.Schema(
        query=Query,
        directives=[decorate, repeat],
        config=StrawberryConfig(info_class=CustomInfo),
    )

    result = schema.execute_sync('{ decorated @decorate(options: { suffix: "!" }) }')
    assert not result.errors
    assert captured_input_directives == {"decorate": {"options": Options(suffix="!")}}
    assert selected_fields_call is not None
    assert isinstance(selected_fields_call.info, CustomInfo)
    assert selected_fields_call.path == ("options",)

    scalar_result = schema.execute_sync("{ repeated @repeat(times: 2) }")
    assert not scalar_result.errors
    assert captured_scalar_directives == {"repeat": {"times": 2}}


def test_selected_fields_directives_nested_field_passes_none_info():
    @strawberry.input
    class Options:
        suffix: str

    calls: list[InputContext] = []

    def from_input(cls: type, value: Any, context: InputContext) -> Any:
        calls.append(context)
        return cls(**value)

    get_object_definition(Options, strict=True).from_input = from_input

    class CustomInfo(strawberry.Info):
        pass

    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def decorate(value: DirectiveValue[Any], options: Options) -> Any:
        return value

    captured_calls: list[InputContext] = []

    @strawberry.type
    class Item:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def item(self, info: CustomInfo) -> Item:
            _ = info.selected_fields
            captured_calls.extend(calls)
            return Item(name="jam")

    schema = strawberry.Schema(
        query=Query,
        directives=[decorate],
        config=StrawberryConfig(info_class=CustomInfo),
    )

    # Identical directive on both parent (`item`) and child (`name`):
    # parent gets CustomInfo(field_name="item"), child gets info=None.
    result = schema.execute_sync(
        '{ item @decorate(options: { suffix: "!" }) { name @decorate(options: { suffix: "!" }) } }'
    )
    assert not result.errors
    assert len(captured_calls) == 2
    root_call, nested_call = captured_calls
    assert isinstance(root_call.info, CustomInfo)
    assert root_call.info.field_name == "item"
    assert root_call.path == ("options",)
    assert nested_call.info is None
    assert nested_call.path == ("options",)


def test_selected_fields_directives_skipped_field_with_null_variable():
    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def tag(value: DirectiveValue[str], count: int = 1) -> str:
        return value

    captured_fields = None

    @strawberry.type
    class Item:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def item(self, info: strawberry.Info) -> Item:
            nonlocal captured_fields
            captured_fields = info.selected_fields
            return Item(name="jam")

    schema = strawberry.Schema(query=Query, directives=[tag])
    result = schema.execute_sync(
        "query ($count: Int) { item { name @skip(if: true) @tag(count: $count) } }",
        variable_values={"count": None},
    )

    assert not result.errors
    assert captured_fields is not None
    (item_field,) = captured_fields
    (name_field,) = item_field.selections
    assert isinstance(name_field, SelectedField)
    assert name_field.directives == {
        "skip": {"if": True},
        "tag": {"count": None},
    }


def test_selected_fields_directives_skipped_field_with_invalid_input_hook():
    @strawberry.input
    class Options:
        count: int

        def __post_init__(self) -> None:
            if self.count < 0:
                raise ValueError("count must be non-negative")

    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def tag(value: DirectiveValue[str], options: Options) -> str:
        return value

    captured_fields = None

    @strawberry.type
    class Item:
        name: str

    @strawberry.type
    class Query:
        @strawberry.field
        def item(self, info: strawberry.Info) -> Item:
            nonlocal captured_fields
            captured_fields = info.selected_fields
            return Item(name="jam")

    schema = strawberry.Schema(query=Query, directives=[tag])
    result = schema.execute_sync(
        "query { item { name @skip(if: true) @tag(options: { count: -1 }) } }"
    )

    assert not result.errors
    assert captured_fields is not None
    (item_field,) = captured_fields
    (name_field,) = item_field.selections
    assert isinstance(name_field, SelectedField)
    assert name_field.directives == {
        "skip": {"if": True},
        "tag": {"options": {"count": "-1"}},
    }


def test_selected_fields_directives_reentrant_from_input_does_not_recurse():
    @strawberry.input
    class Options:
        label: str

    from_input_calls = 0

    def from_input(cls: type, value: Any, context: InputContext) -> Any:
        nonlocal from_input_calls
        from_input_calls += 1
        if context.info is not None:
            _ = context.info.selected_fields
        return cls(**value)

    get_object_definition(Options, strict=True).from_input = from_input

    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def first(value: DirectiveValue[str], options: Options) -> str:
        return value

    @strawberry.directive(locations=[DirectiveLocation.FIELD])
    def second(value: DirectiveValue[str], options: Options) -> str:
        return value

    captured_directives = None
    calls_during_selected_fields = 0

    @strawberry.type
    class Query:
        @strawberry.field
        def hello(self, info: strawberry.Info) -> str:
            nonlocal captured_directives, calls_during_selected_fields
            captured_directives = info.selected_fields[0].directives
            calls_during_selected_fields = from_input_calls
            return "ok"

    schema = strawberry.Schema(query=Query, directives=[first, second])
    result = schema.execute_sync(
        'query { hello @first(options: { label: "a" }) @second(options: { label: "b" }) }'
    )

    assert not result.errors
    assert calls_during_selected_fields == 2
    assert captured_directives == {
        "first": {"options": Options(label="a")},
        "second": {"options": Options(label="b")},
    }
