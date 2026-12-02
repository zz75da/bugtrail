from helpers import make_session

from toyapp.compat import show


def test_show():
    assert show(b"x") == "x"


def test_to_text():
    # no call: linked by name to both definitions of to_text
    pass


def test_with_helper():
    assert make_session() is not None
