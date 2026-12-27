"""
Haupteinstiegspunkt für die Tab5-Firmware. Task-Architektur (uasyncio)
nach dem Vorbild von main.py aus dem T-Display-S3-Projekt: mehrere
nebenläufige Tasks statt einer einzelnen Schleife, damit ein langsamer
Sensor (BME688, ~30s wegen Heizer-Selbsterwärmung) den Rest nicht ausbremst.

WICHTIG - Stand dieser Datei: Die reine Sensor-/Logik-Seite (Config,
Sensor-Abstraktion, Historie, SD-Logging, Web-UI) ist fertig und teils
sogar ohne Hardware testbar (siehe tools/sim_test.py). Der LVGL/m5ui-
Initialisierungsteil unten ist dagegen ein "bestes Vorbild" ohne
Möglichkeit, ihn vor Ankunft der echten Tab5 zu verifizieren - die
exakten m5ui/UIFlow2-Aufrufe (Display-Init, Screen-Aktivierung,
LVGL-Task-Pumpe im uasyncio-Loop) MÜSSEN auf dem echten Gerät
gegengeprüft werden. Entsprechend markierte TODO-Kommentare zeigen, wo.

Benötigte Dateien auf dem Gerät (Wurzel, siehe README.md für die
vollständige Liste inkl. sensors/ und widgets/):
  config.py, wifi_manager.py, api_client.py/ha_client.py (Betriebsart online),
  cm4_hub.py (Betriebsart hmi), web_server.py,
  theme.py, main.py  <- diese Datei
"""

from machine import Pin, I2C
import sys
import time
import gc
import uasyncio as asyncio

# Boot-Zeitmessung (Nutzerfrage: "dauert beim Laden einige Sekunden, ist
# das normal?") - time.ticks_ms() statt time.time(), da die RTC vor dem
# NTP-Sync weiter unten noch keine sinnvolle Uhrzeit hat und ticks_ms()
# unabhängig davon ab Boot hochzählt. _boot_t0 so früh wie möglich im
# Skript gesetzt, um auch den Import-/Modul-Ladevorgang selbst mit
# einzuschließen, nicht erst den Code danach.
_boot_t0 = time.ticks_ms()


def _boot_log(label):
    print("[Boot-Zeit] %6d ms - %s" % (time.ticks_diff(time.ticks_ms(), _boot_t0), label))


def _early_wifi_start():
    """WLAN-Verbindung SOFORT anstossen, noch VOR den ~8s dauernden Modul-Imports:
    Der WLAN-Chip baut sie selbststaendig auf, waehrend hier noch Python-Dateien
    uebersetzt werden (Boot-Log: der Aufbau dauert ~9,5s - vorher startete er erst
    danach). Liest nur die SSID/das Passwort direkt aus config.json (kein config-
    Import noetig). Schlaegt etwas fehl, laeuft der normale Weg (boot_network_task)."""
    try:
        _boot_log("Fruehstart: Start")
        import ujson
        with open("/flash/config.json") as f:
            _early_cfg = ujson.load(f)
        wifi_cfg = _early_cfg.get("wifi", {})
        _net = _early_cfg.get("network", {}) or {}
        if ((_net.get("sensor_ap", {}) or {}).get("mode") == "lan"
                and (_net.get("lan", {}) or {}).get("enabled")):
            # Heimnetz über LAN, WLAN nur als Sensor-AP -> kein WLAN-Frühstart
            _boot_log("Fruehstart: uebersprungen (Sensor-AP mit LAN)")
            return
        _boot_log("Fruehstart: config.json gelesen")
        import wifi_manager   # erzeugt die beiden WLAN-Objekte (Chip-Initialisierung)
        _boot_log("Fruehstart: wifi_manager importiert")
        if wifi_manager.early_connect(wifi_cfg.get("ssid", ""), wifi_cfg.get("password", "")):
            _boot_log("WLAN-Fruehstart angestossen")
    except Exception as e:
        print("WLAN-Fruehstart uebersprungen:", e)


_early_wifi_start()


import config
import wifi_manager
import web_server
import atom_client
import theme
import i18n
import ntp_clock
import widget_sources
import fetch_worker
import net_config
import perf
import live_stats
import sensor_hub
import layout_view
import edition
# Module der Betriebsart (edition.py) - der Rest bleibt ungeladen
if edition.IS_ONLINE:
    import api_client
    import ha_client
    cm4_hub = None
else:
    import cm4_hub
    api_client = ha_client = None
from widgets import screen as screen_size
import api_data
_boot_log("Basis-Module importiert")
# Hintergrund-Worker EINMAL jetzt anlegen (solange der Speicher noch nicht fragmentiert ist) und
# dauerhaft weiterverwenden. Frueher wurde fuer jeden Abruf ein neuer Thread gestartet - ueber
# Nacht schlug das nach 15-90 min dauerhaft mit "can't create thread" fehl.
_boot_log("Thread-Pool: %d Worker" % fetch_worker.start_pool())

from sensors.air_quality import SensorManager, LocalBME688Source, SensorReading
from sensors.microphone import LocalMicSource, MicReading
from sensors.noise_bands import BandAnalyzer
from sensors.history import TieredHistory
_boot_log("Sensor-Module importiert")

from screens.dashboard import DashboardScreen
import screens.widget_catalog as widget_catalog
# Access-Point-Modus: DC-Monitor & Co. direkt abfragen (siehe widget_catalog.local_only_mode)
widget_catalog.local_only_mode = lambda: not _network_available
from burger_menu import BurgerMenu
_boot_log("Screens/Menü importiert")

# ---------------------------------------------------------------------------
# Konfiguration laden
# ---------------------------------------------------------------------------
cfg = config.load()
_boot_log("config geladen")

# Für die Web-UI (/system, siehe web_server.py::get_battery_info) - vom
# battery_task() unten regelmäßig aktualisiert, initial None/None bis der
# erste Zyklus gelaufen ist (Web-UI zeigt dann "nicht verfügbar" statt
# eines falschen Platzhalterwerts).
_last_battery_info = {"percent": None, "voltage_mv": None, "charging": False}

# Ladestatus-Erkennung (Blitz in der Statusleiste + /system im Web-UI).
# Auf dem Tab5 mit dieser Firmware liefert M5.Power.isCharging() den Wert
# genau INVERTIERT (am Gerät beobachtet: ohne USB-Kabel True, mit Kabel
# False). Darum:
#   1. Bevorzugt die USB-Spannung (getVBUSVoltage, mV) - eindeutig, falls
#      die Firmware einen Messwert liefert (<= 0 = "nicht unterstützt").
#   2. Sonst isCharging(), mit CHARGE_STATUS_INVERTED korrigiert.
# Sollte eine spätere Firmware isCharging() reparieren, hier auf False setzen.
CHARGE_STATUS_INVERTED = True
VBUS_PRESENT_MV = 4000
_charge_source_logged = False


def _read_charging():
    """True, wenn das Tab5 gerade über USB versorgt/geladen wird."""
    global _charge_source_logged
    vbus = None
    try:
        vbus = M5.Power.getVBUSVoltage()
    except Exception:
        vbus = None
    # 0 oder negativ = nicht unterstützt/kein Messwert -> isCharging() nutzen
    if isinstance(vbus, (int, float)) and vbus > 0:
        if not _charge_source_logged:
            print("Ladestatus über VBUS-Spannung (%d mV)" % vbus)
            _charge_source_logged = True
        return vbus >= VBUS_PRESENT_MV
    try:
        raw = M5.Power.isCharging()
    except Exception:
        return False
    if not _charge_source_logged:
        print("Ladestatus über isCharging() = %r (invertiert: %s)" % (raw, CHARGE_STATUS_INVERTED))
        _charge_source_logged = True
    # M5Unified kann -1 ("unbekannt") liefern -> nie als Laden werten
    if raw is True or raw == 1:
        state = True
    elif raw is False or raw == 0:
        state = False
    else:
        return False
    return (not state) if CHARGE_STATUS_INVERTED else state

# Theme/Sprache aus der gespeicherten Config anwenden - MUSS vor dem Bau
# irgendeines Widgets passieren, da theme.py/i18n.py ihre Werte (COLORS/
# STRINGS) nur beim jeweiligen set_mode()/set_lang()-Aufruf aktualisieren,
# nicht laufend aus cfg nachschlagen (siehe theme.py-Docstring). Bisher
# gab es diesen Aufruf beim Boot GAR NICHT (nur der frühere, inzwischen
# entfernte Settings-Screen rief es bei einer Live-Änderung auf) - eine
# über das Web-UI (/system) gespeicherte Einstellung hätte also nie
# gewirkt, auch nicht nach einem Neustart.
theme.set_mode(cfg.get("theme_mode", "dark"), cfg.get("theme_colors"))
i18n.set_lang(cfg.get("language", "de"))

# Für die Uhr (widgets/clock_widget.py) und den Kalender (widget_sources.py)
# - siehe ntp_clock.py. Muss VOR dem Bau des Dashboards passieren, damit die
# Uhr direkt beim ersten Tick den richtigen utc_offset/dst_auto nutzt.
ntp_clock.set_general(cfg.get("general", {}))

# ---------------------------------------------------------------------------
# I2C-Bus (Grove-Port/PORT.A): SDA=GPIO53, SCL=GPIO54 (Tab5-Pinout).
# NICHT 21/22: GPIO22 ist LCD_BL (Display-Hintergrundlicht) - ein I2C-Treiber
# dort schaltet das Display ohne Fehlermeldung aus. Interner Bus (Touch/IMU/
# RTC/Power) liegt auf GPIO31/32. Bei Display-Problemen zuerst
# DEBUG_SKIP_I2C_BUS/DEBUG_DISABLE_I2C_SENSORS auf True setzen.
# ---------------------------------------------------------------------------
DEBUG_SKIP_I2C_BUS = False

if DEBUG_SKIP_I2C_BUS:
    print("DEBUG_SKIP_I2C_BUS=True - I2C(0) wird gar nicht erst erstellt, siehe main.py")
    i2c = None
else:
    try:
        i2c = I2C(0, sda=Pin(53), scl=Pin(54), freq=100000)
    except Exception as e:
        print("I2C-Init fehlgeschlagen:", e)
        i2c = None

# ---------------------------------------------------------------------------
# SD-Karte mounten - TODO: exakten UIFlow2/MicroPython-Aufruf für die Tab5
# gegenprüfen (üblich ist etwas wie `uos.mount(SDCard(...), "/sd")`, aber
# die Tab5 hat ggf. eine eigene Hilfsfunktion dafür in ihrem BSP-Paket).
# ---------------------------------------------------------------------------
_boot_log("I2C-Bus initialisiert")
# Messwerte werden NUR im RAM gehalten (TieredHistory, max. 6 h) - kein
# SD-Karten-Logging mehr.

# ---------------------------------------------------------------------------
# Sensoren initialisieren
# ---------------------------------------------------------------------------
room_sensor_cfg = cfg["room_sensor"]

# DEBUG_DISABLE_I2C_SENSORS: siehe DEBUG_SKIP_I2C_BUS oben - jetzt
# ebenfalls False, da die echten Pins (53/54) mit den I2C-Timeout-
# Aussetzern nichts zu tun haben sollten, die ursächlich mit den FALSCHEN
# Pins (21/22, davon einer die Backlight-Leitung!) beobachtet wurden.
# Bei Problemen zuerst wieder auf True setzen, um Sensoren als Ursache
# auszuschließen.
DEBUG_DISABLE_I2C_SENSORS = False
_sensor_i2c = None if DEBUG_DISABLE_I2C_SENSORS else i2c
if DEBUG_DISABLE_I2C_SENSORS:
    print("DEBUG_DISABLE_I2C_SENSORS=True - Sensoren bekommen kein i2c-Objekt, siehe main.py")

# Betriebsart (edition.py): online = Info-Dashboard, hmi = Messwerte. Nur
# die Teile der aktiven Betriebsart werden angelegt bzw. gestartet.
if edition.IS_ONLINE:
    api = api_client.ApiClient(cfg["server"]["base_url"])
    # Siehe api_client.py::ApiClient.enabled - standardmäßig AUS
    # (config.py-Default), da kein separater Magic-Mirror-Server geplant ist.
    api.enabled = cfg["server"].get("enabled", False)
else:
    api = None
# Messtakt des lokalen Sensors (10 s) - getrennt vom allgemeinen
# poll_interval_s (Dashboard-Refresh/Online-Widgets, 20 s)
LOCAL_INTERVAL_S = max(5, int(room_sensor_cfg.get("local_interval_s", room_sensor_cfg["poll_interval_s"])))
local_air = LocalBME688Source(
    i2c=_sensor_i2c,
    iaq_cfg=cfg["iaq"],
    sample_interval_s=float(LOCAL_INTERVAL_S),
    offsets=room_sensor_cfg.get("offsets", {}),
)
air_sensor_manager = SensorManager(local_air, history=None)  # Verlauf führt local_sensor_log_task()

# Gerade ANGEZEIGTES Profil, wenn es vom gespeicherten "active_dashboard_id"
# abweicht (automatischer Wechsel speichert nicht bei jedem Schritt auf den
# Flash). None = gespeichertes Profil anzeigen.
_runtime_profile_id = None


def _get_shown_dashboard_profile(fresh_cfg):
    if _runtime_profile_id:
        for profile in fresh_cfg["screens"]["dashboards"]:
            if profile.get("id") == _runtime_profile_id:
                return profile
    return _get_active_dashboard_profile(fresh_cfg)


def _get_active_dashboard_profile(fresh_cfg):
    """Multi-Dashboard-Feature (Nutzerwunsch: "Dashboard 1"/"Dashboard 2"
    umschaltbar, z.B. Arbeit/Zuhause) - findet das gerade aktive Profil
    (config.py "screens.active_dashboard_id") in "screens.dashboards".
    Fällt auf das ERSTE Profil zurück, falls die aktive id aus irgendeinem
    Grund nicht (mehr) existiert (z.B. nach einem manuellen config.json-
    Edit) - lieber IRGENDEIN gültiges Dashboard zeigen als abzustürzen."""
    profiles = fresh_cfg["screens"]["dashboards"]
    active_id = fresh_cfg["screens"].get("active_dashboard_id")
    for profile in profiles:
        if profile.get("id") == active_id:
            return profile
    return profiles[0]


