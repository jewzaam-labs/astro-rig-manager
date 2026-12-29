import json

import pytest

from astro_rig_manager.config import ConfigError, load, parse

DB = {
    "url": "u",
    "download_path": "d",
    "download_filename": "f",
    "local_db_path": "l",
    "sql_query_numeric": "q",
}


def good() -> dict:
    return {
        "steps": [
            {"type": "phd2", "path": "p", "profile": "x"},
            {"type": "wait", "seconds": 5},
            {
                "type": "nina",
                "skip_if_running": "NINA.exe",
                "programs": [{"schedulerdb": DB}, {"path": "n", "args": ["-r"]}],
            },
            {"type": "spawn", "command": "x"},
            {"type": "mkdir", "paths": ["a"]},
            {
                "type": "loop",
                "steps": [
                    {"type": "run", "command": "y"},
                    {"type": "wait", "seconds": 300},
                ],
            },
        ]
    }


def test_valid() -> None:
    assert len(parse(good())[0]) == 6 and parse(good())[1] == []


def test_all_errors_listed() -> None:
    d = good()
    d["steps"][0] = {"type": "phd2", "path": ""}
    d["steps"][1]["seconds"] = -1
    d["steps"][2]["programs"] = [{"args": []}, {"path": "n", "args": [1]}]
    d["steps"][3] = {"type": "bogus"}
    d["steps"][4] = {"type": "mkdir", "paths": "a"}
    d["steps"][5]["steps"] = [{"type": "run"}]
    steps, errs = parse(d)
    assert steps == []
    m = "\n".join(errs)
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
    for bad in ([], {"steps": 1}):
        with pytest.raises(ConfigError):
            parse(bad)
    assert parse({"steps": [1]}) == ([], ["steps[0]: must be a mapping"])
    d = good()
    d["steps"][2]["programs"] = []
    d["steps"][5]["steps"] = []
    d["steps"][2]["skip_if_running"] = ""
    steps, errs = parse(d)
    assert len(errs) == 3 and len(steps) == 4  # bad steps dropped, rest kept


def test_env_expansion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RIGX", "/data")
    d = {"steps": [{"type": "run", "command": "${RIGX}/a"}]}
    assert parse(d)[0][0]["command"] == "/data/a"


def test_missing_file_names_fix(tmp_path) -> None:
    with pytest.raises(ConfigError, match="config.example.yaml"):
        load(tmp_path / "nope.yaml")
    assert not (tmp_path / "nope.yaml").exists()


def test_load_yaml_and_json(tmp_path) -> None:
    y = tmp_path / "c.yaml"
    y.write_text("steps:\n- {type: wait, seconds: 1}\n")
    assert load(y)[0][0]["seconds"] == 1
    j = tmp_path / "c.json"
    j.write_text(json.dumps(good()))
    assert len(load(j)[0]) == 6
    j.write_text("{")
    with pytest.raises(ConfigError, match="not valid JSON"):
        load(j)


def test_example_config_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    for v in ("LOCALAPPDATA", "DROPBOX", "COMPUTERNAME", "USERNAME"):
        monkeypatch.setenv(v, "x")
    steps, errs = load("config.example.yaml")
    assert errs == []
    assert [s["type"] for s in steps][:3] == ["phd2", "wait", "nina"]
    assert steps[-1]["type"] == "loop"


def test_yaml_error_has_position_and_no_source(tmp_path) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("steps:\n  - {type: run, command: 'TOPSECRET\n  - x: [\n")
    with pytest.raises(ConfigError) as e:
        load(f)
    m = str(e.value)
    assert "not valid YAML at line" in m and "column" in m
    assert "TOPSECRET" not in m


def test_json_and_decode_errors_no_source(tmp_path) -> None:
    f = tmp_path / "c.json"
    f.write_text('{"steps": TOPSECRET')
    with pytest.raises(ConfigError) as e:
        load(f)
    assert "line 1" in str(e.value) and "TOPSECRET" not in str(e.value)
    f.write_bytes(b"steps: \xff\xfe")
    with pytest.raises(ConfigError) as e:
        load(f)
    assert "UnicodeDecodeError" in str(e.value)


def _db(**kw):
    d = {
        "url": "u",
        "download_path": "d",
        "download_filename": "f",
        "local_db_path": "l",
        "sql_query_numeric": "q",
    }
    d.update(kw)
    return {
        "steps": [
            {"type": "nina", "skip_if_running": "N", "programs": [{"schedulerdb": d}]}
        ]
    }


def test_schedulerdb_keys_and_types() -> None:
    assert parse(_db())[1] == []
    assert parse(_db(max_retries=20, retry_delay_seconds=30))[1] == []
    for bad in (
        {"url": ""},
        {"max_retries": "x"},
        {"retry_delay_seconds": -1},
        {"max_retries": True},
        {"max_retries": 2.5},
    ):
        steps, errs = parse(_db(**bad))
        assert steps == [] and errs


def test_nina_foreground_must_be_bool() -> None:
    d = {
        "steps": [
            {
                "type": "nina",
                "skip_if_running": "N",
                "programs": [{"path": "p", "foreground": "no"}],
            }
        ]
    }
    steps, errs = parse(d)
    assert steps == [] and "foreground" in errs[0]


def test_loop_needs_positive_wait() -> None:
    run = {"type": "run", "command": "x"}
    for body in ([run], [run, {"type": "wait", "seconds": 0}]):
        steps, errs = parse({"steps": [{"type": "loop", "steps": body}]})
        assert steps == [] and "wait" in errs[0]
    ok = {"steps": [{"type": "loop", "steps": [run, {"type": "wait", "seconds": 300}]}]}
    assert parse(ok)[1] == []


def test_nina_non_mapping_program_rejected_others_kept() -> None:
    for bad in (None, 5):
        d = {
            "steps": [
                {"type": "nina", "skip_if_running": "N", "programs": [bad]},
                {"type": "wait", "seconds": 1},
            ]
        }
        steps, errs = parse(d)
        assert [s["type"] for s in steps] == ["wait"]
        assert len(errs) == 1 and "must be a mapping" in errs[0]


def test_unset_var_names_variable_and_skips_step(monkeypatch) -> None:
    monkeypatch.delenv("NOPE_UNSET", raising=False)
    d = {
        "steps": [
            {"type": "run", "command": "x ${NOPE_UNSET}"},
            {"type": "wait", "seconds": 1},
        ]
    }
    steps, errs = parse(d)
    assert [s["type"] for s in steps] == ["wait"]
    assert errs == ["steps[0]: environment variable NOPE_UNSET is not set"]


def test_nina_program_with_both_path_and_schedulerdb_rejected() -> None:
    d = {
        "steps": [
            {
                "type": "nina",
                "skip_if_running": "N",
                "programs": [{"path": "x", "schedulerdb": DB}],
            },
            {"type": "wait", "seconds": 1},
        ]
    }
    steps, errs = parse(d)
    assert [s["type"] for s in steps] == ["wait"]
    assert len(errs) == 1 and "exactly one of" in errs[0]
