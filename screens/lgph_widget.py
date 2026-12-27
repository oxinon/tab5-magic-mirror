"""
Kachel "Kälteanlage log p-h" (Typ hub_lgph): zeichnet den aktuellen
Kältekreislauf aus den Messwerten des CM4 SensorHubs ins log-p-h-Diagramm
des Kältemittels und zeigt die Kennzahlen (COP, q0, w, qc, Carnot,
Druckverhältnis, Flashgas, Heißgastemperatur, Q0/Qc in kW ...).

Zwei Kacheln, jede 1x1 bis 2x2 groß und frei auf jedes Dashboard setzbar:
  hub_lgph         das Diagramm (wie die Diagramm-Kacheln: Titel, Grafik,
                   darunter eine Zeile mit COP/EER)
  hub_lgph_values  die Leistungsdaten (COP groß, EER, Kennzahlen-Liste)
Beide rechnen mit ihren eigenen Einstellungen (Kältemittel, Wirkungsgrad,
Wasser-Volumenstrom ...); der Editor übernimmt sie beim Hinzufügen von einer
vorhandenen log-p-h-Kachel.

Die Rechnung steht in lgph.py (ohne LVGL, testbar); hier nur das Zeichnen
mit einfachen LVGL-Objekten: lv.line für Glockenkurve und Kreisprozess,
kleine Kreise für die Punkte 1-4, Labels für Achsen und Werte. Neu
gezeichnet nach jeder Hub-Abfrage (refresh_hub_widgets) - kein eigener Timer.
"""

try:
    import lvgl as lv
    _HAS_LVGL = True
except ImportError:
    _HAS_LVGL = False

import lgph
import hx_chart
from theme import COLORS
from widgets.card import HEADER_HEIGHT, HEADER_GAP
from widgets import lv_const
from ascii_text import to_ascii

# Platz für die Achsenbeschriftung um die Zeichenfläche
AX_LEFT = 46
AX_BOTTOM = 26
AX_TOP = 8
AX_RIGHT = 10
POINT_D = 14               # Durchmesser der Punkt-Markierungen
MAX_ROWS = 16              # höchstens so viele Kennzahlen (siehe lgph.summary_lines)
HERO_LINE_H = 30           # Zeile mit COP/EER bzw. Q unter dem Diagramm
TITLE = "Kaelteanlage log p-h"
VALUES_TITLE = "Kaelteanlage Leistung"


def _font(size):
    """Schrift in der gewünschten Größe, sonst die nächste vorhandene."""
    for n in (size, 16 if size < 24 else 24):
        f = getattr(lv, "font_montserrat_%d" % n, None)
        if f is not None:
            return f
    return lv.font_montserrat_16


def _hex(color_hex):
    return lv.color_hex(int(color_hex.lstrip("#"), 16))


def _plain_obj(parent, w, h):
    o = lv.obj(parent)
    o.set_size(w, h)
    o.set_style_bg_opa(0, 0)
    o.set_style_border_width(0, 0)
    o.set_style_pad_all(0, 0)
    o.set_style_radius(0, 0)
    o.remove_flag(lv.obj.FLAG.SCROLLABLE)
    o.remove_flag(lv.obj.FLAG.CLICKABLE)
    return o


def _label(parent, text, font, color, x=None, y=None, width=None, align_right=False):
    lb = lv.label(parent)
    lb.set_text(to_ascii(text))
    lb.set_style_text_font(font, 0)
    lb.set_style_text_color(_hex(color), 0)
    if width is not None:
        lb.set_width(width)
        if align_right:
            lb.set_style_text_align(lv.TEXT_ALIGN.RIGHT, 0)
    if x is not None:
        lb.set_pos(int(x), int(y))
    return lb


def _make_line(parent, color, width):
    ln = lv.line(parent)
    ln.set_style_line_width(width, 0)
    ln.set_style_line_color(_hex(color), 0)
    ln.set_style_line_rounded(True, 0)
    ln.set_pos(0, 0)
    return ln