def _find_widget_cfg(widget_id, default):
    """Sucht ein Widget anhand seiner id in der Dashboard-Konfiguration -
    z.B. für Sensor-Parameter, die zwar technisch beim Sensor selbst
    ansetzen (nicht bei der Anzeige), aber trotzdem im /dashboard-Editor
    bearbeitbar sein sollen wie jede andere Widget-Einstellung auch
    (siehe config.py "acceleration"-Widget: sta_tau_s/lta_tau_s/trigger_ratio).

    Sucht seit dem Multi-Dashboard-Feature zuerst im AKTIVEN Profil (das
    ist zum Boot-Zeitpunkt, wenn diese Funktion läuft, relevant - eine
    physische Sensor-Kalibrierung wie hier ist pro GERÄT sinnvoll, nicht
    pro Dashboard-Profil), fällt aber auf ALLE Profile zurück, falls dort
    nichts gefunden wird (z.B. falls jemand das Widget nur in "Dashboard 2"
    konfiguriert hat, obwohl "Dashboard 1" aktiv ist - besser eine
    gefundene Einstellung verwenden als stumpf beim Default zu bleiben)."""
    active_profile = _get_active_dashboard_profile(cfg)
    for w in active_profile["widgets"]:
        if w.get("id") == widget_id:
            return w
    for profile in cfg["screens"]["dashboards"]:
        for w in profile["widgets"]:
            if w.get("id") == widget_id:
                return w
    return default


# Beschleunigung/Erschütterung (BMI270) nur in der Betriebsart "hmi"
if edition.IS_HMI:
    from sensors.accelerometer import LocalAccelSource
    accel_widget_cfg = _find_widget_cfg("acceleration", {})
    accel_source = LocalAccelSource(
        i2c=_sensor_i2c,
        sta_tau_s=accel_widget_cfg.get("sta_tau_s", 0.5),
        lta_tau_s=accel_widget_cfg.get("lta_tau_s", 30.0),
        trigger_ratio=accel_widget_cfg.get("trigger_ratio", 3.0),
        # Mindest-Amplitude in g (Widget-Feld "min_amplitude_g"): verhindert Fehlalarme in
        # sehr ruhiger Umgebung, siehe sensors/quake_trigger.py. 0 = ausgeschaltet.
        min_amplitude_g=accel_widget_cfg.get("min_amplitude_g", 0.02),
    )
    _boot_log("BME688/Beschleunigungssensor initialisiert")
else:
    accel_widget_cfg = {}
    accel_source = None
    _boot_log("BME688 initialisiert")
mic_cfg = cfg["microphone"]
# "i2s=None" ist jetzt korrekt so (kein TODO mehr) - sensors/microphone.py
# nutzt M5.Mic.begin()/record()/end() (offizielle UIFlow2-API, siehe
# m5-docs "Tab5 Mic"), kein manuelles I2S-Setup nötig.
mic_source = LocalMicSource(i2s=None, sample_window=mic_cfg["sample_window"])
# Waehrend der Alarmton laeuft, NICHT aufnehmen (M5.Speaker.end() im Mic-Read
# wuerde den Ton abschneiden - Mic und Speaker teilen sich die Audio-Hardware).
mic_source.skip_if = lambda: _alarm_playing
# Frequenzbänder nur berechnen, wenn ein Widget sie gerade zeigt (Equalizer,
# Balken im Lärmpegel-Widget) - sonst sparen wir die teuerste Rechnung.
mic_source.bands_wanted = lambda: (dashboard_screen is not None
                                   and dashboard_screen.needs_mic_bands())
# Der frühere NanoC6-Sensor-Hub-Betrieb (sensor_hub.py als Datenquelle) ist
# entfernt (Aufräumen). sensor_hub.py liefert nur noch den nicht
# blockierenden HTTP-Client und den Zustand für /api/data (api_data.py);
# Der CM4Stack SensorHub (Betriebsart "hmi") läuft separat über cm4_hub.py.
_noise_cfg = cfg.get("sensor_hub", {}).get("noise", {})
try:
    mic_source.cal_offset_db = float(_noise_cfg.get("calibration_offset_db", 100.0))
except (TypeError, ValueError):
    pass
# Core2-kompatible Bänder in dB für /api/data - nur alle 10 s und in
# Häppchen berechnet (siehe LocalMicSource.read_async)
mic_source.band_analyzer = BandAnalyzer(sample_rate=16000, num_samples=mic_cfg["sample_window"])
mic_source.band_analyzer.perf_add = perf.add
mic_source.perf_add = perf.add

# Verlauf NUR im RAM und nur so viel, wie die Diagramm-Widgets brauchen
# (höchstens 6 h): jeder Messwert der letzten ~65 min, davor ein 3-Minuten-
# Mittelwert bis 6 h zurück - siehe sensors/history.py::TieredHistory.
# Gespeichert werden nur diese Messgrößen:
HISTORY_KEYS = ("temp_c", "humidity", "pressure_hpa", "iaq_score", "sound_db")
history = TieredHistory(keys=HISTORY_KEYS)
history_long = None   # früher grober 5-Minuten-Verlauf - steckt jetzt in history

# ---------------------------------------------------------------------------
MAX_EXTERNAL = edition.MAX_EXTERNAL   # online: Extern 1 und Extern 2, hmi: keine
# Bis zu 2 externe Messgeräte (NanoC6/Atom, nur lesend über /api/status)
# - jeweils ein eigener In-RAM-Ringpuffer, analog zu `history`
# oben, aber gefuellt von external_sensor_log_task() (siehe unten) statt
# von local_sensor_log_task(). Weitere Einträge in der Config werden
# ignoriert. In der Betriebsart "hmi" leer (Sensoren kommen vom SensorHub).
# ---------------------------------------------------------------------------
external_sources_cfg = [dict(s) for s in room_sensor_cfg.get("external_sources", [])[:MAX_EXTERNAL]]
# Immer alle Plätze anlegen - so kann eine Quelle später über /sensors
# ohne Neustart dazukommen (siehe _refresh_external_sources()).
while len(external_sources_cfg) < MAX_EXTERNAL:
    external_sources_cfg.append({"name": "Extern %d" % (len(external_sources_cfg) + 1), "base_url": "", "enabled": False})
external_histories = [TieredHistory(keys=HISTORY_KEYS[:4] + ("pressure_bar",)) for _ in external_sources_cfg]

if edition.IS_ONLINE:
    # -----------------------------------------------------------------------
    # WLED-Lichtsteuerung (ein Widget, ALLE konfigurierten WLED-Geräte
    # synchron, siehe config.py DEFAULTS["wled_lights"] und
    # screens/online_widgets.py::_build_wled_light()) - nur EINMAL beim Boot
    # eingelesen; eine Änderung der Geräteliste wirkt erst nach einem Neustart.
    # -----------------------------------------------------------------------
    wled_devices_cfg = cfg.get("wled_lights", {}).get("devices", [])

    # -----------------------------------------------------------------------
    # Home Assistant Client (ha_entity/ha_switch-Kacheln)
    # -----------------------------------------------------------------------
    ha_cfg = cfg["home_assistant"]
    ha = ha_client.HomeAssistantClient(ha_cfg["base_url"], ha_cfg["token"])
    # Siehe ha_client.py::HomeAssistantClient.enabled - standardmäßig AUS
    # (config.py-Default), bis ein echter Home-Assistant-Server/MQTT-Proxy
    # existiert. Die Licht-/Steckdosen-Schalter im Dashboard bleiben trotzdem
    # sichtbar, zeigen nur "n/a" statt einen echten Zustand.
    ha.enabled = ha_cfg.get("enabled", False)
else:
    wled_devices_cfg = []
    ha = None

# ---------------------------------------------------------------------------
# M5Stack-Atom-Relais-Boards (je 2 Relais, beide Betriebsarten) - siehe
# atom_client.py. Index entspricht config.json "atom_boards"[i] bzw.
# "board_index" einer relay_pair-Kachel. Einstellungen unter /switches.
# ---------------------------------------------------------------------------
atom_boards_cfg = cfg.get("atom_boards", [])
atom_clients = [atom_client.AtomClient(board.get("base_url", "")) for board in atom_boards_cfg]
for _client, _board_cfg in zip(atom_clients, atom_boards_cfg):
    _client.enabled = _board_cfg.get("enabled", False)

# ---------------------------------------------------------------------------
# LVGL/m5ui-Grundgerüst
#
# Verifizierte Init-Reihenfolge (auf echter Hardware getestet, siehe
# README): M5.begin() MUSS vor m5ui.init() kommen, der "Screen" ist ein
# m5ui.M5Page (nicht lv.obj()), aktiviert wird er über page0.screen_load()
# (nicht lv.scr_load()). Alle anderen Widgets im Projekt (Card, StatusBar,
# TrafficLight, ...) nutzen ganz normales lv.obj()/lv.label()/... mit
# parent=<M5Page> - das funktioniert unverändert, da M5Page ein normaler
# LVGL-Parent ist (bestätigt getestet: lv.label(page0) zeigt Text an).
# ---------------------------------------------------------------------------


def _on_brightness_changed(percent):
    # Widgets.setBrightness(0-255) ist die offizielle UIFlow2-API dafür
    # (dieselbe "Widgets"-Referenz, mit der main.py oben schon
    # setRotation() aufruft, siehe uiflow-micropython-Doku "Widgets - A
    # basic UI library"). Bewusst mit try/except abgesichert: ein
    # GitHub-Issue (m5stack/uiflow-micropython #85) berichtet, dass die
    # Helligkeit auf dem Tab5 in Kombination mit M5UI/LVGL evtl. nicht
    # greift - falls das hier ebenfalls auftritt, im REPL zur Diagnose
    # `dir(Widgets)` prüfen, ob/wie die Methode auf dieser Firmware
    # tatsächlich heißt.
    level = max(0, min(255, round(percent * 255 / 100)))
    try:
        Widgets.setBrightness(level)
    except Exception as e:
        print("Helligkeit: Widgets.setBrightness(%d) fehlgeschlagen: %r" % (level, e))
    else:
        print("Helligkeit gesetzt: %d%% (Widgets.setBrightness(%d))" % (percent, level))


# Ausrichtung beim Start (quer/hochkant) - gilt bis zum nächsten Neustart,
# auch wenn sie im Web-UI inzwischen umgestellt wurde.
ORIENTATION = layout_view.orientation(cfg)

_boot_log("Modul-Initialisierung fertig, vor M5-Import")
try:
    import M5
    from M5 import *
    import m5ui
    import lvgl as lv

    M5.begin()
    _boot_log("M5.begin() fertig")
    # Ausrichtung (config.json "display", Web-UI: Dashboard-Editor -> Anzeige
    # am Tab5): quer 1280x720 = setRotation(3) wie bisher, hochkant 720x1280 =
    # setRotation(0); "flip" dreht jeweils um 180° (siehe layout_view.ROTATION).
    # Muss VOR m5ui.init() passieren - LVGL übernimmt dabei die Bildgröße.
    Widgets.setRotation(layout_view.rotation(cfg))
    # Gespeicherte Helligkeit direkt beim Boot anwenden (nicht erst nach
    # der ersten Slider-Bewegung im Burger-Menü) - siehe
    # _on_brightness_changed() oben für die Begründung/Fallback-Hinweise.
    _on_brightness_changed(cfg.get("brightness", 80))
    m5ui.init()
    _boot_log("m5ui.init() fertig")
    # Tatsächliche Bildgröße von LVGL übernehmen (Raster, Statusleiste,
    # Burger-Menü richten sich danach); Rückfall: Größe laut Ausrichtung.
    try:
        _disp = lv.display_get_default() if hasattr(lv, "display_get_default") else lv.disp_get_default()
        _w, _h = _disp.get_horizontal_resolution(), _disp.get_vertical_resolution()
    except Exception:
        _w, _h = layout_view.SCREEN_SIZE[ORIENTATION]
    if (_h > _w) != (ORIENTATION == layout_view.PORTRAIT):
        # Firmware hat die Drehung nicht an LVGL weitergegeben - das Layout
        # folgt der echten Bildgröße, damit nichts aus dem Bild ragt.
        print("Hinweis: LVGL meldet %dx%d, eingestellt ist %s" % (_w, _h, ORIENTATION))
    screen_size.set_size(_w, _h)
    print("Display: %s, %dx%d" % (ORIENTATION, _w, _h))

    # NUR EINE m5ui.M5Page - zwei komplette 1280x720-Bildschirme
    # gleichzeitig im Speicher zu halten (jeweils mit eigenem Framebuffer)
    # hat beim ersten Test zu einem weißen, eingefrorenen Display geführt
    # (vermutlich Speichererschöpfung) - stattdessen wird auf DERSELBEN
    # Page zwischen den Dashboard-Profilen umgeschaltet, genau wie beim
    # Live-Reload schon bewährt: alten Screen sauber abbauen (destroy() +
    # page.clean()), neuen Screen aufbauen. Siehe _switch_to_dashboard() unten.
    page = m5ui.M5Page(bg_c=theme.bg_int())   # Hintergrund des Farbschemas (/system -> Darstellung)

    burger_menu = BurgerMenu(
        page=page,
        wifi_mgr=wifi_manager,
        cfg=cfg,
        cfg_save=config.request_save,
        on_brightness_changed=_on_brightness_changed,
        switch_to_dashboard=lambda: _switch_to_dashboard(),
        # Multi-Dashboard-Feature (siehe config.py "screens.
        # dashboards") - Funktion(profile_id), siehe _switch_dashboard_
        # profile() unten. get_dashboard_profiles liefert die aktuelle
        # Liste (id+name je Profil) frisch bei jedem Menü-Öffnen, damit
        # ein zwischenzeitlich über das Web-UI umbenanntes Profil auch
        # ohne Neustart mit dem neuen Namen im Menü auftaucht.
        switch_dashboard_profile=lambda pid: _switch_dashboard_profile(pid),
        get_dashboard_profiles=lambda: [
            {"id": p["id"], "name": p.get("name", p["id"])}
            for p in config.load_readonly()["screens"]["dashboards"]
        ],
        get_active_dashboard_id=lambda: _shown_profile_id(),
    )

    def _build_dashboard_screen():
        global dashboard_screen
        # Zwischengespeicherte Konfiguration (config.load_readonly) statt
        # config.load(): spart beim Dashboard-Wechsel das erneute Lesen und
        # Umrechnen von config.json; jede Speicherung leert den Cache.
        fresh_cfg = config.load_readonly()
        active_profile = _get_shown_dashboard_profile(fresh_cfg)
        dashboard_screen = DashboardScreen(
            # Hochkant: Raster 2x4/2x5 und Hochkant-Layout des Dashboards
            screen_config=layout_view.effective_profile(active_profile, ORIENTATION),
            api_client=api,
            air_sensor_manager=air_sensor_manager,
            accel_source=accel_source,
            mic_source=mic_source,
            history=history,
            ha_client=ha,
            atom_clients=atom_clients,
            parent=page,
            on_menu_pressed=burger_menu.open,
            # Für die Diagramm-Widgets (Balken-/Liniendiagramm) - dieselben
            # RAM-Ringpuffer wie /sensors und die Web-UI-Grafiken, siehe
            # dashboard.py::DashboardScreen.__init__-Docstring.
            history_long=history_long,
            external_histories=external_histories,
            external_sources_cfg=external_sources_cfg,
            # WLED-Lichtsteuerung (Nutzerwunsch) - dieselbe geteilte
            # Geräteliste für alle 3 Dashboards, siehe wled_devices_cfg
            # oben/widget_catalog.py::_build_wled_light().
            wled_devices=wled_devices_cfg,
            # Tab-Leiste mittig in der Statusleiste (Nutzerwunsch: direkt
            # zwischen den Dashboards wechseln, ohne Burger-Menü). Gleicher
            # Wechsel-Pfad wie die Profil-Buttons im Burger-Menü.
            dashboard_tabs=[
                {"id": p["id"], "name": p.get("name", p["id"])}
                for p in fresh_cfg["screens"]["dashboards"]
            ] if fresh_cfg["screens"].get("show_tabs", True) else None,
            active_tab_id=active_profile.get("id"),
            on_tab_selected=lambda pid: _switch_dashboard_profile(pid),
        )
        web_server.relay_set_from_partner = dashboard_screen.set_relay_state
        web_server.get_widget_snapshot = dashboard_screen.get_snapshot
        web_server.relay_set_from_partner = dashboard_screen.set_relay_state

    def _switch_dashboard_profile(profile_id, persist=True):
        """Wechselt das angezeigte Dashboard-Profil und baut den Screen neu
        auf. persist=True (Tab, Wischen, Burger-Menü): Auswahl wird als
        "active_dashboard_id" gespeichert (gebündelt über request_save).
        persist=False (automatischer Wechsel): nur anzeigen, kein Flash-
        Schreibzugriff alle paar Sekunden."""
        global _runtime_profile_id
        if persist:
            cfg_now = config.load_readonly()
            if cfg_now["screens"].get("active_dashboard_id") != profile_id:
                cfg_now["screens"]["active_dashboard_id"] = profile_id
                config.request_save(cfg_now)
            _runtime_profile_id = None
        else:
            _runtime_profile_id = profile_id
        _switch_to_dashboard()

    def _switch_to_dashboard():
        global dashboard_screen
        # WICHTIG: auch dashboard_screen selbst abbauen, falls es schon
        # aktiv ist (z.B. Bürger-Menü geöffnet, während man schon auf dem
        # Dashboard war, und dann trotzdem auf "DASHBOARD" getippt) -
        # sonst bleibt dessen eigener Uhr-Timer aktiv und läuft nach dem
        # gleich folgenden page.clean() gegen bereits gelöschte Objekte
        # (LvReferenceError, komplettes Einfrieren inkl. stehender Uhr -
        # genau das wurde gemeldet).
        if dashboard_screen is not None:
            try:
                dashboard_screen.destroy()
            except Exception as e:
                print("Dashboard-Cleanup fehlgeschlagen:", e)
            dashboard_screen = None
        page.clean()
        # Optimierungs-Backlog Punkt 4 - der alte
        # Screen ist gerade komplett abgebaut (destroy() + page.clean()
        # haben potenziell hunderte LVGL-Objekte freigegeben) - JETZT
        # aufräumen, BEVOR der neue Screen seinerseits wieder viele neue
        # Objekte anlegt, hält den Speicher-Spitzenwert während des
        # Übergangs niedriger und beugt Heap-Fragmentierung vor. Laut
        # Speicher-Check (>23MB frei) nicht dringend, aber billig.
        gc.collect()
        _build_dashboard_screen()
        _note_dashboard_switch()

    def _on_gesture(e):
        """Wischen nach links = nächstes, nach rechts = voriges Dashboard.
        Der Wechsel selbst läuft verzögert in dashboard_switch_task(), nicht
        hier im Touch-Ereignis (der Neuaufbau löscht die berührte Kachel)."""
        if not config.load_readonly()["screens"].get("swipe", True):
            return
        if burger_menu is not None and burger_menu._overlay is not None:
            return   # Menü offen - Wischen gehört dem Menü
        try:
            indev = lv.indev_active() if hasattr(lv, "indev_active") else lv.indev_get_act()
            direction = indev.get_gesture_dir()
        except Exception:
            return
        if direction == lv.DIR.LEFT:
            _request_profile_step(1)
        elif direction == lv.DIR.RIGHT:
            _request_profile_step(-1)

    try:
        from lvgl_safety import lvgl_safe_callback as _safe_cb
        page.add_event_cb(_safe_cb(label="Wischgeste")(_on_gesture), lv.EVENT.GESTURE, None)
    except Exception as e:
        print("Wischgeste nicht verfügbar:", e)

    _boot_log("vor _build_dashboard_screen() (Widget-Aufbau)")
    _build_dashboard_screen()
    _boot_log("_build_dashboard_screen() fertig")

    page.screen_load()
    _boot_log("page.screen_load() fertig - Dashboard jetzt sichtbar")
    print("Screen geladen:", page)

    _HAS_DISPLAY = True
