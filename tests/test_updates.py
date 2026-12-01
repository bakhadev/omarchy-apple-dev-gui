"""ogui.updates: which GitHub release counts as newer."""
import pytest

from ogui.updates import is_newer, parse_version


@pytest.mark.parametrize("tag, version", [("v0.1.5", (0, 1, 5)), ("1.10.0", (1, 10, 0)), (" v2.0.0 ", (2, 0, 0)),
                                          ("v1.2", None), ("v1.2.3-beta", None), ("", None), (None, None)])
def test_parse_version(tag, version):
    assert parse_version(tag) == version


@pytest.mark.parametrize("tag, current, newer", [
    ("v0.1.6", "0.1.5", True), ("v0.2.0", "0.1.9", True), ("v0.1.10", "0.1.9", True),  # numbers, not text
    ("v0.1.5", "0.1.5", False), ("v0.1.4", "0.1.5", False),
    ("nightly", "0.1.5", False), ("v0.1.6", "dev", False),                               # unknown: never nag
])
def test_is_newer(tag, current, newer):
    assert is_newer(tag, current) is newer
