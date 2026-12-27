import sys
import textwrap
import types

import pytest

import strawberry
from strawberry.schema_codegen import codegen


def test_enum():
    schema = """
    enum AuthStateNameEnum {
        AUTH_BROWSER_LAUNCHED
        AUTH_COULD_NOT_LAUNCH_BROWSER
        AUTH_ERROR_DURING_LOGIN
    }
    """

    expected = textwrap.dedent(
        """
        from __future__ import annotations
        import strawberry
        from enum import Enum

        @strawberry.enum
        class AuthStateNameEnum(Enum):
            AUTH_BROWSER_LAUNCHED = "AUTH_BROWSER_LAUNCHED"
            AUTH_COULD_NOT_LAUNCH_BROWSER = "AUTH_COULD_NOT_LAUNCH_BROWSER"
            AUTH_ERROR_DURING_LOGIN = "AUTH_ERROR_DURING_LOGIN"
        """
    ).strip()

    assert codegen(schema).strip() == expected


def test_multiple_enums_single_import():
    schema = """
    enum AuthStateNameEnum {
        AUTH_BROWSER_LAUNCHED
    }

    enum AuthStateNameEnum2 {
        AUTH_COULD_NOT_LAUNCH_BROWSER
    }
    """

    expected = textwrap.dedent(
        """
        from __future__ import annotations
        import strawberry
        from enum import Enum

        @strawberry.enum
        class AuthStateNameEnum(Enum):
            AUTH_BROWSER_LAUNCHED = "AUTH_BROWSER_LAUNCHED"

        @strawberry.enum
        class AuthStateNameEnum2(Enum):
            AUTH_COULD_NOT_LAUNCH_BROWSER = "AUTH_COULD_NOT_LAUNCH_BROWSER"
        """
    ).strip()

    assert codegen(schema).strip() == expected


def test_enum_descriptions_and_deprecations():
    schema = """
    \"A colour\"
    enum Colour {
        \"Like a rose\"
        RED
        BLUE @deprecated(reason: \"Use RED\")
        \"Like grass\"
        GREEN @deprecated
        BLACK
    }
    """

    expected = textwrap.dedent(
        """
        from __future__ import annotations
        import strawberry
        from enum import Enum

        @strawberry.enum(description="A colour")
        class Colour(Enum):
            RED = strawberry.enum_value("RED", description="Like a rose")
            BLUE = strawberry.enum_value("BLUE", deprecation_reason="Use RED")
            GREEN = strawberry.enum_value("GREEN", description="Like grass", deprecation_reason="No longer supported")
            BLACK = "BLACK"
        """
    ).strip()

    assert codegen(schema).strip() == expected


def test_enum_value_ignores_other_directives():
    schema = """
    enum Colour {
        RED @weight(value: 1)
        BLUE @weight(value: 2) @deprecated(reason: \"Use RED\")
    }
    """

    generated = codegen(schema)

    assert 'RED = "RED"' in generated
    assert (
        'BLUE = strawberry.enum_value("BLUE", deprecation_reason="Use RED")'
        in generated
    )


def test_descriptions_and_deprecations_round_trip(monkeypatch: pytest.MonkeyPatch):
    schema = textwrap.dedent(
        '''
        """A colour"""
        enum Colour {
          """Like a "rose\"."""
          RED
          BLUE @deprecated(reason: "Use RED")
          GREEN @deprecated
        }

        input Filter {
          """The colour to keep"""
          colour: Colour! = RED
          limit: Int @deprecated(reason: "Use first")
        }

        type Query {
          """The first colour"""
          first: Colour @deprecated(reason: "Use last")
          last: Colour! @deprecated
          filter: Colour
        }
        '''
    ).strip()

    module = types.ModuleType("generated_schema")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    exec(codegen(schema), module.__dict__)  # noqa: S102

    definitions = strawberry.Schema(
        query=module.Query, types=[module.Filter]
    )._schema.type_map
    colour = definitions["Colour"]

    assert colour.description == "A colour"
    assert colour.values["RED"].description == 'Like a "rose".'
    assert colour.values["RED"].deprecation_reason is None
    assert colour.values["BLUE"].deprecation_reason == "Use RED"
    assert colour.values["GREEN"].deprecation_reason == "No longer supported"

    query_fields = definitions["Query"].fields

    assert query_fields["first"].description == "The first colour"
    assert query_fields["first"].deprecation_reason == "Use last"
    assert query_fields["last"].deprecation_reason == "No longer supported"
    assert query_fields["filter"].deprecation_reason is None

    filter_fields = definitions["Filter"].fields

    assert filter_fields["colour"].description == "The colour to keep"
    assert filter_fields["colour"].default_value == module.Colour.RED
    assert filter_fields["limit"].deprecation_reason == "Use first"
