import subprocess

from astro_rig_manager import runner
from astro_rig_manager.runner import Runner


def test_order_fixed_waits_and_continue_on_failure(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(runner.phd2, "run", lambda *a: calls.append(("phd2", a)) or 1)
    monkeypatch.setattr(runner.nina, "run", lambda s: calls.append(("nina",)) or 1)
    monkeypatch.setattr(
        runner.subprocess, "Popen", lambda c, **k: calls.append(("spawn", c, k))
    )
    waits = []
    steps = [
        {"type": "phd2", "path": "p", "profile": "x"},
        {"type": "wait", "seconds": 5},
        {"type": "nina"},
        {"type": "spawn", "command": "a", "cwd": "d"},
        {"type": "wait", "seconds": 5},
    ]
    Runner(sleep=waits.append).run(steps)
    assert [c[0] for c in calls] == ["phd2", "nina", "spawn"]
    assert calls[0][1] == ("p", "x", "localhost", 4400, 30)
    assert calls[2][1:] == ("a", {"shell": True, "cwd": "d"})
    assert waits == [5, 5]


def test_phd2_failure_warns(monkeypatch, capsys) -> None:
    monkeypatch.setattr(runner.phd2, "run", lambda *a: 1)
    Runner().step({"type": "phd2", "path": "p", "profile": "x"})
    assert "PHD2 startup or device connection failed" in capsys.readouterr().out


def test_failing_step_does_not_stop(monkeypatch) -> None:
    def boom(*a, **k):
        raise OSError("x")

    monkeypatch.setattr(runner.subprocess, "Popen", boom)
    seen = []
    Runner(sleep=seen.append).run(
        [{"type": "spawn", "command": "a"}, {"type": "wait", "seconds": 1}]
    )
    assert seen == [1]


def test_run_ignores_exit_code(monkeypatch) -> None:
    got = []
    monkeypatch.setattr(
        runner.subprocess, "run", lambda c, **k: got.append((c, k)) or None
    )
    Runner().step({"type": "run", "command": "xcopy"})
    assert got == [("xcopy", {"shell": True, "cwd": None, "check": False})]


def test_mkdir_and_loop_period(tmp_path) -> None:
    waits = []
    r = Runner(sleep=waits.append, max_loops=3)
    r.run(
        [
            {"type": "mkdir", "paths": [str(tmp_path / "a" / "b")]},
            {"type": "loop", "steps": [{"type": "wait", "seconds": 300}]},
        ]
    )
    assert (tmp_path / "a" / "b").is_dir()
    assert waits == [300, 300, 300]


def test_real_shell_run(tmp_path) -> None:
    f = tmp_path / "o.txt"
    Runner().step({"type": "run", "command": f'echo hi> "{f}"'})
    assert f.exists()
    assert subprocess  # keep import used
