import pytest

from strawberry.utils.deprecations import DeprecatedDescriptor


def test_deprecated_descriptor_warns_at_the_line_reading_the_attribute():
    class Example:
        pass

    DeprecatedDescriptor("old is deprecated", "value", "old").inject(Example)

    with pytest.warns(DeprecationWarning, match="old is deprecated") as record:
        assert Example.old == "value"

    assert record[0].filename == __file__
