"""A test with no feature."""

from linked import names


def test_plain():
    assert names.plain() == "plain"