except Exception as e:
    print("LVGL/m5ui nicht verfügbar (erwartet auf dem Desktop, NICHT auf der Tab5):")
    sys.print_exception(e)  # vollständiger Traceback mit Zeilennummer, nicht nur str(e)
    dashboard_screen = None
    burger_menu = None
    _HAS_DISPLAY = False


# ---------------------------------------------------------------------------
# Live-Reload ohne Neustart - siehe web_server.py::request_reload-Docstring
# und screens/widget_catalog.py::WidgetCatalogScreen.destroy(). Die Web-UI
# setzt nach dem Speichern nur ein Flag; die eigentliche Arbeit passiert
# unten in reload_watcher_task(), synchron und im selben uasyncio-Tick wie
# alles andere LVGL-bezogene - NIE direkt aus einem HTTP-Request-Handler
# heraus (web_server.py läuft technisch im selben Loop, aber ein Reload
# mitten in einer laufenden Response wäre unnötig riskant).
# ---------------------------------------------------------------------------
_reload_requested = False


def _request_reload():
    global _reload_requested
    _reload_requested = True


web_server.request_reload = _request_reload


def _do_reload():
    """Baut das Dashboard mit der aktuellen config.json komplett neu auf,
    OHNE das Gerät neu zu starten - siehe destroy() für die Aufräum-Seite.
    Bewusst NICHT async und ohne jedes await dazwischen: läuft in einem
    Rutsch, damit kein anderer Task (Refresh, Touch-Event, ...) mitten in
    einem halb aufgeräumten/halb neu aufgebauten Screen dazwischenfunkt."""
    global cfg, dashboard_screen

    if not _HAS_DISPLAY:
        return

    if dashboard_screen is None:
        # Kein Dashboard aufgebaut (z.B. vorheriger Aufbau fehlgeschlagen) -
        # dann direkt neu aufbauen statt nichts zu tun.
        print("Live-Reload: kein Dashboard vorhanden, baue neu auf...")
        cfg = config.load()
        try:
            page.clean()
            gc.collect()
            _build_dashboard_screen()
        except Exception as e:
            print("Live-Reload fehlgeschlagen:")
            sys.print_exception(e)
        return

    print("Live-Reload: baue Dashboard neu auf...")
    cfg = config.load()
    _refresh_external_sources()

    # Theme/Sprache/Zeitzone VOR dem Neuaufbau anwenden - siehe Kommentar
    # bei der ersten Anwendung beim Boot weiter oben (COLORS/STRINGS werden
    # nur beim set_mode()/set_lang()-Aufruf aktualisiert, nicht laufend aus
    # cfg nachgeschlagen - ein Neuaufbau VOR dieser Anwendung würde also mit
    # der alten Farbe/Sprache neu bauen).
    theme.set_mode(cfg.get("theme_mode", "dark"), cfg.get("theme_colors"))
    i18n.set_lang(cfg.get("language", "de"))
    ntp_clock.set_general(cfg.get("general", {}))
    try:
        # die Page selbst wird nicht neu erzeugt -> ihren Hintergrund nachziehen
        page.set_style_bg_color(lv.color_hex(theme.bg_int()), 0)
    except Exception as e:
        print("Theme: Page-Hintergrund nicht gesetzt:", e)

    # Backend-"enabled"-Flags neu ziehen, falls sich das gerade über
    # /system oder /atom/save geändert hat.
    if api is not None:
        api.enabled = cfg["server"].get("enabled", False)
        api.base_url = cfg["server"].get("base_url", api.base_url).rstrip("/")
    if ha is not None:
        ha.enabled = cfg["home_assistant"].get("enabled", False)
    for _client, _board_cfg in zip(atom_clients, cfg.get("atom_boards", [])):
        _client.enabled = _board_cfg.get("enabled", False)
        _client.base_url = _board_cfg.get("base_url", _client.base_url).rstrip("/")

    try:
        dashboard_screen.destroy()
        page.clean()
        gc.collect()  # siehe Kommentar in _switch_to_dashboard() (Optimierungs-Backlog Punkt 4)
        _build_dashboard_screen()
    except Exception as e:
        # Absichtlich KEIN Absturz des ganzen Geräts, falls der Neuaufbau
        # scheitert (z.B. eine kaputt gespeicherte Widget-Config) - dann
        # bleibt der Screen bis zum nächsten harten Neustart leer, statt
        # auf den alten Zustand zurückzufallen (bekannter Schwachpunkt).
        print("Live-Reload fehlgeschlagen - Dashboard bleibt leer, bis reboot passiert:")
        sys.print_exception(e)
        return

    # BurgerMenu selbst nicht neu erzeugen (baut sein Overlay erst beim
    # nächsten Öffnen neu auf, kein bestehender Screen-Aufbau, der
    # aufgeräumt werden müsste) - nur die cfg-Referenz auffrischen, damit
    # z.B. eine neu gespeicherte Helligkeit beim nächsten Öffnen stimmt.
    burger_menu.cfg = cfg
    print("Live-Reload abgeschlossen.")


# ---------------------------------------------------------------------------
# Auslastungs-Monitor (Nutzerfrage: "ist das Tab5 mit den Dashboards
# überfordert?"). Misst, wie pünktlich die Haupt-Schleife ist: der Task
# will alle 200 ms laufen - kommt er deutlich später dran, war der
# Hauptthread (LVGL + asyncio + Web-Server teilen sich den) so lange
# blockiert. Das ist die Verzögerung, die man als Ruckeln, träge Touch-
# Reaktion oder "schedule queue full" bemerkt.
#   max. Verzögerung < 100 ms  -> entspannt
#   100-500 ms                 -> gelegentlich spürbar, aber ok
#   > 500 ms (häufig)          -> überlastet
# Ergebnis: alle 60s eine Zeile im Log + /api/load (Web-UI /system).
# ---------------------------------------------------------------------------
_load_info = {}
LOAD_TICK_MS = 200


async def load_monitor_task():
    global _load_info
    window_start = time.ticks_ms()
    ticks = 0
    lag_sum = 0
    lag_max = 0
    slow = 0          # Ticks mit > 100 ms Verspätung
    very_slow = 0     # Ticks mit > 500 ms Verspätung
    mem_min = None
    last = time.ticks_ms()
    while True:
        await asyncio.sleep_ms(LOAD_TICK_MS)
        now = time.ticks_ms()
        lag = max(0, time.ticks_diff(now, last) - LOAD_TICK_MS)
        last = now
        ticks += 1
        lag_sum += lag
        if lag > lag_max:
            lag_max = lag
        if lag > 100:
            slow += 1
        if lag > 500:
            very_slow += 1
        if ticks % 25 == 0:  # ca. alle 5s Speicher mitnehmen
            free = gc.mem_free()
            mem_min = free if mem_min is None else min(mem_min, free)
        if time.ticks_diff(now, window_start) >= 60000:
            # Speicherbereinigung einmal pro Minute gezielt auslösen und
            # messen - bei ~20 MB Heap kann eine (sonst zufällig mitten in
            # einer Zeichen-/Messaktion ausgelöste) Bereinigung lange dauern.
            t0 = perf.ticks_ms()
            gc.collect()
            perf.add("Speicherbereinigung (gc)", t0)
            top = perf.take()
            avg = lag_sum // ticks if ticks else 0
            if very_slow > 5 or lag_max > 2000:
                verdict = "ueberlastet"
            elif slow > 15 or lag_max > 500:
                verdict = "gut ausgelastet"
            else:
                verdict = "entspannt"
            _load_info = {
                "window_s": 60, "lag_avg_ms": avg, "lag_max_ms": lag_max,
                "slow_ticks": slow, "very_slow_ticks": very_slow,
                "mem_free_min": mem_min, "mem_free": gc.mem_free(),
                "verdict": verdict, "ts": time.time(),
                "top": top,
                # Hintergrund-Abrufe (Diagnose: haengende Worker, Backoff je Widget)
                "fetch_pool": fetch_worker.stats(),
            }
            fp = _load_info["fetch_pool"]
            if fp.get("replaced_hung") or fp.get("busy") == fp.get("workers"):
                print("  Hintergrund-Abrufe: %d/%d belegt, %d haengende ersetzt, laufend: %s"
                      % (fp.get("busy", 0), fp.get("workers", 0), fp.get("replaced_hung", 0),
                         ", ".join(fp.get("in_flight", {}).keys()) or "-"))
            print("LAST 60s: %s | Verzoegerung avg %d ms, max %d ms | >100ms: %dx, >500ms: %dx | mem_free min %s"
                  % (verdict, avg, lag_max, slow, very_slow, mem_min))
            for t in top[:6]:
                print("  %-30s %4dx  gesamt %6d ms  max %5d ms" % (t["name"], t["n"], t["total_ms"], t["max_ms"]))
            window_start = now
            ticks = lag_sum = lag_max = slow = very_slow = 0
            mem_min = None


# ---------------------------------------------------------------------------
# Dashboard-Wechsel per Wischgeste und automatischer Wechsel
# ---------------------------------------------------------------------------
_pending_switch = None          # (profile_id, persist) - abgearbeitet in dashboard_switch_task()
_last_switch_ms = 0


def _shown_profile_id():
    """id des gerade angezeigten Profils (Tabs, Burger-Menü)."""
    if _runtime_profile_id:
        return _runtime_profile_id
    return config.load_readonly()["screens"].get("active_dashboard_id")


def _note_dashboard_switch():
    global _last_switch_ms
    _last_switch_ms = time.ticks_ms()


def _request_profile_step(step, persist=True):
    """Nächstes (+1) bzw. voriges (-1) Dashboard vormerken. Beim
    automatischen Wechsel (persist=False) nur Profile mit "rotate" != False."""
    global _pending_switch
    profiles = config.load_readonly()["screens"]["dashboards"]
    if not persist:
        profiles = [p for p in profiles if p.get("rotate", True)]
    ids = [p.get("id") for p in profiles]
    if len(ids) < 2 and persist:
        return
    if not ids:
        return
    current = _shown_profile_id()
    i = ids.index(current) if current in ids else -1
    target = ids[(i + step) % len(ids)]
    if target != current:
        _pending_switch = (target, persist)


