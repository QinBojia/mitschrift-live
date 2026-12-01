"""Plugging devices in and out while capturing (pipeline.Pipeline + server.Backend, no audio
devices): a chosen device that isn't there leaves its side waiting instead of failing, an
unplugged one is closed, one that comes back is opened again - and the launch settings."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from livecapture import audio, i18n  # noqa: E402
from livecapture import pipeline as pl  # noqa: E402
from livecapture.server import Backend  # noqa: E402

HEADSET = "Headset (USB Audio) [Loopback]"


class FakeSource:
    def __init__(self, system, kind, device):
        if device and device not in system:  # like AudioSystem.find(): not plugged in
            raise LookupError(device)
        self.name = device or "Speakers [Loopback]"

    def start(self, feed):
        pass

    def stop(self):
        self.stopped = True


class FakeProc:
    lag = 0.0


def pipeline(monkeypatch, **settings) -> pl.Pipeline:
    monkeypatch.setattr(pl, "LiveSource", FakeSource)
    p = pl.Pipeline(pl.Settings(aec=False, zh=False, **settings), cache=None, on_caption=lambda c: None)
    monkeypatch.setattr(p, "_add_proc", lambda k: p.procs.__setitem__(k, FakeProc()))
    p.running = True
    return p


def test_a_chosen_device_that_is_not_plugged_in_waits(monkeypatch):
    p = pipeline(monkeypatch, speaker=HEADSET, sources=["other"])
    p._system = []  # no devices at all  # noqa: SLF001
    p._apply({"other"})  # noqa: SLF001 - doesn't raise: the side is on, without sound
    assert "other" in p.procs and "other" not in p.sources
    assert p.missing == {"other": HEADSET}
    assert p.describe_sources()["other"] == i18n.tr("device.missing", name="Headset (USB Audio)")
    p._system = [HEADSET]  # noqa: SLF001 - plugged in (the backend restarts the capture then)
    p._apply({"other"})  # noqa: SLF001
    assert p.missing == {} and p.sources["other"].name == HEADSET
    p.disconnect("other")  # unplugged again
    assert "other" not in p.sources and p.missing == {"other": HEADSET}


def test_no_default_device_is_still_an_error(monkeypatch):
    p = pipeline(monkeypatch, sources=["other"])
    p._system = []  # noqa: SLF001

    def no_default(system, kind, device):
        raise LookupError("no default output")

    monkeypatch.setattr(pl, "LiveSource", no_default)
    with pytest.raises(LookupError):
        p._apply({"other"})  # noqa: SLF001


def test_the_backend_follows_a_chosen_device(tmp_path, monkeypatch):
    cfg = tmp_path / "settings.json"
    pl.Settings(engine="cpu", target="off", zh=False, speaker=HEADSET, ui_lang=i18n.lang()).save(cfg)
    b = Backend(cfg)
    b._watching = True  # noqa: SLF001 - the lists come from the device watch
    restarts = []
    monkeypatch.setattr(b, "stop", lambda: restarts.append("stop"))
    monkeypatch.setattr(b, "start", lambda: restarts.append("start"))
    p = pipeline(monkeypatch, speaker=HEADSET, sources=["other"])
    p._system = [HEADSET]  # noqa: SLF001
    p._apply({"other"})  # noqa: SLF001
    b.pipeline = p
    sent = []
    b.listeners.append(sent.append)

    b._devices = {"speakers": ["Speakers [Loopback]"], "mics": []}  # noqa: SLF001 - unplugged
    b._on_devices_changed()  # noqa: SLF001
    assert "other" not in p.sources and p.missing == {"other": HEADSET} and not restarts
    assert sent[0]["type"] == "devices" and sent[0]["speakers"] == ["Speakers [Loopback]"]

    b._devices = {"speakers": ["Speakers [Loopback]", HEADSET], "mics": []}  # noqa: SLF001 - back
    b._on_devices_changed()  # noqa: SLF001
    assert restarts == ["stop", "start"]
    p.running = False  # (a made-up pipeline: nothing to stop)
    b.shutdown()


def test_saved_device_names_match_the_windows_list():
    assert audio.device_present(HEADSET, ["Speakers [Loopback]", HEADSET])
    assert audio.device_present("headset", [HEADSET])  # a part of the name, like AudioSystem.find()
    assert not audio.device_present(HEADSET, ["Speakers [Loopback]"])


def test_launch_settings(tmp_path):
    cfg = tmp_path / "settings.json"
    cfg.write_text("{}", encoding="utf-8")  # settings from before these existed
    s = pl.Settings.load(cfg)
    assert s.autostart and s.autorecord
    pl.Settings(autorecord=False, ui_lang=i18n.lang()).save(cfg)
    assert not Backend(cfg).record_on
    pl.Settings(autorecord=True, ui_lang=i18n.lang()).save(cfg)
    b = Backend(cfg)
    assert b.record_on  # ● Record is on from the start (recording begins with the capture)
    b.shutdown()
