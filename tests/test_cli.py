import logging

from astro_rig_manager import cli
from astro_rig_manager.cli import main


def test_no_config_exit_zero_and_logged(monkeypatch, caplog) -> None:
    monkeypatch.delenv("ASTRO_RIG_MANAGER_CONFIG", raising=False)
    ran = []
    monkeypatch.setattr(cli.Runner, "run", lambda self, s: ran.append(s))
    with caplog.at_level(logging.ERROR):
        assert main([]) == 0
    assert "--config" in caplog.text and ran == []


def test_missing_file_exit_zero_runs_nothing(tmp_path, monkeypatch, caplog) -> None:
    ran = []
    monkeypatch.setattr(cli.Runner, "run", lambda self, s: ran.append(s))
    assert main(["--config", str(tmp_path / "x.yaml")]) == 0
    assert "config.example.yaml" in caplog.text and ran == []


def test_unreadable_config_exit_zero(tmp_path, monkeypatch) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("steps: [")
    ran = []
    monkeypatch.setattr(cli.Runner, "run", lambda self, s: ran.append(s))
    assert main(["--config", str(f)]) == 0 and ran == []


def test_invalid_step_skipped_rest_runs(tmp_path, monkeypatch, caplog) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("steps:\n- {type: bogus}\n- {type: wait, seconds: 0}\n")
    seen = []
    monkeypatch.setattr(cli.Runner, "run", lambda self, s: seen.append(s))
    assert main(["--config", str(f)]) == 0
    assert [x["type"] for x in seen[0]] == ["wait"] and "step skipped" in caplog.text
    assert main(["--config", str(f), "--check"]) == 1


def test_check_and_run(tmp_path, monkeypatch) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("steps:\n- {type: wait, seconds: 0}\n")
    assert main(["--config", str(f), "--check"]) == 0
    seen = []
    monkeypatch.setattr(cli.Runner, "run", lambda self, steps: seen.append(steps))
    assert main(["--config", str(f)]) == 0
    assert seen[0][0]["type"] == "wait"


def test_sync_logs_command(tmp_path, monkeypatch) -> None:
    f = tmp_path / "c.yaml"
    f.write_text(
        "steps:\n- type: loop\n  steps:\n"
        "  - {type: run, command: x}\n  - {type: wait, seconds: 5}\n"
    )
    got = []
    monkeypatch.setattr(cli.Runner, "sync_logs", lambda self, s: got.append(s) or True)
    monkeypatch.setattr(cli.Runner, "run", lambda self, s: got.append("RUN"))
    assert main(["sync-logs", "--config", str(f)]) == 0
    assert len(got) == 1 and got[0][0]["type"] == "loop"


def test_check_missing_file_or_config_exit_one(tmp_path, monkeypatch) -> None:
    assert main(["--config", str(tmp_path / "x.yaml"), "--check"]) == 1
    monkeypatch.delenv("ASTRO_RIG_MANAGER_CONFIG", raising=False)
    assert main(["--check"]) == 1


def test_sync_logs_nonzero_when_nothing_synced(tmp_path, monkeypatch) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("steps:\n- {type: wait, seconds: 1}\n")
    assert main(["sync-logs", "--config", str(f)]) == 1
    assert main(["sync-logs", "--config", str(tmp_path / "none.yaml")]) == 1
    monkeypatch.setattr(cli.Runner, "run", lambda self, s: None)
    assert main(["--config", str(f)]) == 0


def test_unset_var_skipped_and_check_fails(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("NOPE_UNSET", raising=False)
    f = tmp_path / "c.yaml"
    f.write_text(
        "steps:\n- {type: run, command: 'x ${NOPE_UNSET}'}\n"
        "- {type: wait, seconds: 0}\n"
    )
    assert main(["--config", str(f), "--check"]) == 1
    seen = []
    monkeypatch.setattr(cli.Runner, "run", lambda self, s: seen.append(s))
    assert main(["--config", str(f)]) == 0
    assert [x["type"] for x in seen[0]] == ["wait"]