async def dashboard_switch_task():
    """Führt vorgemerkte Wechsel aus (Wischgeste, automatischer Wechsel) -
    außerhalb des Touch-Ereignisses, damit der Neuaufbau keine gerade
    bearbeitete Kachel löscht."""
    global _pending_switch
    while True:
        if _pending_switch is not None and _HAS_DISPLAY:
            target, persist = _pending_switch
            _pending_switch = None
            try:
                _switch_dashboard_profile(target, persist=persist)
            except Exception as e:
                print("Dashboard-Wechsel fehlgeschlagen:", e)
        await asyncio.sleep_ms(50)


def _inactive_ms():
    """ms seit der letzten Berührung des Displays oder None (nicht ermittelbar)."""
    try:
        disp = lv.display_get_default() if hasattr(lv, "display_get_default") else lv.disp_get_default()
        return disp.get_inactive_time()
    except Exception:
        return None


async def dashboard_rotate_task():
    """Automatischer Wechsel (screens.auto_rotate_s, 0 = aus). Pausiert nach
    einer Berührung (auto_rotate_pause_s) und bei offenem Burger-Menü."""
    while True:
        await asyncio.sleep(1)
        try:
            sc = config.load_readonly().get("screens", {})
            interval_ms = int(sc.get("auto_rotate_s") or 0) * 1000
            if interval_ms <= 0 or not _HAS_DISPLAY:
                continue
            if burger_menu is not None and burger_menu._overlay is not None:
                continue
            idle = _inactive_ms()
            pause_ms = int(sc.get("auto_rotate_pause_s", 60) or 0) * 1000
            if idle is not None and idle < pause_ms:
                continue
            if time.ticks_diff(time.ticks_ms(), _last_switch_ms) >= interval_ms:
                _note_dashboard_switch()
                _request_profile_step(1, persist=False)
        except Exception as e:
            print("Fehler im automatischen Dashboard-Wechsel:", e)


async def reload_watcher_task():
    global _reload_requested
    while True:
        if _reload_requested:
            _reload_requested = False
            try:
                _do_reload()
            except Exception as e:
                print("Live-Reload-Task-Fehler (alter Zustand bleibt bestehen):", e)
        await asyncio.sleep_ms(500)


# ---------------------------------------------------------------------------
# Task: Beschleunigung/Erschütterung, schnell (~20 Hz)
#
# Bewusst getrennt vom restlichen Poll-Takt (poll_interval_s, oft 20s) -
# ein kurzes Klopfen/Erschütterung würde bei so seltenem Polling locker
# zwischen zwei Messungen durchrutschen. Der STA/LTA-Trigger selbst
# (sensors/quake_trigger.py) rechnet ohnehin mit echter Zeit, nicht mit
# Sample-Anzahl - das Intervall hier ist daher unkritisch für die Trigger-
# Mathematik, aber wichtig für die Reaktionsgeschwindigkeit.
# ---------------------------------------------------------------------------
_latest_accel_reading = None
ACCEL_POLL_HZ = 20
_accel_was_triggered = False  # für die steigende Flanke (Alarm-Ton), siehe accel_task()


_alarm_playing = False  # True, solange der Erdbeben-Alarmton laeuft (Mic-Lesen pausiert dann)


async def _play_alarm(widget_cfg):
    """Alarm-Ton bei einer erkannten Erschütterung (steigende Flanke, siehe
    accel_task() unten) - 1:1 nach dem Core2-Referenzprojekt
    (config_store.py "quake": alarm_tone1_hz/tone2_hz/alarm_beep_ms/...),
    nur über M5.Speaker.tone() (offizielle, in der M5Unified-/UIFlow2-Doku
    gut belegte API - u.a. Fire/PaperS3/StickS3 nutzen sie unverändert)
    statt eines Vibrationsmotors, den die Tab5 nicht hat.
    M5.Speaker.tone(frequenz_hz, dauer_ms) läuft im Hintergrund über I2S/
    DMA - der Aufruf selbst blockiert nicht lange, trotzdem zwischen den
    Tönen mit asyncio.sleep_ms() warten, damit die Sequenz nicht
    überlappt und der Rest der App (Touch, Web-UI) weiterläuft.

    WICHTIG - Mic/Speaker-Exklusivität (siehe M5Stack-Doku "Tab5 Mic"):
    Mikrofon und Lautsprecher können nicht gleichzeitig aktiv sein. Da
    sensors/microphone.py das Mikrofon ohnehin nur für die kurze Dauer
    einer einzelnen Messung aktiviert (nicht dauerhaft), reicht ein
    einmaliges M5.Mic.end() hier VOR dem ersten Ton als Sicherheitsnetz -
    danach übernimmt der nächste reguläre Mic-Lesezyklus das erneute
    M5.Mic.begin() ganz von selbst."""
    global _alarm_playing
    if not widget_cfg.get("alarm_beep", True):
        return
    _alarm_playing = True
    try:
        try:
            M5.Mic.end()
        except Exception:
            pass
        M5.Speaker.setVolumePercentage(widget_cfg.get("alarm_volume_percent", 80))
        beep_ms = widget_cfg.get("alarm_beep_ms", 150)
        gap_ms = widget_cfg.get("alarm_gap_ms", 100)
        tone1_hz = widget_cfg.get("alarm_tone1_hz", 1800)
        tone2_hz = widget_cfg.get("alarm_tone2_hz", 1200)
        for _ in range(widget_cfg.get("alarm_repeats", 3)):
            M5.Speaker.tone(tone1_hz, beep_ms)
            await asyncio.sleep_ms(beep_ms + gap_ms)
            M5.Speaker.tone(tone2_hz, beep_ms)
            await asyncio.sleep_ms(beep_ms + gap_ms)
    except Exception as e:
        print("Alarm-Ton fehlgeschlagen:", e)
    finally:
        _alarm_playing = False


# Beschleunigung für /api/data (api_data.py, Core2-Format)
_motion_api = {"ok": False, "x": None, "y": None, "z": None, "t_ms": None,
               "events": 0, "last_event_ms": None}


def _accel_xyz(reading):
    """x/y/z in g aus einem Beschleunigungs-Messwert."""
    for names in (("x", "y", "z"), ("ax", "ay", "az"), ("accel_x", "accel_y", "accel_z")):
        vals = [getattr(reading, n, None) for n in names]
        if None not in vals:
            return vals
    try:
        d = reading.as_dict()
    except Exception:
        d = {}
    for names in (("accel_x", "accel_y", "accel_z"), ("x", "y", "z"), ("ax", "ay", "az")):
        vals = [d.get(n) for n in names]
        if None not in vals:
            return vals
    return None


def _record_motion(reading):
    xyz = _accel_xyz(reading)
    if xyz is None:
        return
    x, y, z = xyz
    _motion_api.update({"ok": True, "x": x, "y": y, "z": z, "t_ms": time.ticks_ms()})
    win = sensor_hub.window_s()   # 30-s-Fenster für /api/data (motion.window)
    live_stats.stats("accel_dev_g", win).add(abs((x * x + y * y + z * z) ** 0.5 - 1.0))
    live_stats.stats("vib_ratio", win).add((reading.quake or {}).get("ratio", 0.0))


def _motion_for_api():
    r = _latest_accel_reading
    out = dict(_motion_api)
    q = dict(getattr(r, "quake", None) or {}) if r is not None else {}
    # sta/lta stehen nicht im Zustands-dict von quake_trigger.py, nur am Trigger
    trig = getattr(accel_source, "trigger", None)
    if trig is not None:
        q["sta"] = round(trig.sta, 5)
        q["lta"] = round(trig.lta, 5)
    out["quake"] = q
    out["alarm_active"] = bool(q.get("triggered")) or _alarm_playing
    out["trigger_ratio"] = accel_widget_cfg.get("trigger_ratio", 3.0)
    out["enabled"] = True
    return out


def _unix_time():
    """Unix-Zeit (s) oder None, solange die Uhr nicht gestellt ist."""
    if not ntp_clock.is_synced():
        return None
    t = int(time.time())
    try:
        if time.gmtime(0)[0] == 2000:   # MicroPython-Epoche 2000
            t += 946684800
    except Exception:
        pass
    return t


_hub_booting = True


def _system_for_api():
    try:
        ws = wifi_manager.status() or {}
    except Exception:
        ws = {}
    ap = net_config.sensor_ap_status()
    if SENSOR_AP_MODE == "lan" and ap.get("active"):
        # wie beim Core2 im AP-Modus: WLAN = Access Point der Sensoren
        wifi = {"mode": "ap", "ip": ap.get("ip"), "ssid": ap.get("ssid"),
                "fallback": False, "rssi": None}
    else:
        wifi = {"mode": ws.get("mode"), "ip": ws.get("ip"), "ssid": ws.get("ssid"),
                # Tab5-Setup-AP = Notfall-AP, weil das Heim-WLAN fehlt
                "fallback": ws.get("mode") == "ap", "rssi": ws.get("rssi")}
        if ap.get("active") and SENSOR_AP_MODE == "always":
            wifi["sensor_ap"] = ap
    lan = net_config.lan_status()
    if lan.get("enabled"):
        wifi["lan"] = {"state": lan.get("state"), "ip": lan.get("ip")}
    power = {"battery_pct": _last_battery_info.get("percent"),
             "battery_mv": _last_battery_info.get("voltage_mv")}
    # Gleicher Wert wie der Blitz am Display (vorher eigener isCharging()-
    # Aufruf: bool(-1) == True und ohne die Tab5-Invertierung).
    power["charging"] = bool(_last_battery_info.get("charging"))
    synced = ntp_clock.is_synced()
    return {"booting": _hub_booting,
            "uptime_s": time.ticks_diff(time.ticks_ms(), _boot_t0) // 1000,
            "wifi": wifi,
            "time": {"valid": synced, "source": "ntp" if synced else None},
            "power": power}


async def accel_task():
    global _latest_accel_reading, _accel_was_triggered
    period_ms = int(1000 / ACCEL_POLL_HZ)
    last_err_print = 0
    while True:
        # Frueher OHNE try/except: eine einzige Exception aus accel_source.read()
        # beendete diesen Task dauerhaft (Erschuetterungsalarm bis zum
        # Neustart tot, ohne jede Meldung).
        try:
            t0 = perf.ticks_ms()
            _latest_accel_reading = accel_source.read()
            perf.add("Beschleunigung lesen (20 Hz)", t0)
            if _latest_accel_reading.ok:
                is_triggered = _latest_accel_reading.quake.get("triggered", False)
                _record_motion(_latest_accel_reading)
                if is_triggered and not _accel_was_triggered:
                    # Steigende Flanke - Alarm als eigener Task, damit ein
                    # langsamer Ton diesen 20Hz-Loop nicht blockiert.
                    asyncio.create_task(_play_alarm(accel_widget_cfg))
                    _motion_api["events"] += 1
                    _motion_api["last_event_ms"] = time.ticks_ms()
                    sensor_hub.mark("quake_event")   # /api/data-Long-Poll aufwecken
                _accel_was_triggered = is_triggered
        except Exception as e:
            now = time.time()
            if now - last_err_print > 60:  # nicht 20x pro Sekunde loggen
                last_err_print = now
                print("Fehler in accel_task() (Zyklus übersprungen):", e)
        await asyncio.sleep_ms(period_ms)


# ---------------------------------------------------------------------------
# Task: Lärmpegel-Widget, eigener ~1s-Takt - unabhängig vom trägen
# poll_interval_s-Takt der übrigen Widgets (dashboard_refresh_task() unten).
# ---------------------------------------------------------------------------
async def noise_level_task():
    """Lärmpegel-Widget (siehe dashboard.py::_build_noise_level()) im
    kürzeren Takt aktualisieren - NUR solange so ein Widget auf dem
    aktiven Dashboard ist, sonst wird das Mikrofon hier gar nicht
    angefasst (die normale Messung alle 20s in local_sensor_log_task()
    bleibt davon unberührt)."""
    global _latest_mic_reading
    while True:
        interval_s = 5          # ohne Lärmpegel-Widget nur alle 5s nachsehen
        t0 = time.ticks_ms()
        screen = dashboard_screen
        if mic_source is not None and screen is not None:
            try:
                if screen is not None and screen.has_noise_level():
                    interval_s = screen.noise_level_interval()   # 1s
                    t0 = perf.ticks_ms()
                    reading = await mic_source.read_async()
                    if reading is not None:
                        _latest_mic_reading = reading
                        _record_noise(reading)
                        t0 = perf.ticks_ms()
                        screen.update_noise_level(reading)
                        perf.add("Laermpegel-Widget zeichnen", t0)
            except Exception as e:
                print("Fehler in noise_level_task():", e)
        # Messung + Berechnung abziehen, damit der Takt wirklich ~1s bleibt
        # (mindestens 200 ms Pause, damit andere Tasks drankommen).
        spent = time.ticks_diff(time.ticks_ms(), t0)
        await asyncio.sleep_ms(max(200, interval_s * 1000 - spent))


# ---------------------------------------------------------------------------
# Task (Betriebsart "online"): Computer-Status-Widget (CPU/GPU eines PCs im
# lokalen Netz), eigener 3s-Takt - der normale Online-Widget-Mechanismus
# (WidgetCatalogScreen.refresh(), siehe screens/widget_catalog.py) läuft nur
# alle poll_interval_s (20s), das lässt sich über FETCH_INTERVAL_S nicht auf
# 3s herunterdrehen. Gleiches Prinzip wie beim Lärmpegel (noise_level_task
# oben) - eigener, entkoppelter Takt für genau EIN zeitkritisches Widget.
# ---------------------------------------------------------------------------
async def pc_status_task():
    while True:
        if dashboard_screen is not None:
            try:
                perf.timed("PC-Status", dashboard_screen.update_pc_status)
            except Exception as e:
                print("Fehler in pc_status_task() (Zyklus übersprungen):", e)
        await asyncio.sleep(3)


# ---------------------------------------------------------------------------
# Task (Betriebsart "hmi"): Beschleunigungs-Widget-Anzeige, eigener ~1s-Takt
# (siehe screens/dashboard.py::update_acceleration()-Docstring für die
# Begründung) - unabhängig vom 20Hz-Sensor-Takt (accel_task() oben, für
# eine genaue STA/LTA-Berechnung) UND vom trägen poll_interval_s-Takt der
# übrigen Widgets (dashboard_refresh_task() unten).
# ---------------------------------------------------------------------------
async def accel_display_task():
    while True:
        if dashboard_screen is not None:
            try:
                perf.timed("Beschleunigung zeichnen", dashboard_screen.update_acceleration, _latest_accel_reading)
            except Exception as e:
                print("Fehler in accel_display_task() (Zyklus übersprungen):", e)
        await asyncio.sleep(1)


