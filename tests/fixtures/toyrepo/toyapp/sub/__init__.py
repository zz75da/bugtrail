"""A subpackage: relative imports from an `__init__.py`."""

from .. import config
from .fmt import pretty


def load(path):
    return config.load_settings(path)


def load_pretty(text):
    return pretty(text)
