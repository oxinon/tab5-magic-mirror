"""
Kacheln "h,x-Diagramm" (Typ hub_hx) und "Kühler Leistungsdaten" (Typ
hub_hx_values): Kühlermessung im h,x-Diagramm (Mollier) bzw. deren
Kennzahlen - im Stil der log-p-h-Kacheln (screens/lgph_widget.py), jede
1x1 bis 2x2 groß.

Gerechnet wird im CM4 SensorHub (Block "hx" in /api/data: Luft vor/nach dem
Kühler aus zwei Sensor-Slots, Kühlmedium aus dem Kältekreis); hier wird nur
gezeichnet: Sättigungslinie, Linien gleicher Feuchte, Isothermen, der Prozess
1 -> 2, die Verlängerung bis zum Kühler-Taupunkt K, die Temperatur des
Kühlmediums und die Kennzahlen. Linienfarben wie im dc-monitor
(hx_chart.LINE_COLORS). Neu gezeichnet nach jeder Hub-Abfrage
(refresh_hub_widgets) - kein eigener Timer, kein eigener Abruf.
"""

try:
    import lvgl as lv
    _HAS_LVGL = True
except ImportError:
    _HAS_LVGL = False

import hx_chart
from theme import COLORS
from widgets.card import HEADER_HEIGHT, HEADER_GAP
from widgets import lv_const
from ascii_text import to_ascii
from screens.lgph_widget import (_hex, _label, _make_line, _plain_obj, _set_line_points,
                                 card_body, build_diagram_area, build_values_panel, fill_rows)

AX_LEFT = 40
AX_BOTTOM = 26
AX_TOP = 8
AX_RIGHT = 10
POINT_D = 14
K_D = 12
TITLE = "Kuehler h,x-Diagramm"
VALUES_TITLE = "Kuehler Leistung"


def _dot(parent, d, color, border):
    m = lv.obj(parent)
    m.set_size(d, d)
    m.set_style_radius(lv_const.RADIUS_CIRCLE, 0)
    m.set_style_bg_color(_hex(color), 0)
    m.set_style_border_width(2, 0)
    m.set_style_border_color(_hex(border), 0)
    m.remove_flag(lv.obj.FLAG.SCROLLABLE)
    m.add_flag(lv.obj.FLAG.HIDDEN)
    return m


def _dash(ln):
    try:
        ln.set_style_line_dash_width(8, 0)
        ln.set_style_line_dash_gap(5, 0)
    except Exception:
        pass


