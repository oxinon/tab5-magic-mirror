"""
Der EINE Dashboard-Screen - ersetzt die früheren drei Screens Environment,
Room Dashboard und Magic Mirror (siehe config.py für die
Vorgeschichte). Optisch/technisch eine Erweiterung von WidgetCatalogScreen
(gleiche Karten-Optik, gleicher Kachel-Mechanismus) um die Widget-Typen
aus den beiden anderen früheren Screens:

  - climate, air_quality, acoustic, equalizer, noise_level
    (früher screens/environment.py - lokale Tab5-Sensoren: BME688/
    Mikrofon/BMI270. BME688 selbst ist noch nicht an echte I2C-Pins
    angeschlossen (Abschnitt 2/8.3) - die Anzeige ist
    aber fertig verdrahtet und zeigt "nicht verfügbar", bis das geklärt
    ist, statt zu crashen.)
  - ha_entity, ha_switch
    (früher screens/room_dashboard.py - Home-Assistant-Sensoren und die
    beiden Schalter Licht/Steckdose)
  - climate, air_quality, acoustic, equalizer, noise_level, acceleration
    (lokale Tab5-Sensoren: BME688/Mikrofon/BMI270)
  - SensorHub-Kacheln (cm4_hub.py) und Atom-Relais-Paare (relay_pair)

Da nicht alle ~25 Widgets gleichzeitig in ein 4x3-Raster (12 Zellen)
passen, sind standardmäßig nur 12 aktiv - genau das gleiche Prinzip wie
vorher schon bei WidgetCatalogScreen (siehe screens/widget_catalog.py,
elbe_pegel/ews/defcon/compliments waren dort z.B. auch nur vorbereitet,
aber deaktiviert). Welche Widgets sichtbar sind und wo, wird über
config.json ("screens.dashboard.widgets[].enabled"/"position") gesteuert
und über das Web-UI (/dashboard) bearbeitbar - OHNE Scrollen: das
Dashboard soll auf einen Blick vollständig sichtbar sein.

Erbt von WidgetCatalogScreen (screens/widget_catalog.py), um dessen 16
Widget-Baumeister (_build_clock, _build_calendar, ...) UND den generischen
_build_widget()-Dispatch (getattr(self, "_build_" + widget_type)) sowie
die periodische API-Fetch-Logik in refresh() unverändert weiterzunutzen -
hier kommen nur die zusätzlichen Widget-Typen und ihr jeweiliger
Aktualisierungsweg (lokale Sensoren bzw. Home-Assistant-Polling statt
Magic-Mirror-Server-API) dazu.
Aktualisierungsweg (lokale Sensoren, SensorHub bzw. Atom-Polling) dazu.
"""

try:
    import lvgl as lv
    _HAS_LVGL = True
except ImportError:
    _HAS_LVGL = False

import time

import fetch_worker
from theme import COLORS
from i18n import STRINGS
try:
    from i18n import get_lang
except ImportError:  # ältere i18n.py ohne get_lang()
    def get_lang():
        return "de"
from lvgl_safety import lvgl_safe_callback
from widgets.card import Card, HEADER_HEIGHT, HEADER_GAP
from widgets.air_quality_light import AirQualityLight, score_to_level, LEVEL_COLOR_KEY
from widgets.sound_light import SoundLight
from widgets.equalizer import Equalizer
from widgets.acceleration_widget import AccelerationWidget
from sensors.microphone import LocalMicSource
from screens.widget_catalog import WidgetCatalogScreen
import edition

# Kacheln der Betriebsart (edition.py) als Mixin - nur der Teil der aktiven
# Betriebsart wird geladen (weniger RAM als beide zusammen).
if edition.IS_HMI:
    from screens.chart_widgets import ChartWidgetsMixin
    from screens.lgph_widget import LgphMixin
    from screens.hx_widget import HxMixin

    class _ModeMixin(LgphMixin, HxMixin, ChartWidgetsMixin):
        pass
else:
    from screens.online_widgets import OnlineWidgetsMixin as _ModeMixin

CARD_TITLE_KEYS = {
    "climate": "card.climate",
    "air_quality": "card.air_quality",
    "air_quality_ext1": "card.air_quality_ext1",
    "air_quality_ext2": "card.air_quality_ext2",
    "air_quality_ext3": "card.air_quality_ext3",
    "air_quality_ext4": "card.air_quality_ext4",
    "air_quality_ext5": "card.air_quality_ext5",
    "acoustic": "card.acoustic",
    "equalizer": "card.equalizer",
    "acceleration": "card.acceleration",
}


def _hex(color_hex):
    return lv.color_hex(int(color_hex.lstrip("#"), 16))


def _style_switch(switch):
    """Einheitliches Erscheinungsbild für ALLE Schalter-Widgets (Home
    Assistant UND Atom-Relais) - Nutzerwunsch: grauer Hintergrund im
    AUS-Zustand soll zum Grauton der Datums-Beschriftung passen (statt des
    helleren LVGL-Standardgraus), und im AN-Zustand grün statt des LVGL-
    Standard-Blaus. ANNAHME (nicht durch widgets/clock_widget.py verifiziert,
    da mir diese Datei nicht vorliegt): "fg_dim" ist der Grauton der
    Datums-Beschriftung - falls das beim Testen nicht genau passt, bitte
    Bescheid geben, dann exakt auf den richtigen COLORS-Wert ändern.
    "up" ist die schon vorhandene Grün-/Erfolgsfarbe aus theme.py, dieselbe,
    die z.B. auch für positive Zustände anderswo verwendet wird."""
    switch.set_style_bg_color(_hex(COLORS["fg_dim"]), lv.PART.MAIN)
    switch.set_style_bg_color(_hex(COLORS["up"]), lv.PART.INDICATOR | lv.STATE.CHECKED)


