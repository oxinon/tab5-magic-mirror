"""Config-Umstellung, Projekt-Zuschnitt (edition.py) und Datencache der Widgets."""

import time
import unittest

import _helpers  # noqa: F401
_helpers.require_mode("online")
import config
import edition


def _profile(widgets):
    return {"screens": {"dashboards": [{"id": "dashboard1", "widgets": widgets}]}}


class MigrationTest(unittest.TestCase):
    def test_legacy_tiles_are_merged(self):
        cfg = _profile([
            {"id": "climate", "type": "climate", "enabled": True},
            {"id": "climate_ext", "type": "climate_ext", "enabled": False, "base_url": "http://192.168.1.30"},
            {"id": "ce2", "type": "climate_ext", "enabled": False, "base_url": "http://10.0.0.5"},
            {"id": "air_quality_ext1", "type": "air_quality_ext1", "enabled": True},
            {"id": "air_quality_ext2", "type": "air_quality_ext2", "enabled": False},
            {"id": "hc", "type": "hub_climate", "sensor": "hub2", "enabled": True},
        ])
        config._migrate_sensor_tiles(cfg)
        ws = {w["id"]: w for w in cfg["screens"]["dashboards"][0]["widgets"]}
        self.assertEqual(ws["climate"]["sensor"], "internal")
        self.assertNotIn("climate_ext", ws, "unbenutzter Platzhalter fällt weg")
        self.assertNotIn("air_quality_ext2", ws)
        self.assertEqual((ws["ce2"]["type"], ws["ce2"]["sensor"]), ("climate", "url"))
        self.assertEqual((ws["air_quality_ext1"]["type"], ws["air_quality_ext1"]["sensor"]), ("air_quality", "ext1"))
        self.assertEqual((ws["hc"]["type"], ws["hc"]["sensor"]), ("climate", "hub2"))

    def test_idempotent(self):
        cfg = _profile([{"id": "a", "type": "air_quality_ext3", "enabled": True}])
        config._migrate_sensor_tiles(cfg)
        once = repr(cfg)
        config._migrate_sensor_tiles(cfg)
        self.assertEqual(once, repr(cfg))

    def test_defaults_have_new_settings(self):
        cfg = config._merge_defaults({}, config.DEFAULTS)
        self.assertIn("cm4_hub", cfg, "gemeinsame config.json für beide Betriebsarten")
        self.assertEqual(cfg["mode"], "online")
        self.assertEqual(len(cfg["atom_boards"]), 2, "Atom-Schalter gibt es wieder")
        self.assertEqual(len(cfg["room_sensor"]["external_sources"]), 2)
        self.assertIn("auto_rotate_s", cfg["screens"])


class EditionTest(unittest.TestCase):
    """Online-Projekt: Kacheln aus dem HMI-Projekt fallen beim Laden weg."""

    def test_foreign_widgets_dropped(self):
        cfg = _profile([
            {"id": "news", "type": "news", "enabled": True},
            {"id": "hn", "type": "hub_noise", "enabled": True},
            {"id": "lc", "type": "line_chart", "sensor": "internal", "enabled": True},
            {"id": "g", "type": "gauge", "enabled": False},
            {"id": "atom1_switches", "type": "relay_pair", "board_index": 0, "enabled": True},
            {"id": "acceleration", "type": "acceleration", "enabled": False},
            {"id": "c1", "type": "climate", "sensor": "ext2", "enabled": True},
            {"id": "c2", "type": "climate", "sensor": "hub3", "enabled": True},
            {"id": "a5", "type": "air_quality", "sensor": "ext5", "enabled": True},
            {"id": "dc", "type": "dc_monitor", "enabled": True},
        ])
        config._drop_foreign_widgets(cfg)
        ids = [w["id"] for w in cfg["screens"]["dashboards"][0]["widgets"]]
        self.assertEqual(ids, ["news", "atom1_switches", "c1", "dc"])

    def test_default_widgets_all_supported(self):
        for w in config._DEFAULT_DASHBOARD_WIDGETS:
            self.assertIn(w["type"], edition.WIDGET_TYPES, w["id"])

    def test_full_load_is_clean(self):
        cfg = config._merge_defaults({}, config.DEFAULTS)
        config._drop_foreign_widgets(cfg)
        config._migrate_widget_fields(cfg)
        for p in cfg["screens"]["dashboards"]:
            for w in p["widgets"]:
                self.assertIn(w["type"], edition.WIDGET_TYPES)


