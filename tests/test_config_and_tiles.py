"""Config-Umstellung, SensorHub-Kacheltexte und Datencache der Widgets."""

import time
import unittest

import _helpers  # noqa: F401
_helpers.require_mode("hmi")
from _helpers import sample, sample_with_plant, reset_hub
import config
import cm4_hub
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
        self.assertIn("alarms", cfg["cm4_hub"])
        self.assertIn("auto_rotate_s", cfg["screens"])
        # Einstellungen beider Betriebsarten liegen in derselben config.json
        for common in ("home_assistant", "wled_lights", "server"):
            self.assertIn(common, cfg)
        self.assertEqual(cfg["mode"], "hmi")


class EditionTest(unittest.TestCase):
    """HMI-Projekt: Kacheln aus dem Online-Projekt fallen beim Laden weg."""

    def test_foreign_widgets_dropped(self):
        cfg = _profile([
            {"id": "clock", "type": "clock", "enabled": True},
            {"id": "news", "type": "news", "enabled": True},
            {"id": "todo", "type": "todo", "enabled": False},
            {"id": "temp", "type": "ha_entity", "entity_id": "sensor.x", "enabled": True},
            {"id": "wled_light", "type": "wled_light", "enabled": False},
            {"id": "c1", "type": "climate", "sensor": "ext1", "enabled": True},
            {"id": "c2", "type": "climate", "sensor": "url", "enabled": True},
            {"id": "c3", "type": "climate", "sensor": "hub3", "enabled": True},
            {"id": "hn", "type": "hub_noise", "enabled": True},
            {"id": "atom1_switches", "type": "relay_pair", "board_index": 0, "enabled": True},
            {"id": "acceleration", "type": "acceleration", "enabled": True},
            {"id": "dc", "type": "dc_monitor_light", "enabled": True},
        ])
        config._drop_foreign_widgets(cfg)
        ids = [w["id"] for w in cfg["screens"]["dashboards"][0]["widgets"]]
        self.assertEqual(ids, ["clock", "c3", "hn", "atom1_switches", "acceleration", "dc"])

    def test_default_widgets_all_supported(self):
        for w in config._DEFAULT_DASHBOARD_WIDGETS:
            self.assertIn(w["type"], edition.WIDGET_TYPES, w["id"])

    def test_default_layout_fits_grid(self):
        cells = set()
        for w in config._DEFAULT_DASHBOARD_WIDGETS:
            if not w.get("enabled"):
                continue
            r, c = (int(x[1:]) for x in w["position"].split("-"))
            for cc in range(c, c + w.get("col_span", 1)):
                self.assertNotIn((r, cc), cells, w["id"])
                self.assertLessEqual(cc, 4)
                cells.add((r, cc))
        self.assertEqual(len(cells), 12, "4x3-Raster voll belegt")


class HubTileTextTest(unittest.TestCase):
    def setUp(self):
        reset_hub(cm4_hub)
        from screens import dashboard
        self.d = dashboard

    def lines(self, kind, tall=False):
        spec = self.d.HUB_TILE_KINDS[kind]
        return self.d._hub_tile_lines(kind, spec["lines_tall" if tall else "lines"], tall)

    def test_offline_before_first_answer(self):
        hero, lines = self.lines("hub_system")
        self.assertEqual(hero[0], "OFFLINE")

    def test_sample_values(self):
        cm4_hub.apply(cm4_hub.parse_data(sample()))
        self.assertEqual(self.lines("hub_diff")[0][0], "+38.0 Pa")
        self.assertEqual(self.lines("hub_system")[0][0], "ONLINE")
        self.assertEqual(self.lines("hub_noise")[0][0], "--")     # kein Mikrofon am Hub

    def test_plant_values(self):
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        _hero, lines = self.lines("hub_cooling", tall=True)
        self.assertEqual(lines[0][0], "HD 27.2  ND 5.1 bar")
        self.assertEqual(lines[2][1], "red", "Überhitzung 2.1 K ist kritisch")
        hero, _ = self.lines("hub_noise")
        self.assertEqual(hero, ("88 dB", "red"))

    def test_lines_fit_on_tile(self):
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        for kind in self.d.HUB_TILE_KINDS:
            _hero, lines = self.lines(kind, tall=True)
            for text, _color in lines:
                self.assertLessEqual(len(text), 24, "%s: %r zu lang für eine Kachel" % (kind, text))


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


class ChartSourceTest(unittest.TestCase):
    """Diagramme/Gauge lesen die richtigen RAM-Verläufe (screens/chart_widgets.py)."""

    def setUp(self):
        reset_hub(cm4_hub)
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        # Diagramm-Methoden stecken im HMI-Mixin von DashboardScreen
        from screens import dashboard
        self.s = dashboard.DashboardScreen.__new__(dashboard.DashboardScreen)
        self.s.history = None
        self.s.history_long = None
        self.s.external_histories = []
        self.s.external_sources_cfg = []

    def test_hub_slot_rows(self):
        rows = self.s._chart_history_rows({"sensor": "hub1", "range_s": 3600})
        self.assertEqual(rows[-1][1]["temp_c"], 25.84)

    def test_plant_rows_and_gauge(self):
        self.assertEqual(len(self.s._chart_history_rows({"sensor": "hubplant", "range_s": 3600})), 1)
        self.assertEqual(self.s._gauge_latest({"sensor": "hubplant", "metric": "hp_bar"}), 27.2)

    def test_default_titles(self):
        self.assertEqual(self.s._chart_default_title({"sensor": "hubplant", "metric": "superheat_k"}),
                         "Ueberhitzung - Hub")
        self.assertEqual(self.s._pressure_diff_default_title({"source": "hub"}), "dP Inlet - outlet")

    def test_unconfigured_external_source_is_empty(self):
        self.assertEqual(self.s._chart_history_rows({"sensor": "ext2", "range_s": 3600}), [])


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
