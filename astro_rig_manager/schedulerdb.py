"""Port of the rig's copy-schedulerdb.py, behaviour unchanged.

Downloads a database, compares one numeric value (change_count) in the download
and in the local DB, and replaces the local DB with a plain copy if the download
is larger. Differences from the original: config comes as a dict (url and
local_db_path from the caller), optional "headers" for the download, no URL in
the log. Failures log an error and sys.exit(1). Skipping the sync while NINA
runs is the caller's job (as in start-nina.py).
"""

import logging
import os
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


def _origin(url):
    u = urlparse(url)
    port = u.port or {"http": 80, "https": 443}.get(u.scheme)
    return (u.scheme, (u.hostname or "").lower(), port)


class _StripHeadersOnCrossHost(urllib.request.HTTPRedirectHandler):
    """Drop the configured headers when a redirect changes scheme, host or port,
    or goes to a non-https URL."""

    def __init__(self, headers):
        self._names = [h.capitalize() for h in headers]

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and (
            _origin(newurl) != _origin(req.full_url)
            or not newurl.startswith("https://")
        ):
            for n in self._names:
                new.remove_header(n)
        return new


def _safe_reason(e):
    """Describe a download error without echoing the URL (it is a bearer secret)."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    return type(e).__name__


class DatabaseSync:
    def __init__(self, config: dict):
        self.config = dict(config)
        for key in ["download_path", "local_db_path"]:
            if key in self.config:
                self.config[key] = os.path.expandvars(self.config[key])
        self._validate_config()

    def _validate_config(self):
        required = [
            "url",
            "download_path",
            "download_filename",
            "local_db_path",
            "sql_query_numeric",
        ]
        missing = [key for key in required if not self.config.get(key)]
        if missing:
            logger.error(f"Missing required configuration: {', '.join(missing)}")
            sys.exit(1)
        self.config.setdefault("retry_delay_seconds", 5)
        self.config.setdefault("max_retries", 30)

    def _retrieve(self, url, filepath):
        headers = self.config.get("headers")
        if not headers:
            urllib.request.urlretrieve(url, filepath)
            return
        req = urllib.request.Request(url, headers=headers)
        opener = urllib.request.build_opener(_StripHeadersOnCrossHost(headers))
        with opener.open(req) as r, open(filepath, "wb") as f:
            shutil.copyfileobj(r, f)

    def download_database(self) -> str:
        download_dir = Path(self.config["download_path"])
        download_dir.mkdir(parents=True, exist_ok=True)

        filepath = download_dir / self.config["download_filename"]

        if filepath.exists():
            logger.info(f"Removing existing file: {filepath}")
            filepath.unlink()

        max_retries = self.config["max_retries"]
        retry_delay = self.config["retry_delay_seconds"]

        for attempt in range(max_retries + 1):
            if attempt > 0:
                logger.info(f"Retry {attempt}/{max_retries} after {retry_delay}s")
                time.sleep(retry_delay)

            logger.info("Downloading")
            try:
                self._retrieve(self.config["url"], filepath)
                logger.info(f"Downloaded to {filepath}")
                return str(filepath)
            except urllib.error.URLError as e:
                if attempt < max_retries:
                    logger.warning(f"Network error: {_safe_reason(e)}")
                    continue
                else:
                    logger.error(
                        f"Download failed after {max_retries} retries: "
                        f"{_safe_reason(e)}"
                    )
                    sys.exit(1)
            except Exception as e:
                logger.error(f"Download failed: {type(e).__name__}")
                sys.exit(1)

    def query_value(self, db_path: str, allow_missing_table: bool = False) -> float:
        if not os.path.exists(db_path):
            logger.error(f"Database file not found: {db_path}")
            sys.exit(1)

        try:
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            cursor.execute(self.config["sql_query_numeric"])
            result = cursor.fetchall()
            conn.close()

            if len(result) != 1:
                logger.error(f"Query returned {len(result)} rows, expected 1")
                sys.exit(1)

            if len(result[0]) != 1:
                logger.error(f"Query returned {len(result[0])} columns, expected 1")
                sys.exit(1)

            value = result[0][0]
            if value is None:
                logger.error("Query returned NULL value")
                sys.exit(1)

            try:
                return float(value)
            except ValueError, TypeError:
                logger.error(f"Query value '{value}' cannot be converted to number")
                sys.exit(1)

        except sqlite3.Error as e:
            error_msg = str(e).lower()
            if allow_missing_table and (
                "no such table" in error_msg or "no such column" in error_msg
            ):
                logger.info("Table/column not found in local database, treating as 0")
                return 0.0
            logger.error(f"Database query failed: {e}")
            sys.exit(1)

    def sync_databases(self):
        downloaded_path = self.download_database()

        logger.info(f"Querying downloaded database: {downloaded_path}")
        downloaded_value = self.query_value(downloaded_path)
        logger.info(f"Downloaded value: {downloaded_value}")

        local_path = self.config["local_db_path"]
        if not os.path.exists(local_path):
            logger.info("Local database not found, copying downloaded database")
            Path(local_path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(downloaded_path, local_path)
            logger.info(f"Copied to {local_path}")
        else:
            logger.info(f"Querying local database: {local_path}")
            local_value = self.query_value(local_path, allow_missing_table=True)
            logger.info(f"Local value: {local_value}")

            if downloaded_value > local_value:
                logger.info(
                    f"Downloaded value ({downloaded_value}) > "
                    f"local value ({local_value}), replacing"
                )
                shutil.copy2(downloaded_path, local_path)
                logger.info(f"Replaced local database at {local_path}")
            else:
                logger.info(
                    f"Local value ({local_value}) >= "
                    f"downloaded value ({downloaded_value}), keeping local"
                )
