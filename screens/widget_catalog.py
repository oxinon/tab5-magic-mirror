"""
Widget-Katalog (Basisklasse WidgetCatalogScreen) - 1:1-Optik-Nachbau des
früheren Web-Spiegels (oxinon/magic-mirror-3000), ursprünglich als
eigener "Magic Mirror"-Screen gebaut, jetzt aber die gemeinsame Basis für
das EINE konsolidierte Tab5-Dashboard (siehe screens/dashboard.py::
DashboardScreen, das von dieser Klasse ERBT statt sie zu ersetzen - daher
liegen die "klassischen" 16 Widget-Typen hier: Uhr, Kalender, News,
Krypto, Wetter, Aktien, Zitat, Server-Status, Warnungen, Luftqualität,
Elbe-Pegel, EWS, DEFCON, Komplimente, Notizen, Umweltstation) sowie das
komplette Karten-/Raster-System (GridLayout/Card) und den generischen
Widget-Dispatch (_build_widget() findet automatisch _build_<typ>() per
getattr()). DashboardScreen ergänzt nur noch die zusätzlichen Typen, die
früher auf separaten Environment-/Room-Dashboard-Screens lebten (Klima,
Luftqualität lokal, Akustik, Equalizer, Beschleunigung, Home-Assistant).

Datenquelle: Bis auf Server-Status holen inzwischen ALLE Widgets ihre
Daten DIREKT von öffentlichen, key-losen APIs (Open-Meteo, RSS-Feeds,
CoinGecko, Yahoo Finance, ZenQuotes, warnung.bund.de, PEGELONLINE, iCal -
siehe widget_sources.py, portiert aus dem vom Nutzer bereitgestellten
Core2-MiniDash-Referenzprojekt) - kein separater Magic-Mirror-Server mehr
nötig. Server-Status hat dafür (noch) keine sinnvolle direkte Entsprechung
und bleibt bewusst inaktiv (siehe config.py "server.enabled"). Notizen/
Komplimente sind reine Konfigurationsdaten (wcfg.items), kein API-Call.
Die Umweltstation nutzt denselben air_sensor_manager/accel_source wie die
climate/air_quality-Widgets in screens/dashboard.py - keine doppelte
Datenquelle.

Zwei bewusste Vereinfachungen gegenüber dem Original:
  1. Kein CSS-Scroll-Ticker für News - stattdessen rotiert jede Schlagzeile
     einzeln durch (LVGL kann keine CSS-Keyframe-Animationen). Genau das
     Muster, das das Original bei Server-Status/DEFCON/Komplimenten
     ohnehin schon für "mehr Einträge als Platz" nutzt.
  2. Datenabruf (selten, z.B. alle 5-60 Minuten) und Rotation innerhalb
     bereits geladener Daten (häufig, alle paar Sekunden) sind getrennt:
     refresh() holt neue Daten nur, wenn das jeweilige Intervall
     abgelaufen ist; ein eigener LVGL-Timer pro Rotations-Widget blättert
     unabhängig davon durch die zuletzt geladenen Einträge.
"""

import time

import widget_sources
import fetch_worker
import cm4_hub
try:
    import ujson as json
except ImportError:
    import json
try:
    import uasyncio as asyncio
except ImportError:
    import asyncio
import ntp_clock
import config
from ascii_text import to_ascii
from theme import COLORS
from i18n import STRINGS, get_lang
from lvgl_safety import lvgl_safe_callback
from widgets.grid_layout import GridLayout, parse_position
from widgets.card import Card, HEADER_HEIGHT, HEADER_GAP
from widgets import lv_const
from widgets.status_bar import StatusBar
from widgets.clock_widget import ClockWidget
from widgets.air_quality_light import score_to_level, LEVEL_COLOR_KEY
from widgets.traffic_light import TrafficLight

try:
    import lvgl as lv
    _HAS_LVGL = True
except ImportError:
    _HAS_LVGL = False

# Wie oft neu vom Server geholt wird (Sekunden) - 1:1 aus mirror.js REFRESH_MS
FETCH_INTERVAL_S = {
    # Externe Online-Dienste (Wetter/News/Krypto/etc.) - 15 Minuten reicht
    # für alle, das sind keine zeitkritischen Daten und schont unnötige
    # Anfragen an fremde Server.
    "calendar": 900, "news": 900, "crypto": 900, "weather": 900,
    "stocks": 900, "quote": 900, "warnings": 900,
    "air_quality_mirror": 900, "elbe_pegel": 900, "ews": 900, "defcon": 900,
    # Lokale Dienste im eigenen Netz - dürfen deutlich häufiger, da die
    # Daten wichtiger/zeitkritischer sind und kein fremder Server damit
    # belastet wird.
    "server_status": 30,
    # Nutzerwunsch: ALLE Sensor-Widgets (intern + extern) im 20s-Takt,
    # passend zu poll_interval_s. Fehlten vorher hier und liefen dadurch
    # auf dem Default von 300s (5 Minuten):
    #   climate_ext       - Raumklima eines externen Core2-Sensors
    #   env_sensor_mirror - Umweltstation (interner BME688 + Beschleunigung)
    "climate_ext": 20,
    "env_sensor_mirror": 20,
    # DC-Monitor-Textwidget (Nutzerwunsch): ebenfalls 20s-Takt
    "dc_monitor": 20,
    "dc_monitor_light": 20,
    # WLED: 20s (Grundtakt) reicht, damit der Status (z.B. per WLED-eigener
    # App/Automatisierung von außen geändert) einigermaßen zügig ins
    # Widget zurückgespiegelt wird - eigene Bedienung (Farbrad/Regler)
    # läuft ohnehin sofort per Hintergrund-POST, siehe _make_wled_handler().
    "wled_light": 20,
    # pc_status NICHT hier - läuft über einen eigenen, von diesem
    # 20s-Grundtakt entkoppelten 3s-Task (siehe main.py::pc_status_task()
    # und WidgetCatalogScreen.update_pc_status()), da 3 Sekunden mit dem
    # normalen FETCH_INTERVAL_S/refresh()-Mechanismus nicht erreichbar
    # wären (der läuft ja selbst nur alle poll_interval_s/20s).
}
ROWS_PER_PAGE = 4  # wie SERVER_PAGE_SIZE/DEFCON_PAGE_SIZE im Original

# kind -> Funktion(screen, parts), die die BLOCKIERENDE Netzwerk-Anfrage
# macht und ein reines Daten-Dict zurückgibt - OHNE jeglichen LVGL-
# Zugriff (wird im Hintergrund-Thread aufgerufen, siehe fetch_worker.py).
# Nicht jeder kind-Name entspricht 1:1 einem widget_sources.fetch_X()-
# Namen (z.B. "air_quality_mirror" -> fetch_air_quality), und
# "server_status" nutzt einen anderen Mechanismus (api_client.py statt
# widget_sources.py) - daher eine explizite Zuordnung statt Namens-
# Ableitung. Kinds, die hier NICHT auftauchen (z.B. "env_sensor_mirror" -
# liest nur lokal per I2C, kein Netzwerk), laufen weiterhin ganz normal
# synchron im Hauptthread, da dafür kein Hintergrund-Thread nötig ist.
_BACKGROUND_FETCHERS = {
    "calendar": lambda screen, parts: widget_sources.fetch_calendar(parts["cfg"]),
    "climate_ext": lambda screen, parts: widget_sources.fetch_climate_ext(parts["cfg"]),
    "pc_status": lambda screen, parts: widget_sources.fetch_pc_status(parts["cfg"]),
    "news": lambda screen, parts: widget_sources.fetch_news(parts["cfg"]),
    "crypto": lambda screen, parts: widget_sources.fetch_crypto(parts["cfg"]),
    "weather": lambda screen, parts: widget_sources.fetch_weather(parts["cfg"]),
    "stocks": lambda screen, parts: widget_sources.fetch_stocks(parts["cfg"]),
    "quote": lambda screen, parts: widget_sources.fetch_quote({}),
    # Eigener direkter Abruf statt der frueheren geteilten ApiClient-
    # Instanz (cfg["server"], self._safe_get()) - siehe widget_sources.py::
    # fetch_server_status()-Docstring fuer die Begruendung/den behobenen
    # "Docker-Widget"-Fehler.
    "server_status": lambda screen, parts: widget_sources.fetch_server_status(parts["cfg"]),
    "warnings": lambda screen, parts: widget_sources.fetch_warnings(parts["cfg"]),
    "air_quality_mirror": lambda screen, parts: widget_sources.fetch_air_quality(parts["cfg"]),
    "elbe_pegel": lambda screen, parts: widget_sources.fetch_elbe_pegel(parts["cfg"]),
    "ews": lambda screen, parts: widget_sources.fetch_ews({}),
    "defcon": lambda screen, parts: widget_sources.fetch_defcon(parts["cfg"]),
    # WLED-Lichtsteuerung (Nutzerwunsch: ein Widget, ALLE konfigurierten
    # WLED-Geräte synchron) - "parts" hier NICHT verwenden (kein Gerät am
    # Widget selbst konfiguriert), sondern die geteilte Geräteliste vom
    # Screen (siehe __init__ "wled_devices" und _build_wled_light()).
    "wled_light": lambda screen, parts: widget_sources.fetch_wled_state(screen.wled_devices),
    "dc_monitor": lambda screen, parts: widget_sources.fetch_dc_monitor(parts["cfg"]),
    "dc_monitor_light": lambda screen, parts: widget_sources.fetch_dc_monitor(parts["cfg"]),
}

# AUDIT-FIX (Backlog-Punkt aus dem Software-Audit: "Backoff-Override
# generisch für alle _BACKGROUND_FETCHERS-Einträge statt nur zwei - ein
# einziger zentraler Fix statt Einzelfall-Flicken") - der fetch_worker.py-
# Default-Backoff (30s..30min, siehe dessen Docstring) ist für einen
# einzelnen, isolierten Netzwerk-Ausfall gedacht (z.B. eine dauerhaft
# nicht erreichbare API), nicht für den Sammel-Fall "WLAN war beim Booten
# oder kurz danach noch nicht verbunden" (siehe main.py::
# boot_network_task()/set_network_ready()) - DER trifft aber praktisch
# JEDEN Netzwerk-Fetcher gleichzeitig, nicht nur wled_light/pc_status.
# Bisher hatten nur diese zwei Kinds einen kurzen Backoff (an zwei
# verschiedenen Stellen, mit leicht unterschiedlichen Werten) - alle
# anderen 12 Einträge (Kalender, Wetter, News, Krypto, Aktien, Zitat,
# Server-Status, Warnungen, Luftqualität, Elbe-Pegel, EWS, DEFCON) blieben
# nach einem einzelnen fehlgeschlagenen Versuch direkt nach dem Booten bis
# zu 30 Minuten auf "nicht erreichbar" stehen, obwohl das WLAN oft nur ein
# paar Sekunden später verbunden war. Jetzt EIN zentraler, für ALLE
# _BACKGROUND_FETCHERS-Kinds geltender kurzer Backoff (siehe Anwendung in
# refresh() und update_pc_status() unten) statt der bisherigen
# Einzelfall-Sonderbehandlung.
_SHORT_BACKOFF_KWARGS = {"backoff_base_s": 3, "backoff_max_s": 20}

# Access-Point-Modus (kein Heimnetz): der Hintergrund-Thread-Pool
# (fetch_worker) ist dann absichtlich gesperrt, damit nicht alle Online-
# Widgets ins Leere laufen. Widgets, deren Server typischerweise IM SELBEN
# lokalen Netz steht - z.B. der DC-Monitor auf einem PC, der direkt im
# Access Point des Tab5 hängt - werden dann direkt und nicht blockierend
# (asyncio, sensor_hub.http_get) abgefragt. main.py setzt local_only_mode
# auf eine Funktion -> True, solange kein Heimnetz verfügbar ist.
local_only_mode = None
LOCAL_DIRECT_KINDS = {
    # kind -> (URL-Funktion, Parser)
    "dc_monitor": (widget_sources.dc_monitor_url, widget_sources.parse_dc_monitor),
    "dc_monitor_light": (widget_sources.dc_monitor_url, widget_sources.parse_dc_monitor),
}


def _split_http_url(url):
    """"http://host:port/pfad?x" -> ("host:port", "/pfad?x"); None für https."""
    if not url or not url.startswith("http://"):
        return None
    rest = url[7:]
    i = rest.find("/")
    if i < 0:
        return rest, "/"
    return rest[:i], rest[i:]

# Maximale Spaltenbreite (col_span) je Widget-Typ - nur diese vier profitieren
# optisch von mehr Breite (längere Schlagzeilen/Zitate/Sprüche bzw. eine
# größere Uhr); alle anderen bleiben bei 1 (auch wenn config.json von Hand
# etwas anderes einträgt - siehe Klemmung in _build_widget unten). Für die
# Web-UI-Positions-Auswahl gilt dasselbe Limit (siehe web_server.py).
SPAN_LIMITS = {"news": 4, "compliments": 4, "quote": 4, "clock": 2, "todo": 2, "logo": 2,
               # Differenzdruck-Widget (Nutzerwunsch): gleiches Verhalten
               # wie die anderen Diagramm-Widgets, siehe unten bei
               # "bar_chart"/"line_chart".
               "pressure_diff": 2,
               # Diagramm-Widgets (Nutzerwunsch): sollen sich wie das
               # Notiz-Widget verhalten - 1x1/2x1/1x2/2x2, siehe
               # ROW_SPAN_LIMITS unten fuer die Hoehe.
               # WLED-Widget (Nutzerwunsch): Farbrad braucht Platz, sonst
               # wird es auf einer 1x1-Kachel zu klein zum Bedienen.
               # Server-Status/Docker-Widget (Nutzerwunsch): auf einer
               # 1x1-Kachel sind nur ROWS_PER_PAGE (4) Container gleichzeitig
               # sichtbar, bei mehr rotiert die Anzeige - auf 2 Kacheln passt
               # der Name jedes Containers eher komplett hinein, statt
               # abgeschnitten zu werden. Hinweis: ROWS_PER_PAGE selbst
               # bleibt unverändert (wird von mehreren Widget-Typen geteilt,
               # siehe Docstring dort) - eine größere Kachel zeigt also nicht
               # automatisch MEHR Container gleichzeitig, nur mehr Platz pro
               # Zeile/insgesamt.
               "bar_chart": 2, "line_chart": 2, "wled_light": 2, "server_status": 2,
               "noise_level": 2, "dc_monitor": 2, "gauge": 2,
               # CM4-SensorHub-Kacheln: Kälteanlage/Energie dürfen 2 breit sein
               "hub_cooling": 2, "hub_energy": 2}
# Analoge Begrenzung für row_span (Nutzerwunsch: Notiz-Widget soll auch
# nach unten 2 Kacheln nutzen dürfen) - eigenständig von SPAN_LIMITS
# (Spalten), da beide Richtungen unabhängig sinnvoll sein können. Andere
# Typen bleiben bei der Standardhöhe von 1 Zeile (kein Eintrag hier =
# Limit 1, siehe _build_widget()).
ROW_SPAN_LIMITS = {"todo": 2, "bar_chart": 2, "line_chart": 2, "wled_light": 2, "server_status": 2,
                    "pressure_diff": 2, "noise_level": 2, "dc_monitor": 2, "gauge": 2,
                    "hub_noise": 2, "hub_motion": 2, "hub_cooling": 2, "hub_energy": 2,
                    "hub_system": 2, "hub_diff": 2}

