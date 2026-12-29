import sys
import types

from astro_rig_manager import phd2


class GErr(Exception):
    pass


def install(monkeypatch, guider_cls):
    m = types.ModuleType("phd2client.guider")
    m.Guider = guider_cls
    m.GuiderError = GErr
    monkeypatch.setitem(sys.modules, "phd2client", types.ModuleType("phd2client"))
    monkeypatch.setitem(sys.modules, "phd2client.guider", m)
    monkeypatch.setattr(phd2.time, "sleep", lambda s: None)


class OkGuider:
    inst = None

    def __init__(self, host, connect=False):
        OkGuider.inst = self
        self.disc = False
        self.err = None

    def ConnectEquipment(self, p):
        if self.err:
            raise self.err

    def Disconnect(self):
        self.disc = True


def test_missing_phd2client(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "phd2client.guider", None)
    assert phd2.run("p", "x") == 1


def test_not_running_start_and_ready(monkeypatch) -> None:
    install(monkeypatch, OkGuider)
    started = []
    monkeypatch.setattr(phd2, "is_phd2_running", lambda p: False)
    monkeypatch.setattr(phd2, "start_phd2", lambda p: started.append(p) or True)
    waits = []
    monkeypatch.setattr(
        phd2, "wait_for_phd2_server", lambda h, p, t: waits.append(t) or True
    )
    assert phd2.run("p", "x", startup_timeout=30) == 0
    assert started == ["p"] and waits == [30] and OkGuider.inst.disc


def test_start_fail_and_server_timeout(monkeypatch) -> None:
    install(monkeypatch, OkGuider)
    monkeypatch.setattr(phd2, "is_phd2_running", lambda p: False)
    monkeypatch.setattr(phd2, "start_phd2", lambda p: False)
    assert phd2.run("p", "x") == 1
    monkeypatch.setattr(phd2, "start_phd2", lambda p: True)
    monkeypatch.setattr(phd2, "wait_for_phd2_server", lambda *a, **k: False)
    assert phd2.run("p", "x") == 1


def test_already_running_waits_5_and_continues(monkeypatch) -> None:
    install(monkeypatch, OkGuider)
    monkeypatch.setattr(phd2, "is_phd2_running", lambda p: True)
    got = []
    monkeypatch.setattr(
        phd2, "wait_for_phd2_server", lambda h, p, timeout: got.append(timeout) or False
    )
    assert phd2.run("p", "x") == 0
    assert got == [5]


def test_connect_errors(monkeypatch) -> None:
    class G(OkGuider):
        def __init__(self, host, connect=False):
            super().__init__(host, connect)
            self.err = GErr("Equipment already connected")

    install(monkeypatch, G)
    monkeypatch.setattr(phd2, "is_phd2_running", lambda p: True)
    monkeypatch.setattr(phd2, "wait_for_phd2_server", lambda *a, **k: True)
    assert phd2.run("p", "x") == 0  # "connected" counts as success

    class H(G):
        def __init__(self, host, connect=False):
            super().__init__(host, connect)
            self.err = GErr("no profile")

    install(monkeypatch, H)
    assert phd2.run("p", "x") == 1


def test_connect_timeout_counts_ok(monkeypatch) -> None:
    import threading

    ev = threading.Event()

    class G:
        def ConnectEquipment(self, p):
            ev.wait(5)

    assert phd2.connect_equipment(G(), "x", GErr, timeout=0.05)
    ev.set()


def test_guider_connect_fallback_and_failure(monkeypatch) -> None:
    class Old(OkGuider):
        def __init__(self, host, connect=None):
            if connect is not None:
                raise TypeError
            super().__init__(host)
            self.connected = False

        def Connect(self):
            self.connected = True

    install(monkeypatch, Old)
    monkeypatch.setattr(phd2, "is_phd2_running", lambda p: True)
    monkeypatch.setattr(phd2, "wait_for_phd2_server", lambda *a, **k: True)
    assert phd2.run("p", "x") == 0 and Old.inst.connected

    class Bad:
        def __init__(self, *a, **k):
            raise GErr("down")

    install(monkeypatch, Bad)
    assert phd2.run("p", "x") == 1


def test_start_phd2_missing_exe(tmp_path) -> None:
    assert not phd2.start_phd2(str(tmp_path / "nope.exe"))


def test_is_running_substring_semantics(monkeypatch) -> None:
    class R:
        stdout = "phd2.exe 123"
        returncode = 0

    monkeypatch.setattr(phd2.subprocess, "run", lambda *a, **k: R())
    assert not phd2.is_phd2_running("C:/x/PHD2.exe")  # case-sensitive, as before
    R.stdout = "PHD2.exe 1"
    assert phd2.is_phd2_running("C:/x/PHD2.exe")

    def boom(*a, **k):
        raise OSError

    monkeypatch.setattr(phd2.subprocess, "run", boom)
    assert not phd2.is_phd2_running("PHD2.exe")


def test_wait_server_open_and_timeout() -> None:
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    port = s.getsockname()[1]
    assert phd2.wait_for_phd2_server("127.0.0.1", port, 2)
    s.close()
    assert not phd2.wait_for_phd2_server("127.0.0.1", port, 0)


def test_messages_go_to_logging(monkeypatch, caplog, capsys) -> None:
    import logging

    install(monkeypatch, OkGuider)
    monkeypatch.setattr(phd2, "is_phd2_running", lambda p: True)
    monkeypatch.setattr(phd2, "wait_for_phd2_server", lambda *a, **k: True)
    with caplog.at_level(logging.INFO):
        assert phd2.run("p", "x") == 0
    assert "PHD2 is ready with equipment connected" in caplog.text
    assert capsys.readouterr().out == ""


def test_disconnect_failure_logged_and_ignored(monkeypatch, caplog) -> None:
    class G(OkGuider):
        def Disconnect(self):
            raise RuntimeError("x")

    install(monkeypatch, G)
    monkeypatch.setattr(phd2, "is_phd2_running", lambda p: True)
    monkeypatch.setattr(phd2, "wait_for_phd2_server", lambda *a, **k: True)
    assert phd2.run("p", "x") == 0
    assert "Disconnect failed: RuntimeError" in caplog.text


def test_tasklist_failure_is_logged_and_not_running(monkeypatch, caplog) -> None:
    class R:
        stdout = ""
        returncode = 1

    monkeypatch.setattr(phd2.subprocess, "run", lambda *a, **k: R())
    assert not phd2.is_phd2_running("C:/x/PHD2.exe")
    assert "tasklist exited with return code 1" in caplog.text
