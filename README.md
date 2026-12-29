# astro-rig-manager

Python package `astro_rig_manager` (console script `astro-rig-manager`): starts rig
components (PHD2, NINA, exporters) in ordered groups with real readiness checks
(process, TCP port, HTTP URL), restarts exporters with backoff, writes per-component
rotating logs and serves component state on a local `/metrics`.
Alloy config for metric shipping is described further down.

## Manager

Reproduces `all-metrics-<rig>.bat` step by step from a config file: same order, fixed waits,
continue after any failure, no readiness checks, no restarts, no metrics endpoint.

1. `cp config.example.yaml <private path>` and edit. The file is never created automatically.
   Keep the real config outside the repo: it holds the scheduler-DB share URL, which is a secret.
   `.gitignore` blocks `config*.yaml|yml|json` except `config.example.yaml` as a second guard.
2. `astro-rig-manager --config <file>` runs the steps (path can come from `ASTRO_RIG_MANAGER_CONFIG`).
   Like the bat it never exits non-zero: a missing or unreadable config is logged and nothing runs;
   an invalid step is logged and skipped, the rest runs. `--check` only validates (exit 1 on errors, including a missing or unreadable file).
   `${VAR}` is expanded at load; an unset variable is a config error naming it (that step is skipped).
   `wait` is like `timeout /t`: on a Windows console a keypress ends it early; with no console it is a plain sleep.
   Log backup on demand: `astro-rig-manager sync-logs --config <file>` runs the body of the config's
   `loop` step once (same commands and destinations, waits and nested `loop` steps skipped) and exits 1 if there is nothing to sync (no config, or no `loop` step); a normal run always exits 0. It is a separate
   process, so the running instance needs no change and keeps its own 300 s period. If it overlaps
   the running loop, two xcopy runs may touch the same files (`/d` makes that harmless).
3. Step types: `phd2` (port of start-phd2.py), `nina` (port of start-nina.py, with a `schedulerdb` program for copy-schedulerdb), `wait`, `spawn` (like `START /B`), `run` (foreground command, exit code ignored), `mkdir`, `loop` (forever).
4. Dev: `make check PY_SYS=python` (Windows without `python3`). 
5. Requirements: `psutil`, `PyYAML`, `phd2client` (PHD2 event server client by Andy Galasso, PyPI 0.3.0, Python >= 3.13; used by the `phd2` step).
   A YAML/JSON syntax error is reported as line and column only, never quoting the file.

## Run

Set per-rig values as environment variables on the rig (client side):

- `RIG_HOST`: `host` label (`wanda`, `selya`, `glarf`).
- `RIG_REMOTE_WRITE_URL`: Prometheus remote-write URL. No auth is configured. If an endpoint needs auth, add it on the client, never in this repo.

Then: `alloy run config.alloy`. Check formatting with `alloy fmt config.alloy`.

## Label compatibility

- `host`: from `RIG_HOST` as an external label (added at remote write, like Prometheus).
- `job="prometheus"`: set by `job_name`. Rules may depend on it.
- `instance="localhost:<port>"`: from the target address. `by(host,instance)` queries need this unchanged.
- Kept metrics: names starting with `alpaca`, `phd2`, `nina`, `windows_cpu_time_total`, `windows_thermalzone_temperature_celsius`, `windows_thermalzone_percent_passive_limit` (same `keep` regex as today).
- Scrape interval 15s.
- No `up` or `scrape_*` series are shipped: they are produced by the scrape but dropped by the keep filter, as today.

## windows_exporter

Still scraped from `localhost:9182` (the standalone exporter). Alloy's built-in `prometheus.exporter.windows` has `cpu` and `thermalzone` collectors, but identical metric names and labels versus the exporter in use are not verified, so it is not used yet.

