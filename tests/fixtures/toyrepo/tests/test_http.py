from pathlib import Path

from toyapp import make_request
from toyapp.http import Session


def test_make_request():
    assert make_request("http://x") is not None


def test_build_headers():
    # no call: linked to Session.build_headers only by the naming rule
    pass


def test_typed_fixture(session: Session, tmp: Path):
    # annotation types the receiver: exact edge to Session.request, not RetrySession.request
    session.request("http://x")
    # external type (pathlib.Path): no name-only guess, even though Response.json exists
    tmp.json()


def test_local_instance():
    s = Session({})
    s.request("http://x")
