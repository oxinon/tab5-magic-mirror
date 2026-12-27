"""log-p-h-Diagramm der Kälteanlage (lgph.py): Stoffwerte, Kreisprozess,
Kennzahlen, Diagramm-Koordinaten und die Web-Seite."""

import json
import os
import unittest
import unittest.mock

import _helpers
_helpers.require_mode("hmi")
import lgph


def cooling(name="R410A", lp=None, hp=None, t_suction=None, t_liquid=None, **calc):
    inputs = {}
    for key, val in (("lp", lp), ("hp", hp), ("t_suction", t_suction), ("t_liquid", t_liquid)):
        if val is not None:
            inputs[key] = {"value": val, "ok": True}
    d = {"refrigerant": name, "inputs": inputs, "water_type": "chilled"}
    d.update(calc)
    return d


# Referenz aus CoolProp 8.0 (gleicher IIR-Bezug, T0/Tc am Taupunkt,
# Überhitzung 6 K, Unterkühlung 3 K, eta_is 0,7) - siehe tools/gen_refrigerants.py
REFERENCE = [
    # name,    T0,  Tc,  p0 abs, pc abs,  q0,    w,     COP,   t2
    ("R410A",   5, 45,  9.3318, 27.2613, 160.1, 43.32, 3.696, 78.0),
    ("R134a", -10, 40,  2.0060, 10.1660, 145.8, 49.85, 2.926, 66.1),
    ("R407C",   0, 45,  None,   None,    159.4, 48.10, 3.314, 76.2),
    ("R290",   -5, 50,  None,   None,    251.9, 99.70, 2.526, 74.5),
    ("R717",  -10, 35,  None,   None,   1114.1, 327.66, 3.400, 147.9),
]


class TableTest(unittest.TestCase):
    def test_all_tables_present_and_loadable(self):
        static = os.path.join(_helpers.ROOT, "static")
        for name in lgph.REFRIGERANTS:
            self.assertTrue(os.path.exists(os.path.join(static, "kmt_%s.json" % name)), name)
            ref = lgph.load(name)
            self.assertIsNotNone(ref, name)
            self.assertGreater(ref.t_crit, 50, name)
            self.assertGreaterEqual(len(ref.sh_lnp), 18, name)

    def test_name_spellings(self):
        self.assertEqual(lgph.resolve_name("r-410a"), "R410A")
        self.assertEqual(lgph.resolve_name("R 1234ze(E)"), "R1234zeE")
        self.assertEqual(lgph.resolve_name("134a"), "R134a")
        self.assertIsNone(lgph.resolve_name("R999X"))

    def test_saturation_round_trip(self):
        ref = lgph.load("R134a")
        for t in (-20, 0, 25, 50):
            self.assertAlmostEqual(ref.t_dew(ref.p_dew_at(t)), t, places=2)


