"""h,x-Diagramm (Kühlermessung, Typ hub_hx): Block "hx" vom SensorHub,
Diagramm-Geometrie, deutsche Texte, Kachel-Aufbau, Registrierung, Farben."""

import json
import unittest
from unittest import mock

import _helpers  # noqa: F401  (Pfade/Ersatzmodule)
_helpers.require_mode("hmi")
from _helpers import sample, reset_hub, fresh_labels, last_text, TILE_SIZES
import cm4_hub
import hx_chart


def hub_hx():
    cm4_hub.apply(cm4_hub.parse_data(sample()))
    return cm4_hub.section("hx")


class ParseTest(unittest.TestCase):
    def setUp(self):
        reset_hub(cm4_hub)

    def test_block_from_hub(self):
        h = hub_hx()
        self.assertTrue(h["ok"])
        self.assertEqual(h["medium"], "refrigerant")
        self.assertEqual(len(h["points"]["1"]), 2)
        self.assertIsNotNone(h["points"]["K"])
        self.assertIn("k_t", h["values"])
        self.assertTrue(all(n["code"] for n in h["notes"]))

    def test_missing_block_and_garbage(self):
        d = sample()
        del d["hx"]
        cm4_hub.apply(cm4_hub.parse_data(d))
        self.assertTrue(cm4_hub.section("hx")["_offline"])
        self.assertEqual(hx_chart.message(None), "Hub liefert kein h,x (SensorHub aktualisieren)")
        d["hx"] = {"ok": True, "points": {"1": "x", "2": [1, None]}, "notes": [5, {"code": "dry"}]}
        p = cm4_hub.parse_data(d)["hx"]
        self.assertFalse(p["ok"])
        self.assertEqual([n["code"] for n in p["notes"]], ["dry"])

    def test_web_status_contains_hx(self):
        hub_hx()
        st = cm4_hub.status_for_api()
        self.assertTrue(st["sections"]["hx"]["ok"])
        json.dumps(st)


class ChartTest(unittest.TestCase):
    def setUp(self):
        reset_hub(cm4_hub)

    def test_grid_inside_plot(self):
        g = hx_chart.grid({}, 600, 400)
        self.assertGreater(len(g["sat"]), 10)
        self.assertEqual([pc for pc, _ in g["phi"]], list(hx_chart.PHI_LINES))
        for pts in [g["sat"]] + [p for _, p in g["phi"]] + [p for _, p in g["iso"]]:
            for x, y in pts:
                self.assertTrue(0 <= x < 600 and 0 <= y < 400)
        # Sättigungslinie steigt nach rechts an (y nach oben = kleiner)
        self.assertLess(g["sat"][-1][1], g["sat"][0][1])
        self.assertTrue(g["x_ticks"] and g["y_ticks"])

    def test_points_on_diagram(self):
        h = hub_hx()
        d = hx_chart.diagram(h, 600, 400)
        names = [p[0] for p in d["points"]]
        self.assertEqual(names, ["1", "2", "K"])
        p1, p2, k = d["points"]
        self.assertLess(p1[2], p2[2], "Punkt 1 (wärmer) liegt höher als Punkt 2")
        self.assertLess(k[1], p2[1], "K liegt links von 2 (weniger Wasser)")
        self.assertEqual(len(d["ref"]), 2)
        # K liegt auf der Sättigungslinie
        kx, kt = h["points"]["K"]
        self.assertAlmostEqual(hx_chart.x_of(kt, 1.0, h["p_hpa"]), kx, delta=0.05)

    def test_empty_without_data(self):
        d = hx_chart.diagram({"ok": False}, 300, 200)
        self.assertEqual(d["points"], [])
        self.assertEqual(hx_chart.summary_lines({"ok": False, "msg_code": "same_slot"})[0][1],
                         hx_chart.MSG_DE["same_slot"])

    def test_texts_for_every_code(self):
        codes = ("no_cooling", "x_rises", "no_k", "dehum", "dry", "ref_below_dew", "ref_above_dew", "k_below_ref",
                 "small_approach", "sh_low", "sh_high", "supply_range", "supply_humid", "near_saturation")
        args = {"dx": 1.2, "dt": 3.0, "cond": 2.5, "ref": 6.0, "td1": 12.0, "k": 4.0, "sh": 2.0, "t": 30.0,
                "lo": 18.0, "hi": 27.0, "rh": 70.0, "td": 16.0, "rh_max": 60.0, "dew_max": 15.0}
        for c in codes:
            t = hx_chart.note_text({"code": c, "args": args}, {"medium": "water"})
            self.assertNotEqual(t, c)
            self.assertNotIn("%", t.replace("%%", "").replace(" %", ""))
        h = hub_hx()
        self.assertEqual(hx_chart.worst_note(h)["level"], "warn")
        self.assertTrue(hx_chart.hero(h).startswith("Q "))
        labels = [a for a, _ in hx_chart.summary_lines(h)]
        self.assertIn("Kuehler-Taupunkt K", labels)
        self.assertLessEqual(len(labels), 16)

    def test_colours_follow_theme(self):
        self.assertEqual(hx_chart.line_colors("#000000"), hx_chart.LINE_COLORS["dark"])
        self.assertEqual(hx_chart.line_colors("#ffffff"), hx_chart.LINE_COLORS["light"])


