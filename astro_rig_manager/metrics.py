"""Prometheus text exposition of component state on a local /metrics."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from astro_rig_manager.manager import UP, Manager


def render(m: Manager) -> str:
    lines = [
        "# TYPE astro_rig_manager_component_up gauge",
        *(
            f'astro_rig_manager_component_up{{component="{n}"}} {int(s == UP)}'
            for n, s in m.state.items()
        ),
        "# TYPE astro_rig_manager_component_start_time_seconds gauge",
        *(
            f'astro_rig_manager_component_start_time_seconds{{component="{n}"}} {t:.0f}'
            for n, t in m.start_time.items()
        ),
    ]
    return "\n".join(lines) + "\n"


def serve(m: Manager, bind: str, port: int) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/metrics":
                self.send_error(404)
                return
            body = render(m).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    srv = ThreadingHTTPServer((bind, port), H)
    import threading

    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv
