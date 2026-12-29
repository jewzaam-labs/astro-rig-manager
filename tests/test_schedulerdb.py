import sqlite3
import urllib.error

import pytest

from astro_rig_manager import schedulerdb
from astro_rig_manager.schedulerdb import DatabaseSync


def make_db(path, count, table=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    if table:
        c.execute("CREATE TABLE db_changes (change_count INTEGER)")
        c.execute("INSERT INTO db_changes VALUES (?)", (count,))
    else:
        c.execute("CREATE TABLE other (x)")
    c.commit()
    c.close()


def val(path):
    c = sqlite3.connect(path)
    try:
        return c.execute("SELECT change_count FROM db_changes").fetchone()[0]
    finally:
        c.close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    remote = tmp_path / "remote.db"
    sleeps = []
    monkeypatch.setattr(schedulerdb.time, "sleep", sleeps.append)

    def retrieve(url, dest):
        import shutil

        shutil.copyfile(remote, dest)

    monkeypatch.setattr(schedulerdb.urllib.request, "urlretrieve", retrieve)
    cfg = {
        "url": "https://example.invalid/x",
        "download_path": str(tmp_path / "dl"),
        "download_filename": "s.db",
        "local_db_path": str(tmp_path / "local" / "s.db"),
        "sql_query_numeric": "SELECT change_count FROM db_changes",
        "retry_delay_seconds": 30,
        "max_retries": 20,
    }
    return tmp_path, remote, cfg, sleeps


def test_remote_higher_replaces(env):
    tmp, remote, cfg, _ = env
    make_db(remote, 5)
    make_db(tmp / "local" / "s.db", 3)
    DatabaseSync(cfg).sync_databases()
    assert val(cfg["local_db_path"]) == 5


def test_equal_keeps_local(env):
    tmp, remote, cfg, _ = env
    make_db(remote, 3)
    make_db(tmp / "local" / "s.db", 3)
    DatabaseSync(cfg).sync_databases()
    assert val(cfg["local_db_path"]) == 3


def test_missing_local_copies(env):
    _, remote, cfg, _ = env
    make_db(remote, 2)
    DatabaseSync(cfg).sync_databases()
    assert val(cfg["local_db_path"]) == 2


def test_local_missing_table_is_zero(env):
    tmp, remote, cfg, _ = env
    make_db(remote, 1)
    make_db(tmp / "local" / "s.db", 0, table=False)
    DatabaseSync(cfg).sync_databases()
    assert val(cfg["local_db_path"]) == 1


def test_old_download_deleted_first(env):
    tmp, remote, cfg, _ = env
    make_db(remote, 1)
    old = tmp / "dl" / "s.db"
    old.parent.mkdir()
    old.write_text("stale")
    DatabaseSync(cfg).sync_databases()
    assert val(old) == 1


def test_offline_retries_20_times_30s_then_exit1(env, monkeypatch):
    tmp, remote, cfg, sleeps = env
    make_db(tmp / "local" / "s.db", 1)

    def down(url, dest):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(schedulerdb.urllib.request, "urlretrieve", down)
    with pytest.raises(SystemExit) as e:
        DatabaseSync(cfg).sync_databases()
    assert e.value.code == 1 and sleeps == [30] * 20
    assert val(cfg["local_db_path"]) == 1


def test_missing_config_exits(env):
    _, _, cfg, _ = env
    del cfg["url"]
    with pytest.raises(SystemExit):
        DatabaseSync(cfg)


def test_bad_query_result_exits(env):
    _, remote, cfg, _ = env
    make_db(remote, 1)
    cfg["sql_query_numeric"] = "SELECT 1 UNION SELECT 2"
    with pytest.raises(SystemExit):
        DatabaseSync(cfg).sync_databases()


def test_download_logs_hide_url(tmp_path, monkeypatch, caplog) -> None:
    import urllib.error
    import urllib.request

    url = "https://secret.example/share?key=ABC"
    cfg = {
        "url": url,
        "download_path": str(tmp_path),
        "download_filename": "d",
        "local_db_path": str(tmp_path / "l"),
        "sql_query_numeric": "select 1",
        "max_retries": 1,
        "retry_delay_seconds": 0,
    }
    for exc in (
        urllib.error.URLError(OSError("getaddrinfo secret.example")),
        urllib.error.HTTPError(url, 403, "Forbidden", {}, None),
        ValueError(url),
    ):

        def boom(u, f, exc=exc):
            raise exc

        monkeypatch.setattr(urllib.request, "urlretrieve", boom)
        caplog.clear()
        with pytest.raises(SystemExit):
            DatabaseSync(cfg).download_database()
        assert "secret" not in caplog.text and "ABC" not in caplog.text
    assert "HTTP 403" in caplog.text or "ValueError" in caplog.text


def test_redirect_strips_headers_cross_host_only() -> None:
    import urllib.request

    h = schedulerdb._StripHeadersOnCrossHost({"Authorization": "x", "x-key": "y"})
    req = urllib.request.Request(
        "https://a.example/p", headers={"Authorization": "x", "x-key": "y"}
    )
    same = h.redirect_request(req, None, 302, "F", {}, "https://a.example/q")
    other = h.redirect_request(req, None, 302, "F", {}, "https://b.example/q")
    assert same.get_header("Authorization") == "x" and same.get_header("X-key") == "y"
    assert other.get_header("Authorization") is None
    assert other.get_header("X-key") is None


def test_headers_download_uses_opener(tmp_path, monkeypatch) -> None:
    import io
    import urllib.request

    seen = {}

    class Op:
        def open(self, req):
            seen["h"] = dict(req.header_items())
            return io.BytesIO(b"data")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a: Op())
    s = DatabaseSync(
        {
            "url": "https://a.example/x",
            "download_path": str(tmp_path),
            "download_filename": "d",
            "local_db_path": str(tmp_path / "l"),
            "sql_query_numeric": "select 1",
            "headers": {"Authorization": "t"},
        }
    )
    s._retrieve("https://a.example/x", tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == b"data"
    assert seen["h"]["Authorization"] == "t"


def test_redirect_strip_scheme_port_and_non_https() -> None:
    import urllib.request

    h = schedulerdb._StripHeadersOnCrossHost({"Authorization": "x"})
    req = urllib.request.Request("https://a.example/p", headers={"Authorization": "x"})

    def go(url):
        return h.redirect_request(req, None, 302, "F", {}, url)

    assert go("https://a.example:443/q").get_header("Authorization") == "x"
    assert go("https://A.example/q").get_header("Authorization") == "x"
    assert go("https://a.example:8443/q").get_header("Authorization") is None
    assert go("http://a.example/q").get_header("Authorization") is None
    plain = urllib.request.Request("http://a.example/p", headers={"Authorization": "x"})
    same = h.redirect_request(plain, None, 302, "F", {}, "http://a.example/q")
    assert same.get_header("Authorization") is None  # non-https target
