"""
Seiten und Editor-Bausteine des Web-UI (aus web_server.py ausgelagert -
Aufräumen, web_server.py war fast 4000 Zeilen lang). Hier steht alles, was
HTML erzeugt: Seiten-Vorlagen (*_BODY), Seiten-Funktionen (*_page_html),
der Dashboard-Editor (_widget_block_html, _widget_details_html,
_add_menu_html ...) und die Beschriftungen/Kategorien der Widgets.
web_server.py behält Server, Anmeldung und die Anfrage-Behandlung.

Werte, die main.py zur Laufzeit an web_server hängt (cfg_load, cm4_hub,
get_*-Funktionen, CSRF_TOKEN ...), liest dieses Modul über _ws() direkt aus
web_server - ohne Import beim Laden, also ohne Kreis-Import.
"""

import sys

import edition
import layout_view

try:
    import ujson as json
except ImportError:
    import json


def _ws():
    """Das (fertig geladene) Modul web_server - erst beim Aufruf nachgeschlagen."""
    return sys.modules["web_server"]


def _running_orientation(cfg):
    """Ausrichtung, mit der das Gerät GERADE läuft (main.py setzt
    web_server.get_orientation); ohne Gerät: die eingestellte."""
    getter = getattr(sys.modules.get("web_server"), "get_orientation", None)
    if getter is not None:
        try:
            return getter()
        except Exception:
            pass
    return layout_view.orientation(cfg)

IAQ_MODE_LABELS = {
    "fixed": "Fest (einmalig beim Boot kalibrieren)",
    "rolling": "Rollierend (passt sich laufend an)",
}
THEME_LABELS = {"dark": "Dunkel (Standard, Messing)", "light": "Hell", "night": "Nachtblau",
                "terminal": "Terminal (Grün)", "contrast": "Hoher Kontrast", "custom": "Eigene Farben"}
# Farbrollen fuer "Eigene Farben" (theme.py ROLES): (Schluessel, Name, wofuer)
THEME_ROLE_LABELS = (("bg", "Hintergrund", "ganzer Bildschirm"), ("fg", "Text", "Werte, Titel"),
                     ("fg_dim", "Gedimmter Text", "Einheiten, Nebenwerte"), ("fg_faint", "Schwacher Text", "Beschriftungen, Linien"),
                     ("accent", "Akzent", "Überschriften, Hervorhebungen"), ("up", "Gut", "OK, steigend, grün"),
                     ("amber", "Warnung", "gelbe Zustände"), ("red", "Alarm", "Störung, kritisch"))
LANGUAGE_LABELS = {"de": "Deutsch", "en": "English"}

# Fester Katalog aller "einfachen" Dashboard-Widget-Typen (kein Titel/Entity
# editierbar - nur Position/Breite/Ein-Aus). Deckt die frühere Trennung
# Environment (climate/air_quality/acoustic/equalizer/acceleration) und
# Magic Mirror (die übrigen 16) ab, jetzt EIN gemeinsamer Katalog. Home-
# Assistant-Kacheln (ha_entity/ha_switch) sind bewusst NICHT hier drin -
# die haben frei editierbaren Titel/Entity und werden separat behandelt
# (siehe _dashboard_layout_rows_html).
DASHBOARD_WIDGET_LABELS = {
    "clock": "Uhr", "weather": "Wetter", "logo": "Logo (eigenes Bild)",
    "dc_monitor": "KI-Widget (Status + KI-Kurzfassung als Text)",
    "dc_monitor_light": "KI-Widget Ampel (KI-Einschätzung)",
    "climate": "Klima (Temperatur/Feuchte/Druck)",
    "pc_status": "Computer-Status (CPU/GPU)",
    "air_quality": "Luftqualitäts-Ampel",
    "acoustic": "Akustik-Ampel",
    "equalizer": "Mikrofon-Equalizer",
    "noise_level": "Lärmpegel (dB + Frequenzbalken)",
    "dc_monitor": "KI-Widget (Status + KI-Kurzfassung als Text)",
    "dc_monitor_light": "KI-Widget Ampel (KI-Einschätzung)",
    "clock": "Uhr", "calendar": "Kalender", "news": "News", "crypto": "Krypto",
    "weather": "Wetter", "stocks": "Aktien", "quote": "Zitat des Tages",
    "server_status": "Server-Status", "warnings": "Warnungen",
    "air_quality_mirror": "Luftqualität (Magic-Mirror-Server)",
    "elbe_pegel": "Elbe-Pegel", "ews": "Apocalypse EWS", "defcon": "DEFCON",
    "compliments": "Komplimente", "todo": "Notizen",
    "logo": "Logo (eigenes Bild)",
    "env_sensor_mirror": "Umweltstation (Zusammenfassung)",
    "wled_light": "WLED-Lichtsteuerung (alle Geräte synchron)",
    "acceleration": "Erdbeben / Erschütterung (Tab5)",
    "relay_pair": "Atom-Relais-Paar (Licht/Steckdose o.ä.)",
    "bar_chart": "Balkendiagramm", "line_chart": "Liniendiagramm", "gauge": "Gauge",
    "pressure_diff": "Differenzdruck-Verlauf (SensorHub)",
    # CM4Stack SensorHub (siehe cm4_hub.py) - beliebig oft
    "hub_noise": "SensorHub-Lärmpegel",
    "hub_motion": "SensorHub-Erschütterung",
    "hub_cooling": "SensorHub-Kälteanlage",
    "hub_energy": "SensorHub-Energie",
    "hub_system": "SensorHub-Status (System)",
    "hub_diff": "SensorHub-Differenzdruck (Wert)",
    "hub_lgph": "Kälteanlage log p-h-Diagramm",
    "hub_lgph_values": "Kälteanlage Leistungsdaten (log p-h)",
    "hub_hx": "Kühler h,x-Diagramm",
    "hub_hx_values": "Kühler Leistungsdaten (h,x)",
}
# Beliebig oft instanziierbare Widget-Typen mit eigener "+"-Schaltfläche
# (Titel in der Zeile, Entfernen-Knopf) - siehe _dashboard_layout_rows_html.
CHART_WIDGET_TYPES = ("bar_chart", "line_chart", "pressure_diff", "gauge")
HUB_WIDGET_TYPES = ("hub_noise", "hub_motion", "hub_cooling", "hub_energy", "hub_system", "hub_diff",
                    "hub_lgph", "hub_lgph_values", "hub_hx", "hub_hx_values")
# log-p-h-Kacheln mit eigenen Berechnungs-Einstellungen (Kältemittel ...)
LGPH_WIDGET_TYPES = ("hub_lgph", "hub_lgph_values")
# Diagramme und Leistungsdaten der Kälteanlage/des Kühlers (je 1x1 bis 2x2)
PLANT_CHART_TYPES = ("hub_lgph", "hub_lgph_values", "hub_hx", "hub_hx_values")
# Klima/Luftqualität: eine Kachel, Quelle im Feld "sensor" (Tab5, online:
# Extern 1/2 oder eigene Adresse, hmi: SensorHub-Slot) - siehe _tile_source_options()
SENSOR_TILE_TYPES = ("climate", "air_quality")
HA_WIDGET_TYPES = ("ha_entity", "ha_switch")
# Alle Typen, die beliebig oft vorkommen dürfen (Titel in der Zeile,
# Entfernen-Knopf, im Menü "+ Kachel hinzufügen")
MULTI_WIDGET_TYPES = SENSOR_TILE_TYPES + HA_WIDGET_TYPES + CHART_WIDGET_TYPES + HUB_WIDGET_TYPES
# Erklärung je Hub-Kachel ohne Sensor-Auswahl (Details-Bereich im Editor)
HUB_TILE_HINTS = {
    "hub_noise": "Pegel, Spitze und Leq vom Mikrofon am SensorHub (Bereich <code>noise</code>). Farbe nach "
                 "den am Hub eingestellten Warn-/Alarmschwellen.",
    "hub_motion": "Erschütterungs-Erkennung des Hubs (Bereich <code>motion</code>): RUHIG/ALARM, Abweichung in g, "
                  "STA/LTA-Verhältnis und Auslöseschwelle, Anzahl Ereignisse.",
    "hub_cooling": "Kälteanlage (Bereich <code>cooling</code>): Hoch-/Niederdruck, Verdampfungs-/Verflüssigungs"
                   "temperatur, Überhitzung (grün 3-15 K) und Unterkühlung, Kaltwasser Vor-/Rücklauf. "
                   "2 Kacheln hoch zeigt zusätzlich Sauggas, Flüssigkeitsleitung und Wasserdruck.",
    "hub_energy": "Energiezähler am Hub (Bereich <code>energy</code>): Leistung, Zählerstand, Spannung und Strom; "
                  "bei mehreren Zählern die Gesamtleistung und je Zähler eine Zeile.",
    "hub_system": "Zustand des SensorHubs selbst: online/offline, Laufzeit, CPU-Temperatur, Netzwerk; "
                  "2 Kacheln hoch zusätzlich I2C-Bus und Sensoranzahl.",
    "hub_diff": "Aktueller Differenzdruck, wie ihn der Hub berechnet (Sensoren, Nullabgleich und Umkehrung am Hub), "
                "mit Mittel/Min/Max der letzten Minute sowie Temperatur- und Feuchte-Differenz. Für den Verlauf "
                "das Differenzdruck-Diagramm mit Quelle \"SensorHub\" nehmen.",
    "hub_hx": "Kühlermessung im h,x-Diagramm (Bereich <code>hx</code>): Luft vor und nach dem Kühler, "
              "Kühler-Taupunkt K, Bypassfaktor, Entfeuchtung, Kühlmedium (t0 oder Wasser-Vorlauf) und mit dem "
              "Luft-Volumenstrom die Kälteleistung. Gerechnet wird im SensorHub &ndash; Sensor-Slots, "
              "Volumenstrom, Kühlmedium und Zuluft-Grenzen dort unter Settings &rarr; Sensor board &rarr; "
              "h,x diagram. Das Diagramm zeigt darunter die Kälteleistung (bzw. &Delta;h) und K; alle Kennzahlen "
              "zeigt die Kachel &quot;Kühler Leistungsdaten (h,x)&quot;. Größe 1&times;1 bis 2&times;2.",
    "hub_hx_values": "Leistungsdaten der Kühlermessung (Bereich <code>hx</code>): Kälteleistung Q (bzw. &Delta;h) "
                     "groß, Kühler-Taupunkt K und Bypassfaktor, darunter Luft vor/nach dem Kühler (t, rF, x, h, "
                     "Taupunkt), &Delta;t/&Delta;x, Kühlmedium und &ndash; ab 2 Kacheln Höhe &ndash; der wichtigste "
                     "Hinweis. Gerechnet wird im SensorHub (Einstellungen dort unter Settings &rarr; Sensor board "
                     "&rarr; h,x diagram). Größe 1&times;1 bis 2&times;2; 2 Kacheln breit zeigt zwei Spalten.",
}
# Widget-Typen, die breiter als 1 Spalte sein dürfen (siehe SPAN_LIMITS in
# screens/widget_catalog.py) - dupliziert statt importiert, damit web_server.py
# nicht von einem lvgl-nahen Modul abhängt.
DASHBOARD_SPAN_LIMITS = {"clock": 2, "logo": 2, "noise_level": 2, "dc_monitor": 2,
                          "news": 4, "compliments": 4, "quote": 4, "todo": 2,
                          "wled_light": 2, "server_status": 2,
                          "bar_chart": 2, "line_chart": 2, "pressure_diff": 2, "gauge": 2,
                          "hub_cooling": 2, "hub_energy": 2, "hub_lgph": 2, "hub_hx": 2,
                          "hub_lgph_values": 2, "hub_hx_values": 2}
# Analoge Begrenzung für row_span (Nutzerwunsch: Notiz-Widget soll auch
# nach unten 2 Kacheln nutzen dürfen) - siehe screens/widget_catalog.py::
# ROW_SPAN_LIMITS für dieselbe Begrenzung auf der Geräte-Seite.
DASHBOARD_ROW_SPAN_LIMITS = {"noise_level": 2, "dc_monitor": 2,
                              "todo": 2, "wled_light": 2, "server_status": 2, "news": 2,
                              "bar_chart": 2, "line_chart": 2, "pressure_diff": 2, "gauge": 2,
                              "hub_noise": 2, "hub_motion": 2, "hub_cooling": 2, "hub_energy": 2,
                              "hub_system": 2, "hub_diff": 2, "hub_lgph": 2, "hub_hx": 2,
                              "hub_lgph_values": 2, "hub_hx_values": 2}
HA_TYPE_LABELS = {"ha_entity": "Anzeige (Sensor)", "ha_switch": "Schalter (Home Assistant)"}
# "pressure_diff" ist bewusst NICHT hier drin (siehe CHART_TYPE_LABELS-
# Nutzung unten in _widget_details_html()) - es hat einen festen Aufbau
# (immer Liniendiagramm, Differenzdruck des SensorHubs), also kein
# Diagrammtyp-Auswahlfeld nötig, anders als bar_chart/line_chart.
CHART_TYPE_LABELS = {"bar_chart": "Balkendiagramm", "line_chart": "Liniendiagramm"}
# Dieselben Optionen wie screens/widget_catalog.py::CHART_METRICS/
# CHART_RANGES_S (dupliziert statt importiert, gleicher Grund wie bei
# SPAN_LIMITS oben).
CHART_METRIC_LABELS = {
    "temp_c": "Temperatur", "humidity": "Luftfeuchtigkeit",
    "pressure_hpa": "Luftdruck", "iaq_score": "Gas- bzw. Luftqualität",
}
GAUGE_METRIC_LABELS = {
    "pressure_bar": "Druck (bar)", "temp_c": "Temperatur", "humidity": "Luftfeuchtigkeit",
    "pressure_hpa": "Luftdruck (hPa)", "iaq_score": "Gas- bzw. Luftqualität",
}
# Anlagenwerte des CM4-SensorHubs (Quelle "hubplant", siehe cm4_hub.PLANT_KEYS)
PLANT_SOURCE = "hubplant"
PLANT_METRIC_LABELS = {
    "noise_db": "Lärmpegel (dB)", "hp_bar": "Hochdruck (bar)", "lp_bar": "Niederdruck (bar)",
    "t_evap": "Verdampfung T0 (°C)", "t_cond": "Verflüssigung Tc (°C)",
    "superheat_k": "Überhitzung (K)", "subcooling_k": "Unterkühlung (K)",
    "water_dt_k": "Kaltwasser dT (K)", "deviation_g": "Erschütterung (g)", "power_w": "Leistung (W)",
}


def _ext_source_names(cfg):
    srcs = ((cfg or {}).get("room_sensor", {}) or {}).get("external_sources") or []
    out = []
    for i in range(MAX_EXTERNAL):
        src = srcs[i] if i < len(srcs) else {}
        out.append((src.get("name") or "Extern %d" % (i + 1), bool(src.get("base_url") and src.get("enabled"))))
    return out


def _metric_options(base_labels, selected):
    """Messgrößen-Auswahl mit zwei Gruppen: BME-Werte und Anlagenwerte des
    Hubs. dashboard.js blendet je nach gewählter Quelle die passende ein."""
    return (
        '<optgroup label="Messwerte" data-group="bme">%s</optgroup>'
        '<optgroup label="SensorHub-Anlage" data-group="plant">%s</optgroup>'
    ) % ("".join(_option(k, selected, v) for k, v in base_labels.items()),
         "".join(_option(k, selected, v) for k, v in PLANT_METRIC_LABELS.items()))


GAUGE_COLOR_LABELS = {"blue": "Blau", "red": "Rot", "yellow": "Amber", "green": "Grün"}
CHART_SENSOR_LABELS = {"internal": "Tab5 (eigener BME688)"}
HUB_SOURCE_PREFIX = "hub"
# Gleiche Werte wie cm4_hub.ALARM_DEFAULTS (dupliziert: web_server.py importiert
# keine Geräte-Module direkt, cm4_hub kann beim Seitenaufbau fehlen)
CM4_ALARM_DEFAULTS = {"beep": True, "repeat_min": 0.0, "offline": True, "offline_beep": False,
                      "noise": True, "motion": True,
                      "superheat_min_k": 3.0, "superheat_max_k": 0.0, "hp_max_bar": 0.0, "lp_min_bar": 0.0}


def _hub_configured():
    try:
        hc = (_ws().cfg_load() or {}).get("cm4_hub", {}) or {}
    except Exception:
        return False
    return bool(hc.get("enabled")) and bool((hc.get("base_url") or "").strip())


def _hub_sensor_labels(current=None):
    """Auswahl-Einträge für die Sensoren des CM4-SensorHubs ("hub1".."hub9")
    mit den Namen, die der Hub meldet. Solange noch keine Antwort kam,
    alle 9 Slots."""
    out = {}
    if _ws().cm4_hub is not None:
        for slot, label, used in _ws().cm4_hub.slot_options():
            out["%s%d" % (HUB_SOURCE_PREFIX, slot)] = "SensorHub: %s (Slot %d)" % (label, slot)
    else:
        for slot in range(1, 10):
            out["%s%d" % (HUB_SOURCE_PREFIX, slot)] = "SensorHub Slot %d" % slot
    # Gespeicherte Auswahl immer anbieten, auch wenn der Slot gerade fehlt
    if current and str(current).startswith(HUB_SOURCE_PREFIX) and current not in out:
        out[current] = "SensorHub Slot %s (nicht belegt)" % str(current)[len(HUB_SOURCE_PREFIX):]
    return out


def _chart_sensor_labels(current=None):
    """CHART_SENSOR_LABELS plus die Sensoren des CM4-SensorHubs, sobald
    dieser unter /sensors eingeschaltet ist (oder das Widget schon einen
    Hub-Sensor nutzt)."""
    labels = dict(CHART_SENSOR_LABELS)
    if _hub_configured() or (current and str(current).startswith(HUB_SOURCE_PREFIX)):
        labels.update(_hub_sensor_labels(None if current == PLANT_SOURCE else current))
        labels[PLANT_SOURCE] = "SensorHub: Anlage (Lärm, Kälte, Energie)"
    return labels


def _tile_source_options(cfg, wtype, current=None):
    """Auswahl "Messwerte von" der Klima-/Luftqualitäts-Kachel."""
    out = {"internal": "Tab5 (eigener BME688)"}
    if edition.IS_ONLINE:
        for i, (name, ok) in enumerate(_ext_source_names(cfg)):
            key = "ext%d" % (i + 1)
            if ok or key == current:
                out[key] = "Extern %d: %s%s" % (i + 1, name, "" if ok else " (nicht eingerichtet)")
        if wtype == "climate":
            out["url"] = "Anderes Gerät (eigene Adresse)"
    if edition.IS_HMI and (_hub_configured() or (current and str(current).startswith(HUB_SOURCE_PREFIX))):
        out.update(_hub_sensor_labels(current))
    return out