class WidgetTest(unittest.TestCase):
    def setUp(self):
        reset_hub(cm4_hub)
        hub_hx()

    def _build(self, w, h, kind="hub_hx"):
        from screens.hx_widget import HxMixin
        card = mock.MagicMock()
        card.w, card.h, card.padding = w, h, 18
        obj = HxMixin()
        obj._parts = {}
        with fresh_labels():
            getattr(obj, "_build_" + kind)(card, {"id": "t", "type": kind})
        return obj, obj._parts["t"]

    def test_build_all_sizes(self):
        for size in TILE_SIZES:
            obj, parts = self._build(*size)
            self.assertIsNotNone(parts["last_sig"])
            self.assertIn("Q", last_text(parts["hero"]))
            obj._paint_hub_hx(parts)          # unverändert -> kein Neuzeichnen, kein Fehler

    def test_values_tile(self):
        lines = hx_chart.summary_lines(cm4_hub.section("hx"))
        for size in TILE_SIZES:
            obj, parts = self._build(*size, kind="hub_hx_values")
            self.assertEqual(parts["kind"], "hub_hx_values")
            self.assertIn("Q", last_text(parts["hero"]))
            filled = [last_text(n) for n, _ in parts["rows"] if last_text(n)]
            self.assertEqual(len(filled), min(len(parts["rows"]), len(lines)))
            obj._paint_hub_hx_values(parts)
        # 2x2: alle Kennzahlen in zwei Spalten, Hinweiszeile unten
        obj, parts = self._build(*TILE_SIZES[-1], kind="hub_hx_values")
        self.assertGreaterEqual(len(parts["rows"]), len(lines))
        self.assertIsNotNone(parts["note"])

    def test_values_offline(self):
        cm4_hub.STATE["ok"] = False
        cm4_hub.STATE["hx"] = None
        obj, parts = self._build(*TILE_SIZES[-1], kind="hub_hx_values")
        self.assertEqual(last_text(parts["hero"]), "Q --")
        self.assertTrue(last_text(parts["msg"]))

    def test_lgph_segments(self):
        from screens.lgph_widget import segments, SEGMENT_COLORS
        self.assertEqual(segments([1, 2, 3, 4, 1]), [[1, 2], [2, 3], [3, 4], [4, 1]])
        self.assertEqual(len(SEGMENT_COLORS), 4)


class RegistryTest(unittest.TestCase):
    def test_registered_everywhere(self):
        import edition
        import web_pages
        from screens import widget_catalog
        for t in ("hub_lgph", "hub_lgph_values", "hub_hx", "hub_hx_values"):
            self.assertIn(t, edition.WIDGET_TYPES)
            self.assertIn(t, web_pages.HUB_WIDGET_TYPES)
            self.assertIn(t, web_pages.DASHBOARD_WIDGET_LABELS)
            # 1x1 bis 2x2, Gerät und Web-UI gleich
            for a, b in ((web_pages.DASHBOARD_SPAN_LIMITS, widget_catalog.SPAN_LIMITS),
                         (web_pages.DASHBOARD_ROW_SPAN_LIMITS, widget_catalog.ROW_SPAN_LIMITS)):
                self.assertEqual(a[t], 2)
                self.assertEqual(b[t], 2)
            self.assertIn(t, [c[0] for c in web_pages.ADD_MENU])
        self.assertIn("hub_hx", web_pages.HUB_TILE_HINTS)
        self.assertIn("hub_hx_values", web_pages.HUB_TILE_HINTS)

    def test_no_extra_pages(self):
        import config
        cfg = config._merge_defaults({}, config.DEFAULTS)
        profs = cfg["screens"]["dashboards"]
        self.assertEqual(len(profs), 4)
        on = [w["type"] for p in profs for w in p["widgets"] if w.get("enabled")]
        self.assertNotIn("hub_hx", on)
        self.assertNotIn("hub_lgph", on)

    def test_editor_template(self):
        import config
        import web_pages
        import web_server
        cfg = config._merge_defaults({}, config.DEFAULTS)
        config._migrate_widget_fields(cfg)
        web_server.cfg_load = lambda: cfg
        web_server._cfg_ro = lambda: cfg
        html = web_pages._dashboard_page_html(cfg, "dashboard4")
        self.assertIn('id="tpl-hub_hx"', html)
        self.assertIn('id="tpl-hub_hx_values"', html)


if __name__ == "__main__":
    unittest.main()
