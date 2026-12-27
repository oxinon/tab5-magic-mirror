"""Logik aus main.py ohne Gerät: Dashboard-Wechsel (Wischen, automatisch)
und Extern 1/2 ohne Neustart. main.py selbst braucht M5/LVGL, deshalb werden
nur die betroffenen Funktionen aus dem Quelltext geladen."""

import ast
import asyncio
import os
import time
import types
import unittest

import _helpers
_helpers.require_mode("online")
import config
from sensors.history import TieredHistory

WANTED = {"_shown_profile_id", "_note_dashboard_switch", "_request_profile_step",
          "_refresh_external_sources", "_get_shown_dashboard_profile",
          "_get_active_dashboard_profile", "dashboard_rotate_task", "_inactive_ms"}


def load_main_functions(namespace):
    with open(os.path.join(_helpers.ROOT, "main.py")) as f:
        tree = ast.parse(f.read())
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in WANTED]
    missing = WANTED - {n.name for n in nodes}
    assert not missing, "Funktionen fehlen in main.py: %s" % missing
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "main.py", "exec"), namespace)
    return namespace


class SwitchingTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config._merge_defaults({}, config.DEFAULTS)
        self.cfg["screens"]["dashboards"][2]["rotate"] = False
        clock = types.SimpleNamespace(ticks_ms=lambda: int(time.monotonic() * 1000),
                                      ticks_diff=lambda a, b: a - b)
        self.ns = load_main_functions({
            "config": types.SimpleNamespace(load_readonly=lambda: self.cfg), "time": clock,
            "asyncio": asyncio, "TieredHistory": TieredHistory,
            "HISTORY_KEYS": ("temp_c", "humidity", "pressure_hpa", "iaq_score", "sound_db"),
            "_runtime_profile_id": None, "_pending_switch": None, "_last_switch_ms": 0,
            "_HAS_DISPLAY": True, "burger_menu": None, "lv": None,
        })

    def test_swipe(self):
        self.ns["_request_profile_step"](1)
        self.assertEqual(self.ns["_pending_switch"], ("dashboard2", True))
        self.ns["_request_profile_step"](-1)
        self.assertEqual(self.ns["_pending_switch"], ("dashboard4", True))

    def test_rotation_skips_excluded_and_does_not_persist(self):
        self.ns["_runtime_profile_id"] = "dashboard2"
        self.ns["_request_profile_step"](1, persist=False)
        self.assertEqual(self.ns["_pending_switch"], ("dashboard4", False))

    def test_shown_profile(self):
        self.ns["_runtime_profile_id"] = "dashboard3"
        self.assertEqual(self.ns["_get_shown_dashboard_profile"](self.cfg)["id"], "dashboard3")

    def test_rotate_task(self):
        self.cfg["screens"]["auto_rotate_s"] = 5
        self.ns["_last_switch_ms"] = -10 ** 9

        async def run():
            task = asyncio.ensure_future(self.ns["dashboard_rotate_task"]())
            await asyncio.sleep(1.2)
            task.cancel()
        asyncio.run(run())
        self.assertEqual(self.ns["_pending_switch"], ("dashboard2", False))

    def test_rotation_off(self):
        self.cfg["screens"]["auto_rotate_s"] = 0

        async def run():
            task = asyncio.ensure_future(self.ns["dashboard_rotate_task"]())
            await asyncio.sleep(1.2)
            task.cancel()
        asyncio.run(run())
        self.assertIsNone(self.ns["_pending_switch"])


class ExternalSourcesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config._merge_defaults({}, config.DEFAULTS)
        self.ext = [{"name": "Extern %d" % (i + 1), "base_url": "", "enabled": False} for i in range(2)]
        self.hist = [TieredHistory(keys=("temp_c",)) for _ in range(2)]
        self.hist[0].add({"temp_c": 1.0})
        self.ns = load_main_functions({
            "config": types.SimpleNamespace(load_readonly=lambda: self.cfg),
            "TieredHistory": TieredHistory,
            "HISTORY_KEYS": ("temp_c", "humidity", "pressure_hpa", "iaq_score", "sound_db"),
            "external_sources_cfg": self.ext, "external_histories": self.hist,
            "_ext_api": [{"old": True}, None],
        })

    def test_new_source_without_reboot(self):
        self.cfg["room_sensor"]["external_sources"][0].update(
            {"name": "Keller", "base_url": "http://192.168.4.2", "enabled": True})
        self.assertTrue(self.ns["_refresh_external_sources"]())
        self.assertEqual(self.ext[0], {"name": "Keller", "base_url": "http://192.168.4.2", "enabled": True})
        self.assertEqual(len(self.ns["external_histories"][0]), 0, "neue Adresse: neuer Verlauf")
        self.assertIsNone(self.ns["_ext_api"][0])
        self.assertFalse(self.ns["_refresh_external_sources"](), "zweiter Aufruf: nichts zu tun")

    def test_rename_keeps_history(self):
        self.ext[0].update({"base_url": "http://a", "enabled": True})
        self.cfg["room_sensor"]["external_sources"][0].update({"name": "Neu", "base_url": "http://a", "enabled": True})
        self.assertTrue(self.ns["_refresh_external_sources"]())
        self.assertEqual(len(self.ns["external_histories"][0]), 1)


if __name__ == "__main__":
    unittest.main()
