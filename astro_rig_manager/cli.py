"""Command line entry point."""

from __future__ import annotations

import argparse
import logging
import os
import sys

from astro_rig_manager.config import ConfigError, load
from astro_rig_manager.runner import Runner

ENV_VAR = "ASTRO_RIG_MANAGER_CONFIG"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="astro-rig-manager")
    ap.add_argument("--config", default=os.environ.get(ENV_VAR))
    ap.add_argument("--check", action="store_true", help="validate config and exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if not args.config:
        print(f"no config: pass --config <file> or set {ENV_VAR}", file=sys.stderr)
        return 2
    try:
        steps = load(args.config)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if args.check:
        print(f"config ok: {len(steps)} steps")
        return 0
    try:
        Runner().run(steps)
    except KeyboardInterrupt:
        pass
    return 0