# ---------------------------------------------------------------------------
# Task: Ergebnisse der Hintergrund-Abfragen (Home Assistant) alle
# 2s im Hauptthread auf die Widgets anwenden - der eigentliche Netzwerkzugriff
# laeuft im Hintergrund-Thread (fetch_worker.submit_cached), dieser Task
# blockiert nie. Siehe screens/dashboard.py::poll_network_state().
# ---------------------------------------------------------------------------
async def network_state_task():
    while True:
        if dashboard_screen is not None:
            try:
                perf.timed("HA/Atom anwenden", dashboard_screen.poll_network_state)
            except Exception as e:
                print("Fehler in network_state_task() (Zyklus übersprungen):", e)
        await asyncio.sleep(2)


# ---------------------------------------------------------------------------
# Task: Dashboard-Refresh (lokale Sensoren/HA-Entitäten jeden Zyklus +
# Magic-Mirror-API-Widgets throttled nach FETCH_INTERVAL_S, siehe
# screens/dashboard.py::refresh()/screens/widget_catalog.py). Ein einziger
# Task genügt jetzt (früher zwei: environment- und magic-mirror-Refresh
# für die früheren getrennten Screens) - der poll_interval_s-Takt ist
# schnell genug, dass auch der 60s-Krypto-Refresh nicht spürbar nachhinkt,
# dank interner Throttling-Logik in WidgetCatalogScreen.refresh().
# ---------------------------------------------------------------------------
_latest_air_reading = None
_latest_mic_reading = None

# Mikrofon-Werte für /api/data (api_data.py, Core2-Format): letzter Wert,
# Spitzenwert seit Start/Reset und 30-s-Fenster (mit Leq)
_noise_api = {"ok": False, "msg": "Noch keine Messung", "db": None, "peak_db": None,
              "bands_db": None, "band_hz": None, "t_ms": None}


def _record_noise(reading):
    """Nach jeder Mikrofon-Messung aufrufen (Lärmpegel-Task und 20-s-Zyklus)."""
    if reading is None:
        return
    if not reading.ok:
        _noise_api["ok"] = False
        _noise_api["msg"] = reading.msg
        return
    db = reading.db
    peak = _noise_api.get("peak_db")
    _noise_api.update({
        "ok": True, "msg": None, "db": db,
        "peak_db": db if peak is None or (db is not None and db > peak) else peak,
        "bands_db": reading.bands_db, "band_hz": reading.band_hz,
        "t_ms": time.ticks_ms(),
    })
    live_stats.stats("noise_db", sensor_hub.window_s(), leq=True).add(db)


def reset_noise_peak():
    _noise_api["peak_db"] = None


def _push_sensor_display():
    """Nutzerwunsch (alles harmonisch im 20s-Takt): Sensor-Kacheln auf dem
    Dashboard (Klima, Luftqualität lokal/Extern 1/2, Akustik, Equalizer)
    SOFORT nach einer neuen Messung aktualisieren, statt bis zum nächsten,
    davon unabhängigen dashboard_refresh_task()-Zyklus zu warten (sonst
    konnte ein Wert bis zu 20s alt sein, bevor er sichtbar wurde).
    Nur Anzeige - liest selbst keinen Sensor (deshalb die None-Prüfung:
    _refresh_local_sensors() würde sonst ersatzweise selbst messen)."""
    screen = globals().get("dashboard_screen")
    if screen is None or _latest_air_reading is None or _latest_mic_reading is None:
        return
    try:
        screen._refresh_local_sensors(_latest_accel_reading, _latest_air_reading, _latest_mic_reading)
    except Exception as e:
        print("Sensor-Anzeige-Update fehlgeschlagen:", e)
# AUDIT-FIX (Diagnose für "Lokal zeigt im Sensor-Dashboard nie Daten an") -
# siehe local_sensor_log_task() unten: rate-begrenzter Zeitstempel, damit
# im Log sichtbar wird, WARUM der BME688 gerade nicht "ok" ist, statt nur
# stillschweigend nichts in die Historie zu schreiben.
_air_not_ok_logged_ms = None


def _persist_iaq_baseline():
    """Gelernte Gas-Baseline hoechstens stuendlich speichern (nur bei >1% Aenderung
    und gestellter Uhr) - so ueberlebt sie Neustarts/Stromausfaelle."""
    baseline = local_air.iaq_tracker.gas_baseline
    if not baseline or not ntp_clock.is_synced():
        return
    fresh = config.load()
    iaq = fresh.setdefault("iaq", {})
    old = iaq.get("saved_baseline") or 0
    if old and abs(old - baseline) < 0.01 * baseline:
        return
    iaq["saved_baseline"] = round(baseline, 1)
    iaq["saved_at"] = int(time.time())
    config.request_save(fresh)


async def local_sensor_log_task():
    """Liest BME688 (Luft) + Mikrofon EINMAL pro Zyklus, UNABHÄNGIG davon,
    welches Dashboard gerade sichtbar ist - vorher passierte das nur
    innerhalb von DashboardScreen.refresh(), das komplett aussetzt,
    sobald dashboard_screen beim Bildschirmwechsel auf None gesetzt wird
    (siehe main() unten). Ergebnis: der Verlaufspuffer (history) fror
    ein, sobald man länger auf dem Sensor-Dashboard blieb - "nur einmal
    aktualisiert, danach keine neuen Werte". Genau das gleiche Prinzip
    wie bei den externen Quellen (external_sensor_log_task()).
    wie schon bei accel_task() für die Beschleunigung.

    dashboard_refresh_task() unten nutzt die hier zwischengespeicherten
    _latest_air_reading/_latest_mic_reading beim Anzeige-Update, statt
    selbst nochmal zu lesen - sonst würde der BME688 doppelt so oft
    gelesen wie beabsichtigt (siehe frühere "nicht zu oft heizen"-Beratung)."""
    global _latest_air_reading, _latest_mic_reading, _air_not_ok_logged_ms
    poll_interval_s = room_sensor_cfg["poll_interval_s"]
    iaq_saved_ms = None
    startup_retries = 0
    while True:
        try:
            t0 = perf.ticks_ms()
            _latest_air_reading = air_sensor_manager.read() if air_sensor_manager is not None else None
            perf.add("BME688 lesen", t0)
            if mic_source is not None:
                t0 = perf.ticks_ms()
                # Misst der Lärmpegel-Takt ohnehin jede Sekunde, dessen
                # Messung wiederverwenden statt erneut aufzunehmen
                _latest_mic_reading = await mic_source.read_async(max_age_ms=3000)
            else:
                _latest_mic_reading = None
            _record_noise(_latest_mic_reading)
            t0 = perf.ticks_ms()
            _push_sensor_display()
            perf.add("Sensor-Kacheln zeichnen", t0)

            # Nur schreiben, wenn der BME688 gültige Werte hat - sonst entstünden
            # Verlaufszeilen ohne Temperatur/Feuchte/IAQ (Diagramme blieben leer).
            air_ok = _latest_air_reading is not None and _latest_air_reading.ok
            if not air_ok:
                # Diagnose (siehe _air_not_ok_logged_ms oben) - max. alle 60s,
                # damit im Log sichtbar wird, WARUM gerade nichts in die
                # Lokal-Historie geschrieben wird, statt nur stiller Leere.
                now_ms_diag = time.ticks_ms()
                if (_air_not_ok_logged_ms is None
                        or time.ticks_diff(now_ms_diag, _air_not_ok_logged_ms) >= 60000):
                    _air_not_ok_logged_ms = now_ms_diag
                    label = "BME688 (lokal) nicht ok"
                    print("local_sensor_log_task: %s, Lokal-Historie bleibt leer (msg=%r, reading=%r)"
                          % (label, getattr(_latest_air_reading, "msg", None), _latest_air_reading))

            combined = {}
            if air_ok:
                combined.update(_latest_air_reading.as_dict())
            if _latest_accel_reading is not None and _latest_accel_reading.ok:
                combined.update(_latest_accel_reading.as_dict())
            if _latest_mic_reading is not None and _latest_mic_reading.ok:
                combined.update(_latest_mic_reading.as_dict())

            if air_ok:
                history.add(combined)
                now_ms = time.ticks_ms()
                if iaq_saved_ms is None or time.ticks_diff(now_ms, iaq_saved_ms) >= 3600 * 1000:
                    iaq_saved_ms = now_ms
                    _persist_iaq_baseline()
        except Exception as e:
            print("Fehler in local_sensor_log_task() (Zyklus übersprungen):", e)
            # Diagnose: vollständiger Traceback (Datei + Zeile), damit klar
            # ist, WO genau der Fehler entsteht (z.B. in sensors/air_quality.py).
            sys.print_exception(e)
        # Ist der erste Messwert nach dem Boot noch nicht da (Sensor braucht einen Moment),
        # in den ersten Versuchen nach 3 s erneut lesen statt erst nach LOCAL_INTERVAL_S.
        wait_s = LOCAL_INTERVAL_S
        if startup_retries < 8 and (_latest_air_reading is None or not _latest_air_reading.ok):
            startup_retries += 1
            wait_s = 3
        await asyncio.sleep(wait_s)


_EXTERNAL_SOURCE_IDS = ["ext_climate_%d" % i for i in range(len(external_sources_cfg))]


def _fetch_external_climate(screen, parts):
    # screen wird hier nicht gebraucht (kein LVGL-Widget-Objekt dahinter) -
    # nur um dieselbe fetcher_fn(screen, parts)-Signatur wie
    # widget_catalog.py::_BACKGROUND_FETCHERS einzuhalten (siehe
    # fetch_worker.py::submit()-Docstring). "parts" ist hier direkt der
    # jeweilige external_sources-Config-Eintrag (hat schon "base_url").
    return widget_sources.fetch_climate_ext(parts)


# ---------------------------------------------------------------------------
# /api/data (Core2-SensorHub-Format) für die normalen externen Quellen
# Extern 1/2 (Adresse unter /sensors): je Quelle der letzte Abruf mit den
# Feldern, die api_data.py für "sensors" braucht (Format wie sensor_hub).
# ---------------------------------------------------------------------------
_ext_api = [None] * MAX_EXTERNAL
_ext_api_fresh = [False]
EXT_OFFLINE_AFTER_S = 90   # externe Quellen werden alle 20 s abgefragt


def _update_ext_api_state(idx, data):
    if idx >= len(_ext_api):
        return
    now = time.ticks_ms()
    prev = _ext_api[idx] or {}
    src = external_sources_cfg[idx] if idx < len(external_sources_cfg) else {}
    st = {"slot": idx + 1, "name": src.get("name") or "Extern %d" % (idx + 1),
          "host": (src.get("base_url") or "").split("//")[-1].rstrip("/") or None,
          "errors": prev.get("errors", 0), "last_ok_ms": prev.get("last_ok_ms"),
          "readings": prev.get("readings", 0), "reading_ms": prev.get("reading_ms"),
          "reading_key": prev.get("reading_key")}
    data = data or {}
    if data.get("temp_c") is not None or data.get("ok"):
        key = data.get("gas_seq")
        if key is None:
            key = (data.get("temp_c"), data.get("humidity"), data.get("pressure_hpa"), data.get("gas_ohm"))
        if key != st["reading_key"]:
            st["readings"] += 1
            st["reading_ms"] = now
            st["reading_key"] = key
            _ext_api_fresh[0] = True
        st["last_ok_ms"] = now
        st["errors"] = 0
        st.update({"device_name": data.get("device_name"), "temperature": data.get("temp_c"),
                   "humidity": data.get("humidity"), "pressure": data.get("pressure_hpa"),
                   "gas": data.get("gas_ohm"), "gas_seq": data.get("gas_seq"),
                   "mem_free": data.get("mem_free"),
                   "iaq": {"ok": data.get("iaq_ok", True), "score": data.get("iaq_score"),
                           "confidence": data.get("iaq_confidence"), "mode": data.get("iaq_mode")},
                   "bme_ok": bool(data.get("ok")),
                   "msg": data.get("sensor_error") or data.get("msg")})
    else:
        st["errors"] += 1
        for k in ("device_name", "temperature", "humidity", "pressure", "gas", "gas_seq",
                  "mem_free", "iaq", "bme_ok"):
            st[k] = prev.get(k)
        st["msg"] = data.get("msg") or "Keine Antwort"
    _ext_api[idx] = st


def _refresh_external_sources():
    """Extern 1-5 aus der aktuellen Konfiguration übernehmen - OHNE Neustart.
    Die Einträge in external_sources_cfg werden in place aktualisiert, damit
    alle, die die Liste halten (Dashboard, Diagramme, Web-UI), den neuen
    Stand sehen. Neue Adresse = anderes Gerät: Verlauf und Status dieser
    Quelle werden geleert. -> True, wenn sich etwas geändert hat."""
    srcs = (config.load_readonly().get("room_sensor", {}) or {}).get("external_sources") or []
    changed = False
    for idx, cur in enumerate(external_sources_cfg):
        new = srcs[idx] if idx < len(srcs) else {}
        name = new.get("name") or "Extern %d" % (idx + 1)
        url = (new.get("base_url") or "").strip()
        enabled = bool(new.get("enabled"))
        old_url = (cur.get("base_url") or "").strip()
        if (cur.get("name"), old_url, bool(cur.get("enabled"))) == (name, url, enabled):
            continue
        if old_url != url:
            external_histories[idx] = TieredHistory(keys=HISTORY_KEYS[:4] + ("pressure_bar",))
            _ext_api[idx] = None
        cur["name"] = name
        cur["base_url"] = url
        cur["enabled"] = enabled
        changed = True
        print("Externe Quelle %d übernommen: %s %s (%s)" % (idx + 1, name, url or "-", "an" if enabled else "aus"))
    return changed


def _api_sensors():
    """Extern 1/2 für /api/data - online/ok/msg wie beim Core2-SensorHub."""
    now = time.ticks_ms()
    out = []
    for idx in range(max(2, len(external_sources_cfg))):
        st = dict(_ext_api[idx] or {})
        src = external_sources_cfg[idx] if idx < len(external_sources_cfg) else {}
        st.setdefault("slot", idx + 1)
        st.setdefault("name", src.get("name") or "Extern %d" % (idx + 1))
        if not (src.get("enabled") and src.get("base_url")):
            st.update({"online": False, "ok": False, "msg": "Nicht konfiguriert (/sensors)"})
            out.append(st)
            continue
        last = st.get("last_ok_ms")
        age = None if last is None else time.ticks_diff(now, last) / 1000.0
        st["online"] = age is not None and age <= EXT_OFFLINE_AFTER_S
        st["ok"] = bool(st["online"] and st.get("bme_ok") and st.get("temperature") is not None)
        if age is None:
            st["msg"] = st.get("msg") or "Noch keine Daten"
        elif not st["online"]:
            st["msg"] = "Offline (no answer for %ds)" % int(age)
        elif st["ok"]:
            st["msg"] = "OK" if not st.get("errors") else "Retrying (%d missed)" % st["errors"]
        out.append(st)
    return out