class CycleTest(unittest.TestCase):
    def _run(self, name, t0, tc):
        ref = lgph.load(name)
        p0, pc = ref.p_dew_at(t0), ref.p_dew_at(tc)
        return lgph.cycle(cooling(name, lp=p0, hp=pc, superheat=6, subcooling=3),
                          {"pressure_mode": "abs", "eta_is": 0.7}), p0, pc

    def test_against_coolprop(self):
        for name, t0, tc, p0_ref, pc_ref, q0, w, cop, t2 in REFERENCE:
            res, p0, pc = self._run(name, t0, tc)
            self.assertTrue(res["ok"], (name, res["msg"]))
            v = res["values"]
            if p0_ref:
                self.assertAlmostEqual(p0, p0_ref, delta=0.01 * p0_ref, msg=name)
                self.assertAlmostEqual(pc, pc_ref, delta=0.01 * pc_ref, msg=name)
            self.assertAlmostEqual(v["q0"], q0, delta=0.005 * q0, msg=name)
            self.assertAlmostEqual(v["w"], w, delta=0.01 * w, msg=name)
            self.assertAlmostEqual(v["cop"], cop, delta=0.01 * cop, msg=name)
            self.assertAlmostEqual(v["t2"], t2, delta=1.0, msg=name)
            self.assertAlmostEqual(v["superheat"], 6, delta=0.05)
            self.assertAlmostEqual(v["subcooling"], 3, delta=0.05)

    def test_key_figures(self):
        res, _p0, _pc = self._run("R410A", 5, 45)
        v = res["values"]
        self.assertAlmostEqual(v["qc"], v["q0"] + v["w"], places=6)
        self.assertAlmostEqual(v["cop_heat"], v["cop"] + 1, places=6)
        self.assertTrue(0.3 < v["efficiency"] < 0.8)
        self.assertTrue(0.1 < v["x4"] < 0.4, "Flashgas-Anteil plausibel")
        self.assertEqual([p["n"] for p in res["points"]], [1, 2, 3, 4])
        self.assertEqual(res["points"][2]["h"], res["points"][3]["h"], "Drosselung isenthalp")

    def test_gauge_pressure_detected(self):
        ref = lgph.load("R410A")
        p0, pc = ref.p_dew_at(2.0), ref.p_dew_at(42.0)
        c = cooling("R410A", lp=p0 - lgph.P_ATM, hp=pc - lgph.P_ATM, t_evap=2.0, t_cond=42.0,
                    t_suction=8.0, t_liquid=38.0)
        res = lgph.cycle(c, {})
        self.assertEqual(res["values"]["pressure_offset"], lgph.P_ATM)
        self.assertAlmostEqual(res["values"]["t0"], 2.0, delta=0.05)
        c_abs = cooling("R410A", lp=p0, hp=pc, t_evap=2.0, t_cond=42.0, t_suction=8.0, t_liquid=38.0)
        self.assertEqual(lgph.cycle(c_abs, {})["values"]["pressure_offset"], 0.0)

    def test_measured_temperatures_win(self):
        ref = lgph.load("R410A")
        c = cooling("R410A", lp=ref.p_dew_at(0), hp=ref.p_dew_at(40), t_suction=7.5, t_liquid=36.0,
                    superheat=99, subcooling=99)
        v = lgph.cycle(c, {"pressure_mode": "abs"})["values"]
        self.assertAlmostEqual(v["superheat"], 7.5, delta=0.05)
        self.assertAlmostEqual(v["t3"], 36.0, places=3)

    def test_missing_pressures(self):
        res = lgph.cycle(cooling("R410A", t_suction=5), {})
        self.assertFalse(res["ok"])
        self.assertIn("Hochdruck", res["msg"])

    def test_pressures_from_hub_temperatures(self):
        res = lgph.cycle(cooling("R410A", t_evap=0, t_cond=40, superheat=5, subcooling=2), {})
        self.assertTrue(res["ok"])
        self.assertAlmostEqual(res["values"]["t0"], 0, delta=0.05)

    def test_missing_temperatures_assumed(self):
        ref = lgph.load("R410A")
        res = lgph.cycle(cooling("R410A", lp=ref.p_dew_at(0), hp=ref.p_dew_at(40)), {"pressure_mode": "abs"})
        self.assertTrue(res["ok"])
        self.assertIn("Sauggastemperatur", res["msg"])

    def test_unknown_and_missing_refrigerant(self):
        self.assertFalse(lgph.cycle(cooling("R999X", lp=5, hp=20), {})["ok"])
        res = lgph.cycle(cooling("", t_evap=0, t_cond=40), {})
        self.assertTrue(res["ok"])
        self.assertEqual(res["refrigerant"], lgph.DEFAULT_REFRIGERANT)
        self.assertTrue(res["assumed_refrigerant"])
        self.assertEqual(lgph.cycle(cooling("", t_evap=0, t_cond=40), {"refrigerant": "R32"})["refrigerant"], "R32")

    def test_supercritical_rejected(self):
        res = lgph.cycle(cooling("R410A", lp=8, hp=60), {"pressure_mode": "abs"})
        self.assertFalse(res["ok"])
        self.assertIn("kritisch", res["msg"])

    def test_water_flow_and_real_eer(self):
        ref = lgph.load("R410A")
        c = cooling("R410A", lp=ref.p_dew_at(5), hp=ref.p_dew_at(45), superheat=6, subcooling=3, water_dt=5.0)
        energy = {"meters": [{"name": "Verdichter", "power_w": 4000}]}
        v = lgph.cycle(c, {"pressure_mode": "abs", "water_flow_m3h": 3.0}, energy)["values"]
        q0_kw = 3.0 * 1000 / 3600 * 4.19 * 5.0
        self.assertAlmostEqual(v["Q0_kw"], q0_kw, places=6)
        self.assertAlmostEqual(v["Qc_kw"], v["mass_flow_kg_s"] * v["qc"], places=6)
        self.assertAlmostEqual(v["eer_real"], q0_kw / 4.0, places=6)
        names = [n for n, _ in lgph.summary_lines(lgph.cycle(c, {"pressure_mode": "abs", "water_flow_m3h": 3.0},
                                                                     energy))]
        self.assertIn("Q0 Kälteleistung", names)
        self.assertIn("EER gemessen", names)

    def test_eer_estimated_without_flow(self):
        ref = lgph.load("R410A")
        c = cooling("R410A", lp=ref.p_dew_at(5), hp=ref.p_dew_at(45), superheat=6, subcooling=3)
        energy = {"meters": [{"name": "Verdichter", "power_w": 5000}, {"name": "Pumpe", "power_w": 500}]}
        v = lgph.cycle(c, {"pressure_mode": "abs", "eta_motor": 0.9}, energy)["values"]
        self.assertEqual(v["eer_source"], "geschätzt")
        self.assertAlmostEqual(v["P_el_kw"], 5.5)
        self.assertAlmostEqual(v["eer"], 0.9 * v["cop"], places=6, msg="ohne Wassermessung: EER = eta_Motor x COP")
        self.assertAlmostEqual(v["Q0_kw"], 5.5 * 0.9 * v["q0"] / v["w"], places=6)
        names = [n for n, _ in lgph.summary_lines({"ok": True, "values": v})]
        self.assertIn("Q0 Kälteleistung (ca.)", names)
        self.assertIn("EER geschätzt", names)

    def test_meter_selection(self):
        energy = {"meters": [{"name": "Verdichter", "power_w": 5000}, {"name": "Pumpe", "power_w": 500},
                             {"name": "Luefter", "power_w": None}]}
        self.assertAlmostEqual(lgph.electric_power(energy), 5.5)
        self.assertAlmostEqual(lgph.electric_power(energy, "verdichter"), 5.0)
        self.assertAlmostEqual(lgph.electric_power(energy, ["Verdichter", "Pumpe"]), 5.5)
        self.assertIsNone(lgph.electric_power(energy, "Kessel"))
        self.assertIsNone(lgph.electric_power(None))


