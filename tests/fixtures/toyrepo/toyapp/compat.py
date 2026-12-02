"""Version-dependent definitions: the same names are defined twice."""

import sys

if sys.version_info >= (3, 11):

    def to_text(raw):
        return raw.decode()

else:

    def to_text(raw):
        return str(raw)


if sys.version_info >= (3, 11):

    class Codec:
        def convert(self, raw):
            return to_text(raw)

else:

    class Codec:
        def convert(self, raw):
            return str(raw)


class StrictCodec(Codec):
    pass


def show(raw):
    return to_text(raw)
