# astro-rig-manager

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

