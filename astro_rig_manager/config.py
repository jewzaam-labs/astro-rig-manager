"""Load and validate a rig config (YAML or JSON). Never auto-created."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PROBE_TYPES = ("process", "tcp", "http")
_UNRESOLVED = re.compile(r"\$\{[^}]*\}")


class ConfigError(Exception):
    """Raised with a message that names the fix."""


@dataclass(frozen=True)
class Probe:
    type: str
    process: str = ""
    host: str = "127.0.0.1"
    port: int = 0
    url: str = ""


@dataclass(frozen=True)
class Component:
    name: str
    probe: Probe
    command: tuple[str, ...] = ()
    cwd: str = ""
    timeout: float = 30.0
    required: bool = True
    can_terminate: bool = True
    restart: bool = False


@dataclass(frozen=True)
class Group:
    name: str
    components: tuple[Component, ...]


@dataclass(frozen=True)
class Config:
    rig: str
    log_dir: str
    groups: tuple[Group, ...]
    metrics_bind: str = "127.0.0.1"
    metrics_port: int = 9190
    log_max_bytes: int = 5_000_000
    log_backups: int = 5
    backoff_initial: float = 1.0
    backoff_max: float = 60.0


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return os.path.expandvars(value)
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def _num(errs: list[str], where: str, v: Any, default: float) -> float:
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
        errs.append(f"{where}: must be a number > 0")
        return default
    return float(v)


def _probe(errs: list[str], where: str, raw: Any) -> Probe:
    if not isinstance(raw, dict) or raw.get("type") not in PROBE_TYPES:
        errs.append(f"{where}.ready.type: must be one of {', '.join(PROBE_TYPES)}")
        return Probe("process")
    t = raw["type"]
    if t == "process":
        if not raw.get("process"):
            errs.append(f"{where}.ready.process: required (executable name)")
        return Probe(t, process=str(raw.get("process", "")))
    if t == "tcp":
        port = raw.get("port")
        if not isinstance(port, int) or not 0 < port < 65536:
            errs.append(f"{where}.ready.port: must be an integer 1-65535")
            port = 0
        return Probe(t, host=str(raw.get("host", "127.0.0.1")), port=port)
    if not str(raw.get("url", "")).startswith(("http://", "https://")):
        errs.append(f"{where}.ready.url: must start with http:// or https://")
    return Probe(t, url=str(raw.get("url", "")))


def _component(errs: list[str], where: str, raw: Any) -> Component:
    if not isinstance(raw, dict):
        errs.append(f"{where}: must be a mapping")
        return Component("", Probe("process"))
    name = raw.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        errs.append(f"{where}.name: required, letters/digits/_.- only")
        name = ""
    cmd = raw.get("command", [])
    if not isinstance(cmd, list) or not all(isinstance(c, str) and c for c in cmd):
        errs.append(f"{where}.command: must be a list of non-empty strings")
        cmd = []
    for key in ("required", "can_terminate", "restart"):
        if key in raw and not isinstance(raw[key], bool):
            errs.append(f"{where}.{key}: must be true or false")
    restart = raw.get("restart") is True
    if restart and not cmd:
        errs.append(f"{where}.restart: needs a command")
    return Component(
        name=name,
        probe=_probe(errs, where, raw.get("ready")),
        command=tuple(cmd),
        cwd=str(raw.get("cwd", "")),
        timeout=_num(errs, f"{where}.timeout", raw.get("timeout"), 30.0),
        required=raw.get("required") is not False,
        can_terminate=raw.get("can_terminate") is not False,
        restart=restart,
    )


def _groups(errs: list[str], raw: Any) -> tuple[Group, ...]:
    if not isinstance(raw, list) or not raw:
        errs.append("groups: required, a non-empty list (started in order)")
        return ()
    out, seen = [], set[str]()
    for i, g in enumerate(raw):
        where = f"groups[{i}]"
        comps = g.get("components") if isinstance(g, dict) else None
        if not isinstance(comps, list) or not comps:
            errs.append(f"{where}.components: required, a non-empty list")
            continue
        built = tuple(
            _component(errs, f"{where}.components[{j}]", c) for j, c in enumerate(comps)
        )
        for c in built:
            if c.name in seen:
                errs.append(f"{where}: duplicate component name {c.name!r}")
            seen.add(c.name)
        out.append(Group(str(g.get("name", f"group{i}")), built))
    return tuple(out)


def parse(data: Any) -> Config:
    """Validate a raw mapping; raise ConfigError listing every problem."""
    if not isinstance(data, dict):
        raise ConfigError("config must be a mapping at the top level")
    data = _expand(data)
    errs: list[str] = []
    for m in _UNRESOLVED.findall(json.dumps(data)):
        errs.append(f"unset environment variable {m}: set it on the rig")
    for key in ("rig", "log_dir"):
        if not isinstance(data.get(key), str) or not data[key]:
            errs.append(f"{key}: required, a non-empty string")
    metrics = data.get("metrics") or {}
    port = metrics.get("port", 9190)
    if not isinstance(port, int) or not 0 <= port < 65536:
        errs.append("metrics.port: must be an integer 0-65535")
        port = 9190
    log = data.get("log") or {}
    backoff = data.get("restart_backoff") or {}
    cfg = Config(
        rig=str(data.get("rig", "")).lower(),
        log_dir=str(data.get("log_dir", "")),
        groups=_groups(errs, data.get("groups")),
        metrics_bind=str(metrics.get("bind", "127.0.0.1")),
        metrics_port=port,
        log_max_bytes=int(_num(errs, "log.max_bytes", log.get("max_bytes"), 5e6)),
        log_backups=int(_num(errs, "log.backups", log.get("backups"), 5)),
        backoff_initial=_num(
            errs, "restart_backoff.initial", backoff.get("initial"), 1
        ),
        backoff_max=_num(errs, "restart_backoff.max", backoff.get("max"), 60),
    )
    if errs:
        raise ConfigError("invalid config:\n  " + "\n  ".join(errs))
    return cfg


def load(path: str | Path) -> Config:
    p = Path(path)
    if not p.is_file():
        raise ConfigError(
            f"config file not found: {p}\n"
            "It is never created automatically. Copy config.example.yaml to "
            "that path and edit it, or pass --config / set ASTRO_RIG_MANAGER_CONFIG."
        )
    try:
        text = p.read_text(encoding="utf-8")
        data = json.loads(text) if p.suffix == ".json" else yaml.safe_load(text)
    except (OSError, ValueError, yaml.YAMLError) as e:
        raise ConfigError(f"cannot read {p}: {e}") from e
    return parse(data)
