"""Logik aus main.py ohne Gerät: Dashboard-Wechsel (Wischen, automatisch). main.py selbst braucht M5/LVGL, deshalb werden
nur die betroffenen Funktionen aus dem Quelltext geladen."""

import ast
import asyncio
import os
import time
import types
import unittest

import _helpers
_helpers.require_mode("hmi")
import config
from sensors.history import TieredHistory

WANTED = {"_shown_profile_id", "_note_dashboard_switch", "_request_profile_step",
          "_get_shown_dashboard_profile",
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


if __name__ == "__main__":
    unittest.main()
