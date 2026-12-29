import socket

from astro_rig_manager.probes import http_ok, process_running, tcp_open, wait_ready


def test_tcp_open_and_closed() -> None:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    port = s.getsockname()[1]
    assert tcp_open("127.0.0.1", port)
    s.close()
    assert not tcp_open("127.0.0.1", port)


def test_http_ok() -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200 if self.path == "/ok" else 500)
            self.end_headers()

        def log_message(self, *a: object) -> None:
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    assert http_ok(base + "/ok")
    assert not http_ok(base + "/bad")
    srv.shutdown()
    assert not http_ok(base + "/ok")


def test_process_exact_name() -> None:
    import os

    import psutil

    me = psutil.Process(os.getpid()).name()
    assert process_running(me.upper())
    assert not process_running(me[:-1])  # substring must not match


def fake_time():
    t = [0.0]
    return (lambda: t[0]), (lambda d: t.__setitem__(0, t[0] + d))


def test_wait_ready_succeeds_after_polls() -> None:
    clock, sleep = fake_time()
    n = [0]

    def check() -> bool:
        n[0] += 1
        return n[0] >= 3

    assert wait_ready(check, 10, clock=clock, sleep=sleep)
    assert clock() == 1.0


def test_wait_ready_timeout_and_dead() -> None:
    clock, sleep = fake_time()
    assert not wait_ready(lambda: False, 5, clock=clock, sleep=sleep)
    assert clock() >= 5
    clock, sleep = fake_time()
    assert not wait_ready(lambda: False, 5, lambda: False, clock=clock, sleep=sleep)
    assert clock() == 0