class DiagramTest(unittest.TestCase):
    def test_coordinates_inside(self):
        ref = lgph.load("R134a")
        res = lgph.cycle(cooling("R134a", lp=ref.p_dew_at(-10), hp=ref.p_dew_at(40), superheat=6, subcooling=3),
                         {"pressure_mode": "abs"})
        d = lgph.diagram(res, 700, 500, ref)
        for x, y in d["cycle"] + d["dome"]:
            self.assertTrue(-1 <= x <= 700 and -1 <= y <= 500, (x, y))
        self.assertEqual(len(d["cycle"]), 5)
        self.assertEqual(d["cycle"][0], d["cycle"][-1])
        # 2 liegt oben rechts von 1, 4 senkrecht unter 3
        (x1, y1), (x2, y2), (x3, y3), (x4, y4) = d["cycle"][:4]
        self.assertTrue(x2 > x1 and y2 < y1)
        self.assertEqual(x3, x4)
        self.assertTrue(y4 > y3)
        self.assertTrue(d["x_ticks"] and d["y_ticks"])

    def test_api_payload_is_json(self):
        ref = lgph.load("R407C")
        c = cooling("R407C", lp=ref.p_dew_at(0) - lgph.P_ATM, hp=ref.p_dew_at(45) - lgph.P_ATM, superheat=6,
                    subcooling=3)
        data = lgph.api_payload(c, {"pressure_mode": "gauge"})
        text = json.dumps(data)
        self.assertLess(len(text), 20000)
        self.assertTrue(data["ok"])
        self.assertTrue(data["isotherms"])
        self.assertEqual(data["table"], "R407C")
        self.assertGreater(data["values"]["glide"], 3, "R407C hat Temperaturgleit")


