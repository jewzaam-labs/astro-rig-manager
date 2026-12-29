"""Scheduler DB sync: replace the local DB with the remote one when remote change_count is higher.

Port of the rig's copy-schedulerdb.py. Differences: 60 s total offline cap, download to a temp
file, sqlite verification, atomic swap with one .bak, refuses while NINA runs, enum result.
Stdlib only. The URL (a bearer credential) is never logged or put in an exception message.
"""
import enum
import logging
import os
import shutil
import sqlite3
import time
import urllib.request

log = logging.getLogger(__name__)

DEFAULT_QUERY = "SELECT change_count FROM db_changes"


class SyncResult(enum.Enum):
    UPDATED = "updated"  # local replaced (or created) from remote
    UP_TO_DATE = "up_to_date"  # local >= remote, kept
    OFFLINE = "offline"  # no download within the time cap, local untouched
    NINA_RUNNING = "nina_running"  # swap refused, local untouched
    INVALID_DOWNLOAD = "invalid_download"  # remote failed the sqlite/version check, local untouched
    ERROR = "error"  # local unreadable or swap failed, see log

    @property
    def ok(self):
        return self in (SyncResult.UPDATED, SyncResult.UP_TO_DATE)


def _fetch(url, dest, timeout, headers):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def read_version(path, query=DEFAULT_QUERY, missing_ok=False):
    """Integrity-check the DB and return the single numeric value of query.

    Raises sqlite3.Error/ValueError when bad. missing_ok: absent table/column counts as 0.
    """
    conn = sqlite3.connect(path)
    try:
        if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("integrity_check failed")
        try:
            rows = conn.execute(query).fetchall()
        except sqlite3.OperationalError as e:
            if missing_ok and ("no such table" in str(e) or "no such column" in str(e)):
                return 0.0
            raise
    finally:
        conn.close()
    if len(rows) != 1 or len(rows[0]) != 1 or rows[0][0] is None:
        raise ValueError("version query must return exactly one non-null value")
    return float(rows[0][0])


def _download(url, tmp, cap, retry_delay, fetch, headers, clock, sleep):
    """Retry until success or `cap` seconds total. True on success."""
    deadline = clock() + cap
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            return False
        try:
            fetch(url, tmp, remaining, headers)
            return True
        except Exception as e:  # network, HTTP, timeout, disk; never log the url
            log.warning("download failed: %s", type(e).__name__)
        if deadline - clock() <= retry_delay:
            return False
        sleep(retry_delay)


def sync(url, local_path, nina_running, *, headers=None, query=DEFAULT_QUERY,
         offline_cap=60.0, retry_delay=5.0,
         fetch=_fetch, clock=time.monotonic, sleep=time.sleep):
    """Sync local_path from url. nina_running: callable -> bool. Returns SyncResult."""
    if nina_running():
        log.warning("NINA running, not syncing")
        return SyncResult.NINA_RUNNING
    tmp = local_path + ".download"
    bak = local_path + ".bak"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
        if not _download(url, tmp, offline_cap, retry_delay, fetch, headers, clock, sleep):
            return SyncResult.OFFLINE
        try:
            remote = read_version(tmp, query)
        except (sqlite3.Error, ValueError) as e:
            log.error("downloaded DB invalid: %s", e)
            return SyncResult.INVALID_DOWNLOAD
        have_local = os.path.exists(local_path)
        if have_local:
            try:
                local = read_version(local_path, query, missing_ok=True)
            except (sqlite3.Error, ValueError) as e:
                log.error("local DB unreadable, not replacing: %s", e)
                return SyncResult.ERROR
            if remote <= local:
                log.info("local %s >= remote %s, keeping local", local, remote)
                return SyncResult.UP_TO_DATE
        if nina_running():  # NINA may have started during the download
            return SyncResult.NINA_RUNNING
        if have_local:
            os.replace(local_path, bak)
        try:
            os.replace(tmp, local_path)
        except OSError:
            if have_local:
                os.replace(bak, local_path)
            raise
        for ext in ("-wal", "-shm"):  # stale sidecars would corrupt the new file
            try:
                os.remove(local_path + ext)
            except FileNotFoundError:
                pass
        log.info("local replaced, remote version %s", remote)
        return SyncResult.UPDATED
    except OSError as e:
        log.error("sync failed: %s", e)
        return SyncResult.ERROR
    finally:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        except OSError:
            pass