async def external_sensor_log_task():
    """Fragt bis zu 2 externe Core2-MiniDash-BME688-Sensoren (Phase A)
    im Hintergrund-Thread ab (fetch_worker.py, wie die
    übrigen Netzwerk-Widgets - blockiert den Hauptthread NICHT) und füllt
    für jede konfigurierte+aktivierte Quelle ihren eigenen In-RAM-
    Ringpuffer (external_histories), unabhängig davon, welcher Screen
    gerade sichtbar ist - analog zu local_sensor_log_task() oben, nur
    eben nicht-blockierend, da hier (anders als beim lokalen I2C-Sensor)
    ein Netzwerk-Request dahinter steckt."""
    poll_interval_s = room_sensor_cfg["poll_interval_s"]

    def _collect_external():
        # 1. Ergebnisse vom letzten Zyklus abholen und in den
        # jeweiligen Ringpuffer schreiben. Nur "ok"-Ergebnisse mit
        # echten Werten aufnehmen, sonst würde eine kurze Störung der
        # externen Quelle sofort eine Lücke/einen None-Ausreißer im
        # Verlauf hinterlassen statt einfach diesen einen Messpunkt
        # auszulassen (_bucketed_series() füllt Lücken ohnehin schon
        # sauber fort).
        ext_results = fetch_worker.collect_results(widget_ids=_EXTERNAL_SOURCE_IDS)
        for widget_id, data in ext_results.items():
            idx = _EXTERNAL_SOURCE_IDS.index(widget_id)
            _update_ext_api_state(idx, data)
            # Ein reines Druck-Messgeraet hat keinen BME ("ok" fehlt dort)
            if data and (data.get("ok") or data.get("pressure_bar") is not None):
                values = {k: data.get(k) for k in ("temp_c", "humidity", "pressure_hpa", "iaq_score", "pressure_bar")
                          if data.get(k) is not None}
                if values:
                    external_histories[idx].add(values)

        if ext_results:
            _push_sensor_display()  # Extern-1/2-Kacheln sofort aktualisieren
            if _ext_api_fresh[0]:
                _ext_api_fresh[0] = False
                sensor_hub.mark("sensors")   # /api/data: neue Messrunde (seq, Long-Poll)

    while True:
        try:
            # Geänderte Quellen aus /sensors übernehmen (ohne Neustart); neue
            # Namen erscheinen nach einem Neuaufbau auch in den Kachel-Titeln.
            if _refresh_external_sources():
                _request_reload()
        except Exception as e:
            print("Externe Quellen konnten nicht übernommen werden:", e)
        try:
            # 2. Neue Abrufe anstoßen (nicht abwarten!) - nur für
            # Quellen, die sowohl konfiguriert (base_url gesetzt) als
            # auch aktiviert sind.
            # AUDIT-FIX (gleicher zentraler Backoff wie bei ALLEN
            # widget_catalog.py::_BACKGROUND_FETCHERS-Kinds, siehe dortigen
            # _SHORT_BACKOFF_KWARGS-Kommentar) - ohne diesen Override würde
            # ein einzelner fehlgeschlagener Versuch kurz nach dem Booten
            # (WLAN noch nicht verbunden) auch diesen externen Sensor bis
            # zu 30 Minuten (fetch_worker.py-Default) auf "nicht erreichbar"
            # stehen lassen, obwohl er kurz danach wieder erreichbar wäre -
            # exakt dasselbe Muster, nur eben nicht über _BACKGROUND_
            # FETCHERS, sondern diesen eigenen Task.
            for idx, src_cfg in enumerate(external_sources_cfg):
                if src_cfg.get("enabled") and src_cfg.get("base_url"):
                    fetch_worker.submit(_EXTERNAL_SOURCE_IDS[idx], _fetch_external_climate, None, src_cfg,
                                        backoff_base_s=3, backoff_max_s=20)
        except Exception as e:
            print("Fehler in external_sensor_log_task() (Zyklus übersprungen):", e)
        # Nutzerwunsch (harmonischer 20s-Takt): Ergebnisse nicht erst beim
        # NÄCHSTEN Zyklus (bis zu 20s später) abholen, sondern jede Sekunde
        # nachsehen - ein neuer Messwert landet so ca. 1-2s nach der
        # Abfrage im Verlauf und auf den Kacheln.
        for _ in range(int(poll_interval_s)):
            await asyncio.sleep(1)
            try:
                _collect_external()
            except Exception as e:
                print("Fehler beim Abholen externer Messwerte:", e)


async def config_save_debounce_task():
    """Schreibt eine per config.request_save() vorgemerkte Änderung
    spätestens config.DEBOUNCE_S Sekunden nach der letzten Änderung auf
    den Flash (Optimierungs-Backlog Punkt 3, siehe 
    config.py::flush_pending() für das Warum). 1s-Takt reicht locker (die
    eigentliche Wartezeit ist ohnehin config.DEBOUNCE_S=2s, ein 1s-Raster
    verzögert das Schreiben dadurch um höchstens ~1s zusätzlich)."""
    while True:
        try:
            config.flush_pending()
        except Exception as e:
            print("Fehler in config_save_debounce_task() (Zyklus übersprungen):", e)
        await asyncio.sleep(1)


EARLY_REFRESH_S = 4


async def dashboard_refresh_task():
    poll_interval_s = room_sensor_cfg["poll_interval_s"]
    _first_cycle_logged = False
    while True:
        if dashboard_screen is not None:
            try:
                t0 = perf.ticks_ms()
                dashboard_screen.refresh(accel_reading=_latest_accel_reading,
                                          air_reading=_latest_air_reading,
                                          mic_reading=_latest_mic_reading)
                perf.add("Dashboard-Refresh (Widgets)", t0)
                if not _first_cycle_logged:
                    # Nur beim ALLERERSTEN Zyklus geloggt (siehe
                    # widget_catalog.py::refresh()-Docstring "Boot-Burst" -
                    # hier werden alle fälligen Netzwerk-Abrufe auf einmal
                    # ANGESTOSSEN, die Ergebnisse selbst kommen aber erst
                    # asynchron über die nächsten paar Zyklen zurück, siehe
                    # Update-Zyklus) - für die
                    # Boot-Zeitmessung trotzdem der relevante Meilenstein:
                    # ab hier "arbeitet" das Dashboard sichtbar.
                    _boot_log("erster dashboard_refresh_task()-Zyklus fertig (Boot-Burst angestoßen)")
                    _first_cycle_logged = True
            except Exception as e:
                # KRITISCH: asyncio.create_task() ist "fire-and-forget" - eine
                # unbehandelte Exception hier würde diesen Task für IMMER
                # beenden (beobachtet: "Task exception wasn't retrieved"),
                # d.h. ab dann friert JEDE Anzeige auf dem Dashboard für den
                # Rest der Laufzeit ein, ohne dass irgendwas mehr passiert -
                # nur der nächste Neustart hilft. Ein einzelner fehlerhafter
                # Refresh-Zyklus soll das nicht für immer kaputt machen.
                print("Fehler in dashboard_refresh_task() (Zyklus übersprungen):", e)
        # In den ersten 90s nach dem Boot ALLE 4s statt alle 20s: Beim Start sind alle
        # Widgets auf einmal faellig, aber nur wenige Abrufe laufen gleichzeitig - mit
        # dem 20s-Takt fuellte sich das Dashboard ueber mehrere Minuten.
        uptime_s = time.ticks_diff(time.ticks_ms(), _boot_t0) / 1000
        await asyncio.sleep(EARLY_REFRESH_S if uptime_s < 90 else poll_interval_s)


# ---------------------------------------------------------------------------
# Task: Statusleiste (WLAN/Akku) - unabhängig vom Sensor-Takt aktuell halten
#
# TODO: echten Akkustand lesen, sobald bekannt ist, wie UIFlow2 den
# NP-F550-Wechselakku-Füllstand exponiert (vermutlich über eine PMIC-
# I2C-Registerabfrage im BSP-Paket) - aktuell nur ein Platzhalter.
# ---------------------------------------------------------------------------
async def status_bar_task(wifi_mode):
    while dashboard_screen is None:
        await asyncio.sleep(1)
    while True:
        # dashboard_screen.status_bar bei JEDEM Durchlauf frisch lesen,
        # NICHT einmalig vor der Schleife zwischenspeichern - nach einem
        # Live-Reload (siehe _do_reload()) ist "dashboard_screen" ein
        # KOMPLETT NEUES Objekt mit einer neuen StatusBar; eine einmalig
        # gespeicherte alte Referenz würde nach dem Neuaufbau auf ein
        # bereits gelöschtes LVGL-Objekt zeigen (LvReferenceError, genau
        # das ist beim ersten Test nach einem Reload so passiert).
        try:
            t0 = perf.ticks_ms()
            await _status_bar_update()
            perf.add("Statusleiste", t0)
        except Exception as e:
            # Frueher OHNE try/except um den ganzen Block: z.B. ein
            # LvReferenceError waehrend eines Live-Reloads beendete den Task
            # dauerhaft - Statusleiste (WLAN/Akku) fror bis zum Neustart ein.
            print("Fehler in status_bar_task() (Zyklus übersprungen):", e)
        await asyncio.sleep(5)


async def _status_bar_update():
    _show_hub_alarms()
    if dashboard_screen is not None:
        status_bar = dashboard_screen.status_bar
        status_bar.set_wifi_connected(wifi_manager.sta_connected() or net_config.lan_connected())
        # M5.Power.getBatteryLevel() - per diagnose_battery.py bestätigt
        # echte, sich leicht bewegende Werte (anders als der bekannte
        # M5.Imu/M5.Mic-"meldet Erfolg, liefert aber nichts"-Bug auf
        # dieser Firmware). Trotzdem defensiv mit Fallback, falls sich
        # das auf einem anderen Gerät/einer anderen Firmware anders
        # verhält.
        try:
            battery_level = M5.Power.getBatteryLevel()
        except Exception as e:
            print("M5.Power.getBatteryLevel() fehlgeschlagen:", e)
            battery_level = 100
        # getBatteryVoltage() (Millivolt) - separat per diagnose_
        # battery_voltage.py bestätigt: mehrfach hintereinander leicht
        # schwankende Werte (~8377-8378 bei 100%, passend zu einem
        # 2S-Akkupack - 2x ~4.2V Vollladeschluss), kein verdächtiger
        # Fixwert wie beim IMU/Mic-Bug. Trotzdem defensiv, falls sich
        # das auf einem anderen Gerät anders verhält.
        try:
            battery_voltage_mv = M5.Power.getBatteryVoltage()
        except Exception as e:
            print("M5.Power.getBatteryVoltage() fehlgeschlagen:", e)
            battery_voltage_mv = None
        # Ladesymbol - Erkennung siehe _read_charging() (isCharging() ist
        # auf dem Tab5 invertiert, bevorzugt wird die VBUS-Spannung).
        charging = _read_charging()
        status_bar.set_battery(battery_level, charging=charging, voltage_mv=battery_voltage_mv)
        # Für die Web-UI (/system, siehe web_server.py::get_battery_info)
        # - global statt eines Rückgabewerts, da dieser Task in einer
        # eigenen Endlosschleife läuft und niemand auf sein Ergebnis wartet.
        global _last_battery_info
        _last_battery_info = {"percent": battery_level, "voltage_mv": battery_voltage_mv, "charging": charging}


# ---------------------------------------------------------------------------
# Web-UI wiring (siehe README.md, Abschnitt "Web-UI wiring")
# ---------------------------------------------------------------------------
def _get_full_state():
    """Zustand fuer die Web-UI (/api/status, alle 4-5s pro offener Seite).
    Liefert AUSSCHLIESSLICH die zuletzt von den Hintergrund-Tasks gemessenen
    Werte. Frueher wurde hier bei JEDEM Aufruf frisch gemessen: BME688
    (Messzyklus mit Heizung, verfaelschte zudem die IAQ-Baseline, die pro
    Aufruf statt pro Poll-Intervall zaehlt) und Mikrofon (bis 0,5s Aufnahme)."""
    primary = _latest_air_reading
    if primary is None:
        primary = SensorReading(source="local", ok=False, msg="noch keine Messung")
    result = {"air": {"local": primary.to_json()}}
    if accel_source is not None:     # Betriebsart "hmi"
        result["accel"] = (_latest_accel_reading or accel_source.read()).to_json()
    result["mic"] = (_latest_mic_reading or MicReading(ok=False, msg="noch keine Messung")).to_json()
    return result


web_server.get_state = _get_full_state
web_server.get_ha_states = ha.get_states if ha is not None else None


def _atom_get_status(board_index):
    """Fuer web_server.py::/api/atom-status/<board_index>."""
    if 0 <= board_index < len(atom_clients):
        return atom_clients[board_index].get_status()
    return {"ok": False, "msg": "Unbekanntes Atom-Board (Index %d)" % board_index}


def _atom_toggle(board_index, relay_id):
    """Fuer web_server.py::/api/atom-toggle/<board_index>/<relay_id>."""
    if 0 <= board_index < len(atom_clients):
        return atom_clients[board_index].toggle(relay_id)
    return {"ok": False, "msg": "Unbekanntes Atom-Board (Index %d)" % board_index}


web_server.atom_get_status = _atom_get_status
web_server.atom_toggle = _atom_toggle
# Zuordnung eines eingehenden /api/sync zum Board ueber die Quell-IP
web_server.get_atom_boards_cfg = lambda: config.load().get("atom_boards", [])
# Sicherer Default, bis _build_dashboard_screen() weiter unten das echte
# dashboard_screen.get_snapshot() verdrahtet (z.B. falls die erste
# Web-Anfrage zufällig zwischen Boot und erstem Dashboard-Aufbau kommt).
web_server.get_widget_snapshot = lambda: {}