class WidgetCacheTest(unittest.TestCase):
    """Bugfix: ein frisch gewähltes Dashboard zeigt zuletzt geladene Daten sofort."""

    def setUp(self):
        from screens import widget_catalog
        self.wc = widget_catalog
        self.wc._DATA_CACHE.clear()

    def _screen(self, cfg):
        applied = []
        s = self.wc.WidgetCatalogScreen.__new__(self.wc.WidgetCatalogScreen)
        s._parts = {"weather": {"kind": "weather", "cfg": cfg}}
        s._last_fetch = {}
        s._last_data = {}
        s._fetch_weather = lambda parts, data=None: applied.append(data)
        return s, applied

    def test_cached_data_shown_after_switch(self):
        cfg = {"id": "weather", "type": "weather", "location": "Hamburg", "position": "r1-c4"}
        old, _ = self._screen(cfg)
        self.wc._cache_store("weather", old._parts["weather"], {"ok": True, "temperature": 12.3})
        new_cfg = dict(cfg, position="r2-c1", title="Draussen")   # anderes Dashboard, andere Stelle
        new, applied = self._screen(new_cfg)
        new._apply_cached_data("weather")
        self.assertEqual(applied, [{"ok": True, "temperature": 12.3}])
        self.assertIn("weather", new._last_fetch, "frische Daten: kein sofortiger Neu-Abruf")

    def test_other_location_not_reused(self):
        cfg = {"id": "weather", "type": "weather", "location": "Hamburg"}
        old, _ = self._screen(cfg)
        self.wc._cache_store("weather", old._parts["weather"], {"ok": True, "temperature": 12.3})
        new, applied = self._screen(dict(cfg, location="Berlin"))
        new._apply_cached_data("weather")
        self.assertEqual(applied, [])

    def test_old_data_shown_but_refetched(self):
        cfg = {"id": "weather", "type": "weather", "location": "Hamburg"}
        self.wc._DATA_CACHE["weather"] = (self.wc._cache_signature("weather", cfg), time.time() - 3600,
                                          {"ok": True, "temperature": 1.0})
        new, applied = self._screen(cfg)
        new._apply_cached_data("weather")
        self.assertEqual(len(applied), 1)
        self.assertNotIn("weather", new._last_fetch, "veraltet: wird sofort neu abgerufen")

    def test_errors_not_cached(self):
        s, _ = self._screen({"id": "weather"})
        self.wc._cache_store("weather", s._parts["weather"], {"ok": False, "msg": "x"})
        self.assertNotIn("weather", self.wc._DATA_CACHE)


if __name__ == "__main__":
    unittest.main()


class CleanupTest(unittest.TestCase):
    """Entfernte Funktionen: T-Display-S3-Fernquelle, Sensor-Modus."""

    def test_old_sensor_mode_keys_dropped(self):
        cfg = config._merge_defaults({"room_sensor": {"mode": "both", "recheck_local_every_s": 30}}, config.DEFAULTS)
        config._drop_obsolete_keys(cfg)
        self.assertNotIn("mode", cfg["room_sensor"])
        self.assertNotIn("recheck_local_every_s", cfg["room_sensor"])
        self.assertTrue(cfg["screens"]["show_tabs"])

    def test_sensor_manager_local_only(self):
        from sensors.air_quality import SensorManager, SensorReading
        from sensors.history import SensorHistory

        class Local:
            def read(self):
                return SensorReading(temp_c=21.5, source="local", ok=True)
        hist = SensorHistory(max_len=5)
        m = SensorManager(Local(), history=hist)
        self.assertEqual(m.read().temp_c, 21.5)
        self.assertEqual(list(m.read_all()), ["local"])
        self.assertEqual(len(hist._buf), 1)

    def test_no_remote_source_left(self):
        import sensors.air_quality as aq
        self.assertFalse(hasattr(aq, "RemoteSensorSource"))
