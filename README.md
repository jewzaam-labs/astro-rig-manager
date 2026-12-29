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
2. `astro-rig-manager --config <file>` runs the steps (path can come from `ASTRO_RIG_MANAGER_CONFIG`).
   `--check` only validates the config. `${VAR}` is expanded; unknown variables stay as written.
3. Step types: `phd2` (port of start-phd2.py), `nina` (port of start-nina.py, with a `schedulerdb` program for copy-schedulerdb), `wait`, `spawn` (like `START /B`), `run` (foreground command, exit code ignored), `mkdir`, `loop` (forever).
4. Dev: `make check PY_SYS=python` (Windows without `python3`). `phd2` needs `phd2client` installed.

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