def _tile_source_label(cfg, sensor):
    """Kurzname einer Quelle für Titel/Vorschau ("Tab5", "Extern 1", "Hub ...")."""
    sensor = sensor or "internal"
    if sensor == "internal":
        return "Tab5"
    if sensor == "url":
        return "anderes Gerät"
    if sensor.startswith("ext"):
        try:
            return _ext_source_names(cfg)[int(sensor[3:]) - 1][0]
        except (ValueError, IndexError):
            return sensor
    if sensor.startswith(HUB_SOURCE_PREFIX):
        label = _hub_sensor_labels(sensor).get(sensor, sensor)
        return label.replace("SensorHub: ", "Hub ")
    return sensor


CHART_RANGE_OPTIONS = [
    (600, "10 Minuten"), (1800, "30 Minuten"), (3600, "1 Stunde"),
    (7200, "2 Stunden"), (14400, "4 Stunden"), (21600, "6 Stunden"),
]   # max. 6 h - mehr Verlauf hält das Tab5 nicht im RAM (sensors/history.py)

# Gruppierung für den /dashboard-Editor (siehe _dashboard_layout_rows_html) -
# auf Nutzerwunsch zurück zu thematischen, aufklappbaren Kategorien statt
# der reinen config.json-Reihenfolge aus Phase B. ha_entity/ha_switch
# laufen weiterhin separat (eigene, freie Titel/Entity-Felder statt eines
# festen Katalog-Eintrags) und bekommen ihre eigene Kategorie ganz unten.
_DASHBOARD_CATEGORIES = {
    "online": [
        ("Uhr & Kalender", ("clock", "calendar")),
        ("News & Finanzen", ("news", "crypto", "stocks", "quote")),
        ("Wetter & Warnungen", ("weather", "air_quality_mirror", "warnings", "elbe_pegel", "ews", "defcon")),
        ("Sensoren (Tab5 & Extern 1/2)",
         ("climate", "air_quality", "acoustic", "equalizer", "noise_level", "env_sensor_mirror")),
        ("Computer, Server & KI", ("pc_status", "server_status", "dc_monitor", "dc_monitor_light")),
        ("Schalter & Licht", ("relay_pair", "wled_light") + HA_WIDGET_TYPES),
        ("Notizen & Bilder", ("compliments", "todo", "logo")),
    ],
    "hmi": [
        ("Uhr, Wetter & Logo", ("clock", "weather", "logo")),
        ("Sensoren (Tab5)",
         ("climate", "air_quality", "acoustic", "equalizer", "noise_level", "acceleration", "env_sensor_mirror")),
        ("Diagramme & Gauges", CHART_WIDGET_TYPES),
        ("Kälte-Diagramme", PLANT_CHART_TYPES),
        ("CM4 SensorHub", tuple(t for t in HUB_WIDGET_TYPES if t not in PLANT_CHART_TYPES)),
        ("KI-Widgets", ("dc_monitor", "dc_monitor_light")),
        ("Atom-Schalter", ("relay_pair",)),
    ],
}
# Kategorien der aktiven Betriebsart (edition.py)
DASHBOARD_CATEGORIES = _DASHBOARD_CATEGORIES[edition.NAME]


def _esc(value):
    """HTML-Escaping fuer JEDEN Wert, der aus der Config/vom Nutzer stammt
    und in HTML-Text oder ein "..."-Attribut eingesetzt wird. Ohne das
    zerstoert z.B. eine Notiz mit Anfuehrungszeichen (Milch "Bio") das
    value-Attribut: der Browser zeigt nur "Milch " an, und das naechste
    Speichern (collectNotes()) schreibt die abgeschnittene Fassung zurueck
    (Datenverlust) - ausserdem Einfallstor fuer XSS."""
    if value is None:
        return ""
    s = value if isinstance(value, str) else str(value)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;").replace("'", "&#39;"))


