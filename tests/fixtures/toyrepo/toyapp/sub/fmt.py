"""Two levels down: `..` relative imports."""

from .. import models
from ..config import parse_ini


def pretty(text):
    return str(parse_ini(text))


def wrap(raw):
    return models.Response(raw)
