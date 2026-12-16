import threading
from types import SimpleNamespace

import airnow_api
import airnow_nodes
import plugin


class InlineThread:
    def __init__(self, target=None, args=(), kwargs=None, daemon=None):
        self.target, self.args, self.kwargs = target, args, kwargs or {}

    def start(self):
        self.target(*self.args, **self.kwargs)


class Poly:
    def __init__(self):
        self.added = []

    def getValidAddress(self, a):
        return a

    def getValidName(self, n):
        return n

    def addNode(self, node):
        self.added.append(node)


class FakeNode:
    def __init__(self, poly, primary, address, name):
        self.address = address


def make(monkeypatch):
    calls = []
    monkeypatch.setattr(airnow_api, "refresh", lambda ctrl, force=False: calls.append(force))
    monkeypatch.setattr(airnow_nodes, "AirQualityNode", FakeNode)
    monkeypatch.setattr(threading, "Thread", InlineThread)
    c = plugin.Controller.__new__(plugin.Controller)
    c.poly = Poly()
    c.address = "ctl"
    return c, calls


def test_start_creates_node_and_refreshes(monkeypatch):
    c, calls = make(monkeypatch)
    c.start()
    assert c.aq["started"] is True and calls == [True]
    assert len(c.poly.added) == 1 and c.poly.added[0].address == "aqi"


def test_settings_before_start_do_not_refresh(monkeypatch):
    c, calls = make(monkeypatch)
    c.parameterHandler({"api_key": "K", "zip_code": "08090"})
    assert calls == [] and c.aq["cfg"] == {"api_key": "K", "zip_code": "08090"}


def test_changed_settings_after_start_refresh_but_unchanged_do_not(monkeypatch):
    c, calls = make(monkeypatch)
    c.parameterHandler({"api_key": "K", "zip_code": "08090"})
    c.start()
    calls.clear()
    c.parameterHandler({"api_key": "K", "zip_code": "08090"})
    assert calls == []
    c.parameterHandler({"api_key": "K", "zip_code": "90210"})
    assert calls == [True] and c.aq["cfg"]["zip_code"] == "90210"


def test_odd_settings_payload_does_not_raise(monkeypatch):
    c, calls = make(monkeypatch)
    c.parameterHandler(None)
    c.parameterHandler("junk")
    assert c.aq["cfg"] == {"api_key": "", "zip_code": ""}


def test_poll_refreshes_only_after_start(monkeypatch):
    c, calls = make(monkeypatch)
    c.shortPoll()
    assert calls == []
    c.start()
    calls.clear()
    c.shortPoll()
    assert calls == [False]


def test_refresh_command_forces(monkeypatch):
    c, calls = make(monkeypatch)
    c.refresh()
    assert calls == [True]
    assert set(plugin.Controller.commands) == {"REFRESH"}
    assert plugin.Controller.commands["REFRESH"] is plugin.Controller.refresh


def test_stop_sets_flag(monkeypatch):
    c, calls = make(monkeypatch)
    c.stop()
    assert c.aq["stopping"] is True