# ---------------------------------------------------------------------------
# Diagramm-Widgets (Balken-/Liniendiagramm, Nutzerwunsch) - konfigurierbar
# je Instanz: Sensor (intern/extern 1/extern 2), Messgröße, Zeitraum. Lesen
# AUSSCHLIESSLICH aus den bereits vorhandenen In-RAM-Ringpuffern (siehe
# DashboardScreen.__init__: self.history/self.history_long/
# self.external_histories - dieselben, die main.py auch für /sensors und
# die Web-UI-Grafiken benutzt) - KEIN eigener Netzwerk-Abruf, deshalb auch
# NICHT in _BACKGROUND_FETCHERS/FETCH_INTERVAL_S, sondern eigener, lokaler
# Repaint-Timer unten (CHART_REFRESH_S) über den bereits vorhandenen
# _start_rotation_timer()-Mechanismus (Hauptthread, aber reine RAM-Arbeit -
# kein Blockieren durch Netzwerk-I/O, Haupt-Schleifen-Review).
# ---------------------------------------------------------------------------
# Nutzerwunsch: 20s statt 30s - passend zum Messtakt (poll_interval_s,
# Standard 20s), damit jeder neue Messpunkt im nächsten Zyklus erscheint.
# Der Versatz je Diagramm (0-8s, siehe _start_rotation_timer-Aufruf in
# _build_chart_widget) bleibt, damit nicht alle gleichzeitig zeichnen.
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

# Sichtbare Einträge des todo-Widgets je nach (tatsächlich angewandtem,
# also bereits geklemmtem) row_span: 1 Kachel -> 4, 2 Kacheln -> 9. Bei 2
# Kacheln geht relativ weniger Platz für Titel/Ränder verloren, daher mehr
# als das Doppelte. Unbekannte Werte fallen auf den nächstkleineren
# bekannten zurück (siehe _todo_rows_for_span()).
TODO_ROWS_BY_SPAN = {1: 4, 2: 9}


TODO_ROW_H = 40               # Hoehe einer Notiz-Zeile in Pixeln (siehe _build_todo)
TODO_ROW_TOLERANCE_PX = 30    # so viel duerfen die Zeilen den Innenabstand unten "anknabbern"