class DashboardScreen(_ModeMixin, WidgetCatalogScreen):
    def __init__(self, screen_config, air_sensor_manager, accel_source,
                 mic_source, history, atom_clients=None, sd_logger=None,
                 parent=None, on_menu_pressed=None, history_long=None,
                 dashboard_tabs=None, active_tab_id=None,
                 api_client=None, ha_client=None, wled_devices=None,
                 external_histories=None, external_sources_cfg=None,
                 on_tab_selected=None):
        self.mic = mic_source
        self.history = history
        # Für die neuen Diagramm-Widgets (Balken-/Liniendiagramm, siehe
        # widget_catalog.py::_build_chart_widget()) - dieselben In-RAM-
        # Ringpuffer, die main.py bereits für /sensors (SensorHistoryScreen)
        # und die Web-UI-Grafiken (web_server.py::get_ram_history) benutzt,
        # hier zusätzlich fürs Haupt-Dashboard verdrahtet. Rein additiv,
        # None-Defaults halten diese Klasse abwärtskompatibel zu jedem
        # Aufrufer, der (noch) nichts davon übergibt.
        self.history_long = history_long
        self.external_histories = external_histories or []
        self.external_sources_cfg = external_sources_cfg or []
        self.sd_logger = sd_logger
        # Betriebsart "online": Home Assistant (ha_entity/ha_switch), sonst None
        self.ha_client = ha_client
        # Clients für die gepairten M5Stack-Atom-2-Relais-Boards (Phase C -
        # inzwischen ZWEI unabhängige physische Boards,
        # je 2 Relais) - Liste, Index entspricht config.json
        # "atom_boards"[i] bzw. dem "board_index"-Feld eines
        # relay_pair-Widgets (siehe _build_relay_pair()). Leere Liste,
        # falls (noch) kein Atom-Board konfiguriert ist.
        self.atom_clients = atom_clients or []
        # Hintergrund-Abfragen (Atom), siehe poll_network_state():
        self._bg_seen = {}        # bg-Key -> zuletzt angewendete laufende Nummer
        self._ha_desired = {}     # entity_id -> gewuenschter Zustand (letzter Tipp gewinnt)
        self._atom_prev = {}      # board_index -> (relay_id, Zustand VOR dem Antippen, Ergebnis-Nr. davor)

        # WidgetCatalogScreen.__init__ setzt self.api/self.air/self.accel,
        # baut StatusBar + Grid und ruft _build_widget() für jeden Eintrag
        # auf - das deckt bereits ALLE Widget-Typen ab, die diese Klasse
        # zusätzlich definiert (_build_climate, _build_relay_pair, ...),
        # da _build_widget() generisch per getattr() dispatcht.
        super().__init__(screen_config, air_sensor_manager,
                          accel_source, parent, on_menu_pressed,
                          wled_devices=wled_devices, api_client=api_client,
                          dashboard_tabs=dashboard_tabs,
                          active_tab_id=active_tab_id,
                          on_tab_selected=on_tab_selected)

    # ---- Zusammengefasste Sensor-Kacheln (Aufräumen) ----
    # "climate" und "air_quality" gibt es nur noch EINMAL als Typ, die
    # Quelle steht im Feld "sensor" (dieselben Werte wie bei den Diagrammen):
    #   "internal"     - eigener BME688 des Tab5 (Standard)
    #   "ext1", "ext2" - externe Quellen von /sensors (RAM-Verlauf)
    #   "url"          - nur Klima: anderes Gerät mit eigener Adresse
    #                    (früher Typ "climate_ext", Feld "base_url")
    # Alte Typen (climate_ext, air_quality_ext1-5) stellt
    #   "hub1".."hub9" - Sensor-Slot des CM4-SensorHubs (cm4_hub.py)
    # Alte Typen (hub_climate, hub_air_quality) stellt
    # config.py::_migrate_sensor_tiles() beim Laden um.
    def _build_climate(self, card, cfg):
        sensor = cfg.get("sensor") or "internal"
        if sensor == "url":
            return self._build_climate_ext(card, cfg)
        if sensor.startswith("ext"):
            return self._build_climate_ext_hist(card, cfg, _ext_index(sensor))
        if sensor.startswith("hub"):
            return self._build_hub_climate(card, cfg)
        return self._build_climate_local(card, cfg)

    def _build_air_quality(self, card, cfg):
        sensor = cfg.get("sensor") or "internal"
        if sensor.startswith("ext"):
            return self._build_air_quality_ext(card, cfg, _ext_index(sensor))
        if sensor.startswith("hub"):
            return self._build_hub_air_quality(card, cfg)
        return self._build_air_quality_local(card, cfg)

    def _ext_source_name(self, idx):
        src = self.external_sources_cfg[idx] if idx < len(self.external_sources_cfg) else {}
        return src.get("name") or ("Extern %d" % (idx + 1))

    # Klima aus einer externen Quelle (Extern 1/2) - liest nur den jüngsten
    # Eintrag aus external_histories (wie die Luftqualitäts-Ampel Extern),
    # kein eigener Abruf; aktualisiert in _refresh_local_sensors().
    def _build_climate_ext_hist(self, card, cfg, idx):
        card.add_title(cfg.get("title") or self._ext_source_name(idx),
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        self._parts[cfg["id"]] = {
            "kind": "climate_ext_hist", "ext_idx": idx,
            "temp": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "humidity": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "pressure": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "iaq": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_faint"]),
        }

    # ---- Klima (BME688 Temperatur/Feuchte/Druck) ----
    def _build_climate_local(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS[CARD_TITLE_KEYS["climate"]],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        self._parts[cfg["id"]] = {
            "kind": "climate",
            # 48pt statt 24pt - wie Uhrzeit/Wetter-Temperatur/Luftqualitäts-
            # Score, damit die Temperatur als "Hero-Zahl" der Kachel wirkt.
            "temp": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "humidity": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "pressure": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            # Zeigt den IAQ-Wert (farbig nach Schweregrad, wie im Core2-
            # Referenzwidget: grün/amber/rot) statt der früheren reinen
            # Quellenangabe ("Lokal (BME688)") - dieselbe Klassifizierung
            # wie die Luftqualitäts-Ampel (widgets/air_quality_light.py),
            # damit beide Kacheln konsistent einfärben.
            "iaq": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_faint"]),
        }

    # ---- Luftqualität (lokaler BME688-Sensor, unabhängig vom air_quality_mirror-Widget) ----
    def _build_air_quality_local(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS[CARD_TITLE_KEYS["air_quality"]],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        light = AirQualityLight(card.content_parent(), diameter=58)
        card.place(light)
        self._parts[cfg["id"]] = {
            "kind": "air_quality_local",
            "light": light,
            # Größer als vorher (24pt -> 48pt, wie die Uhrzeit im Uhr-
            # Widget) - der IAQ-Score ist die wichtigste Zahl auf dieser
            # Kachel und sollte entsprechend als "Hero-Zahl" wirken.
            "value": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
        }


    # ---- Luftqualität (externe BME688-Sensoren "Extern 1"/"Extern 2",
    # siehe main.py::external_sensor_log_task()) - Nutzerwunsch: dieselbe
    # Ampel-Kachel wie beim lokalen Sensor, nur eben für die beiden
    # optionalen externen Quellen. Anders als _build_air_quality() gibt es
    # hier KEINEN eigenen Netzwerk-Fetch - der externe Sensor wird
    # ohnehin schon im Hintergrund von main.py::external_sensor_log_task()
    # abgefragt und in external_histories geschrieben (dasselbe Prinzip
    # wie bei den Balken-/Liniendiagrammen, siehe widget_catalog.py::
    # _chart_history_rows()); diese Kachel liest nur den jüngsten Eintrag
    # daraus (siehe _refresh_local_sensors() unten).
    def _build_air_quality_ext(self, card, cfg, idx):
        card.add_title(cfg.get("title") or ("%s %s" % (STRINGS[CARD_TITLE_KEYS["air_quality"]],
                                                        self._ext_source_name(idx))),
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        light = AirQualityLight(card.content_parent(), diameter=58)
        card.place(light)
        self._parts[cfg["id"]] = {
            "kind": "air_quality_ext", "ext_idx": idx,
            "light": light,
            "value": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
        }

    # ---- CM4-SensorHub (siehe cm4_hub.py) - Nutzerwunsch: dieselben BME-
    # Kacheln wie für den lokalen Sensor/Extern 1-5, aber für einen frei
    # wählbaren Sensor-Slot des externen SensorHubs ("sensor": "hub1".."hub9").
    # Beliebig oft pro Dashboard. Kein eigener Abruf: der Hub-Task in
    # main.py ruft nach jeder Runde refresh_hub_widgets() auf.
    def _hub_slot(self, cfg):
        import cm4_hub
        slot = cm4_hub.parse_source(cfg.get("sensor"))
        return slot if slot is not None else 1

    def _hub_title(self, cfg):
        import cm4_hub
        return cfg.get("title") or cm4_hub.slot_label(self._hub_slot(cfg))

    def _build_hub_climate(self, card, cfg):
        title = card.add_title(self._hub_title(cfg), font=lv.font_montserrat_24, color=COLORS["accent"])
        parts = {
            "kind": "hub_climate", "cfg": cfg, "slot": self._hub_slot(cfg),
            "title": title, "title_text": None, "last": None,
            "temp": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "humidity": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "pressure": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "iaq": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_faint"]),
        }
        self._parts[cfg["id"]] = parts
        self._paint_hub_widget(parts)

    def _build_hub_air_quality(self, card, cfg):
        title = card.add_title(self._hub_title(cfg), font=lv.font_montserrat_24, color=COLORS["accent"])
        light = AirQualityLight(card.content_parent(), diameter=58)
        card.place(light)
        parts = {
            "kind": "hub_air_quality", "cfg": cfg, "slot": self._hub_slot(cfg),
            "title": title, "title_text": None, "last": None,
            "light": light,
            "value": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "msg": card.add_label("", font=lv.font_montserrat_16, color=COLORS["fg_faint"]),
        }
        self._parts[cfg["id"]] = parts
        self._paint_hub_widget(parts)

    def refresh_hub_widgets(self):
        """Vom Hub-Task (main.py) nach jeder Abfragerunde aufgerufen."""
        for parts in self._parts.values():
            kind = parts["kind"]
            try:
                if kind in ("hub_climate", "hub_air_quality"):
                    self._paint_hub_widget(parts)
                elif kind in HUB_TILE_KINDS:
                    self._paint_hub_tile(parts)
                elif kind == "hub_lgph":
                    self._paint_lgph(parts)
                elif kind == "hub_lgph_values":
                    self._paint_lgph_values(parts)
                elif kind == "hub_hx":
                    self._paint_hub_hx(parts)
                elif kind == "hub_hx_values":
                    self._paint_hub_hx_values(parts)
            except Exception as e:
                print("Hub-Kachel-Update fehlgeschlagen (%s):" % kind, e)

    # ---- Weitere SensorHub-Kacheln (Nutzerwunsch): Lärm, Bewegung,
    # Kälteanlage, Energie, Hub-System, Differenzdruck-Wert. Alle nach
    # demselben Muster: optionale große "Hero"-Zahl plus einige Textzeilen,
    # befüllt aus cm4_hub.section(...) - kein eigener Abruf. Die Zeilen-
    # Inhalte entstehen in _hub_tile_lines(), das Zeichnen ist generisch.
    def _build_hub_tile(self, card, cfg, kind):
        import cm4_hub  # noqa: F401 (früh laden, Fehler beim Aufbau statt im Timer)
        spec = HUB_TILE_KINDS[kind]
        card.add_title(cfg.get("title") or spec["title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        row_span = cfg.get("_row_span", 1)
        hero = None
        if spec["hero"]:
            hero = card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"])
        n_lines = spec["lines"] if row_span <= 1 else spec["lines_tall"]
        lines = [card.add_label("", font=lv.font_montserrat_24,
                                color=COLORS["fg_dim"] if i else COLORS["fg"])
                 for i in range(n_lines)]
        parts = {"kind": kind, "cfg": cfg, "hero": hero, "lines": lines,
                 "tall": row_span > 1 or cfg.get("_col_span", 1) > 1, "last": None}
        self._parts[cfg["id"]] = parts
        self._paint_hub_tile(parts)

    def _build_hub_noise(self, card, cfg):
        self._build_hub_tile(card, cfg, "hub_noise")

    def _build_hub_motion(self, card, cfg):
        self._build_hub_tile(card, cfg, "hub_motion")

    def _build_hub_cooling(self, card, cfg):
        self._build_hub_tile(card, cfg, "hub_cooling")

    def _build_hub_energy(self, card, cfg):
        self._build_hub_tile(card, cfg, "hub_energy")

    def _build_hub_system(self, card, cfg):
        self._build_hub_tile(card, cfg, "hub_system")

    def _build_hub_diff(self, card, cfg):
        self._build_hub_tile(card, cfg, "hub_diff")

    def _paint_hub_tile(self, parts):
        from ascii_text import to_ascii
        hero, lines = _hub_tile_lines(parts["kind"], len(parts["lines"]), parts["tall"])
        key = (hero, tuple(lines))
        if key == parts["last"]:
            return
        parts["last"] = key
        if parts["hero"] is not None:
            text, color = hero or ("--", "fg_faint")
            parts["hero"].set_text(to_ascii(text))
            parts["hero"].set_style_text_color(_hex(COLORS[color]), 0)
        for i, label in enumerate(parts["lines"]):
            text, color = lines[i] if i < len(lines) else ("", "fg_dim")
            label.set_text(to_ascii(text))
            label.set_style_text_color(_hex(COLORS[color]), 0)

    def _paint_hub_widget(self, parts):
        import cm4_hub
        from ascii_text import to_ascii
        r = cm4_hub.reading(parts["slot"])
        # Titel nachziehen, sobald der Hub den Sensornamen liefert (beim
        # Aufbau direkt nach dem Boot ist er oft noch unbekannt)
        if not parts["cfg"].get("title"):
            text = r.get("name") or ""
            if text and text != parts["title_text"]:
                parts["title_text"] = text
                parts["title"].set_text(to_ascii(text).upper())
        key = tuple(r.get(k) for k in ("ok", "msg", "temp_c", "humidity", "pressure_hpa", "iaq_score"))
        if key == parts["last"]:
            return   # unverändert - nicht neu zeichnen
        parts["last"] = key
        iaq_score = r.get("iaq_score") if r.get("ok") else None

        if parts["kind"] == "hub_air_quality":
            parts["light"].set_score(iaq_score)
            if iaq_score is not None:
                parts["value"].set_text(STRINGS["air_quality.value_line"] % iaq_score)
                parts["msg"].set_text("")
            else:
                parts["value"].set_text("--")
                parts["msg"].set_text(to_ascii(r.get("msg") or "") if not r.get("ok") else "")
            return

        if not r.get("ok"):
            parts["temp"].set_text("--")
            parts["humidity"].set_text("--")
            parts["pressure"].set_text("--")
            parts["iaq"].set_text(to_ascii(r.get("msg") or STRINGS["mm.climate_ext.unavailable"]))
            parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            return
        t, h, p = r.get("temp_c"), r.get("humidity"), r.get("pressure_hpa")
        parts["temp"].set_text("%.1f°C" % t if t is not None else "--")
        parts["humidity"].set_text("%.0f%% rH" % h if h is not None else "--")
        parts["pressure"].set_text("%.0f hPa" % p if p is not None else "--")
        if iaq_score is not None:
            parts["iaq"].set_text(STRINGS["iaq.value_line"] % iaq_score)
            level = score_to_level(iaq_score)
            parts["iaq"].set_style_text_color(_hex(COLORS[LEVEL_COLOR_KEY[level]]), 0)
        else:
            parts["iaq"].set_text(STRINGS["iaq.calibrating"])
            parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)

    # ---- Akustik (Schallpegel-Ampel) ----
    def _build_acoustic(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS[CARD_TITLE_KEYS["acoustic"]],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        light = SoundLight(card.content_parent(), diameter=58)
        card.place(light)
        self._parts[cfg["id"]] = {
            "kind": "acoustic",
            "light": light,
            # 48pt statt 24pt - wie die Luftqualitäts-Ampel daneben, damit
            # beide "Ampel"-Widgets optisch einheitlich wirken.
            "value": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
        }

    # ---- Equalizer (Frequenzbänder-Balken) ----
    def _build_equalizer(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS[CARD_TITLE_KEYS["equalizer"]],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        content_w = card.w - 2 * card.padding
        content_h = card.h - 2 * card.padding
        eq_h = int(content_h * 0.60)
        eq = Equalizer(card.content_parent(), w=content_w, h=eq_h,
                        num_bands=len(LocalMicSource.EQ_BANDS_HZ))
        card.place(eq)
        self._parts[cfg["id"]] = {"kind": "equalizer", "equalizer": eq}

    # ---- Lärmpegel (Nutzerwunsch: Noise-Level-Anzeige aus dem Core2-
    # Projekt, an die Kachel-Optik angepasst) - großer dB-Wert (farbig
    # nach Lautstärke), Spitzenwert der letzten Minute und darunter
    # Frequenzbalken (ein Balken pro Band aus LocalMicSource.EQ_BANDS_HZ).
    # Zusätzliches Widget, Akustik-Ampel und Equalizer bleiben unverändert.
    # Aktualisierung: bei jeder Mikrofon-Messung (20s-Takt) UND zusätzlich
    # über main.py::noise_level_task() SEKÜNDLICH (Nutzerwunsch), aber nur
    # solange dieses Widget auf dem aktiven Dashboard ist. ----
    NOISE_INTERVAL_S = 1
    # Texte je Sprache (Web-UI /system -> Sprache). ASCII, weil die
    # Display-Schriften keine Umlaute können. Ein Sprachwechsel baut das
    # Dashboard per Live-Reload neu auf, der Titel passt sich also an.
    NOISE_TEXT = {
        "de": {"title": "LAERMPEGEL", "peak": "max"},
        "en": {"title": "NOISE LEVEL", "peak": "peak"},
    }

    def _noise_text(self, key):
        lang = get_lang() if callable(get_lang) else "de"
        return self.NOISE_TEXT.get(lang, self.NOISE_TEXT["en"]).get(key, "")
    NOISE_QUIET_DB = 55    # darunter grün
    NOISE_LOUD_DB = 70     # ab hier rot, dazwischen amber
    NOISE_PEAK_WINDOW_MS = 60000

    def _build_noise_level(self, card, cfg):
        card.add_title(cfg.get("title") or self._noise_text("title"), font=lv.font_montserrat_24, color=COLORS["accent"])
        content_w = max(card.w - 2 * card.padding, 40)
        body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 60)

        # Obere Zeile: dB-Wert links, Spitzenwert rechts
        top = lv.obj(card.content_parent())
        top.set_size(content_w, 60)
        top.set_style_bg_opa(0, 0)
        top.set_style_border_width(0, 0)
        top.set_style_pad_all(0, 0)
        top.remove_flag(lv.obj.FLAG.SCROLLABLE)
        top.set_flex_flow(lv.FLEX_FLOW.ROW)
        top.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.END, lv.FLEX_ALIGN.END)
        card.place(top)
        value = lv.label(top)
        value.set_text("--")
        value.set_style_text_font(lv.font_montserrat_48, 0)
        value.set_style_text_color(_hex(COLORS["fg"]), 0)
        peak = lv.label(top)
        peak.set_text("")
        peak.set_style_text_font(lv.font_montserrat_24, 0)
        peak.set_style_text_color(_hex(COLORS["fg_dim"]), 0)

        # Frequenzbalken (absolut positioniert, nur Höhe/Position ändern sich)
        bars_h = max(body_h - 60 - 8, 16)
        bars_box = lv.obj(card.content_parent())
        bars_box.set_size(content_w, bars_h)
        bars_box.set_style_bg_opa(0, 0)
        bars_box.set_style_border_width(0, 0)
        bars_box.set_style_pad_all(0, 0)
        bars_box.remove_flag(lv.obj.FLAG.SCROLLABLE)
        card.place(bars_box)
        num_bands = len(LocalMicSource.EQ_BANDS_HZ) or 8
        gap = 6
        bar_w = max((content_w - gap * (num_bands - 1)) // num_bands, 4)
        bars = []
        for i in range(num_bands):
            bar = lv.obj(bars_box)
            bar.set_size(bar_w, 2)
            bar.set_pos(i * (bar_w + gap), bars_h - 2)
            bar.set_style_radius(3, 0)
            bar.set_style_border_width(0, 0)
            bar.set_style_pad_all(0, 0)
            bar.set_style_bg_color(_hex(COLORS["fg_faint"]), 0)
            bar.set_style_bg_opa(255, 0)
            bar.remove_flag(lv.obj.FLAG.SCROLLABLE)
            bars.append(bar)

        self._parts[cfg["id"]] = {
            "kind": "noise_level", "value": value, "peak": peak, "bars": bars,
            "bars_h": bars_h, "bar_w": bar_w, "gap": gap, "history": [],
            # Fest 1s (Nutzerwunsch) - ein älteres "interval_s" in der
            # gespeicherten config.json wird bewusst ignoriert.
            "interval_s": self.NOISE_INTERVAL_S,
        }

    def _noise_color(self, db):
        if db is None:
            return COLORS["fg_faint"]
        if db < self.NOISE_QUIET_DB:
            return COLORS["up"]
        if db < self.NOISE_LOUD_DB:
            return COLORS["amber"]
        return COLORS["red"]

    def _paint_noise_level(self, parts, mic_reading):
        if mic_reading is None or not mic_reading.ok:
            parts["value"].set_text("--")
            parts["peak"].set_text("")
            return
        db = mic_reading.db
        if db is None:
            return
        color = self._noise_color(db)
        # PERFORMANCE: nur ändern, was sich wirklich geändert hat - jedes
        # set_text/set_style/set_height lässt LVGL den Bereich neu zeichnen
        text = "%d dB" % round(db)
        if parts.get("last_text") != text:
            parts["value"].set_text(text)
            parts["last_text"] = text
        color_changed = parts.get("last_color") != color
        if color_changed:
            parts["value"].set_style_text_color(_hex(color), 0)
            parts["last_color"] = color

        # Spitzenwert der letzten Minute
        now = time.ticks_ms()
        hist = parts["history"]
        hist.append((now, db))
        while hist and time.ticks_diff(now, hist[0][0]) > self.NOISE_PEAK_WINDOW_MS:
            hist.pop(0)
        peak_db = max(v for _, v in hist)
        peak_text = "%s %d" % (self._noise_text("peak"), round(peak_db))
        if parts.get("last_peak") != peak_text:
            parts["peak"].set_text(peak_text)
            parts["last_peak"] = peak_text

        # Balken: Bandverteilung (relativ zum lautesten Band, die Bänder
        # kommen als 0-100-Werte aus microphone.py) mal Gesamtpegel
        # (30 dB = fast leer, 90 dB = volle Höhe), damit leise Räume nicht
        # trotzdem einen vollen Balken zeigen.
        bands = [b if b is not None else 0 for b in (mic_reading.bands or [])]
        max_band = max(bands) if bands else 0
        level = min(1.0, max(0.05, (db - 30.0) / 60.0))
        bars_h = parts["bars_h"]
        heights = parts.get("last_heights")
        if heights is None:
            heights = parts["last_heights"] = [None] * len(parts["bars"])
        for i, bar in enumerate(parts["bars"]):
            frac = (bands[i] / max_band) if (i < len(bands) and max_band > 0) else 0.0
            h = max(2, int(bars_h * min(1.0, frac * level)))
            if heights[i] is None or abs(h - heights[i]) >= 2:   # 1-Pixel-Zittern ignorieren
                bar.set_height(h)
                bar.set_y(bars_h - h)
                heights[i] = h
            if color_changed:
                bar.set_style_bg_color(_hex(color), 0)

    def needs_mic_bands(self):
        """True, wenn ein Widget auf diesem Dashboard die Frequenzbänder
        zeigt - sonst überspringt sensors/microphone.py die Bandberechnung."""
        for p in self._parts.values():
            if p.get("kind") in ("equalizer", "noise_level"):
                return True
        return False

    def has_noise_level(self):
        return any(p.get("kind") == "noise_level" for p in self._parts.values())

    def noise_level_interval(self):
        intervals = [p["interval_s"] for p in self._parts.values() if p.get("kind") == "noise_level"]
        return min(intervals) if intervals else 5

    def update_noise_level(self, mic_reading):
        """Schneller Update-Pfad (main.py::noise_level_task())."""
        for parts in self._parts.values():
            if parts.get("kind") == "noise_level":
                self._paint_noise_level(parts, mic_reading)

    # ---- Beschleunigung/Erschütterung (BMI270) ----
    def _build_acceleration(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS[CARD_TITLE_KEYS["acceleration"]],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        accel_widget = AccelerationWidget(card.content_parent(), width=card.w - 2 * card.padding,
                                           align=card.align)
        card.place(accel_widget)
        self._parts[cfg["id"]] = {"kind": "acceleration", "widget": accel_widget}

    # ---- Home Assistant: reine Anzeige ----
    def _build_ha_entity(self, card, cfg):
        card.add_title(cfg.get("title", cfg["entity_id"]), font=lv.font_montserrat_24, color=COLORS["accent"])
        value_label = card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg"])
        entity_label = card.add_label(cfg["entity_id"], font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        self._parts[cfg["id"]] = {
            "kind": "ha_entity", "entity_id": cfg["entity_id"],
            "value_label": value_label, "entity_label": entity_label,
        }

    # ---- Relais-Paar: BEIDE Schalter eines physischen Atom-Boards
    # UNTEREINANDER in EINER Kachel (Phase C - der
    # Nutzer hat zwei unabhängige Atom-Boards mit je 2 Relais, z.B.
    # "Schreibtisch" und "Regal"). "board_index" verweist per Index auf
    # config.json "atom_boards"/self.atom_clients; "labels" sind die vom
    # Nutzer frei vergebenen Beschriftungen der beiden Relais (siehe
    # web_server.py-Dashboard-Editor), NICHT übersetzt (freier Text). ----
    def _build_relay_pair(self, card, cfg):
        board_index = cfg.get("board_index", 0)
        labels = cfg.get("labels") or ["Relais 1", "Relais 2"]
        card.add_title(cfg.get("title") or ("Atom-Switch %d" % (board_index + 1)),
                        font=lv.font_montserrat_24, color=COLORS["accent"])

        switches = []
        for i, relay_id in enumerate((1, 2)):
            row = lv.obj(card.content_parent())
            row.set_size(card.w - 2 * card.padding, 50)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            card.place(row)

            name_label = lv.label(row)
            name_label.set_text(labels[i] if i < len(labels) else ("Relais %d" % relay_id))
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            name_label.set_style_text_color(_hex(COLORS["fg"]), 0)

            switch = lv.switch(row)
            # Etwas kleiner als beim früheren Einzel-Schalter-Widget (96x48),
            # da hier ZWEI Schalter übereinander in dieselbe Kachelhöhe
            # passen müssen - set_ext_click_area gleicht den kleineren
            # sichtbaren Bereich für den Finger wieder aus.
            switch.set_size(80, 40)
            _style_switch(switch)
            switch.set_ext_click_area(20)

            # Verstecktes Text-Label, gleiches Muster wie beim früheren
            # Einzel-Schalter-Widget (siehe _apply_switch_state) - der
            # Schalter selbst zeigt den Zustand ja schon visuell.
            state_label = lv.label(row)
            state_label.set_text("--")
            state_label.add_flag(lv.obj.FLAG.HIDDEN)

            switch_entry = {"relay_id": relay_id, "switch": switch, "state_label": state_label}
            switch.add_event_cb(self._make_atom_toggle_handler(board_index, switch_entry),
                                 lv.EVENT.VALUE_CHANGED, None)
            switches.append(switch_entry)

        self._parts[cfg["id"]] = {"kind": "relay_pair", "board_index": board_index, "switches": switches}

    def _make_atom_toggle_handler(self, board_index, switch_entry):
        """LVGL kippt den Schalter beim Antippen SOFORT von selbst (Standard-
        Widget-Verhalten, noch bevor dieser Callback überhaupt läuft) -
        "sofort reagieren" ist also schon eingebaut, ohne dass wir dafür
        etwas tun müssen. Was hier zusätzlich passiert: toggle() beim Atom
        liefert in der Antwort den TATSÄCHLICHEN, neuen Zustand mit zurück
        (kein bloßes "ok", sondern die komplette, aktuelle Status-Antwort -
        siehe atom_client.py/README.md des Atom-Projekts). Diese echte
        Antwort korrigiert Schalter-Position UND Text-Label - falls der
        Aufruf fehlschlägt (WLAN-Aussetzer, Atom nicht erreichbar, Backoff
        aktiv, ...), springt der Schalter wieder in die Position VOR dem
        Antippen zurück, statt einen ungeprüften Zustand stehen zu lassen.
        Absicherung läuft jetzt über @lvgl_safe_callback statt über ein
        eigenes try/except (Optimierungs-Backlog Punkt 2)
        - hier ist genau dieses Muster (fehlende Absicherung)
        schon einmal aufgetreten und hat das ganze Gerät eingefroren."""
        switch = switch_entry["switch"]
        state_label = switch_entry["state_label"]
        relay_id = switch_entry["relay_id"]

        @lvgl_safe_callback(label="Atom-Schalter Board %d Relais %s" % (board_index, relay_id))
        def _handler(e):
            client = self.atom_clients[board_index] if board_index < len(self.atom_clients) else None
            if client is None:
                return
            # Position VOR dem Antippen merken (LVGL hat den Schalter schon
            # umgekippt) und toggle() im Hintergrund ausfuehren - frueher
            # blockierte das bei nicht erreichbarem Atom bis zu 5s die ganze
            # Oberflaeche. Das Ergebnis (echter Zustand ODER Fehler ->
            # Zurueckspringen) wendet poll_network_state() an.
            was_on = not switch.has_state(lv.STATE.CHECKED)
            _old, seq_before = fetch_worker.bg_get("atom_toggle:%d" % board_index)
            if fetch_worker.bg_submit("atom_toggle:%d" % board_index, lambda: client.toggle(relay_id)):
                self._atom_prev[board_index] = (relay_id, was_on, seq_before)
            else:
                # Vorheriger Schaltvorgang laeuft noch - diesen Tipp verwerfen
                # und Schalter zuruecksetzen (toggle() ist kein "setze auf X").
                if was_on:
                    switch.add_state(lv.STATE.CHECKED)
                else:
                    switch.remove_state(lv.STATE.CHECKED)
                return
            is_on = not was_on
            state_label.set_text(STRINGS["switch.on"] if is_on else STRINGS["switch.off"])
        return _handler

    # ---- Schalter (Home Assistant, siehe config.py "home_assistant.enabled") ----
    def _build_ha_switch(self, card, cfg):
        backend = cfg.get("backend", "ha")
        if backend != "ha":
            # Alte Einzel-Atom-Schalter (Backend "atom") werden beim Laden
            # zu relay_pair zusammengeführt (config.py) - falls doch noch
            # einer auftaucht: nicht abstürzen, nur einen Hinweis zeigen.
            card.add_title("? (unbekanntes Backend)", font=lv.font_montserrat_24, color=COLORS["red"])
            print("_build_ha_switch(): unerwartetes Backend %r bei Widget %r übersprungen "
                  "(Atom-Relais laufen über die Kachel \"Atom-Schalter\")."
                  % (backend, cfg.get("id")))
            self._parts[cfg["id"]] = {"kind": "ha_switch", "backend": backend}
            return

        card.add_title(cfg.get("title", cfg["entity_id"]), font=lv.font_montserrat_24, color=COLORS["accent"])

        switch = lv.switch(card.content_parent())
        # Explizite Größe statt LVGL-Standardgröße (typischerweise nur ca.
        # 45x22px) - auf einem 1280x720-Touchscreen mit ~300px breiten
        # Kacheln braucht das sonst sehr präzises Treffen mit dem Finger.
        # Deutlich größer für bequemes Antippen ohne mehrfach zielen zu müssen.
        switch.set_size(96, 48)
        _style_switch(switch)
        # Zusätzlich der eigentliche TREFFBEREICH (nicht nur die sichtbare
        # Größe) nach allen Seiten erweitert - reagiert jetzt auch, wenn
        # man knapp daneben tippt, ohne dass der Schalter selbst optisch
        # größer wirkt.
        switch.set_ext_click_area(30)
        card.place(switch)

        # Text-Label unter dem Schalter ("AN"/"AUS") auf Wunsch entfernt -
        # der Schalter selbst zeigt den Zustand ja schon. Label bleibt
        # trotzdem bestehen (nur unsichtbar), damit der ganze restliche
        # Aktualisierungscode (set_text() bei jedem Refresh/Toggle) nicht
        # an jeder Stelle einzeln angepasst werden muss.
        state_label = card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        state_label.add_flag(lv.obj.FLAG.HIDDEN)

        entity_id = cfg["entity_id"]
        domain = entity_id.split(".")[0]
        parts = {"kind": "ha_switch", "backend": "ha", "switch": switch, "state_label": state_label,
                 "entity_id": entity_id, "domain": domain}
        switch.add_event_cb(self._make_ha_toggle_handler(domain, entity_id), lv.EVENT.VALUE_CHANGED, None)
        self._parts[cfg["id"]] = parts

    def _make_ha_toggle_handler(self, domain, entity_id):
        """Geschlossen über domain/entity_id, siehe screens/room_dashboard.py
        (Vorbild) für den TODO-Hinweis zu has_state(lv.STATE.CHECKED).
        Absicherung gegen eine Exception (siehe lvgl_safety.py-Docstring
        für die ausführliche Begründung) läuft jetzt über den
        @lvgl_safe_callback-Decorator statt über ein eigenes try/except
        (Optimierungs-Backlog Punkt 2)."""
        @lvgl_safe_callback(label="HA-Schalter %s" % entity_id)
        def _handler(e):
            sw = e.get_target()
            is_on = sw.has_state(lv.STATE.CHECKED)
            # Nicht mehr blockierend im LVGL-Callback (frueher bis zu 5s Stillstand
            # bei nicht erreichbarem HA): der Hintergrund-Thread sendet den
            # ZULETZT gewuenschten Zustand (schnelles Hin-und-Her-Tippen: letzter
            # Tipp gewinnt). Danach wird der HA-Status neu geholt (poll_network_state).
            self._ha_desired[entity_id] = is_on
            fetch_worker.bg_submit("ha_call:%s" % entity_id,
                                    lambda: self._ha_send_desired(domain, entity_id))
        return _handler

    def _ha_send_desired(self, domain, entity_id):
        """Laeuft im Hintergrund-Thread (KEIN LVGL-Zugriff!)."""
        result = None
        while True:
            want = self._ha_desired.pop(entity_id, None)
            if want is None:
                break
            result = self.ha_client.call_service(domain, "turn_on" if want else "turn_off", entity_id)
        fetch_worker.bg_expire("ha_states")
        return result


    # ------------------------------------------------------------------
    # refresh() - erweitert WidgetCatalogScreen.refresh() (periodische API-
    # Fetches für die 16 Magic-Mirror-Widget-Typen) um die zwei weiteren
    # Aktualisierungswege der neu hinzugekommenen Widget-Typen:
    #   1. Lokale Sensoren (climate/air_quality_local/acoustic/equalizer/
    #      noise_level) - jeden Zyklus frisch gelesen, kein Throttling
    #      acceleration) - jeden Zyklus frisch gelesen, kein Throttling
    #      nötig (genau wie früher in screens/environment.py::refresh()).
    #   2. Home-Assistant-Entitäten/Schalter (ha_entity/ha_switch) - EIN
    #      gebündelter get_states()-Aufruf für alle gleichzeitig, statt
    #      pro Widget einzeln (genau wie früher in
    #      screens/room_dashboard.py::refresh()).
    #   2. Atom-Relais-Paare (relay_pair) - Abfrage im Hintergrund,
    #      siehe poll_network_state().
    # ------------------------------------------------------------------
    def refresh(self, accel_reading=None, air_reading=None, mic_reading=None):
        super().refresh()  # Magic-Mirror-Widgets (kind-basierter _fetch_*-Dispatch)
        self._refresh_local_sensors(accel_reading, air_reading, mic_reading)
        self.poll_network_state()

    def _refresh_local_sensors(self, accel_reading=None, air_reading=None, mic_reading=None):
        # air_reading/mic_reading kommen jetzt normalerweise als Parameter
        # von main.py::local_sensor_log_task() herein (liest die Sensoren
        # EINMAL pro Zyklus, unabhängig davon, ob gerade das Dashboard
        # oder das Sensor-Dashboard sichtbar ist - siehe dortigen
        # Docstring). Eigene .read()-Aufrufe hier nur noch als Fallback,
        # falls diese Methode mal standalone ohne main.py-Task aufgerufen
        # wird - sonst würde der BME688 doppelt so oft gelesen wie
        # beabsichtigt (siehe frühere "nicht zu oft heizen"-Beratung).
        if air_reading is None and self.air is not None:
            air_reading = self.air.read()
        if accel_reading is None and self.accel is not None:
            accel_reading = self.accel.read()
        if mic_reading is None and self.mic is not None:
            mic_reading = self.mic.read()

        for parts in self._parts.values():
            kind = parts["kind"]

            if kind == "climate" and air_reading is not None:
                if air_reading.ok:
                    parts["temp"].set_text(
                        "%.1f°C" % air_reading.temp_c if air_reading.temp_c is not None else "--")
                    parts["humidity"].set_text(
                        "%.0f%% rH" % air_reading.humidity if air_reading.humidity is not None else "--")
                    parts["pressure"].set_text(
                        "%.0f hPa" % air_reading.pressure_hpa if air_reading.pressure_hpa is not None else "--")
                    iaq_score = air_reading.iaq_score
                    if iaq_score is not None:
                        parts["iaq"].set_text(STRINGS["iaq.value_line"] % iaq_score)
                        level = score_to_level(iaq_score)
                        parts["iaq"].set_style_text_color(_hex(COLORS[LEVEL_COLOR_KEY[level]]), 0)
                    else:
                        parts["iaq"].set_text(STRINGS["iaq.calibrating"])
                        parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
                else:
                    parts["iaq"].set_text(STRINGS["source.unavailable"] % (air_reading.msg or ""))
                    parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)

            elif kind == "air_quality_local" and air_reading is not None and air_reading.ok:
                parts["light"].set_score(air_reading.iaq_score)
                if air_reading.iaq_score is not None:
                    # Nur der Score, kein Gaswiderstand (kOhm) mehr - passt
                    # so zuverlässig in die Kachelgröße und ist auf einen
                    # Blick lesbar, statt bei größeren Werten umzubrechen.
                    parts["value"].set_text(STRINGS["air_quality.value_line"] % air_reading.iaq_score)
                else:
                    # "--" statt eines langen Kalibrierungstexts - passt
                    # zum minimalistischen Stil der anderen Widgets (z.B.
                    # Wetter/Klima zeigen bei fehlendem Wert auch nur "--").
                    parts["value"].set_text("--")

            elif kind == "climate_ext_hist":
                idx = parts["ext_idx"]
                src_cfg = (self.external_sources_cfg[idx]
                           if idx < len(self.external_sources_cfg) else {})
                buf = (self.external_histories[idx]._buf
                       if idx < len(self.external_histories) else [])
                if not (src_cfg.get("base_url") and src_cfg.get("enabled")) or not buf:
                    parts["temp"].set_text("--")
                    parts["humidity"].set_text("--")
                    parts["pressure"].set_text("--")
                    parts["iaq"].set_text(STRINGS["mm.climate_ext.unavailable"] if not buf else "--")
                    parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
                    continue
                v = buf[-1][1]
                t, h, p = v.get("temp_c"), v.get("humidity"), v.get("pressure_hpa")
                parts["temp"].set_text("%.1f°C" % t if t is not None else "--")
                parts["humidity"].set_text("%.0f%% rH" % h if h is not None else "--")
                parts["pressure"].set_text("%.0f hPa" % p if p is not None else "--")
                iaq_score = v.get("iaq_score")
                if iaq_score is not None:
                    parts["iaq"].set_text(STRINGS["iaq.value_line"] % iaq_score)
                    parts["iaq"].set_style_text_color(_hex(COLORS[LEVEL_COLOR_KEY[score_to_level(iaq_score)]]), 0)
                else:
                    parts["iaq"].set_text("--")
                    parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)

            elif kind == "air_quality_ext":
                # AUDIT-FIX (Nutzerwunsch: Ampel-Kachel auch für Extern 1/2)
                # - kein eigener Fetch hier, nur Lesen des jüngsten Eintrags
                # aus external_histories (wird im Hintergrund von
                # main.py::external_sensor_log_task() befüllt, siehe
                # Docstring von _build_air_quality_ext() oben) - dieselbe
                # "nicht konfiguriert/aktiviert"-Prüfung wie in
                # widget_catalog.py::_chart_history_rows().
                idx = parts["ext_idx"]
                src_cfg = (self.external_sources_cfg[idx]
                           if idx < len(self.external_sources_cfg) else {})
                if not (src_cfg.get("base_url") and src_cfg.get("enabled")):
                    parts["light"].set_score(None)
                    parts["value"].set_text(STRINGS["mm.climate_ext.unavailable"])
                    continue
                buf = (self.external_histories[idx]._buf
                       if idx < len(self.external_histories) else [])
                iaq_score = buf[-1][1].get("iaq_score") if buf else None
                parts["light"].set_score(iaq_score)
                if iaq_score is not None:
                    parts["value"].set_text(STRINGS["air_quality.value_line"] % iaq_score)
                else:
                    parts["value"].set_text("--")

            elif kind == "acoustic" and mic_reading is not None and mic_reading.ok:
                parts["light"].set_level(mic_reading.db)
                # Nur der aktuelle Pegel, kein Peak-Wert mehr - gleiches
                # Prinzip wie bei der Luftqualitäts-Ampel oben.
                parts["value"].set_text(STRINGS["acoustic.value_line"] % mic_reading.db)

            elif kind == "noise_level" and mic_reading is not None:
                self._paint_noise_level(parts, mic_reading)

            elif kind == "equalizer" and mic_reading is not None and mic_reading.ok and mic_reading.bands:
                parts["equalizer"].update(mic_reading.bands)

            elif kind == "acceleration" and accel_reading is not None and accel_reading.ok:
                # NICHT mehr hier aktualisiert - hat vorher nur alle
                # poll_interval_s (20s!) einen neuen Wert gezeigt, viel zu
                # träge für ein "live" wirkendes Erschütterungs-Widget.
                # Läuft jetzt über update_acceleration() unten, von main.py
                # aus einem eigenen, schnelleren Takt aufgerufen (ähnlich
                # wie die Uhr ihren eigenen 1-Sekunden-Timer hat).
                pass

        # Zeitreihen-/SD-Logging passiert NICHT mehr hier, sondern in
        # main.py::local_sensor_log_task() - unabhängig davon, ob diese
        # Methode (und damit das Dashboard) gerade überhaupt aktiv ist,
        # siehe dortigen Docstring für die ausführliche Begründung.

    def _refresh_ha_entities(self):
        # Home Assistant (aktuell deaktiviert, siehe config.py
        # "home_assistant.enabled") - ha_entity und ha_switch (nur noch
        # Backend "ha", siehe _build_ha_switch()). Der Abruf läuft im
        # Hintergrund (fetch_worker.submit_cached) und blockiert nie.
        self.poll_network_state()

    # Wie oft HA und die Atom-Boards im Hintergrund neu abgefragt werden (Sekunden)
    NETWORK_POLL_S = 15

    def poll_network_state(self):
        """Stoesst faellige Hintergrund-Abfragen an und wendet FERTIGE Ergebnisse
        an (set_text() etc. - das darf nur hier im Hauptthread passieren).
        Wird von refresh() UND von main.py::network_state_task() (alle 2s)
        aufgerufen, damit neue Werte zeitnah statt erst im 20s-Takt sichtbar
        werden. Blockiert nie."""
        ha_parts = [p for p in self._parts.values()
                    if p["kind"] in ("ha_entity", "ha_switch") and p.get("backend", "ha") == "ha"]
        if ha_parts and self.ha_client is not None:
            entity_ids = [p["entity_id"] for p in ha_parts]
            states, seq = fetch_worker.submit_cached(
                "ha_states", lambda: self.ha_client.get_states(entity_ids), self.NETWORK_POLL_S)
            if states is not None and self._bg_seen.get("ha_states") != seq:
                self._bg_seen["ha_states"] = seq
                self._apply_ha_states(ha_parts, states)

        # Atom-Relais-Paare
        for parts in self._parts.values():
            if parts["kind"] != "relay_pair":
                continue
            board_index = parts["board_index"]
            client = self.atom_clients[board_index] if board_index < len(self.atom_clients) else None
            if client is None:
                for switch_entry in parts["switches"]:
                    switch_entry["state_label"].set_text(STRINGS["switch.na"])
                continue
            key = "atom_status:%d" % board_index
            status, seq = fetch_worker.submit_cached(key, client.get_status, self.NETWORK_POLL_S)
            if status is not None and self._bg_seen.get(key) != seq:
                self._bg_seen[key] = seq
                self._apply_atom_status(parts, status)

        # Ergebnisse angetippter Relais (siehe _make_atom_toggle_handler)
        for board_index in list(self._atom_prev.keys()):
            key = "atom_toggle:%d" % board_index
            result, seq = fetch_worker.bg_get(key)
            relay_id, was_on, seq_before = self._atom_prev[board_index]
            if seq <= seq_before:
                continue  # Ergebnis dieses Schaltvorgangs ist noch nicht da
            self._atom_prev.pop(board_index)
            for parts in self._parts.values():
                if parts["kind"] != "relay_pair" or parts.get("board_index") != board_index:
                    continue
                if result and result.get("ok"):
                    self._apply_atom_status(parts, result)
                else:
                    # Fehlgeschlagen: Schalter zurueck auf den Zustand VOR dem Antippen
                    for switch_entry in parts["switches"]:
                        if switch_entry["relay_id"] == relay_id:
                            self._apply_switch_state(switch_entry, was_on)
            fetch_worker.bg_expire("atom_status:%d" % board_index)  # Status bald neu lesen


    def _apply_atom_status(self, parts, status):
        for switch_entry in parts["switches"]:
            if status.get("ok"):
                key = "relay%s_state" % switch_entry["relay_id"]
                self._apply_switch_state(switch_entry, bool(status.get(key)))
            else:
                switch_entry["state_label"].set_text(STRINGS["switch.na"])

    def _apply_ha_states(self, ha_parts, states):
        for parts in ha_parts:
            state = states.get(parts["entity_id"], {})
            if parts["kind"] == "ha_entity":
                if state.get("ok"):
                    unit = state.get("attributes", {}).get("unit_of_measurement", "")
                    parts["value_label"].set_text("%s %s" % (state.get("state", "--"), unit))
                    parts["entity_label"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
                else:
                    parts["value_label"].set_text(STRINGS["switch.na"])
                    parts["entity_label"].set_style_text_color(_hex(COLORS["red"]), 0)
            else:
                if state.get("ok"):
                    self._apply_switch_state(parts, state.get("state") == "on")
                else:
                    parts["state_label"].set_text(STRINGS["switch.na"])

    def _apply_switch_state(self, parts, is_on):
        # set_state() statt Klick simulieren - löst KEIN VALUE_CHANGED
        # aus, sonst würde jedes Live-Update versehentlich einen erneuten
        # Service-Call/Toggle auslösen.
        if is_on:
            parts["switch"].add_state(lv.STATE.CHECKED)
        else:
            parts["switch"].remove_state(lv.STATE.CHECKED)
        parts["state_label"].set_text(STRINGS["switch.on"] if is_on else STRINGS["switch.off"])

    def set_relay_state(self, board_index, relay_id, is_on):
        """Wird von web_server.py aufgerufen, wenn eines der Atom-Boards
        von SICH AUS eine Zustandsänderung meldet (Taster-Klick oder
        eigenes Web-UI, siehe atom_client.py-Docstring/POST /api/sync) -
        aktualisiert NUR die Anzeige, löst KEINEN erneuten toggle() aus
        (sonst Endlosschleife zwischen Tab5 und Atom). board_index
        identifiziert, WELCHES der (bis zu zwei) Boards gemeldet hat -
        siehe web_server.py::_match_atom_board_by_peer() für die
        Zuordnung anhand der Quell-IP."""
        for parts in self._parts.values():
            if parts.get("kind") == "relay_pair" and parts.get("board_index") == board_index:
                for switch_entry in parts["switches"]:
                    if switch_entry["relay_id"] == relay_id:
                        self._apply_switch_state(switch_entry, is_on)

    def update_acceleration(self, accel_reading):
        """Eigener, schneller Update-Pfad fürs Beschleunigungs-Widget -
        von main.py aus einem eigenen ~1s-Takt aufgerufen (siehe
        accel_display_task()), UNABHÄNGIG vom trägen poll_interval_s-Takt
        (20s) der übrigen Widgets. Der Sensor selbst wird zwar mit 20Hz
        gelesen (siehe main.py::accel_task(), für eine genaue STA/LTA-
        Berechnung), aber eine Textanzeige, die sich 20x pro Sekunde
        ändert, wäre nur noch Flackern statt Lesbarkeit - 1x pro Sekunde
        ist "live genug" für ein Erschütterungs-Widget."""
        if accel_reading is None or not accel_reading.ok:
            return
        for parts in self._parts.values():
            if parts.get("kind") == "acceleration":
                parts["widget"].set_state(
                    triggered=accel_reading.quake.get("triggered", False),
                    ratio=accel_reading.quake.get("ratio"),
                    peak_ratio=accel_reading.quake.get("peak_ratio"),
                    last_event_ts=accel_reading.quake.get("last_event_ts"),
                )

def _ext_index(sensor):
    """'ext2' -> 1 (Index in external_sources/external_histories)."""
    try:
        return max(0, min(1, int(sensor[3:]) - 1))
    except (TypeError, ValueError):
        return 0

# ---------------------------------------------------------------------------
# Weitere CM4-SensorHub-Kacheln (siehe DashboardScreen._build_hub_tile)
# hero: große Zahl oben (48 pt) ja/nein; lines: Textzeilen bei 1 Zeile
# Kachelhöhe, lines_tall: bei 2 Zeilen Kachelhöhe (row_span 2).
# ---------------------------------------------------------------------------
HUB_TILE_KINDS = {
    "hub_noise":   {"title": "Laerm (Hub)",        "hero": True,  "lines": 2, "lines_tall": 4},
    "hub_motion":  {"title": "Erschuetterung (Hub)", "hero": True, "lines": 3, "lines_tall": 5},
    "hub_cooling": {"title": "Kaelteanlage",        "hero": False, "lines": 5, "lines_tall": 10},
    "hub_energy":  {"title": "Energie (Hub)",       "hero": True,  "lines": 2, "lines_tall": 6},
    "hub_system":  {"title": "SensorHub",           "hero": True,  "lines": 3, "lines_tall": 5},
    "hub_diff":    {"title": "Differenzdruck (Hub)", "hero": True, "lines": 3, "lines_tall": 4},
}


def _f(v, n=1, unit=""):
    if v is None:
        return "--"
    return ("%%.%df" % n) % v + unit


def _dur(seconds):
    if seconds is None:
        return "--"
    seconds = int(seconds)
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    if seconds < 86400:
        return "%dh %02dm" % (seconds // 3600, (seconds % 3600) // 60)
    return "%dd %dh" % (seconds // 86400, (seconds % 86400) // 3600)


def _hub_tile_lines(kind, n_lines, tall):
    """-> (hero, [zeilen]) mit hero/zeile = (text, COLORS-Schlüssel).
    Reine Funktion (ohne LVGL) - unter CPython testbar."""
    import cm4_hub
    name = {"hub_noise": "noise", "hub_motion": "motion", "hub_cooling": "cooling",
            "hub_energy": "energy", "hub_system": "system", "hub_diff": "diff"}[kind]
    d = cm4_hub.section(name)
    if d.get("_offline"):
        if kind == "hub_system":
            return ("OFFLINE", "red"), [(d.get("msg") or "", "fg_faint")]
        return ("--", "fg_faint"), [(d.get("msg") or "", "fg_faint")]

    if kind == "hub_noise":
        if not d.get("present") or not d.get("ok"):
            return ("--", "fg_faint"), [(d.get("msg") or "Kein Mikrofon am Hub", "fg_faint")]
        db = d["db"]
        warn, alert = d.get("warn_db") or 70, d.get("alert_db") or 85
        color = "red" if db >= alert else ("amber" if db >= warn else "up")
        lines = [("Spitze %s  Leq %s dB" % (_f(d.get("peak_db"), 0), _f(d.get("leq"), 0)), "fg_dim")]
        if d.get("min") is not None:
            lines.append(("Min %s  Max %s dB" % (_f(d.get("min"), 0), _f(d.get("max"), 0)), "fg_faint"))
        lines.append(("Warn %s / Alarm %s dB" % (_f(warn, 0), _f(alert, 0)), "fg_faint"))
        return ("%.0f dB" % db, color), lines

    if kind == "hub_motion":
        if not d.get("present"):
            return ("--", "fg_faint"), [("Kein Beschleunigungs-", "fg_faint"), ("sensor am Hub", "fg_faint")]
        alarm = d.get("alarm_active") or d.get("triggered")
        hero = ("ALARM", "red") if alarm else ("RUHIG", "up")
        lines = [("Abweichung %s g" % _f(d.get("deviation_g"), 3), "fg_dim"),
                 ("STA/LTA %s / %s" % (_f(d.get("ratio"), 1), _f(d.get("trigger_ratio"), 1)),
                  "amber" if (d.get("ratio") or 0) >= 0.7 * (d.get("trigger_ratio") or 99) else "fg_dim")]
        events = d.get("events") or 0
        age = d.get("last_event_age_s")
        lines.append(("Ereign. %d%s" % (events, (", vor %s" % _dur(age).replace(" ", "")) if age is not None else ""), "fg_faint"))
        lines.append(("Spitze STA/LTA %s" % _f(d.get("peak_ratio"), 1), "fg_faint"))
        lines.append(("Betrag %s g" % _f(d.get("magnitude_g"), 3), "fg_faint"))
        return hero, lines

    if kind == "hub_cooling":
        inp = d.get("inputs") or {}

        def v(key, n=1):
            i = inp.get(key) or {}
            return _f(i.get("value"), n) if i.get("ok") else "--"
        if not d.get("present"):
            msg = (inp.get("hp") or {}).get("msg") or "Keine Messumformer am Hub"
            return None, [("Keine Messwerte", "fg_faint"), (msg, "fg_faint")]
        lines = [
            ("HD %s  ND %s bar" % (v("hp"), v("lp")), "fg"),
            ("T0 %s  Tc %s C" % (_f(d.get("t_evap")), _f(d.get("t_cond"))), "fg_dim"),
            ("SH %s  SC %s K" % (_f(d.get("superheat")), _f(d.get("subcooling"))), _sh_color(d.get("superheat"))),
            ("Wasser %s / %s C" % (v("t_water1"), v("t_water2")), "fg_dim"),
            ("Wasser dT %s K" % _f(d.get("water_dt")), "fg_dim"),
        ]
        if tall:
            lines += [
                ("Sauggas %s C" % v("t_suction"), "fg_faint"),
                ("Fluessigkeit %s C" % v("t_liquid"), "fg_faint"),
                ("pW %s / %s bar" % (v("p_water1", 2), v("p_water2", 2)), "fg_faint"),
                ("Wasser dp %s bar" % _f(d.get("water_dp"), 2), "fg_faint"),
                ("Kaeltemittel %s" % (d.get("refrigerant") or "--"), "fg_faint"),
            ]
        return None, lines

    if kind == "hub_energy":
        if not d.get("enabled") or not d.get("present"):
            return ("--", "fg_faint"), [(d.get("msg") or "Kein Energiezaehler", "fg_faint")]
        meters = d.get("meters") or []
        if not meters:
            return ("--", "fg_faint"), [(d.get("msg") or "Keine Zaehlerwerte", "fg_faint")]
        if len(meters) == 1:
            m = meters[0]
            return (_f(m.get("power_w"), 0, " W"), "fg"), [
                ("%s kWh" % _f(m.get("energy_kwh"), 1), "fg_dim"),
                ("%s V  %s A" % (_f(m.get("voltage_v"), 0), _f(m.get("current_a"), 1)), "fg_faint")]
        total = sum(m["power_w"] for m in meters if m.get("power_w") is not None)
        return ("%.0f W" % total, "fg"), [
            ("%s: %s" % (m["name"], _f(m.get("power_w"), 0, " W")), "fg_dim") for m in meters]

    if kind == "hub_system":
        hero = ("ONLINE", "up") if not d.get("booting") else ("START", "amber")
        net = d.get("net_mode") or "--"
        lines = [("Laufzeit %s" % _dur(d.get("uptime_s")), "fg_dim"),
                 ("CPU %s C" % _f(d.get("cpu_temp_c")), _temp_color(d.get("cpu_temp_c"))),
                 ("%s %s" % (net, d.get("ip") or "--"), "fg_faint")]
        if tall:
            lines.append(("I2C %s, %s Sensoren" % ("ok" if d.get("i2c_ok") else "Fehler",
                                                   d.get("i2c_sensors") if d.get("i2c_sensors") is not None else "--"),
                          "fg_faint" if d.get("i2c_ok") else "amber"))
            if d.get("rssi") is not None:
                lines.append(("WLAN %s dBm" % _f(d.get("rssi"), 0), "fg_faint"))
            else:
                lines.append(("Abfrage alle %s s" % _f(d.get("poll_interval_s"), 0), "fg_faint"))
        return hero, lines

    # hub_diff
    if not d.get("ok"):
        return ("--", "fg_faint"), [(d.get("msg") or "Keine Differenzdruck-Werte", "fg_faint")]
    lines = [("%s - %s" % (d.get("a") or "?", d.get("b") or "?"), "fg_dim")]
    if d.get("avg") is not None:
        lines.append(("Mittel %s (%s/%s)" % (_f(d.get("avg")), _f(d.get("min"), 0), _f(d.get("max"), 0)), "fg_faint"))
    lines.append(("dT %sK  dRH %s%%" % (_f(d.get("dt_c"), 2), _f(d.get("dh_pct"))), "fg_faint"))
    return ("%+.1f Pa" % d["dp_pa"], "fg"), lines


def _sh_color(superheat):
    # Überhitzung: unter 3 K Gefahr von Flüssigkeitsschlag, über 15 K ineffizient
    if superheat is None:
        return "fg_dim"
    if superheat < 3:
        return "red"
    if superheat > 15:
        return "amber"
    return "up"


def _temp_color(t):
    if t is None:
        return "fg_dim"
    return "red" if t >= 75 else ("amber" if t >= 65 else "fg_dim")