class PageTest(unittest.TestCase):
    def setUp(self):
        import config
        import web_server
        self.cfg = config._merge_defaults({}, config.DEFAULTS)
        config._migrate_widget_fields(self.cfg)
        web_server.cfg_load = lambda: self.cfg
        web_server._cfg_ro = lambda: self.cfg
        self.ws = web_server

    def test_kaelte_page(self):
        import re
        html = self.ws._kaelte_page_html(self.cfg)
        self.assertEqual([p for p in re.findall(r"__[A-Z][A-Z0-9_]+__", html)], [])
        self.assertIn('id="lgph-svg"', html)
        self.assertIn('href="/kaelte" class="settings-row active"', html)

    def test_settings_from_any_lgph_tile(self):
        self.assertEqual(len(self.cfg["screens"]["dashboards"]), 4)
        self.assertEqual(self.ws._lgph_settings(), {})
        prof = self.cfg["screens"]["dashboards"][1]
        prof["widgets"].append({"id": "lv", "type": "hub_lgph_values", "enabled": True, "refrigerant": "R290"})
        self.assertEqual(self.ws._lgph_settings().get("refrigerant"), "R290")
        self.assertEqual(self.ws._lgph_settings("lv").get("id"), "lv")

    def test_payload_without_hub(self):
        self.ws.cm4_hub = None
        data = self.ws._lgph_payload()
        self.assertFalse(data["ok"])
        self.assertTrue(data["dome"], "Glockenkurve wird trotzdem gezeichnet")
        json.dumps(data)

    def test_editor_has_lgph_template(self):
        import web_pages
        html = web_pages._dashboard_page_html(self.cfg, "dashboard1")
        self.assertIn('id="tpl-hub_lgph"', html)
        self.assertIn('id="tpl-hub_lgph_values"', html)
        self.assertIn('class="f-lgph-ref"', html)
        # Beide Vorlagen mit Kältemittel-Feldern und Startgröße 2x2
        for t in ("hub_lgph", "hub_lgph_values"):
            tpl = html.split('id="tpl-%s">' % t)[1].split("</template>")[0]
            self.assertIn('class="f-lgph-ref"', tpl)
            self.assertIn("&quot;col_span&quot;: 2", tpl.replace("\'", "'"))


class WidgetTest(unittest.TestCase):
    def setUp(self):
        import cm4_hub
        from _helpers import reset_hub, sample_with_plant
        reset_hub(cm4_hub)
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        self.cm4_hub = cm4_hub

    def _build(self, size, kind, **cfg):
        from unittest import mock
        from _helpers import fresh_labels
        from screens.lgph_widget import LgphMixin
        card = mock.MagicMock()
        card.w, card.h, card.padding = size[0], size[1], 18
        obj = LgphMixin()
        obj._parts = {}
        with fresh_labels():
            getattr(obj, "_build_" + kind)(card, dict({"id": "t", "type": kind}, **cfg))
        return obj, obj._parts["t"]

    def test_diagram_all_sizes(self):
        from _helpers import TILE_SIZES, last_text
        for size in TILE_SIZES:
            obj, parts = self._build(size, "hub_lgph")
            self.assertTrue(last_text(parts["hero"]).startswith("COP "))
            self.assertNotEqual(last_text(parts["hero"]), "COP --")
            obj._paint_lgph(parts)

    def test_values_all_sizes(self):
        from _helpers import TILE_SIZES, last_text
        for size in TILE_SIZES:
            obj, parts = self._build(size, "hub_lgph_values", water_flow_m3h=2.0)
            self.assertEqual(parts["kind"], "hub_lgph_values")
            self.assertTrue(last_text(parts["hero"]).startswith("COP "))
            self.assertIn("R410A", parts["title_text"])
            names = [last_text(n) for n, _ in parts["rows"]]
            self.assertTrue(names[0], "erste Zeile gefüllt")
            self.assertEqual(last_text(parts["msg"]), "")
            obj._paint_lgph_values(parts)
        # 2x2 hat Platz für alle Kennzahlen (inkl. Q0/Qc in kW)
        obj, parts = self._build(TILE_SIZES[-1], "hub_lgph_values", water_flow_m3h=2.0)
        shown = [last_text(n) for n, _ in parts["rows"] if last_text(n)]
        self.assertTrue(any("Q0" in s for s in shown))
        self.assertTrue(any("EER" in last_text(parts["hero2"]) for _ in [0]))

    def test_values_offline(self):
        from _helpers import TILE_SIZES, last_text
        self.cm4_hub.STATE["ok"] = False
        self.cm4_hub.STATE["cooling"] = None
        obj, parts = self._build(TILE_SIZES[0], "hub_lgph_values")
        self.assertEqual(last_text(parts["hero"]), "COP --")
        self.assertTrue(last_text(parts["msg"]))