def _esc_deep(obj):
    """Wie _esc(), aber rekursiv fuer Dicts/Listen (Zahlen/Bools bleiben)."""
    if isinstance(obj, str):
        return _esc(obj)
    if isinstance(obj, list):
        return [_esc_deep(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _esc_deep(v) for k, v in obj.items()}
    return obj


def _json_script(obj):
    """json.dumps fuer die Einbettung in ein <script>-Element: "<", ">" und
    "&" werden als \\u-Escapes geschrieben, damit ein Wert wie "</script>"
    das Element nicht vorzeitig beendet."""
    return json.dumps(obj).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _option(value, selected_value, label):
    sel = "selected" if str(value) == str(selected_value) else ""
    return '<option value="%s" %s>%s</option>' % (_esc(value), sel, _esc(label))


def _position_grid_html(cols, rows, selected):
    """Klick-Raster statt Dropdown/Textfeld für die Widget-Position (Phase
    B - Vorbild oxinon/magic-mirror-3000). Ein
    verstecktes <input> trägt weiterhin den eigentlichen Wert
    ("r{row}-c{col}", wie zuvor beim <select>) - die komplette bestehende
    JS-Logik (saveDashboardLayout(), recomputeSpanOptions(), das
    "change"-Event) bleibt dadurch UNVERÄNDERT, sie liest/schreibt einfach
    weiterhin '.position-select'.value, ob das nun ein <select> oder ein
    <input type="hidden"> ist, macht dafür keinen Unterschied."""
    cells = []
    for r in range(1, rows + 1):
        for c in range(1, cols + 1):
            pos = "r%d-c%d" % (r, c)
            cls = "pos-cell selected" if pos == selected else "pos-cell"
            cells.append('<button type="button" class="%s" data-pos="%s"></button>' % (cls, pos))
    return (
        '<input type="hidden" class="position-select" value="%s">'
        '<div class="pos-grid" style="grid-template-columns:repeat(%d, 20px);" data-cols="%d" data-rows="%d">%s</div>'
    ) % (selected, cols, cols, rows, "".join(cells))


# ---------------------------------------------------------------------------
# Gemeinsames CSS/Grundgerüst für alle Seiten - dunkles Theme, Cards,
# metric-grid, Layout-Editor-Zeilen. Jede Seite bettet ihren eigenen Body
# über __BODY__ ein. Kopfzeile jetzt mit einer kleinen 3-Punkt-Navigation
# (Start/Dashboard/System) statt nur einem Zurück-Pfeil, seit es keine
# Index-Liste mit vielen einzelnen Dashboard-Seiten mehr gibt.
# ---------------------------------------------------------------------------
MAX_EXTERNAL = edition.MAX_EXTERNAL   # externe Messgeräte (Extern 1/2)

# Linien-Icons der oxinon-Designvorlage (aus static/icons.js) für Menü und Seitenliste
_MENU_ICONS = {
    "language": "<path d=\"M4 5h9M8.5 3v2M6 5c.6 3.2 2.7 6 6 7.5M11 5c-.8 3.7-3.4 6.9-7 8.5\"/><path d=\"M13 21l4-9 4 9M14.4 18h5.2\"/>",
    "palette": "<path d=\"M12 3.5a8.5 8.5 0 1 0 0 17c1.2 0 1.8-.9 1.4-1.9-.4-1 .2-2 1.3-2h2.1A3.7 3.7 0 0 0 20.5 13 9 9 0 0 0 12 3.5z\"/><circle cx=\"7.5\" cy=\"11\" r=\"1.1\"/><circle cx=\"10.5\" cy=\"7.5\" r=\"1.1\"/><circle cx=\"15\" cy=\"7.8\" r=\"1.1\"/>",
    "home": "<path d=\"M4 11l8-6.5 8 6.5\"/><path d=\"M6 9.5V20h12V9.5\"/><path d=\"M10 20v-5h4v5\"/>",
    "thermometer": "<path d=\"M10 14.5V5a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0z\"/><path d=\"M12 9v7.5\"/>",
    "dashboard": "<rect x=\"3.5\" y=\"3.5\" width=\"7\" height=\"7\" rx=\"1.2\"/><rect x=\"13.5\" y=\"3.5\" width=\"7\" height=\"4.5\" rx=\"1.2\"/><rect x=\"13.5\" y=\"11\" width=\"7\" height=\"9.5\" rx=\"1.2\"/><rect x=\"3.5\" y=\"13.5\" width=\"7\" height=\"7\" rx=\"1.2\"/>",
    "plug": "<path d=\"M9 3.5V8M15 3.5V8\"/><path d=\"M6.5 8h11v3a5.5 5.5 0 0 1-11 0z\"/><path d=\"M12 16.5v4\"/>",
    "document": "<path d=\"M7 3h7l4 4v14H7z\"/><path d=\"M14 3v4h4\"/><path d=\"M9.5 12h6M9.5 15.5h6\"/>",
    "snowflake": "<path d=\"M12 3v18M4.2 7.5l15.6 9M4.2 16.5l15.6-9\"/><path d=\"M9.6 4.6L12 6.6l2.4-2M9.6 19.4L12 17.4l2.4 2\"/><path d=\"M4.4 10.6l3-.9-.5-3.1M19.6 13.4l-3 .9.5 3.1M4.4 13.4l3 .9-.5 3.1M19.6 10.6l-3-.9.5-3.1\"/>",
    "settings": "<circle cx=\"12\" cy=\"12\" r=\"3\"/><path d=\"M12 3v2.4M12 18.6V21M3 12h2.4M18.6 12H21M5.6 5.6l1.7 1.7M16.7 16.7l1.7 1.7M5.6 18.4l1.7-1.7M16.7 7.3l1.7-1.7\"/><circle cx=\"12\" cy=\"12\" r=\"6.6\"/>",
    "braces": "<path d=\"M9 4.5H8a2 2 0 0 0-2 2V10l-2 2 2 2v3.5a2 2 0 0 0 2 2h1\"/><path d=\"M15 4.5h1a2 2 0 0 1 2 2V10l2 2-2 2v3.5a2 2 0 0 1-2 2h-1\"/>",
    "globe": "<circle cx=\"12\" cy=\"12\" r=\"8.5\"/><path d=\"M3.5 12h17M12 3.5c2.5 2.6 2.5 14.4 0 17M12 3.5c-2.5 2.6-2.5 14.4 0 17\"/>",
}


def _svg(name):
    return '<svg viewBox="0 0 24 24" aria-hidden="true">%s</svg>' % _MENU_ICONS.get(name, "")


PAGE_SHELL = """<!DOCTYPE html>
<html lang="de" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="icon" type="image/png" href="/static/logo.png">
<!-- 1. Hell/Dunkel (Browser) und Farbschema (Einstellung des Tab5) sofort setzen, damit nichts aufblitzt -->
<script src="/ui.js"></script>
<!-- 2. Sprache der Web-UI (Deutsch im HTML, Englisch aus /static/en.js) -->
<script src="/static/i18n.js?v=1"></script>
__CHART_JS_TAG__
<!-- 3. Design: oxinon-Designvorlage + Tab5-Seitenelemente -->
<link rel="stylesheet" href="/static/layout.css?v=2">
<link rel="stylesheet" href="/static/components.css?v=1">
<link rel="stylesheet" href="/static/style.css?v=22">
<script src="/static/icons.js?v=1"></script>
</head>
<body>
<!-- Kopfzeile: Logo + Titel + Burger-Menü -->
<header class="brand">
  <a href="/" class="brand-home" aria-label="Zur Startseite">
    <img src="/static/logo.png" alt="">
    <div class="brand-text">
      <div class="title">__BRAND_TITLE__</div>
      <div class="domain">oxinon.com</div>
    </div>
  </a>
  <button type="button" class="menu-btn" aria-label="Menü öffnen" aria-controls="menuPanel" aria-expanded="false" onclick="toggleMenu()">
    <span class="menu-icon"><span></span><span></span><span></span></span>
  </button>
</header>

<!-- Seitenpanel (Burger-Menü) -->
<div class="settings-overlay" id="menuOverlay" onclick="closeMenu()"></div>
<aside class="settings-panel" id="menuPanel" aria-label="Menü">
  <div class="settings-header">
    <span>Menü</span>
    <button type="button" class="settings-close" onclick="closeMenu()" aria-label="Schließen">&#10005;</button>
  </div>
  <div class="settings-body">
    <div class="settings-section-label">Einstellungen</div>
    <div class="settings-row setting">
      <span class="settings-row-icon">__ICON_language__</span>
      <span class="settings-row-text">Sprache</span>
      <select class="lang-sel" id="langSel" aria-label="Sprache" onchange="setLang(this.value)" data-noi18n>
        <option value="de" lang="de">Deutsch</option>
        <option value="en" lang="en">English</option>
      </select>
    </div>
    <div class="settings-row setting">
      <span class="settings-row-icon">__ICON_palette__</span>
      <span class="settings-row-text">Farbschema</span>
      <span class="opt-group" role="group" aria-label="Farbschema">
        <button type="button" data-set-accent="blue" onclick="setAccent('blue')"><i class="swatch blue"></i><span>Blau</span></button>
        <button type="button" data-set-accent="red" onclick="setAccent('red')"><i class="swatch red"></i><span>Rot</span></button>
      </span>
    </div>
    <button type="button" class="settings-row" onclick="toggleDarkMode()">
      <span class="settings-row-icon" id="themeIcon"></span>
      <span class="settings-row-text">Dunkelmodus</span>
      <span class="settings-row-badge" id="themeStateLabel">An</span>
    </button>

    <hr class="settings-divider">
    <div class="settings-section-label">Seiten</div>
    __MENU_ROWS__

    <hr class="settings-divider">
    <div class="settings-section-label">Info</div>
    <a href="/api/all" target="_blank" class="settings-row">
      <span class="settings-row-icon">__ICON_braces__</span>
      <span class="settings-row-text"><span>Alle Daten (JSON)</span><span class="settings-row-sub">Messwerte, Verlauf, Zustand für Automatisierung und KI</span></span>
      <span class="settings-row-arrow">&#8599;</span>
    </a>
    <a href="https://oxinon.com" target="_blank" rel="noopener" class="settings-row">
      <span class="settings-row-icon">__ICON_globe__</span>
      <span class="settings-row-text">oxinon.com</span>
      <span class="settings-row-arrow">&#8599;</span>
    </a>
  </div>
  <div class="settings-footer">&copy; 2026 oxinon.com</div>
</aside>

<!-- Inhalt: eine Hauptcard mit Panels -->
<main class="container">
<div class="card stack">
  <div class="page-head">
    <div>
      <h2>__HEADING__</h2>
      <p class="sub">__EDITION_TITLE__ &middot; Web-UI</p>
    </div>
    <div class="pills">
      <span id="hdr-wifi" class="pill"><i>&middot;</i>WLAN</span>
      <span id="hdr-load" class="pill"><i>&middot;</i>Auslastung</span>
    </div>
  </div>
<script>
window.CSRF_TOKEN = "__CSRF_TOKEN__";
</script>
<script src="/static/csrf.js?v=5"></script>
<div class="wrap">
__BODY__
</div>
</div>
</main>
<script src="/static/shell.js?v=1"></script>
</body></html>"""

for _n in ("language", "palette", "braces", "globe"):
    PAGE_SHELL = PAGE_SHELL.replace("__ICON_%s__" % _n, _svg(_n))

# Seiten der Web-UI: (Schlüssel, Pfad, Icon, Name, Unterzeile) - Burger-Menü
_NAV_PAGES = (
    ("start", "/", "home", "Start", "Was das Tab5 gerade anzeigt"),
    ("sensors", "/sensors", "thermometer", "Sensoren", "Live-Werte, Quellen, Kalibrierung"),
    ("dashboard", "/dashboard", "dashboard", "Dashboard", "Kacheln, Layout, Anzeige"),
    ("switches", "/switches", "plug", "Schalter", "Atom-Relais"),
    ("notes", "/notes", "document", "Notizen", "Notizen und Aufgaben"),                # nur online
    ("kaelte", "/kaelte", "snowflake", "Kälte", "Kältekreis im log-p-h-Diagramm"),  # nur hmi
    ("system", "/system", "settings", "System", "WLAN, Netzwerk, Betriebsart"),
)


def _nav_html(active):
    """Menüzeilen der aktiven Betriebsart (die aktive Seite ist markiert)."""
    rows = []
    for key, href, icon, name, sub in _NAV_PAGES:
        if (key == "notes" and not edition.IS_ONLINE) or (key == "kaelte" and not edition.IS_HMI):
            continue
        cur = key == active
        rows.append('<a href="%s" class="settings-row%s><span class="settings-row-icon">%s</span>'
                    '<span class="settings-row-text"><span>%s</span><span class="settings-row-sub">%s</span></span>'
                    '<span class="settings-row-arrow">&#8250;</span></a>'
                    % (href, ' active" aria-current="page"' if cur else '"', _svg(icon), name, sub))
    return "\n    ".join(rows)


def _shell(title, body, active, needs_chart=False):
    # Überschrift in der Kopfzeile ohne das "Tab5 - "-Präfix (steht schon im
    # Logo-Kürzel/der Unterzeile), der <title> des Browser-Tabs behält es.
    heading = title[7:] if title.startswith("Tab5 - ") else title
    html = PAGE_SHELL.replace("__TITLE__", _esc(title)).replace("__HEADING__", _esc(heading))
    html = html.replace("__EDITION_TITLE__", _esc(edition.TITLE))
    html = html.replace("__BODY__", body)
    html = html.replace("__CSRF_TOKEN__", _ws().CSRF_TOKEN)
    # Chart.js (Optimierungs-Backlog Punkt 1) wird jetzt
    # LOKAL ausgeliefert (siehe "/static/chart.min.js"-Route) statt von
    # cdnjs.cloudflare.com - macht das Projekt offline-fähig UND spart auf
    # jeder Seite, die es gar nicht braucht (alle außer /sensors), einen
    # ~200KB-Download, der vorher unbedingt auf JEDER Seite mitgeladen
    # wurde, egal ob dort überhaupt ein <canvas> existierte.
    html = html.replace(
        "__CHART_JS_TAG__",
        '<script src="/static/chart.min.js?v=3"></script>' if needs_chart else "")
    html = html.replace("__MENU_ROWS__", _nav_html(active))
    html = html.replace("__BRAND_TITLE__", _esc(edition.TITLE.upper()))
    return html


# ---------------------------------------------------------------------------
# Sensor-Seite - Live-Werte (Tab5 und, je nach Betriebsart, Extern 1/2 bzw.
# CM4 SensorHub), Adressen der Quellen, IAQ-/Mikrofon-Kalibrierung und Daten-API.
# ---------------------------------------------------------------------------
def _sensors_page_html(cfg):
    return _shell("Tab5 - Sensor-Dashboard", _build_sensors_body(cfg), "sensors")


# ---------------------------------------------------------------------------
# Start-Seite: "Live-Spiegel" des gerade aktiven Dashboards - gleiche
# Anordnung, Live-Werte aus /api/status, /api/widget-snapshot (Online-
# Widgets), /api/cm4-hub-status (SensorHub) bzw. direkt aus der Config.
# ---------------------------------------------------------------------------
# Typen, die aus get_widget_snapshot() (siehe main.py/widget_catalog.py)
# bedient werden, per data-id (Widget-id) statt data-type zugeordnet.
SNAPSHOT_TYPES = ("weather", "news", "crypto", "stocks", "quote", "calendar",
                  "warnings", "air_quality_mirror", "elbe_pegel", "ews",
                  "defcon", "server_status", "pc_status", "dc_monitor", "dc_monitor_light")
# Typen mit Live-Werten direkt aus main.py-Funktionen (kein Snapshot nötig).
MIRROR_DIRECT_TYPES = ("climate", "air_quality", "acoustic", "noise_level", "acceleration",
                       "climate_ext", "env_sensor_mirror")
# Typen, deren Inhalt schon beim Rendern aus der Config feststeht (siehe
# _mirror_grid_html() - "items" ist in config.json schon vorhanden, kein
# Abruf/Snapshot nötig).
MIRROR_CONFIG_TYPES = ("compliments", "todo")


def _mirror_grid_html(cfg):
    # Multi-Dashboard-Feature - der Live-Spiegel zeigt
    # immer das Profil, das gerade AM GERÄT aktiv ist (nicht zwangsläufig
    # "das erste") - dieselbe Logik wie main.py::_get_active_dashboard_
    # profile(), hier auf der Web-Seite dupliziert statt importiert (kein
    # main.py-Import in web_server.py, siehe Modul-Docstring: bewusst
    # unabhängige Kontrollebene).
    profiles = cfg.get("screens", {}).get("dashboards", [])
    active_id = cfg.get("screens", {}).get("active_dashboard_id")
    screen_cfg = next((p for p in profiles if p.get("id") == active_id),
                       profiles[0] if profiles else {})
    # Layout der Ausrichtung, mit der das Gerät gerade läuft (quer/hochkant)
    screen_cfg = layout_view.effective_profile(screen_cfg, _running_orientation(cfg))
    grid = screen_cfg.get("grid", {"cols": 4, "rows": 3})
    cols, rows = grid["cols"], grid["rows"]
    widgets = [w for w in screen_cfg.get("widgets", []) if w.get("enabled", True)]

    tiles = []
    for w in widgets:
        wtype = w.get("type")
        wid = w.get("id", "")
        row, col = (int(p) for p in w.get("position", "r1-c1").replace("r", "").split("-c"))
        col_span = min(w.get("col_span", 1), DASHBOARD_SPAN_LIMITS.get(wtype, 1), cols - col + 1)
        row_span = min(w.get("row_span", 1), DASHBOARD_ROW_SPAN_LIMITS.get(wtype, 1), rows - row + 1)

        is_ha = wtype in ("ha_entity", "ha_switch")
        if is_ha:
            title = w.get("title") or HA_TYPE_LABELS.get(wtype, wtype)
        elif wtype == "relay_pair":
            title = _atom_board_name(cfg, w.get("board_index", 0))
        else:
            # Eigener Titel (z. B. umbenanntes DC-Monitor-Widget) hat Vorrang vor dem Katalognamen
            title = (w.get("title") or "").strip() or DASHBOARD_WIDGET_LABELS.get(wtype, wtype)

        data_attrs = 'data-type="%s" data-id="%s"' % (_esc(wtype), _esc(wid))
        if wtype in ("climate", "air_quality"):
            sensor = w.get("sensor") or "internal"
            data_attrs += ' data-sensor="%s"' % _esc(sensor)
            if not (w.get("title") or "").strip():
                title = "%s - %s" % (title, _tile_source_label(cfg, sensor))
        if wtype in ("ha_entity", "ha_switch"):
            data_attrs += ' data-entity="%s"' % _esc(w.get("entity_id", ""))
        if wtype == "relay_pair":
            data_attrs += ' data-board="%d"' % w.get("board_index", 0)

        if wtype == "relay_pair":
            labels = w.get("labels") or ["Relais 1", "Relais 2"]
            content = '<div class="mirror-value" data-relay="1">%s: lädt...</div><div class="mirror-value" data-relay="2">%s: lädt...</div>' % (
                _esc(labels[0] if len(labels) > 0 else "Relais 1"), _esc(labels[1] if len(labels) > 1 else "Relais 2"))
        elif wtype == "compliments":
            items = [i for i in (w.get("items") or []) if i]
            content = ('<div class="mirror-value">%s</div>' % _esc(items[0])) if items else \
                '<div class="mirror-value hint">Keine Komplimente konfiguriert.</div>'
        elif wtype == "todo":
            items = w.get("items") or []
            open_count = sum(1 for i in items if not i.get("done"))
            content = '<div class="mirror-value">%d offen / %d gesamt</div>' % (open_count, len(items))
        elif wtype == "clock":
            content = '<div class="mirror-value mirror-clock">--:--</div>'
        elif wtype == "logo":
            content = '<div class="mirror-value hint">Bild-Vorschau noch nicht verdrahtet - siehe Tab5.</div>'
        elif wtype in MIRROR_DIRECT_TYPES or wtype in SNAPSHOT_TYPES or is_ha or wtype in HUB_WIDGET_TYPES:
            content = '<div class="mirror-value">lädt...</div>'
        else:
            content = '<div class="mirror-value hint">Live-Vorschau für diesen Typ noch nicht verdrahtet - siehe Tab5.</div>'

        tiles.append(
            '<div class="mirror-tile" style="grid-column:%d/span %d;grid-row:%d/span %d;" %s>'
            '<div class="mirror-title">%s</div>%s</div>'
            # <wbr> nach "/" - lange Titel wie "Klima (Temperatur/Feuchte/Druck)"
            # brechen so an sinnvoller Stelle statt mitten im Wort um.
            % (col, col_span, row, row_span, data_attrs, _esc(title).replace("/", "/<wbr>"), content)
        )

    return (
        '<div class="mirror-grid" style="grid-template-columns:repeat(%d, 1fr);">%s</div>'
        % (cols, "".join(tiles))
    )


def _start_page_html(cfg):
    # Multi-Dashboard-Feature - Titel/Hinweistext
    # nennen das gerade gespiegelte (=aktive) Profil, damit auf einen
    # Blick klar ist, WELCHES der beiden Dashboards man hier sieht.
    profiles = cfg.get("screens", {}).get("dashboards", [])
    active_id = cfg.get("screens", {}).get("active_dashboard_id")
    active_profile = next((p for p in profiles if p.get("id") == active_id),
                           profiles[0] if profiles else {"name": "Dashboard"})
    body = START_MIRROR_BODY.replace("__MIRROR_GRID__", _mirror_grid_html(cfg))
    body = body.replace("__SNAPSHOT_TYPES_JSON__", _json_script(list(SNAPSHOT_TYPES)))
    body = body.replace("__MODE__", edition.NAME)
    body = body.replace("__ACTIVE_PROFILE_NAME__", _esc(active_profile.get("name", "Dashboard")))
    return _shell("Tab5 - %s" % active_profile.get("name", "Dashboard-Spiegel"), body, "start")


START_MIRROR_BODY = """
<div class="card">
  <h2><span>Was das Tab5 gerade anzeigt</span> (<span>__ACTIVE_PROFILE_NAME__</span>)</h2>
  <div class="hint">Live-Spiegel des gerade AKTIVEN Dashboard-Profils - Position/Breite
  wie auf dem Gerät, nur aktive Kacheln, mit Live-Werten für praktisch
  alle Typen (Ausnahmen: Uhr zeigt die Browser-Zeit, Logo-Bilder noch
  nicht verdrahtet).
  Anderes Profil aktivieren, Einstellungen &amp; Layout bearbeiten: <a href="/dashboard">Dashboard-Editor</a>,
  Sensor-Grafiken &amp; -Einstellungen: <a href="/sensors">Sensor-Dashboard</a>.</div>
  __MIRROR_GRID__
</div>

<script>
window.PAGE_DATA = {snapshotTypes: __SNAPSHOT_TYPES_JSON__, mode: "__MODE__"};
</script>
<script src="/static/start.js?v=14"></script>
"""


def _build_sensors_body(cfg):
    rs = cfg["room_sensor"]
    iaq_mode = cfg.get("iaq", {}).get("baseline_mode", "fixed")
    offsets = rs.get("offsets", {})
    hub_on = bool(cfg.get("sensor_hub", {}).get("enabled"))
    external_sources = [s for s in rs.get("external_sources", [])[:MAX_EXTERNAL] if s.get("base_url") or hub_on]

    iaq_mode_options = "".join(_option(m, iaq_mode, label) for m, label in IAQ_MODE_LABELS.items())

    # Für jede konfigurierte externe Quelle: eine eigene Chart.js-Farbe
    # (Blauton-Abstufung, analog zur Farbabstufung im Tab5-eigenen
    # sensor_history_screen.py::_blend_white()) UND ein eigener
    # <div>-Platzhalter für die Live-Werte-Karte - beides wird per JS
    # (EXTERNAL_SOURCES, siehe unten) dynamisch erzeugt, nicht mehr fest
    # im HTML verdrahtet.
    external_sources_json = _json_script([
        {"name": s.get("name") or "Extern %d" % (i + 1)}
        for i, s in enumerate(external_sources)
    ])

    # Bearbeitbare Rohliste (max. 2, siehe config.py DEFAULTS
    # "room_sensor.external_sources") fürs Formular weiter unten - ANDERS
    # als external_sources oben (das ist nur die GEFILTERTE Liste für die
    # Live-Werte-Anzeige) werden hier auch leere/deaktivierte Slots
    # gebraucht, damit das Formular immer genau 2 Zeilen zeigt.
    raw_sources = list(rs.get("external_sources") or [])[:MAX_EXTERNAL]
    while len(raw_sources) < MAX_EXTERNAL:
        raw_sources.append({})
    ext_fields = {}
    for i, s in enumerate(raw_sources, start=1):
        ext_fields["__EXT%d_NAME__" % i] = _esc(s.get("name") or "Extern %d" % i)
        ext_fields["__EXT%d_BASE_URL__" % i] = _esc(s.get("base_url") or "")
        ext_fields["__EXT%d_ENABLED_CHECKED__" % i] = "checked" if s.get("enabled") else ""

    body = SENSORS_BODY
    # Teile der Betriebsart (online: Extern 1/2, hmi: CM4 SensorHub) zuerst
    # einsetzen - sie enthalten selbst Platzhalter, die unten ersetzt werden.
    mode = "ONLINE" if edition.IS_ONLINE else "HMI"
    for part in ("LIVE", "SOURCES", "API"):
        body = body.replace("__SENSORS_%s_MODE__" % part, globals()["SENSORS_%s_%s" % (part, mode)])
    body = body.replace("__IAQ_MODE_OPTIONS__", iaq_mode_options)
    body = body.replace("__OFFSET_TEMP__", str(offsets.get("temp_c", 0.0)))
    body = body.replace("__OFFSET_HUMIDITY__", str(offsets.get("humidity", 0.0)))
    body = body.replace("__OFFSET_PRESSURE__", str(offsets.get("pressure_hpa", 0.0)))
    body = body.replace("__EXTERNAL_SOURCES_JSON__", external_sources_json)
    body = body.replace("__MODE__", edition.NAME)
    for placeholder, value in ext_fields.items():
        body = body.replace(placeholder, value)
    hc = cfg.get("cm4_hub", {}) or {}
    body = body.replace("__CM4_ENABLED_CHECKED__", "checked" if hc.get("enabled") else "")
    body = body.replace("__CM4_BASE_URL__", _esc(hc.get("base_url") or ""))
    body = body.replace("__CM4_POLL__", str(hc.get("poll_interval_s", 10)))
    al = dict(CM4_ALARM_DEFAULTS)
    al.update(hc.get("alarms") or {})
    for key, ph in (("beep", "BEEP"), ("offline_beep", "OFFLINE_BEEP"), ("offline", "OFFLINE"),
                    ("noise", "NOISE"), ("motion", "MOTION")):
        body = body.replace("__CM4_AL_%s__" % ph, "checked" if al.get(key) else "")
    for key, ph in (("superheat_min_k", "SH_MIN"), ("superheat_max_k", "SH_MAX"), ("hp_max_bar", "HP_MAX"),
                    ("lp_min_bar", "LP_MIN"), ("repeat_min", "REPEAT")):
        body = body.replace("__CM4_AL_%s__" % ph, "%g" % float(al.get(key) or 0))
    return body


SENSORS_BODY = """
<nav class="section-nav">
  <a href="#live">Live-Werte</a><a href="#quellen">Quellen</a><a href="#kalibrierung">Kalibrierung</a><a href="#api">Daten-API</a>
</nav>

<h2 class="page-section" id="live">Live-Werte</h2>
<div class="card">
  <div id="live-local">lade...</div>
__SENSORS_LIVE_MODE__</div>

<h2 class="page-section" id="quellen">Quellen</h2>
<div class="card">
__SENSORS_SOURCES_MODE__</div>

<h2 class="page-section" id="kalibrierung">Kalibrierung</h2>
<div class="card">
  <h2>Tab5-Sensor (BME688)</h2>
  <div class="row">
    <div><label>IAQ-Baseline</label><select id="iaq-mode-select">__IAQ_MODE_OPTIONS__</select></div>
  </div>
  <div class="hint">IAQ "Fest": einmalige Kalibrierung aus den ersten Messungen nach dem Boot.
  "Rollierend": die Baseline passt sich laufend an.</div>
  <div class="metric-grid" style="margin-top:12px;"><div class="metric"><div class="label">Kalibrierungs-Konfidenz</div>
  <div class="value" id="iaq-confidence">-</div></div></div>
  <h3 class="sub-head">Korrekturwerte</h3>
  <div class="hint">Werden zum Rohwert addiert, z.B. gegen die Eigenwärme des Gehäuses. Wirken sofort.</div>
  <div class="row">
    <div><label>Temperatur (°C)</label><input type="number" step="0.1" id="offset-temp" value="__OFFSET_TEMP__"></div>
    <div><label>Feuchte (%)</label><input type="number" step="0.1" id="offset-humidity" value="__OFFSET_HUMIDITY__"></div>
    <div><label>Luftdruck (hPa)</label><input type="number" step="0.1" id="offset-pressure" value="__OFFSET_PRESSURE__"></div>
  </div>
  <div class="btn-row">
    <button onclick="saveSettings(); saveSensorOffsets();">Speichern</button>
    <button class="secondary" onclick="recalibrate()">IAQ jetzt neu kalibrieren</button>
  </div>
  <div class="hint">Neu kalibrieren am besten direkt nach dem Lüften.</div>
  <div id="save-status" class="save-status"></div>
  <div id="iaq-save-status" class="save-status" hidden></div>
  <div id="offsets-save-status" class="save-status"></div>
  <div id="recalibrate-status" class="save-status"></div>
</div>
<div class="card">
  <h2>Mikrofon (Pegel und Kalibrierung)</h2>
  <div id="noise-status">lade...</div>
  <div class="row">
    <div><label>Kalibrier-Offset (dB)</label><input type="number" step="0.1" id="noise-cal"></div>
    <div><label>Referenzpegel jetzt (dB)</label><input type="number" step="0.1" id="noise-ref"></div>
  </div>
  <div class="hint">Mit einem Messgerät oder einer Handy-App daneben den aktuellen Pegel ablesen,
  als Referenzpegel eintragen und "Abgleichen" drücken - der Offset wird so angepasst, dass das
  Tab5 denselben Wert zeigt (gilt für alle Lärm-Widgets).</div>
  <div class="btn-row">
    <button onclick="extrasSave('noise-save-status')">Speichern</button>
    <button class="secondary" onclick="extrasCalibrate()">Abgleichen</button>
    <button class="secondary" onclick="extrasPost('/api/noise-reset', {what: 'peak'}, 'noise-save-status')">Spitzenwert zurücksetzen</button>
  </div>
  <div id="noise-save-status" class="save-status"></div>
</div>

<h2 class="page-section" id="api">Daten-API</h2>
<div class="card">
  <h2>Daten-API (/api/data)</h2>
  <div class="hint">Alle Messwerte in einem Aufruf, im gleichen JSON-Format wie früher der Core2 SensorHub
__SENSORS_API_MODE__  <code>/api/data?since=&lt;seq&gt;&amp;wait=25</code> antwortet erst, wenn neue Messwerte da sind.</div>
  <label class="layout-checkbox"><input type="checkbox" id="api-public">/api/data ohne Web-UI-Passwort erlauben (nur Messwerte)</label>
  <div class="btn-row">
    <button onclick="extrasSave('api-save-status')">Speichern</button>
  </div>
  <div id="api-save-status" class="save-status"></div>
</div>

<div class="hint">Rohdaten: <a href="/api/data">Daten-API (JSON)</a> &middot; <a href="/api/status">Aktuelle Messwerte (JSON)</a> &middot; <a href="/api/all">Alle Daten (JSON)</a></div>

<script>
window.PAGE_DATA = {externalSources: __EXTERNAL_SOURCES_JSON__, mode: "__MODE__"};
</script>
<script src="/static/sensors.js?v=17"></script>
"""

# Teile der Sensor-Seite je Betriebsart (siehe _sensors_page_html())
SENSORS_LIVE_ONLINE = """  <div id="live-external"></div>
"""
SENSORS_LIVE_HMI = """  <h3 class="sub-head">CM4 SensorHub</h3>
  <div id="cm4-status">lade...</div>
"""
SENSORS_SOURCES_ONLINE = """  <h2>Externe Messgeräte (Extern 1 und 2)</h2>
  <div class="hint">NanoC6, Atom o.ä. mit <code>/api/status</code>. Sie erscheinen bei den Live-Werten und sind
  in Klima- und Luftqualitäts-Kacheln als Quelle "Extern 1/2" wählbar.
  Änderungen wirken nach dem Speichern ohne Neustart (erste Werte nach bis zu 20 s).</div>
  <table class="ext-table">
    <thead><tr><th>#</th><th>Name</th><th>Adresse</th><th>an</th></tr></thead>
    <tbody>
      <tr>
        <td class="ext-num">1</td>
        <td><input type="text" id="ext1-name" value="__EXT1_NAME__"></td>
        <td><input type="text" id="ext1-base-url" value="__EXT1_BASE_URL__" placeholder="http://192.168.4.2"></td>
        <td class="ext-on"><input type="checkbox" id="ext1-enabled" __EXT1_ENABLED_CHECKED__ aria-label="Extern 1 aktiviert"></td>
      </tr>
      <tr>
        <td class="ext-num">2</td>
        <td><input type="text" id="ext2-name" value="__EXT2_NAME__"></td>
        <td><input type="text" id="ext2-base-url" value="__EXT2_BASE_URL__" placeholder="http://192.168.4.3"></td>
        <td class="ext-on"><input type="checkbox" id="ext2-enabled" __EXT2_ENABLED_CHECKED__ aria-label="Extern 2 aktiviert"></td>
      </tr>
    </tbody>
  </table>
  <button onclick="saveExternalSources()">Speichern</button>
  <div id="external-sources-save-status" class="save-status"></div>
"""
SENSORS_SOURCES_HMI = """  <h2>CM4 SensorHub</h2>
  <div class="hint">Liefert unter <code>/api/data</code> bis zu 9 BME688-Sensoren, Differenzdruck, Lärm,
  Erschütterung, Kälteanlage und Energie. Die Sensoren sind im <a href="/dashboard">Dashboard-Editor</a>
  als Quelle "SensorHub: ..." wählbar, dazu gibt es eigene SensorHub-Kacheln. Wirkt ohne Neustart.</div>
  <label class="layout-checkbox"><input type="checkbox" id="cm4-enabled" __CM4_ENABLED_CHECKED__>Aktiviert</label>
  <div class="row">
    <div><label>Adresse (z.B. http://192.168.1.105 oder komplette URL)</label>
    <input type="text" id="cm4-base-url" value="__CM4_BASE_URL__" placeholder="http://192.168.1.105"></div>
    <div><label>Abfrage alle (s)</label>
    <input type="number" id="cm4-poll" min="3" max="300" step="1" value="__CM4_POLL__"></div>
  </div>
  <div class="hint">Nur die Adresse eingetragen: abgefragt wird <code>&lt;Adresse&gt;/api/data</code>.
  Den aktuellen Stand siehst du oben bei den Live-Werten.</div>

  <h3 class="sub-head">Alarme</h3>
  <div class="hint">Ein aktiver Alarm zeigt in der Statusleiste des Tab5 ein Warnsymbol (rot = kritisch,
  amber = Warnung) und piept beim Auftreten - "Hub offline" nur, wenn "Ton auch bei Hub offline" angehakt
  ist. Grenzwert 0 = diese Prüfung aus.</div>
  <div class="check-row">
    <label class="layout-checkbox"><input type="checkbox" id="cm4-al-beep" __CM4_AL_BEEP__>Ton</label>
    <label class="layout-checkbox"><input type="checkbox" id="cm4-al-offline" __CM4_AL_OFFLINE__>Hub offline</label>
    <label class="layout-checkbox"><input type="checkbox" id="cm4-al-offline-beep" __CM4_AL_OFFLINE_BEEP__>Ton auch bei "Hub offline"</label>
    <label class="layout-checkbox"><input type="checkbox" id="cm4-al-noise" __CM4_AL_NOISE__>Lärm über Alarmschwelle des Hubs</label>
    <label class="layout-checkbox"><input type="checkbox" id="cm4-al-motion" __CM4_AL_MOTION__>Erschütterung</label>
  </div>
  <div class="row">
    <div><label>Überhitzung min. (K)</label><input type="number" step="0.1" min="0" id="cm4-al-sh-min" value="__CM4_AL_SH_MIN__"></div>
    <div><label>Überhitzung max. (K)</label><input type="number" step="0.1" min="0" id="cm4-al-sh-max" value="__CM4_AL_SH_MAX__"></div>
    <div><label>Hochdruck max. (bar)</label><input type="number" step="0.1" min="0" id="cm4-al-hp-max" value="__CM4_AL_HP_MAX__"></div>
    <div><label>Niederdruck min. (bar)</label><input type="number" step="0.1" min="0" id="cm4-al-lp-min" value="__CM4_AL_LP_MIN__"></div>
    <div><label>Erinnern alle (min, 0 = nur einmal)</label><input type="number" step="1" min="0" id="cm4-al-repeat" value="__CM4_AL_REPEAT__"></div>
  </div>
  <button onclick="saveCm4Hub()">Speichern</button>
  <div id="cm4-save-status" class="save-status"></div>
"""
SENSORS_API_ONLINE = """  (Schema "core2-sensorhub.data/1"): Extern 1/2, Differenzdruck Extern 1 - Extern 2 und das Mikrofon
  des Tab5 - z.B. für einen Tracker, der die Werte regelmäßig abholt. Long-Poll:
"""
SENSORS_API_HMI = """  (Schema "core2-sensorhub.data/1"): Mikrofon und Beschleunigung des Tab5 - z.B. für einen Tracker, der die Werte regelmäßig abholt. Long-Poll:
"""


# ---------------------------------------------------------------------------
# Dashboard-Seite - EIN Kachel-Layout-Editor für ALLE Widgets des einen
# Tab5-Dashboards (siehe screens/dashboard.py/config.py "screens.dashboard").
# Ersetzt die früheren drei getrennten Seiten /environment, /room_dashboard,
# /magic_mirror.
# ---------------------------------------------------------------------------
def _secret_placeholder(value, default=""):
    """Platzhaltertext fuer ein geheimes Eingabefeld: der Wert selbst wird nie
    ausgeliefert (weder als value noch im data-widget-JSON)."""
    if value:
        return "•••• gespeichert - leer lassen = unverändert, - = löschen"
    return default


def _meter_names_value(sel):
    if isinstance(sel, (list, tuple)):
        sel = ", ".join(str(s) for s in sel)
    return sel or ""     # w ist in _widget_details_html schon escaped


def _hub_meter_hint():
    """Namen der Energiezähler, die der SensorHub gerade meldet."""
    hub = getattr(_ws(), "cm4_hub", None)
    try:
        energy = hub.section("energy") if hub is not None else {}
    except Exception:
        energy = {}
    names = [m.get("name") for m in (energy.get("meters") or []) if m.get("name")]
    if not names:
        return "Der SensorHub meldet gerade keine Energiezähler."
    return "Zähler am SensorHub: " + ", ".join("<code>%s</code>" % _esc(n) for n in names) + "."


def _widget_details_html(w):
    """Zusätzliche, typspezifische Einstellungsfelder unterhalb der
    Position/Breite/Ein-Aus-Zeile - z.B. RSS-Quellen bei News, Standort
    bei Wetter, Symbole bei Krypto/Aktien. Kommt als <details> (auf-/
    zuklappbar), damit das Layout bei 25 Widgets nicht endlos lang wird.
    Alle Felder werden beim Speichern anhand ihrer CSS-Klasse aus dem
    umschließenden .widget-block gelesen (siehe saveDashboardLayout() in
    DASHBOARD_BODY) - KEINE IDs, da ein Widget-Typ theoretisch mehrfach
    vorkommen könnte (z.B. zwei News-Kacheln mit unterschiedlichen Quellen).
    """
    # Alle Werte dieser Funktion landen in value="..."/<textarea> - daher
    # EINMAL zentral escapen (Zahlen/Bools bleiben unveraendert).
    w = _esc_deep(w)
    wtype = w.get("type")

    if wtype in ("weather", "air_quality_mirror"):
        lat, lon = w.get("latitude"), w.get("longitude")
        location = w.get("location", "")
        units_field = (
            '<label>Einheit</label>'
            '<select class="f-units">%s</select>' % "".join(
                _option(u, w.get("units", "celsius"), lbl)
                for u, lbl in (("celsius", "°C"), ("fahrenheit", "°F")))
        ) if wtype == "weather" else ""
        return (
            '<details class="widget-details" open>'
            '<summary>Standort &amp; Einstellungen</summary>'
            '<label>Ort suchen</label>'
            '<input type="text" class="f-geosearch" placeholder="z.B. Hamburg">'
            '<div class="search-results f-georesults"></div>'
            '<div class="hint f-geoselected">Aktuell: %s%s</div>'
            '<input type="hidden" class="f-latitude" value="%s">'
            '<input type="hidden" class="f-longitude" value="%s">'
            '<input type="hidden" class="f-location" value="%s">'
            '%s'
            '</details>'
        ) % (location or "kein Standort", (" (%.4f, %.4f)" % (lat, lon)) if lat is not None else "",
             lat if lat is not None else "", lon if lon is not None else "", location, units_field)

    if wtype == "warnings":
        return (
            '<details class="widget-details" open>'
            '<summary>Standort &amp; Einstellungen</summary>'
            '<label>Ort/PLZ suchen</label>'
            '<input type="text" class="f-agssearch" placeholder="z.B. 20095 oder Hamburg">'
            '<div class="search-results f-agsresults"></div>'
            '<div class="hint f-agsselected">Regionalschlüssel (ARS): %s</div>'
            '<input type="hidden" class="f-ars" value="%s">'
            '</details>'
        ) % (w.get("ars") or "keiner ausgewählt", w.get("ars", ""))

    if wtype == "news":
        sources = (w.get("sources") or []) + [{}] * 6
        rows_html = "".join(
            '<div class="row"><input type="text" class="f-news-name" placeholder="Name" value="%s">'
            '<input type="text" class="f-news-url" placeholder="Feed-URL" value="%s"></div>'
            % (s.get("name", ""), s.get("feedUrl", ""))
            for s in sources[:6]
        )
        return (
            '<details class="widget-details" open>'
            '<summary>Titel, RSS-Quellen &amp; Anzeige</summary>'
            '<div class="row">'
            '<div><label>Titel der Kachel</label>'
            '<input type="text" class="f-title" value="%s" maxlength="24" placeholder="Nachrichten"></div>'
            '<div><label>Anzeigedauer je Meldung (Sekunden)</label>'
            '<input type="number" class="f-rotation" min="4" max="120" value="%s"></div>'
            '<div><label>Max. Meldungen pro Quelle</label>'
            '<input type="number" class="f-max-items" min="1" max="15" value="%s"></div>'
            '</div>'
            '<label class="layout-checkbox"><input type="checkbox" class="f-news-text" %s>'
            'Kurztext der Meldung unter der Schlagzeile anzeigen</label>'
            '<div class="hint">Titel leer lassen = „Nachrichten“. Unter dem Titel stehen Quelle, Uhrzeit der Meldung '
            'und Nummer (z.B. 2/5). Mehr Text passt mit 2 Kacheln Höhe und 2–4 Kacheln Breite. '
            'Bis zu 6 Quellen (RSS oder Atom), bei jedem Abruf kommt die nächste dran.</div>'
            '%s'
            '</details>'
        ) % (_esc(w.get("title", "")), w.get("rotation_s", 8), w.get("max_items", 5),
             "checked" if w.get("show_text", True) else "", rows_html)

    if wtype == "crypto":
        return (
            '<details class="widget-details" open>'
            '<summary>Coins &amp; Einstellungen</summary>'
            '<label>Coin-IDs (CoinGecko, kommagetrennt, z.B. bitcoin,ethereum)</label>'
            '<input type="text" class="f-symbols" value="%s">'
            '<label>Währung</label>'
            '<select class="f-currency">%s</select>'
            '</details>'
        ) % (",".join(w.get("symbols") or []),
             "".join(_option(c, w.get("currency", "usd"), c.upper()) for c in ("usd", "eur")))

    if wtype == "stocks":
        return (
            '<details class="widget-details" open>'
            '<summary>Symbole</summary>'
            '<label>Symbole (Yahoo-Finance-Format, kommagetrennt, z.B. AAPL,SAP.DE)</label>'
            '<input type="text" class="f-symbols" value="%s">'
            '</details>'
        ) % ",".join(w.get("symbols") or [])

    if wtype == "defcon":
        return (
            '<details class="widget-details" open>'
            '<summary>Quelle</summary>'
            '<div class="hint">Für <a href="https://ai-defcon.com" target="_blank">ai-defcon.com</a> '
            'gebaut - andere Endpunkte mit demselben JSON-Format funktionieren auch.</div>'
            '<label>Quell-URL</label>'
            '<input type="text" class="f-url" value="%s" placeholder="https://ai-defcon.com/api/status.json">'
            '<label>API-Key (optional, als X-API-Key-Header gesendet)</label>'
            '<input type="text" class="f-api-key" value="" placeholder="%s" autocomplete="off">'
            '</details>'
        ) % (w.get("url", ""), _secret_placeholder(w.get("api_key")))

    if wtype == "calendar":
        return (
            '<details class="widget-details" open>'
            '<summary>Kalender-Adresse</summary>'
            '<label>Private iCal-URL</label>'
            '<input type="text" class="f-ical-url" value="" placeholder="%s" autocomplete="off">'
            '<div class="hint">Google Kalender → Einstellungen → dein Kalender → "Kalender integrieren" → "Geheime Adresse im iCal-Format". Aus Sicherheitsgründen wird sie nach dem Speichern nie wieder angezeigt.</div>'
            '<div class="row">'
            '<div><label>Max. Termine</label><input type="number" class="f-max-events" value="%s"></div>'
            '<div><label>Vorschau (Tage)</label><input type="number" class="f-days-ahead" value="%s"></div>'
            '</div>'
            '</details>'
        ) % (_secret_placeholder(w.get("ical_url"), "https://calendar.google.com/.../basic.ics"),
             w.get("max_events", 5), w.get("days_ahead", 14))

    if wtype == "elbe_pegel":
        return (
            '<details class="widget-details" open>'
            '<summary>Pegel-Station</summary>'
            '<label>Stationsname (Teilstring reicht, z.B. "ST. PAULI")</label>'
            '<input type="text" class="f-station-name" value="%s">'
            '<div class="hint">Vollständige Liste: '
            '<a href="https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations.json?waters=ELBE" '
            'target="_blank">Elbe-Stationen (JSON)</a></div>'
            '</details>'
        ) % w.get("station_name", "ST. PAULI")

    if wtype == "climate_ext":
        return (
            '<details class="widget-details" open>'
            '<summary>Externes Gerät</summary>'
            '<label>IP-Adresse / Basis-URL</label>'
            '<input type="text" class="f-base-url" value="%s" placeholder="http://192.168.1.30">'
            '<div class="hint">Muss unter /api/status ein JSON mit "bme680"/"iaq"-Feldern liefern '
            '(z.B. Core2-MiniDash-Referenzprojekt).</div>'
            '</details>'
        ) % w.get("base_url", "")

    if wtype == "pc_status":
        return (
            '<details class="widget-details" open>'
            '<summary>PC-Adresse</summary>'
            '<label>IP-Adresse / Basis-URL (inkl. Port)</label>'
            '<input type="text" class="f-base-url" value="%s" placeholder="http://192.168.1.100:80">'
            '<div class="hint">Erwartet den AIDA64-RemoteSensor-kompatiblen "/sse"-Endpunkt, siehe '
            '<a href="https://github.com/oxinon/knob-esp32s3-aida-sse-server-linux" target="_blank">'
            'knob-esp32s3-aida-sse-server-linux</a>.</div>'
            '</details>'
        ) % w.get("base_url", "")

    if wtype == "server_status":
        return (
            '<details class="widget-details" open>'
            '<summary>Server-Adresse</summary>'
            '<label>IP-Adresse / Basis-URL (inkl. Port)</label>'
            '<input type="text" class="f-base-url" value="%s" placeholder="http://192.168.1.10:5031">'
            '<div class="hint">Erwartet unter "&lt;Adresse&gt;/api/server-status" ein eigenes JSON '
            '(Docker-Container, z.B. dein DEFCON/Crypto-Report-Assistant) - NICHT derselbe Endpunkt '
            'wie beim Computer-Status-Widget oben. Eigenständig je Kachel, wirkt innerhalb ca. 1s '
            'ohne Neustart (Live-Reload).</div>'
            '</details>'
        ) % w.get("base_url", "")

    if wtype in ("dc_monitor", "dc_monitor_light"):
        # Titel frei wählbar (Nutzerwunsch): pro Dashboard-Profil eigener Name, z. B. "SERVERRAUM" oder
        # "RACK 2" - leer = Standard ("DC-MONITOR" bzw. "DC-STATUS", siehe widget_catalog.py).
        default_title = "KI-WIDGET" if wtype == "dc_monitor" else "KI-STATUS"
        return (
            '<details class="widget-details" open>'
            '<summary>Titel &amp; Adresse des KI-Servers</summary>'
            '<div class="row">'
            '<div><label>Titel der Kachel</label>'
            '<input type="text" class="f-title" value="%s" maxlength="24" placeholder="%s"></div>'
            '<div><label>Adresse (inkl. Port) oder vollständige URL</label>'
            '<input type="text" class="f-base-url" value="%s" placeholder="http://192.168.1.10:5036"></div>'
            '</div>'
            '<div class="hint">Titel leer lassen = „%s“. Der Name gilt nur für dieses Dashboard - jedes KI-Widget '
            'kann ein anderes Backend zeigen (z.B. dc-monitor, room-monitor). Nur Adresse eingetragen: abgefragt '
            'wird alle 20s "&lt;Adresse&gt;/api/widget". Liegt die Schnittstelle woanders, die vollständige URL '
            'eintragen (z.B. http://192.168.1.20:8080/api/raum/widget). Erwartet wird JSON mit <code>level</code> '
            '(0 OK, 1 Hinweis, 2 Warnung, 3 Kritisch) oder <code>status</code>, dazu <code>status_text</code>, '
            '<code>headline</code>, <code>summary</code> und optional <code>health</code> - weitere Felder werden '
            'ignoriert. Text-Widget (bis 2x2): Status, Health, Überschrift und Kurzfassung; Ampel-Widget: '
            'Level-Farbe, Status und Health.</div>'
            '</details>'
        ) % (_esc(w.get("title", "")), default_title, _esc(w.get("base_url", "")), default_title)

    if wtype in ("bar_chart", "line_chart"):
        sensor_options = "".join(_option(k, w.get("sensor", "internal"), v)
                                 for k, v in _chart_sensor_labels(w.get("sensor")).items())
        metric_options = _metric_options(CHART_METRIC_LABELS, w.get("metric", "temp_c"))
        range_options = "".join(
            '<option value="%d" %s>%s</option>' % (
                seconds, "selected" if w.get("range_s", 3600) == seconds else "", label)
            for seconds, label in CHART_RANGE_OPTIONS
        )
        return (
            '<details class="widget-details" open>'
            '<summary>Sensor, Messgröße &amp; Zeitraum</summary>'
            '<div class="row">'
            '<div><label>Sensor</label><select class="f-chart-sensor" onchange="chartSensorChanged(this)">%s</select></div>'
            '<div><label>Messgröße</label><select class="f-chart-metric">%s</select></div>'
            '<div><label>Zeitraum</label><select class="f-chart-range">%s</select></div>'
            '</div>'
            '<div class="hint">"SensorHub: ..." sind die Sensoren des CM4-SensorHubs (unter '
            '<a href="/sensors">/sensors</a> einzuschalten). Zeigt nur, was das Tab5 bereits im Arbeitsspeicher an Verlauf hat '
            '(bis zu 6 h) - kein zusätzlicher Netzwerk-Abruf.</div>'
            '</details>'
        ) % (sensor_options, metric_options, range_options)

    if wtype == "gauge":
        sensor_options = "".join(_option(k, w.get("sensor", PLANT_SOURCE), v)
                                 for k, v in _chart_sensor_labels(w.get("sensor")).items())
        metric_options = _metric_options(GAUGE_METRIC_LABELS, w.get("metric", "hp_bar"))
        low_options = "".join(_option(k, w.get("low_color", "blue"), v) for k, v in GAUGE_COLOR_LABELS.items())
        high_options = "".join(_option(k, w.get("high_color", "red"), v) for k, v in GAUGE_COLOR_LABELS.items())

        def _num(key, default):
            try:
                return "%g" % float(w.get(key, default))
            except (TypeError, ValueError):
                return "%g" % default
        def _opt(key):
            try:
                return "%g" % float(w[key])
            except (KeyError, TypeError, ValueError):
                return ""
        return (
            '<details class="widget-details" open>'
            '<summary>Sensor, Messgröße, Skala &amp; Farben</summary>'
            '<div class="row">'
            '<div><label>Sensor</label><select class="f-chart-sensor" onchange="chartSensorChanged(this)">%s</select></div>'
            '<div><label>Messgröße</label><select class="f-chart-metric">%s</select></div>'
            '<div><label>Nachkommastellen</label><input type="number" class="f-gauge-decimals" min="0" max="3" step="1" value="%s"></div>'
            '</div>'
            '<div class="row">'
            '<div><label>Skala von</label><input type="number" step="any" class="f-gauge-scale-min" value="%s"></div>'
            '<div><label>Skala bis</label><input type="number" step="any" class="f-gauge-scale-max" value="%s"></div>'
            '</div>'
            '<div class="row">'
            '<div><label>Amber ab (leer = kein Amber)</label><input type="number" step="any" class="f-gauge-yellow-min" value="%s"></div>'
            '<div><label>Grün ab (Min)</label><input type="number" step="any" class="f-gauge-green-min" value="%s"></div>'
            '<div><label>Grün bis (Max)</label><input type="number" step="any" class="f-gauge-green-max" value="%s"></div>'
            '<div><label>Amber bis (leer = kein Amber)</label><input type="number" step="any" class="f-gauge-yellow-max" value="%s"></div>'
            '</div>'
            '<div class="row">'
            '<div><label>Farbe ganz unten</label><select class="f-gauge-low-color">%s</select></div>'
            '<div><label>Farbe ganz oben</label><select class="f-gauge-high-color">%s</select></div>'
            '</div>'
            '<div class="hint">Beispiel: Skala 0 bis 35 bar, grün von 5 bis 25, amber bis 30 - darüber rot, unter 5 blau. '
            'Reihenfolge auf der Skala: Farbe unten, Amber, Grün, Amber, Farbe oben. Die Farben sind die des '
            'Tab5-Farbschemas (hell/dunkel). '
            'Den Namen (z.B. "Hochdruck") oben im Feld "Titel" eintragen. Ohne aktuellen Messwert zeigt '
            'das Gauge "--". Der SensorHub wird unter <a href="/sensors">/sensors</a> eingerichtet.</div>'
            '</details>'
        ) % (sensor_options, metric_options, _esc(str(w.get("decimals", 1))),
             _num("scale_min", 0), _num("scale_max", 35), _opt("yellow_min"), _num("green_min", 5),
             _num("green_max", 25), _opt("yellow_max"),
             low_options, high_options)

    if wtype == "pressure_diff":
        range_options = "".join(
            '<option value="%d" %s>%s</option>' % (
                seconds, "selected" if w.get("range_s", 3600) == seconds else "", label)
            for seconds, label in CHART_RANGE_OPTIONS
        )
        return (
            '<details class="widget-details" open>'
            '<summary>Zeitraum</summary>'
            '<div class="row">'
            '<div><label>Zeitraum</label><select class="f-chart-range">%s</select></div>'
            '</div>'
            '<div class="hint">Verlauf des Differenzdrucks, den der CM4-SensorHub berechnet '
            '(Sensoren, Nullabgleich und Umkehrung werden am Hub eingestellt). '
            'Verlauf aus dem Arbeitsspeicher (bis zu 6 h).</div>'
            '</details>'
        ) % range_options

    if wtype in LGPH_WIDGET_TYPES:
        import lgph   # nur Betriebsart "hmi"
        ref_opts = _option("", w.get("refrigerant", ""), "automatisch (vom SensorHub)") + "".join(
            _option(r, w.get("refrigerant", ""), r) for r in lgph.REFRIGERANTS)
        mode_opts = "".join(_option(k, w.get("pressure_mode", "auto"), v) for k, v in (
            ("auto", "automatisch erkennen"), ("gauge", "Überdruck (Manometer, +1 bar)"), ("abs", "absolut")))
        return (
            '<details class="widget-details" open>'
            '<summary>Kältemittel &amp; Berechnung</summary>'
            '<div class="row">'
            '<div><label>Kältemittel</label><select class="f-lgph-ref">%s</select></div>'
            '<div><label>Drücke vom Hub sind</label><select class="f-lgph-pmode">%s</select></div>'
            '<div><label>Isentroper Wirkungsgrad Verdichter</label>'
            '<input type="number" class="f-lgph-eta" min="0.3" max="1" step="0.01" value="%s"></div>'
            '</div>'
            '<div class="row">'
            '<div><label>Wasser-Volumenstrom (m³/h, 0 = unbekannt)</label>'
            '<input type="number" class="f-lgph-flow" min="0" step="0.1" value="%s"></div>'
            '<div><label>Wärmekapazität Wasser/Sole (kJ/kg K)</label>'
            '<input type="number" class="f-lgph-cp" min="2" max="4.3" step="0.01" value="%s"></div>'
            '</div>'
            '<div class="row">'
            '<div><label>Energiezähler für den EER (Namen mit Komma, leer = alle)</label>'
            '<input type="text" class="f-lgph-meters" value="%s" placeholder="alle Zähler"></div>'
            '<div><label>Motorwirkungsgrad (nur für die Schätzung)</label>'
            '<input type="number" class="f-lgph-etam" min="0.5" max="1" step="0.01" value="%s"></div>'
            '</div>'
            '<div class="hint">%s EER = Kälteleistung / elektrische Leistung. Mit Wasser-Volumenstrom ist der '
            'EER <b>gemessen</b> (Kälteleistung aus dem Kaltwasser). Ohne Volumenstrom wird er aus der '
            'elektrischen Leistung <b>geschätzt</b> (Massenstrom = P_el x Motorwirkungsgrad / w) - dann ist er '
            'nur Motorwirkungsgrad x COP, liefert aber Q0/Qc in kW.</div>'
            '<div class="hint">Zeichnet den Kreislauf aus Hoch-/Niederdruck, Sauggas- und Flüssigkeitstemperatur '
            'des SensorHubs ins log-p-h-Diagramm und zeigt COP, q0, w, qc, Carnot-Gütegrad, Druckverhältnis, '
            'Flashgas und die geschätzte Heißgastemperatur (es gibt keinen Heißgasfühler - Punkt 2 kommt aus '
            'der Isentrope und dem Wirkungsgrad). Mit dem Wasser-Volumenstrom zusätzlich Q0/Qc in kW und der '
            'Massenstrom, mit dem Energiezähler des Hubs die reale Leistungszahl.</div>'
            '<div class="hint">%s Größe 1x1 bis 2x2. Große Ansicht im Browser: <a href="/kaelte">Kälte</a>.</div>'
            '</details>'
        ) % (ref_opts, mode_opts, _esc(str(w.get("eta_is", lgph.DEFAULT_ETA_IS))),
             _esc(str(w.get("water_flow_m3h", 0))), _esc(str(w.get("water_cp", lgph.WATER_CP))),
             _meter_names_value(w.get("energy_meters")), _esc(str(w.get("eta_motor", lgph.DEFAULT_ETA_MOTOR))),
             _hub_meter_hint(), LGPH_TILE_HINTS[wtype])

    if wtype in HUB_TILE_HINTS:
        return (
            '<details class="widget-details">'
            '<summary>Was zeigt die Kachel?</summary>'
            '<div class="hint">%s Daten vom CM4-SensorHub (Adresse unter <a href="/sensors">/sensors</a>). '
            'Titel leer lassen = Standardtitel.</div>'
            '</details>'
        ) % HUB_TILE_HINTS[wtype]

    if wtype in SENSOR_TILE_TYPES:
        sensor = w.get("sensor") or "internal"
        cfg = _ws()._cfg_ro()
        options = "".join(_option(k, sensor, v) for k, v in _tile_source_options(cfg, wtype, sensor).items())
        url_field = ""
        if wtype == "climate":
            url_field = (
                '<div class="f-url-wrap"%s><label>Adresse des Geräts</label>'
                '<input type="text" class="f-base-url" value="%s" placeholder="http://192.168.1.30">'
                '<div class="hint">Muss unter /api/status ein JSON mit "bme680"/"iaq"-Feldern liefern.</div></div>'
            ) % ("" if sensor == "url" else ' style="display:none"', _esc(w.get("base_url", "")))
        return (
            '<details class="widget-details" open>'
            '<summary>Quelle</summary>'
            '<div class="row"><div><label>Messwerte von</label>'
            '<select class="f-tile-sensor" onchange="tileSensorChanged(this)">%s</select></div></div>'
            '%s'
            '<div class="hint">Tab5 = eigener BME688. %s '
            '<a href="/sensors">/sensors</a> eingerichtet. Titel leer lassen = Name der Quelle.</div>'
            '</details>'
        ) % (options, url_field, '"Extern 1/2" werden unter' if edition.IS_ONLINE else "Der CM4-SensorHub wird unter")

    if wtype == "compliments":
        return (
            '<details class="widget-details">'
            '<summary>Komplimente</summary>'
            '<div class="hint">Eine Nachricht pro Zeile, es wird jedes Mal eine zufällige gezeigt.</div>'
            '<textarea class="f-messages" rows="5">%s</textarea>'
            '</details>'
        ) % "\n".join(w.get("items") or [])

    if wtype == "todo":
        return (
            '<details class="widget-details">'
            '<summary>Notizen</summary>'
            '<div class="hint">Einträge abhaken, bearbeiten, hinzufügen oder löschen geht jetzt auf der '
            '<a href="/notes">eigenen Notizen-Seite</a> - dort bleibt der Abhak-Status '
            'beim Bearbeiten erhalten (hier würde ein Speichern alle Haken zurücksetzen).</div>'
            '</details>'
        )

    if wtype == "logo":
        return (
            '<details class="widget-details" open>'
            '<summary>Bild-Datei</summary>'
            '<label>Bild auswählen (PNG, JPG, WebP, SVG ...)</label>'
            '<input type="file" class="f-logo-upload" accept="image/*" onchange="logoLoad(this)">'
            '<div class="hint">Das Bild wird im Browser verkleinert und umgewandelt - beliebige Größe und '
            'Formate, Transparenz bleibt erhalten. Die Vorschau zeigt es so, wie es auf dem Tab5 erscheint.</div>'
            '<div class="row">'
            '<div><label>Passend für</label><select class="f-logo-fit" onchange="logoConvert(this)">'
            '<option value="260x150">1 Kachel (max. 260 x 150)</option>'
            '<option value="560x150">2 Kacheln breit (max. 560 x 150)</option>'
            '<option value="560x320">2 x 2 Kacheln (max. 560 x 320)</option>'
            '</select></div>'
            '<div><label>Größe: <span class="f-logo-scale-val">100</span> %%</label>'
            '<input type="range" class="f-logo-scale" min="20" max="100" value="100" oninput="logoConvert(this)"></div>'
            '<div><label>Farben</label><select class="f-logo-color" onchange="logoConvert(this)">'
            '<option value="original">Original</option>'
            '<option value="light">Dunkle Schrift aufhellen</option>'
            '<option value="white">Einfarbig weiß</option>'
            '<option value="accent">Einfarbig Akzentfarbe</option>'
            '</select></div>'
            '</div>'
            '<canvas class="f-logo-preview" width="560" height="170" data-max-w="%d" data-max-h="%d" '
            'style="width:100%%;max-width:560px;display:block;margin-top:10px;border:1px solid var(--line);'
            'border-radius:8px;background:#000;"></canvas>'
            '<div class="btn-row"><button type="button" class="f-logo-upload-btn" onclick="logoUpload(this)" disabled>'
            'Hochladen</button></div>'
            '<div class="f-logo-upload-status hint"></div>'
            '<label>Dateiname (aktuell verwendete Datei)</label>'
            '<input type="text" class="f-file" value="%s" placeholder="logo1.bin">'
            '<label>Vorhandene hochgeladene Logos</label>'
            '<div class="f-logo-list hint">lädt...</div>'
            '</details>'
        ) % (_ws().LOGO_BIN_MAX_W, _ws().LOGO_BIN_MAX_H, w.get("file", ""))

    if wtype == "clock":
        return (
            '<details class="widget-details">'
            '<summary>Anzeige</summary>'
            '<label class="layout-checkbox"><input type="checkbox" class="f-format24h" %s>24-Stunden-Format</label>'
            '<label class="layout-checkbox"><input type="checkbox" class="f-show-seconds" %s>Sekunden anzeigen</label>'
            '<label class="layout-checkbox"><input type="checkbox" class="f-show-date" %s>Datum anzeigen</label>'
            '</details>'
        ) % (
            "checked" if w.get("format24h", True) else "",
            "checked" if w.get("show_seconds", True) else "",
            "checked" if w.get("show_date", True) else "",
        )

    if wtype == "acceleration":
        return (
            '<details class="widget-details">'
            '<summary>Empfindlichkeit (STA/LTA-Erschütterungserkennung)</summary>'
            '<div class="hint">Wirkt erst nach einem Neustart des Tab5 (der Sensor wird nur beim '
            'Boot mit diesen Werten eingerichtet, siehe main.py). Höherer Auslöse-Faktor = '
            'unempfindlicher (weniger Fehlalarme, verpasst aber leichtere Erschütterungen).</div>'
            '<div class="row">'
            '<div><label>Kurzzeit-Fenster (s)</label><input type="number" step="0.1" class="f-sta-tau" value="%s"></div>'
            '<div><label>Langzeit-Fenster (s)</label><input type="number" step="1" class="f-lta-tau" value="%s"></div>'
            '<div><label>Auslöse-Faktor</label><input type="number" step="0.1" class="f-trigger-ratio" value="%s"></div>'
            '</div>'
            '</details>'
            '<details class="widget-details">'
            '<summary>Alarm-Ton bei Auslösung</summary>'
            '<label class="layout-checkbox"><input type="checkbox" class="f-alarm-beep" %s>Alarm-Ton aktiv</label>'
            '<div class="row">'
            '<div><label>Ton 1 (Hz)</label><input type="number" class="f-alarm-tone1" value="%s"></div>'
            '<div><label>Ton 2 (Hz)</label><input type="number" class="f-alarm-tone2" value="%s"></div>'
            '</div>'
            '<div class="row">'
            '<div><label>Ton-Dauer (ms)</label><input type="number" class="f-alarm-beep-ms" value="%s"></div>'
            '<div><label>Pause (ms)</label><input type="number" class="f-alarm-gap-ms" value="%s"></div>'
            '</div>'
            '<div class="row">'
            '<div><label>Wiederholungen</label><input type="number" class="f-alarm-repeats" value="%s"></div>'
            '<div><label>Lautstärke (%%)</label><input type="number" min="0" max="100" class="f-alarm-volume" value="%s"></div>'
            '</div>'
            '</details>'
        ) % (
            w.get("sta_tau_s", 0.5), w.get("lta_tau_s", 30.0), w.get("trigger_ratio", 3.0),
            "checked" if w.get("alarm_beep", True) else "",
            w.get("alarm_tone1_hz", 1800), w.get("alarm_tone2_hz", 1200),
            w.get("alarm_beep_ms", 150), w.get("alarm_gap_ms", 100),
            w.get("alarm_repeats", 3), w.get("alarm_volume_percent", 80),
        )

    return ""


def _widget_block_html(w, grid, cfg=None, new=False):
    """Eine Editor-Zeile (Titel/Typ, an/aus, Breite/Höhe, Positions-Raster,
    Details). new=True: Vorlage für "+ Kachel hinzufügen" (Details offen)."""
    cols = grid["cols"]
    wtype = w.get("type")
    is_ha = wtype in ("ha_entity", "ha_switch")
    # Klima/Luftqualität sind - wie ha_entity/ha_switch - beliebig oft
    # instanziierbar (Titel in der Zeile, Entfernen-Knopf); ihre Quelle
    # steht in der Details-Sektion (siehe _widget_details_html).
    is_chart = wtype in MULTI_WIDGET_TYPES and not is_ha
    checked = "checked" if w.get("enabled", True) else ""
    pos_field_html = _position_grid_html(cols, grid["rows"], w.get("position", "r1-c1"))

    type_max = DASHBOARD_SPAN_LIMITS.get(wtype, 1)
    col = int(w.get("position", "r1-c1").split("-c")[1])  # 1-indiziert
    fit_max = cols - col + 1
    max_span = max(1, min(type_max, fit_max))
    current_span = min(w.get("col_span", 1), max_span)
    # Breiten-Auswahl als Radio-Buttons ("als Auswahl" per Checkbox-
    # artiger UI, statt Dropdown) - eindeutiger Radio-"name" pro Zeile
    # (Widget-id), da HTML sonst mehrere Radio-Gruppen auf derselben
    # Seite durcheinanderbringt.
    radio_name = "span_%s" % _esc(w.get("id") or ("row_%d" % id(w)))
    if type_max > 1:
        options = "".join(
            '<label class="span-option"><input type="radio" class="span-radio" name="%s" value="%d" %s>%dx</label>'
            % (radio_name, s, "checked" if s == current_span else "", s)
            for s in range(1, max_span + 1)
        )
        span_field = '<div class="span-radio-group" data-type-max="%d">%s</div>' % (type_max, options)
    else:
        span_field = '<span class="span-fixed">1x</span>'

    # Höhen-Auswahl (row_span) - Nutzerwunsch: Notiz-Widget soll auch
    # nach UNTEN mehrere Kacheln nutzen dürfen, nicht nur nach rechts.
    # Exakt dieselbe Bauweise wie bei der Breite oben, nur mit
    # ROW_SPAN_LIMITS/Zeilen statt SPAN_LIMITS/Spalten.
    row_type_max = DASHBOARD_ROW_SPAN_LIMITS.get(wtype, 1)
    row = int(w.get("position", "r1-c1").split("-c")[0][1:])  # 1-indiziert
    row_fit_max = grid["rows"] - row + 1
    max_row_span = max(1, min(row_type_max, row_fit_max))
    current_row_span = min(w.get("row_span", 1), max_row_span)
    row_radio_name = "rowspan_%s" % _esc(w.get("id") or ("row_%d" % id(w)))
    if row_type_max > 1:
        row_options = "".join(
            '<label class="span-option"><input type="radio" class="row-span-radio" name="%s" value="%d" %s>%dx</label>'
            % (row_radio_name, s, "checked" if s == current_row_span else "", s)
            for s in range(1, max_row_span + 1)
        )
        row_span_field = '<div class="row-span-radio-group" data-type-max="%d">%s</div>' % (row_type_max, row_options)
    else:
        row_span_field = ""

    if wtype == "relay_pair":
        # Eine Kachel pro Atom-Board mit ZWEI frei beschriftbaren Relais;
        # das Board selbst (Name/Adresse) wird unter /switches eingestellt.
        labels = w.get("labels") or ["Relais 1", "Relais 2"]
        board_index = w.get("board_index", 0)
        label_field = (
            '<div class="layout-row-label" title="Umbenennen unter /switches">%s</div>'
            '<input type="text" class="relay-label-input" data-slot="0" value="%s" '
            'placeholder="Bezeichnung Relais 1" style="width:150px;">'
            '<input type="text" class="relay-label-input" data-slot="1" value="%s" '
            'placeholder="Bezeichnung Relais 2" style="width:150px;">'
        ) % (_esc(_atom_board_name(cfg, board_index)),
             _esc(labels[0] if len(labels) > 0 else ""), _esc(labels[1] if len(labels) > 1 else ""))
    elif is_ha:
        type_options = "".join(_option(t, wtype, label) for t, label in HA_TYPE_LABELS.items())
        label_field = (
            '<input type="text" class="title-input" value="%s" placeholder="Titel">'
            '<input type="text" class="entity-input" value="%s" placeholder="entity_id">'
            '<select class="type-select">%s</select>'
        ) % (_esc(w.get("title", "")), _esc(w.get("entity_id", "")), type_options)
    elif is_chart:
        # "pressure_diff" ist bewusst nicht in CHART_TYPE_LABELS
        # (fester Aufbau statt wählbarem Diagrammtyp, siehe dortigen
        # Kommentar) - Fallback auf DASHBOARD_WIDGET_LABELS deckt
        # dessen Anzeige-Namen trotzdem ab.
        chart_label = CHART_TYPE_LABELS.get(wtype) or DASHBOARD_WIDGET_LABELS.get(wtype, wtype)
        label_field = (
            '<input type="text" class="title-input" value="%s" placeholder="Titel (optional)" style="width:170px;">'
            '<div class="layout-row-label">%s</div>'
        ) % (_esc(w.get("title", "")), chart_label)
    else:
        label = DASHBOARD_WIDGET_LABELS.get(wtype, wtype)
        label_field = '<div class="layout-row-label">%s</div>' % label

    # Komplette Original-Config als JSON im data-Attribut mitführen (HTML-
    # escaped), damit beim Speichern Felder, die dieser Editor (noch)
    # nicht kennt, NICHT verloren gehen - alles Bekannte wird beim
    # Speichern gezielt überschrieben (siehe saveDashboardLayout()).
    widget_json = _esc(json.dumps({k: v for k, v in w.items() if k not in _ws().SECRET_WIDGET_KEYS}))
    # Reihenfolge in der Zeile (Nutzerwunsch): Titel, dann eine Spalte
    # mit "an"-Checkbox + Breiten-Auswahl darunter, dann das
    # Klick-Raster IMMER ganz rechts (margin-left:auto in CSS), zum
    # Schluss der Entfernen-Button bei HA- und mehrfach verwendbaren Kacheln.
    controls_col = (
        '<div class="widget-controls-col">'
        '<label class="layout-checkbox"><input type="checkbox" class="enabled-cb" %s>an</label>'
        '%s'
        '%s'
        '</div>'
    ) % (checked, span_field, row_span_field)
    row_html = (
        '<div class="layout-row" data-cols="%d" data-rows="%d" data-ha="%s">'
        '%s'
        '%s'
        '<div class="pos-grid-wrap">%s</div>'
        '%s'
        '</div>' % (
            cols, grid["rows"], "true" if is_ha else "false", label_field, controls_col, pos_field_html,
            '<button type="button" class="remove secondary" onclick="this.closest(\'.widget-block\').remove()">&times;</button>' if (is_ha or is_chart) else "",
        )
    )
    details_html = "" if is_ha else _widget_details_html(w)
    if not new:
        # Übersicht: Details erst auf Klick aufklappen
        details_html = details_html.replace('<details class="widget-details" open>', '<details class="widget-details">')
    return '<div class="widget-block" data-widget="%s">%s%s</div>' % (widget_json, row_html, details_html)


def _widget_sort_key(w):
    try:
        row, col = (int(p) for p in w.get("position", "r1-c1").replace("r", "").split("-c"))
    except ValueError:
        row, col = 99, 99
    return (row, col)


def _category_of(wtype):
    for name, types in DASHBOARD_CATEGORIES:
        if wtype in types:
            return name
    return "Sonstige"


def _dashboard_layout_rows_html(widgets, grid, cfg=None):
    """Editor-Inhalt (Aufräumen): oben ALLE eingeschalteten Kacheln nach
    Position sortiert, darunter eine zugeklappte Bibliothek mit den
    ausgeschalteten Kacheln, nach Kategorie gruppiert. An/Aus verschiebt
    eine Zeile live zwischen beiden Bereichen (dashboard.js)."""
    active = sorted([w for w in widgets if w.get("enabled", True)], key=_widget_sort_key)
    inactive = [w for w in widgets if not w.get("enabled", True)]

    active_html = "".join(_widget_block_html(w, grid, cfg) for w in active)
    groups = {}
    for w in inactive:
        groups.setdefault(_category_of(w.get("type")), []).append(w)
    order = [name for name, _types in DASHBOARD_CATEGORIES] + ["Sonstige"]
    lib_sections = []
    for name in order:
        ws = groups.get(name)
        if not ws:
            continue
        lib_sections.append(
            '<details class="widget-category">'
            '<summary>%s <span class="category-count">(%d)</span></summary>'
            '<div class="category-body">%s</div>'
            '</details>' % (name, len(ws), "".join(_widget_block_html(w, grid, cfg) for w in ws)))
    return (
        '<h3 class="editor-section">Auf diesem Dashboard <span class="category-count" id="active-count">(%d)</span></h3>'
        '<div id="active-rows">%s</div>'
        '<div id="active-empty" class="hint"%s>Noch keine Kachel eingeschaltet.</div>'
        '<details class="widget-library" id="widget-library">'
        '<summary>Ausgeschaltete Kacheln <span class="category-count" id="library-count">(%d)</span></summary>'
        '<div class="hint">Zum Einschalten bei einer Kachel "an" anhaken - sie wandert dann nach oben.</div>'
        '<div id="library-recent" class="category-body"></div>'
        '%s'
        '</details>'
    ) % (len(active), active_html, ' style="display:none"' if active else "", len(inactive),
         "".join(lib_sections))


# Was die beiden log-p-h-Kacheln zeigen (Einstellungen sind bei beiden gleich)
LGPH_TILE_HINTS = {
    "hub_lgph": "Diese Kachel zeigt das Diagramm, darunter COP und EER. Alle Kennzahlen zeigt die Kachel "
                "&quot;Kälteanlage Leistungsdaten (log p-h)&quot;.",
    "hub_lgph_values": "Diese Kachel zeigt die Leistungsdaten: COP groß, EER, darunter q0, w, qc, Carnot, "
                       "T0/Tc, Überhitzung/Unterkühlung, Druckverhältnis, Heißgas, Flashgas und mit Volumenstrom "
                       "bzw. Energiezähler Q0/Qc in kW, Massenstrom und P elektrisch (2 Kacheln breit in zwei "
                       "Spalten). Beim Hinzufügen werden die Einstellungen einer vorhandenen log-p-h-Kachel "
                       "übernommen - bei Änderungen bitte beide Kacheln gleich einstellen.",
}

# Start-Felder der log-p-h-Kacheln (Größe 2x2)
# (= lgph.DEFAULT_ETA_IS / WATER_CP / DEFAULT_ETA_MOTOR; lgph.py nur im HMI-Betrieb laden)
_LGPH_FIELDS = {"col_span": 2, "row_span": 2, "refrigerant": "", "pressure_mode": "auto", "eta_is": 0.70,
                "water_flow_m3h": 0, "water_cp": 4.19, "energy_meters": [], "eta_motor": 0.90}

# Vorlagen fürs Menü "+ Kachel hinzufügen": (Typ, Menü-Text, Gruppe, Start-Felder)
ADD_MENU = [
    ("climate", "Klima (Quelle wählbar)", "Sensoren", {"sensor": "internal"}),
    ("air_quality", "Luftqualitäts-Ampel (Quelle wählbar)", "Sensoren", {"sensor": "internal"}),
    ("ha_entity", "Home-Assistant-Anzeige", "Home Assistant", {"entity_id": "", "title": ""}),
    ("ha_switch", "Home-Assistant-Schalter", "Home Assistant", {"entity_id": "", "title": ""}),
    ("line_chart", "Liniendiagramm", "Diagramme", {"sensor": "internal", "metric": "temp_c", "range_s": 3600}),
    ("bar_chart", "Balkendiagramm", "Diagramme", {"sensor": "internal", "metric": "temp_c", "range_s": 3600}),
    ("gauge", "Gauge (Zeigerinstrument)", "Diagramme",
     {"sensor": "hubplant", "metric": "hp_bar", "decimals": 1, "scale_min": 0, "scale_max": 35,
      "green_min": 5, "green_max": 25, "low_color": "blue", "high_color": "red"}),
    ("pressure_diff", "Differenzdruck-Verlauf (SensorHub)", "Diagramme", {"source": "hub", "range_s": 3600}),
    ("hub_noise", "Lärmpegel", "CM4 SensorHub", {}),
    ("hub_motion", "Erschütterung", "CM4 SensorHub", {}),
    ("hub_cooling", "Kälteanlage", "CM4 SensorHub", {}),
    ("hub_energy", "Energie", "CM4 SensorHub", {}),
    ("hub_system", "Hub-Status", "CM4 SensorHub", {}),
    ("hub_diff", "Differenzdruck (Wert)", "CM4 SensorHub", {}),
    ("hub_lgph", "log p-h-Diagramm Kälteanlage", "Kälte-Diagramme",
     _LGPH_FIELDS),
    ("hub_lgph_values", "Kälteanlage Leistungsdaten (log p-h)", "Kälte-Diagramme",
     _LGPH_FIELDS),
    ("hub_hx", "h,x-Diagramm Kühler", "Kälte-Diagramme", {"col_span": 2, "row_span": 2}),
    ("hub_hx_values", "Kühler Leistungsdaten (h,x)", "Kälte-Diagramme", {"col_span": 2, "row_span": 2}),
]


def _add_menu_html(grid, cfg):
    """Auswahlfeld + <template>-Vorlagen fürs Hinzufügen. Die Vorlagen
    entstehen mit derselben Funktion wie die vorhandenen Zeilen - neue und
    gespeicherte Kacheln sehen dadurch garantiert gleich aus."""
    groups = []
    templates = []
    current = None
    for wtype, label, group, fields in ADD_MENU:
        if wtype not in edition.WIDGET_TYPES:
            continue      # gehört zur anderen Betriebsart (edition.py)
        if group != current:
            if current is not None:
                groups.append('</optgroup>')
            groups.append('<optgroup label="%s">' % _esc(group))
            current = group
        groups.append('<option value="%s">%s</option>' % (wtype, _esc(label)))
        w = {"id": "__NEWID__", "type": wtype, "title": "", "position": "r1-c1",
             "col_span": 1, "row_span": 1, "enabled": True}
        w.update(fields)
        templates.append('<template id="tpl-%s">%s</template>' % (wtype, _widget_block_html(w, grid, cfg, new=True)))
    groups.append('</optgroup>')
    return (
        '<div class="add-tile">'
        '<select id="add-tile-type">%s</select>'
        '<button type="button" onclick="addTile(document.getElementById(\'add-tile-type\').value)">+ Kachel hinzufügen</button>'
        '</div>%s'
    ) % ("".join(groups), "".join(templates))


def _get_active_dashboard_widgets(cfg):
    """Multi-Dashboard-Feature - Widget-Liste des
    gerade AKTIVEN Profils (config.py "screens.active_dashboard_id").
    Zentrale Hilfsfunktion, NICHT mehr an jeder Stelle einzeln
    nachgebaut - genau das mehrfache Kopieren der (kurzen, aber leicht
    falsch abzutippenden) Lookup-Logik hat dazu geführt, dass bei der
    Umstellung von "screens.dashboard" (einzeln) auf "screens.dashboards"
    (Liste) mehrere Fundstellen übersehen wurden: /notes, /switches,
    /api/ha-states, /api/climate-ext-status - die suchten noch nach dem
    längst entfernten Einzel-Schlüssel und fanden dadurch NIE etwas
    (leere Liste), ohne dass das laut/sichtbar fehlgeschlagen wäre. Fällt
    auf das erste Profil zurück, falls die aktive id (aus welchem Grund
    auch immer) nicht gefunden wird."""
    profiles = cfg.get("screens", {}).get("dashboards", [])
    active_id = cfg.get("screens", {}).get("active_dashboard_id")
    active_profile = next((p for p in profiles if p.get("id") == active_id),
                           profiles[0] if profiles else {})
    return active_profile.get("widgets", [])


ORIENTATION_LABELS = {layout_view.LANDSCAPE: "Querformat (1280 x 720)",
                      layout_view.PORTRAIT: "Hochformat (720 x 1280)"}


def _layout_switch_html(profile, profile_id, layout, running):
    """Umschalter Querformat/Hochformat im Editor + Rasterwahl hochkant."""
    links = []
    for key, label in ((layout_view.LANDSCAPE, "Querformat"), (layout_view.PORTRAIT, "Hochformat")):
        links.append('<a class="layout-tab%s" href="/dashboard?profile=%s&layout=%s">%s%s</a>' % (
            " active" if key == layout else "", _esc(profile_id or ""), key, label,
            " (läuft gerade)" if key == running else ""))
    rows_html = ""
    if layout == layout_view.PORTRAIT:
        rows = layout_view.portrait_rows(profile)
        rows_html = (
            '<label class="inline-label">Raster hochkant '
            '<select id="portrait-rows">%s</select></label>'
            '<span class="hint">neues Raster erscheint nach "Alles speichern"</span>'
        ) % "".join(_option(r, rows, "2 x %d (%d Kacheln)" % (r, 2 * r)) for r in layout_view.PORTRAIT_ROWS)
        if not profile.get("portrait_layout"):
            rows_html += ('<div class="hint">Noch kein eigenes Hochkant-Layout - vorbelegt aus dem Querformat. '
                          'Mit "Alles speichern" wird es übernommen und ist dann unabhängig vom Querformat.</div>')
    return '<div class="layout-switch"><div class="layout-tabs">%s</div>%s</div>' % ("".join(links), rows_html)


def _dashboard_page_html(cfg, profile_id=None, layout=None):
    profiles = cfg.get("screens", {}).get("dashboards", [])
    active_id = cfg.get("screens", {}).get("active_dashboard_id")
    profile_ids = [p.get("id") for p in profiles]
    if not profile_id or profile_id not in profile_ids:
        profile_id = active_id if active_id in profile_ids else (profile_ids[0] if profile_ids else None)
    profile = next((p for p in profiles if p.get("id") == profile_id),
                    {"id": "dashboard1", "name": "Dashboard 1", "grid": {"cols": 4, "rows": 3}, "widgets": []})
    # Welches Layout wird bearbeitet? Standard: die Ausrichtung, mit der das
    # Gerät läuft; per ?layout=landscape|portrait umschaltbar.
    running = _running_orientation(cfg)
    if layout not in (layout_view.LANDSCAPE, layout_view.PORTRAIT):
        layout = running
    view = layout_view.effective_profile(profile, layout)
    grid = view.get("grid", {"cols": 4, "rows": 3})

    # Reiter zum Umschalten, WELCHES der (genau 2) Profile gerade
    # bearbeitet wird (Multi-Dashboard-Feature) - das
    # gerade am Gerät AKTIVE Profil bekommt einen Stern, unabhängig davon,
    # welches man sich hier gerade ansieht/bearbeitet (beides kann
    # auseinanderfallen: man kann "Dashboard 2" bearbeiten, während am
    # Tab5 weiterhin "Dashboard 1" läuft).
    tabs_html = "".join(
        '<a class="profile-tab%s" href="/dashboard?profile=%s&layout=%s">%s%s</a>' % (
            " active" if p.get("id") == profile_id else "",
            _esc(p.get("id")), layout, _esc(p.get("name", p.get("id"))),
            " \u2605" if p.get("id") == active_id else "")
        for p in profiles
    )
    activate_button_html = "" if profile_id == active_id else (
        '<button class="secondary" onclick="setActiveDashboard()">Als aktives Dashboard am Gerät verwenden</button>'
    )

    body = DASHBOARD_BODY.replace("__DASHBOARD_TABS__", tabs_html)
    body = body.replace("__PROFILE_NAME__", _esc(profile.get("name", profile_id)))
    body = body.replace("__ACTIVATE_BUTTON__", activate_button_html)
    body = body.replace("__LAYOUT_SWITCH__", _layout_switch_html(profile, profile_id, layout, running))
    body = body.replace("__DASHBOARD_LAYOUT_ROWS__", _dashboard_layout_rows_html(view.get("widgets", []), grid, cfg))
    body = body.replace("__COLS__", str(grid["cols"]))
    body = body.replace("__ROWS__", str(grid["rows"]))
    body = body.replace("__PROFILE_ID_JSON__", _json_script(profile_id or "dashboard1"))
    body = body.replace("__LAYOUT_JSON__", _json_script(layout))
    disp = cfg.get("display", {}) or {}
    body = body.replace("__DISP_ORIENT_OPTIONS__", "".join(
        _option(k, layout_view.orientation(cfg), v) for k, v in ORIENTATION_LABELS.items()))
    body = body.replace("__DISP_FLIP__", "checked" if disp.get("flip") else "")
    body = body.replace("__PREVIEW_CLASS__", " portrait" if layout == layout_view.PORTRAIT else "")
    body = body.replace("__ADD_MENU__", _add_menu_html(grid, cfg))
    sc = cfg.get("screens", {})
    body = body.replace("__PROFILE_ROTATE__", "checked" if profile.get("rotate", True) else "")
    body = body.replace("__DISP_SWIPE__", "checked" if sc.get("swipe", True) else "")
    body = body.replace("__DISP_TABS__", "checked" if sc.get("show_tabs", True) else "")
    body = body.replace("__DISP_ROTATE__", str(int(sc.get("auto_rotate_s", 0) or 0)))
    body = body.replace("__DISP_PAUSE__", str(int(sc.get("auto_rotate_pause_s", 60) or 0)))
    return _shell("Dashboard - %s" % profile.get("name", profile_id), body, "dashboard")


DASHBOARD_BODY = r"""
<div class="profile-tabs">__DASHBOARD_TABS__</div>

<div class="card editor-card">
  <div class="editor-head">
    <div>
      <label>Name dieses Dashboards</label>
      <input type="text" id="profile-name-input" value="__PROFILE_NAME__" style="max-width:300px;">
      <label class="layout-checkbox"><input type="checkbox" id="profile-rotate" __PROFILE_ROTATE__>Beim automatischen Wechsel zeigen</label>
    </div>
    __ACTIVATE_BUTTON__
  </div>

  __LAYOUT_SWITCH__

  <div class="preview-wrap">
    <div class="preview-title">Vorschau <span class="hint" id="preview-warning"></span></div>
    <div id="layout-preview" class="layout-preview__PREVIEW_CLASS__" style="--cols:__COLS__;--rows:__ROWS__;"></div>
    <div class="hint">Kachel ziehen = verschieben, Ecke unten rechts ziehen = Größe ändern (wo der
    Kacheltyp das erlaubt), antippen = zu ihren Einstellungen springen. Überlappende Kacheln sind rot.
    Danach "Alles speichern".</div>
  </div>

  <div class="editor-toolbar">
    __ADD_MENU__
    <span class="toolbar-spacer"></span>
    <button onclick="saveDashboardLayout()">Alles speichern</button>
  </div>
  <div id="layout-status" class="save-status"></div>

  <div id="dashboard-layout-rows">__DASHBOARD_LAYOUT_ROWS__</div>

  <div class="editor-toolbar editor-toolbar-bottom">
    <button onclick="saveDashboardLayout()">Alles speichern</button>
    <button class="secondary" onclick="rebootDevice()">Tab5 neu starten</button>
  </div>
  <details class="widget-library display-settings">
    <summary>Anzeige am Tab5 (für alle Dashboards)</summary>
    <div class="row">
      <div><label>Ausrichtung (wirkt nach einem Neustart)</label>
      <select id="disp-orientation">__DISP_ORIENT_OPTIONS__</select></div>
    </div>
    <label class="layout-checkbox"><input type="checkbox" id="disp-flip" __DISP_FLIP__>Bild um 180° drehen (falls es auf dem Kopf steht)</label>
    <label class="layout-checkbox"><input type="checkbox" id="disp-tabs" __DISP_TABS__>Dashboard-Tabs oben in der Statusleiste anzeigen</label>
    <label class="layout-checkbox"><input type="checkbox" id="disp-swipe" __DISP_SWIPE__>Wischen nach links/rechts wechselt das Dashboard</label>
    <div class="row">
      <div><label>Automatisch wechseln alle (s, 0 = aus)</label>
      <input type="number" id="disp-rotate" min="0" max="3600" step="5" value="__DISP_ROTATE__"></div>
      <div><label>Nach Berührung pausieren (s)</label>
      <input type="number" id="disp-pause" min="0" max="3600" step="5" value="__DISP_PAUSE__"></div>
    </div>
    <div class="hint">Der automatische Wechsel zeigt der Reihe nach alle Dashboards mit Haken bei
    "Beim automatischen Wechsel zeigen" und speichert dabei nichts. Tippen, Wischen oder das
    Burger-Menü pausieren ihn für die eingestellte Zeit.</div>
    <button type="button" class="secondary" onclick="saveDisplaySettings()">Anzeige-Einstellungen speichern</button>
    <div id="display-status" class="save-status"></div>
  </details>

  <div class="hint">Position, Größe und An/Aus wirken nach dem Speichern sofort, ohne Neustart.
  Unter "Details" bzw. "Quelle" einer Kachel stehen ihre Einstellungen (z.B. RSS-Quellen,
  Standort, Sensor).</div>
</div>

<script>
window.PAGE_DATA = {cols: __COLS__, rows: __ROWS__, profileId: __PROFILE_ID_JSON__, layout: __LAYOUT_JSON__};
</script>
<script src="/static/dashboard.js?v=27"></script>

"""


def _notes_page_html(cfg):
    # Bugfix (Multi-Dashboard-Feature): hier stand noch
    # cfg["screens"]["dashboard"]["widgets"] - die alte Einzel-Struktur,
    # die es seit "screens.dashboards" (Liste aus 2 Profilen) nicht mehr
    # gibt, lieferte also immer eine leere Liste. Notizen kommen jetzt
    # aus dem gerade AKTIVEN Profil (siehe _get_active_dashboard_widgets()) -
    # falls beide Profile eigene "todo"-Widgets mit unterschiedlichen
    # Einträgen haben, zeigt diese Seite die des Profils, das gerade am
    # Gerät läuft.
    widgets = _get_active_dashboard_widgets(cfg)
    todo_widget = next((w for w in widgets if w.get("id") == "todo"), None)
    items = (todo_widget or {}).get("items") or []

    rows_html = "".join(
        '<div class="note-row" data-index="%d">'
        '<label class="toggle-check"><input type="checkbox" %s onchange="toggleNote(%d, this)">'
        '<span></span></label>'
        '<input type="text" class="note-text" value="%s" onchange="editNoteText(%d, this)">'
        '<button class="note-delete" onclick="deleteNote(%d)">&times;</button>'
        '</div>'
        % (i, "checked" if it.get("done") else "", i, _esc(it.get("text", "")), i, i)
        for i, it in enumerate(items)
    )
    if not rows_html:
        rows_html = '<div class="hint">Noch keine Notizen - unten eine neue hinzufügen.</div>'

    body = (NOTES_BODY
            .replace("__NOTE_ROWS__", rows_html)
            .replace("__NOTE_COUNT__", str(len(items)))
            .replace("__NOTE_MAX__", str(_ws().MAX_TODO_ITEMS)))
    return _shell("Notizen", body, "notes")


NOTES_BODY = """
<div class="card">
  <h2>Notizen</h2>
  <div class="hint">Änderungen (Abhaken, Text, Hinzufügen, Löschen) werden sofort
  gespeichert und erscheinen innerhalb ca. 1s auf dem Tab5 - kein separater
  Speichern-Button nötig. Auf dem Dashboard erledigte Einträge werden dort
  ausgegraut dargestellt.</div>
  <div id="notes-count" class="hint" data-max="__NOTE_MAX__" style="margin-top:10px;">__NOTE_COUNT__ / __NOTE_MAX__ Notizen</div>
  <div id="note-rows" style="margin-top:8px;">__NOTE_ROWS__</div>
  <div class="add-note">
    <input type="text" id="new-note-text" placeholder="Neue Notiz..."
      onkeydown="if(event.key==='Enter'){addNote();}">
    <button onclick="addNote()">Hinzufügen</button>
  </div>
  <div id="notes-save-status" class="save-status"></div>
</div>

<script src="/static/notes.js?v=5"></script>
"""


def _system_page_html(cfg):
    wifi_cfg = cfg.get("wifi", {})
    theme_options = "".join(_option(k, cfg.get("theme_mode", "dark"), v) for k, v in THEME_LABELS.items())
    lang_options = "".join(_option(k, cfg.get("language", "de"), v) for k, v in LANGUAGE_LABELS.items())

    body = SYSTEM_BODY.replace("__CURRENT_SSID__", _esc(wifi_cfg.get("ssid", "")))
    body = body.replace("__WEB_AUTH_STATE__",
                        "aktiv" if cfg.get("web_ui", {}).get("auth_hash") else "aus (jeder im Netzwerk hat Zugriff)")
    body = body.replace("__THEME_OPTIONS__", theme_options)
    import theme
    presets = dict((k, theme.palette(k)) for k in THEME_LABELS if k != "custom")
    custom = theme.palette("custom", cfg.get("theme_colors"))
    raw = cfg.get("theme_colors") if isinstance(cfg.get("theme_colors"), dict) else {}
    for k in ("fg_dim", "fg_faint"):          # leer gespeichert = "auto" anzeigen
        if not theme.parse_color(raw.get(k)):
            custom[k] = ""
    body = body.replace("__THEME_DATA__", _esc(json.dumps(
        {"presets": presets, "custom": custom, "roles": [list(r) for r in THEME_ROLE_LABELS]})))
    body = body.replace("__LANG_OPTIONS__", lang_options)

    # Betriebsart umschalten (edition.py) und WLED-Karte nur online
    body = body.replace("__MODE_CARD__", MODE_CARD)
    body = body.replace("__MODE_TITLE__", _esc(edition.MODES[edition.NAME]["label"]))
    body = body.replace("__MODE_OPTIONS__", "".join(
        _option(m, edition.NAME, edition.MODES[m]["label"]) for m in ("online", "hmi")))
    body = body.replace("__WLED_CARD__", WLED_CARD if edition.IS_ONLINE else "")

    # WLED-Lichtsteuerung (Nutzerwunsch) - bis zu 4 Geräte, feste Anzahl
    # Formularfelder wie bei den externen Sensor-Quellen auf /sensors.
    wled_devices = (cfg.get("wled_lights", {}).get("devices") or [])
    for i in range(1, 5):
        dev = wled_devices[i - 1] if i - 1 < len(wled_devices) else {}
        body = body.replace("__WLED%d_BASE_URL__" % i, _esc(dev.get("base_url", "")))
        body = body.replace("__WLED%d_ENABLED_CHECKED__" % i, "checked" if dev.get("enabled") else "")

    return _shell("System", body, "system")


# Betriebsart-Karte (edition.py) ganz oben auf /system
MODE_CARD = """<div class="card">
  <h2>Betriebsart</h2>
  <div class="hint">Das Tab5 läuft entweder als <b>Online-Dashboard</b> (News, Kalender, Krypto, Warnungen,
  Home Assistant, LED-Lichter, Notizen, Extern 1/2 ...) oder als <b>HMI / Messwerte</b> (CM4 SensorHub mit
  log-p-h- und h,x-Diagramm, Kälteanlage, Energie, Diagramme und Gauges, Erschütterung). Geladen wird nur
  der Teil der aktiven Betriebsart. Jede Betriebsart behält ihre eigenen Dashboards; gemeinsame
  Einstellungen (WLAN, Display, Farben, Atom-Schalter ...) gelten für beide.</div>
  <div class="row">
    <div><label>Aktiv: __MODE_TITLE__</label><select id="mode-select">__MODE_OPTIONS__</select></div>
  </div>
  <button onclick="saveMode()">Umschalten und neu starten</button>
  <div id="mode-save-status" class="save-status"></div>
</div>
"""

# WLED-Geräte (nur Betriebsart "online")
WLED_CARD = """<div class="card">
  <h2>WLED-Lichtsteuerung (bis zu 4 Geräte, alle synchron)</h2>
  <div class="hint">Für das "WLED-Lichtsteuerung"-Dashboard-Widget (Farbrad +
  Helligkeit + Ein/Aus) - trage die Basis-Adresse jedes WLED-ESP32 ein (z.B.
  "http://192.168.1.40", NICHT den vollen Pfad). Das Widget schickt jeden
  Befehl an ALLE hier aktivierten Geräte gleichzeitig. WICHTIG: wirkt erst
  nach einem Neustart des Geräts (Button oben auf dieser Seite) - diese
  Liste wird nur beim Boot eingelesen.</div>
  <div class="row">
    <div>
      <label>WLED 1 - Adresse (z.B. http://192.168.1.40)</label>
      <input type="text" id="wled1-base-url" value="__WLED1_BASE_URL__" placeholder="http://192.168.1.40">
      <label class="layout-checkbox"><input type="checkbox" id="wled1-enabled" __WLED1_ENABLED_CHECKED__>Aktiviert</label>
    </div>
    <div>
      <label>WLED 2 - Adresse (z.B. http://192.168.1.41)</label>
      <input type="text" id="wled2-base-url" value="__WLED2_BASE_URL__" placeholder="http://192.168.1.41">
      <label class="layout-checkbox"><input type="checkbox" id="wled2-enabled" __WLED2_ENABLED_CHECKED__>Aktiviert</label>
    </div>
    <div>
      <label>WLED 3 - Adresse (z.B. http://192.168.1.42)</label>
      <input type="text" id="wled3-base-url" value="__WLED3_BASE_URL__" placeholder="http://192.168.1.42">
      <label class="layout-checkbox"><input type="checkbox" id="wled3-enabled" __WLED3_ENABLED_CHECKED__>Aktiviert</label>
    </div>
    <div>
      <label>WLED 4 - Adresse (z.B. http://192.168.1.43)</label>
      <input type="text" id="wled4-base-url" value="__WLED4_BASE_URL__" placeholder="http://192.168.1.43">
      <label class="layout-checkbox"><input type="checkbox" id="wled4-enabled" __WLED4_ENABLED_CHECKED__>Aktiviert</label>
    </div>
  </div>
  <button onclick="saveWledDevices()">Speichern</button>
  <div id="wled-save-status" class="save-status"></div>
</div>

"""


SYSTEM_BODY = """
__MODE_CARD__
<div class="card">
  <h2>Speicher</h2>
  <div id="mem-status">lade...</div>
  <div class="hint">Freier Heap-Speicher (gc.mem_free()) - zur groben
  Einschätzung, ob sich Speicher über die Zeit unerwartet verknappt
  (Heap-Fragmentierung). Ein einzelner niedriger Wert direkt nach einem
  Bildschirmwechsel/Live-Reload ist normal, interessant wäre ein Trend über Tage/Wochen.</div>
</div>

<div class="card">
  <h2>Auslastung</h2>
  <div id="load-status">Erste Messung nach ca. 60s...</div>
  <div class="hint">Misst, wie pünktlich die Haupt-Schleife des Tab5 läuft (Display,
  Touch, Sensoren und Web-UI teilen sich einen Prozessor-Kern). Verzögerung max.
  unter 100 ms = entspannt, bis 500 ms = gut ausgelastet (vereinzelt spürbar),
  häufig über 500 ms = überlastet (Ruckeln, träge Touch-Reaktion). Werte über die
  letzten 60 Sekunden, aktualisiert jede Minute.</div>
</div>
<script>
(function () {
  function fmtKb(v) { return v == null ? "--" : (v / 1024).toFixed(0) + " KB"; }
  async function loadStatus() {
    try {
      var r = await fetch('/api/load');
      var d = await r.json();
      var el = document.getElementById('load-status');
      if (!d || !d.verdict) { return; }
      // Status immer als Pill mit Symbol + Text (Farbe nie allein).
      var kind = d.verdict === 'entspannt' ? 'ok' : (d.verdict === 'ueberlastet' ? 'bad' : 'warn');
      var icon = kind === 'ok' ? '\\u2713' : '!';
      var label = t(d.verdict === 'ueberlastet' ? 'überlastet' : d.verdict);
      el.innerHTML = '<span class="pill ' + kind + '"><i>' + icon + '</i>' + escHtml(label) + '</span>' +
        '<div style="margin-top:10px;">' +
        '<div class="kv"><span>Verzögerung</span><span>' + t('Ø {a} ms, max. {m} ms', {a: d.lag_avg_ms, m: d.lag_max_ms}) + '</span></div>' +
        '<div class="kv"><span>Stockungen</span><span>' + t('{a}× über 100 ms, {b}× über 500 ms', {a: d.slow_ticks, b: d.very_slow_ticks}) + '</span></div>' +
        '<div class="kv"><span>Freier Speicher</span><span>' + fmtKb(d.mem_free) + ' (' + t('Minimum') + ' ' + fmtKb(d.mem_free_min) + ')</span></div>' +
        '</div>' +
        (d.top && d.top.length ? '<h3>Größte Rechenzeit (letzte 60 s)</h3>' + d.top.map(function (x) {
          return '<div class="kv"><span>' + escHtml(t(x.name)) + '</span><span>' +
            t('{n}×, gesamt {s} ms, max. {m} ms', {n: x.n, s: x.total_ms, m: x.max_ms}) + '</span></div>';
        }).join('') : '');
    } catch (e) {}
  }
  loadStatus();
  setInterval(loadStatus, 15000);
})();
</script>

<div class="card">
  <h2>Akku</h2>
  <div id="battery-status">lade...</div>
  <div class="hint">Spannung über M5.Power.getBatteryVoltage() (Millivolt,
  hier in Volt angezeigt) - passend zu einem 2S-Akkupack (zwei Zellen in
  Reihe, ca. 8.4V bei Vollladung, ca. 6.0-6.4V nahezu leer).</div>
</div>

<div class="card">
  <h2>WLAN-Status</h2>
  <div id="wifi-status">lade...</div>
</div>

<div class="card">
  <h2>Mit Heimnetz verbinden</h2>
  <div class="hint">Verbindungsversuch dauert bis zu 15s und blockiert die
  Seite nicht - Status oben aktualisiert sich automatisch.</div>
  <label>WLAN-Name (SSID)</label>
  <input type="text" id="wifiSsid" value="__CURRENT_SSID__" autocomplete="off">
  <label>Passwort</label>
  <input type="password" id="wifiPassword" placeholder="Passwort" autocomplete="off">
  <button onclick="connectWifi()">Verbinden</button>
  <div id="connect-status" class="save-status"></div>
</div>

<div class="card">
  <h2>Netzwerk (IP-Adressen, LAN-Modul)</h2>
  <div id="net-status">lade...</div>
  <div class="hint">DHCP = der Router vergibt die Adresse (Standard). Statisch = feste Adresse,
  die im Router AUSSERHALB des DHCP-Bereichs liegen sollte. Achtung: Mit einer falschen
  statischen Adresse ist dieses Web-UI danach nicht mehr erreichbar - die aktuelle IP steht
  immer im Burger-Menü auf dem Tab5. Notfalls in /flash/config.json unter
  network.wlan.ip_mode wieder "dhcp" eintragen. Änderungen wirken nach einem Neustart.</div>

  <h3>WLAN</h3>
  <label>IP-Modus</label>
  <select id="net-wlan-mode" onchange="netToggle()">
    <option value="dhcp">DHCP (automatisch)</option>
    <option value="static">Statisch</option>
  </select>
  <div id="net-wlan-static" class="row">
    <div><label>IP-Adresse</label><input type="text" id="net-wlan-ip" placeholder="192.168.1.50"></div>
    <div><label>Subnetzmaske</label><input type="text" id="net-wlan-netmask" placeholder="255.255.255.0"></div>
    <div><label>Gateway (Router)</label><input type="text" id="net-wlan-gateway" placeholder="192.168.1.1"></div>
    <div><label>DNS (leer = Gateway)</label><input type="text" id="net-wlan-dns" placeholder="192.168.1.1"></div>
  </div>

  <h3>LAN-Modul (W5500 mit PoE, K012-C-V12)</h3>
  <div class="hint">Vorbereitet für das M5Stack-LAN-Modul am M5-Bus. Die drei Pins hängen von den
  DIP-Schaltern auf dem Modul ab (CS, RST, INT) - Werte erst eintragen, wenn das Modul da ist und
  die Zuordnung zum Tab5-M5-Bus geklärt ist. -1 = nicht belegt. Ist LAN verbunden und "bevorzugen"
  aktiv, läuft der Datenverkehr über das Kabel, WLAN bleibt als Reserve verbunden.</div>
  <label class="layout-checkbox"><input type="checkbox" id="net-lan-enabled" onchange="netToggle()">LAN-Modul aktivieren</label>
  <div id="net-lan-fields">
    <div class="row">
      <div><label>CS-Pin (GPIO)</label><input type="number" id="net-lan-cs" min="-1" max="54"></div>
      <div><label>RST-Pin (GPIO)</label><input type="number" id="net-lan-rst" min="-1" max="54"></div>
      <div><label>INT-Pin (GPIO)</label><input type="number" id="net-lan-int" min="-1" max="54"></div>
    </div>
    <label class="layout-checkbox"><input type="checkbox" id="net-lan-prefer">LAN bevorzugen, wenn Kabel steckt</label>
    <label>IP-Modus</label>
    <select id="net-lan-mode" onchange="netToggle()">
      <option value="dhcp">DHCP (automatisch)</option>
      <option value="static">Statisch</option>
    </select>
    <div id="net-lan-static" class="row">
      <div><label>IP-Adresse</label><input type="text" id="net-lan-ip" placeholder="192.168.1.51"></div>
      <div><label>Subnetzmaske</label><input type="text" id="net-lan-netmask" placeholder="255.255.255.0"></div>
      <div><label>Gateway (Router)</label><input type="text" id="net-lan-gateway" placeholder="192.168.1.1"></div>
      <div><label>DNS (leer = Gateway)</label><input type="text" id="net-lan-dns" placeholder="192.168.1.1"></div>
    </div>
  </div>
  <h3>Eigener Access Point (Direktverbindung)</h3>
  <div class="hint">Das Tab5 öffnet ein eigenes WLAN (Adresse 192.168.4.1), in das sich andere Geräte
  direkt einbuchen können - z.B. ein PC mit einem KI-Server (dc-monitor, room-monitor), dessen Widgets dann auch ohne
  Heimnetz laden (im Widget die IP des PCs im Access Point eintragen, meist 192.168.4.2).
  "Nur mit LAN": Heimnetz über das LAN-Kabel, WLAN nur als Access Point (empfohlen).
  "Zusätzlich zum Heim-WLAN": beides gleichzeitig über den WLAN-Chip - experimentell, der Kanal
  richtet sich nach dem Heim-WLAN. Dieses Web-UI ist auch über den Access Point erreichbar.</div>
  <label>Modus</label>
  <select id="net-ap-mode" onchange="netToggle()">
    <option value="off">Aus</option>
    <option value="lan">Nur mit LAN (WLAN nur als Access Point)</option>
    <option value="always">Zusätzlich zum Heim-WLAN (experimentell)</option>
  </select>
  <div id="net-ap-fields" class="row">
    <div><label>Name (SSID)</label><input type="text" id="net-ap-ssid" maxlength="32"></div>
    <div><label>Passwort (leer = unverändert)</label><input type="password" id="net-ap-password" autocomplete="new-password"></div>
    <div><label>Kanal (1-13, nur "mit LAN")</label><input type="number" id="net-ap-channel" min="1" max="13"></div>
  </div>
  <button onclick="saveNetwork()">Speichern</button>
  <button class="secondary" onclick="netReboot()">Tab5 neu starten</button>
  <div id="net-save-status" class="save-status"></div>
</div>
<script>
(function () {
  var F = ['ip', 'netmask', 'gateway', 'dns'];
  function $(id) { return document.getElementById(id); }
  function show(id, on) { $(id).style.display = on ? '' : 'none'; }
  window.netToggle = function () {
    show('net-wlan-static', $('net-wlan-mode').value === 'static');
    show('net-lan-fields', $('net-lan-enabled').checked);
    show('net-lan-static', $('net-lan-mode').value === 'static');
    show('net-ap-fields', $('net-ap-mode').value !== 'off');
  };
  function esc(v) { return String(v == null ? '--' : v).replace(/[&<>"]/g, function (c) {
    return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function fill(prefix, c) {
    $('net-' + prefix + '-mode').value = c.ip_mode === 'static' ? 'static' : 'dhcp';
    F.forEach(function (k) { $('net-' + prefix + '-' + k).value = c[k] || ''; });
  }
  var filled = false;
  async function load() {
    try {
      var r = await fetch('/api/network-status');
      var d = await r.json();
      if (!d || !d.wlan) { return; }
      var w = d.wlan.current || {}, l = d.lan.current || {};
      var lanColor = l.state === 'verbunden' ? 'var(--good)' : (l.state === 'fehler' ? 'var(--critical)' : 'var(--warning)');
      $('net-status').innerHTML =
        '<b>WLAN:</b> ' + esc(w.ip) + ' / ' + esc(w.netmask) + ', Gateway ' + esc(w.gateway) +
        ', DNS ' + esc(w.dns) + ' (' + ((d.wlan.config || {}).ip_mode === 'static' ? t('statisch') : 'DHCP') + ')<br>' +
        '<b>LAN:</b> <span style="color:' + lanColor + '">' + esc(t(l.state)) + '</span>' +
        (l.ip ? ', ' + esc(l.ip) : '') + (l.msg ? '<br><small>' + esc(l.msg) + '</small>' : '');
      var ap = (d.sensor_ap || {}).current || {};
      $('net-status').innerHTML += '<br><b>Access Point:</b> ' + (ap.active ? esc(ap.ssid) + ', ' + esc(ap.ip) +
        ', ' + t('{n} Gerät(e)', {n: esc(ap.stations)}) : t('aus'));
      if (!filled) {
        filled = true;
        fill('wlan', d.wlan.config || {});
        var lc = d.lan.config || {};
        fill('lan', lc);
        $('net-lan-enabled').checked = !!lc.enabled;
        $('net-lan-prefer').checked = lc.prefer !== false;
        ['cs', 'rst', 'int'].forEach(function (k) { $('net-lan-' + k).value = (lc[k] == null ? -1 : lc[k]); });
        var ac = (d.sensor_ap || {}).config || {};
        $('net-ap-mode').value = ac.mode || 'off';
        $('net-ap-ssid').value = ac.ssid || 'Tab5-AP';
        $('net-ap-channel').value = ac.channel || 6;
        $('net-ap-password').placeholder = ac.has_password ? 'gespeichert - leer lassen = unverändert' : 'mind. 8 Zeichen';
        netToggle();
      }
    } catch (e) {}
  }
  window.saveNetwork = async function () {
    var p = new URLSearchParams();
    ['wlan', 'lan'].forEach(function (pre) {
      p.append(pre + '_ip_mode', $('net-' + pre + '-mode').value);
      F.forEach(function (k) { p.append(pre + '_' + k, $('net-' + pre + '-' + k).value.trim()); });
    });
    p.append('lan_enabled', $('net-lan-enabled').checked ? '1' : '0');
    p.append('lan_prefer', $('net-lan-prefer').checked ? '1' : '0');
    ['cs', 'rst', 'int'].forEach(function (k) { p.append('lan_' + k, $('net-lan-' + k).value); });
    p.append('ap_mode', $('net-ap-mode').value);
    p.append('ap_ssid', $('net-ap-ssid').value.trim());
    p.append('ap_password', $('net-ap-password').value);
    p.append('ap_channel', $('net-ap-channel').value);
    var st = $('net-save-status');
    st.textContent = 'speichere...';
    try {
      var r = await fetch('/network/save', {method: 'POST', body: p.toString(),
        headers: {'Content-Type': 'application/x-www-form-urlencoded'}});
      var d = await r.json();
      st.textContent = d.msg || (d.ok ? 'Gespeichert.' : 'Fehler.');
      st.style.color = d.ok ? '' : 'var(--critical)';
    } catch (e) { st.textContent = t('Fehler: {e}', {e: e}); }
  };
  window.netReboot = function () {
    if (!confirm(t('Tab5 jetzt neu starten?'))) { return; }
    fetch('/system/reboot', {method: 'POST'}).catch(function () {});
    $('net-save-status').textContent = 'Neustart läuft - Seite in ca. 30 s neu laden (ggf. unter der neuen IP).';
  };
  load();
  setInterval(load, 15000);
})();
</script>

<div class="card">
  <h2>Access Point</h2>
  <div class="hint">Öffnet sofort einen eigenen Access Point ("Tab5-Setup") - z.B. um
  von einem anderen Gerät aus neu zu konfigurieren, falls kein bekanntes WLAN
  erreichbar ist. Das Passwort ist für dieses Gerät zufällig erzeugt und steht
  im Burger-Menü auf dem Tab5-Display (sobald der Access Point aktiv ist).</div>
  <button class="secondary" onclick="startAp()">Access Point starten</button>
  <div id="ap-status" class="save-status"></div>
</div>

<div class="card">
  <h2>Web-UI-Passwortschutz</h2>
  <div class="hint">Status: <b>__WEB_AUTH_STATE__</b>. Schützt alle Seiten dieses Web-UI
  mit dem Benutzernamen <code>admin</code> und dem hier gesetzten Passwort (HTTP Basic -
  im lokalen Netz nicht verschlüsselt, hält aber Unbefugte und fremde Webseiten fern).
  Leer lassen und speichern = Schutz aus. Passwort vergessen? In /flash/config.json die
  Einträge web_ui.auth_hash und web_ui.auth_salt auf "" setzen.</div>
  <label>Neues Passwort (mind. 8 Zeichen)</label>
  <input type="password" id="web-password" autocomplete="new-password">
  <label>Wiederholen</label>
  <input type="password" id="web-password2" autocomplete="new-password">
  <button onclick="saveWebPassword()">Speichern</button>
  <div id="web-password-status" class="save-status"></div>
</div>

__WLED_CARD__<div class="card">
  <h2>Darstellung</h2>
  <label>Farbschema des Tab5</label>
  <select id="theme-select" onchange="themePreset()">__THEME_OPTIONS__</select>
  <div class="themegrid" id="theme-grid" data-theme="__THEME_DATA__"></div>
  <div class="hint">Gilt für alle Dashboards. „auto“ mischt die gedimmten Texte aus Hintergrund und Text.
  Eine geänderte Farbe schaltet auf „Eigene Farben“. Sensorfarben der Diagramme und das Wetter-Symbol bleiben.</div>
  <label>Sprache des Tab5-Bildschirms (die Web-UI stellt jeder Browser im Menü ein)</label>
  <select id="lang-select">__LANG_OPTIONS__</select>
  <div class="hint">Baut das Dashboard automatisch innerhalb ca. 1 Sekunde neu
  auf (Live-Reload, kein Neustart nötig). Klappt der Neuaufbau ausnahmsweise
  nicht, hilft "Tab5 neu starten" auf der Dashboard-Seite als Rückfalloption.</div>
  <button onclick="saveSystemSettings()">Speichern</button>
  <div id="system-save-status" class="save-status"></div>
</div>

<script src="/static/system.js?v=10"></script>
"""


# ---------------------------------------------------------------------------
# Schalter-Seite - Licht/Steckdose je gepairtem Atom-Relais-Board (Phase C -
# der Nutzer hat inzwischen ZWEI unabhängige physische
# Boards, je 2 Relais) - Live-Status + zwei getrennte Verbindungs-
# Einstellungsblöcke. Findet die relay_pair-Kacheln automatisch aus der
# Dashboard-Konfiguration statt sie hier fest zu verdrahten.
# ---------------------------------------------------------------------------
def _switches_page_html(cfg):
    atom_boards = cfg.get("atom_boards", [])
    # Bugfix (Multi-Dashboard-Feature, siehe 
    # _get_active_dashboard_widgets()) - suchte vorher nach der nicht
    # mehr existierenden Einzel-Dashboard-Struktur, fand dadurch NIE ein
    # relay_pair-Widget und zeigte deshalb immer die generischen Labels
    # ("Relais 1"/"Relais 2") statt der vom Nutzer vergebenen.
    widgets = _get_active_dashboard_widgets(cfg)
    relay_pairs = sorted((w for w in widgets if w.get("type") == "relay_pair"),
                          key=lambda w: w.get("board_index", 0))

    rows_html = ""
    for w in relay_pairs:
        board_index = w.get("board_index", 0)
        labels = w.get("labels") or ["Relais 1", "Relais 2"]
        board_name = _atom_board_name(cfg, board_index)
        rows_html += '<div class="switch-group-title" data-board-title="%d">%s</div>' % (
            board_index, _esc(board_name))
        for i, relay_id in enumerate((1, 2)):
            label = labels[i] if i < len(labels) else ("Relais %d" % relay_id)
            rows_html += (
                '<div class="switch-row" data-board="%d" data-relay="%d">'
                '<div><div class="name">%s</div><div class="state">lade...</div></div>'
                '<label class="toggle"><input type="checkbox" onchange="toggleRelay(%d, %d, this)">'
                '<span class="toggle-slider"></span></label>'
                '</div>' % (board_index, relay_id, _esc(label), board_index, relay_id)
            )
    if not rows_html:
        rows_html = ('<div class="hint">Keine Atom-Relais-Kacheln im Dashboard konfiguriert - '
                     'siehe /dashboard, Widget-Typ "Atom-Relais-Paar" aktivieren.</div>')

    board_blocks_html = "".join(_atom_board_block_html(i, b) for i, b in enumerate(atom_boards))

    body = SWITCHES_BODY.replace("__SWITCH_ROWS__", rows_html)
    body = body.replace("__ATOM_BOARD_BLOCKS__", board_blocks_html)
    body = body.replace("__ATOM_BOARD_COUNT__", str(len(atom_boards)))
    return _shell("Schalter", body, "switches")


def _atom_board_name(cfg, board_index):
    """Anzeigename eines Atom-Boards (Nutzerwunsch: im Web-UI umbenennbar,
    gespeichert in config.json "atom_boards"[i]["name"]) - Fallback auf den
    bisherigen Standardnamen "Atom-Switch-N"."""
    boards = cfg.get("atom_boards", []) if cfg else []
    name = boards[board_index].get("name") if 0 <= board_index < len(boards) else None
    return (name or "").strip() or ("Atom-Switch-%d" % (board_index + 1))


def _atom_board_block_html(board_index, board_cfg):
    name = (board_cfg.get("name") or "").strip() or ("Atom-Switch-%d" % (board_index + 1))
    return (
        '<div class="card">'
        '<h2 id="atom-title-%d">%s</h2>'
        '<label>Name (z.B. "Schreibtisch")</label>'
        '<div class="add-note" style="margin-top:0;">'
        '<input type="text" class="atom-name" id="atom-name-%d" maxlength="%d" value="%s" '
        'placeholder="Atom-Switch-%d" style="flex:1;" '
        'onkeydown="if(event.key===\'Enter\'){renameAtomBoard(%d);}">'
        '<button onclick="renameAtomBoard(%d)">Umbenennen</button>'
        '</div>'
        '<div class="save-status" id="atom-rename-status-%d"></div>'
        '<label class="layout-checkbox"><input type="checkbox" class="atom-enabled" data-board="%d" %s>Aktiviert</label>'
        '<label>IP-Adresse / Basis-URL</label>'
        '<input type="text" class="atom-base-url" data-board="%d" value="%s" placeholder="http://192.168.1.20">'
        '<button onclick="saveAtomSettings(%d)">Speichern</button>'
        '<div class="save-status" id="atom-save-status-%d"></div>'
        '</div>'
    ) % (
        board_index, _esc(name),
        board_index, ATOM_NAME_MAX_LEN, _esc(name), board_index + 1, board_index, board_index, board_index,
        board_index, "checked" if board_cfg.get("enabled") else "",
        board_index, _esc(board_cfg.get("base_url", "")), board_index, board_index,
    )


# Maximale Länge des Board-Namens (passt so noch in eine Kachel-Titelzeile).
ATOM_NAME_MAX_LEN = 24


SWITCHES_BODY = """
<div class="card">
  <h2>Schalter</h2>
  <div id="switch-rows">__SWITCH_ROWS__</div>
  <div class="hint" style="margin-top:12px;">Zustand wird alle 5s pro Board abgefragt -
  Änderungen am physischen Taster oder über das Atom-eigene Web-UI erscheinen
  automatisch, sobald das jeweilige Atom-Board das Tab5 als "partner_ip"
  eingetragen hat (siehe unten), sonst erst beim nächsten Abruf.</div>
</div>

__ATOM_BOARD_BLOCKS__

<script>
window.PAGE_DATA = {atomBoardCount: __ATOM_BOARD_COUNT__};
// Board umbenennen (eigene Route /atom/rename, damit "Aktiviert"/Adresse
// dabei NICHT mit überschrieben werden - siehe /atom/save).
async function renameAtomBoard(idx) {
  var input = document.getElementById('atom-name-' + idx);
  var status = document.getElementById('atom-rename-status-' + idx);
  var name = (input.value || '').trim();
  status.textContent = 'Speichere...';
  try {
    var body = new URLSearchParams({board_index: String(idx), name: name});
    var r = await fetch('/atom/rename', {method: 'POST', body: body,
      headers: {'Content-Type': 'application/x-www-form-urlencoded'}});
    var j = await r.json();
    if (!j.ok) { status.textContent = t('Fehler: {e}', {e: j.msg || r.status}); return; }
    var shown = j.name;
    input.value = shown;
    var h = document.getElementById('atom-title-' + idx);
    if (h) h.textContent = shown;
    document.querySelectorAll('[data-board-title="' + idx + '"]').forEach(function (el) { el.textContent = shown; });
    status.textContent = 'Gespeichert - Tab5 übernimmt den Namen in ca. 1s.';
  } catch (e) {
    status.textContent = t('Fehler: {e}', {e: e});
  }
}
</script>
<script src="/static/switches.js?v=4"></script>
"""


# ---------------------------------------------------------------------------
# Kälte-Seite: großes log-p-h-Diagramm der Kälteanlage (Daten aus /api/lgph,
# gezeichnet als SVG in static/kaelte.js) mit allen Kennzahlen.
# ---------------------------------------------------------------------------
def _kaelte_page_html(cfg):
    return _shell("Tab5 - Kälteanlage", KAELTE_BODY, "kaelte")


KAELTE_BODY = """
<div class="card">
  <h2>Kälteanlage im log p-h-Diagramm <span class="hint" id="lgph-ref"></span></h2>
  <div id="lgph-msg" class="hint"></div>
  <div class="lgph-wrap">
    <div class="lgph-chart"><svg id="lgph-svg" viewBox="0 0 900 560" role="img" aria-label="log p-h-Diagramm"></svg></div>
    <div class="lgph-values" id="lgph-values">lade...</div>
  </div>
  <div class="hint">Druck logarithmisch (bar absolut), Enthalpie in kJ/kg (Bezug IIR: 200 kJ/kg bei 0 °C
  siedend). 1 Verdichter-Eintritt (Sauggas), 2 Verdichter-Austritt (aus Isentrope und Wirkungsgrad geschätzt,
  gestrichelt die ideale Isentrope), 3 Flüssigkeit vor dem Ventil, 4 nach dem Ventil. Graue Linien: Isothermen.
  Einstellungen (Kältemittel, Wirkungsgrad, Wasser-Volumenstrom) an der Kachel "log p-h-Diagramm" im
  <a href="/dashboard">Dashboard-Editor</a>; ohne Kachel gelten die Standardwerte. Aktualisiert alle 5 s.</div>
  <h3 class="sub-head">Zustandspunkte</h3>
  <table class="ext-table" id="lgph-points"><thead><tr><th>Punkt</th><th>p (bar abs.)</th><th>t (°C)</th><th>h (kJ/kg)</th></tr></thead><tbody></tbody></table>
</div>
<script src="/static/kaelte.js?v=4"></script>
"""
