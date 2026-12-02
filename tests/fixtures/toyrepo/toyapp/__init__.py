"""Toy application used as a test fixture for BugTrail ingestion."""

from toyapp.config import load_settings
from toyapp.http import make_request

__all__ = ["load_settings", "make_request"]