class MigrationTest(unittest.TestCase):
    """Gerät mit den früheren festen Seiten "Kaelteanlage" und "Kuehler h,x"."""

    def _old_cfg(self, extra_on_page4=False):
        import config
        cfg = config._merge_defaults({}, config.DEFAULTS)
        profs = cfg["screens"]["dashboards"]
        off = [dict(w, enabled=False) for w in config._clone_default_dashboard_widgets("hmi")]
        lgph_w = {"id": "lgph", "type": "hub_lgph", "position": "r1-c1", "col_span": 4, "row_span": 3,
                  "enabled": True, "refrigerant": "R134a", "pressure_mode": "gauge", "eta_is": 0.65,
                  "water_flow_m3h": 3.5, "water_cp": 4.0, "energy_meters": ["Kompressor"], "eta_motor": 0.88,
                  "portrait": {"position": "r1-c1", "col_span": 2, "row_span": 5, "enabled": True}}
        hx_w = {"id": "hx", "type": "hub_hx", "position": "r1-c1", "col_span": 4, "row_span": 3, "enabled": True,
                "portrait": {"position": "r1-c1", "col_span": 2, "row_span": 5, "enabled": True}}
        page4 = {"id": "dashboard4", "name": "Kaelteanlage", "grid": {"cols": 4, "rows": 3},
                 "portrait_rows": 5, "portrait_layout": True, "widgets": [lgph_w] + json.loads(json.dumps(off))}
        if extra_on_page4:
            page4["widgets"][1]["enabled"] = True
        page5 = {"id": "dashboard5", "name": "Kuehler h,x", "grid": {"cols": 4, "rows": 3},
                 "portrait_rows": 5, "portrait_layout": True, "widgets": [hx_w] + json.loads(json.dumps(off))}
        profs[3:] = [page4, page5]
        cfg["screens"]["active_dashboard_id"] = "dashboard5"
        return cfg

    def test_pages_become_tiles(self):
        import config
        cfg = self._old_cfg()
        config._migrate_plant_pages(cfg)
        profs = cfg["screens"]["dashboards"]
        self.assertEqual([p["id"] for p in profs], ["dashboard1", "dashboard2", "dashboard3", "dashboard4"])
        self.assertEqual(cfg["screens"]["active_dashboard_id"], "dashboard1")
        p4 = profs[3]
        self.assertEqual(p4["name"], "Dashboard 4")
        self.assertNotIn("portrait_layout", p4)
        on = {w["type"]: w for w in p4["widgets"] if w.get("enabled")}
        self.assertEqual(sorted(on), ["hub_hx", "hub_hx_values", "hub_lgph", "hub_lgph_values"])
        self.assertEqual((on["hub_lgph"]["position"], on["hub_lgph"]["col_span"], on["hub_lgph"]["row_span"]),
                         ("r1-c1", 2, 2))
        self.assertEqual(on["hub_hx"]["position"], "r1-c3")
        self.assertEqual(on["hub_lgph_values"]["refrigerant"], "R134a")
        self.assertEqual(on["hub_lgph_values"]["water_flow_m3h"], 3.5)
        self.assertEqual(on["hub_lgph_values"]["energy_meters"], ["Kompressor"])
        self.assertFalse(any("portrait" in w for w in p4["widgets"]))
        # zweiter Durchlauf ändert nichts
        before = json.dumps(cfg, sort_keys=True)
        config._migrate_plant_pages(cfg)
        self.assertEqual(json.dumps(cfg, sort_keys=True), before)

    def test_full_load_path(self):
        import config
        cfg = self._old_cfg()
        with unittest.mock.patch.object(config, "_load_raw", lambda: json.loads(json.dumps(cfg))), \
                unittest.mock.patch.object(config, "_dirty_cfg", None):
            loaded = config.load()
        self.assertEqual(len(loaded["screens"]["dashboards"]), 4)

    def test_rebuilt_page_only_renamed(self):
        import config
        cfg = self._old_cfg(extra_on_page4=True)
        config._migrate_plant_pages(cfg)
        p4 = cfg["screens"]["dashboards"][3]
        self.assertEqual(p4["name"], "Kaelteanlage")      # selbst umgebaut: bleibt
        self.assertEqual(len(cfg["screens"]["dashboards"]), 4)
        types_on = [w["type"] for w in p4["widgets"] if w.get("enabled")]
        self.assertNotIn("hub_lgph_values", types_on)

    def test_user_profiles_untouched(self):
        import config
        cfg = config._merge_defaults({}, config.DEFAULTS)
        cfg["screens"]["dashboards"][3]["name"] = "Werkstatt"
        before = json.dumps(cfg, sort_keys=True)
        config._migrate_plant_pages(cfg)
        self.assertEqual(json.dumps(cfg, sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()
