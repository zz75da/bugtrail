"""Settings loading."""

DEFAULTS = {"timeout": 10}


def load_settings(path):
    """Read the settings file and return a dict."""
    text = read_text(path)
    return parse_ini(text)


def read_text(path):
    with open(path) as fh:
        return fh.read()


def parse_ini(text):
    """Parse INI text into sections."""

    def _clean(line):  # nested: folded into parse_ini
        return strip_comment(line).strip()

    lines = [_clean(x) for x in text.splitlines()]
    return split_sections(lines)


def strip_comment(line):
    return line.split("#", 1)[0]


def split_sections(lines):
    """Split lines on [section] headers."""
    sections = {}
    current = None
    for line in lines:
        if line.startswith("["):
            current = line.strip("[]")
            sections[current] = []
        elif current:
            sections[current].append(line)
    return sections
