from toyapp import config as cfg
from toyapp.config import load_settings, parse_ini


def test_load_settings_empty_file(tmp_path):
    p = tmp_path / "x.ini"
    p.write_text("")
    assert load_settings(p) == {}


def test_parse_ini():
    assert parse_ini("[a]\nk=v") == {"a": ["k=v"]}


class TestSplit:
    def test_split_sections(self):
        assert cfg.split_sections(["[s]"]) == {"s": []}
