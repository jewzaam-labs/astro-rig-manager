"""Readiness probes: process, TCP port, HTTP URL. No fixed sleeps."""

from __future__ import annotations

import socket
import time
import urllib.error
import urllib.request
from collections.abc import Callable

import psutil

from astro_rig_manager.config import Probe

Check = Callable[[], bool]


def process_running(name: str) -> bool:
    """Exact (case-insensitive) executable name, never a substring match."""
    want = name.lower()
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower() == want:
            return True
    return False


def tcp_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310
            return bool(200 <= r.status < 400)
    except urllib.error.URLError, OSError, ValueError:
        return False


def make_check(p: Probe) -> Check:
    if p.type == "process":
        return lambda: process_running(p.process)
    if p.type == "tcp":
        return lambda: tcp_open(p.host, p.port)
    return lambda: http_ok(p.url)


def wait_ready(
    check: Check,
    timeout: float,
    alive: Callable[[], bool] = lambda: True,
    interval: float = 0.5,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Poll until check() is true. False on timeout or if alive() goes false."""
    deadline = clock() + timeout
    while True:
        if check():
            return True
        if not alive() or clock() >= deadline:
            return False
        sleep(interval)
