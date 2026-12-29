"""Command line entry point."""

from __future__ import annotations

import argparse
import logging
import os
import sys

from astro_rig_manager.config import ConfigError, load
from astro_rig_manager.manager import Manager, popen_launcher
from astro_rig_manager.metrics import serve

ENV_VAR = "ASTRO_RIG_MANAGER_CONFIG"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="astro-rig-manager")
    ap.add_argument("--config", default=os.environ.get(ENV_VAR))
    ap.add_argument("--check", action="store_true", help="validate config and exit")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if not args.config:
        print(f"no config: pass --config <file> or set {ENV_VAR}", file=sys.stderr)
        return 2
    try:
        cfg = load(args.config)
    except ConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if args.check:
        print(f"config ok: rig {cfg.rig}")
        return 0
    m = Manager(cfg, popen_launcher(cfg))
    srv = serve(m, cfg.metrics_bind, cfg.metrics_port)
    try:
        if not m.start_all():
            print("startup failed: see component logs", file=sys.stderr)
            return 1
        m.run()
    except KeyboardInterrupt:
        pass
    finally:
        m.stop()
        srv.shutdown()
    return 0
