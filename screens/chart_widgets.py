"""
Diagramm- und Gauge-Kacheln des Dashboards (aus screens/widget_catalog.py
ausgelagert - Aufräumen, die Datei war über 3000 Zeilen lang):
Balken-/Liniendiagramm, Differenzdruck-Verlauf und Gauge. Alle lesen nur
RAM-Verläufe (eigener Tab5-Sensor, Extern 1-5, CM4-SensorHub-Slots und
-Anlagenwerte), kein eigener Netzwerk-Abruf.

ChartWidgetsMixin wird von WidgetCatalogScreen geerbt; die Methoden nutzen
dessen self._parts, self.history, self.external_histories ...
"""

import time

try:
    import lvgl as lv
    _HAS_LVGL = True
except ImportError:
    _HAS_LVGL = False

import ntp_clock
import config
import cm4_hub
from ascii_text import to_ascii
from theme import COLORS
from i18n import STRINGS
from widgets.card import HEADER_HEIGHT, HEADER_GAP


def _hex(color_hex):
    return lv.color_hex(int(color_hex.lstrip("#"), 16))

# Diagramme lesen nur RAM-Verläufe (kein Netzwerk) und zeichnen über einen
# eigenen Timer (CHART_REFRESH_S, je Diagramm etwas versetzt), passend zum
# 20-s-Messtakt.
CHART_REFRESH_S = 20
CHART_METRICS = {
    "temp_c": {"unit": "°C", "fmt": "%.1f", "scale": 10},
    "humidity": {"unit": "%", "fmt": "%.0f", "scale": 1},
    "pressure_hpa": {"unit": "hPa", "fmt": "%.0f", "scale": 1},
    "iaq_score": {"unit": "", "fmt": "%.0f", "scale": 1},
    # Anlagenwerte des CM4-SensorHubs (Quelle "hubplant", siehe cm4_hub.plant_history)
    "noise_db": {"unit": " dB", "fmt": "%.0f", "scale": 1},
    "hp_bar": {"unit": " bar", "fmt": "%.1f", "scale": 10},
    "lp_bar": {"unit": " bar", "fmt": "%.1f", "scale": 10},
    "t_evap": {"unit": "C", "fmt": "%.1f", "scale": 10},
    "t_cond": {"unit": "C", "fmt": "%.1f", "scale": 10},
    "superheat_k": {"unit": " K", "fmt": "%.1f", "scale": 10},
    "subcooling_k": {"unit": " K", "fmt": "%.1f", "scale": 10},
    "water_dt_k": {"unit": " K", "fmt": "%.1f", "scale": 10},
    "deviation_g": {"unit": " g", "fmt": "%.3f", "scale": 1000},
    "power_w": {"unit": " W", "fmt": "%.0f", "scale": 1},
}
# Anzeigenamen der Anlagenwerte (Diagramm-Standardtitel, ASCII fürs Display)
PLANT_METRIC_NAMES = {
    "noise_db": "Laerm", "hp_bar": "Hochdruck", "lp_bar": "Niederdruck", "t_evap": "T0",
    "t_cond": "Tc", "superheat_k": "Ueberhitzung", "subcooling_k": "Unterkuehlung",
    "water_dt_k": "Wasser dT", "deviation_g": "Erschuetterung", "power_w": "Leistung",
}
# Reihenfolge wie im Web-UI-Auswahlfeld (siehe web_server.py).
CHART_RANGES_S = {
    "10m": 600, "30m": 1800, "1h": 3600, "2h": 7200,
    "4h": 14400, "6h": 21600,   # max. 6 h = Länge des RAM-Verlaufs
}
# Punktanzahl je nach Kachelbreite (col_span) - eine schmale Kachel hat
# schlicht nicht genug Pixel für viele Balken/Stützpunkte, siehe CHART_POINTS
# in screens/sensor_history_screen.py für das gleiche Prinzip auf dem
# Vollbild-Screen (dort fest 60, hier kleiner, weil die Kachel viel kleiner
# ist). Balkendiagramme bekommen zusätzlich weniger Punkte als Liniendiagramme
# (sonst verschmelzen die Balken zu einer nicht mehr unterscheidbaren Fläche).
CHART_POINTS_BY_SPAN = {1: 10, 2: 20}
BAR_CHART_POINTS_BY_SPAN = {1: 6, 2: 12}

# AUDIT-FIX (Nutzerwunsch): eigene, einzige Stelle für die Linien-/Balken-
# farbe der Diagramm-Widgets (bar_chart/line_chart/pressure_diff) - vorher
# direkt COLORS["accent"] (siehe theme.py), also identisch mit der
# generellen Akzentfarbe für Titel/Icons überall sonst im UI. Wer NUR die
# Diagramm-Farbe ändern will, ohne das übrige, bewusst zurückhaltende
# Farbschema anzufassen, ändert ab jetzt nur noch diesen einen Wert.
# Startet bewusst mit demselben Ton wie COLORS["accent"], damit sich am
# bisherigen Aussehen erstmal nichts ändert.
CHART_LINE_COLOR = COLORS["accent"]