def _set_line_points(ln, pts, keep):
    """Punkte setzen. Die Punktliste muss erhalten bleiben (LVGL hält nur
    einen Zeiger darauf) - deshalb in keep abgelegt."""
    arr = [{"x": int(x), "y": int(y)} for x, y in pts]
    try:
        ln.set_points(arr, len(arr))
    except Exception:
        # ältere/andere Bindings: Struktur-Objekte statt dicts
        typ = getattr(lv, "point_precise_t", None) or getattr(lv, "point_t")
        arr2 = []
        for x, y in pts:
            p = typ()
            p.x = int(x)
            p.y = int(y)
            arr2.append(p)
        ln.set_points(arr2, len(arr2))
        arr = arr2
    keep.append(arr)


# Farbe je Abschnitt (Schlüssel aus hx_chart.LINE_COLORS)
SEGMENT_COLORS = ("s2", "critical", "s4", "s1")


def segments(cycle):
    """Geschlossener Kreisprozess [1, 2, 3, 4, 1] -> vier Abschnitte
    [[1, 2], [2, 3], [3, 4], [4, 1]] (für die Farben je Zustandsänderung)."""
    return [cycle[i:i + 2] for i in range(min(4, len(cycle) - 1))]


def card_body(card):
    """Innenmaße einer Kachel unter der Titelzeile."""
    return (max(card.w - 2 * card.padding, 40),
            max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 40))


def build_diagram_area(box, body_w, body_h):
    """Zeichenfläche mit Achsenrand, darunter eine Zeile für den Hauptwert
    (wie bei den Linien-/Balkendiagrammen). -> (ticks, plot, plot_w, plot_h,
    msg, hero)"""
    diag_h = max(body_h - HERO_LINE_H, 30)
    plot_w = max(body_w - AX_LEFT - AX_RIGHT, 20)
    plot_h = max(diag_h - AX_TOP - AX_BOTTOM, 20)
    diag = _plain_obj(box, body_w, diag_h)
    diag.set_pos(0, 0)
    ticks = _plain_obj(diag, body_w, diag_h)
    ticks.set_pos(0, 0)
    plot = _plain_obj(diag, plot_w, plot_h)
    plot.set_pos(AX_LEFT, AX_TOP)
    plot.set_style_border_width(1, 0)
    plot.set_style_border_color(_hex(COLORS["fg_faint"]), 0)
    plot.set_style_border_opa(160, 0)
    # Statusmeldung oben in der Zeichenfläche, Hauptwert in der Zeile darunter
    msg = _label(diag, "", lv.font_montserrat_16, COLORS["amber"], x=AX_LEFT + 6, y=AX_TOP + 4,
                 width=max(plot_w - 12, 40))
    hero = _label(box, "", _font(22), COLORS["accent"], x=0, y=body_h - HERO_LINE_H + 4,
                  width=body_w - 4, align_right=True)
    return ticks, plot, plot_w, plot_h, msg, hero


# Schrift der Kennzahlen-Zeilen: Zeilenhöhe und nötige Spaltenbreite für die
# längsten Zeilen (z.B. "Q0 Kaelteleistung (ca.)  12.3 kW"), gemessen an
# Montserrat. Gewählt wird die größte Schrift, die in die Spalte passt.
ROW_FONTS = ((22, 30, 352), (18, 24, 290), (16, 22, 258))   # (Größe, Zeilenhöhe, Spaltenbreite)
BIG_HERO_MIN_W = 470       # ab hier passt die große Zahl (48) samt Zweitwert daneben
BIG_HERO_MIN_H = 200


def is_big(w, h):
    return w >= BIG_HERO_MIN_W and h >= BIG_HERO_MIN_H


