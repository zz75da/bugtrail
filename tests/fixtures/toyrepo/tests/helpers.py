"""Test helper next to the tests. `tests/` has no `__init__.py`: imported as `helpers`."""

from toyapp.http import Session


def make_session():
    return Session({})
