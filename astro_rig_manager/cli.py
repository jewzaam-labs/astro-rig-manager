"""Command line entry point.

Like the bat, a run never exits non-zero. Only --check and sync-logs do, when
they cannot do their job.
"""

from __future__ import annotations

import argparse
import logging
import os

from astro_rig_manager.config import ConfigError, load
from astro_rig_manager.runner import Runner

ENV_VAR = "ASTRO_RIG_MANAGER_CONFIG"
log = logging.getLogger("astro_rig_manager")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="astro-rig-manager")
    ap.add_argument(
        "command",
        nargs="?",
        choices=["sync-logs"],
        help="sync-logs: run the log-backup loop body once, now, and exit",
    )
    ap.add_argument("--config", default=os.environ.get(ENV_VAR))
    ap.add_argument("--check", action="store_true", help="validate config and exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if not args.config:
        log.error(
            "no config: pass --config <file> or set %s. Running nothing.", ENV_VAR
        )
        return 1 if args.check or args.command else 0
    try:
        steps, errors = load(args.config)
    except ConfigError as e:
        log.error("%s\nRunning nothing.", e)
        return 1 if args.check or args.command else 0
    for err in errors:
        log.error("invalid config, step skipped: %s", err)
    if args.check:
        print(f"config: {len(steps)} valid steps, {len(errors)} errors")
        return 1 if errors else 0
    try:
        if args.command == "sync-logs":
            if not Runner().sync_logs(steps):
                return 1  # nothing was synced
        else:
            Runner().run(steps)
    except KeyboardInterrupt:
        pass
    return 0
