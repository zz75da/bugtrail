"""Response objects."""


class Response:
    def __init__(self, raw):
        self.raw = raw

    def ok(self):
        return bool(self.raw is not None)

    def json(self):
        return parse_body(self.raw)

    def render(self):
        return repr(self.raw)


class Report:
    def render(self):
        return "report"


def parse_body(raw):
    """Decode a JSON body."""
    import json

    return json.loads(raw or b"{}")
