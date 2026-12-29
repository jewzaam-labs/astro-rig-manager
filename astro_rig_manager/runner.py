"""Run the configured steps in order, like the rig's bat file.

No readiness checks, no restarts, no abort: a failing step is logged and
the next one runs.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from astro_rig_manager import nina, phd2

log = logging.getLogger("astro_rig_manager")


def _phd2(s: dict[str, Any]) -> None:
    rc = phd2.run(
        s["path"],
        s["profile"],
        s.get("host", "localhost"),
        s.get("port", 4400),
        s.get("startup_timeout", 30),
    )
    if rc != 0:
        log.warning("Warning: PHD2 startup or device connection failed")


def _spawn(s: dict[str, Any]) -> None:
    """START /B: fire and forget on the same console, no checks."""
    subprocess.Popen(s["command"], shell=True, cwd=s.get("cwd") or None)


def _run(s: dict[str, Any]) -> None:
    """Foreground command; a non-zero exit code is logged, nothing more."""
    r = subprocess.run(s["command"], shell=True, cwd=s.get("cwd") or None, check=False)
    rc = getattr(r, "returncode", 0)
    if rc:
        log.warning("run step exited with return code %s: %s", rc, s["command"])


def _mkdir(s: dict[str, Any]) -> None:
    for p in s["paths"]:
        Path(p).mkdir(parents=True, exist_ok=True)


try:
    import msvcrt
except ImportError:  # not Windows
    msvcrt = None  # type: ignore[assignment]


def timeout_sleep(seconds: float) -> None:
    """Like `timeout /t N`: a keypress ends the wait early.

    Needs a Windows console (msvcrt and a tty stdin). Anywhere else (service,
    redirected stdin, other OS) it is a plain sleep.
    """
    if msvcrt is None or not sys.stdin or not sys.stdin.isatty():
        time.sleep(seconds)
        return
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if msvcrt.kbhit():
            msvcrt.getch()
            return
        time.sleep(min(0.1, max(0.0, end - time.monotonic())))


class Runner:
    def __init__(
        self,
        sleep: Callable[[float], None] = timeout_sleep,
        max_loops: int | None = None,
    ) -> None:
        self.sleep = sleep
        self.max_loops = max_loops  # None = forever (tests only)

    def step(self, s: dict[str, Any]) -> None:
        t = s["type"]
        if t in ("run", "spawn"):
            log.info("%s step: %s", t, s["command"])
        elif t == "mkdir":
            log.info("mkdir step: %s", ", ".join(s["paths"]))
        try:
            if t == "wait":
                self.sleep(s["seconds"])
            elif t == "loop":
                self.loop(s["steps"])
            elif t == "phd2":
                _phd2(s)
            elif t == "nina":
                nina.run(s)
            elif t == "spawn":
                _spawn(s)
            elif t == "run":
                _run(s)
            elif t == "mkdir":
                _mkdir(s)
        except Exception as e:  # a bat never stops on a failed line
            log.error(
                "step %s failed: %s", t, type(e).__name__
            )  # no str(e): may hold a URL

    def loop(self, steps: list[dict[str, Any]]) -> None:
        n = 0
        while self.max_loops is None or n < self.max_loops:
            for s in steps:
                self.step(s)
            n += 1

    def run(self, steps: list[dict[str, Any]]) -> None:
        for s in steps:
            self.step(s)

    def sync_logs(self, steps: list[dict[str, Any]]) -> bool:
        """Run the first loop's body once, without its waits. False if no loop."""
        for s in steps:
            if s["type"] == "loop":
                for b in s["steps"]:
                    if b["type"] not in (
                        "wait",
                        "loop",
                    ):  # nested loops would never end
                        self.step(b)
                return True
        log.error("no loop step in the config: nothing to sync")
        return False
