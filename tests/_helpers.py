"""Gemeinsame Vorbereitung für die PC-Tests: Projektordner + Ersatzmodule
(uasyncio/ujson, und lvgl als Attrappe) in den Suchpfad, Beispieldaten."""

import os
import sys
import json
import copy
from unittest import mock

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
for p in (os.path.join(TESTS, "stubs"), ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

# LVGL gibt es nur auf dem Gerät - eine Attrappe reicht für Logik-Tests
sys.modules.setdefault("lvgl", mock.MagicMock())
try:
    import requests  # noqa: F401
except ImportError:  # widget_sources.py importiert requests
    sys.modules["requests"] = mock.MagicMock()

SAMPLE_PATH = os.path.join(TESTS, "data", "sensorhub_sample.json")


def sample():
    """Echte Antwort eines CM4Stack SensorHub (core2-sensorhub.data/1)."""
    with open(SAMPLE_PATH) as f:
        return json.load(f)


def sample_with_plant():
    """Beispiel plus ausgedachte Werte für Lärm, Kälteanlage, Bewegung, Energie."""
    d = copy.deepcopy(sample())
    d["noise"].update({"present": True, "ok": True, "db": 88.0, "peak_db": 91.0,
                       "window": {"leq": 72.0, "min": 51.0, "max": 91.0}})
    c = d["cooling"]
    c.update({"present": True, "ok": True, "refrigerant": "R410A", "t_evap": -6.0, "t_cond": 44.0,
              "superheat": 2.1, "subcooling": 4.0, "water_dt": 5.1, "water_dp": 0.32})
    for k, v in {"hp": 27.2, "lp": 5.1, "t_water1": 7.1, "t_water2": 12.2}.items():
        c["inputs"][k].update({"value": v, "ok": True})
    d["motion"].update({"present": True, "deviation_g": 0.004})
    d["energy"].update({"enabled": True, "present": True, "ok": True,
                        "meters": [{"name": "Kompressor", "power_w": 4210, "energy_kwh": 18234.5,
                                    "voltage_v": 231, "current_a": 6.4}]})
    return d


# Kachelgrößen quer 1280x720 (Karte w x h): 1x1, 2x1, 1x2, 2x2
TILE_SIZES = ((308, 211), (628, 211), (308, 434), (628, 434))


def fresh_labels():
    """Eigene Attrappe je Label (lv.label() liefert sonst immer dasselbe
    Objekt) - für Kachel-Tests, die die Texte prüfen."""
    import contextlib
    import screens.lgph_widget as lw
    import screens.hx_widget as hw
    stack = contextlib.ExitStack()
    for mod in (lw, hw):
        stack.enter_context(mock.patch.object(mod, "_label", side_effect=lambda *a, **k: mock.MagicMock()))
    return stack


def last_text(label):
    """Zuletzt gesetzter Text eines Label-Attrappen-Objekts ('' wenn keiner)."""
    calls = label.set_text.call_args_list
    return calls[-1][0][0] if calls else ""


def reset_hub(cm4_hub, cfg=None):
    """cm4_hub in einen definierten Ausgangszustand bringen."""
    from sensors.history import TieredHistory
    cm4_hub.cfg_load = (lambda: cfg) if cfg is not None else (lambda: {"cm4_hub": {"enabled": True, "base_url": "http://x"}})
    cm4_hub.on_alarm = None
    cm4_hub.on_update = None
    cm4_hub.STATE.update({"enabled": True, "ok": False, "msg": "Aus", "last_ok_ms": None, "sensors": {},
                          "diff": None, "alarms": [], "noise": None, "motion": None, "cooling": None,
                          "energy": None, "system": None, "hx": None, "version": 0, "errors": 0})
    cm4_hub._histories.clear()
    cm4_hub._last_keys.clear()
    cm4_hub._last_diff_key[0] = None
    cm4_hub._alarm_since.clear()
    cm4_hub.diff_history = TieredHistory(keys=("dp_pa",))
    cm4_hub.plant_history = TieredHistory(keys=cm4_hub.PLANT_KEYS)


def require_mode(mode):
    """Testdatei nur in einer Betriebsart ausführen (edition.py; gesetzt über
    die Umgebungsvariable TAB5_MODE, siehe run_tests.py). Am Anfang einer
    Testdatei aufrufen - in der anderen Betriebsart gilt sie als übersprungen."""
    import unittest
    import edition
    if edition.NAME != mode:
        raise unittest.SkipTest("nur Betriebsart %s (aktiv: %s)" % (mode, edition.NAME))
