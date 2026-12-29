import sqlite3
import sys

from astro_rig_manager import nina


def step(*progs):
    return {"skip_if_running": "NINA.exe", "programs": list(progs)}


def test_running_skips_everything_case_insensitive(monkeypatch) -> None:
    class R:
        stdout = "xx nina.EXE 12"
        returncode = 0

    monkeypatch.setattr(nina.subprocess, "run", lambda *a, **k: R())
    called = []
    monkeypatch.setattr(nina, "run_schedulerdb", lambda c: called.append(1) or True)
    assert nina.run(step({"schedulerdb": {}})) == 0
    assert called == []


def test_not_running_runs_in_order_and_continues_after_db_failure(monkeypatch) -> None:
    class R:
        stdout = ""
        returncode = 0

    monkeypatch.setattr(nina.subprocess, "run", lambda *a, **k: R())
    order = []

    def db(cfg):
        order.append("db")
        raise SystemExit(1)

    monkeypatch.setattr(
        nina,
        "DatabaseSync",
        lambda cfg: type("S", (), {"sync_databases": lambda s: db(cfg)})(),
    )
    monkeypatch.setattr(
        nina,
        "start_program",
        lambda p, a, f: order.append((p, a, f)) or True,
    )
    rc = nina.run(
        step({"schedulerdb": {}}, {"path": "N", "args": ["-r"], "foreground": False})
    )
    assert rc == 0 and order == ["db", ("N", ["-r"], False)]


def test_start_failure_returns_1(monkeypatch) -> None:
    monkeypatch.setattr(nina, "is_program_running", lambda n: False)
    monkeypatch.setattr(nina, "start_program", lambda p, a, f: False)
    assert nina.run(step({"path": "N"})) == 1


def test_check_exception_is_not_running(monkeypatch) -> None:
    def boom(*a, **k):
        raise OSError

    monkeypatch.setattr(nina.subprocess, "run", boom)
    assert not nina.is_program_running("NINA.exe")


def test_schedulerdb_real_sync(tmp_path) -> None:
    def mk(p, n):
        c = sqlite3.connect(p)
        c.execute("CREATE TABLE db_changes (change_count INTEGER)")
        c.execute("INSERT INTO db_changes VALUES (?)", (n,))
        c.commit()
        c.close()

    src = tmp_path / "src.sqlite"
    mk(src, 5)
    local = tmp_path / "l" / "db.sqlite"
    cfg = {
        "url": src.as_uri(),
        "download_path": str(tmp_path / "dl"),
        "download_filename": "d.sqlite",
        "local_db_path": str(local),
        "sql_query_numeric": "SELECT change_count FROM db_changes",
    }
    assert nina.run_schedulerdb(cfg)
    assert local.exists()


def test_start_program_foreground_and_background(tmp_path, capsys) -> None:
    ok = nina.start_program(sys.executable, ["-c", "print('hi')"], True)
    assert ok and "hi" in capsys.readouterr().out
    assert nina.start_program(sys.executable, ["-c", "pass"], False)
    assert nina.start_program(sys.executable, ["-c", "raise SystemExit(3)"], True)
    assert not nina.start_program(str(tmp_path / "missing.exe"), [], True)


def test_unwritable_download_path_still_starts_nina(
    tmp_path, monkeypatch, caplog
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setattr(nina, "is_program_running", lambda n: False)
    started = []
    monkeypatch.setattr(
        nina, "start_program", lambda p, a, f: started.append(p) or True
    )
    cfg = {
        "url": "https://secret.example/k",
        "download_path": str(blocker / "sub"),
        "download_filename": "d",
        "local_db_path": str(tmp_path / "l"),
        "sql_query_numeric": "q",
    }
    rc = nina.run(step({"schedulerdb": cfg}, {"path": "NINA"}))
    assert rc == 0 and started == ["NINA"]
    assert "secret" not in caplog.text


def test_schedulerdb_unexpected_error_continues(monkeypatch) -> None:
    def boom(cfg):
        raise ValueError("x")

    monkeypatch.setattr(nina, "DatabaseSync", boom)
    assert nina.run_schedulerdb({})


def test_schedulerdb_bare_exit_is_success(monkeypatch, caplog) -> None:
    def bare(cfg):
        raise SystemExit

    monkeypatch.setattr(
        nina,
        "DatabaseSync",
        lambda cfg: type("S", (), {"sync_databases": lambda s: bare(cfg)})(),
    )
    assert nina.run_schedulerdb({})
    assert "return code" not in caplog.text


def test_tasklist_failure_is_logged_and_not_running(monkeypatch, caplog) -> None:
    class R:
        stdout = ""
        returncode = 1

    monkeypatch.setattr(nina.subprocess, "run", lambda *a, **k: R())
    assert not nina.is_program_running("NINA.exe")
    assert "tasklist exited with return code 1" in caplog.text
