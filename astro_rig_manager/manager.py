"""Ordered start with readiness checks, then supervision with backoff."""

from __future__ import annotations

import logging
import logging.handlers
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Protocol

from astro_rig_manager.config import Component, Config
from astro_rig_manager.probes import Check, make_check, wait_ready

log = logging.getLogger("astro_rig_manager")

PENDING, STARTING, UP, DOWN, FAILED, SKIPPED = (
    "pending",
    "starting",
    "up",
    "down",
    "failed",
    "skipped",
)


class Handle(Protocol):
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...


Launcher = Callable[[Component], Handle]


def component_logger(cfg: Config, name: str) -> logging.Logger:
    """Per-component rotating log file."""
    lg = logging.getLogger(f"astro_rig_manager.component.{name}")
    if not lg.handlers:
        Path(cfg.log_dir).mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(
            Path(cfg.log_dir) / f"{name}.log",
            maxBytes=cfg.log_max_bytes,
            backupCount=cfg.log_backups,
            encoding="utf-8",
        )
        h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        lg.propagate = False
    return lg


def _pump(stream: IO[str], lg: logging.Logger) -> None:
    for line in stream:
        lg.info(line.rstrip())


def popen_launcher(cfg: Config) -> Launcher:
    def launch(c: Component) -> Handle:
        lg = component_logger(cfg, c.name)
        # shell=False: argv list only, no shell parsing.
        proc = subprocess.Popen(
            list(c.command),
            cwd=c.cwd or None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        assert proc.stdout is not None
        threading.Thread(target=_pump, args=(proc.stdout, lg), daemon=True).start()
        return proc

    return launch


class Manager:
    def __init__(
        self,
        cfg: Config,
        launcher: Launcher,
        checks: dict[str, Check] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self.cfg = cfg
        self.launcher = launcher
        self.clock, self.sleep, self.wall = clock, sleep, wall
        self.components = [c for g in cfg.groups for c in g.components]
        self.checks = {
            c.name: (checks or {}).get(c.name) or make_check(c.probe)
            for c in self.components
        }
        self.state = {c.name: PENDING for c in self.components}
        self.start_time: dict[str, float] = {}
        self.handles: dict[str, Handle] = {}
        self._failures = {c.name: 0 for c in self.components}
        self._next_try = {c.name: 0.0 for c in self.components}
        self._stop = threading.Event()

    def _launch_and_wait(self, c: Component) -> bool:
        """Start c unless already ready, then wait for its readiness probe."""
        check = self.checks[c.name]
        self.state[c.name] = STARTING
        if check():
            ok = True  # adopted: already running (e.g. NINA started by hand)
        else:
            if not c.command:
                ok = wait_ready(check, c.timeout, clock=self.clock, sleep=self.sleep)
            else:
                h = self.launcher(c)
                self.handles[c.name] = h
                ok = wait_ready(
                    check,
                    c.timeout,
                    alive=lambda: h.poll() is None,
                    clock=self.clock,
                    sleep=self.sleep,
                )
        self.state[c.name] = UP if ok else FAILED
        if ok:
            self.start_time[c.name] = self.wall()
        else:
            log.error("component %s not ready within %ss", c.name, c.timeout)
        return ok

    def start_all(self) -> bool:
        """Start groups in order. False if a required component failed."""
        for gi, g in enumerate(self.cfg.groups):
            for c in g.components:
                if not self._launch_and_wait(c) and c.required:
                    log.error("required component %s failed: aborting", c.name)
                    for later in self.cfg.groups[gi:]:
                        for lc in later.components:
                            if self.state[lc.name] == PENDING:
                                self.state[lc.name] = SKIPPED
                    return False
        return True

    def tick(self) -> None:
        """One supervision pass: refresh state, restart dead restartable ones."""
        now = self.clock()
        for c in self.components:
            if self.state[c.name] in (PENDING, SKIPPED):
                continue
            if self.checks[c.name]():
                if self.state[c.name] != UP:
                    self.state[c.name] = UP
                    self.start_time[c.name] = self.wall()
                continue
            if self.state[c.name] == UP:
                self.state[c.name] = DOWN
                log.warning("component %s went down", c.name)
            if c.restart and now >= self._next_try[c.name]:
                self._restart(c, now)

    def _restart(self, c: Component, now: float) -> None:
        n = self._failures[c.name]
        delay = min(self.cfg.backoff_initial * 2**n, self.cfg.backoff_max)
        self._failures[c.name] = n + 1
        self._next_try[c.name] = now + delay
        log.warning("restarting %s (attempt %d, next in %.0fs)", c.name, n + 1, delay)
        if self._launch_and_wait(c):
            self._failures[c.name] = 0

    def run(self, interval: float = 5.0) -> None:
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(interval)

    def stop(self) -> None:
        """Stop supervising; terminate only what we launched and may terminate."""
        self._stop.set()
        for c in self.components:
            h = self.handles.get(c.name)
            if h and c.can_terminate and h.poll() is None:
                h.terminate()
