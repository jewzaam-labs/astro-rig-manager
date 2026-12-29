"""Load and validate a rig config (YAML or JSON). Never auto-created.

The config is an ordered list of steps that reproduces the rig's startup bat file.
An invalid step is reported and skipped; the rest still runs.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    """Raised with a message that names the fix."""


_UNSET = re.compile(r"\$\{([^}]*)\}")


def _unset(value: Any) -> list[str]:
    """Names of ${VAR} still present after expansion (i.e. not set)."""
    if isinstance(value, str):
        return _UNSET.findall(value)
    if isinstance(value, list):
        return [n for v in value for n in _unset(v)]
    if isinstance(value, dict):
        return [n for v in value.values() for n in _unset(v)]
    return []


def _expand(value: Any) -> Any:
    """Expand ${VAR} from the environment (unset ones are reported by parse)."""
    if isinstance(value, str):
        return os.path.expandvars(value)
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


def _str_list(errs: list[str], where: str, v: Any) -> None:
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        errs.append(f"{where}: must be a list of non-empty strings")


def _req_str(errs: list[str], where: str, s: dict[str, Any], key: str) -> None:
    if not isinstance(s.get(key), str) or not s[key]:
        errs.append(f"{where}.{key}: required, a non-empty string")


_DB_KEYS = (
    "url",
    "download_path",
    "download_filename",
    "local_db_path",
    "sql_query_numeric",
)


def _schedulerdb(errs: list[str], where: str, c: dict[str, Any]) -> None:
    for k in _DB_KEYS:
        _req_str(errs, where, c, k)
    for k in ("max_retries", "retry_delay_seconds"):
        v = c.get(k)
        if k in c and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
            errs.append(f"{where}.{k}: must be a number >= 0")
        elif k == "max_retries" and isinstance(v, float):
            errs.append(f"{where}.{k}: must be a whole number")


def _nina(errs: list[str], where: str, s: dict[str, Any]) -> None:
    _req_str(errs, where, s, "skip_if_running")
    progs = s.get("programs")
    if not isinstance(progs, list) or not progs:
        errs.append(f"{where}.programs: required, a non-empty list")
        return
    for i, p in enumerate(progs):
        w = f"{where}.programs[{i}]"
        if not isinstance(p, dict) or not ("path" in p or "schedulerdb" in p):
            errs.append(f"{w}: must be a mapping with 'path' or 'schedulerdb'")
            continue
        if "path" in p and "schedulerdb" in p:
            errs.append(f"{w}: use exactly one of 'path' or 'schedulerdb'")
            continue
        if "path" in p:
            _req_str(errs, w, p, "path")
            if "args" in p:
                _str_list(errs, f"{w}.args", p["args"])
        elif not isinstance(p["schedulerdb"], dict):
            errs.append(f"{w}.schedulerdb: must be a mapping")
        else:
            _schedulerdb(errs, f"{w}.schedulerdb", p["schedulerdb"])
        if "foreground" in p and not isinstance(p["foreground"], bool):
            errs.append(f"{w}.foreground: must be true or false")


def _check(errs: list[str], where: str, s: Any) -> None:
    if not isinstance(s, dict):
        errs.append(f"{where}: must be a mapping")
        return
    t = s.get("type")
    if t == "wait":
        n = s.get("seconds")
        if isinstance(n, bool) or not isinstance(n, (int, float)) or n < 0:
            errs.append(f"{where}.seconds: must be a number >= 0")
    elif t == "phd2":
        _req_str(errs, where, s, "path")
        _req_str(errs, where, s, "profile")
    elif t == "nina":
        _nina(errs, where, s)
    elif t in ("spawn", "run"):
        _req_str(errs, where, s, "command")
    elif t == "mkdir":
        _str_list(errs, f"{where}.paths", s.get("paths"))
    elif t == "loop":
        sub = s.get("steps")
        if not isinstance(sub, list) or not sub:
            errs.append(f"{where}.steps: required, a non-empty list")
        else:
            for i, x in enumerate(sub):
                _check(errs, f"{where}.steps[{i}]", x)
            if not any(
                isinstance(x, dict)
                and x.get("type") == "wait"
                and isinstance(x.get("seconds"), (int, float))
                and not isinstance(x.get("seconds"), bool)
                and x["seconds"] > 0
                for x in sub
            ):
                errs.append(f"{where}.steps: needs a 'wait' step with seconds > 0")
    else:
        errs.append(
            f"{where}.type: must be one of " "phd2, nina, wait, spawn, run, mkdir, loop"
        )


def parse(data: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (valid expanded steps, errors). Invalid steps are dropped, not fatal."""
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list):
        raise ConfigError("config must be a mapping with a 'steps' list")
    steps: list[dict[str, Any]] = _expand(data["steps"])
    good: list[dict[str, Any]] = []
    errors: list[str] = []
    for i, s in enumerate(steps):
        errs: list[str] = [
            f"steps[{i}]: environment variable {n} is not set"
            for n in dict.fromkeys(_unset(s))
        ]
        _check(errs, f"steps[{i}]", s)
        errors += errs
        if not errs:
            good.append(s)
    return good, errors


def load(path: str | Path) -> tuple[list[dict[str, Any]], list[str]]:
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
    except yaml.YAMLError as e:
        # Never echo str(e): it quotes source text, which may hold secrets.
        m = getattr(e, "problem_mark", None)
        where = f" at line {m.line + 1}, column {m.column + 1}" if m else ""
        raise ConfigError(f"config is not valid YAML{where}") from None
    except json.JSONDecodeError as e:
        raise ConfigError(
            f"config is not valid JSON at line {e.lineno}, column {e.colno}"
        ) from None
    except (OSError, ValueError) as e:
        raise ConfigError(f"cannot read {p}: {type(e).__name__}") from None
    return parse(data)