class HxMixin:
    """Wird von DashboardScreen geerbt (siehe screens/dashboard.py)."""

    def _build_hub_hx(self, card, cfg):
        title = card.add_title(cfg.get("title") or TITLE, font=lv.font_montserrat_24, color=COLORS["accent"])
        body_w, body_h = card_body(card)
        box = _plain_obj(card.content_parent(), body_w, body_h)
        col = hx_chart.line_colors(COLORS["bg"])
        ticks, plot, plot_w, plot_h, msg, hero = build_diagram_area(box, body_w, body_h)
        grid = _plain_obj(plot, plot_w, plot_h)     # Hintergrund-Linien (nur bei neuem Ausschnitt neu)
        grid.set_pos(0, 0)

        ref = _make_line(plot, col["s4"], 2)
        _dash(ref)
        ref_lab = _label(plot, "", lv.font_montserrat_16, col["s4"])
        dew = _make_line(plot, COLORS["fg_dim"], 1)
        _dash(dew)
        ext = _make_line(plot, col["s1"], 2)
        _dash(ext)
        proc = _make_line(plot, col["s1"], 4)
        for ln in (ref, dew, ext, proc):
            ln.add_flag(lv.obj.FLAG.HIDDEN)
        markers = {}
        for n, c, d in (("K", COLORS["bg"], K_D), ("1", col["s2"], POINT_D), ("2", col["s1"], POINT_D)):
            m = _dot(plot, d, c, col["s1"] if n == "K" else COLORS["bg"])
            lb = _label(plot, "", lv.font_montserrat_16, col["s1"] if n == "K" else COLORS["fg"])
            lb.add_flag(lv.obj.FLAG.HIDDEN)
            markers[n] = (m, lb)

        self._parts[cfg["id"]] = {
            "kind": "hub_hx", "cfg": cfg, "title": title, "plot_w": plot_w, "plot_h": plot_h,
            "ticks": ticks, "grid": grid, "ref": ref, "ref_lab": ref_lab, "dew": dew, "ext": ext,
            "proc": proc, "markers": markers, "msg": msg, "hero": hero,
            "col": col, "keep": [], "grid_keep": [], "grid_sig": None, "last_sig": None,
        }
        self._paint_hub_hx(self._parts[cfg["id"]])

    def _build_hub_hx_values(self, card, cfg):
        card.add_title(cfg.get("title") or VALUES_TITLE, font=lv.font_montserrat_24, color=COLORS["accent"])
        body_w, body_h = card_body(card)
        box = _plain_obj(card.content_parent(), body_w, body_h)
        col = hx_chart.line_colors(COLORS["bg"])
        parts = build_values_panel(box, body_w, body_h, "Q --", col["s1"], with_note=True)
        parts.update({"kind": "hub_hx_values", "cfg": cfg, "last_sig": None})
        self._parts[cfg["id"]] = parts
        self._paint_hub_hx_values(parts)

    def _hx_data(self):
        import cm4_hub
        return cm4_hub.section("hx")

    def _paint_hx_grid(self, parts, hx):
        rng = (hx or {}).get("range") or {}
        p = (hx or {}).get("p_hpa")
        sig = (tuple(sorted(rng.items())), int(p or 0))
        if sig == parts["grid_sig"]:
            return
        parts["grid_sig"] = sig
        col = parts["col"]
        g = hx_chart.grid(rng, parts["plot_w"], parts["plot_h"], p)
        grid, ticks = parts["grid"], parts["ticks"]
        grid.clean()
        ticks.clean()
        keep = []
        for t, pts in g["iso"]:
            ln = _make_line(grid, COLORS["fg_faint"], 2 if t % 10 == 0 else 1)
            ln.set_style_line_opa(150 if t % 10 == 0 else 90, 0)
            _set_line_points(ln, pts, keep)
        for pc, pts in g["phi"]:
            ln = _make_line(grid, col["critical"], 1)
            ln.set_style_line_opa(120, 0)
            _set_line_points(ln, pts, keep)
            x, y = pts[-1]
            _label(grid, "%d%%" % pc, lv.font_montserrat_16, col["critical"],
                   x=max(0, min(parts["plot_w"] - 40, x - 40)), y=max(0, y + 2))
        if len(g["sat"]) >= 2:
            ln = _make_line(grid, col["critical"], 3)
            _set_line_points(ln, g["sat"], keep)
        parts["grid_keep"] = keep
        for x, text in g["x_ticks"]:
            _label(ticks, text, lv.font_montserrat_16, COLORS["fg_faint"],
                   x=AX_LEFT + x - 8, y=AX_TOP + parts["plot_h"] + 4)
        for y, text in g["y_ticks"]:
            _label(ticks, text, lv.font_montserrat_16, COLORS["fg_faint"],
                   x=0, y=AX_TOP + y - 9, width=AX_LEFT - 6, align_right=True)
        _label(ticks, "t C", lv.font_montserrat_16, COLORS["fg_faint"], x=AX_LEFT + 4, y=0)
        _label(ticks, "x g/kg", lv.font_montserrat_16, COLORS["fg_faint"],
               x=AX_LEFT + parts["plot_w"] - 64, y=AX_TOP + parts["plot_h"] - 22)

    def _paint_hub_hx(self, parts):
        hx = self._hx_data()
        if hx.get("_offline"):
            hx = dict(hx, ok=False)
        self._paint_hx_grid(parts, hx)
        v = hx.get("values") or {}
        sig = (hx.get("ok"), tuple(sorted(v.items())), hx.get("msg_code"), hx.get("msg"),
               tuple((n.get("code"), n.get("level")) for n in hx.get("notes") or []), parts["grid_sig"])
        if sig == parts["last_sig"]:
            return
        parts["last_sig"] = sig
        HID = lv.obj.FLAG.HIDDEN
        d = hx_chart.diagram(hx, parts["plot_w"], parts["plot_h"])
        keep = []
        for key, pts in (("proc", d["process"]), ("ext", d["ext"]), ("ref", d["ref"]), ("dew", d["dew"])):
            ln = parts[key]
            if len(pts) >= 2:
                _set_line_points(ln, pts, keep)
                ln.remove_flag(HID)
            else:
                ln.add_flag(HID)
        parts["keep"] = keep
        if d["ref_label"]:
            x, y = d["ref_label"]
            parts["ref_lab"].set_text(to_ascii("%s %s C" % (hx_chart.medium_name(hx, short=True),
                                                         hx_chart.f(v.get("ref_t")))))
            parts["ref_lab"].set_pos(int(x) + 6, min(parts["plot_h"] - 20, int(y) + 2))
            parts["ref_lab"].remove_flag(HID)
        else:
            parts["ref_lab"].add_flag(HID)
        shown = set()
        for n, x, y in d["points"]:
            m, lb = parts["markers"][n]
            dd = K_D if n == "K" else POINT_D
            m.set_pos(x - dd // 2, y - dd // 2)
            m.remove_flag(HID)
            if n == "K":
                lb.set_text(to_ascii("K %s C" % hx_chart.f(v.get("k_t"))))
                lb.set_pos(max(0, x - 78), y - 8)
            else:
                lb.set_text(n)
                lb.set_pos(x + 10, y - (24 if n == "1" else -6))
            lb.remove_flag(HID)
            shown.add(n)
        for n, (m, lb) in parts["markers"].items():
            if n not in shown:
                m.add_flag(HID)
                lb.add_flag(HID)

        msg = hx_chart.message(hx)
        parts["msg"].set_text(to_ascii(msg))

        k = v.get("k_t")
        parts["hero"].set_text(to_ascii(hx_chart.hero(hx) + (("  K %s C" % hx_chart.f(k)) if k is not None else "")))

    def _paint_hub_hx_values(self, parts):
        hx = self._hx_data()
        if hx.get("_offline"):
            hx = dict(hx, ok=False)
        ok = bool(hx.get("ok"))
        v = hx.get("values") or {}
        note = hx_chart.worst_note(hx) if ok else None
        sig = (ok, tuple(sorted(v.items())), hx.get("msg_code"), hx.get("msg"), hx.get("label_in"),
               hx.get("label_out"), tuple((n.get("code"), n.get("level")) for n in hx.get("notes") or []))
        if sig == parts["last_sig"]:
            return
        parts["last_sig"] = sig
        parts["hero"].set_text(to_ascii(hx_chart.hero(hx)))
        k = v.get("k_t")
        if not ok:
            hero2 = ""
        elif k is not None:
            hero2 = ("K %s C\nBF %s" % (hx_chart.f(k), hx_chart.f(v.get("bypass"), 2)) if parts["big"]
                     else "K %s C" % hx_chart.f(k))
        else:
            hero2 = "trocken" if (v.get("dx") or 0) <= 0.1 else ""
        parts["hero2"].set_text(to_ascii(hero2))
        parts["msg"].set_text(to_ascii("" if ok else (hx_chart.message(hx) or "keine Daten")))
        if parts["note"] is not None:
            parts["note"].set_text(to_ascii(hx_chart.note_text(note, hx)) if note else "")
            parts["note"].set_style_text_color(
                _hex(COLORS[hx_chart.LEVEL_COLOR.get((note or {}).get("level"), "fg_dim")]), 0)
        fill_rows(parts["rows"], hx_chart.summary_lines(hx) if ok else [])
