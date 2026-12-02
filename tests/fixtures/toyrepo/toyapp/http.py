"""A tiny HTTP client."""

import toyapp.models as models
from toyapp.config import load_settings

from . import config


class Session:
    def __init__(self, settings):
        self.settings = settings

    def request(self, url):
        headers = self.build_headers()
        raw = self._send(url, headers)
        return models.Response(raw)

    def build_headers(self):
        timeout = config.DEFAULTS["timeout"]
        return {"timeout": str(timeout)}

    def _send(self, url, headers):
        return b""


class RetrySession(Session):
    def request(self, url):
        for _ in range(3):
            resp = super().request(url)
            if resp.ok():
                return resp
        return resp


def make_request(url, path="settings.ini"):
    """Send a request with settings loaded from disk."""
    session = RetrySession(load_settings(path))
    resp = session.request(url)
    resp.render()  # ambiguous: Response.render or Report.render
    return resp
