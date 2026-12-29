from astro_rig_manager import cli
from astro_rig_manager.cli import main


def test_no_config_exit_nonzero(monkeypatch, capsys) -> None:
    monkeypatch.delenv("ASTRO_RIG_MANAGER_CONFIG", raising=False)
    assert main([]) == 2
    assert "--config" in capsys.readouterr().err


def test_missing_file_exit_nonzero(tmp_path, capsys) -> None:
    assert main(["--config", str(tmp_path / "x.yaml")]) == 2
    assert "config.example.yaml" in capsys.readouterr().err


def test_check_and_run(tmp_path, monkeypatch) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("steps:\n- {type: wait, seconds: 0}\n")
    assert main(["--config", str(f), "--check"]) == 0
    seen = []
    monkeypatch.setattr(cli.Runner, "run", lambda self, steps: seen.append(steps))
    assert main(["--config", str(f)]) == 0
    assert seen[0][0]["type"] == "wait"