# Differenzdruck-Widget (Nutzerwunsch: Luftdruck Extern 1 vs. Extern 2
# gegenüberstellen) - eigene Anzeige-Skalierung (0.1 hPa statt der 1 hPa
# von CHART_METRICS["pressure_hpa"]["scale"]), da eine Differenz meist
# deutlich kleiner ausfällt als der Absolutwert und sonst auf dem
# Diagramm kaum sichtbar wäre.
_PRESSURE_DIFF_SCALE = 10   # 0.1 Pa Auflösung (Werte jetzt in Pa, siehe _repaint_pressure_diff)

# Verlauf des Differenzdruck-ROHWERTS in Pa (main.py::diff_history) -
# Nullpunkt und Umkehrung aus /sensors -> Differenzdruck werden erst beim
# Zeichnen angewendet.
diff_history = None


# ---------------------------------------------------------------------------
# Gauge-Widget (siehe _build_gauge()) - Messgroessen wie bei den Diagrammen
# plus der Druck in bar vom 4-20-mA-Messgeraet (in Vorbereitung).
# ---------------------------------------------------------------------------
GAUGE_REFRESH_S = 2
GAUGE_MAX_AGE_S = 120    # aeltere Messwerte gelten als "kein Wert"
GAUGE_METRICS = {
    "pressure_bar": {"unit": "bar"},
    "temp_c": {"unit": "°C"},
    "humidity": {"unit": "%"},
    "pressure_hpa": {"unit": "hPa"},
    "iaq_score": {"unit": ""},
    "noise_db": {"unit": "dB"}, "hp_bar": {"unit": "bar"}, "lp_bar": {"unit": "bar"},
    "t_evap": {"unit": "C"}, "t_cond": {"unit": "C"}, "superheat_k": {"unit": "K"},
    "subcooling_k": {"unit": "K"}, "water_dt_k": {"unit": "K"}, "deviation_g": {"unit": "g"},
    "power_w": {"unit": "W"},
}
# Farben kommen aus dem Farbschema (theme.COLORS, hell/dunkel) - dieselben
# wie bei den Ampel-Kacheln: gruen = "up", gelb = "amber", rot = "red".
# Blau gibt es im Schema nicht, daher ein eigenes Paar fuer dunkel/hell.
GAUGE_COLOR_KEYS = {"green": "up", "yellow": "amber", "amber": "amber", "red": "red"}
GAUGE_BLUE = {"dark": "#5a9be0", "light": "#2f6fb5"}


def _gauge_color(name, default="red"):
    if name == "blue":
        dark = COLORS.get("bg", "#000000").lower() in ("#000000", "#000")
        return GAUGE_BLUE["dark" if dark else "light"]
    return COLORS[GAUGE_COLOR_KEYS.get(name, GAUGE_COLOR_KEYS[default])]


def _gauge_float(v, default):
    try:
        return float(v)
    except (ValueError, TypeError):
        return default


def _gauge_limits(cfg):
    """(Skala von, Skala bis, gelb ab, gruen ab, gruen bis, gelb bis) -
    immer gueltig und aufsteigend, auch bei vertauschten oder fehlenden
    Eingaben. Ohne Gelb-Grenzen faellt der gelbe Bereich weg."""
    lo = _gauge_float(cfg.get("scale_min"), 0.0)
    hi = _gauge_float(cfg.get("scale_max"), 35.0)
    if hi < lo:
        lo, hi = hi, lo
    if hi - lo < 1e-6:
        hi = lo + 1.0
    g0 = _gauge_float(cfg.get("green_min"), lo)
    g1 = _gauge_float(cfg.get("green_max"), hi)
    if g1 < g0:
        g0, g1 = g1, g0
    g0 = min(max(g0, lo), hi)
    g1 = min(max(g1, lo), hi)
    y0 = min(max(_gauge_float(cfg.get("yellow_min"), g0), lo), g0)
    y1 = max(min(_gauge_float(cfg.get("yellow_max"), g1), hi), g1)
    return lo, hi, y0, g0, g1, y1


def _gauge_zones(cfg):
    """Liste (von, bis, Farbe) ueber die ganze Skala."""
    lo, hi, y0, g0, g1, y1 = _gauge_limits(cfg)
    return [(lo, y0, _gauge_color(cfg.get("low_color"), "red")),
            (y0, g0, _gauge_color("yellow")),
            (g0, g1, _gauge_color("green")),
            (g1, y1, _gauge_color("yellow")),
            (y1, hi, _gauge_color(cfg.get("high_color"), "red"))]


def _gauge_num(v):
    return ("%d" % v) if v == int(v) else ("%.2f" % v).rstrip("0")