def row_layout(w, avail, n_rows=MAX_ROWS):
    """(Spalten, Zeilenhöhe, Schriftgröße, Zeilen je Spalte) für die
    Kennzahlen: zwei Spalten ab ca. 2 Kacheln Breite; größte Schrift, die in
    die Spaltenbreite passt UND alle n_rows Zeilen unterbringt - sonst die
    kleinste, die passt (dann eben weniger Zeilen)."""
    cols = 2 if w >= 520 else 1
    col_w = w // cols - (16 if cols == 2 else 4)
    fits = [f for f in ROW_FONTS if f[2] <= col_w] or [ROW_FONTS[-1]]
    size, row_h = fits[-1][0], fits[-1][1]
    for f_size, f_row_h, _ in fits:
        per = avail // f_row_h
        if (min(per, (n_rows + 1) // 2) if cols == 2 else per) * cols >= n_rows:
            size, row_h = f_size, f_row_h
            break
    per_col = max(1, avail // row_h)
    if cols == 2:
        per_col = min(per_col, (n_rows + 1) // 2)
    return cols, row_h, size, per_col


def build_values_panel(box, w, h, hero_text, hero2_color, with_note=False):
    """Leistungsdaten-Kachel: großer Hauptwert oben links, Zweitwert rechts
    daneben, darunter die Kennzahlen in einer (schmal) oder zwei Spalten
    (ab 2 Kacheln Breite). with_note: unten eine Zeile für den wichtigsten
    Hinweis (ab ca. 2 Kacheln Höhe). -> dict mit hero, hero2, msg, note, rows"""
    big = is_big(w, h)
    hero_h = 60 if big else 36
    hero = _label(box, hero_text, lv.font_montserrat_48 if big else _font(28), COLORS["accent"], x=0, y=0)
    hero2 = _label(box, "", _font(22) if big else _font(18), hero2_color, x=0, y=2 if big else 6,
                   width=w - 4, align_right=True)
    note = None
    note_h = 0
    if with_note and h >= 260:
        note_h = 52
        note = _label(box, "", _font(18), COLORS["fg_dim"], x=0, y=h - note_h + 4, width=w - 4)
    # Meldung (offline, fehlende Werte ...) statt der Zeilen
    msg = _label(box, "", _font(18), COLORS["amber"], x=0, y=hero_h, width=w - 4)
    cols, row_h, size, per_col = row_layout(w, max(h - hero_h - note_h, 20))
    font = _font(size)
    col_w = w // cols
    gap = 16 if cols == 2 else 4
    rows = []
    for i in range(min(per_col * cols, MAX_ROWS)):
        cx = (i // per_col) * col_w
        cy = hero_h + (i % per_col) * row_h
        name = _label(box, "", font, COLORS["fg_dim"], x=cx, y=cy)
        val = _label(box, "", font, COLORS["fg"], x=cx, y=cy, width=col_w - gap, align_right=True)
        rows.append((name, val))
    return {"hero": hero, "hero2": hero2, "msg": msg, "note": note, "rows": rows, "big": big}


def fill_rows(rows, lines):
    for i, (name, val) in enumerate(rows):
        if i < len(lines):
            name.set_text(to_ascii(lines[i][0]))
            val.set_text(to_ascii(lines[i][1]))
        else:
            name.set_text("")
            val.set_text("")


class LgphMixin:
    """Wird von DashboardScreen geerbt (siehe screens/dashboard.py)."""

    def _build_hub_lgph(self, card, cfg):
        title = card.add_title(cfg.get("title") or TITLE, font=lv.font_montserrat_24, color=COLORS["accent"])
        body_w, body_h = card_body(card)
        box = _plain_obj(card.content_parent(), body_w, body_h)
        ticks, plot, plot_w, plot_h, msg, hero = build_diagram_area(box, body_w, body_h)

        dome = _make_line(plot, COLORS["fg_dim"], 2)
        # Kreisprozess in vier Abschnitten, Farben wie im dc-monitor:
        # 1->2 Verdichtung orange, 2->3 Verflüssigung rot, 3->4 Drosselung lila, 4->1 Verdampfung blau
        col = hx_chart.line_colors(COLORS["bg"])
        cycle = [_make_line(plot, col[c], 4) for c in SEGMENT_COLORS]
        markers = []
        for n in (1, 2, 3, 4):
            m = lv.obj(plot)
            m.set_size(POINT_D, POINT_D)
            m.set_style_radius(lv_const.RADIUS_CIRCLE, 0)
            m.set_style_bg_color(_hex(COLORS["bg"]), 0)
            m.set_style_border_width(2, 0)
            m.set_style_border_color(_hex(COLORS["fg"]), 0)
            m.remove_flag(lv.obj.FLAG.SCROLLABLE)
            m.add_flag(lv.obj.FLAG.HIDDEN)
            lb = _label(plot, str(n), lv.font_montserrat_16, COLORS["fg"])
            lb.add_flag(lv.obj.FLAG.HIDDEN)
            markers.append((m, lb))
        iso_hp = _label(plot, "", lv.font_montserrat_16, COLORS["fg_dim"])
        iso_lp = _label(plot, "", lv.font_montserrat_16, COLORS["fg_dim"])

        self._parts[cfg["id"]] = {
            "kind": "hub_lgph", "cfg": cfg, "title": title, "title_text": None,
            "plot_w": plot_w, "plot_h": plot_h, "ticks": ticks, "plot": plot,
            "dome": dome, "cycle": cycle, "markers": markers, "iso": (iso_hp, iso_lp),
            "msg": msg, "hero": hero, "keep": [], "dome_sig": None,
        }
        self._paint_lgph(self._parts[cfg["id"]])

    def _build_hub_lgph_values(self, card, cfg):
        title = card.add_title(cfg.get("title") or VALUES_TITLE, font=lv.font_montserrat_24, color=COLORS["accent"])
        body_w, body_h = card_body(card)
        box = _plain_obj(card.content_parent(), body_w, body_h)
        parts = build_values_panel(box, body_w, body_h, "COP --", COLORS["up"])
        parts.update({"kind": "hub_lgph_values", "cfg": cfg, "title": title, "title_text": None,
                      "last_sig": None})
        self._parts[cfg["id"]] = parts
        self._paint_lgph_values(parts)

    def _lgph_result(self, cfg):
        import cm4_hub
        cooling = cm4_hub.section("cooling")
        if cooling.get("_offline"):
            return {"ok": False, "msg": cooling.get("msg") or "SensorHub offline",
                    "refrigerant": lgph.resolve_name(cfg.get("refrigerant")) or lgph.DEFAULT_REFRIGERANT,
                    "points": [], "values": {}}
        energy = cm4_hub.section("energy")
        return lgph.cycle(cooling, cfg, None if energy.get("_offline") else energy)

    def _lgph_title(self, parts, default, ref_name):
        """Titel mit Kältemittel (nur bei Änderung neu setzen)."""
        text = to_ascii((parts["cfg"].get("title") or default) + "  " + ref_name).upper()
        if text != parts["title_text"]:
            parts["title_text"] = text
            parts["title"].set_text(text)

    def _paint_lgph(self, parts):
        cfg = parts["cfg"]
        result = self._lgph_result(cfg)
        ref = lgph.load(result.get("refrigerant")) or lgph.load(lgph.DEFAULT_REFRIGERANT)
        if ref is None:
            parts["msg"].set_text("Kaeltemittel-Tabelle fehlt (static/kmt_*.json)")
            return
        self._lgph_title(parts, TITLE, ref.name)

        d = lgph.diagram(result, parts["plot_w"], parts["plot_h"], ref)
        keep = []
        # Achsen nur neu beschriften, wenn sich der Ausschnitt geändert hat
        sig = (ref.name, tuple(int(v) for v in d["range"][:2]), tuple(round(v, 1) for v in d["range"][2:]))
        if sig != parts["dome_sig"]:
            parts["dome_sig"] = sig
            ticks = parts["ticks"]
            ticks.clean()
            for x, text in d["x_ticks"]:
                _label(ticks, text, lv.font_montserrat_16, COLORS["fg_faint"],
                       x=AX_LEFT + x - 12, y=AX_TOP + parts["plot_h"] + 4)
            for y, text in d["y_ticks"]:
                _label(ticks, text, lv.font_montserrat_16, COLORS["fg_faint"],
                       x=0, y=AX_TOP + y - 9, width=AX_LEFT - 6, align_right=True)
            _label(ticks, "p bar(a)", lv.font_montserrat_16, COLORS["fg_faint"], x=AX_LEFT + 4, y=0)
            _label(ticks, "h kJ/kg", lv.font_montserrat_16, COLORS["fg_faint"],
                   x=AX_LEFT + parts["plot_w"] - 70, y=AX_TOP + parts["plot_h"] - 22)
            parts["dome_keep"] = []
            _set_line_points(parts["dome"], d["dome"], parts["dome_keep"])

        if d["cycle"]:
            for ln, seg in zip(parts["cycle"], segments(d["cycle"])):
                ln.remove_flag(lv.obj.FLAG.HIDDEN)
                _set_line_points(ln, seg, keep)
            for (m, lb), (n, x, y) in zip(parts["markers"], d["points"]):
                m.set_pos(x - POINT_D // 2, y - POINT_D // 2)
                m.remove_flag(lv.obj.FLAG.HIDDEN)
                # Nummer neben den Punkt: 1/2 rechts, 3/4 links
                dx = 10 if n in (1, 2) else -22
                dy = -24 if n in (2, 3) else 6
                lb.set_pos(x + dx, y + dy)
                lb.remove_flag(lv.obj.FLAG.HIDDEN)
            hp, lp = parts["iso"]
            for lab, (y, text) in zip((hp, lp), d["isobars"]):
                lab.set_text(to_ascii(text))
                lab.set_pos(8, max(0, y - 22) if lab is hp else min(parts["plot_h"] - 20, y + 4))
        else:
            for ln in parts["cycle"]:
                ln.add_flag(lv.obj.FLAG.HIDDEN)
            for m, lb in parts["markers"]:
                m.add_flag(lv.obj.FLAG.HIDDEN)
                lb.add_flag(lv.obj.FLAG.HIDDEN)
            for lab in parts["iso"]:
                lab.set_text("")
        parts["keep"] = keep

        msg = result.get("msg") or ""
        if result.get("ok") and result.get("assumed_refrigerant"):
            msg = ("Kaeltemittel vom Hub fehlt - angenommen %s. " % ref.name) + msg
        parts["msg"].set_text(to_ascii(msg))

        v = result.get("values") or {}
        cop_text = "COP %.2f" % v["cop"] if v.get("cop") else "COP --"
        eer_text = ("EER %.2f" % v["eer"]) if v.get("eer") else ""
        parts["hero"].set_text(cop_text + ("  " + eer_text if eer_text else ""))

    def _paint_lgph_values(self, parts):
        result = self._lgph_result(parts["cfg"])
        ref_name = lgph.resolve_name(result.get("refrigerant")) or lgph.DEFAULT_REFRIGERANT
        self._lgph_title(parts, VALUES_TITLE, ref_name)
        v = result.get("values") or {}
        ok = bool(result.get("ok"))
        lines = lgph.summary_lines(result)[1:] if ok else []   # "COP Kälte" steht groß darüber
        msg = "" if ok else (result.get("msg") or "keine Daten")
        if ok and result.get("assumed_refrigerant"):
            lines = [("Kaeltemittel", ref_name + " (angenommen)")] + lines
        sig = (ok, msg, tuple(lines), v.get("cop"), v.get("eer"), v.get("eer_source"))
        if sig == parts["last_sig"]:
            return
        parts["last_sig"] = sig
        parts["hero"].set_text("COP %.2f" % v["cop"] if v.get("cop") else "COP --")
        if v.get("eer"):
            eer = "EER %.2f" % v["eer"]
            src = v.get("eer_source") or ""
            parts["hero2"].set_text(to_ascii(eer + ("\n" + src if parts["big"] and src else "")))
        else:
            parts["hero2"].set_text("")
        parts["msg"].set_text(to_ascii(msg))
        fill_rows(parts["rows"], lines)
