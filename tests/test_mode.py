"""Betriebsart (edition.py): Erkennung, Umschalten mit geparkten Dashboards,
und dass nur der Code der aktiven Betriebsart geladen wird. Läuft in beiden
Betriebsarten (run_tests.py)."""

import copy
import json
import os
import subprocess
import sys
import unittest

import _helpers  # noqa: F401  (Suchpfad, Attrappen)
import edition
import config


def _cfg_with(types):
    return {"screens": {"dashboards": [
        {"id": "d1", "widgets": [{"id": "w%d" % i, "type": t, "enabled": True} for i, t in enumerate(types)]}]}}


class GuessModeTest(unittest.TestCase):
    def test_explicit_mode_wins(self):
        self.assertEqual(edition.guess_mode({"mode": "online", "cm4_hub": {"enabled": True}}), "online")

    def test_detect_from_widgets(self):
        self.assertEqual(edition.guess_mode(_cfg_with(["clock", "news", "crypto"])), "online")
        self.assertEqual(edition.guess_mode(_cfg_with(["clock", "hub_lgph"])), "hmi")

    def test_fallbacks(self):
        self.assertEqual(edition.guess_mode(None), edition.DEFAULT_MODE)
        self.assertEqual(edition.guess_mode(_cfg_with(["clock"])), edition.DEFAULT_MODE)
        cfg = _cfg_with(["clock"])
        cfg["cm4_hub"] = {"enabled": True}
        self.assertEqual(edition.guess_mode(cfg), "hmi")


class SwitchModeTest(unittest.TestCase):
    def _fresh(self):
        cfg = config._merge_defaults({}, config.DEFAULTS)
        config._migrate_mode(cfg)
        return cfg

    def test_round_trip_keeps_both_dashboards(self):
        cfg = self._fresh()
        here = edition.NAME
        other = "hmi" if here == "online" else "online"
        cfg["screens"]["dashboards"][0]["name"] = "Mein " + here
        mine = copy.deepcopy(cfg["screens"])

        self.assertTrue(config.switch_mode(cfg, other))
        self.assertEqual(cfg["mode"], other)
        self.assertEqual(cfg["parked_screens"][here], mine)
        # Standard-Dashboards der anderen Betriebsart, nur deren Kacheln
        types = {w["type"] for p in cfg["screens"]["dashboards"] for w in p["widgets"]}
        self.assertTrue(types <= set(edition.MODES[other]["widget_types"]), types)
        cfg["screens"]["dashboards"][0]["name"] = "Mein " + other

        self.assertTrue(config.switch_mode(cfg, here))
        self.assertEqual(cfg["screens"], mine)
        self.assertEqual(cfg["parked_screens"][other]["dashboards"][0]["name"], "Mein " + other)
        self.assertNotIn(here, cfg["parked_screens"])

    def test_noop_and_unknown(self):
        cfg = self._fresh()
        self.assertFalse(config.switch_mode(cfg, edition.NAME))
        self.assertFalse(config.switch_mode(cfg, "quatsch"))
        self.assertEqual(cfg["mode"], edition.NAME)

    def test_four_dashboards_each(self):
        for m in ("hmi", "online"):
            names = [p.get("name") for p in config.default_screens(m)["dashboards"]]
            self.assertEqual(names, ["Dashboard %d" % n for n in (1, 2, 3, 4)])

    def test_foreign_widgets_dropped_only_from_active(self):
        other = "hmi" if edition.IS_ONLINE else "online"
        foreign = "hub_lgph" if edition.IS_ONLINE else "news"
        cfg = self._fresh()
        cfg["screens"]["dashboards"][0]["widgets"].append({"id": "x", "type": foreign, "enabled": True})
        cfg["parked_screens"][other] = _cfg_with([foreign])["screens"]
        config._drop_foreign_widgets(cfg)
        active = [w["type"] for w in cfg["screens"]["dashboards"][0]["widgets"]]
        self.assertNotIn(foreign, active)
        self.assertEqual(cfg["parked_screens"][other]["dashboards"][0]["widgets"][0]["type"], foreign)


class LazyImportTest(unittest.TestCase):
    """Nur der Code der aktiven Betriebsart landet im Speicher."""

    def test_modules(self):
        code = (
            "import sys; sys.path[:0] = %r\n"
            "import _helpers, json\n"
            "import screens.dashboard, widget_sources, web_pages\n"
            "print(json.dumps(sorted(m for m in sys.modules if m in "
            "('lgph','hx','cm4_hub','screens.lgph_widget','screens.hx_widget','screens.chart_widgets',"
            "'widget_sources_online','screens.online_widgets','api_client','ha_client'))))\n"
        ) % ([os.path.dirname(os.path.abspath(__file__))],)
        env = dict(os.environ, TAB5_MODE=edition.NAME)
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                             cwd=os.path.dirname(os.path.abspath(__file__)))
        self.assertEqual(out.returncode, 0, out.stderr)
        loaded = set(json.loads(out.stdout.strip().splitlines()[-1]))
        if edition.IS_ONLINE:
            self.assertIn("widget_sources_online", loaded)
            self.assertIn("screens.online_widgets", loaded)
            self.assertFalse(loaded & {"lgph", "hx", "cm4_hub", "screens.chart_widgets", "screens.lgph_widget", "screens.hx_widget"}, loaded)
        else:
            self.assertFalse(loaded & {"widget_sources_online", "screens.online_widgets",
                                       "api_client", "ha_client"}, loaded)


if __name__ == "__main__":
    unittest.main()
