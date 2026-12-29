"""Port of start-nina.py, behaviour unchanged.

A program is either an executable (path, args, foreground) or a `schedulerdb` mapping
that stands for `python copy-schedulerdb.py --config ...` (run in-process, foreground).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from astro_rig_manager.schedulerdb import DatabaseSync

logger = logging.getLogger(__name__)


def is_program_running(process_name: str) -> bool:
    """Whole tasklist text, case-insensitive substring."""
    try:
        result = subprocess.run(
            ["tasklist"], capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            logger.warning(f"tasklist exited with return code {result.returncode}")
        return process_name.lower() in result.stdout.lower()
    except Exception as e:
        logger.error(f"Error checking if program is running: {e}")
        return False


def stream_output(pipe: Any, channel: Any) -> None:
    try:
        for line in iter(pipe.readline, ""):
            if line:
                print(line.rstrip(), file=channel, flush=True)
    except Exception as e:
        logger.error(f"Error streaming output: {e}")
    finally:
        if pipe:
            pipe.close()


def run_schedulerdb(cfg: dict[str, Any]) -> bool:
    """copy-schedulerdb as a foreground step: a failure only logs and continues."""
    code = 0
    try:
        DatabaseSync(cfg).sync_databases()
    except SystemExit as e:
        code = 0 if e.code is None else e.code if isinstance(e.code, int) else 1
    except Exception as e:
        # Like a crashed copy-schedulerdb.py: warn and carry on to NINA.
        logger.warning(f"Program exited with return code 1 ({type(e).__name__})")
        return True
    if code != 0:
        logger.warning(f"Program exited with return code {code}")
    return True


def start_program(path: str, args: list[str], foreground: bool = True) -> bool:
    p = Path(path)
    resolved = p if p.is_absolute() else p.resolve()
    if not resolved.exists():
        which = shutil.which(path)
        if not which:
            logger.error(f"Program executable not found: {path}")
            return False
        resolved = Path(which)
    try:
        cmd = [str(resolved)] + args
        logger.info(f"Starting: {' '.join(cmd)}")
        process = subprocess.Popen(
            cmd,
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        threads = [
            threading.Thread(
                target=stream_output, args=(pipe, chan), daemon=not foreground
            )
            for pipe, chan in (
                (process.stdout, sys.stdout),
                (process.stderr, sys.stderr),
            )
        ]
        for t in threads:
            t.start()
        if foreground:
            rc = process.wait()
            for t in threads:
                t.join()
            if rc != 0:
                logger.warning(f"Program exited with return code {rc}")
        else:
            logger.info("Started background program (not waiting for completion)")
        return True
    except Exception as e:
        logger.error(f"Error starting program: {e}")
        return False


def run(step: dict[str, Any]) -> int:
    """Return the exit code start-nina.py would return."""
    if is_program_running(step["skip_if_running"]):
        logger.info(
            f"Process '{step['skip_if_running']}' is already running, skipping startup"
        )
        return 0
    progs = step["programs"]
    for i, prog in enumerate(progs):
        logger.info(f"Starting program {i + 1}/{len(progs)}")
        if "schedulerdb" in prog:
            ok = run_schedulerdb(prog["schedulerdb"])
        else:
            ok = start_program(
                prog["path"], prog.get("args", []), prog.get("foreground", True)
            )
        if not ok:
            logger.error(f"Failed to start program {i + 1}")
            return 1
    logger.info(f"All {len(progs)} program(s) started successfully")
    return 0
