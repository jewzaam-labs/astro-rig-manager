import urllib.request

from astro_rig_manager.config import parse
from astro_rig_manager.manager import DOWN, FAILED, SKIPPED, UP, Manager
from astro_rig_manager.metrics import render, serve


def cfg(*comps, **extra):
    d = {"rig": "r", "log_dir": "x", "groups": [{"components": list(c)} for c in comps]}
    d.update(extra)
    return parse(d)


def comp(name, **kw):
    return {
        "name": name,
        "command": ["x"],
        "ready": {"type": "process", "process": name},
        **kw,
    }


class FakeHandle:
    def __init__(self):
        self.alive = True
        self.terminated = False

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.terminated = True


class World:
    """Fake launcher + probes. ready[name] says whether launching makes it up."""

    def __init__(self, ready):
        self.ready = ready
        self.up = set()
        self.launched = []
        self.handles = {}
        self.t = 0.0

    def launch(self, c):
        self.launched.append(c.name)
        h = FakeHandle()
        self.handles[c.name] = h
        if self.ready.get(c.name, True):
            self.up.add(c.name)
        else:
            h.alive = False
        return h

    def checks(self, names):
        return {n: (lambda n=n: n in self.up) for n in names}

    def manager(self, c):
        names = [x.name for g in c.groups for x in g.components]
        return Manager(
            c,
            self.launch,
            self.checks(names),
            clock=lambda: self.t,
            sleep=lambda d: setattr(self, "t", self.t + d),
            wall=lambda: 1000.0,
        )


def test_order_across_groups() -> None:
    w = World({})
    m = w.manager(cfg([comp("a"), comp("b")], [comp("c")]))
    assert m.start_all()
    assert w.launched == ["a", "b", "c"]
    assert set(m.state.values()) == {UP}


def test_required_failure_is_failure_and_skips_rest() -> None:
    w = World({"b": False})
    m = w.manager(cfg([comp("a"), comp("b")], [comp("c")]))
    assert not m.start_all()
    assert m.state == {"a": UP, "b": FAILED, "c": SKIPPED}
    assert "c" not in w.launched
    assert 'component_up{component="b"} 0' in render(m)


def test_optional_failure_continues() -> None:
    w = World({"b": False})
    m = w.manager(cfg([comp("a"), comp("b", required=False), comp("c")]))
    assert m.start_all()
    assert m.state["b"] == FAILED and m.state["c"] == UP


def test_timeout_without_exit_is_failure() -> None:
    w = World({})
    c = cfg([comp("a", timeout=3)])
    m = w.manager(c)
    w.launch = lambda comp_: FakeHandle()  # alive, never ready
    m.launcher = w.launch
    assert not m.start_all()
    assert m.state["a"] == FAILED and w.t >= 3


def test_already_running_not_relaunched() -> None:
    w = World({})
    w.up.add("a")
    m = w.manager(cfg([comp("a")]))
    assert m.start_all()
    assert w.launched == []


def test_restart_with_backoff_and_reset() -> None:
    w = World({"a": False})
    m = w.manager(cfg([comp("a", restart=True, required=False)]))
    m.start_all()
    assert w.launched == ["a"]
    m.tick()  # failed, _next_try 0 -> attempt, delay 1
    assert len(w.launched) == 2
    m.tick()  # too soon? t advanced by wait; next_try = t_before+1
    first = len(w.launched)
    w.t += 100
    m.tick()  # delay now 2
    assert len(w.launched) == first + 1
    w.ready["a"] = True
    w.t += 100
    m.tick()
    assert m.state["a"] == UP and m._failures["a"] == 0


def test_backoff_capped() -> None:
    w = World({"a": False})
    m = w.manager(
        cfg([comp("a", restart=True)], restart_backoff={"initial": 1, "max": 4})
    )
    for _ in range(6):
        w.t += 1000
        m._restart(m.components[0], w.t)
    assert m._next_try["a"] - w.t == 4


def test_down_then_recovers_without_restart_when_not_enabled() -> None:
    w = World({})
    m = w.manager(cfg([comp("a")]))
    m.start_all()
    w.up.discard("a")
    m.tick()
    assert m.state["a"] == DOWN and w.launched == ["a"]
    w.up.add("a")
    m.tick()
    assert m.state["a"] == UP


def test_stop_only_terminates_allowed() -> None:
    w = World({})
    m = w.manager(cfg([comp("a"), comp("b", can_terminate=False)]))
    m.start_all()
    m.stop()
    assert w.handles["a"].terminated and not w.handles["b"].terminated


def test_metrics_endpoint() -> None:
    w = World({})
    m = w.manager(cfg([comp("a")]))
    m.start_all()
    srv = serve(m, "127.0.0.1", 0)
    body = (
        urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/metrics", timeout=2)
        .read()
        .decode()
    )
    srv.shutdown()
    assert 'astro_rig_manager_component_up{component="a"} 1' in body
    assert 'component_start_time_seconds{component="a"} 1000' in body
