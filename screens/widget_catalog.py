"""
Widget-Katalog (Basisklasse WidgetCatalogScreen) - Karten-/Raster-System
(GridLayout/Card), generischer Widget-Dispatch (_build_widget() findet
_build_<typ>() per getattr()) und die gemeinsamen Kacheln beider
Betriebsarten (edition.py): Uhr, Wetter (Open-Meteo), KI-Widgets
(dc-monitor), Logo, Umweltstation.

Die Kacheln der Betriebsart kommen als Mixin dazu (nur der Teil der aktiven
Betriebsart wird geladen):
  online: screens/online_widgets.py (Kalender, News, Krypto, Aktien, Zitat,
          Server-/PC-Status, Warnungen, Luftqualität-Mirror, Elbe-Pegel,
          EWS, DEFCON, Komplimente, Notizen, WLED)
  hmi:    screens/chart_widgets.py (Diagramme/Gauges); SensorHub-, log-p-h-
          und h,x-Kacheln hängt screens/dashboard.py an.
Sensor- und Atom-Kacheln stehen in screens/dashboard.py (DashboardScreen
erbt von hier).

Datenquelle: Bis auf Server-Status holen inzwischen ALLE Widgets ihre
Daten DIREKT von öffentlichen, key-losen APIs (Open-Meteo, RSS-Feeds,
CoinGecko, Yahoo Finance, ZenQuotes, warnung.bund.de, PEGELONLINE, iCal -
siehe widget_sources.py, portiert aus dem vom Nutzer bereitgestellten
Core2-MiniDash-Referenzprojekt) - kein separater Magic-Mirror-Server mehr
nötig. Server-Status hat dafür (noch) keine sinnvolle direkte Entsprechung
und bleibt bewusst inaktiv (siehe config.py "server.enabled"). Notizen/
Komplimente sind reine Konfigurationsdaten (wcfg.items), kein API-Call.
Die Umweltstation nutzt denselben air_sensor_manager wie die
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
try:
    import ujson as json
except ImportError:
    import json
try:
    import uasyncio as asyncio
except ImportError:
    import asyncio
import config
from ascii_text import to_ascii
from theme import COLORS
from i18n import STRINGS
from lvgl_safety import lvgl_safe_callback
from widgets.grid_layout import GridLayout, parse_position
from widgets.card import Card, HEADER_HEIGHT, HEADER_GAP
from widgets import lv_const
from widgets.status_bar import StatusBar
from widgets.clock_widget import ClockWidget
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
    #   env_sensor_mirror - Umweltstation (interner BME688)
    "climate_ext": 20,
    # Wetter (Open-Meteo) - 15 Minuten reichen
    "weather": 900,
    # Umweltstation (Tab5-BME688) und KI-Widgets im 20-s-Takt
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

# Kurzer Backoff (3..20 s) für ALLE Netzwerk-Widgets: der fetch_worker-
# Standard (30 s..30 min) passt für dauerhaft tote Quellen, nicht für "WLAN
# kurz nach dem Boot noch nicht da", was alle Widgets gleichzeitig trifft.
_SHORT_BACKOFF_KWARGS = {"backoff_base_s": 3, "backoff_max_s": 20}

# Letzte erfolgreiche Daten je Widget, ÜBER Dashboard-Wechsel hinweg (Bugfix:
# ein frisch gewähltes Dashboard zeigte z.B. das Wetter erst nach einem neuen
# Abruf - oder gar nicht, solange der Hintergrund-Pool blockiert war). Beim
# Aufbau einer Kachel werden passende Daten sofort angezeigt; ist der Stand
# jünger als das Abruf-Intervall, gilt die Kachel als frisch geladen.
# widget_id -> (signatur, unix_zeit, daten)
_DATA_CACHE = {}
_CACHE_SKIP_KEYS = ("position", "col_span", "row_span", "enabled", "title", "_col_span", "_row_span")


def _cache_signature(kind, cfg):
    """Gleiche Daten nur bei gleichem Typ und gleicher Konfiguration (Ort,
    Symbole, Adresse ...) - Position/Größe/Titel spielen keine Rolle."""
    items = sorted((k, str(v)) for k, v in (cfg or {}).items() if k not in _CACHE_SKIP_KEYS)
    return kind + "|" + repr(items)


def _cache_store(widget_id, parts, data):
    if data and data.get("ok") and parts.get("kind") in _BACKGROUND_FETCHERS:
        _DATA_CACHE[widget_id] = (_cache_signature(parts["kind"], parts.get("cfg")), time.time(), data)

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
SPAN_LIMITS = {"clock": 2, "logo": 2, "noise_level": 2, "dc_monitor": 2,
               # online: News/Zitat/Komplimente ganze Breite; WLED: Farbrad
               # braucht Platz; Server-Status: Containernamen passen auf 2
               # Kacheln eher ganz hinein
               "news": 4, "compliments": 4, "quote": 4, "todo": 2,
               "wled_light": 2, "server_status": 2,
               # hmi: Diagramme/Gauge/Differenzdruck 1x1/2x1/1x2/2x2 (siehe ROW_SPAN_LIMITS)
               "pressure_diff": 2, "bar_chart": 2, "line_chart": 2, "gauge": 2,
               # CM4-SensorHub-Kacheln: Kälteanlage/Energie dürfen 2 breit sein
               "hub_cooling": 2, "hub_energy": 2,
               # log-p-h-/h,x-Diagramm und ihre Leistungsdaten: bis 2x2
               "hub_lgph": 2, "hub_hx": 2, "hub_lgph_values": 2, "hub_hx_values": 2}
# Analoge Begrenzung für row_span (Nutzerwunsch: Notiz-Widget soll auch
# nach unten 2 Kacheln nutzen dürfen) - eigenständig von SPAN_LIMITS
# (Spalten), da beide Richtungen unabhängig sinnvoll sein können. Andere
# Typen bleiben bei der Standardhöhe von 1 Zeile (kein Eintrag hier =
# Limit 1, siehe _build_widget()).
ROW_SPAN_LIMITS = {"todo": 2, "wled_light": 2, "server_status": 2,
                    "noise_level": 2, "dc_monitor": 2, "news": 2}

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
ROW_SPAN_LIMITS = {"bar_chart": 2, "line_chart": 2,
                    "pressure_diff": 2, "noise_level": 2, "dc_monitor": 2, "gauge": 2,
                    "hub_noise": 2, "hub_motion": 2, "hub_cooling": 2, "hub_energy": 2,
                    "hub_system": 2, "hub_diff": 2, "hub_lgph": 2, "hub_hx": 2,
                    "hub_lgph_values": 2, "hub_hx_values": 2}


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


def _sign(x):
    if x is None:
        return 0
    return 1 if x > 0 else (-1 if x < 0 else 0)


LOGO_DIR = "/flash/static"       # dort legt der Upload (web_server.py) die .bin-Dateien ab


def _logo_path(name):
    """Dateiname aus der Kachel -> vorhandener Pfad oder None. Aeltere Configs
    hatten nur "logo1.bin" ohne Ordner - der liegt nach dem Upload in /flash/static."""
    name = (name or "").strip()
    if not name:
        return None
    cands = [name] if name.startswith("/") else [LOGO_DIR + "/" + name, "/flash/" + name, name]
    try:
        import os
        for p in cands:
            try:
                os.stat(p)
                return p
            except OSError:
                pass
    except ImportError:
        pass
    return cands[0]


def _logo_dsc(w, h, raw):
    """LVGL-9-Bildbeschreibung fuer RGB565A8. Mit "magic" und "stride": je nach
    LVGL-9-Version verwirft der Decoder ein Bild ohne gueltige Kennung oder
    Zeilenlaenge stillschweigend (die Kachel blieb dann leer). Kennt die
    Firmware die Felder nicht, wird ohne sie gebaut."""
    cf = lv.COLOR_FORMAT.RGB565A8
    header = {"w": w, "h": h, "cf": cf, "stride": w * 2,
              "magic": getattr(lv, "IMAGE_HEADER_MAGIC", 0x19)}
    for drop in ((), ("magic",), ("magic", "stride")):
        hd = dict((k, v) for k, v in header.items() if k not in drop)
        try:
            return lv.image_dsc_t({"header": hd, "data_size": len(raw), "data": raw})
        except Exception as e:
            last = e
    raise last

class WidgetCatalogScreen:
    def __init__(self, screen_config, air_sensor_manager=None,
                 accel_source=None, parent=None, on_menu_pressed=None,
                 wled_devices=None, dashboard_tabs=None, active_tab_id=None,
                 on_tab_selected=None, api_client=None):
        if not _HAS_LVGL:
            raise RuntimeError("WidgetCatalogScreen benötigt lvgl/m5ui (nur auf der Tab5 verfügbar)")

        self.api = api_client
        self.air = air_sensor_manager
        # Betriebsart "online": WLED-Lichtsteuerung (ein Widget, ALLE Geräte
        # synchron) - geteilte Geräteliste (main.py liest sie einmal beim
        # Boot ein, siehe config.py DEFAULTS["wled_lights"]), NICHT pro
        # Widget konfiguriert. "_wled_desired" ist das "letzter Tipp
        # gewinnt"-Zwischenspeicher fürs Farbrad/Regler, siehe
        # screens/online_widgets.py::_make_wled_handler().
        self.wled_devices = wled_devices or []
        self._wled_desired = {}
        # Betriebsart "hmi": Beschleunigung/Erschütterung (BMI270), sonst None
        self.accel = accel_source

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
            # CHART_POINTS_BY_SPAN).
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
            self._apply_cached_data(widget_id)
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

    def _apply_cached_data(self, widget_id):
        """Zuletzt geladene Daten dieser Kachel sofort anzeigen (siehe _DATA_CACHE)."""
        parts = self._parts.get(widget_id)
        cached = _DATA_CACHE.get(widget_id)
        if not parts or not cached or parts.get("kind") not in _BACKGROUND_FETCHERS:
            return
        sig, ts, data = cached
        if sig != _cache_signature(parts["kind"], parts.get("cfg")):
            return
        fetch_fn = getattr(self, "_fetch_" + parts["kind"], None)
        if fetch_fn is None:
            return
        fetch_fn(parts, data=data)
        self._last_data[widget_id] = data
        # Noch frisch? Dann erst zum normalen Intervall neu abrufen.
        if time.time() - ts < FETCH_INTERVAL_S.get(parts["kind"], 300):
            self._last_fetch[widget_id] = ts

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
        # Herkunft + Zeit der Kurzfassung ("KI-Kurzfassung | 13:42 | vor 6 min"
        # bzw. "Regel (ohne KI) | Stand 13:47") in kleinerer Schrift
        meta_font = font
        for name in ("font_montserrat_20", "font_montserrat_18", "font_montserrat_16"):
            f = getattr(lv, name, None)
            if f is not None:
                meta_font = f
                break
        meta_h = _font_line_height(meta_font, 22)
        meta = lv.label(card.content_parent())
        meta.set_width(width)
        meta.set_style_text_font(meta_font, 0)
        meta.set_style_text_color(_hex(COLORS["fg_faint"]), 0)
        _apply_text_align(meta, align)
        _set_label_dots(meta)
        meta.set_height(meta_h)
        meta.set_text("")
        card.place(meta)
        # Fließtext: feste Höhe = Restplatz, "..." am Ende bei Überlänge
        used = line_h * 3 + meta_h + 20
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
                                   "meta": meta, "summary": summary, "cfg": cfg}

    def _fetch_dc_monitor(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_dc_monitor(parts["cfg"])
        if not data or not data.get("ok"):
            parts["status"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            parts["status"].set_text("nicht verfuegbar")
            parts["headline"].set_text("")
            parts["meta"].set_text("")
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
        src = data.get("summary_source")
        parts["meta"].set_style_text_color(
            _hex(COLORS["accent"] if src in ("ki", "ki-analyse") else COLORS["fg_faint"]), 0)
        parts["meta"].set_text(to_ascii(widget_sources.dc_summary_meta(data)))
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

    # ---- Notizen (lokale Konfigurationsdaten, kein API-Call) ----
    # ---- Logo (eigenes PNG als Bild, bis zu 2 Kacheln breit) - siehe
    # tools/png_to_lvgl.py für die Umwandlung. Diese Firmware hat KEINEN
    # PNG-Decoder eingebaut (bestätigt per diagnose_image.py), deshalb
    # rohe, bereits entpackte RGB565A8-Pixeldaten statt einer echten PNG-
    # Datei (bestätigt funktionierend per diagnose_image_raw.py) - erster
    # Einsatz von lv.image in diesem Projekt, daher komplett in try/except
    # abgesichert.
    def _build_logo(self, card, cfg):
        filename = _logo_path(cfg.get("file"))
        err_msg = None
        dsc = None
        raw = None
        if not filename:
            err_msg = "Kein Logo hochgeladen (Web-UI: Dashboard-Editor)"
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
                dsc = _logo_dsc(w, h, raw)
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
    # ------------------------------------------------------------------
    # refresh() - alle poll_interval_s vom dashboard_refresh_task (main.py).
    #   1. fertige Hintergrund-Ergebnisse anwenden (LVGL nur im Hauptthread)
    #   2. fällige Widgets nach Dringlichkeit relativ zum Intervall sortieren
    #   3. Netzwerk-Widgets: Abruf im fetch_worker ANSTOSSEN (nicht abwarten),
    #      lokale Widgets direkt aktualisieren
    # Der erste Aufruf nach dem Aufbau stößt alle fälligen Abrufe auf einmal
    # an (Kapazität begrenzt weiterhin fetch_worker.MAX_CONCURRENT).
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

        # Schritt 1: fertige Hintergrund-Ergebnisse anwenden. Nur die EIGENEN
        # Widget-IDs abholen - andere Aufträge (z.B. external_sensor_log_task()
        # mit "ext_climate_N") holt ihr Besitzer selbst ab.
        for widget_id, data in fetch_worker.collect_results(widget_ids=list(self._parts.keys())).items():
            self._last_data[widget_id] = data  # Web-UI-Live-Spiegel, siehe __init__-Docstring
            parts = self._parts.get(widget_id)
            if parts is None:
                continue
            _cache_store(widget_id, parts, data)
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
            if kind in ("clock", "logo", "todo", "pc_status",
                        "bar_chart", "line_chart", "pressure_diff", "gauge",
                        "hub_climate", "hub_air_quality", "hub_noise", "hub_motion", "hub_cooling",
                        "hub_energy", "hub_system", "hub_diff", "hub_lgph", "hub_hx",
                        "hub_lgph_values", "hub_hx_values"):
                # clock/todo/logo: ticken selbst bzw. sind rein statisch.
                # pc_status: eigener, entkoppelter 3s-Task (siehe
                # update_pc_status()/main.py::pc_status_task()).
                # Diagramme/SensorHub: reiner RAM-Zugriff, kein Netzwerk-Fetch
                # (eigener Takt bzw. refresh_hub_widgets()).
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
        _cache_store(widget_id, parts, data)
        fetch_fn = getattr(self, "_fetch_" + kind, None)
        if fetch_fn:
            try:
                fetch_fn(parts, data=data)
            except Exception as e:
                print("Fehler beim Anwenden von Direkt-Daten (%s):" % widget_id, e)

