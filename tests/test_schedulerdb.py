import os
import shutil
import sqlite3

import pytest

from astro_rig_manager.schedulerdb import SyncResult, sync


def make_db(path, count, table=True):
    c = sqlite3.connect(path)
    if table:
        c.execute("CREATE TABLE db_changes (change_count INTEGER)")
        c.execute("INSERT INTO db_changes VALUES (?)", (count,))
    else:
        c.execute("CREATE TABLE other (x)")
    c.commit()
    c.close()


def fake_fetch_from(src):
    def f(url, dest, timeout, headers):
        shutil.copyfile(src, dest)
    return f


@pytest.fixture
def paths(tmp_path):
    return str(tmp_path / "remote.db"), str(tmp_path / "local" / "s.db")


def run(remote, local, **kw):
    kw.setdefault("fetch", fake_fetch_from(remote))
    kw.setdefault("nina_running", lambda: False)
    return sync("https://x/secret", local, **kw)


def val(path):
    c = sqlite3.connect(path)
    try:
        return c.execute("SELECT change_count FROM db_changes").fetchone()[0]
    finally:
        c.close()


def test_remote_higher_replaces_and_keeps_bak(paths):
    remote, local = paths
    os.makedirs(os.path.dirname(local))
    make_db(remote, 5)
    make_db(local, 3)
    assert run(remote, local) is SyncResult.UPDATED
    assert val(local) == 5 and val(local + ".bak") == 3
    assert not os.path.exists(local + ".download")


def test_equal_or_lower_keeps_local(paths):
    remote, local = paths
    os.makedirs(os.path.dirname(local))
    make_db(remote, 3)
    make_db(local, 3)
    assert run(remote, local) is SyncResult.UP_TO_DATE
    assert val(local) == 3 and not os.path.exists(local + ".bak")


def test_no_local_creates(paths):
    remote, local = paths
    make_db(remote, 2)
    assert run(remote, local) is SyncResult.UPDATED
    assert val(local) == 2


def test_local_missing_table_is_zero(paths):
    remote, local = paths
    os.makedirs(os.path.dirname(local))
    make_db(remote, 1)
    make_db(local, 0, table=False)
    assert run(remote, local) is SyncResult.UPDATED


def test_nina_running_refuses_before_download(paths):
    remote, local = paths
    make_db(remote, 9)
    calls = []
    r = run(remote, local, nina_running=lambda: True, fetch=lambda *a: calls.append(a))
    assert r is SyncResult.NINA_RUNNING and not calls and not os.path.exists(local)


def test_nina_starts_during_download_refuses_swap(paths):
    remote, local = paths
    os.makedirs(os.path.dirname(local))
    make_db(remote, 9)
    make_db(local, 1)
    answers = iter([False, True])
    assert run(remote, local, nina_running=lambda: next(answers)) is SyncResult.NINA_RUNNING
    assert val(local) == 1


def test_offline_capped_and_local_untouched(paths):
    remote, local = paths
    os.makedirs(os.path.dirname(local))
    make_db(local, 1)
    t = [0.0]

    def boom(*a):
        raise OSError("down")

    def sleep(s):
        t[0] += s

    r = run(remote, local, fetch=boom, clock=lambda: t[0], sleep=sleep)
    assert r is SyncResult.OFFLINE and t[0] <= 60 and val(local) == 1


def test_corrupt_download_keeps_local(paths):
    remote, local = paths
    os.makedirs(os.path.dirname(local))
    make_db(local, 1)
    with open(remote, "wb") as f:
        f.write(b"not a database" * 100)
    assert run(remote, local) is SyncResult.INVALID_DOWNLOAD
    assert val(local) == 1 and not os.path.exists(local + ".download")


def test_download_without_version_table_invalid(paths):
    remote, local = paths
    make_db(remote, 0, table=False)
    assert run(remote, local) is SyncResult.INVALID_DOWNLOAD
    assert not os.path.exists(local)


def test_swap_failure_restores_local(paths, monkeypatch):
    remote, local = paths
    os.makedirs(os.path.dirname(local))
    make_db(remote, 9)
    make_db(local, 1)
    real = os.replace

    def flaky(a, b):
        if a.endswith(".download"):
            raise OSError("locked")
        real(a, b)

    monkeypatch.setattr(os, "replace", flaky)
    assert run(remote, local) is SyncResult.ERROR
    monkeypatch.undo()
    assert val(local) == 1
