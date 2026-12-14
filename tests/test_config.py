import json

from vitrine import config as C


def test_defaults_match_the_plan():
    c = C.Config()
    assert (c.style, c.fx, c.dwell_ms, c.size, c.fps) == ("gem", 100, 600, "medium", 60)


def test_round_trip(tmp_path):
    p = tmp_path / "config.json"
    c = C.Config(style="random", fx=35, dwell_ms=1200, size="large", fps=30)
    C.save(c, p)
    assert C.load(p) == c
    assert json.loads(p.read_text(encoding="utf-8"))["style"] == "random"
    assert not (tmp_path / "config.json.tmp").exists()


def test_missing_file_gives_defaults(tmp_path):
    assert C.load(tmp_path / "nope.json") == C.Config()


def test_bad_values_are_clamped_or_reset(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"style": "disco", "fx": 250, "dwell_ms": 90, "size": "huge",
                             "fps": 144, "colour": "red"}), encoding="utf-8")
    c = C.load(p)
    assert c == C.Config(style="gem", fx=100, dwell_ms=300, size="medium", fps=60)
    assert C.Config(fx=-5, dwell_ms=99999).validated() == C.Config(fx=0, dwell_ms=1500)
    assert C.Config(dwell_ms=740).validated().dwell_ms == 700
    assert C.Config(fx="x", dwell_ms=None, fps="30").validated() == C.Config(fps=30)


def test_broken_file_is_moved_aside(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{not json", encoding="utf-8")
    assert C.load(p) == C.Config()
    assert (tmp_path / "config.json.bad").exists() and not p.exists()


def test_vitrine_home(monkeypatch, tmp_path):
    monkeypatch.setenv("VITRINE_HOME", str(tmp_path))
    assert C.config_path() == tmp_path / "config.json"
    assert C.log_dir() == tmp_path / "logs"


def test_pool_migration_and_roundtrip(tmp_path):
    assert C.Config.from_dict({"style": "random"}).random_pool == C.STYLES
    for value in (None, "gem", [], ["unknown", "random"], 2, {}):
        assert C.Config.from_dict({"random_pool": value}).random_pool == C.STYLES
    cfg = C.Config.from_dict({"random_pool": ["holo", "card", "card", {}, "missing"]})
    assert cfg.random_pool == ("card", "holo")
    path = tmp_path / "settings.json"
    C.save(cfg, path)
    assert C.load(path) == cfg


def test_name_settings_default_validate_and_roundtrip(tmp_path):
    c = C.Config()
    assert (c.name_show, c.name_size, c.name_plate) == (True, "medium", False)
    bad = C.Config.from_dict({"name_show": "no", "name_size": "huge", "name_plate": 1})
    assert (bad.name_show, bad.name_size, bad.name_plate) == (True, "medium", False)
    cfg = C.Config(name_show=False, name_size="large", name_plate=True)
    path = tmp_path / "config.json"
    C.save(cfg, path)
    assert C.load(path) == cfg
    assert C.load(tmp_path / "missing.json").name_size == "medium"     # old configs keep names on
