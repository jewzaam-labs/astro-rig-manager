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


def test_phd2_failure_warns(monkeypatch, caplog) -> None:
    monkeypatch.setattr(runner.phd2, "run", lambda *a: 1)
    Runner().step({"type": "phd2", "path": "p", "profile": "x"})
    assert "PHD2 startup or device connection failed" in caplog.text


def test_step_error_logs_type_only(monkeypatch, caplog) -> None:
    def boom(*a, **k):
        raise OSError("https://secret.example/key=1")

    monkeypatch.setattr(runner.subprocess, "Popen", boom)
    Runner().step({"type": "spawn", "command": "a"})
    assert "OSError" in caplog.text and "secret" not in caplog.text


def test_sync_logs_skips_nested_loop(monkeypatch) -> None:
    got = []
    monkeypatch.setattr(runner.subprocess, "run", lambda c, **k: got.append(c))
    inner = {"type": "loop", "steps": [{"type": "run", "command": "inner"}]}
    steps = [{"type": "loop", "steps": [{"type": "run", "command": "a"}, inner]}]
    assert Runner().sync_logs(steps)
    assert got == ["a"]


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


def test_logging_of_steps_and_nonzero_exit(monkeypatch, caplog, tmp_path) -> None:
    import logging

    class R:
        returncode = 3

    monkeypatch.setattr(runner.subprocess, "run", lambda c, **k: R())
    monkeypatch.setattr(runner.subprocess, "Popen", lambda c, **k: None)
    with caplog.at_level(logging.INFO):
        r = Runner()
        r.step({"type": "run", "command": "xcopy a b"})
        r.step({"type": "spawn", "command": "exp --port 1"})
        r.step({"type": "mkdir", "paths": [str(tmp_path / "m")]})
        (
            r.step({"type": "nina", "skip_if_running": "N", "programs": []})
            if False
            else None
        )
    t = caplog.text
    assert "run step: xcopy a b" in t and "spawn step: exp --port 1" in t
    assert "mkdir step" in t and "return code 3" in t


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


def test_sync_logs_runs_loop_body_once_without_waits(monkeypatch) -> None:
    got = []
    monkeypatch.setattr(runner.subprocess, "run", lambda c, **k: got.append(c) or None)
    waits = []
    steps = [
        {"type": "run", "command": "before"},
        {
            "type": "loop",
            "steps": [
                {"type": "run", "command": "xcopy1"},
                {"type": "run", "command": "py"},
                {"type": "wait", "seconds": 300},
            ],
        },
    ]
    assert Runner(sleep=waits.append).sync_logs(steps)
    assert got == ["xcopy1", "py"] and waits == []


def test_sync_logs_without_loop() -> None:
    assert not Runner().sync_logs([{"type": "wait", "seconds": 1}])


class FakeMsvcrt:
    def __init__(self, press_after):
        self.n = 0
        self.press_after = press_after
        self.got = False

    def kbhit(self):
        self.n += 1
        return self.press_after is not None and self.n > self.press_after

    def getch(self):
        self.got = True


def _tty(monkeypatch, value=True):
    class In:
        def isatty(self):
            return value

    monkeypatch.setattr(runner.sys, "stdin", In())


def test_timeout_sleep_keypress_ends_wait(monkeypatch) -> None:
    fake = FakeMsvcrt(press_after=2)
    monkeypatch.setattr(runner, "msvcrt", fake)
    _tty(monkeypatch)
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    t0 = runner.time.monotonic()
    runner.timeout_sleep(300)
    assert fake.got and runner.time.monotonic() - t0 < 5


def test_timeout_sleep_runs_full_without_key(monkeypatch) -> None:
    fake = FakeMsvcrt(press_after=None)
    monkeypatch.setattr(runner, "msvcrt", fake)
    _tty(monkeypatch)
    slept = []
    monkeypatch.setattr(runner.time, "sleep", slept.append)
    clock = iter(range(0, 1000))
    monkeypatch.setattr(runner.time, "monotonic", lambda: next(clock) * 0.1)
    runner.timeout_sleep(1)
    assert not fake.got and slept


def test_timeout_sleep_plain_without_console(monkeypatch) -> None:
    slept = []
    monkeypatch.setattr(runner.time, "sleep", slept.append)
    monkeypatch.setattr(runner, "msvcrt", None)
    runner.timeout_sleep(7)
    _tty(monkeypatch, False)
    monkeypatch.setattr(runner, "msvcrt", FakeMsvcrt(0))
    runner.timeout_sleep(8)
    assert slept == [7, 8]