def _bucket_indices(n, points):
    """Teilt die Indizes 0..n-1 in `points` gleich große, lückenlose Buckets
    - 1:1 dieselbe, bereits auf Hardware verifizierte Logik wie screens/
    sensor_history_screen.py::SensorHistoryScreen._bucket_indices() (siehe
    dort für die ausführliche Begründung). Hier als eigenständige
    Modulfunktion statt eines Imports aus screens/sensor_history_screen.py,
    um diese Datei nicht zusätzlich von einem (recht schweren, M5Page-
    bezogenen) Vollbild-Screen-Modul abhängig zu machen - gleiches Prinzip
    wie die bereits zwischen web_server.py und diesem Modul duplizierten
    SPAN_LIMITS/ROW_SPAN_LIMITS-Tabellen."""
    if n <= points:
        return [[i] for i in range(n)]
    bucket_size = n / points
    buckets = []
    for i in range(points):
        start = int(i * bucket_size)
        end = int((i + 1) * bucket_size) or (start + 1)
        buckets.append(list(range(start, min(end, n))))
    return buckets


def _bucketed_series(rows, buckets, key):
    """Ein Wert pro Bucket (Durchschnitt vorhandener, nicht-None Werte),
    fehlende Buckets vor-/rückwärts aufgefüllt - siehe _bucket_indices()
    für den Grund der Duplizierung; identische Logik wie dort."""
    raw = []
    for bucket in buckets:
        bucket_vals = [rows[i][1].get(key) for i in bucket if rows[i][1].get(key) is not None]
        raw.append(sum(bucket_vals) / len(bucket_vals) if bucket_vals else None)
    last_good = None
    filled = []
    for v in raw:
        if v is not None:
            last_good = v
        filled.append(last_good)
    first_good = next((v for v in filled if v is not None), None)
    if first_good is not None:
        filled = [v if v is not None else first_good for v in filled]
    return filled


