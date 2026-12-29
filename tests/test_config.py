import json

import pytest

from astro_rig_manager.config import ConfigError, load, parse


def good() -> dict:
    return {
        "steps": [
            {"type": "phd2", "path": "p", "profile": "x"},
            {"type": "wait", "seconds": 5},
            {
                "type": "nina",
                "skip_if_running": "NINA.exe",
                "programs": [{"schedulerdb": {}}, {"path": "n", "args": ["-r"]}],
            },
            {"type": "spawn", "command": "x"},
            {"type": "mkdir", "paths": ["a"]},
            {"type": "loop", "steps": [{"type": "run", "command": "y"}]},
        ]
    }


def test_valid() -> None:
    assert len(parse(good())) == 6


def test_all_errors_listed() -> None:
    d = good()
    d["steps"][0] = {"type": "phd2", "path": ""}
    d["steps"][1]["seconds"] = -1
    d["steps"][2]["programs"] = [{"args": []}, {"path": "n", "args": [1]}]
    d["steps"][3] = {"type": "bogus"}
    d["steps"][4] = {"type": "mkdir", "paths": "a"}
    d["steps"][5]["steps"] = [{"type": "run"}]
    with pytest.raises(ConfigError) as e:
        parse(d)
    m = str(e.value)
    for s in (
        "path",
        "profile",
        "seconds",
        "programs[0]",
        "args",
        "type",
        "paths",
        "command",
    ):
        assert s in m


def test_structure_errors() -> None:
    for bad in ([], {"steps": 1}, {"steps": [1]}):
        with pytest.raises(ConfigError):
            parse(bad)
    d = good()
    d["steps"][2]["programs"] = []
    d["steps"][5]["steps"] = []
    d["steps"][2]["skip_if_running"] = ""
    with pytest.raises(ConfigError):
        parse(d)


def test_env_expansion_and_unset_left_as_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIGX", "/data")
    monkeypatch.delenv("NOPE_UNSET", raising=False)
    d = {"steps": [{"type": "run", "command": "${RIGX}/a ${NOPE_UNSET}"}]}
    assert parse(d)[0]["command"] == "/data/a ${NOPE_UNSET}"


def test_missing_file_names_fix(tmp_path) -> None:
    with pytest.raises(ConfigError, match="config.example.yaml"):
        load(tmp_path / "nope.yaml")
    assert not (tmp_path / "nope.yaml").exists()


def test_load_yaml_and_json(tmp_path) -> None:
    y = tmp_path / "c.yaml"
    y.write_text("steps:\n- {type: wait, seconds: 1}\n")
    assert load(y)[0]["seconds"] == 1
    j = tmp_path / "c.json"
    j.write_text(json.dumps(good()))
    assert len(load(j)) == 6
    j.write_text("{")
    with pytest.raises(ConfigError, match="cannot read"):
        load(j)


def test_example_config_valid() -> None:
    steps = load("config.example.yaml")
    assert [s["type"] for s in steps][:3] == ["phd2", "wait", "nina"]
    assert steps[-1]["type"] == "loop"
