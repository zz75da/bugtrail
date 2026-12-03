"""A plugin implementing a hook: no code calls toy_addoption directly."""


def toy_addoption(parser):
    parser.addoption("--collect-only")
