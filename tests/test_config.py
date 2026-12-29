import pytest

from astro_rig_manager.config import ConfigError, load, parse


def good() -> dict:
    return {
        "rig": "Selya",
        "log_dir": "/tmp/x",
        "groups": [
            {
                "name": "g",
                "components": [
                    {"name": "a", "ready": {"type": "tcp", "port": 4400}},
                    {
                        "name": "b",
                        "command": ["x"],
                        "restart": True,
                        "can_terminate": False,
                        "ready": {"type": "http", "url": "http://h/m"},
                    },
                ],
            }
        ],
    }


def test_valid_defaults() -> None:
    c = parse(good())
    assert c.rig == "selya"
    assert c.metrics_bind == "127.0.0.1"
    assert c.groups[0].components[1].can_terminate is False
    assert c.groups[0].components[0].required is True


def test_all_errors_listed() -> None:
    d = good()
    d["groups"][0]["components"][0]["ready"] = {"type": "tcp", "port": 0}
    d["groups"][0]["components"][1]["name"] = "a"
    d["groups"][0]["components"][1]["timeout"] = -1
    del d["rig"]
    with pytest.raises(ConfigError) as e:
        parse(d)
    m = str(e.value)
    assert "rig:" in m and "ready.port" in m and "duplicate" in m and "timeout" in m


def test_restart_needs_command() -> None:
    d = good()
    d["groups"][0]["components"][0]["restart"] = True
    with pytest.raises(ConfigError, match="needs a command"):
        parse(d)


def test_env_expansion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIGLOG", "/data/logs")
    d = good()
    d["log_dir"] = "${RIGLOG}/x"
    assert parse(d).log_dir == "/data/logs/x"


def test_unset_env_is_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOPE_UNSET", raising=False)
    d = good()
    d["log_dir"] = "${NOPE_UNSET}/x"
    with pytest.raises(ConfigError, match="NOPE_UNSET"):
        parse(d)


def test_missing_file_names_fix(tmp_path) -> None:
    with pytest.raises(ConfigError, match="config.example.yaml"):
        load(tmp_path / "nope.yaml")
    assert not (tmp_path / "nope.yaml").exists()


def test_load_yaml_and_json(tmp_path) -> None:
    y = tmp_path / "c.yaml"
    y.write_text(
        "rig: r\nlog_dir: l\ngroups:\n- components:\n"
        "  - {name: a, ready: {type: process, process: x.exe}}\n"
    )
    assert load(y).rig == "r"
    j = tmp_path / "c.json"
    import json

    j.write_text(json.dumps(good()))
    assert load(j).rig == "selya"


def test_example_config_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    for v in ("LOCALAPPDATA", "PROGRAMFILES", "EXPORTERS_DIR"):
        monkeypatch.setenv(v, "/x")
    assert load("config.example.yaml").groups