class ChartWidgetsMixin:

    # ---- Diagramm-Widgets (Balken-/Liniendiagramm) ----
    def _build_bar_chart(self, card, cfg):
        self._build_chart_widget(card, cfg, "bar_chart")

    def _build_line_chart(self, card, cfg):
        self._build_chart_widget(card, cfg, "line_chart")

    def _chart_default_title(self, cfg):
        metric_key = cfg.get("metric")
        metric_label = STRINGS.get("mm.chart.metric." + str(metric_key),
                                   PLANT_METRIC_NAMES.get(metric_key, metric_key or ""))
        source = cfg.get("sensor", "internal")
        hub_slot = cm4_hub.parse_source(source)
        if source == cm4_hub.PLANT_SOURCE:
            source_label = "Hub"
        elif hub_slot is not None:
            # CM4-SensorHub: Name des Sensors am Hub (z.B. "Inlet")
            source_label = "Hub " + cm4_hub.slot_label(hub_slot)
        else:
            source_label = STRINGS.get("mm.chart.source." + source, source)
        return "%s - %s" % (metric_label, source_label)

    # ---- Differenzdruck-Widget (Nutzerwunsch: Luftdruck Extern 1 vs.
    # Extern 2 gegenüberstellen) - fester Aufbau (immer Liniendiagramm,
    # immer beide externen Quellen, feste Messgröße pressure_hpa), daher
    # kein Sensor-/Messgrößen-Auswahlfeld im Web-UI nötig (siehe
    # web_server.py) und ein eigener, fester Titel statt
    # _chart_default_title(). Nutzt denselben Builder wie bar_chart/
    # line_chart (_build_chart_widget mit kind="pressure_diff") - der
    # baut mangels "bar_chart"-Kind automatisch ein Liniendiagramm und
    # reicht Repaint an _repaint_pressure_diff() statt _repaint_chart()
    # weiter (siehe dortige Fallunterscheidung).
    def _build_pressure_diff(self, card, cfg):
        self._build_chart_widget(card, cfg, "pressure_diff")

    def _pressure_diff_default_title(self, cfg=None):
        if cfg is not None and cfg.get("source") == "hub":
            # Differenzdruck des CM4-SensorHubs (dort eingestellte Sensoren
            # a/b, Nullabgleich und Umkehrung sind schon eingerechnet)
            d = cm4_hub.STATE.get("diff") or {}
            if d.get("a") and d.get("b"):
                return "dP %s - %s" % (d["a"], d["b"])
            return STRINGS.get("mm.chart.pressure_diff.hub_title", "Differenzdruck SensorHub")
        return STRINGS.get("mm.chart.pressure_diff.default_title",
                            "Differenzdruck (Extern 1 - Extern 2)")

    def _build_chart_widget(self, card, cfg, kind):
        if kind == "pressure_diff":
            title = cfg.get("title") or self._pressure_diff_default_title(cfg)
        else:
            title = cfg.get("title") or self._chart_default_title(cfg)
        card.add_title(title, font=lv.font_montserrat_24, color=COLORS["accent"])
        widget_id = cfg["id"]
        if not _HAS_LVGL:
            return
        col_span = cfg.get("_col_span", 1)
        points_table = BAR_CHART_POINTS_BY_SPAN if kind == "bar_chart" else CHART_POINTS_BY_SPAN
        point_count = points_table.get(col_span, points_table[1])

        # AUDIT-FIX (fehlende Achsenbeschriftung) - lv.chart hat auf dieser
        # Firmware kein natives set_axis_tick() (siehe identischer
        # Kommentar/Workaround in sensor_history_screen.py::_build_chart()),
        # deshalb von Hand als zwei einzeilige Zusammenfassungs-Labels -
        # EINE Zeile OBERHALB des Charts mit dem Werte-Bereich (Y, z.B.
        # Temperatur/Feuchtigkeit), EINE Zeile UNTERHALB mit dem
        # Zeit-Bereich (X) - Chart bleibt dazwischen in voller Breite,
        # keine seitliche Achsen-Spalte (Nutzerwunsch: volle Chart-Breite
        # erhalten). Beide Labels werden in _repaint_chart() befüllt.
        chart = None
        series = None
        x_label = y_label = None
        try:
            body_w = max(card.w - 2 * card.padding, 10)
            # Zwei Zeilen für die Achsen-Labels (oben + unten) abziehen
            # (grob an HEADER_HEIGHT orientiert - diese Firmware bietet
            # keine Methode, die tatsächliche gerenderte Label-Höhe vorher
            # zu erfragen).
            labels_h = 2 * HEADER_HEIGHT
            chart_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding - labels_h, 10)

            y_label = card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_faint"])
            # AUDIT-FIX (Nutzerwunsch: aktueller Wert farblich abgehoben) -
            # LVGL-Recolor-Markup ("#RRGGBB Text#") einschalten, damit
            # _repaint_chart() nur den aktuellen Wert in der Akzentfarbe
            # einfärben kann, der Rest (Min-Max-Bereich) bleibt in der
            # normalen Label-Farbe (fg_faint).
            y_label.set_recolor(True)

            chart = lv.chart(card.content_parent())
            chart.set_size(body_w, chart_h)
            chart.set_style_bg_color(_hex(COLORS["bg"]), 0)
            chart.set_style_border_color(_hex(COLORS["fg_faint"]), 0)
            chart.set_type(lv.chart.TYPE.BAR if kind == "bar_chart" else lv.chart.TYPE.LINE)
            chart.set_div_line_count(3, 3)
            chart.set_style_line_color(_hex(COLORS["fg_faint"]), lv.PART.MAIN)
            chart.set_style_line_width(1, lv.PART.MAIN)
            if kind == "line_chart":
                chart.set_style_line_width(3, lv.PART.ITEMS)
                chart.set_style_size(0, 0, lv.PART.INDICATOR)
            chart.set_point_count(point_count)
            series = chart.add_series(_hex(CHART_LINE_COLOR), lv.chart.AXIS.PRIMARY_Y)

            x_label = card.add_label("--:-- - --:--", font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        except Exception as e:
            # Erster lv.chart-Einsatz auf einer Kachel dieser Größe -
            # defensiv absichern (gleiches Prinzip wie screens/
            # sensor_history_screen.py::_safe_call() - dort ausführlicher
            # begründet, hier kompakter, da nur EIN einzelner Chart-Aufbau
            # betroffen ist statt vieler Einzelaufrufe).
            print("_build_chart_widget: lv.chart-Aufbau fehlgeschlagen (%s):" % widget_id, e)
            card.add_label(STRINGS["mm.chart.unavailable"], font=lv.font_montserrat_24, color=COLORS["fg_faint"])
            chart = None
            series = None
            x_label = y_label = None

        self._parts[widget_id] = {
            "kind": kind, "chart": chart, "series": series,
            "point_count": point_count, "point_count_applied": point_count, "cfg": cfg,
            "x_label": x_label, "y_label": y_label,
        }
        if chart is not None:
            # Differenzdruck braucht eigene Repaint-Logik (zwei Quellen
            # subtrahieren statt eine Quelle anzuzeigen, siehe
            # _repaint_pressure_diff()) - alle anderen Diagramm-Kinds
            # bleiben bei _repaint_chart().
            repaint_fn = (self._repaint_pressure_diff if kind == "pressure_diff"
                          else self._repaint_chart)
            repaint_fn(widget_id)
            # Leichte Streuung der Wiederholrate je Diagramm-Kachel
            # (Haupt-Schleifen-Review) - ohne das würden
            # bei mehreren Diagramm-Widgets auf einem Dashboard alle
            # Timer im selben (oder direkt benachbarten) LVGL-Tick
            # feuern, da sie alle beim Bildschirmaufbau mit derselben
            # Periode gestartet werden: die RAM-Scan/Bucket-Arbeit jedes
            # einzelnen Charts (siehe _repaint_chart()) würde sich dann
            # kurz aufsummieren statt sich über die Zeit zu verteilen.
            self._chart_stagger_count = getattr(self, "_chart_stagger_count", 0) + 1
            period_s = CHART_REFRESH_S + (self._chart_stagger_count % 5) * 2
            self._start_rotation_timer(widget_id, period_s,
                                        lambda: repaint_fn(widget_id))

    # ---- Gauge (Zeigerinstrument, Nutzerwunsch) - gleiche Einrichtung wie
    # die Diagramme (Sensor + Messgroesse, frei benennbar, beliebig oft),
    # dazu Skala (von/bis) und Ampel-Bereich: zwischen "gruen ab" und
    # "gruen bis" gruen, darunter/darueber je eine waehlbare Farbe.
    # Liest nur den juengsten Wert aus dem RAM-Verlauf, kein eigener Abruf.
    def _build_gauge(self, card, cfg):
        metric = cfg.get("metric", "pressure_bar")
        card.add_title(cfg.get("title") or self._chart_default_title(cfg),
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        widget_id = cfg["id"]
        if not _HAS_LVGL:
            return
        lo, hi = _gauge_limits(cfg)[:2]
        unit = GAUGE_METRICS.get(metric, GAUGE_METRICS["pressure_bar"])["unit"]
        arc = value_label = None
        try:
            body_w = max(card.w - 2 * card.padding, 10)
            body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 10)
            # 270-Grad-Bogen: braucht nur ca. 86 % seines Durchmessers an Hoehe
            dia = int(min(body_w, body_h / 0.86))
            box_h = int(dia * 0.86)
            zone_w = max(5, dia // 30)
            val_w = max(12, dia // 11)

            box = lv.obj(card.content_parent())
            box.set_size(dia, box_h)
            box.set_style_bg_opa(0, 0)
            box.set_style_border_width(0, 0)
            box.set_style_pad_all(0, 0)
            box.remove_flag(lv.obj.FLAG.SCROLLABLE)

            def _arc(size, width, start_deg, end_deg, color, y_off):
                a = lv.arc(box)
                a.set_size(size, size)
                a.align(lv.ALIGN.TOP_MID, 0, y_off)
                a.set_bg_angles(int(start_deg) % 360, int(end_deg) % 360)
                a.remove_style(None, lv.PART.KNOB)
                a.remove_flag(lv.obj.FLAG.CLICKABLE)
                a.set_style_arc_width(width, lv.PART.MAIN)
                a.set_style_arc_color(_hex(color), lv.PART.MAIN)
                a.set_style_arc_rounded(False, lv.PART.MAIN)
                a.set_style_arc_width(width, lv.PART.INDICATOR)
                a.set_style_arc_rounded(False, lv.PART.INDICATOR)
                return a

            # Aussen: schmale Farbmarkierung der drei Bereiche
            span = float(hi - lo)
            for z0, z1, color in _gauge_zones(cfg):
                a_f = (z0 - lo) / span
                b_f = (z1 - lo) / span
                if b_f - a_f < 0.004:
                    continue
                z = _arc(dia, zone_w, 135 + 270 * a_f, 135 + 270 * b_f, color, 0)
                z.set_style_arc_opa(0, lv.PART.INDICATOR)

            # Innen: breiter Bogen mit dem aktuellen Wert
            inner = dia - 2 * (zone_w + 3)
            arc = _arc(inner, val_w, 135, 45, COLORS["fg_faint"], zone_w + 3)
            arc.set_range(0, 1000)
            arc.set_value(0)

            value_label = lv.label(box)
            value_label.set_text("--")
            value_label.set_style_text_color(_hex(COLORS["fg"]), 0)
            value_label.set_style_text_font(lv.font_montserrat_48, 0)
            value_label.align(lv.ALIGN.TOP_MID, 0, dia // 2 - 28)

            scale_label = lv.label(box)
            scale_label.set_text(to_ascii("%s - %s %s" % (_gauge_num(lo), _gauge_num(hi), unit)))
            scale_label.set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            scale_label.set_style_text_font(lv.font_montserrat_24 if dia >= 240 else lv.font_montserrat_16, 0)
            scale_label.align(lv.ALIGN.BOTTOM_MID, 0, 0)
            small_text = (inner - 2 * val_w) < 150
        except Exception as e:
            print("_build_gauge: Aufbau fehlgeschlagen (%s):" % widget_id, e)
            arc = None
            small_text = False
            value_label = card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"])

        self._parts[widget_id] = {"kind": "gauge", "cfg": cfg, "arc": arc, "value": value_label,
                                  "small_text": small_text, "last": "init"}
        self._repaint_gauge(widget_id)
        self._start_rotation_timer(widget_id, GAUGE_REFRESH_S, lambda: self._repaint_gauge(widget_id))

    def _gauge_latest(self, cfg):
        """Juengster Messwert der gewaehlten Quelle oder None (nicht
        eingerichtet, noch keine Messung oder aelter als GAUGE_MAX_AGE_S)."""
        source = cfg.get("sensor", "ext1")
        metric = cfg.get("metric", "pressure_bar")
        hub_slot = cm4_hub.parse_source(source)
        if source == cm4_hub.PLANT_SOURCE:
            # Anlagenwerte des Hubs (Lärm, Kälte, Energie, Bewegung)
            hist = cm4_hub.plant_history
        elif hub_slot is not None:
            # CM4-SensorHub (siehe cm4_hub.py) - eigener RAM-Verlauf je Slot
            hist = cm4_hub.history(hub_slot) if cm4_hub.reading(hub_slot).get("ok") else None
        elif source == "internal":
            hist = self.history
        else:
            try:
                idx = int(source[3:]) - 1
            except (ValueError, TypeError):
                idx = 0
            if idx >= len(self.external_histories):
                return None
            src_cfg = self.external_sources_cfg[idx] if idx < len(self.external_sources_cfg) else {}
            if not (src_cfg.get("base_url") and src_cfg.get("enabled")):
                return None
            hist = self.external_histories[idx]
        latest = hist.latest() if hist is not None else None
        if not latest or time.time() - latest[0] > GAUGE_MAX_AGE_S:
            return None
        return latest[1].get(metric)

    def _repaint_gauge(self, widget_id):
        parts = self._parts.get(widget_id)
        if not parts:
            return
        cfg = parts["cfg"]
        value = self._gauge_latest(cfg)
        if value == parts["last"]:
            return
        parts["last"] = value
        label = parts["value"]
        arc = parts["arc"]
        if value is None:
            label.set_text("--")
            if arc is not None:
                arc.set_value(0)
            return
        lo, hi, y0, g0, g1, y1 = _gauge_limits(cfg)
        zones = _gauge_zones(cfg)
        # Die Grenzen selbst zaehlen zum gruenen bzw. gelben Bereich
        if value < y0:
            color = zones[0][2]
        elif value < g0:
            color = zones[1][2]
        elif value <= g1:
            color = zones[2][2]
        elif value <= y1:
            color = zones[3][2]
        else:
            color = zones[4][2]
        try:
            decimals = min(max(int(cfg.get("decimals", 1)), 0), 3)
        except (ValueError, TypeError):
            decimals = 1
        text = ("%%.%df" % decimals) % value
        if parts.get("small_text") and len(text) > 4:
            label.set_style_text_font(lv.font_montserrat_24, 0)
        label.set_text(text)
        label.set_style_text_color(_hex(color), 0)
        if arc is not None:
            frac = (value - lo) / float(hi - lo)
            arc.set_value(int(1000 * min(max(frac, 0.0), 1.0)))
            arc.set_style_arc_color(_hex(color), lv.PART.INDICATOR)

    def _chart_history_rows(self, cfg):
        """Liefert (ts, values-dict)-Zeilen aus dem passenden In-RAM-
        Ringpuffer für den gewählten Zeitraum - dasselbe Prinzip wie
        main.py::_ram_history_rows() (für die Web-UI-Grafiken), hier aber
        direkt auf den Objekten statt über einen HTTP-Umweg, da dieser
        Code bereits im selben Prozess läuft. "internal" nutzt zusätzlich
        history_long als Rückfalloption für Zeiträume, die über die feine
        Auflösung von self.history hinausgehen (identische Logik wie
        main.py, siehe dortigen Kommentar)."""
        source = cfg.get("sensor", "internal")
        seconds = min(cfg.get("range_s") or CHART_RANGES_S["1h"], CHART_RANGES_S["6h"])
        hub_slot = cm4_hub.parse_source(source)
        if source == cm4_hub.PLANT_SOURCE:
            buf = cm4_hub.plant_history._buf
        elif hub_slot is not None:
            # CM4-SensorHub (siehe cm4_hub.py) - Verlauf wird vom Hub-Task
            # befüllt, unabhängig davon, welches Dashboard sichtbar ist.
            hist = cm4_hub.history(hub_slot)
            buf = hist._buf if hist is not None else []
        elif source == "internal":
            buf = self.history._buf if self.history is not None else []
            if self.history_long is not None and self.history_long._buf:
                fine_cover_s = (buf[-1][0] - buf[0][0]) if len(buf) > 1 else 0
                if seconds > fine_cover_s:
                    # Nutzerwunsch/Bugfix: vorher wurde hier KOMPLETT auf den
                    # groben 5-Minuten-Verlauf umgeschaltet - der interne
                    # BME688 bewegte sich im Diagramm dann nur alle paar
                    # Minuten, während Extern 1/2 alle 20s neue Punkte
                    # zeigten. Jetzt: grober Verlauf NUR für den älteren Teil,
                    # den der feine Puffer nicht abdeckt, der neuere Teil
                    # kommt weiterhin aus den 20s-Messpunkten.
                    fine_start = buf[0][0] if buf else None
                    buf = [r for r in self.history_long._buf
                           if fine_start is None or r[0] < fine_start] + list(buf)
        else:
            try:
                idx = int(source[3:]) - 1   # "ext1".."ext5"
            except (ValueError, TypeError):
                idx = 0
            if idx >= len(self.external_histories):
                return []
            src_cfg = self.external_sources_cfg[idx] if idx < len(self.external_sources_cfg) else {}
            if not (src_cfg.get("base_url") and src_cfg.get("enabled")):
                return []  # Quelle nicht konfiguriert/aktiviert - siehe main.py::external_sensor_log_task()
            buf = self.external_histories[idx]._buf
        if not buf:
            return []
        cutoff = time.time() - seconds
        return [row for row in buf if row[0] >= cutoff]

    def _repaint_chart(self, widget_id):
        parts = self._parts.get(widget_id)
        if parts is None or parts.get("chart") is None:
            return
        chart = parts["chart"]
        series = parts["series"]
        cfg = parts["cfg"]
        metric = cfg.get("metric", "temp_c")
        metric_info = CHART_METRICS.get(metric, CHART_METRICS["temp_c"])
        scale = metric_info["scale"]

        rows = self._chart_history_rows(cfg)
        if not rows:
            # Keine Daten (Quelle nicht konfiguriert/aktiviert ODER
            # einfach noch keine Messung im Zeitfenster, siehe
            # _chart_history_rows()) - keine Fehlermeldung auf dieser
            # kleinen Kachel, das Diagramm bleibt schlicht leer/auf dem
            # letzten Stand.
            return

        # AUDIT-FIX (fehlende Achsenbeschriftung, siehe _build_chart_widget()-
        # Kommentar) - Zeitbereich der gerade angezeigten Werte, unabhängig
        # davon ob der eigentliche Chart-Aufbau weiter unten klappt.
        x_label = parts.get("x_label")
        if x_label is not None:
            try:
                t_start = ntp_clock.from_epoch(rows[0][0])
                t_end = ntp_clock.from_epoch(rows[-1][0])
                x_label.set_text("%02d:%02d - %02d:%02d" % (t_start[3], t_start[4], t_end[3], t_end[4]))
            except Exception:
                pass

        try:
            point_count = min(parts["point_count"], len(rows))
            if point_count != parts.get("point_count_applied"):
                # Gleicher Grund/Fix wie in sensor_history_screen.py::
                # _refresh() (siehe dortigen AUDIT-FIX-Kommentar, gemeldeter
                # Absturz "Brownout detector was triggered") -
                # set_point_count() nicht bei jedem Repaint neu aufrufen,
                # wenn sich der Wert seit dem letzten Mal gar nicht
                # geändert hat.
                chart.set_point_count(point_count)
                parts["point_count_applied"] = point_count
            buckets = _bucket_indices(len(rows), point_count)
            vals = _bucketed_series(rows, buckets, metric)
            if all(v is None for v in vals):
                return
            present_raw = [v for v in vals if v is not None]
            y_label = parts.get("y_label")
            if y_label is not None and present_raw:
                lo_raw, hi_raw = min(present_raw), max(present_raw)
                fmt = metric_info["fmt"]
                unit = metric_info["unit"]
                # AUDIT-FIX (Nutzerwunsch: aktueller Wert soll neben der
                # Y-Beschriftung stehen) - jüngster tatsächlicher Messwert
                # (nicht der letzte Bucket-Durchschnitt, siehe
                # _bucketed_series()) aus den rohen Zeilen, rückwärts
                # gesucht, falls der neueste Datenpunkt für diese Quelle
                # zufällig gerade fehlt (Lücke).
                current_raw = None
                for row in reversed(rows):
                    v = row[1].get(metric)
                    if v is not None:
                        current_raw = v
                        break
                range_text = (fmt % lo_raw) + unit + " - " + (fmt % hi_raw) + unit
                if current_raw is not None:
                    # Aktueller Wert farblich abgehoben, in derselben Farbe
                    # wie die Chart-Linie selbst (CHART_LINE_COLOR, siehe
                    # y_label.set_recolor(True) in _build_chart_widget()) -
                    # LVGL-Recolor-Markup erwartet den Hex-Code OHNE "#"
                    # direkt vor dem einzufärbenden Text, abgeschlossen
                    # durch ein weiteres "#".
                    accent_hex = CHART_LINE_COLOR.lstrip("#")
                    current_text = (fmt % current_raw) + unit
                    y_label.set_text("#%s %s#  (%s)" % (accent_hex, current_text, range_text))
                else:
                    y_label.set_text(range_text)
            scaled = [int(round(v * scale)) if v is not None else None for v in vals]
            present = [v for v in scaled if v is not None]
            if present:
                lo, hi = min(present), max(present)
                if hi == lo:
                    lo, hi = lo - scale, hi + scale
                pad = max(scale, int((hi - lo) * 0.1))
                try:
                    chart.set_axis_range(lv.chart.AXIS.PRIMARY_Y, lo - pad, hi + pad)
                except Exception:
                    pass
            last_good = None
            for i, v in enumerate(scaled):
                if v is None:
                    v = last_good if last_good is not None else 0
                else:
                    last_good = v
                chart.set_series_value_by_id(series, i, v)
            if hasattr(chart, "invalidate"):
                chart.invalidate()
        except Exception as e:
            print("_repaint_chart: Fehler bei Widget %r:" % widget_id, e)

    def _repaint_pressure_diff(self, widget_id):
        """Differenzdruck Extern 1 - Extern 2 MIT Nullabgleich (und ggf.
        Umkehrung) aus /sensors -> Differenzdruck - derselbe Wert wie dort und
        in /api/data ("dp_pa"), in Pa. Grundlage ist der aufgezeichnete
        Rohwert (main.py::diff_history); Nullpunkt/Umkehrung werden hier beim
        Zeichnen angewendet, ein neuer Nullabgleich gilt also sofort für den
        ganzen angezeigten Zeitraum."""
        parts = self._parts.get(widget_id)
        if parts is None or parts.get("chart") is None:
            return
        chart = parts["chart"]
        series = parts["series"]
        cfg = parts["cfg"]
        seconds = min(cfg.get("range_s") or CHART_RANGES_S["1h"], CHART_RANGES_S["6h"])
        cutoff = time.time() - seconds
        if cfg.get("source") == "hub":
            # CM4-SensorHub: dp_pa kommt fertig vom Hub (Nullabgleich und
            # Umkehrung dort eingestellt), siehe cm4_hub.diff_history.
            rows = [r for r in cm4_hub.diff_history._buf if r[0] >= cutoff]
            if not rows:
                return
        else:
            if diff_history is None:
                return
            raw_rows = [r for r in diff_history._buf if r[0] >= cutoff]
            if not raw_rows:
                # Noch kein Messwertpaar im Zeitfenster (Quellen aus/offline oder
                # gerade erst gestartet) - Diagramm bleibt leer/auf dem letzten Stand.
                return

            dc = (config.load_readonly().get("sensor_hub", {}) or {}).get("diff", {}) or {}
            try:
                zero = float(dc.get("zero_offset_pa") or 0.0)
            except (TypeError, ValueError):
                zero = 0.0
            sign = -1.0 if dc.get("invert") else 1.0
            rows = []
            for ts, vals in raw_rows:
                raw = vals.get("raw_pa")
                rows.append((ts, {"dp_pa": (sign * raw - zero) if raw is not None else None}))

        x_label = parts.get("x_label")
        if x_label is not None:
            try:
                t_start = ntp_clock.from_epoch(rows[0][0])
                t_end = ntp_clock.from_epoch(rows[-1][0])
                x_label.set_text("%02d:%02d - %02d:%02d" % (t_start[3], t_start[4], t_end[3], t_end[4]))
            except Exception:
                pass

        try:
            point_count = min(parts["point_count"], len(rows))
            if point_count != parts.get("point_count_applied"):
                # nicht bei jedem Repaint neu setzen (siehe _repaint_chart())
                chart.set_point_count(point_count)
                parts["point_count_applied"] = point_count
            buckets = _bucket_indices(len(rows), point_count)
            diffs = _bucketed_series(rows, buckets, "dp_pa")
            if all(v is None for v in diffs):
                return

            present_raw = [v for v in diffs if v is not None]
            y_label = parts.get("y_label")
            if y_label is not None and present_raw:
                lo_raw, hi_raw = min(present_raw), max(present_raw)
                # Jüngster tatsächlicher Wert (nicht der Bucket-Durchschnitt)
                current_raw = rows[-1][1].get("dp_pa")
                # Vorzeichen immer mitschreiben - die Richtung ist wichtig
                range_text = ("%+.1f Pa" % lo_raw) + " - " + ("%+.1f Pa" % hi_raw)
                if current_raw is not None:
                    accent_hex = CHART_LINE_COLOR.lstrip("#")
                    y_label.set_text("#%s %+.1f Pa#  (%s)" % (accent_hex, current_raw, range_text))
                else:
                    y_label.set_text(range_text)

            scale = _PRESSURE_DIFF_SCALE
            scaled = [int(round(v * scale)) if v is not None else None for v in diffs]
            present = [v for v in scaled if v is not None]
            if present:
                lo, hi = min(present), max(present)
                if hi == lo:
                    lo, hi = lo - scale, hi + scale
                pad = max(scale, int((hi - lo) * 0.1))
                try:
                    chart.set_axis_range(lv.chart.AXIS.PRIMARY_Y, lo - pad, hi + pad)
                except Exception:
                    pass
            last_good = None
            for i, v in enumerate(scaled):
                if v is None:
                    v = last_good if last_good is not None else 0
                else:
                    last_good = v
                chart.set_series_value_by_id(series, i, v)
            if hasattr(chart, "invalidate"):
                chart.invalidate()
        except Exception as e:
            print("_repaint_pressure_diff: Fehler bei Widget %r:" % widget_id, e)