def _get_external_sensors_state():
    """Für /api/external-sensors-status (Phase B, siehe web_server.py) -
    liefert den letzten Wert aus jedem externen In-RAM-Ringpuffer
    (external_histories, Phase A), OHNE selbst live nachzufragen - der
    Hintergrund-Task (external_sensor_log_task() oben) hält diese Werte
    schon aktuell."""
    out = []
    for src_cfg, hist in zip(external_sources_cfg, external_histories):
        if not src_cfg.get("base_url"):
            continue
        latest = hist.latest()
        name = src_cfg.get("name") or "Extern"
        if latest is None:
            # Grund anzeigen statt nur "keine Daten": nicht aktiviert bzw. die
            # Fehlermeldung des letzten Abrufs (z.B. "nicht erreichbar: ...")
            msg = "Noch keine Daten"
            idx = external_sources_cfg.index(src_cfg)
            if not src_cfg.get("enabled"):
                msg = "Nicht aktiviert (Haken setzen, speichern, neu starten)"
            elif idx < len(_ext_api) and _ext_api[idx] and _ext_api[idx].get("msg"):
                msg = _ext_api[idx]["msg"]
            out.append({"name": name, "ok": False, "msg": msg})
            continue
        values = latest[1]
        entry = {"name": name, "ok": True}
        entry["temp_c"] = values.get("temp_c")
        entry["humidity"] = values.get("humidity")
        entry["pressure_hpa"] = values.get("pressure_hpa")
        entry["iaq_score"] = values.get("iaq_score")
        out.append(entry)
    return out


web_server.get_external_sensors_state = _get_external_sensors_state


# ---------------------------------------------------------------------------
# /api/all (Nutzerwunsch: EIN Aufruf mit allen gesammelten Informationen,
# z.B. damit eine KI den Zustand einschätzen kann). Liest ausschließlich
# bereits vorhandene Werte aus dem Speicher - KEIN Netzwerkzugriff, KEINE
# neue Sensormessung, blockiert also nicht. Enthält zusätzlich zu den
# aktuellen Werten eine Verlaufs-Zusammenfassung (1h/6h: min/max/Mittel/
# Veränderung) und eine "meta"-Sektion mit Einheiten und Bedeutung der
# Werte, damit ein Leser (Mensch oder KI) sie ohne Vorwissen einordnen kann.
# ---------------------------------------------------------------------------
_SUMMARY_KEYS = ("temp_c", "humidity", "pressure_hpa", "iaq_score", "sound_db")


def _local_time_str(ts):
    try:
        t = ntp_clock.from_epoch(ts)
        return "%04d-%02d-%02d %02d:%02d:%02d" % (t[0], t[1], t[2], t[3], t[4], t[5])
    except Exception:
        return None


def _round(v, nd=1):
    try:
        return round(float(v), nd)
    except Exception:
        return None


def _summarize_rows(rows, seconds, keys):
    """min/max/Mittel/aktuell/Veränderung je Messgröße über die letzten
    `seconds` Sekunden. Veränderung = aktueller Wert minus ältester Wert im
    Zeitfenster (positiv = gestiegen)."""
    if not rows:
        return None
    cutoff = time.time() - seconds
    window = []
    for row in reversed(rows):
        if row[0] < cutoff:
            break
        window.append(row)
    if not window:
        return None
    window.reverse()
    out = {"points": len(window), "from": _local_time_str(window[0][0]),
           "to": _local_time_str(window[-1][0])}
    for key in keys:
        vals = [r[1].get(key) for r in window if r[1].get(key) is not None]
        if not vals:
            continue
        out[key] = {
            "min": _round(min(vals)), "max": _round(max(vals)),
            "avg": _round(sum(vals) / len(vals)), "latest": _round(vals[-1]),
            "change": _round(vals[-1] - vals[0]),
        }
    return out


def _local_rows_merged():
    """Lokaler Verlauf (fein + grob, siehe TieredHistory) - max. 6 h."""
    return history._buf


def _get_api_all():
    now = time.time()
    state = _get_full_state()

    local_rows = _local_rows_merged()
    history_summary = {
        "local": {
            "last_1h": _summarize_rows(local_rows, 3600, _SUMMARY_KEYS),
            "last_6h": _summarize_rows(local_rows, 21600, _SUMMARY_KEYS),
        },
    }
    for idx, (src_cfg, hist) in enumerate(zip(external_sources_cfg, external_histories)):
        if not src_cfg.get("base_url"):
            continue
        history_summary["ext%d" % (idx + 1)] = {
            "name": src_cfg.get("name") or ("Extern %d" % (idx + 1)),
            "last_1h": _summarize_rows(hist._buf, 3600, _SUMMARY_KEYS[:4]),
            "last_6h": _summarize_rows(hist._buf, 21600, _SUMMARY_KEYS[:4]),
        }

    # Atom-Relais: nur der zuletzt im Hintergrund gelesene Zustand (kein Abruf)
    relays = []
    for idx, board_cfg in enumerate(config.load_readonly().get("atom_boards", [])):
        status, _seq = fetch_worker.bg_get("atom_status:%d" % idx)
        relays.append({
            "name": board_cfg.get("name") or ("Atom-Switch-%d" % (idx + 1)),
            "enabled": bool(board_cfg.get("enabled")),
            "status": status,
        })

    try:
        wifi = wifi_manager.status()
    except Exception as e:
        wifi = {"error": str(e)}

    snapshot_fn = web_server.get_widget_snapshot
    try:
        widgets = snapshot_fn() if snapshot_fn else {}
    except Exception as e:
        widgets = {"error": str(e)}

    active_profile = _get_active_dashboard_profile(config.load_readonly())

    return {
        "timestamp": int(now),
        "local_time": _local_time_str(now),
        "device": "M5Stack Tab5 - %s" % edition.TITLE,
        "sensors": {
            "local": state,                               # interner BME688, Mikrofon (hmi: Beschleunigung)
            "external": _get_external_sensors_state(),    # online: Extern 1/2 (letzter Wert)
            "hub": cm4_hub.status_for_api() if cm4_hub is not None else None,   # hmi: CM4 SensorHub
        },
        "history_summary": history_summary,
        "widgets": widgets,                               # zuletzt geladene Daten der Online-Widgets
        "relays": relays,                                 # Atom-Relais-Boards
        "system": {
            "active_dashboard": active_profile.get("name"),
            "mem_free": gc.mem_free(),
            "battery": _last_battery_info,
            "load": _load_info,
            "wifi": wifi,
            "uptime_s": time.ticks_diff(time.ticks_ms(), _boot_t0) // 1000,
        },
        "meta": {
            "units": {
                "temp_c": "Grad Celsius", "humidity": "% relative Luftfeuchte",
                "pressure_hpa": "Hektopascal", "gas_ohm": "Ohm (Gaswiderstand BME688)",
                "iaq_score": "Luftqualitäts-Score 0-100",
                "sound_db": "geschätzter Schallpegel in dB (nicht kalibriert)",
                "accel magnitude": "g",
            },
            "iaq_score": ("Eigener Score aus Gaswiderstand und Feuchte (sensors/iaq_tracker.py), "
                          "HÖHER = BESSERE Luft: >=80 ausgezeichnet, 60-79 gut, 40-59 mäßig, "
                          "20-39 schlecht, <20 sehr schlecht. iaq_confidence (%) zeigt, wie weit "
                          "die Baseline-Kalibrierung ist; bei niedrigem Wert weniger belastbar."),
            "sound_db": ("Grobe Schätzung dBFS + Kalibrier-Offset (Standard 100, /sensors -> Sensor-Hub) aus dem eingebauten Mikrofon: ruhiger Raum "
                         "ca. 30-45, Gespräch 55-65, laut ab 70. Kein geeichtes Messgerät."),
            "history_summary": ("Je Messgröße min/max/avg/latest über das Zeitfenster, "
                                "change = aktueller minus ältester Wert (positiv = gestiegen). "
                                "Nur RAM, max. 6 h: jeder Messwert der letzten Stunde (10-s-Takt), ältere Werte als 3-Minuten-Mittel."),
            "external": ("Extern 1/2 sind weitere BME688-Sensoren (NanoC6) in anderen Räumen - "
                         "Rohdaten im Core2-Format unter /api/data (Betriebsart online)."),
            "hub": ("CM4Stack SensorHub: BME688-Slots, Differenzdruck, Lärm, Erschütterung, "
                    "Kälteanlage und Energie (letzte Abfrage, siehe /sensors; Betriebsart hmi)."),
            "widgets": "Rohdaten der Dashboard-Widgets (Wetter, KI-Widgets; online auch News, Warnungen/NINA, "
                       "Kalender, ...), Stand des letzten Abrufs.",
        },
    }


web_server.get_api_all = _get_api_all
def _iaq_reset():
    """Kalibrierung neu starten UND die gespeicherte Baseline verwerfen (sonst
    wuerde sie beim naechsten Neustart wieder geladen)."""
    local_air.iaq_tracker.reset()
    fresh = config.load()
    fresh.setdefault("iaq", {})["saved_baseline"] = 0
    fresh["iaq"]["saved_at"] = 0
    config.request_save(fresh)


web_server.iaq_reset = _iaq_reset


def _set_sensor_offsets(offsets):
    """Aktualisiert die Korrekturfaktoren SOFORT, ohne Neustart nötig -
    local_air.offsets ist ein mutables Dict (siehe sensors/air_quality.py::
    LocalBME688Source.__init__-Docstring), read() liest es bei jedem Aufruf
    frisch. Zusätzlich in config.json speichern, damit es einen Neustart
    übersteht."""
    local_air.offsets.update(offsets)
    fresh_cfg = config.load()
    fresh_cfg.setdefault("room_sensor", {}).setdefault("offsets", {}).update(offsets)
    config.save(fresh_cfg)


web_server.set_sensor_offsets = _set_sensor_offsets
web_server.wifi_mgr = wifi_manager
web_server.cfg_load = config.load
web_server.cfg_load_ro = config.load_readonly


web_server.cfg_save = config.save
web_server.cfg_flush_pending = config.flush_pending
web_server.get_mem_free = gc.mem_free
web_server.get_load_info = lambda: _load_info
web_server.get_orientation = lambda: ORIENTATION   # laufende Ausrichtung (Editor, Startseite)
web_server.net_config = net_config
web_server.perf = perf
sensor_hub.cfg_load = config.load_readonly
sensor_hub.get_own_ip = net_config.sensor_net_ip
sensor_hub.get_station_count = net_config.ap_station_count
# CM4Stack SensorHub (Betriebsart "hmi", siehe cm4_hub.py) - nach jeder
# Abfragerunde die Hub-Kacheln des sichtbaren Dashboards neu zeichnen.
# Diagramme/Gauges lesen den Hub-Verlauf selbst in ihrem eigenen Takt.
if cm4_hub is not None:
    cm4_hub.cfg_load = config.load_readonly


def _on_cm4_hub_update():
    screen = globals().get("dashboard_screen")
    refresh = getattr(screen, "refresh_hub_widgets", None) if screen is not None else None
    if refresh is not None:
        refresh()
    _show_hub_alarms()


def _show_hub_alarms():
    """Warnsymbol in der Statusleiste (auch aus _status_bar_update(), damit
    es nach einem Dashboard-Wechsel sofort wieder da ist)."""
    screen = globals().get("dashboard_screen")
    bar = getattr(screen, "status_bar", None) if screen is not None else None
    if bar is None or not hasattr(bar, "set_alarm") or cm4_hub is None:
        return
    alarms = cm4_hub.STATE.get("alarms") or []
    bar.set_alarm(len(alarms), any(a.get("level") == "crit" for a in alarms))


def _on_cm4_hub_alarm(new_alarms, settings):
    """Neuer SensorHub-Alarm (steigende Flanke bzw. Erinnerung): Ton über
    denselben Weg wie der Erschütterungs-Alarm (_play_alarm)."""
    print("SensorHub-Alarm:", ", ".join(a["text"] for a in new_alarms))
    # Alarme mit "beep": False (z.B. Hub offline, Standard) nur als Warnsymbol
    loud = [a for a in new_alarms if a.get("beep", True)]
    if loud and settings.get("beep", True) and not _alarm_playing:
        asyncio.create_task(_play_alarm({"alarm_beep": True}))


if cm4_hub is not None:
    cm4_hub.on_update = _on_cm4_hub_update
    cm4_hub.on_alarm = _on_cm4_hub_alarm
web_server.cm4_hub = cm4_hub
api_data.get_noise = lambda: _noise_api
# Beschleunigung gibt es nur in der Betriebsart "hmi"
api_data.get_motion = _motion_for_api if edition.IS_HMI else (lambda: {"enabled": False})
api_data.get_system = _system_for_api
api_data.unix_time = _unix_time
# /api/data: online liefert Extern 1/2 aus den normalen externen Quellen,
# hmi keine (Sensoren kommen vom SensorHub)
api_data.get_sensors = _api_sensors if edition.IS_ONLINE else (lambda: [])
web_server.api_data = api_data
web_server.sensor_hub = sensor_hub
web_server.reset_noise_peak = reset_noise_peak
web_server.get_noise = lambda: _noise_api
web_server.get_mic_source = lambda: mic_source
web_server.get_battery_info = lambda: _last_battery_info
# Push-Updates vom gepairten Atom-Relais-Board (siehe atom_client.py-
# Docstring/web_server.py "/api/sync") - aktualisiert nur die Anzeige,
# ohne selbst wieder einen Toggle auszulösen. dashboard_screen ist None,
# wenn LVGL/m5ui nicht verfügbar ist (Desktop-Test) - dann einfach
# ignorieren statt AttributeError.
web_server.relay_set_from_partner = (
    dashboard_screen.set_relay_state if dashboard_screen is not None else None)


def _atom_get_status(board_index):
    """Für web_server.py::/api/atom-status/<board_index> (Phase C -
    zwei unabhängige Boards statt einem)."""
    if 0 <= board_index < len(atom_clients):
        return atom_clients[board_index].get_status()
    return {"ok": False, "msg": "Unbekanntes Atom-Board (Index %d)" % board_index}


def _atom_toggle(board_index, relay_id):
    """Für web_server.py::/api/atom-toggle/<board_index>/<relay_id>."""
    if 0 <= board_index < len(atom_clients):
        return atom_clients[board_index].toggle(relay_id)
    return {"ok": False, "msg": "Unbekanntes Atom-Board (Index %d)" % board_index}


web_server.atom_get_status = _atom_get_status
web_server.atom_toggle = _atom_toggle
# Für web_server.py::_match_atom_board_by_peer() (Zuordnung eines
# eingehenden /api/sync-Aufrufs zu einem Board anhand der Quell-IP, siehe
# dortigen Docstring) - eine frische Kopie der Board-Konfiguration, kein
# Zugriff auf main.py-interne Variablen von außen nötig.
web_server.get_atom_boards_cfg = lambda: config.load().get("atom_boards", [])


# ---------------------------------------------------------------------------
# Supervisor: startet einen abgestuerzten Hintergrund-Task nach kurzer Pause
# neu, statt dass er still fuer immer beendet ist (unbehandelte Exception in
# einem create_task()-Task -> Task weg, Anzeige/Sensor/Alarm bleibt bis zum
# Neustart tot). Die meisten Tasks fangen Fehler zusaetzlich selbst pro
# Zyklus ab - das hier ist das Netz darunter.
# ---------------------------------------------------------------------------
async def _supervised(name, coro_fn, *args):
    while True:
        try:
            await coro_fn(*args)
            return  # Task ist regulaer beendet
        except Exception as e:
            print("TASK-ABSTURZ in %s - Neustart in 5s:" % name)
            try:
                sys.print_exception(e)
            except Exception:
                print(repr(e))
            await asyncio.sleep(5)


