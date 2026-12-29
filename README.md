# astro-rig-manager

Python package `astro_rig_manager` (console script `astro-rig-manager`): starts rig
components (PHD2, NINA, exporters) in ordered groups with real readiness checks
(process, TCP port, HTTP URL), restarts exporters with backoff, writes per-component
rotating logs and serves component state on a local `/metrics`.
Alloy config for metric shipping is described further down.

## Manager

1. `cp config.example.yaml <private path>` and edit. The file is never created automatically.
2. `astro-rig-manager --config <file> --check` validates. Without `--check` it runs.
   The path can also come from `ASTRO_RIG_MANAGER_CONFIG`. `${VAR}` is expanded; unset is an error.
3. A failed required component stops startup and exits 1. Optional ones are marked failed and startup continues.
4. `can_terminate: false` (NINA, PHD2): the manager never terminates them on exit. Only `restart: true` components are restarted.
5. `/metrics` (default `127.0.0.1:9190`): `astro_rig_manager_component_up{component}` and `astro_rig_manager_component_start_time_seconds{component}`.
6. Dev: `make check PY_SYS=python` (Windows without `python3`).

Grafana Alloy config that reproduces what a rig's local Prometheus ships today.
`config.alloy` is a credential-free template. Nothing secret lives in this repo.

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