def _todo_rows_for_card(card, row_span=1):
    """Anzahl Notiz-Zeilen aus der tatsaechlichen Kartenhoehe (statt fester Tabelle):
    passt sich Raster/Zeilenhoehe an. Beim Standardraster (3 Zeilen) ergibt das 4
    Zeilen bei 1 Kachel und 9 bei 2 Kacheln - wie die Tabelle TODO_ROWS_BY_SPAN.
    Faellt auf die Tabelle zurueck, falls die Karte keine Masse liefert."""
    try:
        usable = card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding
        rows = int((usable + TODO_ROW_TOLERANCE_PX) // TODO_ROW_H)
    except Exception:
        return _todo_rows_for_span(row_span)
    return max(1, min(12, rows))


def _todo_rows_for_span(row_span):
    """Zeilenanzahl für das todo-Widget aus row_span (mind. 1 Zeile)."""
    best = TODO_ROWS_BY_SPAN[1]
    for span in sorted(TODO_ROWS_BY_SPAN):
        if span <= row_span:
            best = TODO_ROWS_BY_SPAN[span]
    return max(1, best)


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


def _hex(color_hex):
    return lv.color_hex(int(color_hex.lstrip("#"), 16))


def _atom_board_title(board_index):
    """Vom Nutzer vergebener Name des Atom-Boards (config.json
    "atom_boards"[i]["name"]) oder None, wenn es noch den Standardnamen
    "Atom-Switch-N" trägt bzw. nicht konfiguriert ist."""
    try:
        boards = config.load().get("atom_boards", [])
        name = (boards[board_index].get("name") or "").strip() if 0 <= board_index < len(boards) else ""
    except Exception:
        return None
    if not name or name == "Atom-Switch-%d" % (board_index + 1):
        return None
    return to_ascii(name)


def _set_label_dots(label):
    """Überlange Texte mit "..." am Ende kürzen (Label braucht feste Höhe) -
    LVGL 9: lv.label.LONG_MODE.DOTS, ältere Bindings: lv.label.LONG.DOT."""
    for attr, name in (("LONG_MODE", "DOTS"), ("LONG", "DOT"), ("LONG", "DOTS")):
        grp = getattr(lv.label, attr, None)
        mode = getattr(grp, name, None) if grp is not None else None
        if mode is not None:
            try:
                label.set_long_mode(mode)
                return
            except Exception:
                pass


def _apply_text_align(label, align):
    """card.align (je nach widgets/card.py ein String wie "left"/"center"/
    "right" oder bereits ein lv.TEXT_ALIGN-Wert) auf ein Label anwenden.
    Unbekannt -> zentriert."""
    ta = getattr(lv, "TEXT_ALIGN", None)
    if ta is None:
        return
    value = None
    if isinstance(align, str):
        value = getattr(ta, align.upper(), None)
    elif align is not None:
        # lv.ALIGN-Werte (z.B. TOP_LEFT/LEFT_MID) auf Textausrichtung abbilden
        al = getattr(lv, "ALIGN", None)
        groups = (("LEFT", ("TOP_LEFT", "LEFT_MID", "BOTTOM_LEFT")),
                  ("CENTER", ("TOP_MID", "CENTER", "BOTTOM_MID")),
                  ("RIGHT", ("TOP_RIGHT", "RIGHT_MID", "BOTTOM_RIGHT")))
        if al is not None:
            for text_name, align_names in groups:
                if any(align == getattr(al, n, object()) for n in align_names):
                    value = getattr(ta, text_name, None)
                    break
        if value is None and align in (getattr(ta, "LEFT", -1), getattr(ta, "CENTER", -1),
                                       getattr(ta, "RIGHT", -1)):
            value = align  # schon ein lv.TEXT_ALIGN-Wert
    if value is None:
        value = getattr(ta, "CENTER", None)
    if value is not None:
        try:
            label.set_style_text_align(value, 0)
        except Exception:
            pass


def _size_content():
    """LV_SIZE_CONTENT - je nach LVGL-Binding-Version unterschiedlich
    erreichbar (lv.SIZE_CONTENT bzw. lv.SIZE.CONTENT); Fallback ist der
    LVGL-9-Rohwert (LV_COORD_SPEC(2001))."""
    val = getattr(lv, "SIZE_CONTENT", None)
    if val is None:
        size = getattr(lv, "SIZE", None)
        val = getattr(size, "CONTENT", None) if size is not None else None
    if val is None:
        val = (1 << 29) | 2001
    return val


def _set_label_wrap(label):
    """Label-Umbruch aktivieren - LVGL 9 (lv.label.LONG_MODE.WRAP) und
    ältere Bindings (lv.label.LONG.WRAP) abdecken. WRAP ist ohnehin der
    LVGL-Default, das hier ist nur Absicherung."""
    for attr in ("LONG_MODE", "LONG"):
        grp = getattr(lv.label, attr, None)
        if grp is not None and hasattr(grp, "WRAP"):
            try:
                label.set_long_mode(grp.WRAP)
                return
            except Exception:
                pass


def _font_line_height(font, fallback):
    try:
        return int(font.get_line_height())
    except Exception:
        try:
            return int(font.line_height)
        except Exception:
            return fallback


def _format_price(value):
    """Ab 1000 keine Nachkommastellen mehr (z.B. "1111$" statt "1111.23$") -
    bei größeren Kursen sind zwei Nachkommastellen nur unnütze Ziffern und
    machen die eh schon enge Zeile (Ticker + Kurs + Änderung) unnötig lang."""
    value = value or 0
    if abs(value) >= 1000:
        return "%.0f" % value
    return "%.2f" % value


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


def _sign(x):
    if x is None:
        return 0
    return 1 if x > 0 else (-1 if x < 0 else 0)


class WidgetCatalogScreen:
    def __init__(self, screen_config, api_client, air_sensor_manager=None,
                 accel_source=None, parent=None, on_menu_pressed=None,
                 wled_devices=None, dashboard_tabs=None, active_tab_id=None,
                 on_tab_selected=None):
        if not _HAS_LVGL:
            raise RuntimeError("WidgetCatalogScreen benötigt lvgl/m5ui (nur auf der Tab5 verfügbar)")

        self.api = api_client
        self.air = air_sensor_manager
        self.accel = accel_source
        # WLED-Lichtsteuerung (Nutzerwunsch: ein Widget, ALLE Geräte
        # synchron) - geteilte Geräteliste (main.py liest sie einmal beim
        # Boot ein, siehe config.py DEFAULTS["wled_lights"]), NICHT pro
        # Widget konfiguriert. "_wled_desired" ist das "letzter Tipp
        # gewinnt"-Zwischenspeicher fürs Farbrad/Regler (gleiches Prinzip
        # wie dashboard.py::_ha_desired), siehe _make_wled_handler().
        self.wled_devices = wled_devices or []
        self._wled_desired = {}

        self.screen = parent or lv.obj()
        self.screen.set_style_bg_color(_hex(COLORS["bg"]), 0)

        # dashboard_tabs/active_tab_id/on_tab_selected: Tab-Leiste mittig
        # in der Statusleiste zum direkten Dashboard-Wechsel (siehe
        # widgets/status_bar.py::_build_tabs). Alle None -> keine Tabs.
        self.status_bar = StatusBar(self.screen, on_menu_pressed=on_menu_pressed,
                                    tabs=dashboard_tabs, active_tab_id=active_tab_id,
                                    on_tab_selected=on_tab_selected)

        self.grid = GridLayout.from_config(screen_config)
        self._parts = {}       # widget id -> {"kind":..., <lvgl elemente>}
        self._last_fetch = {}  # widget id -> Unix-Timestamp der letzten Aktualisierung
        # Für den Web-UI-Live-Spiegel (Phase B, siehe web_server.py/
        # main.py::_get_widget_snapshot()) - widget id -> das zuletzt
        # empfangene Roh-Daten-Dict jedes Hintergrund-abgerufenen Widgets
        # (siehe _BACKGROUND_FETCHERS), zusätzlich zur direkten Anwendung
        # aufs LVGL-Widget (siehe refresh() Schritt 1 unten). Rein additiv -
        # ändert nichts am bisherigen Anzeigeverhalten, wird nur beim
        # Anwenden der Daten mitgeschrieben. Überlebt bewusst destroy()
        # (siehe dort), damit der Web-Spiegel auch dann noch die zuletzt
        # bekannten Werte zeigen kann, wenn der Nutzer gerade auf dem
        # Sensor-Dashboard-Screen ist (wo dieses Objekt nicht existiert).
        self._last_data = {}
        # Beim allerersten refresh()-Aufruf werden ALLE fälligen Widgets
        # auf einmal geladen (kein MAX_FETCHES_PER_CYCLE-Limit), damit das
        # Dashboard gleich nach dem Boot vollständig befüllt ist, statt
        # sich über mehrere Minuten (5+ Zyklen à 20s) langsam zu füllen -
        # siehe refresh()-Docstring für die Abwägung.
        self._first_refresh_done = False

        for widget_cfg in screen_config.get("widgets", []):
            self._build_widget(widget_cfg)

    # ------------------------------------------------------------------
    # Aufbau
    # ------------------------------------------------------------------
    def _build_widget(self, cfg):
        if not cfg.get("enabled", True):
            return

        row, col = parse_position(cfg["position"])
        widget_type = cfg["type"]
        widget_id = cfg["id"]

        # col_span klemmen: nie mehr als das Typ-Limit (SPAN_LIMITS) UND nie
        # über den rechten Rasterrand hinaus - erweitert wird immer nach
        # rechts (col bleibt die linke Kante), also darf col + col_span - 1
        # nicht über die letzte Spalte hinausgehen.
        max_type_span = SPAN_LIMITS.get(widget_type, 1)
        max_fit_col_span = self.grid.cols - col
        col_span = min(cfg.get("col_span", 1), max_type_span, max_fit_col_span)
        col_span = max(col_span, 1)

        # row_span analog geklemmt (Nutzerwunsch: Notiz-Widget soll auch
        # nach UNTEN 2 Kacheln nutzen dürfen, nicht nur nach rechts) -
        # erweitert wird immer nach unten (row bleibt die obere Kante),
        # also darf row + row_span - 1 nicht über die letzte Zeile
        # hinausgehen. ROW_SPAN_LIMITS ist bewusst eine EIGENE, separate
        # Begrenzung von SPAN_LIMITS (col) - ein Widget-Typ kann in eine
        # Richtung breiter, in die andere aber trotzdem auf 1 begrenzt
        # sein müssen (z.B. wenn sein Inhalt nicht sinnvoll höher werden
        # kann/soll).
        max_type_row_span = ROW_SPAN_LIMITS.get(widget_type, 1)
        max_fit_row_span = self.grid.rows - row
        row_span = min(cfg.get("row_span", 1), max_type_row_span, max_fit_row_span)
        row_span = max(row_span, 1)

        x, y, w, h = self.grid.cell(row, col, col_span, row_span)
        align = self.grid.h_align(col, col_span)
        card = Card(self.screen, x, y, w, h, align=align)

        builder = getattr(self, "_build_" + widget_type, None)
        if builder is None:
            print("WidgetCatalogScreen: unbekannter Widget-Typ %r (id=%r) - übersprungen" % (
                widget_type, widget_id))
            return
        if widget_type in ROW_SPAN_LIMITS or widget_type in ("bar_chart", "line_chart"):
            # Geklemmten row_span/col_span an den Builder weiterreichen
            # (Flache Kopie, damit das gespeicherte config-Dict nicht
            # verändert wird). col_span wird bisher nur von den Diagramm-
            # Widgets gebraucht (Punktanzahl je nach Kachelbreite, siehe
            # CHART_POINTS_BY_SPAN) - todo braucht das nicht, da seine
            # Zeilenanzahl bereits aus der tatsächlichen Kartenhöhe
            # berechnet wird (siehe _todo_rows_for_card()).
            cfg = dict(cfg)
            cfg["_row_span"] = row_span
            cfg["_col_span"] = col_span
        if widget_type == "relay_pair" and not cfg.get("title"):
            # Nutzerwunsch: der im Web-UI (/switches) vergebene Board-Name
            # ist auch der Kacheltitel auf dem Tab5. Nur wenn wirklich
            # umbenannt wurde - beim Standardnamen "Atom-Switch-N" bleibt
            # der bisherige Titel des Builders unverändert.
            board_name = _atom_board_title(cfg.get("board_index", 0))
            if board_name:
                cfg = dict(cfg)
                cfg["title"] = board_name
                cfg["board_name"] = board_name
        try:
            builder(card, cfg)
        except Exception as e:
            # AUDIT-FIX: bisher ungesichert - eine Exception in EINEM
            # einzelnen _build_<typ>() (z.B. ein neuer, noch nicht auf
            # jeder Kachelgröße getesteter Diagramm-Typ) riss vorher den
            # gesamten Konstruktor von DashboardScreen/WidgetCatalogScreen
            # mit nach unten (siehe Aufrufer in __init__: "for widget_cfg
            # in ... self._build_widget(widget_cfg)", ohne eigenes
            # try/except) - der komplette Screen blieb dann unfertig
            # bzw. der Neuaufbau nach dem Speichern im Web-UI schlug
            # kommentarlos fehl, was sich für den Nutzer wie "das neue
            # Widget lässt sich einfach nicht erstellen" anfühlt, obwohl
            # der Editor selbst korrekt gespeichert hatte. Jetzt: einzelne
            # kaputte Kachel wird übersprungen (Karte bleibt leer stehen),
            # alle ÜBRIGEN Widgets werden trotzdem fertig aufgebaut.
            print("WidgetCatalogScreen: Aufbau von %r (id=%r) fehlgeschlagen:" % (
                widget_type, widget_id), e)
            try:
                card.add_label("Widget-Fehler", font=lv.font_montserrat_24, color=COLORS["red"])
            except Exception:
                pass

    def _make_rows(self, card, count, font=None):
        """N leere Zeilen-Labels vorab anlegen (für Listen-Widgets) - bei
        weniger Einträgen bleiben die überzähligen Zeilen einfach leer."""
        font = font or lv.font_montserrat_24
        return [card.add_label("", font=font, color=COLORS["fg"]) for _ in range(count)]

    def _start_rotation_timer(self, widget_id, period_s, repaint_fn):
        """Eigener LVGL-Timer fürs Durchblättern bereits geladener Daten,
        unabhängig vom (viel selteneren) Datenabruf in refresh()."""
        # Alten Timer des Widgets zuerst loeschen (sonst tickt er nach einem
        # Ueberschreiben der Referenz unsichtbar weiter = Leck) und den Callback
        # absichern (siehe lvgl_safety.py) - eine Exception in einem Timer darf den
        # LVGL-Scheduler nicht mitreissen.
        old = self._parts[widget_id].get("_timer")
        if old is not None:
            try:
                old.delete()
            except Exception:
                pass
        safe = lvgl_safe_callback(label="Rotation %s" % widget_id)(lambda t: repaint_fn())
        timer = lv.timer_create(safe, int(period_s * 1000), None)
        self._parts[widget_id]["_timer"] = timer

    def get_snapshot(self):
        """Für den Web-UI-Live-Spiegel (Phase B, siehe web_server.py::
        /api/widget-snapshot, main.py::_get_widget_snapshot()) - liefert
        das zuletzt empfangene Roh-Daten-Dict jedes Hintergrund-
        abgerufenen Widgets (siehe _BACKGROUND_FETCHERS), OHNE selbst
        etwas frisch abzufragen - identisch zu dem, was gerade (oder beim
        letzten Aufenthalt auf dem Haupt-Dashboard) auf dem Tab5-Display
        zu sehen war."""
        return dict(self._last_data)

    def destroy(self):
        """Für Live-Reload (siehe main.py::_do_reload()) - VOR einem
        Neuaufbau aufräumen: alle Rotations-Timer stoppen UND alle Widgets
        mit einem EIGENEN, selbst-tickenden Timer (aktuell nur die Uhr,
        siehe widgets/clock_widget.py::deinit()) explizit deinitialisieren
        (sonst laufen diese Timer nach dem Neuaufbau gegen längst gelöschte
        Objekte weiter - LvReferenceError, beobachtet: Uhr blieb stehen,
        Absturz im nächsten status_bar_task()-Zyklus). Danach alle Kind-
        Objekte des Screens entfernen (lv.obj.clean() - der Screen/die
        M5Page selbst bleibt bestehen und wird für den Neuaufbau
        wiederverwendet, NICHT neu erzeugt)."""
        for parts in self._parts.values():
            timer = parts.get("_timer")
            if timer is not None:
                try:
                    timer.delete()
                except Exception as e:
                    print("Timer-Cleanup fehlgeschlagen (weiter aufräumen):", e)
            widget = parts.get("widget")
            deinit = getattr(widget, "deinit", None)
            if deinit is not None:
                try:
                    deinit()
                except Exception as e:
                    print("Widget-Cleanup fehlgeschlagen (weiter aufräumen):", e)
        try:
            self.screen.clean()
        except Exception as e:
            print("Screen-Cleanup fehlgeschlagen:", e)
            raise
        self._parts = {}

    # ---- Uhr ----
    def _build_clock(self, card, cfg):
        clock = ClockWidget(card.content_parent(),
                             format24h=cfg.get("format24h", True),
                             show_seconds=cfg.get("show_seconds", True),
                             show_date=cfg.get("show_date", True),
                             align=card.align,
                             # Tatsächlich verfügbare Breite (wie card.add_label()
                             # sie berechnet) statt einer fest codierten Zahl -
                             # vorher war die Uhr-Box (290px) breiter als der
                             # wirklich nutzbare Platz in einer 1-spaltigen
                             # Kachel (~268px bei Standard-Padding), wodurch sie
                             # bei Rechtsbündigkeit ein paar Pixel über den
                             # rechten Rand hinausragte.
                             width=max(card.w - 2 * card.padding, 10))
        card.place(clock)
        # "widget"-Referenz MUSS gespeichert werden (nicht nur "kind") -
        # sonst kann destroy() unten den eigenen 1-Sekunden-Timer der Uhr
        # nicht finden und abräumen (siehe ClockWidget.deinit()). Genau das
        # hat beim Live-Reload gefehlt: der alte Timer lief nach dem
        # Neuaufbau gegen bereits gelöschte LVGL-Objekte weiter ->
        # LvReferenceError, Uhr blieb stehen.
        self._parts[cfg["id"]] = {"kind": "clock", "widget": clock}

    # ---- Kalender ----
    def _build_calendar(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.cal.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Zeilen pro Termin (Titel, dann Datum/Zeit) statt einer
        # kombinierten Zeile - deshalb nur halb so viele Termine wie
        # Zeilen verfügbar sind, sonst würde die Kachel überlaufen.
        num_events = max(1, ROWS_PER_PAGE // 2)
        event_rows = []
        for _ in range(num_events):
            title_label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"])
            # Gleiche Farbe wie das Datum im Uhr-Widget (fg_dim) - siehe
            # widgets/clock_widget.py::date_label.
            datetime_label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
            event_rows.append((title_label, datetime_label))
        self._parts[cfg["id"]] = {"kind": "calendar", "event_rows": event_rows, "cfg": cfg}

    def _fetch_calendar(self, parts, data=None):
        # Direkter iCal-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - braucht eine private iCal-URL in der
        # Widget-Config ("ical_url").
        if data is None:
            data = widget_sources.fetch_calendar(parts["cfg"])
        event_rows = parts["event_rows"]

        def _paint_single_message(message):
            event_rows[0][0].set_text(message)
            event_rows[0][1].set_text("")
            for title_label, dt_label in event_rows[1:]:
                title_label.set_text("")
                dt_label.set_text("")

        if not data or not data.get("ok"):
            _paint_single_message((data or {}).get("msg") or STRINGS["mm.cal.unavailable"])
            return
        events = data.get("events", [])
        if not events:
            _paint_single_message(STRINGS["mm.cal.no_events"])
            return
        for i, (title_label, dt_label) in enumerate(event_rows):
            if i < len(events):
                title, when = self._format_event(events[i])
                title_label.set_text(title)
                dt_label.set_text(when)
            else:
                title_label.set_text("")
                dt_label.set_text("")

    def _format_event(self, ev):
        # "start" ist ein UTC-Epoch-Zeitstempel (siehe widget_sources.py::
        # fetch_calendar) - ntp_clock.from_epoch() rechnet den
        # konfigurierten utc_offset + automatische EU-Sommerzeit dazu
        # (dieselbe Logik wie das Uhr-Widget), statt roh in UTC anzuzeigen.
        t = ntp_clock.from_epoch(ev["start"])
        if ev.get("all_day"):
            when = "%04d-%02d-%02d" % (t[0], t[1], t[2])
        else:
            when = "%04d-%02d-%02d %02d:%02d" % (t[0], t[1], t[2], t[3], t[4])
        return ev.get("title", ""), when

    # ---- Externes Raumklima (z.B. Core2-MiniDash mit eigenem BME688) -
    # 1:1 dasselbe Layout wie das lokale Raumklima-Widget (screens/
    # dashboard.py::_build_climate), nur über die Web-API eines anderen
    # Geräts statt des lokalen Sensors, siehe widget_sources.py::
    # fetch_climate_ext() ----
    def _build_climate_ext(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.climate_ext.default_title"],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        self._parts[cfg["id"]] = {
            "kind": "climate_ext", "cfg": cfg,
            "temp": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "humidity": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "pressure": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "iaq": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_faint"]),
        }

    def _fetch_climate_ext(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_climate_ext(parts["cfg"])
        if not data or not data.get("ok"):
            parts["temp"].set_text("--")
            parts["humidity"].set_text("--")
            parts["pressure"].set_text("--")
            parts["iaq"].set_text((data or {}).get("msg") or STRINGS["mm.climate_ext.unavailable"])
            parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            return
        temp_c = data.get("temp_c")
        parts["temp"].set_text("%.1f°C" % temp_c if temp_c is not None else "--")
        humidity = data.get("humidity")
        parts["humidity"].set_text("%.0f%% rH" % humidity if humidity is not None else "--")
        pressure_hpa = data.get("pressure_hpa")
        parts["pressure"].set_text("%.0f hPa" % pressure_hpa if pressure_hpa is not None else "--")
        iaq_score = data.get("iaq_score")
        if iaq_score is not None:
            parts["iaq"].set_text(STRINGS["iaq.value_line"] % iaq_score)
            level = score_to_level(iaq_score)
            parts["iaq"].set_style_text_color(_hex(COLORS[LEVEL_COLOR_KEY[level]]), 0)
        else:
            parts["iaq"].set_text(STRINGS["iaq.calibrating"])
            parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)

    # ---- PC-Systemstatus (CPU/GPU, z.B. per Windows-PC oder Linux mit
    # github.com/oxinon/knob-esp32s3-aida-sse-server-linux) - fragt
    # denselben "/sse"-Endpunkt ab wie der echte Waveshare-Knob, siehe
    # widget_sources.py::fetch_pc_status() ----
    def _build_pc_status(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.pc_status.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        self._parts[cfg["id"]] = {
            "kind": "pc_status", "cfg": cfg,
            # CPU-Auslastung als "Hero-Zahl" (48pt, wie Uhr/Wetter/
            # Luftqualität), Rest kompakt darunter.
            "cpu_usage": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "cpu_detail": card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "gpu_usage": card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"]),
            "gpu_detail": card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
        }

    def _fetch_pc_status(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_pc_status(parts["cfg"])
        if not data or not data.get("ok"):
            parts["cpu_usage"].set_text("--")
            parts["cpu_detail"].set_text((data or {}).get("msg") or "nicht erreichbar")
            parts["cpu_detail"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            parts["gpu_usage"].set_text("")
            parts["gpu_detail"].set_text("")
            return

        def _usage_color(usage):
            # Gemeinsame Ampel-Farblogik für CPU UND GPU - hohe Auslastung
            # rot statt neutral weiß, gleiche Schwellen für beide.
            if usage is None:
                return COLORS["fg"]
            if usage >= 85:
                return COLORS["red"]
            if usage >= 60:
                return COLORS["amber"]
            return COLORS["up"]

        cpu_usage = data.get("cpu_usage")
        parts["cpu_usage"].set_text("%.0f%%" % cpu_usage if cpu_usage is not None else "--")
        parts["cpu_usage"].set_style_text_color(_hex(_usage_color(cpu_usage)), 0)

        # Lüfterdrehzahl auf Wunsch entfernt - nur noch Takt + Temperatur.
        cpu_freq = data.get("cpu_freq")
        cpu_temp = data.get("cpu_temp")
        parts["cpu_detail"].set_style_text_color(_hex(COLORS["fg_dim"]), 0)
        parts["cpu_detail"].set_text("CPU %s MHz - %s°C" % (
            "%.0f" % cpu_freq if cpu_freq is not None else "--",
            "%.0f" % cpu_temp if cpu_temp is not None else "--",
        ))

        gpu_usage = data.get("gpu_usage")
        parts["gpu_usage"].set_text("GPU %s%%" % ("%.0f" % gpu_usage if gpu_usage is not None else "--"))
        parts["gpu_usage"].set_style_text_color(_hex(_usage_color(gpu_usage)), 0)

        gpu_freq = data.get("gpu_freq")
        gpu_temp = data.get("gpu_temp")
        parts["gpu_detail"].set_text("%s MHz - %s°C" % (
            "%.0f" % gpu_freq if gpu_freq is not None else "--",
            "%.0f" % gpu_temp if gpu_temp is not None else "--",
        ))

    # ---- News ----
    def _build_news(self, card, cfg):
        source_label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["accent"])
        headline_label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"])
        self._parts[cfg["id"]] = {
            "kind": "news", "source_label": source_label, "headline_label": headline_label,
            "sources": [], "source_idx": 0, "item_idx": 0, "cfg": cfg,
        }
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 8),
                                    lambda: self._repaint_news(cfg["id"]))

    def _fetch_news(self, parts, data=None):
        # Direkter RSS-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - holt bei jedem Aufruf EINE Quelle (reihum
        # wechselnd), deshalb hier immer genau ein "Source"-Eintrag statt
        # der früheren Liste mehrerer gleichzeitig geladener Quellen.
        if data is None:
            data = widget_sources.fetch_news(parts["cfg"])
        if not data or not data.get("ok") or not data.get("items"):
            parts["sources"] = []
            parts["source_label"].set_text(STRINGS["mm.news.default_title"])
            parts["headline_label"].set_text((data or {}).get("msg") or STRINGS["mm.news.no_sources"])
            return
        parts["sources"] = [{
            "name": data.get("source_name", ""), "ok": True,
            "items": [{"title": t} for t in data["items"]],
        }]
        parts["source_idx"] = 0
        self._repaint_news_now(parts)

    def _repaint_news(self, widget_id):
        parts = self._parts.get(widget_id)
        if not parts or not parts["sources"]:
            return
        parts["item_idx"] += 1
        src = parts["sources"][parts["source_idx"]]
        items = src.get("items", [])
        if items and parts["item_idx"] >= len(items):
            parts["item_idx"] = 0
            parts["source_idx"] = (parts["source_idx"] + 1) % len(parts["sources"])
            src = parts["sources"][parts["source_idx"]]
            items = src.get("items", [])
        self._paint_news_item(parts, src, items)

    def _repaint_news_now(self, parts):
        src = parts["sources"][parts["source_idx"]]
        self._paint_news_item(parts, src, src.get("items", []))

    def _paint_news_item(self, parts, src, items):
        parts["source_label"].set_text(src.get("name") or STRINGS["mm.news.default_title"])
        if not src.get("ok") or not items:
            parts["headline_label"].set_text(src.get("msg") or STRINGS["mm.news.no_items"])
            return
        idx = min(parts["item_idx"], len(items) - 1)
        parts["headline_label"].set_text(items[idx].get("title", ""))

    # ---- Krypto ----
    def _build_crypto(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.crypto.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Labels pro Zeile (Ticker gedimmt, Wert farbig nach Kursrichtung)
        # statt einem kombinierten, zu langen Text - gleiches Prinzip wie
        # beim DEFCON-Widget. Passt so auf eine Zeile, z.B. "AAPL  325.59 $  +0.19%".
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 34)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            # Gleiche Farbe wie das Datum im Uhr-Widget (fg_dim) - siehe
            # widgets/clock_widget.py::date_label.
            name_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
            value_label = lv.label(row)
            value_label.set_style_text_font(lv.font_montserrat_24, 0)
            rows.append((name_label, value_label))
        self._parts[cfg["id"]] = {"kind": "crypto", "rows": rows, "cfg": cfg}

    def _fetch_crypto(self, parts, data=None):
        # Direkter CoinGecko-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_crypto(parts["cfg"])
        rows = parts["rows"]
        if not data or not data.get("ok") or not data.get("prices"):
            self._paint_message([n for n, v in rows], (data or {}).get("msg") or STRINGS["mm.crypto.no_data"])
            for _, v in rows:
                v.set_text("")
            return
        for i, (name_label, value_label) in enumerate(rows):
            if i < len(data["prices"]):
                p = data["prices"][i]
                change = p.get("change24h") or 0
                sign = "+" if change >= 0 else ""
                currency_symbol = widget_sources.CURRENCY_SYMBOLS.get(
                    (p.get("currency") or "").upper(), (p.get("currency") or "").upper())
                name_label.set_text(p.get("ticker", p.get("id", "?")))
                value_label.set_text("%s %s %s%.2f%%" % (
                    _format_price(p.get("price")), currency_symbol, sign, change))
                value_label.set_style_text_color(_hex(COLORS["up"] if change >= 0 else COLORS["down"]), 0)
            else:
                name_label.set_text("")
                value_label.set_text("")

    # ---- Wetter ----
    def _build_weather(self, card, cfg):
        # Titel zeigt den konfigurierten Ort statt der generischen
        # Beschriftung "WETTER" - fällt nur zurück, wenn (noch) kein
        # Standort gesetzt ist. cfg["title"] überschreibt das weiterhin,
        # falls mal ein anderer Titel gewünscht ist.
        title = cfg.get("title") or cfg.get("location") or STRINGS["mm.weather.default_title"]
        card.add_title(title, font=lv.font_montserrat_24, color=COLORS["accent"])

        # Icon + Temperatur nebeneinander in einer eigenen Zeile (wie beim
        # Core2-Projekt/Original-Magic-Mirror-3000) statt die Temperatur
        # allein zu zentrieren. Das Icon ist ein simples Vektor-Symbol aus
        # LVGL-Kreisen (siehe _draw_weather_icon()) - keine Bild-Datei,
        # kein Unicode/Emoji-Symbol, da sich Sonderzeichen auf diesem
        # Display schon früh als unzuverlässig herausgestellt haben
        # (siehe ascii_text.py).
        row = lv.obj(card.content_parent())
        row.set_size(card.w - 2 * card.padding, 90)
        row.set_style_bg_opa(0, 0)
        row.set_style_border_width(0, 0)
        row.set_style_pad_all(0, 0)
        row.remove_flag(lv.obj.FLAG.SCROLLABLE)
        row.set_flex_flow(lv.FLEX_FLOW.ROW)
        row.set_flex_align(lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
        row.set_style_pad_column(16, 0)

        icon = lv.obj(row)
        icon.set_size(72, 72)
        icon.set_style_bg_opa(0, 0)
        icon.set_style_border_width(0, 0)
        icon.set_style_pad_all(0, 0)
        icon.remove_flag(lv.obj.FLAG.SCROLLABLE)

        # Temperatur ("Hero-Zahl", 48pt) - direkt als lv.label statt über
        # card.add_label(), da sie hier Teil der eigenen Icon-Zeile ist,
        # nicht der normalen Kachel-Spalte.
        temp = lv.label(row)
        temp.set_text("--")
        temp.set_style_text_font(lv.font_montserrat_48, 0)
        temp.set_style_text_color(_hex(COLORS["fg"]), 0)

        desc = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        stats = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        self._parts[cfg["id"]] = {
            "kind": "weather", "icon": icon, "icon_group": None,
            "temp": temp, "desc": desc, "stats": stats, "cfg": cfg,
        }

    # Regen-Blau ist bewusst NICHT Teil von theme.py/COLORS - rein
    # dekorativ fürs Wetter-Icon, keine Status-Bedeutung wie die anderen
    # Farben dort. Gleicher Blauton wie die "Extern"-Kurven im Web-UI.
    _WEATHER_ICON_RAIN_BLUE = "#3d7fff"
    # Silbrig-helles Mond-Grau, ebenfalls rein dekorativ (siehe oben) -
    # bewusst NICHT reines Weiß/COLORS["fg"], damit sich der Mond optisch
    # vom hellen "fg" der Sterne daneben abhebt (siehe _draw_weather_icon()
    # "clear_night"-Zweig).
    _WEATHER_ICON_MOON_SILVER = "#d8d8e0"

    def _draw_weather_icon(self, icon, group):
        """Zeichnet ein einfaches Wetter-Symbol aus LVGL-Kreisen (die
        einzige Grundform, die sich in diesem Projekt bisher überall
        zuverlässig verhalten hat, siehe traffic_light.py/sound_light.py)
        - kein Bild, kein Unicode/Emoji. icon.clean() entfernt zuerst alle
        vorherigen Formen, bevor neu gezeichnet wird (einfacher und
        robuster als einzelne Formen wiederzuverwenden/umzufärben)."""
        icon.clean()

        def dot(cx, cy, d, color):
            o = lv.obj(icon)
            o.set_size(d, d)
            o.remove_flag(lv.obj.FLAG.SCROLLABLE)
            o.set_style_radius(lv_const.RADIUS_CIRCLE, 0)
            o.set_style_border_width(0, 0)
            o.set_style_bg_color(_hex(color), 0)
            o.set_pos(cx - d // 2, cy - d // 2)

        gray = COLORS["fg_faint"]
        dark_gray = COLORS["fg_dim"]
        amber = COLORS["amber"]

        if group == "clear":
            dot(36, 36, 48, amber)
        elif group == "clear_night":
            # Mond (heller Kreis, leicht kleiner/versetzt als die Sonne
            # bei "clear") + drei kleine "Sterne" drumherum - dieselbe
            # Kreis-Bauweise wie alle anderen Icons hier. BEWUSST kein
            # ausgeschnittener Halbmond (bräuchte eine zum Karten-
            # Hintergrund exakt passende "Ausstanz"-Farbe, die je nach
            # Theme hell/dunkel unterschiedlich wäre, siehe theme.py) -
            # ein voller heller Kreis liest sich in diesem winzigen
            # 72x72-Format ohnehin kaum von einem Halbmond unterscheidbar.
            dot(40, 38, 38, self._WEATHER_ICON_MOON_SILVER)
            dot(14, 16, 7, COLORS["fg"])
            dot(60, 16, 6, COLORS["fg"])
            dot(58, 56, 6, COLORS["fg"])
        elif group == "cloudy":
            dot(24, 40, 34, gray)
            dot(44, 32, 40, gray)
            dot(54, 44, 30, gray)
        elif group == "fog":
            # Waagerechte Reihen statt einer Wolken-Silhouette - optisch
            # klar von "cloudy" unterscheidbar, gleiche Kreis-Bauweise.
            for cy in (22, 36, 50):
                for cx in (16, 36, 56):
                    dot(cx, cy, 16, gray)
        elif group in ("rain", "snow", "storm"):
            cloud_color = dark_gray if group == "storm" else gray
            dot(22, 26, 30, cloud_color)
            dot(40, 20, 36, cloud_color)
            dot(54, 30, 26, cloud_color)
            if group == "rain":
                drop_color = self._WEATHER_ICON_RAIN_BLUE
            elif group == "snow":
                drop_color = COLORS["fg"]
            else:
                drop_color = amber
            dot(22, 58, 11, drop_color)
            dot(38, 63, 11, drop_color)
            dot(54, 58, 11, drop_color)
        # unbekannte/fehlende Gruppe -> Icon bleibt leer, kein Absturz

    def _fetch_weather(self, parts, data=None):
        # Direkter Open-Meteo-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_weather(parts["cfg"])
        if not data or not data.get("ok"):
            parts["temp"].set_text("--")
            parts["desc"].set_text((data or {}).get("msg") or STRINGS["mm.weather.unavailable"])
            parts["stats"].set_text("")
            return
        group = data.get("group")
        if group != parts.get("icon_group"):
            # Nur neu zeichnen, wenn sich die Kategorie tatsächlich
            # geändert hat (z.B. "clear" -> "rain") - spart unnötige
            # LVGL-Objekt-Erstellung bei jedem Refresh, wenn sich am
            # Wetter gerade nichts ändert.
            try:
                self._draw_weather_icon(parts["icon"], group)
                parts["icon_group"] = group
            except Exception as e:
                print("Wetter-Icon konnte nicht gezeichnet werden:", e)
        unit = data.get("unit", "C")
        # Eine Nachkommastelle statt gerundet auf ganze Grad (z.B. "21.4°C"
        # statt "21°C") - genauer, und macht die größere Schrift (48pt,
        # siehe _build_weather) sichtbar lebendiger, da sich die Anzeige
        # zwischen Aktualisierungen auch bei kleinen Änderungen bewegt.
        temp_val = data.get("temperature")
        parts["temp"].set_text("%.1f°%s" % (temp_val, unit) if temp_val is not None else "--")
        parts["desc"].set_text(data.get("description", ""))
        # Feuchte und Wind jeweils auf eigener Zeile (echter Zeilenumbruch
        # statt eines Trennzeichens) - bei einem Trennzeichen in einer
        # Zeile ist der Text zu lang für die Kachelbreite und bricht an
        # einer zufälligen/ungünstigen Stelle mitten im Wort um.
        lines = []
        if data.get("humidity") is not None:
            lines.append("%s %d%%" % (STRINGS["mm.weather.humidity"], round(data["humidity"])))
        if data.get("wind") is not None:
            lines.append("%s %d km/h" % (STRINGS["mm.weather.wind"], round(data["wind"])))
        parts["stats"].set_text("\n".join(lines))

    # ---- Aktien ----
    def _build_stocks(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.stocks.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Labels pro Zeile (Ticker gedimmt, Wert farbig) - siehe
        # _build_crypto oben für die ausführliche Begründung.
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 34)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            name_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
            value_label = lv.label(row)
            value_label.set_style_text_font(lv.font_montserrat_24, 0)
            rows.append((name_label, value_label))
        self._parts[cfg["id"]] = {"kind": "stocks", "rows": rows, "cfg": cfg}

    def _fetch_stocks(self, parts, data=None):
        # Direkter Yahoo-Finance-Abruf statt Magic-Mirror-Server-Proxy
        # (siehe widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_stocks(parts["cfg"])
        rows = parts["rows"]
        if not data or not data.get("ok") or not data.get("prices"):
            self._paint_message([n for n, v in rows], (data or {}).get("msg") or STRINGS["mm.crypto.no_data"])
            for _, v in rows:
                v.set_text("")
            return
        for i, (name_label, value_label) in enumerate(rows):
            if i >= len(data["prices"]):
                name_label.set_text("")
                value_label.set_text("")
                continue
            q = data["prices"][i]
            name_label.set_text(q.get("ticker", "?"))
            if q.get("price") is None:
                value_label.set_text(q.get("msg") or STRINGS["mm.stocks.na"])
                value_label.set_style_text_color(_hex(COLORS["fg_faint"]), 0)
                continue
            change = q.get("change24h") or 0
            sign = "+" if change >= 0 else ""
            value_label.set_text("%s%s %s%.2f%%" % (
                _format_price(q.get("price")), (" " + q["currency"]) if q.get("currency") else "", sign, change))
            value_label.set_style_text_color(_hex(COLORS["up"] if change >= 0 else COLORS["down"]), 0)

    # ---- Zitat ----
    def _build_quote(self, card, cfg):
        text = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"])
        author = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        self._parts[cfg["id"]] = {"kind": "quote", "text": text, "author": author}

    def _fetch_quote(self, parts, data=None):
        # Direkter ZenQuotes-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_quote({})
        if not data or not data.get("ok"):
            parts["text"].set_text((data or {}).get("msg") or STRINGS["mm.quote.unavailable"])
            parts["author"].set_text("")
            return
        parts["text"].set_text(data.get("text", ""))
        parts["author"].set_text(data.get("author", ""))

    # ---- Server-Status (Docker-Container, wie im ursprünglichen Magic-
    # Mirror-3000-Projekt) - echte farbige Kreise statt Text-Symbolen,
    # maximal 4 gleichzeitig sichtbar (ROWS_PER_PAGE), bei mehr Containern
    # rotiert die Anzeige seitenweise durch (wie News/Warnungen) ----
    def _build_server_status(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.server.default_title"],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        summary = card.add_label("", font=lv.font_montserrat_24, color=COLORS["accent"])
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 32)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.START, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            row.set_style_pad_column(10, 0)
            dot = lv.obj(row)
            dot.set_size(16, 16)
            dot.set_style_radius(lv_const.RADIUS_CIRCLE, 0)
            dot.set_style_border_width(0, 0)
            dot.remove_flag(lv.obj.FLAG.SCROLLABLE)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            name_label.set_style_text_color(_hex(COLORS["fg"]), 0)
            rows.append((dot, name_label))
        self._parts[cfg["id"]] = {
            "kind": "server_status", "summary": summary, "rows": rows,
            "containers": [], "page": 0, "cfg": cfg,
            # AUDIT-FIX: "cfg" fehlte hier bisher komplett, obwohl der
            # Hintergrund-Fetcher (_BACKGROUND_FETCHERS["server_status"])
            # exakt das über parts["cfg"] braucht (siehe widget_sources.py::
            # fetch_server_status(widget_cfg) - liest widget_cfg["base_url"]).
            # Ohne diesen Eintrag warf jeder einzelne Hintergrund-Abruf ein
            # KeyError("cfg"), das fetch_worker._worker() abfängt und in ein
            # ganz normal aussehendes "Hintergrund-Abruf fehlgeschlagen: 'cfg'"-
            # Fehlerergebnis verwandelt (siehe dortigen Except-Block) - das
            # Widget ging dadurch bei JEDEM Versuch in Backoff und zeigte nie
            # echte Container-Daten, unabhängig davon, ob der AIDA-SSE-Server
            # erreichbar war oder nicht. Das war der eigentliche Grund für
            # das gemeldete "Docker-Widget geht nicht zuverlässig".
        }
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 15),
                                    lambda: self._repaint_pages(cfg["id"], "containers",
                                                                 self._paint_server_page))

    def _fetch_server_status(self, parts, data=None):
        # AUDIT-FIX: früher über den alten, per Default deaktivierten
        # Magic-Mirror-Server-Mechanismus (cfg["server"]/ApiClient/
        # self._safe_get()). Läuft jetzt wie pc_status/climate_ext über
        # eine eigene, pro Widget konfigurierbare base_url (siehe
        # widget_sources.py::fetch_server_status()) - dafür muss ein
        # Server erreichbar sein, der unter /api/server-status ein JSON
        # wie {"ok": true, "running": 3, "total": 5, "containers": [{"name":
        # "...", "status": "running"|"..."}]} liefert (siehe
        # aida_sse_server.py und ursprüngliches Magic-Mirror-3000-Projekt).
        if data is None:
            data = widget_sources.fetch_server_status(parts["cfg"])
        if not data or not data.get("ok"):
            parts["summary"].set_text((data or {}).get("msg") or STRINGS["mm.server.unavailable"])
            self._paint_message([n for d, n in parts["rows"]], "")
            for d, n in parts["rows"]:
                d.set_style_bg_color(_hex(COLORS["fg_faint"]), 0)
            parts["containers"] = []
            return
        parts["summary"].set_text(STRINGS["mm.server.summary"] % (data.get("running", 0), data.get("total", 0)))
        parts["containers"] = data.get("containers", [])
        parts["page"] = 0
        self._paint_server_page(parts)

    def _paint_server_page(self, parts):
        rows = parts["rows"]
        containers = parts["containers"]
        if not containers:
            self._paint_message([n for d, n in rows], STRINGS["mm.server.no_containers"])
            for d, n in rows:
                d.set_style_bg_color(_hex(COLORS["fg_faint"]), 0)
            return
        chunk = containers[parts["page"] * ROWS_PER_PAGE: (parts["page"] + 1) * ROWS_PER_PAGE]
        for i, (dot, name_label) in enumerate(rows):
            if i < len(chunk):
                c = chunk[i]
                running = c.get("status") == "running"
                dot.set_style_bg_color(_hex(COLORS["up"] if running else COLORS["red"]), 0)
                name_label.set_text(c.get("name", "?"))
            else:
                dot.set_style_bg_color(_hex(COLORS["bg"]), 0)
                name_label.set_text("")

    # ---- DC-Monitor (Nutzerwunsch: Textwidget für die Micro-Datacenter-
    # Überwachung, bis 2x2 Kacheln, 20s-Takt) ----
    # Aufbau: Statuszeile (Status + Health, farbig nach level), Headline
    # (max. 2 Zeilen) und die KI-/Regel-Kurzfassung als Fließtext, der den
    # restlichen Platz der Kachel füllt und am Ende mit "..." gekürzt wird.
    DC_LEVEL_COLORS = ("up", "accent", "amber", "red")   # 0 OK, 1 Beobachten, 2 Warnung, 3 Kritisch

    def _build_dc_monitor(self, card, cfg):
        # Eigener Titel je Dashboard (Web-UI -> Dashboard -> DC-Monitor -> "Titel der Kachel"); Umlaute werden
        # wie bei anderen Nutzernamen umgeschrieben, da die Display-Schrift keine Sonderzeichen sicher kann.
        card.add_title(to_ascii((cfg.get("title") or "").strip()) or "KI-WIDGET", font=lv.font_montserrat_24,
                       color=COLORS["accent"])
        font = lv.font_montserrat_24
        line_h = _font_line_height(font, 27)
        width = max(card.w - 2 * card.padding, 40)
        body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 60)
        align = getattr(card, "align", None)

        def _label(color, max_lines):
            lbl = lv.label(card.content_parent())
            lbl.set_width(width)
            lbl.set_style_text_font(font, 0)
            lbl.set_style_text_color(_hex(COLORS[color]), 0)
            _apply_text_align(lbl, align)
            lbl.set_text("")
            if max_lines:
                _set_label_wrap(lbl)
                lbl.set_height(_size_content())
                lbl.set_style_max_height(line_h * max_lines + 2, 0)
            card.place(lbl)
            return lbl

        status = _label("fg_dim", 1)
        headline = _label("fg", 2)
        # Fließtext: feste Höhe = Restplatz, "..." am Ende bei Überlänge
        used = line_h * 3 + 16
        summary_lines = max(1, (body_h - used) // line_h)
        summary = lv.label(card.content_parent())
        summary.set_width(width)
        summary.set_height(line_h * summary_lines)
        summary.set_style_text_font(font, 0)
        summary.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
        _apply_text_align(summary, align)
        _set_label_dots(summary)
        summary.set_text(STRINGS.get("mm.loading", "lade..."))
        card.place(summary)

        self._parts[cfg["id"]] = {"kind": "dc_monitor", "status": status, "headline": headline,
                                   "summary": summary, "cfg": cfg}

    def _fetch_dc_monitor(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_dc_monitor(parts["cfg"])
        if not data or not data.get("ok"):
            parts["status"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            parts["status"].set_text("nicht verfuegbar")
            parts["headline"].set_text("")
            parts["summary"].set_text((data or {}).get("msg") or "keine Daten")
            return
        color = COLORS[self.DC_LEVEL_COLORS[data.get("level", 0)]]
        status_text = data.get("status_text") or ""
        health = data.get("health")
        if health is not None:
            try:
                status_text = "%s  |  Health %d%%" % (status_text, int(health))
            except (TypeError, ValueError):
                pass
        parts["status"].set_style_text_color(_hex(color), 0)
        parts["status"].set_text(status_text)
        parts["headline"].set_style_text_color(_hex(color), 0)
        parts["headline"].set_text(data.get("headline") or "")
        parts["summary"].set_text(data.get("summary") or "")

    # ---- DC-Monitor-Ampel (Nutzerwunsch: KI-Einschätzung als Ampel, gleiche
    # Optik wie Luftqualitäts-/Akustik-Ampel) - Kreis in der Farbe des
    # Levels mit Status-Text, darunter der Health-Wert als große Zahl.
    # Dieselbe Datenquelle wie das Text-Widget (GET <base_url>/api/widget). ----
    def _build_dc_monitor_light(self, card, cfg):
        card.add_title(to_ascii((cfg.get("title") or "").strip()) or "KI-STATUS", font=lv.font_montserrat_24,
                       color=COLORS["accent"])
        light = TrafficLight(card.content_parent(), diameter=58)
        card.place(light)
        value = card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"])
        self._parts[cfg["id"]] = {"kind": "dc_monitor_light", "light": light, "value": value, "cfg": cfg}
        try:
            light.set(COLORS["fg_faint"], STRINGS.get("mm.loading", "lade..."))
        except Exception:
            pass

    def _fetch_dc_monitor_light(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_dc_monitor(parts["cfg"])
        if not data or not data.get("ok"):
            parts["light"].set(COLORS["fg_faint"], "nicht verfuegbar")
            parts["value"].set_text("--")
            return
        color = COLORS[self.DC_LEVEL_COLORS[data.get("level", 0)]]
        parts["light"].set(color, data.get("status_text") or "")
        health = data.get("health")
        try:
            parts["value"].set_text("%d%%" % int(health))
        except (TypeError, ValueError):
            parts["value"].set_text("--")

    # ---- Warnungen ----
    # Nutzerwunsch (wie im Magic-Mirror-Projekt): die aktive Meldung
    # bekommt einen RAHMEN in der Farbe des Ereignisses (amber/rot), der
    # die komplette Meldung umschließt - auch über ZWEI Zeilen.
    #
    # Dynamisch (Nutzerwunsch): Rahmen + Innenabstand kosten Textbreite,
    # wodurch Meldungen, die vorher genau in 2 Zeilen passten, auf 3
    # umbrachen. Deshalb wird pro Meldung gemessen und die erste Stufe aus
    # WARN_LAYOUTS genommen, bei der der Text in WARN_MAX_LINES Zeilen passt:
    #   1. normaler Rahmen (Abstand 8, Rand 3), Schrift 24
    #   2. schmaler Rahmen  (Abstand 3, Rand 2), Schrift 24
    #   3. schmaler Rahmen mit kleinerer Schrift (22/20/18 - nur die, die
    #      in der Firmware tatsächlich vorhanden sind)
    # Passt keine Stufe in 2 Zeilen, wächst der Rahmen dynamisch auf 3+
    # Zeilen (so viele, wie in die Kachel passen), siehe _fit_warning_text().
    WARN_MAX_LINES = 2
    WARN_PAD_V = 4
    # (Innenabstand links/rechts, Randstärke, Schriftname)
    WARN_LAYOUTS = (
        (8, 3, "font_montserrat_24"),
        (3, 2, "font_montserrat_24"),
        (3, 2, "font_montserrat_22"),
        (3, 2, "font_montserrat_20"),
        (3, 2, "font_montserrat_18"),
    )

    def _build_warnings(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.warn.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        frame_w = max(card.w - 2 * card.padding, 20)

        # Nur Stufen mit tatsächlich vorhandener Schrift behalten.
        layouts = []
        for pad_h, border, font_name in self.WARN_LAYOUTS:
            font = getattr(lv, font_name, None)
            if font is not None:
                layouts.append((pad_h, border, font, _font_line_height(font, 27)))

        # Rahmen-Container: Breite fest (volle Kachelbreite), Höhe folgt
        # dem Inhalt - 1 Zeile => flacher Rahmen, 2 Zeilen => Rahmen
        # wächst mit und umschließt beide Zeilen.
        frame = lv.obj(card.content_parent())
        frame.set_width(frame_w)
        frame.set_height(_size_content())
        frame.set_style_pad_top(self.WARN_PAD_V, 0)
        frame.set_style_pad_bottom(self.WARN_PAD_V, 0)
        frame.set_style_radius(10, 0)
        frame.set_style_border_width(0, 0)
        frame.set_style_bg_opa(0, 0)
        frame.remove_flag(lv.obj.FLAG.SCROLLABLE)
        frame.remove_flag(lv.obj.FLAG.CLICKABLE)

        text = lv.label(frame)
        _set_label_wrap(text)
        # Textausrichtung wie bei den anderen Kacheln: linke Spalte
        # linksbündig, Mitte zentriert, rechte Spalte rechtsbündig (card.align
        # kommt aus GridLayout.h_align()). Das Label hat im Rahmen eine feste
        # Breite, die Ausrichtung gilt daher für jede umbrochene Zeile.
        _apply_text_align(text, getattr(card, "align", None))
        text.set_height(_size_content())
        text.set_style_text_color(_hex(COLORS["up"]), 0)
        text.set_text("")

        # Verfügbare Höhe unter dem Titel - begrenzt, wie weit der Rahmen
        # bei langen Meldungen nach unten wachsen darf.
        body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 30)
        parts = {"kind": "warnings", "text": text, "frame": frame, "frame_w": frame_w, "body_h": body_h,
                 "layouts": layouts, "items": [], "idx": 0, "cfg": cfg}
        self._parts[cfg["id"]] = parts
        self._apply_warning_layout(parts, layouts[0], framed=False)
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 8),
                                    lambda: self._repaint_warning(cfg["id"]))

    def _apply_warning_layout(self, parts, layout, framed):
        """Eine Layout-Stufe (siehe WARN_LAYOUTS) anwenden. Die Textbreite
        hängt von Abstand+Rand ab; ohne Rahmen (keine Warnung/Fehler) wird
        der Rand nur unsichtbar, die Breite bleibt gleich wie gerahmt."""
        pad_h, border, font, line_h = layout
        frame, text = parts["frame"], parts["text"]
        frame.set_style_pad_left(pad_h, 0)
        frame.set_style_pad_right(pad_h, 0)
        frame.set_style_border_width(border if framed else 0, 0)
        text.set_width(max(parts["frame_w"] - 2 * (pad_h + border), 10))
        text.set_style_text_font(font, 0)
        # Begrenzung vorerst aufheben, damit gemessen werden kann.
        text.set_style_max_height(10000, 0)
        parts["layout"] = layout

    def _warning_max_lines(self, parts, layout):
        """Wie viele Zeilen passen mit dieser Layout-Stufe höchstens in die
        Kachel (Kachelhöhe minus Titel, Rahmen und Innenabstand)?"""
        pad_h, border, font, line_h = layout
        free_h = parts["body_h"] - 2 * (self.WARN_PAD_V + border) - 4
        return max(1, free_h // max(line_h, 1))

    def _measure_warning_lines(self, parts, layout, message, framed):
        """Layout anwenden, Text setzen und die Zeilenzahl messen. Gibt
        None zurück, wenn Messen auf dieser Firmware nicht geht."""
        text = parts["text"]
        self._apply_warning_layout(parts, layout, framed)
        text.set_text(message)
        try:
            text.update_layout()
            height = text.get_height()
        except Exception as e:
            print("Warnungen: Textmessung fehlgeschlagen:", e)
            return None
        line_h = max(layout[3], 1)
        return max(1, (height + line_h // 2) // line_h)

    def _fit_warning_text(self, parts, message, framed):
        """Text setzen und passende Layout-Stufe wählen (Nutzerwunsch:
        Rahmen wächst dynamisch mit der Meldung):
          1. Passt die Meldung in WARN_MAX_LINES (2) Zeilen, gewinnt die
             erste Stufe aus WARN_LAYOUTS, die das schafft (wie bisher).
          2. Sonst darf die Meldung - und damit der Rahmen - auf 3 oder
             mehr Zeilen wachsen, so viele wie in die Kachel passen. Dabei
             wird die größte Schrift genommen, mit der der komplette Text
             noch in die Kachel passt.
          3. Passt selbst das nicht, kleinste Stufe und nach der letzten
             Zeile, die in die Kachel passt, abschneiden."""
        text = parts["text"]
        layouts = parts["layouts"]
        measured = []
        chosen = None
        for layout in layouts:
            lines = self._measure_warning_lines(parts, layout, message, framed)
            if lines is None:
                # Messen nicht möglich -> schmalen Rahmen nehmen und bis
                # zur Kachelhöhe anzeigen.
                chosen = layouts[1] if len(layouts) > 1 else layouts[0]
                break
            measured.append((layout, lines))
            if lines <= self.WARN_MAX_LINES:
                chosen = layout
                break
        if chosen is None:
            for layout, lines in measured:
                if lines <= self._warning_max_lines(parts, layout):
                    chosen = layout
                    break
        if chosen is None:
            chosen = layouts[-1]
        if parts.get("layout") is not chosen:
            self._apply_warning_layout(parts, chosen, framed)
            text.set_text(message)
        # Höchstens so viele Zeilen, wie in die Kachel passen - der Rahmen
        # (Höhe = Inhalt) wächst dadurch mit und umschließt alle Zeilen.
        line_h = chosen[3]
        text.set_style_max_height(line_h * self._warning_max_lines(parts, chosen) + 4, 0)

    def _fetch_warnings(self, parts, data=None):
        # Direkter Abruf von warnung.bund.de statt Magic-Mirror-Server-
        # Proxy (siehe widget_sources.py) - braucht einen Amtlichen
        # Regionalschlüssel (ARS) in der Widget-Config.
        if data is None:
            data = widget_sources.fetch_warnings(parts["cfg"])
        if not data or not data.get("ok"):
            parts["items"] = []
            self._set_warning_frame(parts, None)
            parts["text"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            self._fit_warning_text(parts, (data or {}).get("msg") or STRINGS["mm.warn.unavailable"], False)
            return
        warnings = data.get("warnings", [])
        parts["items"] = warnings
        parts["idx"] = 0
        if not warnings:
            self._set_warning_frame(parts, None)
            parts["text"].set_style_text_color(_hex(COLORS["up"]), 0)
            self._fit_warning_text(parts, STRINGS["mm.warn.none"], False)
        else:
            self._paint_warning(parts, warnings[0])

    def _repaint_warning(self, widget_id):
        parts = self._parts.get(widget_id)
        if not parts:
            return
        items = parts["items"]
        if not items:
            return
        parts["idx"] = (parts["idx"] + 1) % len(items)
        self._paint_warning(parts, items[parts["idx"]])

    @staticmethod
    def _warning_color(warning):
        # Ampel-Prinzip wie bei der Luftqualität: amber/rot - "severity"
        # kommt schon fertig klassifiziert von widget_sources.py::
        # fetch_warnings() ("critical"/"moderate").
        severity_color = {"critical": COLORS["red"], "moderate": COLORS["amber"]}
        return severity_color.get(warning.get("severity"), COLORS["up"])

    def _set_warning_frame(self, parts, color_hex):
        """Rahmen in Ereignisfarbe (color_hex) setzen oder ausblenden (None).
        Leicht eingefärbter Hintergrund (ca. 12%) wie im Magic Mirror."""
        frame = parts.get("frame")
        if frame is None:
            return
        if color_hex is None:
            frame.set_style_border_width(0, 0)
            frame.set_style_bg_opa(0, 0)
        else:
            # Randstärke setzt _fit_warning_text() je nach Layout-Stufe.
            frame.set_style_border_color(_hex(color_hex), 0)
            frame.set_style_border_opa(255, 0)
            frame.set_style_bg_color(_hex(color_hex), 0)
            frame.set_style_bg_opa(30, 0)

    def _paint_warning(self, parts, warning):
        color = self._warning_color(warning)
        self._set_warning_frame(parts, color)
        parts["text"].set_style_text_color(_hex(color), 0)
        self._fit_warning_text(parts, warning.get("title", ""), True)

    def _paint_warning_text(self, label, warning):
        # Alte Signatur (nur Label) - bleibt für evtl. Aufrufer in
        # dashboard.py erhalten, setzt aber nur die Textfarbe.
        label.set_style_text_color(_hex(self._warning_color(warning)), 0)
        label.set_text(warning.get("title", ""))

    # ---- Luftqualität (Magic-Mirror-Variante, unabhängig vom eigenen BME688-Widget) ----
    def _build_air_quality_mirror(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.aqi.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # 48pt statt 24pt - wie die Temperatur im Wetter-Widget/der Score
        # im lokalen Luftqualität-Widget (screens/dashboard.py), damit alle
        # "Hero-Zahl"-Kacheln optisch einheitlich wirken.
        value = card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"])
        label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        # Zusätzliche Messwerte (PM2.5/PM10/Ozon) wie im Core2-Referenz-
        # widget (dort als eigene Zeilen rechts neben der AQI-Ampel) - hier
        # als eine zusätzliche Zeile, gleiche Farbe wie die Windgeschwindigkeit
        # im Wetter-Widget (fg_faint).
        details = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        self._parts[cfg["id"]] = {"kind": "air_quality_mirror", "value": value, "label": label,
                                   "details": details, "cfg": cfg}

    def _fetch_air_quality_mirror(self, parts, data=None):
        # Direkter Open-Meteo-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - Außenluft, unabhängig vom lokalen BME688.
        if data is None:
            data = widget_sources.fetch_air_quality(parts["cfg"])
        if not data or not data.get("ok"):
            parts["value"].set_text("--")
            parts["label"].set_text((data or {}).get("msg") or STRINGS["mm.aqi.unavailable"])
            parts["details"].set_text("")
            return
        aqi = data.get("aqi")
        parts["value"].set_text(str(round(aqi)) if aqi is not None else "--")
        band = ("good" if aqi is not None and aqi <= 40 else
                "moderate" if aqi is not None and aqi <= 80 else "poor")
        band_key = {"good": "mm.aqi.good", "moderate": "mm.aqi.moderate", "poor": "mm.aqi.poor"}[band]
        parts["value"].set_style_text_color(_hex(
            COLORS["up"] if band == "good" else COLORS["amber"] if band == "moderate" else COLORS["red"]), 0)
        parts["label"].set_text("%s%s" % (STRINGS[band_key], (" - " + data["location"]) if data.get("location") else ""))

        # PM2.5/PM10 zusammen auf einer Zeile (kurz genug), Ozon auf einer
        # eigenen zweiten Zeile darunter (echter Zeilenumbruch statt
        # Trennzeichen, gleicher Grund wie beim Wetter-Widget oben).
        pm_bits = []
        if data.get("pm25") is not None:
            pm_bits.append("PM2.5 %.1f" % data["pm25"])
        if data.get("pm10") is not None:
            pm_bits.append("PM10 %.1f" % data["pm10"])
        lines = []
        if pm_bits:
            lines.append(" - ".join(pm_bits))
        if data.get("ozone") is not None:
            lines.append("%s %.1f" % (STRINGS["mm.aqi.ozone"], data["ozone"]))
        parts["details"].set_text("\n".join(lines))

    # ---- Elbe-Pegel ----
    def _build_elbe_pegel(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.pegel.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        value = card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg"])
        station = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        self._parts[cfg["id"]] = {"kind": "elbe_pegel", "value": value, "station": station, "cfg": cfg}

    def _fetch_elbe_pegel(self, parts, data=None):
        # Direkter PEGELONLINE/WSV-Abruf statt Magic-Mirror-Server-Proxy
        # (siehe widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_elbe_pegel(parts["cfg"])
        if not data or not data.get("ok"):
            parts["value"].set_text("--")
            parts["station"].set_text((data or {}).get("msg") or STRINGS["mm.pegel.unavailable"])
            return
        trend = {1: " (+)", -1: " (-)"}.get(_sign(data.get("trend")), "")
        parts["value"].set_text("%s %s%s" % (data.get("value_cm", "--"), data.get("unit", "cm"), trend))
        parts["station"].set_text(data.get("station_name", ""))

    # ---- Apocalypse EWS ----
    def _build_ews(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.ews.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # 48pt statt 24pt - wie Uhr/Wetter/Luftqualität/Raumklima, damit
        # alle "Hero-Zahl"-Kacheln optisch einheitlich wirken.
        level = card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"])
        stats = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        self._parts[cfg["id"]] = {"kind": "ews", "level": level, "stats": stats}

    def _fetch_ews(self, parts, data=None):
        # Direkter Abruf des öffentlichen JSON-Snapshots statt Magic-
        # Mirror-Server-Proxy (siehe widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_ews({})
        if not data or not data.get("ok"):
            parts["level"].set_text("--")
            parts["stats"].set_text((data or {}).get("msg") or STRINGS["mm.ews.unavailable"])
            return
        lvl = data.get("emergency_level")
        parts["level"].set_text(str(lvl) if lvl is not None else "--")
        color_key = "up" if (lvl or 0) <= 2 else "amber" if lvl == 3 else "red"
        parts["level"].set_style_text_color(_hex(COLORS[color_key]), 0)
        z = data.get("z_score")
        parts["stats"].set_text(STRINGS["mm.ews.stats"] % (
            round(data.get("concurrent_count") or 0), round(data.get("baseline_mean") or 0),
            ("%.2f" % z) if z is not None else "--"))

    # ---- DEFCON ----
    def _build_defcon(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.defcon.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Labels pro Zeile (Name gedimmt, Wert farbig nach
        # Schweregrad) statt einem kombinierten Text - ein einzelnes LVGL-
        # Label kann nur EINE Farbe auf einmal haben, siehe Core2-Vorbild
        # (dort zwei getrennte d.text()-Aufrufe für Name/Wert).
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 34)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            name_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
            value_label = lv.label(row)
            value_label.set_style_text_font(lv.font_montserrat_24, 0)
            value_label.set_style_text_color(_hex(COLORS["fg"]), 0)
            rows.append((name_label, value_label))
        self._parts[cfg["id"]] = {"kind": "defcon", "rows": rows, "regions": [], "page": 0, "cfg": cfg}
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 15),
                                    lambda: self._repaint_pages(cfg["id"], "regions",
                                                                 self._paint_defcon_page))

    def _fetch_defcon(self, parts, data=None):
        # Direkter Abruf des nutzereigenen DEFCON-Endpunkts statt Magic-
        # Mirror-Server-Proxy (siehe widget_sources.py) - URL/API-Key
        # kommen aus der Widget-Config ("url"/"api_key").
        if data is None:
            data = widget_sources.fetch_defcon(parts["cfg"])
        if not data or not data.get("ok"):
            self._paint_message([n for n, v in parts["rows"]], (data or {}).get("msg") or STRINGS["mm.defcon.unavailable"])
            for _, v in parts["rows"]:
                v.set_text("")
            parts["regions"] = []
            return
        parts["regions"] = data.get("regions", [])
        parts["page"] = 0
        if not parts["regions"]:
            self._paint_message([n for n, v in parts["rows"]], STRINGS["mm.defcon.no_regions"])
            for _, v in parts["rows"]:
                v.set_text("")
        else:
            self._paint_defcon_page(parts)

    def _paint_defcon_page(self, parts):
        rows = parts["rows"]
        chunk = parts["regions"][parts["page"] * ROWS_PER_PAGE:(parts["page"] + 1) * ROWS_PER_PAGE]
        # Farbe nach Schweregrad, wie im Core2-Referenzwidget (rot/amber/
        # grün) - severity kommt schon fertig klassifiziert von
        # widget_sources.py::_defcon_severity() mit.
        severity_color = {"critical": COLORS["red"], "warning": COLORS["amber"], "normal": COLORS["up"]}
        for i, (name_label, value_label) in enumerate(rows):
            if i < len(chunk):
                r = chunk[i]
                name_label.set_text(r.get("name", "?"))
                value_label.set_text("%.1f" % r.get("value", 0))
                value_label.set_style_text_color(_hex(severity_color.get(r.get("severity"), COLORS["fg"])), 0)
            else:
                name_label.set_text("")
                value_label.set_text("")

    # ---- Komplimente (lokale Konfigurationsdaten, kein API-Call) ----
    def _build_compliments(self, card, cfg):
        text = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"])
        self._parts[cfg["id"]] = {"kind": "compliments", "text": text,
                                   "items": cfg.get("items", []), "idx": 0}
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 10),
                                    lambda: self._repaint_compliment(cfg["id"]))
        self._repaint_compliment(cfg["id"])

    def _repaint_compliment(self, widget_id):
        parts = self._parts[widget_id]
        items = [i for i in parts["items"] if i]
        if not items:
            parts["text"].set_text(STRINGS["mm.compliments.no_items"])
            return
        parts["idx"] = (parts["idx"] + 1) % len(items)
        parts["text"].set_text(to_ascii(items[parts["idx"]]))

    # ---- Notizen (lokale Konfigurationsdaten, kein API-Call) ----
    # ---- Logo (eigenes PNG als Bild, bis zu 2 Kacheln breit) - siehe
    # tools/png_to_lvgl.py für die Umwandlung. Diese Firmware hat KEINEN
    # PNG-Decoder eingebaut (bestätigt per diagnose_image.py), deshalb
    # rohe, bereits entpackte RGB565A8-Pixeldaten statt einer echten PNG-
    # Datei (bestätigt funktionierend per diagnose_image_raw.py) - erster
    # Einsatz von lv.image in diesem Projekt, daher komplett in try/except
    # abgesichert.
    def _build_logo(self, card, cfg):
        filename = cfg.get("file")
        err_msg = None
        dsc = None
        raw = None
        if not filename:
            err_msg = "Keine Datei konfiguriert"
        else:
            try:
                with open(filename, "rb") as f:
                    header = f.read(4)
                    w = header[0] | (header[1] << 8)
                    h = header[2] | (header[3] << 8)
                    pixel_bytes = w * h * 2
                    rgb565_data = f.read(pixel_bytes)
                    alpha_data = f.read(w * h)
                if len(rgb565_data) != pixel_bytes or len(alpha_data) != w * h:
                    raise ValueError("Datei unvollständig/beschädigt")
                raw = rgb565_data + alpha_data
                dsc = lv.image_dsc_t({
                    "header": {"w": w, "h": h, "cf": lv.COLOR_FORMAT.RGB565A8},
                    "data_size": len(raw),
                    "data": raw,
                })
                img = lv.image(card.content_parent())
                img.set_src(dsc)
                img.center()
            except Exception as e:
                err_msg = "Logo konnte nicht geladen werden: %s" % e
                print("_build_logo:", err_msg)

        if err_msg:
            card.add_label(err_msg, font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        # dsc/raw hier im eigenen, garantiert lebendigen Dict festhalten
        # (NICHT als Attribut am lv.image-Objekt selbst - das erlauben
        # diese nativen LVGL-Objekte nicht, siehe Fehlermeldung beim
        # ersten Testlauf: "'image' object has no attribute '_logo_dsc'")
        # - sonst könnte der Garbage Collector die Rohdaten einsammeln,
        # während lv.image sie noch zur Anzeige braucht.
        self._parts[cfg["id"]] = {"kind": "logo", "_dsc": dsc, "_raw": raw}

    def _build_todo(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.todo.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        row_w = card.w - 2 * card.padding
        rows_per_page = _todo_rows_for_card(card, cfg.get("_row_span", 1))
        rows = []
        for _ in range(rows_per_page):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 40)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            # Antippbar machen (fürs Abhaken direkt auf dem Display, siehe
            # _toggle_todo_item()) - erweiterter Treffbereich wie bei den
            # Licht/Steckdose-Schaltern, da eine ganze Zeile ein kleineres
            # Ziel als ein Schalter ist.
            row.add_flag(lv.obj.FLAG.CLICKABLE)
            row.set_ext_click_area(10)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.START, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            row.set_style_pad_column(12, 0)

            box = lv.obj(row)
            box.set_size(26, 26)
            box.set_style_radius(4, 0)
            box.set_style_border_width(2, 0)
            box.set_style_border_color(_hex(COLORS["fg_faint"]), 0)
            box.set_style_bg_opa(0, 0)
            box.remove_flag(lv.obj.FLAG.SCROLLABLE)

            label = lv.label(row)
            label.set_style_text_font(lv.font_montserrat_24, 0)
            label.set_style_text_color(_hex(COLORS["fg"]), 0)

            rows.append({"row": row, "box": box, "label": label})

        widget_id = cfg["id"]
        self._parts[widget_id] = {
            "kind": "todo", "rows": rows, "items": list(cfg.get("items", [])),
            "page": 0, "rows_per_page": rows_per_page,
        }
        for i, r in enumerate(rows):
            r["row"].add_event_cb(self._make_todo_toggle_handler(widget_id, i), lv.EVENT.CLICKED, None)

        self._paint_todo_page(widget_id)
        # Nur rotieren lassen, wenn tatsächlich mehr Einträge da sind, als
        # auf eine Seite passen - sonst unnötig alle paar Sekunden dieselbe
        # Seite neu zeichnen.
        if len(cfg.get("items", [])) > rows_per_page:
            self._start_rotation_timer(widget_id, cfg.get("rotation_s", 8),
                                        lambda: self._advance_todo_page(widget_id))

    def _make_todo_toggle_handler(self, widget_id, row_index_in_page):
        # Eigene Methode statt Lambda direkt in der Schleife oben, damit
        # jede Zeile ihren EIGENEN, zum Aufbauzeitpunkt festen Index
        # bekommt (das übliche "späte Bindung in Schleifen"-Problem, siehe
        # gleiches Muster bei den Atom-Schalter-Handlern). Absicherung
        # läuft über @lvgl_safe_callback (Optimierungs-Backlog Punkt 2)
        # statt über ein eigenes try/except.
        @lvgl_safe_callback(label="Notiz-Umschaltung %s[%d]" % (widget_id, row_index_in_page))
        def _handler(e):
            self._toggle_todo_item(widget_id, row_index_in_page)
        return _handler

    def _toggle_todo_item(self, widget_id, row_index_in_page):
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        abs_index = parts["page"] * parts["rows_per_page"] + row_index_in_page
        if abs_index >= len(items):
            return  # leere Zeile angetippt (weniger Einträge als Zeilen) - nichts zu tun
        items[abs_index]["done"] = not items[abs_index].get("done")
        self._paint_todo_page(widget_id)

        # AUDIT-FIX (Nutzer-Meldung: der Haken erscheint immer erst mit
        # spürbarer Verzögerung) - config.save() schreibt BLOCKIEREND auf
        # den Flash-Speicher und lief bisher direkt hier, im selben
        # Hauptthread-Callback wie der obige _paint_todo_page()-Aufruf.
        # Da genau dieser Hauptthread auch für das LVGL-Rendering
        # zuständig ist, wurde das fertig gezeichnete Bild erst NACH dem
        # Flash-Zugriff tatsächlich an den Bildschirm geschickt - der
        # Haken "hing" dadurch sichtbar nach. Gleiches Prinzip wie bei den
        # Licht-/Steckdosen-Schaltern und dem WLED-Widget (siehe
        # dashboard.py::_make_atom_toggle_handler()/_ha_send_desired(),
        # widget_catalog.py::_wled_send_desired()): das eigentliche
        # Speichern läuft jetzt im Hintergrund-Thread (fetch_worker.
        # bg_submit(), KEIN LVGL-Zugriff dort) - der sichtbare Haken kommt
        # dadurch ohne Verzögerung direkt vom obigen _paint_todo_page().
        fetch_worker.bg_submit("todo_save:%s" % widget_id,
                                lambda: self._save_todo_items(widget_id))

    def _save_todo_items(self, widget_id):
        """Läuft im Hintergrund-Thread (KEIN LVGL-Zugriff!) - siehe
        _toggle_todo_item() oben. Liest self._parts[widget_id]["items"]
        ERST HIER ab (kein Snapshot vom Antipp-Zeitpunkt) - bei mehreren
        schnellen Antipp-Vorgängen hintereinander wird so immer der
        zuletzt gültige Stand gespeichert ("letzter Tipp gewinnt", gleiches
        Prinzip wie bei _wled_send_desired()/_ha_send_desired())."""
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        # Frisch von der Platte laden, NICHT ein evtl. veraltetes
        # cfg-Objekt weiterverwenden (gleiches Prinzip wie bei den
        # Speichern-Endpunkten in web_server.py), damit ein gleichzeitig
        # im Web-UI geöffnetes /notes nach einem Neuladen den aktuellen
        # Stand sieht statt etwas zu überschreiben.
        try:
            fresh_cfg = config.load()
            # Bugfix (Multi-Dashboard-Feature): hier
            # stand noch fresh_cfg["screens"]["dashboard"]["widgets"] - die
            # alte Einzel-Struktur, die es seit "screens.dashboards"
            # (Liste aus 2 Profilen) nicht mehr gibt. todo_widget war
            # dadurch IMMER None, das Speichern lief still ins Leere -
            # ein auf dem Display abgehaktes Notiz-Item sah zwar sofort
            # richtig aus (_paint_todo_page() lief ja), verschwand aber
            # beim nächsten Neustart/Live-Reload wieder, ohne dass
            # irgendwo eine sichtbare Fehlermeldung aufgetaucht wäre.
            # Das Widget gehört zwangsläufig zum gerade AKTIVEN Profil
            # (nur dessen DashboardScreen ist überhaupt gebaut/sichtbar,
            # wenn diese Methode durch einen Antipp-Callback ausgelöst wurde).
            profiles = fresh_cfg.get("screens", {}).get("dashboards", [])
            active_id = fresh_cfg.get("screens", {}).get("active_dashboard_id")
            active_profile = next((p for p in profiles if p.get("id") == active_id),
                                   profiles[0] if profiles else {})
            widgets = active_profile.get("widgets", [])
            todo_widget = next((w for w in widgets if w.get("id") == widget_id), None)
            if todo_widget is not None:
                todo_widget["items"] = items
                config.save(fresh_cfg)
        except Exception as e:
            print("Notiz-Speichern fehlgeschlagen:", e)

    def _advance_todo_page(self, widget_id):
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        rpp = parts["rows_per_page"]
        page_count = max(1, (len(items) + rpp - 1) // rpp)
        parts["page"] = (parts["page"] + 1) % page_count
        self._paint_todo_page(widget_id)

    def _paint_todo_page(self, widget_id):
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        rpp = parts["rows_per_page"]
        start = parts["page"] * rpp
        chunk = items[start:start + rpp]
        for i, r in enumerate(parts["rows"]):
            if i < len(chunk):
                it = chunk[i]
                done = bool(it.get("done"))
                r["label"].set_text(to_ascii(it.get("text", "")))
                r["label"].set_style_text_color(_hex(COLORS["fg_faint"] if done else COLORS["fg"]), 0)
                # Umrandung bewusst IMMER grau (Nutzerwunsch), auch wenn erledigt:
                # erledigt = grün gefüllt, offen = grau umrandet und leer.
                r["box"].remove_flag(lv.obj.FLAG.HIDDEN)
                r["box"].set_style_bg_color(_hex(COLORS["up"]), 0)
                r["box"].set_style_bg_opa(255 if done else 0, 0)
                r["box"].set_style_border_color(_hex(COLORS["fg_faint"]), 0)
            else:
                r["label"].set_text("" if items else STRINGS["mm.todo.no_items"])
                # Leere Zeile (weniger Einträge als Zeilen): Box ausblenden.
                # Vorher blieb hier die Farbe der vorherigen Seite stehen
                # (grüne Umrandung an Zeilen ohne Eintrag nach dem Umblättern).
                r["box"].set_style_bg_opa(0, 0)
                r["box"].set_style_border_color(_hex(COLORS["fg_faint"]), 0)
                r["box"].add_flag(lv.obj.FLAG.HIDDEN)

    # ---- Umweltstation (nutzt denselben Sensor wie environment.py) ----
    def _build_env_sensor_mirror(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.env.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        stats = card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg"])
        iaq = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        quake = card.add_label("", font=lv.font_montserrat_24, color=COLORS["up"])
        self._parts[cfg["id"]] = {"kind": "env_sensor_mirror", "stats": stats, "iaq": iaq, "quake": quake}

    def _fetch_env_sensor_mirror(self, parts):
        if self.air is None:
            parts["stats"].set_text("--")
            parts["iaq"].set_text(STRINGS["mm.env.unavailable"])
            return
        reading = self.air.read()
        if not reading.ok:
            parts["stats"].set_text("--")
            parts["iaq"].set_text(reading.msg or STRINGS["mm.env.unavailable"])
            return
        parts["stats"].set_text("%.1f° - %.0f%%" % (
            reading.temp_c or 0, reading.humidity or 0))
        if reading.iaq_score is not None:
            band = ("excellent" if reading.iaq_score >= 80 else "good" if reading.iaq_score >= 60 else
                    "moderate" if reading.iaq_score >= 40 else "poor" if reading.iaq_score >= 20 else "very_poor")
            parts["iaq"].set_text("IAQ %.0f - %s" % (reading.iaq_score, STRINGS["mm.iaq." + band]))
        else:
            parts["iaq"].set_text(STRINGS["iaq.calibrating"])

        if self.accel is not None:
            accel_reading = self.accel.read()
            if accel_reading.ok:
                triggered = accel_reading.quake.get("triggered", False)
                parts["quake"].set_text("%s: %s" % (
                    STRINGS["mm.env.earthquake_label"],
                    STRINGS["mm.env.quake_alert"] if triggered else STRINGS["mm.env.quake_calm"]))
                parts["quake"].set_style_text_color(_hex(COLORS["red"] if triggered else COLORS["up"]), 0)

    # ---- WLED-Lichtsteuerung (Nutzerwunsch: ein Widget, Farbrad +
    # Helligkeit + Ein/Aus, steuert ALLE konfigurierten WLED-Geräte
    # synchron, siehe config.py DEFAULTS["wled_lights"]) ----
    def _build_wled_light(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.wled.default_title"],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        widget_id = cfg["id"]
        if not _HAS_LVGL:
            return
        r_slider = g_slider = b_slider = slider = switch = status_label = None
        try:
            body_w = max(card.w - 2 * card.padding, 10)
            body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 10)

            row = lv.obj(card.content_parent())
            row.set_size(body_w, body_h)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_EVENLY, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)

            # AUDIT-FIX (Nutzer-Meldung + Boot-Log: "'module' object has no
            # attribute 'colorwheel'"): "lv.colorwheel" existiert auf
            # diesem lvgl-Binding NICHT (vermutlich ein schlankerer Build
            # ohne dieses "Extra"-Widget, ähnliche Einschränkung wie beim
            # bereits bekannten lv.chart ohne set_axis_tick()) - der
            # gesamte Widget-Aufbau brach deshalb bei JEDEM Boot mit einer
            # Exception ab und zeigte nur die statische "nicht erreichbar"-
            # Ersatzkachel, unabhängig vom tatsächlichen WLAN-/Geräte-
            # Zustand. Ersatz: drei einfache R/G/B-Schieberegler
            # (lv.slider - an anderer Stelle im Projekt bereits
            # nachweislich funktionsfähig, siehe burger_menu.py-
            # Helligkeitsregler) statt eines LVGL-"Extra"-Widgets, dessen
            # Verfügbarkeit auf dieser Firmware nicht gegeben ist.
            colors_w = max(int(body_w * 0.5), 90)
            colors = lv.obj(row)
            colors.set_size(colors_w, body_h)
            colors.set_style_bg_opa(0, 0)
            colors.set_style_border_width(0, 0)
            colors.set_style_pad_all(0, 0)
            colors.remove_flag(lv.obj.FLAG.SCROLLABLE)
            colors.set_flex_flow(lv.FLEX_FLOW.COLUMN)
            colors.set_flex_align(lv.FLEX_ALIGN.SPACE_EVENLY, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)

            def _make_color_slider(parent, accent_hex):
                s = lv.slider(parent)
                s.set_width(max(colors_w - 16, 40))
                s.set_range(0, 255)
                s.set_value(255, lv_const.ANIM_OFF)
                # ANNAHME (nicht auf echter Hardware verifiziert): PART.
                # INDICATOR/PART.KNOB sind Standard-LVGL-Enums (kein
                # "Extra"-Feature wie colorwheel) - falls die Regler
                # trotzdem farblos bleiben, bitte melden, ist aber rein
                # kosmetisch (Funktion/Steuerung bleibt unabhängig davon
                # intakt, siehe try/except).
                try:
                    s.set_style_bg_color(_hex(accent_hex), lv.PART.INDICATOR)
                    s.set_style_bg_color(_hex(accent_hex), lv.PART.KNOB)
                except Exception:
                    pass
                return s

            r_slider = _make_color_slider(colors, "#e05a4e")
            g_slider = _make_color_slider(colors, "#4caf6a")
            b_slider = _make_color_slider(colors, "#4a7fd6")

            side_w = max(body_w - colors_w - 24, 60)
            side = lv.obj(row)
            side.set_size(side_w, body_h)
            side.set_style_bg_opa(0, 0)
            side.set_style_border_width(0, 0)
            side.set_style_pad_all(0, 0)
            side.remove_flag(lv.obj.FLAG.SCROLLABLE)
            side.set_flex_flow(lv.FLEX_FLOW.COLUMN)
            side.set_flex_align(lv.FLEX_ALIGN.SPACE_EVENLY, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)

            # Nutzerwunsch: Schalter-Optik/Treffbereich wie bei den Atom-/
            # Home-Assistant-Schaltern (siehe dashboard.py::_style_switch()/
            # _build_relay_pair() - grauer AUS-, grüner AN-Zustand, plus
            # vergrößerter Treffbereich per set_ext_click_area). Dieselben
            # beiden set_style_bg_color()-Aufrufe hier direkt inline, da
            # widget_catalog.py (Basisklasse) nicht von dashboard.py
            # importiert - _style_switch() dort ist umgekehrt für ALLE
            # Schalter-Widgets gedacht und kann diese Basisklasse nicht
            # zusätzlich importieren, ohne einen Zirkelbezug zu riskieren.
            switch = lv.switch(side)
            switch.set_size(80, 40)
            switch.set_style_bg_color(_hex(COLORS["fg_dim"]), lv.PART.MAIN)
            switch.set_style_bg_color(_hex(COLORS["up"]), lv.PART.INDICATOR | lv.STATE.CHECKED)
            switch.set_ext_click_area(20)

            slider = lv.slider(side)
            slider.set_width(max(side_w - 16, 40))
            slider.set_range(0, 255)
            slider.set_value(128, lv_const.ANIM_OFF)

            # Nutzerwunsch: die Status-Beschriftung unter dem Helligkeits-
            # regler weg - der Schalter zeigt AN/AUS jetzt schon selbst
            # farblich an (wie bei den Atom-/HA-Schaltern). Label bleibt wie
            # bei _build_ha_switch()/_build_relay_pair() bewusst bestehen
            # (nur unsichtbar), damit _fetch_wled_light() beim Anwenden von
            # Fehlermeldungen/Zustand nicht extra abgesichert werden muss.
            status_label = lv.label(side)
            status_label.set_text("--")
            status_label.set_style_text_font(lv.font_montserrat_24, 0)
            status_label.set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            status_label.add_flag(lv.obj.FLAG.HIDDEN)
        except Exception as e:
            print("_build_wled_light: Aufbau fehlgeschlagen (%s):" % widget_id, e)
            card.add_label(STRINGS["mm.wled.unavailable"], font=lv.font_montserrat_24, color=COLORS["fg_faint"])
            r_slider = g_slider = b_slider = slider = switch = status_label = None

        self._parts[widget_id] = {
            "kind": "wled_light", "r_slider": r_slider, "g_slider": g_slider,
            "b_slider": b_slider, "slider": slider, "switch": switch,
            "status": status_label, "cfg": cfg,
        }

        # Events NUR hier im Hauptthread verdrahtet - die Handler selbst
        # lesen die LVGL-Objekte ebenfalls nur hier (siehe
        # _make_wled_handler()), der eigentliche Netzwerk-Versand läuft
        # danach im Hintergrund-Thread über fetch_worker.bg_submit(),
        # ohne dass dieser je ein LVGL-Objekt anfasst.
        for s in (r_slider, g_slider, b_slider, slider):
            if s is not None:
                s.add_event_cb(self._make_wled_handler(widget_id), lv.EVENT.RELEASED, None)
        if switch is not None:
            switch.add_event_cb(self._make_wled_handler(widget_id), lv.EVENT.VALUE_CHANGED, None)

    def _make_wled_handler(self, widget_id):
        """Geschlossen über widget_id - gleiches "letzter Tipp gewinnt"-
        Prinzip wie dashboard.py::_make_ha_toggle_handler(): Werte werden
        HIER im Hauptthread aus den LVGL-Objekten gelesen (das darf NUR
        hier passieren, NIE im Hintergrund-Thread) und als reines Zahlen-
        Dict an self._wled_desired übergeben; der Hintergrund-Thread
        (_wled_send_desired()) schickt danach nur noch diese Zahlen los,
        ohne selbst je ein LVGL-Objekt zu berühren. Absicherung gegen eine
        Exception im Callback über @lvgl_safe_callback (siehe
        lvgl_safety.py-Docstring)."""
        @lvgl_safe_callback(label="WLED-Widget %s" % widget_id)
        def _handler(e):
            parts = self._parts.get(widget_id)
            if parts is None:
                return
            cmd = {}
            r_slider = parts.get("r_slider")
            g_slider = parts.get("g_slider")
            b_slider = parts.get("b_slider")
            if r_slider is not None and g_slider is not None and b_slider is not None:
                cmd["rgb"] = (r_slider.get_value(), g_slider.get_value(), b_slider.get_value())
            slider = parts.get("slider")
            if slider is not None:
                cmd["bri"] = slider.get_value()
            switch = parts.get("switch")
            if switch is not None:
                cmd["on"] = switch.has_state(lv.STATE.CHECKED)
            self._wled_desired[widget_id] = cmd
            fetch_worker.bg_submit("wled_cmd:%s" % widget_id,
                                    lambda: self._wled_send_desired(widget_id))
        return _handler

    def _wled_send_desired(self, widget_id):
        """Läuft im Hintergrund-Thread (KEIN LVGL-Zugriff!) - schickt den
        ZULETZT gewünschten Zustand an ALLE konfigurierten WLED-Geräte
        (siehe widget_sources.py::set_wled_state()). Der tatsächliche
        Erfolg/Status spiegelt sich erst beim nächsten regulären
        _fetch_wled_light()-Zyklus (FETCH_INTERVAL_S["wled_light"], siehe
        oben) im Widget wider, NICHT direkt hier - diese Funktion darf ja
        kein LVGL anfassen."""
        cmd = self._wled_desired.pop(widget_id, None)
        if cmd is None:
            return
        widget_sources.set_wled_state(self.wled_devices, **cmd)

    def _fetch_wled_light(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_wled_state(self.wled_devices)
        status = parts.get("status")
        if not data or not data.get("ok"):
            if status is not None:
                status.set_text((data or {}).get("msg") or STRINGS["mm.wled.unavailable"])
            return
        if status is not None:
            status.set_text(STRINGS["mm.wled.on"] if data.get("on") else STRINGS["mm.wled.off"])
        r_slider = parts.get("r_slider")
        if r_slider is not None and data.get("r") is not None:
            r_slider.set_value(data.get("r"), lv_const.ANIM_OFF)
        g_slider = parts.get("g_slider")
        if g_slider is not None and data.get("g") is not None:
            g_slider.set_value(data.get("g"), lv_const.ANIM_OFF)
        b_slider = parts.get("b_slider")
        if b_slider is not None and data.get("b") is not None:
            b_slider.set_value(data.get("b"), lv_const.ANIM_OFF)
        slider = parts.get("slider")
        if slider is not None and data.get("bri") is not None:
            slider.set_value(data.get("bri"), lv_const.ANIM_OFF)
        switch = parts.get("switch")
        if switch is not None:
            if data.get("on"):
                switch.add_state(lv.STATE.CHECKED)
            else:
                switch.clear_state(lv.STATE.CHECKED)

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

    # ------------------------------------------------------------------
    # Gemeinsame Helfer
    # ------------------------------------------------------------------
    def _safe_get(self, path):
        try:
            return self.api.get_json(path)
        except Exception as e:
            return {"ok": False, "msg": str(e)}

    def _paint_message(self, rows, message):
        if rows:
            rows[0].set_text(message)
            for row in rows[1:]:
                row.set_text("")

    def _repaint_pages(self, widget_id, list_key, paint_fn):
        parts = self._parts.get(widget_id)
        if not parts or not parts.get(list_key):
            return
        page_count = max(1, (len(parts[list_key]) + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE)
        parts["page"] = (parts["page"] + 1) % page_count
        paint_fn(parts)

    # ------------------------------------------------------------------
    # refresh() - vom äußeren Poll-Task aufgerufen (siehe main.py). Holt
    # neue Daten nur für Widgets, deren FETCH_INTERVAL_S abgelaufen ist.
    #
    # Netzwerk-Widgets (siehe _BACKGROUND_FETCHERS) laufen jetzt über
    # einen Hintergrund-Thread (fetch_worker.py, per diagnose_thread.py
    # bestätigt echt parallel auf dem ESP32-P4) - der Hauptthread (LVGL/
    # Touch/Uhr) blockiert dadurch NICHT mehr während einer laufenden
    # Anfrage. Vorher lief das synchron und hat bei jedem Abruf die
    # GESAMTE Oberfläche für die Dauer der Anfrage eingefroren (auch die
    # Uhr, die einen eigenen 1s-Timer hat - "hängt gelegentlich 1-2s").
    #
    # Ablauf pro Zyklus:
    #   1. Alle seit dem letzten Zyklus im Hintergrund fertig gewordenen
    #      Ergebnisse abholen und anwenden (set_text() etc. - das darf
    #      NUR hier im Hauptthread passieren, nie im Hintergrund-Thread
    #      selbst, siehe fetch_worker.py-Docstring).
    #   2. Fällige Widgets ermitteln, nach Dringlichkeit relativ zum
    #      eigenen Intervall sortieren (kurze Intervalle bevorzugt).
    #   3. Für Netzwerk-Widgets: Hintergrund-Abruf ANSTOSSEN (nicht
    #      abwarten!) - läuft parallel weiter, Ergebnis kommt im
    #      nächsten oder übernächsten Zyklus über Schritt 1 zurück.
    #      Für rein lokale Widgets (z.B. env_sensor_mirror): weiterhin
    #      ganz normal synchron, kein Hintergrund-Thread nötig/sinnvoll.
    #
    # AUSNAHME - Boot-Burst: Der ALLERERSTE refresh()-Aufruf ignoriert
    # das MAX_FETCHES_PER_CYCLE-Limit komplett und stößt ALLE fälligen
    # Hintergrund-Abrufe auf einmal an (die Hintergrund-Kapazität selbst
    # bleibt trotzdem durch fetch_worker.MAX_CONCURRENT begrenzt) - so
    # ist das Dashboard gleich nach dem Boot zügig komplett befüllt.
    # ------------------------------------------------------------------
    MAX_FETCHES_PER_CYCLE = 3
    # Sensor-Widgets zählen NICHT gegen MAX_FETCHES_PER_CYCLE - sonst
    # könnten sie von gerade fälligen Online-Widgets (Wetter, News, ...)
    # verdrängt werden und den 20s-Takt um einen Zyklus verpassen.
    SENSOR_KINDS = ("climate_ext", "env_sensor_mirror", "dc_monitor", "dc_monitor_light")
    # time.time() hat auf dem Gerät nur Sekunden-Auflösung, und der
    # äußere Takt (main.py::dashboard_refresh_task) ist selbst 20s - ohne
    # Toleranz würde ein 20s-Widget bei "19s vergangen" einen ganzen
    # Zyklus überspringen (effektiv 40s).
    FETCH_TOLERANCE_S = 2

    def refresh(self):
        now = time.time()

        # Schritt 1: fertige Hintergrund-Ergebnisse anwenden.
        #
        # AUDIT-FIX (Nutzer-Meldung: nach Neustart direkt auf Dashboard 3
        # mit Extern-Diagramm-Widgets zeigte sich 4 Minuten lang gar
        # keine History, obwohl main.py::external_sensor_log_task() im
        # Hintergrund parallel dieselben externen Quellen unter den IDs
        # "ext_climate_0"/"ext_climate_1" abfragt - erst nach dem Wechsel
        # zum Sensor-Dashboard (wo dieser Screen hier NICHT mehr aktiv
        # ist) kamen kurz danach Daten an) - Ursache: collect_results()
        # OHNE widget_ids-Filter holt sich (und entfernt damit!) ALLE im
        # fetch_worker wartenden Ergebnisse, auch die von
        # external_sensor_log_task() für "ext_climate_0"/"ext_climate_1"
        # eingereichten - dieser Screen kennt diese IDs gar nicht (kein
        # Eintrag in self._parts), verwirft sie also einfach (continue
        # unten), OHNE dass external_sensor_log_task() sie je zu Gesicht
        # bekommt. Solange irgendein Dashboard-Screen aktiv ist (refresh()
        # läuft ja pro Zyklus vom äußeren Poll-Task, siehe main.py),
        # wurden die externen Messwerte so systematisch vor
        # external_histories abgefangen und verschluckt - die
        # Balken-/Liniendiagramme (reiner RAM-Zugriff auf genau diese
        # external_histories, siehe _chart_history_rows()) blieben daher
        # leer. Fix: wie schon bei update_pc_status() - nur die EIGENEN
        # IDs abholen, alles andere (fremde Hintergrund-Tasks wie
        # external_sensor_log_task()) unangetastet im fetch_worker lassen,
        # damit dessen eigener, gefilterter collect_results()-Aufruf die
        # Ergebnisse noch bekommt.
        for widget_id, data in fetch_worker.collect_results(widget_ids=list(self._parts.keys())).items():
            self._last_data[widget_id] = data  # Web-UI-Live-Spiegel, siehe __init__-Docstring
            parts = self._parts.get(widget_id)
            if parts is None:
                continue
            fetch_fn = getattr(self, "_fetch_" + parts["kind"], None)
            if fetch_fn:
                try:
                    fetch_fn(parts, data=data)
                except Exception as e:
                    print("Fehler beim Anwenden von Hintergrund-Daten (%s):" % widget_id, e)

        # Schritt 2: fällige Widgets sammeln + priorisieren.
        due = []
        for widget_id, parts in self._parts.items():
            kind = parts["kind"]
            if kind in ("clock", "todo", "pc_status", "logo", "bar_chart", "line_chart", "pressure_diff", "gauge",
                        "hub_climate", "hub_air_quality", "hub_noise", "hub_motion", "hub_cooling",
                        "hub_energy", "hub_system", "hub_diff"):
                # clock/todo/logo: ticken selbst bzw. sind rein statisch.
                # pc_status: läuft über einen eigenen, entkoppelten 3s-Task
                # (siehe update_pc_status() unten/main.py::pc_status_task()),
                # nicht über diesen 20s-Grundtakt.
                # bar_chart/line_chart/pressure_diff: reiner RAM-Zugriff
                # (siehe CHART_REFRESH_S oben), kein Netzwerk-Fetch -
                # eigener Rotations-Timer statt dieses fetch_worker-Zyklus.
                continue
            if fetch_worker.in_backoff(widget_id):
                # Kürzlich wiederholt fehlgeschlagen (siehe fetch_worker.py-
                # Docstring, Optimierungs-Backlog Punkt 5) - erst gar nicht
                # als "fällig" behandeln, sonst würde last_fetch nie
                # aktualisiert und die Dringlichkeit wüchse ungebremst
                # weiter, wodurch dieses eine aussichtslose Widget bei
                # jedem Zyklus die knappen MAX_FETCHES_PER_CYCLE-Plätze für
                # tatsächlich sendebereite andere Widgets wegnehmen würde.
                continue
            interval = FETCH_INTERVAL_S.get(kind, 300)
            last = self._last_fetch.get(widget_id, 0)
            elapsed = now - last
            if elapsed < interval - self.FETCH_TOLERANCE_S:
                continue
            urgency = elapsed / interval  # >= 1.0, größer = dringender
            due.append((urgency, widget_id, kind, parts))
        due.sort(key=lambda t: t[0], reverse=True)

        # Schritt 3: abarbeiten - Netzwerk-Widgets in den Hintergrund,
        # rein lokale Widgets weiterhin synchron.
        limit = len(due) if not self._first_refresh_done else self.MAX_FETCHES_PER_CYCLE
        sensor_due = [d for d in due if d[2] in self.SENSOR_KINDS]
        other_due = [d for d in due if d[2] not in self.SENSOR_KINDS]
        local_only = False
        if local_only_mode is not None:
            try:
                local_only = bool(local_only_mode())
            except Exception:
                local_only = False
        for urgency, widget_id, kind, parts in sensor_due + other_due[:limit]:
            if local_only and kind in LOCAL_DIRECT_KINDS:
                self._last_fetch[widget_id] = now
                asyncio.create_task(self._fetch_local_direct(widget_id, kind, parts))
                continue
            bg_fetcher = _BACKGROUND_FETCHERS.get(kind)
            if bg_fetcher is not None:
                # AUDIT-FIX (siehe _SHORT_BACKOFF_KWARGS-Kommentar oben) -
                # gilt jetzt fuer JEDEN _BACKGROUND_FETCHERS-Kind gleich,
                # nicht mehr nur fuer wled_light als Einzelfall.
                if fetch_worker.submit(widget_id, bg_fetcher, self, parts, **_SHORT_BACKOFF_KWARGS):
                    self._last_fetch[widget_id] = now
                # Sonst: Hintergrund-Kapazität gerade voll - last_fetch
                # NICHT aktualisieren, bleibt fällig fürs nächste Mal.
            else:
                self._last_fetch[widget_id] = now
                fetch_fn = getattr(self, "_fetch_" + kind, None)
                if fetch_fn:
                    fetch_fn(parts)
        self._first_refresh_done = True

    async def _fetch_local_direct(self, widget_id, kind, parts):
        """Direkter, nicht blockierender Abruf für LOCAL_DIRECT_KINDS im
        Access-Point-Modus (siehe local_only_mode oben)."""
        url_fn, parser = LOCAL_DIRECT_KINDS[kind]
        try:
            target = _split_http_url(url_fn(parts["cfg"]))
            if target is None:
                data = {"ok": False, "msg": "Keine http://-Adresse konfiguriert"}
            else:
                import sensor_hub
                status, body = await sensor_hub.http_get(target[0], target[1], timeout_ms=6000, max_bytes=16384)
                if status != 200:
                    data = {"ok": False, "msg": "HTTP %s" % status}
                else:
                    data = parser(json.loads(body))
        except Exception as e:
            data = {"ok": False, "msg": "nicht erreichbar: %s" % e}
        # Dashboard inzwischen neu aufgebaut? Dann nichts mehr anwenden.
        if self._parts.get(widget_id) is not parts:
            return
        self._last_data[widget_id] = data
        fetch_fn = getattr(self, "_fetch_" + kind, None)
        if fetch_fn:
            try:
                fetch_fn(parts, data=data)
            except Exception as e:
                print("Fehler beim Anwenden von Direkt-Daten (%s):" % widget_id, e)

    def update_pc_status(self):
        """Eigener, schneller (3s) Update-Pfad für Computer-Status-Widgets,
        unabhängig vom trägen 20s-Grundtakt der übrigen Online-Widgets -
        aufgerufen von main.py::pc_status_task(). Docker-Status bleibt
        bewusst am normalen, gedrosselten Weg (FETCH_INTERVAL_S) - eine
        lokale, aber nicht ganz so zeitkritische Info wie die CPU/GPU-
        Auslastung.

        WICHTIG: Läuft jetzt auch über den Hintergrund-Thread (siehe
        fetch_worker.py) statt blockierend im Hauptthread - das lief
        bisher versehentlich synchron, obwohl gerade DIESES Widget am
        häufigsten (alle 3s statt alle 15 Minuten) einen Netzwerk-Zugriff
        auslöst und damit der wahrscheinlichste verbleibende Grund für
        das gemeldete gelegentliche Hängen der Uhr war."""
        pc_status_ids = [wid for wid, parts in self._parts.items() if parts.get("kind") == "pc_status"]
        if not pc_status_ids:
            return

        # 1. Ergebnisse von einem vorherigen Aufruf anwenden, falls
        # inzwischen fertig geworden (siehe collect_results()-Docstring -
        # NUR unsere eigenen IDs, nicht die des normalen 20s-Zyklus).
        for widget_id, data in fetch_worker.collect_results(widget_ids=pc_status_ids).items():
            self._last_data[widget_id] = data  # Web-UI-Live-Spiegel, siehe __init__-Docstring
            parts = self._parts.get(widget_id)
            if parts is not None:
                try:
                    self._fetch_pc_status(parts, data=data)
                except Exception as e:
                    print("Fehler beim Anwenden von PC-Status-Daten:", e)

        # 2. Neuen Abruf im Hintergrund anstoßen (nicht abwarten!). Gleicher
        # zentraler kurzer Backoff wie für alle anderen _BACKGROUND_
        # FETCHERS-Kinds (siehe _SHORT_BACKOFF_KWARGS-Kommentar oben) -
        # vorher eine eigene, leicht abweichende Einzelfall-Regel
        # (3s..15s) an dieser Stelle.
        for widget_id in pc_status_ids:
            fetch_worker.submit(widget_id, _BACKGROUND_FETCHERS["pc_status"], self,
                                self._parts[widget_id], **_SHORT_BACKOFF_KWARGS)