# ---------------------------------------------------------------------------
# Task: WLAN-Watchdog. WLAN und NTP wurden bisher NUR beim Boot versucht:
# Nach einem Stromausfall ist der Tab5 oft schneller als der Router, findet
# in den 15s kein Netz und blieb DAUERHAFT im Access-Point-Modus (ohne
# Internet, ohne NTP, ohne Magic-Mirror-/HA-/Atom-Zugriff) bis zum
# manuellen Neustart. Jetzt:
#   - AP-Modus + gespeicherte SSID: alle WIFI_AP_RETRY_INTERVAL_S erneut
#     versuchen (aber NICHT, solange jemand am AP haengt bzw. kuerzlich das
#     Web-UI benutzt wurde - sonst wuerde man einen Anwender mitten in der
#     Einrichtung rauswerfen). Klappt es nicht, wird der AP wiederhergestellt.
#   - STA-Modus, aber Verbindung weg: nach einem Durchlauf Zeit zur
#     Selbstheilung neu verbinden (ohne AP).
#   - network_available der Clients folgt dem ECHTEN Verbindungsstatus.
# ---------------------------------------------------------------------------
WIFI_WATCHDOG_INTERVAL_S = 30
WIFI_AP_RETRY_INTERVAL_S = 60
WIFI_WEB_IDLE_S = 180


_network_available = False


def _apply_network_available(available):
    global _network_available
    _network_available = bool(available)
    fetch_worker.set_network_ready(available)
    for _client in (api, ha):              # nur Betriebsart "online"
        if _client is not None:
            _client.network_available = available
    for _client in atom_clients:
        _client.network_available = available


_ntp_last_try_ms = None
_ntp_last_ok_ms = None
NTP_RESYNC_INTERVAL_S = 24 * 3600   # die interne RTC driftet - einmal taeglich neu stellen


def _sync_time_if_needed(force=False, retries=1):
    """Zeit per NTP stellen: nachholen, falls sie beim Boot nicht geklappt hat, UND
    einmal taeglich auffrischen (bisher nur EINMAL beim Boot - ueber Wochen driftet
    die Uhr). ntp_clock.sync() blockiert bei einem Fehlschlag ~2s - deshalb
    hoechstens alle 10 Minuten versuchen. Gibt True zurueck bei Erfolg."""
    global _ntp_last_try_ms, _ntp_last_ok_ms
    now = time.ticks_ms()
    if not force:
        resync_due = (_ntp_last_ok_ms is not None
                      and time.ticks_diff(now, _ntp_last_ok_ms) >= NTP_RESYNC_INTERVAL_S * 1000)
        if ntp_clock.is_synced() and not resync_due:
            return False
        if _ntp_last_try_ms is not None and time.ticks_diff(now, _ntp_last_try_ms) < 600000:
            return False
    _ntp_last_try_ms = now
    if ntp_clock.sync(retries=retries):
        _ntp_last_ok_ms = time.ticks_ms()
        print("NTP-Zeitsync erfolgreich:", ntp_clock.now_local())
        return True
    return False


async def wifi_watchdog_task():
    ap_next_try = 0
    down_since = None
    while True:
        await asyncio.sleep(WIFI_WATCHDOG_INTERVAL_S)
        try:
            if web_server.wifi_change_in_progress:
                continue  # Nutzer wechselt gerade das Netz (siehe web_server.py)
            if SENSOR_AP_MODE == "lan":
                # Heimnetz = LAN; WLAN ist nur Sensor-AP (nicht neu verbinden)
                connected = net_config.lan_connected()
                _apply_network_available(connected)
                if connected:
                    _sync_time_if_needed()
                if not net_config.sensor_ap_status().get("active"):
                    print("WLAN-Watchdog: Sensor-AP war aus - starte neu")
                    net_config.start_sensor_ap(config.load_readonly())
                continue
            mode = wifi_manager.mode()
            wifi_cfg = config.load_readonly().get("wifi", {})
            ssid = wifi_cfg.get("ssid", "")
            password = wifi_cfg.get("password", "")

            if mode == "sta":
                # LAN-Modul mit Kabel zählt ebenfalls als "Netz da"
                connected = wifi_manager.sta_connected() or net_config.lan_connected()
                _apply_network_available(connected)
                if connected:
                    down_since = None
                    _sync_time_if_needed()
                    continue
                if down_since is None:
                    down_since = time.time()  # erst beim naechsten Durchlauf eingreifen
                    continue
                if ssid:
                    print("WLAN-Watchdog: Verbindung weg - verbinde neu mit", ssid)
                    if await wifi_manager.reconnect_sta_async(ssid, password):
                        print("WLAN-Watchdog: wieder verbunden")
                        net_config.apply_wlan_ip(config.load_readonly())
                        if SENSOR_AP_MODE == "always":
                            net_config.start_sensor_ap(config.load_readonly())
                        _apply_network_available(True)
                        down_since = None
                        _sync_time_if_needed()
            elif mode == "ap":
                if not ssid or time.time() < ap_next_try:
                    continue
                ap_next_try = time.time() + WIFI_AP_RETRY_INTERVAL_S
                if wifi_manager.ap_has_clients():
                    continue
                if time.time() - web_server.last_request_time < WIFI_WEB_IDLE_S:
                    continue
                print("WLAN-Watchdog: Access-Point-Modus - versuche Heimnetz", ssid)
                if await wifi_manager.try_sta_async(ssid, password):
                    print("WLAN-Watchdog: Heimnetz wieder erreichbar")
                    net_config.apply_wlan_ip(config.load_readonly())
                    if SENSOR_AP_MODE == "always":
                        net_config.start_sensor_ap(config.load_readonly())
                    _apply_network_available(True)
                    _sync_time_if_needed(force=True)
        except Exception as e:
            print("Fehler in wifi_watchdog_task() (Zyklus übersprungen):", e)


SENSOR_AP_MODE = net_config.sensor_ap_mode(cfg)   # "off" | "lan" | "always" (siehe config.py)


async def _boot_network_lan_ap():
    """Sensor-AP-Modus "lan": Heimnetz über das LAN-Modul, das WLAN des Tab5
    arbeitet NUR als Access Point für die NanoC6 (wie bisher der Core2).
    wifi_manager baut dann keine WLAN-Verbindung auf; den Netz-Zustand
    verfolgt wifi_watchdog_task() über den LAN-Link."""
    global _hub_booting
    print("Netzwerk: LAN + Sensor-AP")
    net_config.start_sensor_ap(cfg)
    for _ in range(40):              # bis zu 20 s auf das Kabel warten
        if net_config.lan_connected():
            break
        await asyncio.sleep_ms(500)
    available = net_config.lan_connected()
    _boot_log("LAN %s" % ("verbunden" if available else "noch ohne Link"))
    _apply_network_available(available)
    if available and not _sync_time_if_needed(force=True, retries=3):
        print("NTP-Zeitsync fehlgeschlagen - Uhr zeigt evtl. falsche Zeit.")
    if cfg["web_ui"]["enabled"]:
        asyncio.create_task(_supervised("web_server", web_server.run, cfg["web_ui"]["port"]))
    fetch_worker.set_network_ready(available)
    _hub_booting = False


async def boot_network_task():
    """WLAN aufbauen (nicht blockierend), danach NTP, Web-UI und Freigabe der
    Netzwerk-Abrufe. Laeuft einmal beim Boot; spaetere Ausfaelle behandelt
    wifi_watchdog_task()."""
    if SENSOR_AP_MODE == "lan":
        await _boot_network_lan_ap()
        return
    print("Verbinde WLAN...")
    _boot_log("vor WLAN-Verbindung (asynchron)")
    mode, ip = await wifi_manager.connect_or_ap_async(cfg)
    _boot_log("WLAN fertig (%s, %s)" % (mode, ip))
    print("WLAN:", mode, ip)
    available = (mode == "sta")
    if available and net_config.apply_wlan_ip(cfg):
        _boot_log("statische WLAN-IP gesetzt")
    if available and SENSOR_AP_MODE == "always":
        net_config.start_sensor_ap(cfg)   # AP+STA (experimentell)
    _apply_network_available(available)
    if available:
        _boot_log("vor ntp_clock.sync()")
        if not _sync_time_if_needed(force=True, retries=3):
            print("NTP-Zeitsync fehlgeschlagen - Uhr zeigt evtl. falsche Zeit.")
        _boot_log("ntp_clock.sync() fertig")
    else:
        print("Kein Heimnetz (AP-/Setup-Modus) - Online-Abrufe (Wetter, News, Home Assistant ...) "
              "sind deaktiviert, bis eine echte WLAN-Verbindung steht.")
    if cfg["web_ui"]["enabled"]:
        asyncio.create_task(_supervised("web_server", web_server.run, cfg["web_ui"]["port"]))
    fetch_worker.set_network_ready(available)  # im AP-Modus bleibt es gesperrt (bis der Watchdog das Heimnetz findet)
    global _hub_booting
    _hub_booting = False


async def main():
    # DEBUG_DISABLE_WIFI: zweiter Isolations-Test, nachdem I2C als Ursache
    # für "Display geht aus" ausgeschlossen wurde (Display blieb auch ohne
    # jede I2C-Aktivität aus). Testete, ob stattdessen der WLAN/Access-Point-
    # Start beteiligt ist (z.B. gemeinsame Stromversorgung/Antennenschaltung
    # mit dem Display). Jetzt auf False: WLAN-Verbindung wird beim Boot
    # versucht; findet wifi_manager.connect_or_ap() kein bekanntes Netz
    # bzw. schlägt die Verbindung innerhalb von STA_TIMEOUT_S fehl, wechselt
    # es automatisch in den Access-Point-Modus (SSID/Passwort siehe
    # wifi_manager.AP_SSID/AP_PASSWORD), damit WLAN-Zugangsdaten und Web-UI
    # trotzdem erreichbar bleiben.
    DEBUG_DISABLE_WIFI = False
    # WLAN + NTP laufen jetzt ASYNCHRON im Hintergrund-Task boot_network_task():
    # Frueher blockierte connect_or_ap() hier 5-10s - das Dashboard war schon
    # sichtbar, aber Touch und Uhr eingefroren, und KEIN Task lief. Jetzt starten die
    # Sensor-/Anzeige-Tasks sofort; Netzwerk-Abrufe (Widgets, HA, Atom) warten, bis
    # das WLAN steht (fetch_worker.set_network_ready), das Web-UI startet danach.
    fetch_worker.set_network_ready(False)
    _apply_network_available(False)
    if DEBUG_DISABLE_WIFI:
        print("DEBUG_DISABLE_WIFI=True - WLAN/AP-Start übersprungen, siehe main.py")
        fetch_worker.set_network_ready(True)
    else:
        asyncio.create_task(_supervised("boot_network_task", boot_network_task))

    if DEBUG_DISABLE_WIFI and cfg["web_ui"]["enabled"]:
        asyncio.create_task(_supervised("web_server", web_server.run, cfg["web_ui"]["port"]))
    # Tasks der Betriebsart (edition.py): hmi = Erschütterung, online = PC-Status, Extern 1/2
    if accel_source is not None:
        asyncio.create_task(_supervised("accel_task", accel_task))
        asyncio.create_task(_supervised("accel_display_task", accel_display_task))
    asyncio.create_task(_supervised("noise_level_task", noise_level_task))
    if edition.IS_ONLINE:
        asyncio.create_task(_supervised("pc_status_task", pc_status_task))
    asyncio.create_task(_supervised("network_state_task", network_state_task))
    asyncio.create_task(_supervised("local_sensor_log_task", local_sensor_log_task))
    if MAX_EXTERNAL:
        asyncio.create_task(_supervised("external_sensor_log_task", external_sensor_log_task))
    asyncio.create_task(_supervised("config_save_debounce_task", config_save_debounce_task))
    asyncio.create_task(_supervised("dashboard_refresh_task", dashboard_refresh_task))
    asyncio.create_task(_supervised("reload_watcher_task", reload_watcher_task))
    asyncio.create_task(_supervised("dashboard_switch_task", dashboard_switch_task))
    asyncio.create_task(_supervised("dashboard_rotate_task", dashboard_rotate_task))
    asyncio.create_task(_supervised("load_monitor_task", load_monitor_task))
    # LAN-Modul (W5500/PoE) - beendet sich sofort, wenn in /system nicht aktiviert
    asyncio.create_task(_supervised("lan_task", net_config.lan_task, config.load_readonly))
    # CM4Stack SensorHub - läuft immer, wartet still, solange er aus ist
    if cm4_hub is not None:
        asyncio.create_task(_supervised("cm4_hub", cm4_hub.run))
    asyncio.create_task(_supervised("status_bar_task", status_bar_task, "unknown"))
    if not DEBUG_DISABLE_WIFI:
        asyncio.create_task(_supervised("wifi_watchdog_task", wifi_watchdog_task))
    print("Alle Tasks eingeplant (create_task) - main() geht jetzt in die Keep-Alive-Schleife")
    _boot_log("alle Tasks eingeplant - main() startet Keep-Alive-Schleife")

    # main() selbst muss am Leben bleiben, sonst würde asyncio.run(main())
    # zurückkehren und der Event-Loop beendet - die oben erzeugten Tasks
    # liefen sonst nicht weiter.
    while True:
        await asyncio.sleep(3600)


def _fatal_restart():
    """Letzte Rettung: wenn die Hauptschleife unerwartet abstuerzt (z.B. OSError EIO aus
    dem asyncio-Poller nach Ressourcenerschoepfung - Log ueber Nacht), laeuft sonst NICHTS
    mehr (Web-UI, Sensoren, Widgets tot; nur LVGL-Timer zeigen weiter alte Werte). Ein
    unbeaufsichtigtes Geraet startet dann sauber neu."""
    try:
        config.flush_pending(force=True)   # vorgemerkte Config-Aenderungen nicht verlieren
    except Exception:
        pass
    try:
        wifi_manager.disconnect_cleanly()  # Router meldet die Sitzung ab (schnellere Neuanmeldung)
    except Exception:
        pass
    time.sleep(2)
    import machine
    machine.reset()


try:
    asyncio.run(main())
except KeyboardInterrupt:
    raise                       # Entwicklung: Strg-C soll wie gewohnt zur REPL fuehren
except BaseException as _e:
    print("FATAL: Hauptschleife abgestürzt - starte neu:")
    try:
        sys.print_exception(_e)
    except Exception:
        print(repr(_e))
    _fatal_restart()
