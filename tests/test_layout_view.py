"""Quer-/Hochformat: automatisches Hochkant-Layout, Speichern, Raster, Drehung."""

import copy
import unittest

import _helpers  # noqa: F401
_helpers.require_mode("hmi")
import config
import layout_view as lv
from widgets import screen
from widgets.grid_layout import GridLayout


def default_profile():
    cfg = config._merge_defaults({}, config.DEFAULTS)
    config._migrate_widget_fields(cfg)
    return cfg, cfg["screens"]["dashboards"][0]


class AutoLayoutTest(unittest.TestCase):
    def test_2x4_takes_first_eight_in_reading_order(self):
        _cfg, p = default_profile()
        view = lv.effective_profile(p, lv.PORTRAIT)
        self.assertEqual(view["grid"], {"cols": 2, "rows": 4})
        on = sorted((w["position"], w["id"]) for w in view["widgets"] if w.get("enabled"))
        self.assertEqual(len(on), 8)
        self.assertEqual(on[0], ("r1-c1", "clock"))
        self.assertEqual(on[1], ("r1-c2", "weather"))       # r1-c2 im Querformat

    def test_2x5_takes_ten(self):
        _cfg, p = default_profile()
        p["portrait_rows"] = 5
        view = lv.effective_profile(p, lv.PORTRAIT)
        cells = sum(w.get("col_span", 1) * w.get("row_span", 1) for w in view["widgets"] if w.get("enabled"))
        self.assertEqual(cells, 10, "alle 10 Felder belegt")

    def test_wide_tile_is_clamped_to_two_columns(self):
        p = {"widgets": [{"id": "news", "type": "news", "position": "r1-c1", "col_span": 4, "enabled": True}]}
        auto = lv.auto_portrait_layout(p, rows=4)
        self.assertEqual(auto["news"], {"position": "r1-c1", "col_span": 2, "row_span": 1, "enabled": True})

    def test_no_overlaps(self):
        _cfg, p = default_profile()
        for w in p["widgets"]:
            if w["type"] == "climate":
                w.update({"col_span": 2, "row_span": 2})
        cells = set()
        for wid, pos in lv.auto_portrait_layout(p, rows=5).items():
            if not pos["enabled"]:
                continue
            r, c = (int(x[1:]) for x in pos["position"].split("-"))
            for rr in range(r, r + pos["row_span"]):
                for cc in range(c, c + pos["col_span"]):
                    self.assertNotIn((rr, cc), cells, wid)
                    self.assertLessEqual(cc, 2)
                    self.assertLessEqual(rr, 5)
                    cells.add((rr, cc))

    def test_landscape_unchanged(self):
        _cfg, p = default_profile()
        self.assertIs(lv.effective_profile(p, lv.LANDSCAPE), p)


class StoreTest(unittest.TestCase):
    def test_portrait_save_keeps_landscape(self):
        _cfg, p = default_profile()
        before = {w["id"]: (w.get("position"), w.get("enabled")) for w in p["widgets"]}
        view = lv.effective_profile(p, lv.PORTRAIT)
        edited = copy.deepcopy(view["widgets"])
        for w in edited:
            if w["id"] == "weather":
                w["position"] = "r4-c2"
            if w["id"] == "equalizer":        # im Querformat aus, hochkant an
                w.update({"enabled": True, "position": "r3-c1"})
        edited.append({"id": "chart_new", "type": "line_chart", "position": "r2-c1", "enabled": True})
        p["widgets"] = lv.store_portrait_layout(p, edited, p["widgets"])
        self.assertTrue(p["portrait_layout"])
        by_id = {w["id"]: w for w in p["widgets"]}
        for wid, (pos, en) in before.items():
            self.assertEqual((by_id[wid].get("position"), by_id[wid].get("enabled")), (pos, en), wid)
        self.assertEqual(by_id["weather"]["portrait"]["position"], "r4-c2")
        self.assertTrue(by_id["equalizer"]["portrait"]["enabled"])
        self.assertFalse(by_id["chart_new"]["enabled"], "neue Kachel im Querformat zunächst aus")
        view2 = lv.effective_profile(p, lv.PORTRAIT)
        on = {w["id"]: w["position"] for w in view2["widgets"] if w.get("enabled")}
        self.assertEqual(on["weather"], "r4-c2")
        self.assertEqual(on["chart_new"], "r2-c1")

    def test_widget_without_portrait_entry_is_off(self):
        p = {"portrait_layout": True, "widgets": [{"id": "a", "type": "clock", "position": "r1-c1", "enabled": True}]}
        self.assertFalse(lv.effective_profile(p, lv.PORTRAIT)["widgets"][0]["enabled"])


class DeviceGeometryTest(unittest.TestCase):
    def tearDown(self):
        screen.set_size(1280, 720)

    def test_rotation_values(self):
        self.assertEqual(lv.rotation({}), 3)
        self.assertEqual(lv.rotation({"display": {"orientation": "portrait"}}), 0)
        self.assertEqual(lv.rotation({"display": {"orientation": "portrait", "flip": True}}), 2)

    def test_portrait_cells(self):
        screen.set_size(720, 1280)
        g = GridLayout(cols=2, rows=4)
        x, y, w, h = g.cell(0, 0, 1, 1)
        self.assertGreater(w, 330)
        self.assertGreater(h, 280)
        x, y, w, h = g.cell(3, 1, 1, 1)
        self.assertLessEqual(x + w, 720)
        self.assertLessEqual(y + h, 1280)

    def test_landscape_cells_unchanged(self):
        g = GridLayout(cols=4, rows=3)
        _x, _y, w, h = g.cell(0, 0, 1, 1)
        self.assertLess(w, 330)


if __name__ == "__main__":
    unittest.main()
