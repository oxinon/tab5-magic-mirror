"""
Leichter HTTP-Server (uasyncio, keine externen Abhängigkeiten) - DREI Seiten
seit dem Umbau auf ein einziges konsolidiertes Tab5-Dashboard (siehe
screens/dashboard.py):

  1. Start ("/")      - Live-Sensorwerte, Zeitverlauf-Grafiken, IAQ-Kalibrierung
                        (unverändert gegenüber der früheren Environment-Seite)
  2. Dashboard         - Kachel-Layout-Editor für ALLE Widgets des EINEN
     ("/dashboard")     Tab5-Dashboards (Position/Breite/Ein-Aus, plus
                        Titel/Entity bei Home-Assistant-Kacheln) - ersetzt
                        die früheren getrennten Seiten /environment,
                        /room_dashboard und /magic_mirror.
  3. System            - WLAN (Status/Verbinden/Access Point), Theme,
     ("/system")        Sprache - ersetzt die frühere eigenständige /wifi-
                        Seite und den früheren Tab5-Settings-Screen.

Bewusst nach dem Vorbild von webserver.py aus dem T-Display-S3-Projekt
aufgebaut (gleiche Optik: PAGE_SHELL mit Platzhaltern, _send()-Helfer,
dunkles Theme mit Cards/metric-grid/chart-wrap).

Bereitgestellte Routen:
  (Alle POST-Routen erfordern seit Optimierungs-Backlog Punkt 6 einen
  gültigen "X-CSRF-Token"-Header, siehe CSRF_TOKEN/_generate_csrf_token()
  weiter unten - wird von jeder selbst ausgelieferten Seite automatisch
  mitgeschickt, nicht einzeln pro Route dokumentiert.)
  GET  /                        -> Start: Sensorwerte, Grafiken, IAQ-Einstellungen
                                    (Phase B: übergangsweise
                                    identischer Inhalt wie /sensors, bis die
                                    Start-Seite zum Dashboard-Live-Spiegel wird)
  GET  /sensors                  -> Sensor-Dashboard: Sensorwerte, Grafiken,
                                    IAQ-Einstellungen, Datenerfassungs-Optionen
                                    (Phase B - Ziel-Adresse, Start-Seite zieht
                                    hierher um)
  GET  /dashboard                -> Kachel-Layout-Editor (Multi-Dashboard-Feature:
                                     ?profile=<id> wählt, welches der 2 Profile
                                     bearbeitet wird, siehe config.py "screens.dashboards")
  GET  /switches                 -> Licht/Steckdose (Atom-Relais-Board) schalten + Verbindung einstellen
  GET  /system                   -> WLAN + Theme + Sprache
  POST /wifi/connect             -> auf eingegebenes Heimnetz umschalten (nicht-blockierend)
  POST /wifi/ap                  -> sofort in den eigenen Access-Point-Modus wechseln
  GET  /api/system-info           -> freier Speicher (gc.mem_free()), für die
                                      Speicher-Karte auf /system
  GET  /api/wifi-status          -> aktueller WLAN-Status als JSON (Polling)
  GET  /api/network-status       -> IP-Konfiguration + Zustand WLAN/LAN (net_config.py)
  GET  /api/data                 -> alle Messwerte im Core2-SensorHub-Format (api_data.py):
                                    Extern 1/2, Differenzdruck, Mikrofon, Beschleunigung;
                                    Long-Poll ?since=<seq>&wait=<s>
  GET  /api/sensor-extras        -> Differenzdruck + Mikrofon (Stand und Einstellungen)
  POST /sensor-extras/save       -> Differenzdruck-Umkehrung/-Nullpunkt, Mikrofon-Offset (JSON)
  POST /api/diff-zero            -> {"action": "zero"|"reset"} Differenzdruck-Nullabgleich
  POST /api/upload-logo-bin?name= -> fertig umgewandeltes Logo (im Browser erzeugt), gestreamt
  POST /api/noise-calibrate      -> {"reference_db": ..} Mikrofon-Offset aus Referenzpegel
  POST /api/noise-reset          -> Spitzenwert des Pegels zurücksetzen
  POST /network/save             -> DHCP/statisch für WLAN und LAN-Modul speichern
  POST /system/save              -> Theme/Sprache speichern (löst Live-Reload aus, siehe main.py)
  POST /system/reboot             -> Tab5 neu starten (z.B. nach Layout-/Widget-Änderungen,
                                      damit nicht jedes Mal das USB-Kabel gezogen werden muss)
  POST /save                     -> Sensor-Modus/Grafik-Zeitraum/IAQ-Modus
  POST /recalibrate              -> IAQ-Baseline sofort neu kalibrieren
  POST /sensor-offsets/save      -> Korrekturfaktoren für lokalen BME688 speichern (wirkt sofort)
  POST /external-sources/save    -> bis zu 2 externe BME688-Quellen fürs Sensor-Dashboard
                                     speichern (wirkt erst nach Neustart, siehe dort)
  GET  /api/list-logos             -> bereits hochgeladene Logo-.bin-Dateien auflisten
                                     (Name + Größe), Ergänzung zu Punkt 7
  POST /api/delete-logo            -> eine hochgeladene Logo-.bin-Datei löschen
  POST /api/upload-logo           -> PNG-Datei hochladen, wird serverseitig ins
                                     RGB565A8-Binärformat fürs Logo-Widget umgewandelt
                                     (Optimierungs-Backlog Punkt 7, siehe png_convert.py)
  POST /layout/dashboard/save    -> Widget-Liste + Name EINES Profils ersetzen
                                     (Body: {"profile_id","name","widgets"})
  POST /dashboard/set-active     -> welches Profil am Gerät angezeigt wird umschalten
                                     (zusätzlich zum Burger-Menü-Button am Tab5 selbst)
  GET  /api/all                   -> ALLE gesammelten Informationen in einem Aufruf (Sensoren,
                                     Extern 1/2, Verlaufs-Zusammenfassung, Widgets, Relais,
                                     System) inkl. Erklärung der Werte - z.B. für eine KI
  GET  /api/status                -> aktuelle Messwerte aller Sensoren als JSON
  GET  /api/ha-states              -> aktuelle Home-Assistant-Zustände der im
                                      Dashboard konfigurierten ha_entity/ha_switch-Kacheln
  GET  /api/geocode?q=...          -> Standortsuche für Wetter/Luftqualität (Open-Meteo)
  GET  /api/ags-search?q=...       -> Regionalschlüssel-Suche für Warnungen (openplzapi.org)
  GET  /api/sync?relay=N&state=0|1 -> Push-Update vom gepairten Atom-Relais-Board (siehe atom_client.py)
  GET  /api/atom-status            -> aktueller Zustand beider Atom-Relais (für /switches)
  GET  /api/climate-ext-status     -> aktueller Zustand des externen Raumklima-Geräts (für die Start-Seite)
  GET  /api/external-sensors-status -> aktuelle Werte ALLER konfigurierten externen
                                       Sensor-Quellen (Phase A, config.py room_sensor.
                                       external_sources) für die /sensors-Seite -
                                       liest aus dem Hintergrund-Ringpuffer, kein Live-Abruf
  GET  /static/<datei>              -> statische Dateien (Chart.js, gemeinsames Stylesheet,
                                       pro Seite ausgelagerte .js-Dateien - Optimierungs-
                                       Backlog Punkte 1 und 5/7), liegen auf dem Flash unter
                                       STATIC_DIR, siehe README für den Upload-Weg
  GET  /api/widget-snapshot         -> zuletzt abgerufene Roh-Daten ALLER Hintergrund-
                                       abgerufenen Dashboard-Widgets (Wetter, News, ...)
                                       für den Live-Spiegel auf "/" - kein Live-Abruf
  POST /api/atom-toggle/<1|2>      -> ein Atom-Relais umschalten (für /switches)
  POST /atom/save                  -> Atom-Board-Verbindung speichern (enabled/base_url)
  POST /atom/rename                -> Atom-Board umbenennen (name, board_index)
  POST /server/save                -> Magic-Mirror-Server-Verbindung speichern (enabled/base_url, für Server-Status-Kachel)
  GET  /notes                      -> Notizen-Seite (Einträge abhaken/bearbeiten/hinzufügen/löschen)
  POST /notes/save                 -> Notizen-Liste komplett speichern (wirkt sofort)

Von main.py zu setzen (siehe README.md für ein Wiring-Beispiel):
  get_state      - Funktion ohne Argumente -> dict mit allen aktuellen Sensor-Messwerten
  get_ha_states  - Funktion(entity_ids) -> dict {entity_id: state}
  get_external_sensors_state - Funktion() -> Liste aktueller externer
                   Sensor-Werte (Phase A, siehe Docstring der Modulvariable
                   weiter unten)
  get_widget_snapshot - Funktion() -> Dict {widget_id: Roh-Daten} für den
                   Live-Spiegel (Phase B, siehe Docstring der Modulvariable
                   weiter unten)
  set_mode       - Funktion(mode) -> wirkt sofort auf den SensorManager
  iaq_reset      - Funktion() -> setzt die IAQ-Baseline zurück
  set_sensor_offsets - Funktion(dict) -> aktualisiert BME688-Korrekturfaktoren sofort
  wifi_mgr       - wifi_manager-Modul (oder WifiManager-Instanz) mit
                   status()/connect_sta_async()/start_ap()
  cfg_load / cfg_save - config.py-Funktionen
  relay_set_from_partner - Funktion(relay_id, is_on) -> Anzeige aktualisieren,
                           siehe atom_client.py-Docstring
  atom_get_status / atom_toggle - atom_client.py::AtomClient.get_status()/toggle()
  request_reload - Funktion() ohne Argumente -> signalisiert main.py, das
                    Dashboard mit der aktuellen config.json neu aufzubauen
                    (Live-Reload ohne Neustart, siehe main.py::_do_reload())
"""

import uasyncio as asyncio
import ujson as json

import widget_sources
import png_convert
import fetch_worker

# Optimierungs-Backlog Punkt 7 (siehe "/api/upload-logo"-Route
# weiter unten) - großzügig genug für ein PNG-Logo-Upload (siehe
# png_convert.MAX_WIDTH/MAX_HEIGHT), aber nicht unbegrenzt.
MAX_POST_BODY_BYTES = 400 * 1024

# Lese-Timeouts: ohne sie wartet ein Handler auf eine Verbindung, die nie
# etwas sendet (z.B. spekulative, leere Browser-Verbindungen), unbegrenzt -
# jede haengende Verbindung belegt einen der wenigen lwIP-Sockets des ESP32
# und kann Web-UI UND ausgehende Abrufe ausbremsen.
REQUEST_LINE_TIMEOUT_S = 10   # bis Anfrage-/Header-Zeile ankommt
BODY_TIMEOUT_S = 30           # bis der (ggf. 400-KB-)Body komplett da ist
MAX_HEADER_LINES = 60

# HTTP Keep-Alive: mehrere Anfragen pro TCP-Verbindung (spart Verbindungs-
# aufbauten, Vorbereitung für ein späteres HTTPS). Drei Schutzgrenzen,
# weil der ESP32 nur wenige Sockets hat und Browser bis zu 6 Verbindungen
# gleichzeitig öffnen:
KEEPALIVE_IDLE_S = 10         # ungenutzte offene Verbindung nach 10s schließen
MAX_KEEPALIVE_CONNS = 4       # höchstens 4 Verbindungen offen halten - jede weitere
                              # wird normal bedient, aber danach geschlossen
MAX_REQUESTS_PER_CONN = 100   # nach 100 Anfragen Verbindung erneuern

_active_conns = 0             # aktuell offene Verbindungen
_conn_state = {}              # id(writer) -> {"close": bool, "n": Anfragen}

# Vom Watchdog in main.py::wifi_watchdog_task() gelesen: wann zuletzt eine
# Anfrage einging (kein Retry-Versuch, solange jemand das Web-UI benutzt) und
# ob gerade ein vom Nutzer angestossener WLAN-Wechsel laeuft.
last_request_time = 0
wifi_change_in_progress = False

# Maximale Anzahl Notizen im todo-Widget (Nutzerwunsch: bis zu 20). Mehr als
# eine Seite werden auf dem Gerät automatisch abwechselnd angezeigt (siehe
# widget_catalog.py::_build_todo()). Die Grenze gilt serverseitig (Speichern)
# UND wird der Notizen-Seite als data-max mitgegeben (kein Wert in notes.js
# fest verdrahtet).
MAX_TODO_ITEMS = 20

try:
    import os as _os
except ImportError:
    _os = None

try:
    import time as _time
except ImportError:
    _time = None


try:
    import hashlib as _hashlib
except ImportError:
    try:
        import uhashlib as _hashlib
    except ImportError:
        _hashlib = None

try:
    import binascii as _binascii
except ImportError:
    import ubinascii as _binascii

# Widget-Felder mit geheimen Werten: werden NIE an den Browser ausgeliefert
# (Editor zeigt nur "gespeichert", siehe _secret_placeholder()) und beim
# Speichern serverseitig aus der gespeicherten Config uebernommen, wenn der
# Browser sie nicht mitschickt.
SECRET_WIDGET_KEYS = ("ical_url", "api_key")

AUTH_USER = "admin"
AUTH_HASH_ROUNDS = 2000
AUTH_MAX_FAILS = 5
AUTH_LOCK_S = 60
_auth_fails = {}    # peer-ip -> [anzahl_fehlversuche, zeitpunkt_erster_fehler]
_auth_cache = None  # (auth_hash, letzter_gueltiger_authorization_header)


def _consteq(a, b):
    """Vergleich ohne vorzeitigen Abbruch (Timing) - fuer Token/Passwort-Hash."""
    if a is None or b is None:
        return False
    a = a if isinstance(a, str) else str(a)
    b = b if isinstance(b, str) else str(b)
    if len(a) != len(b):
        return False
    diff = 0
    for x, y in zip(a, b):
        diff |= ord(x) ^ ord(y)
    return diff == 0


def _hash_password(salt, password):
    """Gesalzener, iterierter SHA-256 (verlangsamt Ausprobieren)."""
    d = (salt + ":" + password).encode()
    salt_b = salt.encode()
    for _ in range(AUTH_HASH_ROUNDS):
        d = _hashlib.sha256(d + salt_b).digest()
    return _binascii.hexlify(d).decode()


def _generate_csrf_token():
    """Optimierungs-Backlog Punkt 6 - EIN Token pro
    Boot (kein Session-Konzept vorhanden/nötig, siehe Modul-Docstring des
    CSRF-Abschnitts unten), bei jedem Seitenaufruf ins HTML eingebettet
    und bei jedem POST per Header verglichen. os.urandom() ist die
    bevorzugte Quelle (kryptographisch brauchbarer Zufall) - falls auf
    dieser Firmware nicht vorhanden, ein schwächerer Rückfall, der für
    den hier beabsichtigten, bescheidenen Zweck (siehe Docstring: "nur
    relevant, falls das Gerät in einem nicht 100% vertrauenswürdigen Netz
    steht", NICHT als Schutz gegen einen gezielten Angreifer im selben
    Netz gedacht) ausreicht."""
    try:
        return "".join("%02x" % b for b in _os.urandom(16))
    except Exception:
        # Rueckfall (os.urandom fehlt): so viel unvorhersagbare Zeit-/Speicher-
        # Information wie moeglich mischen und durch SHA-256 ziehen.
        parts = [str(_time.time() if _time else 0), str(id(_os))]
        try:
            parts.append(str(_time.ticks_us()))
        except Exception:
            pass
        try:
            import gc
            parts.append(str(gc.mem_free()))
        except Exception:
            pass
        seed = "-".join(parts)
        if _hashlib is not None:
            return _binascii.hexlify(_hashlib.sha256(seed.encode()).digest()).decode()[:32]
        return "".join("%02x" % (ord(c) % 256) for c in seed)[:32]


# ---------------------------------------------------------------------------
# CSRF-Schutz für alle POST-Endpunkte (Optimierungs-Backlog Punkt 6)
# - "Einfacher, bei Seitenaufruf generierter Token, der in
# Formularen mitgesendet wird": EIN Token pro Boot (siehe
# _generate_csrf_token()-Docstring, warum kein Pro-Session-Token nötig
# ist), von JEDER Seite über PAGE_SHELL eingebettet (siehe __CSRF_TOKEN__
# unten) und per window.fetch()-Patch automatisch als "X-CSRF-Token"-
# Header an jeden POST angehängt (siehe PAGE_SHELL - deckt dadurch ALLE
# bestehenden fetch()-Aufrufe in allen Seiten ab, ohne jeden einzelnen
# anfassen zu müssen). Serverseitig zentral in _handle_client() geprüft,
# BEVOR irgendeine POST-Route überhaupt behandelt wird - kein einzelner
# Routen-Handler muss selbst etwas dafür tun.
# Schützt gegen Cross-Site-Request-Forgery (eine andere, im selben
# Browser geöffnete bösartige Seite, die im Hintergrund einen Request an
# dieses Gerät abschickt) - NICHT gegen einen Angreifer, der bereits im
# selben Netz mitlesen/den Datenverkehr manipulieren kann (dafür bräuchte
# es HTTPS, was auf diesem Gerät nicht vorgesehen ist).
# ---------------------------------------------------------------------------
CSRF_TOKEN = _generate_csrf_token()

# Optimierungs-Backlog Punkte 1 und 5/7 (siehe generische
# "/static/<datei>"-Route weiter unten) - alle statischen Dateien
# (Chart.js, gemeinsames Stylesheet, pro Seite ausgelagerte .js-Dateien)
# liegen unter diesem einen Verzeichnis auf dem Flash.
STATIC_DIR = "/flash/static"
STATIC_CONTENT_TYPES = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
}

get_state = None
cfg_load_ro = None   # main.py: config.load_readonly (gecacht, nur lesen)
get_ha_states = None
# main.py setzt dies auf eine Funktion() -> Liste von Dicts, eine pro
# konfigurierter externer Quelle (siehe config.py room_sensor.
# external_sources, Phase A) - jeweils {"name", "ok", "temp_c",
# "humidity", "pressure_hpa", "iaq_score"} bzw. {"name", "ok": False,
# "msg": ...}. Liefert den letzten Wert aus dem jeweiligen In-RAM-
# Ringpuffer (main.py::external_histories) - KEIN Live-Abruf hier, der
# läuft schon unabhängig im Hintergrund (main.py::
# external_sensor_log_task()) - so blockiert ein langsam antwortendes
# externes Gerät nicht auch noch diese Webserver-Anfrage (anders als
# /api/climate-ext-status weiter unten, das bewusst live abfragt, weil
# es das seltener genutzte Dashboard-Widget betrifft, nicht die
# durchgehend laufende Sensor-Seite).
get_external_sensors_state = None
# main.py setzt dies auf dashboard_screen.get_snapshot (siehe
# screens/widget_catalog.py::get_snapshot()) - Funktion() -> Dict
# {widget_id: zuletzt empfangenes Roh-Daten-Dict}, für ALLE Hintergrund-
# abgerufenen Widget-Typen (Wetter, News, Krypto, ...). Für den Web-UI-
# Live-Spiegel auf "/" (Phase B) - liest nur, was ohnehin schon für das
# Tab5-Display abgerufen wurde, kein zusätzlicher Netzwerk-Traffic.
get_widget_snapshot = None
set_mode = None
iaq_reset = None
set_sensor_offsets = None
wifi_mgr = None
cfg_load = None
cfg_save = None
# main.py setzt dies auf config.flush_pending - siehe _delayed_reboot()
# unten (Optimierungs-Backlog Punkt 3, Debounced Config-Save).
cfg_flush_pending = None
# main.py setzt dies auf gc.mem_free (MicroPythons eingebautes gc-Modul) -
# für die neue Speicher-Karte auf /system (Optimierungs-Backlog Punkt 4)
# - macht die Wirkung der neu eingebauten gc.collect()-
# Aufrufe an mehreren Stellen sichtbar).
get_mem_free = None
# Funktion() -> Dict des Auslastungs-Monitors (main.py::load_monitor_task).
get_load_info = None
perf = None        # von main.py gesetzt (perf.py, Laufzeit-Messung)
net_config = None  # von main.py gesetzt (net_config.py: DHCP/statisch, LAN-Modul)
# Sensor-Hub / Core2-kompatible Daten-API (von main.py gesetzt)
api_data = None          # api_data.py
sensor_hub = None        # sensor_hub.py
cm4_hub = None           # cm4_hub.py (CM4Stack SensorHub als Datenquelle)
reset_noise_peak = None  # Spitzenwert des Lärmpegels zurücksetzen
get_noise = None         # -> dict mit aktuellem Pegel (main.py::_noise_api)
get_pressure_diff = None # -> dict Differenzdruck (main.py::_pressure_diff_info)
get_mic_source = None    # -> sensors.microphone.LocalMicSource (Kalibrier-Offset live setzen)
# Funktion() -> Dict mit ALLEN gesammelten Informationen (main.py::_get_api_all).
get_api_all = None
# main.py setzt dies auf eine Funktion() -> {"percent", "voltage_mv"} -
# regelmäßig vom Battery-Task in main.py aktualisiert (siehe dort). Beide
# Werte können None sein (z.B. direkt nach dem Boot, bevor der erste
# Zyklus gelaufen ist, oder falls M5.Power.getBatteryVoltage() auf einem
# anderen Gerät fehlschlägt).
get_battery_info = None
# Push-Updates von einem der gepairten Atom-Relais-Boards (Phase C, siehe
# atom_client.py-Docstring und die "/api/sync"-Route unten) -
# Funktion(board_index, relay_id, is_on).
relay_set_from_partner = None
# Für die /switches-Seite und den Live-Spiegel - Funktionen
# atom_get_status(board_index) / atom_toggle(board_index, relay_id), siehe
# atom_client.py::AtomClient.get_status()/toggle() (main.py verdrahtet pro
# Board-Index den jeweils richtigen Client, siehe main.py::
# _atom_get_status()/_atom_toggle()).
atom_get_status = None
atom_toggle = None
# Funktion() -> aktuelle Liste der config.json "atom_boards"-Einträge, für
# _match_atom_board_by_peer() weiter unten (Zuordnung eines eingehenden
# "/api/sync"-Aufrufs zu einem Board anhand der Quell-IP).
get_atom_boards_cfg = None
# Live-Reload: Funktion() ohne Argumente, von main.py gesetzt - signalisiert
# main.py's reload_watcher_task(), dass das Dashboard mit der gerade
# gespeicherten config.json neu aufgebaut werden soll, OHNE dass der
# Nutzer den Tab5 manuell neu starten muss (siehe screens/widget_catalog.py::
# WidgetCatalogScreen.destroy() für die Aufräum-Seite davon). Absichtlich
# NUR ein Signal (kein direkter Aufruf von hier aus!) - der eigentliche
# Umbau darf nur im selben Tick wie main.py's übrige LVGL-Arbeit passieren,
# nicht mitten aus einem HTTP-Request-Handler heraus.
request_reload = None

MODE_LABELS = {
    "auto": "Automatisch (lokal bevorzugt, Fallback remote)",
    "local_only": "Nur lokal (BME688)",
    "remote_only": "Nur remote (T-Display-S3)",
    "both": "Beide gleichzeitig anzeigen",
}
IAQ_MODE_LABELS = {
    "fixed": "Fest (einmalig beim Boot kalibrieren)",
    "rolling": "Rollierend (passt sich laufend an)",
}
THEME_LABELS = {"dark": "Dunkel", "light": "Hell"}
LANGUAGE_LABELS = {"de": "Deutsch", "en": "English"}

# Fester Katalog aller "einfachen" Dashboard-Widget-Typen (kein Titel/Entity
# editierbar - nur Position/Breite/Ein-Aus). Deckt die frühere Trennung
# Environment (climate/air_quality/acoustic/equalizer/acceleration) und
# Magic Mirror (die übrigen 16) ab, jetzt EIN gemeinsamer Katalog. Home-
# Assistant-Kacheln (ha_entity/ha_switch) sind bewusst NICHT hier drin -
# die haben frei editierbaren Titel/Entity und werden separat behandelt
# (siehe _dashboard_layout_rows_html).
DASHBOARD_WIDGET_LABELS = {
    "climate": "Klima (Temperatur/Feuchte/Druck)",
    "pc_status": "Computer-Status (CPU/GPU)",
    "air_quality": "Luftqualitäts-Ampel",
    "acoustic": "Akustik-Ampel",
    "equalizer": "Mikrofon-Equalizer",
    "noise_level": "Lärmpegel (dB + Frequenzbalken)",
    "dc_monitor": "KI-Widget (Status + KI-Kurzfassung als Text)",
    "dc_monitor_light": "KI-Widget Ampel (KI-Einschätzung)",
    "acceleration": "Beschleunigung",
    "clock": "Uhr", "calendar": "Kalender", "news": "News", "crypto": "Krypto",
    "weather": "Wetter", "stocks": "Aktien", "quote": "Zitat des Tages",
    "server_status": "Server-Status", "warnings": "Warnungen",
    "air_quality_mirror": "Luftqualität (Magic-Mirror-Server)",
    "elbe_pegel": "Elbe-Pegel", "ews": "Apocalypse EWS", "defcon": "DEFCON",
    "compliments": "Komplimente", "todo": "Notizen",
    "logo": "Logo (eigenes Bild)",
    "env_sensor_mirror": "Umweltstation (Zusammenfassung)",
    "relay_pair": "Atom-Relais-Paar (Licht/Steckdose o.ä.)",
    "bar_chart": "Balkendiagramm", "line_chart": "Liniendiagramm", "gauge": "Gauge",
    "wled_light": "WLED-Lichtsteuerung (alle Geräte synchron)",
    "pressure_diff": "Differenzdruck",
    # CM4Stack SensorHub (siehe cm4_hub.py) - beliebig oft
    "hub_noise": "SensorHub-Lärmpegel",
    "hub_motion": "SensorHub-Erschütterung",
    "hub_cooling": "SensorHub-Kälteanlage",
    "hub_energy": "SensorHub-Energie",
    "hub_system": "SensorHub-Status (System)",
    "hub_diff": "SensorHub-Differenzdruck (Wert)",
}
# Beliebig oft instanziierbare Widget-Typen mit eigener "+"-Schaltfläche
# (Titel in der Zeile, Entfernen-Knopf) - siehe _dashboard_layout_rows_html.
CHART_WIDGET_TYPES = ("bar_chart", "line_chart", "pressure_diff", "gauge")
HUB_WIDGET_TYPES = ("hub_noise", "hub_motion", "hub_cooling", "hub_energy", "hub_system", "hub_diff")
# Klima/Luftqualität: eine Kachel, Quelle im Feld "sensor" (Tab5, Extern 1-5,
# SensorHub-Slot, bei Klima auch eigene Adresse) - siehe _tile_source_options()
SENSOR_TILE_TYPES = ("climate", "air_quality")
HA_WIDGET_TYPES = ("ha_entity", "ha_switch")
# Alle Typen, die beliebig oft vorkommen dürfen (Titel in der Zeile,
# Entfernen-Knopf, im Menü "+ Kachel hinzufügen")
MULTI_WIDGET_TYPES = SENSOR_TILE_TYPES + CHART_WIDGET_TYPES + HUB_WIDGET_TYPES + HA_WIDGET_TYPES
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
}
# Widget-Typen, die breiter als 1 Spalte sein dürfen (siehe SPAN_LIMITS in
# screens/widget_catalog.py) - dupliziert statt importiert, damit web_server.py
# nicht von einem lvgl-nahen Modul abhängt.
DASHBOARD_SPAN_LIMITS = {"news": 4, "compliments": 4, "quote": 4, "clock": 2, "todo": 2, "logo": 2,
                          "bar_chart": 2, "line_chart": 2, "wled_light": 2, "server_status": 2,
                          "pressure_diff": 2, "noise_level": 2, "dc_monitor": 2, "gauge": 2,
                          "hub_cooling": 2, "hub_energy": 2}
# Analoge Begrenzung für row_span (Nutzerwunsch: Notiz-Widget soll auch
# nach unten 2 Kacheln nutzen dürfen) - siehe screens/widget_catalog.py::
# ROW_SPAN_LIMITS für dieselbe Begrenzung auf der Geräte-Seite.
DASHBOARD_ROW_SPAN_LIMITS = {"todo": 2, "bar_chart": 2, "line_chart": 2, "wled_light": 2, "server_status": 2,
                              "pressure_diff": 2, "noise_level": 2, "dc_monitor": 2, "gauge": 2,
                              "hub_noise": 2, "hub_motion": 2, "hub_cooling": 2, "hub_energy": 2,
                              "hub_system": 2, "hub_diff": 2}
HA_TYPE_LABELS = {"ha_entity": "Anzeige (Sensor)", "ha_switch": "Schalter (Home Assistant)"}
# "pressure_diff" ist bewusst NICHT hier drin (siehe CHART_TYPE_LABELS-
# Nutzung unten in _widget_details_html()) - es hat einen festen Aufbau
# (immer Liniendiagramm, immer Extern 1 vs. Extern 2), also kein
# Diagrammtyp-Auswahlfeld nötig, anders als bar_chart/line_chart.
CHART_TYPE_LABELS = {"bar_chart": "Balkendiagramm", "line_chart": "Liniendiagramm"}
PRESSURE_DIFF_SOURCE_LABELS = {"ext": "Extern 1 - Extern 2", "hub": "SensorHub (am Hub berechnet)"}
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


def _metric_options(base_labels, selected):
    """Messgrößen-Auswahl mit zwei Gruppen: BME-Werte und Anlagenwerte des
    Hubs. dashboard.js blendet je nach gewählter Quelle die passende ein."""
    return (
        '<optgroup label="Messwerte" data-group="bme">%s</optgroup>'
        '<optgroup label="SensorHub-Anlage" data-group="plant">%s</optgroup>'
    ) % ("".join(_option(k, selected, v) for k, v in base_labels.items()),
         "".join(_option(k, selected, v) for k, v in PLANT_METRIC_LABELS.items()))


GAUGE_COLOR_LABELS = {"blue": "Blau", "red": "Rot", "yellow": "Amber", "green": "Grün"}
CHART_SENSOR_LABELS = {"internal": "Intern", "ext1": "Extern 1", "ext2": "Extern 2",
                       "ext3": "Extern 3", "ext4": "Extern 4", "ext5": "Extern 5"}
HUB_SOURCE_PREFIX = "hub"
# Gleiche Werte wie cm4_hub.ALARM_DEFAULTS (dupliziert: web_server.py importiert
# keine Geräte-Module direkt, cm4_hub kann beim Seitenaufbau fehlen)
CM4_ALARM_DEFAULTS = {"beep": True, "repeat_min": 0.0, "offline": True, "noise": True, "motion": True,
                      "superheat_min_k": 3.0, "superheat_max_k": 0.0, "hp_max_bar": 0.0, "lp_min_bar": 0.0}


def _hub_configured():
    try:
        hc = (cfg_load() or {}).get("cm4_hub", {}) or {}
    except Exception:
        return False
    return bool(hc.get("enabled")) and bool((hc.get("base_url") or "").strip())


def _hub_sensor_labels(current=None):
    """Auswahl-Einträge für die Sensoren des CM4-SensorHubs ("hub1".."hub9")
    mit den Namen, die der Hub meldet. Solange noch keine Antwort kam,
    alle 9 Slots."""
    out = {}
    if cm4_hub is not None:
        for slot, label, used in cm4_hub.slot_options():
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


def _ext_source_names(cfg):
    srcs = ((cfg or {}).get("room_sensor", {}) or {}).get("external_sources") or []
    out = []
    for i in range(MAX_EXTERNAL):
        src = srcs[i] if i < len(srcs) else {}
        out.append((src.get("name") or "Extern %d" % (i + 1), bool(src.get("base_url") and src.get("enabled"))))
    return out


def _tile_source_options(cfg, wtype, current=None):
    """Auswahl "Messwerte von" der Klima-/Luftqualitäts-Kachel."""
    out = {"internal": "Tab5 (eigener BME688)"}
    for i, (name, ok) in enumerate(_ext_source_names(cfg)):
        key = "ext%d" % (i + 1)
        if ok or key == current:
            out[key] = "Extern %d: %s%s" % (i + 1, name, "" if ok else " (nicht eingerichtet)")
    if _hub_configured() or (current and str(current).startswith(HUB_SOURCE_PREFIX)):
        out.update(_hub_sensor_labels(current))
    if wtype == "climate":
        out["url"] = "Anderes Gerät (eigene Adresse)"
    return out


def _tile_source_label(cfg, sensor):
    """Kurzname einer Quelle für Titel/Vorschau ("Tab5", "Extern 1", ...)."""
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
DASHBOARD_CATEGORIES = [
    ("Uhr & Kalender", ("clock", "calendar")),
    ("News & Finanzen", ("news", "crypto", "stocks", "quote")),
    ("Wetter & Warnungen", ("weather", "air_quality_mirror", "warnings", "elbe_pegel", "ews", "defcon")),
    ("Sensoren (Tab5 & extern)",
     ("climate", "air_quality", "acoustic", "equalizer", "noise_level", "acceleration", "env_sensor_mirror")),
    ("Diagramme & Gauges", CHART_WIDGET_TYPES),
    ("CM4 SensorHub", HUB_WIDGET_TYPES),
    ("Computer, Server & KI", ("pc_status", "server_status", "dc_monitor", "dc_monitor_light")),
    ("Schalter & Licht", ("relay_pair", "wled_light") + HA_WIDGET_TYPES),
    ("Notizen & Bilder", ("compliments", "todo", "logo")),
]



def _url_decode(s):
    s = s.replace('+', ' ')
    result = ''
    i = 0
    while i < len(s):
        if s[i] == '%' and i + 2 < len(s):
            try:
                result += chr(int(s[i + 1:i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        result += s[i]
        i += 1
    return result


def _parse_qs(s):
    """Parst sowohl POST-Formulardaten als auch GET-Query-Strings -
    identisches key=value&key2=value2-Format."""
    fields = {}
    for part in s.split('&'):
        if '=' in part:
            k, v = part.split('=', 1)
            fields[_url_decode(k)] = _url_decode(v)
    return fields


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


_LOGO_NAME_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"


# Logo-Upload (wie beim Core2 SensorHub): der BROWSER liest das Bild (PNG,
# JPG, WebP, SVG, ...), skaliert es und wandelt es ins Anzeigeformat des
# Logo-Widgets um (RGB565A8, siehe png_convert.py-Docstring: 2 Byte Breite,
# 2 Byte Höhe, B*H*2 Byte RGB565, B*H Byte Alpha). Das Tab5 prüft nur noch
# Kopf und Länge und schreibt die Daten stückweise in die Datei - keine
# Bild-Dekodierung auf dem Gerät, kein großer Puffer im RAM.
LOGO_BIN_MAX_W = png_convert.MAX_WIDTH
LOGO_BIN_MAX_H = png_convert.MAX_HEIGHT
LOGO_BIN_MAX_BYTES = 4 + LOGO_BIN_MAX_W * LOGO_BIN_MAX_H * 3


async def _receive_logo_bin(reader, writer, headers, query_fields):
    """POST /api/upload-logo-bin?name=<name> (Body: fertige .bin-Datei)."""
    def _fail(status, msg):
        _close_after(writer)   # Body ist (teilweise) ungelesen - Verbindung danach schließen
        return _send(writer, status, "application/json", json.dumps({"ok": False, "msg": msg}))

    if not _consteq(headers.get("x-csrf-token"), CSRF_TOKEN):
        await _fail("403 Forbidden", "Ungültiges oder fehlendes CSRF-Token - bitte die Seite neu laden.")
        return
    origin = headers.get("origin")
    if origin is not None and origin.split("://", 1)[-1] != headers.get("host", ""):
        await _fail("403 Forbidden", "Ungültiger Origin.")
        return
    try:
        length = int(headers.get("content-length", 0))
    except ValueError:
        length = -1
    if length <= 4 or length > LOGO_BIN_MAX_BYTES:
        await _fail("413 Payload Too Large", "Bilddaten fehlen oder sind zu groß (max. %dx%d Pixel)."
                    % (LOGO_BIN_MAX_W, LOGO_BIN_MAX_H))
        return
    name = _safe_logo_basename(query_fields.get("name") or "logo1")
    if name is None or _os is None:
        await _fail("400 Bad Request", "Ungültiger Dateiname (erlaubt: Buchstaben, Ziffern, _ und -, max. 32 Zeichen).")
        return
    save_path = STATIC_DIR + "/" + name + ".bin"
    tmp_path = save_path + ".tmp"
    try:
        head = await asyncio.wait_for(reader.readexactly(4), BODY_TIMEOUT_S)
        w = head[0] | (head[1] << 8)
        h = head[2] | (head[3] << 8)
        if not (1 <= w <= LOGO_BIN_MAX_W and 1 <= h <= LOGO_BIN_MAX_H) or length != 4 + w * h * 3:
            await _fail("400 Bad Request", "Bilddaten passen nicht zum Format (Größe %dx%d, %d Bytes)." % (w, h, length))
            return
        left = length - 4
        with open(tmp_path, "wb") as f:
            f.write(head)
            while left > 0:
                chunk = await asyncio.wait_for(reader.read(min(2048, left)), BODY_TIMEOUT_S)
                if not chunk:
                    raise ValueError("Upload unvollständig")
                f.write(chunk)
                left -= len(chunk)
        try:
            _os.remove(save_path)
        except OSError:
            pass
        _os.rename(tmp_path, save_path)
        print("Web-UI: Logo gespeichert:", save_path, "%dx%d" % (w, h))
        await _send(writer, "200 OK", "application/json",
                     json.dumps({"ok": True, "path": save_path, "w": w, "h": h}))
    except Exception as e:
        try:
            _os.remove(tmp_path)
        except Exception:
            pass
        await _fail("400 Bad Request", "Upload fehlgeschlagen: %s" % e)


def _safe_logo_basename(name):
    """Reiner Logo-Dateiname ohne Endung, nur [A-Za-z0-9_-], max. 32
    Zeichen - oder None. Der Name landet spaeter in der Editor-Seite; ein
    Name mit ' oder < war dort ein Einfallstor fuer XSS."""
    name = (name or "").strip().rsplit("/", 1)[-1]
    if name.endswith(".bin"):
        name = name[:-4]
    if not name or len(name) > 32:
        return None
    for ch in name:
        if ch not in _LOGO_NAME_CHARS:
            return None
    return name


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
MAX_EXTERNAL = 5   # externe Messgeräte, wie main.py::MAX_EXTERNAL

PAGE_SHELL = """<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
__CHART_JS_TAG__
<link rel="stylesheet" href="/static/style.css?v=14">
</head>
<body>
<div class="wrap">
<header class="top">
  <div class="brand">
    <picture><source srcset="/static/logo-dark.png" media="(prefers-color-scheme: dark)"><img class="logo" src="/static/logo-light.png" alt="The Technician - oxinon.com"></picture>
    <span class="sep" aria-hidden="true"></span>
    <div class="mark" aria-hidden="true">T5</div>
    <div><h1>__HEADING__</h1><div class="sub">M5Stack Tab5 &middot; Web-UI</div></div>
  </div>
  <div class="pills">
    <span id="hdr-wifi" class="pill"><i>&middot;</i>WLAN</span>
    <span id="hdr-load" class="pill"><i>&middot;</i>Auslastung</span>
  </div>
</header>
<nav>
  <a href="/" class="__NAV_START__">Start</a>
  <a href="/sensors" class="__NAV_SENSORS__">Sensoren</a>
  <a href="/dashboard" class="__NAV_DASHBOARD__">Dashboard</a>
  <a href="/notes" class="__NAV_NOTES__">Notizen</a>
  <a href="/switches" class="__NAV_SWITCHES__">Schalter</a>
  <a href="/system" class="__NAV_SYSTEM__">System</a>
</nav>
<script>
window.CSRF_TOKEN = "__CSRF_TOKEN__";
</script>
<script src="/static/csrf.js?v=4"></script>
__BODY__
</div>
</body></html>"""


def _shell(title, body, active, needs_chart=False):
    # Überschrift in der Kopfzeile ohne das "Tab5 - "-Präfix (steht schon im
    # Logo-Kürzel/der Unterzeile), der <title> des Browser-Tabs behält es.
    heading = title[7:] if title.startswith("Tab5 - ") else title
    html = PAGE_SHELL.replace("__TITLE__", _esc(title)).replace("__HEADING__", _esc(heading))
    html = html.replace("__BODY__", body)
    html = html.replace("__CSRF_TOKEN__", CSRF_TOKEN)
    # Chart.js (Optimierungs-Backlog Punkt 1) wird jetzt
    # LOKAL ausgeliefert (siehe "/static/chart.min.js"-Route) statt von
    # cdnjs.cloudflare.com - macht das Projekt offline-fähig UND spart auf
    # jeder Seite, die es gar nicht braucht (alle außer /sensors), einen
    # ~200KB-Download, der vorher unbedingt auf JEDER Seite mitgeladen
    # wurde, egal ob dort überhaupt ein <canvas> existierte.
    html = html.replace(
        "__CHART_JS_TAG__",
        '<script src="/static/chart.min.js?v=3"></script>' if needs_chart else "")
    for key in ("start", "sensors", "dashboard", "notes", "switches", "system"):
        html = html.replace("__NAV_%s__" % key.upper(), "active" if key == active else "")
    return html


# ---------------------------------------------------------------------------
# Sensor-Dashboard-Seite (Phase B) - Live-Sensorwerte,
# Zeitverlauf-Grafiken, IAQ-Kalibrierung UND alle Datenerfassungs-
# Einstellungen, umgezogen von der früheren Start-Seite. Anders als dort
# jetzt mit dynamisch VIELEN externen Quellen (0-2, siehe config.py
# room_sensor.external_sources, Phase A) statt fest einer einzigen
# hartcodierten "Extern (Core2-MiniDash)"-Linie.
# ---------------------------------------------------------------------------
def _sensors_page_html(cfg):
    return _shell("Tab5 - Sensor-Dashboard", _build_sensors_body(cfg), "sensors")


# ---------------------------------------------------------------------------
# Start-Seite (Phase B) - "Live-Spiegel" des aktuellen
# Tab5-Dashboard-Zustands: zeigt die Kachel-Anordnung (Position/Breite) der
# AKTUELL AKTIVEN Widgets, MIT echten Live-Werten für praktisch alle Typen:
# - Direkt aus main.py-Funktionen (schon vor Phase B vorhanden): climate,
#   air_quality, acoustic, acceleration, climate_ext, ha_entity, ha_switch,
#   env_sensor_mirror (nutzt dieselben Werte wie climate/acceleration).
# - Aus screens/widget_catalog.py::get_snapshot() (neu, siehe dort) für
#   ALLE Hintergrund-abgerufenen Typen (siehe _BACKGROUND_FETCHERS dort):
#   weather, news, crypto, stocks, quote, calendar, warnings,
#   air_quality_mirror, elbe_pegel, ews, defcon, server_status, pc_status.
# - Direkt aus der Config (kein Abruf nötig): compliments, todo.
# NICHT abgedeckt: clock (zeigt stattdessen die Browser-Uhrzeit, praktisch
# gleichwertig), logo (Bilddaten - eigener Endpunkt wäre nötig, siehe
# Optimierungs-Backlog).
# ---------------------------------------------------------------------------
# Typen, die aus get_widget_snapshot() (siehe main.py/widget_catalog.py)
# bedient werden, per data-id (Widget-id) statt data-type zugeordnet.
SNAPSHOT_TYPES = ("weather", "news", "crypto", "stocks", "quote", "calendar",
                   "warnings", "air_quality_mirror", "elbe_pegel", "ews",
                   "defcon", "server_status", "pc_status")
# Typen mit Live-Werten direkt aus main.py-Funktionen (kein Snapshot nötig).
MIRROR_DIRECT_TYPES = ("climate", "air_quality", "acoustic", "acceleration",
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
        elif wtype == "relay_pair":
            data_attrs += ' data-board="%d"' % w.get("board_index", 0)

        if wtype == "compliments":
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
        elif wtype == "relay_pair":
            labels = w.get("labels") or ["Relais 1", "Relais 2"]
            content = '<div class="mirror-value" data-relay="1">%s: lädt...</div><div class="mirror-value" data-relay="2">%s: lädt...</div>' % (
                _esc(labels[0] if len(labels) > 0 else "Relais 1"), _esc(labels[1] if len(labels) > 1 else "Relais 2"))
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
    body = body.replace("__ACTIVE_PROFILE_NAME__", _esc(active_profile.get("name", "Dashboard")))
    return _shell("Tab5 - %s" % active_profile.get("name", "Dashboard-Spiegel"), body, "start")


START_MIRROR_BODY = """
<div class="card">
  <h2>Was das Tab5 gerade anzeigt (__ACTIVE_PROFILE_NAME__)</h2>
  <div class="hint">Live-Spiegel des gerade AKTIVEN Dashboard-Profils - Position/Breite
  wie auf dem Gerät, nur aktive Kacheln, mit Live-Werten für praktisch
  alle Typen (Ausnahmen: Uhr zeigt die Browser-Zeit, Logo-Bilder noch
  nicht verdrahtet).
  Anderes Profil aktivieren, Einstellungen &amp; Layout bearbeiten: <a href="/dashboard">Dashboard-Editor</a>,
  Sensor-Grafiken &amp; -Einstellungen: <a href="/sensors">Sensor-Dashboard</a>.</div>
  __MIRROR_GRID__
</div>

<script>
window.PAGE_DATA = {snapshotTypes: __SNAPSHOT_TYPES_JSON__};
</script>
<script src="/static/start.js?v=6"></script>
"""


def _build_sensors_body(cfg):
    rs = cfg["room_sensor"]
    mode = rs.get("mode", "auto")
    iaq_mode = cfg.get("iaq", {}).get("baseline_mode", "fixed")
    offsets = rs.get("offsets", {})
    hub_on = bool(cfg.get("sensor_hub", {}).get("enabled"))
    external_sources = [s for s in rs.get("external_sources", [])[:MAX_EXTERNAL] if s.get("base_url") or hub_on]

    mode_options = "".join(_option(m, mode, label) for m, label in MODE_LABELS.items())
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
    body = body.replace("__MODE_OPTIONS__", mode_options)
    body = body.replace("__IAQ_MODE_OPTIONS__", iaq_mode_options)
    body = body.replace("__OFFSET_TEMP__", str(offsets.get("temp_c", 0.0)))
    body = body.replace("__OFFSET_HUMIDITY__", str(offsets.get("humidity", 0.0)))
    body = body.replace("__OFFSET_PRESSURE__", str(offsets.get("pressure_hpa", 0.0)))
    body = body.replace("__EXTERNAL_SOURCES_JSON__", external_sources_json)
    hc = cfg.get("cm4_hub", {}) or {}
    body = body.replace("__CM4_ENABLED_CHECKED__", "checked" if hc.get("enabled") else "")
    body = body.replace("__CM4_BASE_URL__", _esc(hc.get("base_url") or ""))
    body = body.replace("__CM4_POLL__", str(hc.get("poll_interval_s", 10)))
    al = dict(CM4_ALARM_DEFAULTS)
    al.update(hc.get("alarms") or {})
    for key, ph in (("beep", "BEEP"), ("offline", "OFFLINE"), ("noise", "NOISE"), ("motion", "MOTION")):
        body = body.replace("__CM4_AL_%s__" % ph, "checked" if al.get(key) else "")
    for key, ph in (("superheat_min_k", "SH_MIN"), ("superheat_max_k", "SH_MAX"), ("hp_max_bar", "HP_MAX"),
                    ("lp_min_bar", "LP_MIN"), ("repeat_min", "REPEAT")):
        body = body.replace("__CM4_AL_%s__" % ph, "%g" % float(al.get(key) or 0))
    for placeholder, value in ext_fields.items():
        body = body.replace(placeholder, value)
    return body


SENSORS_BODY = """
<nav class="section-nav">
  <a href="#live">Live-Werte</a><a href="#quellen">Quellen</a><a href="#kalibrierung">Kalibrierung</a><a href="#api">Daten-API</a>
</nav>

<h2 class="page-section" id="live">Live-Werte</h2>
<div class="card">
  <div id="live-local">lade...</div>
  <div id="live-external"></div>
  <h3 class="sub-head">CM4 SensorHub</h3>
  <div id="cm4-status">lade...</div>
</div>

<h2 class="page-section" id="quellen">Quellen</h2>
<div class="card">
  <h2>Externe Messgeräte (Extern 1-5)</h2>
  <div class="hint">NanoC6, Atom o.ä. mit <code>/api/status</code>. Sie erscheinen bei den Live-Werten und sind
  in Klima-, Luftqualitäts-, Diagramm- und Gauge-Kacheln als Quelle "Extern 1-5" wählbar.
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
      <tr>
        <td class="ext-num">3</td>
        <td><input type="text" id="ext3-name" value="__EXT3_NAME__"></td>
        <td><input type="text" id="ext3-base-url" value="__EXT3_BASE_URL__" placeholder="http://192.168.4.4"></td>
        <td class="ext-on"><input type="checkbox" id="ext3-enabled" __EXT3_ENABLED_CHECKED__ aria-label="Extern 3 aktiviert"></td>
      </tr>
      <tr>
        <td class="ext-num">4</td>
        <td><input type="text" id="ext4-name" value="__EXT4_NAME__"></td>
        <td><input type="text" id="ext4-base-url" value="__EXT4_BASE_URL__" placeholder="http://192.168.4.5"></td>
        <td class="ext-on"><input type="checkbox" id="ext4-enabled" __EXT4_ENABLED_CHECKED__ aria-label="Extern 4 aktiviert"></td>
      </tr>
      <tr>
        <td class="ext-num">5</td>
        <td><input type="text" id="ext5-name" value="__EXT5_NAME__"></td>
        <td><input type="text" id="ext5-base-url" value="__EXT5_BASE_URL__" placeholder="http://192.168.4.6"></td>
        <td class="ext-on"><input type="checkbox" id="ext5-enabled" __EXT5_ENABLED_CHECKED__ aria-label="Extern 5 aktiviert"></td>
      </tr>
    </tbody>
  </table>
  <button onclick="saveExternalSources()">Speichern</button>
  <div id="external-sources-save-status" class="save-status"></div>
</div>

<div class="card">
  <h2>CM4 SensorHub</h2>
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
  amber = Warnung) und piept beim Auftreten. Grenzwert 0 = diese Prüfung aus.</div>
  <div class="check-row">
    <label class="layout-checkbox"><input type="checkbox" id="cm4-al-beep" __CM4_AL_BEEP__>Ton</label>
    <label class="layout-checkbox"><input type="checkbox" id="cm4-al-offline" __CM4_AL_OFFLINE__>Hub offline</label>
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
</div>

<h2 class="page-section" id="kalibrierung">Kalibrierung</h2>
<div class="card">
  <h2>Tab5-Sensor (BME688)</h2>
  <div class="row">
    <div><label>Sensor-Modus</label><select id="mode-select">__MODE_OPTIONS__</select></div>
    <div><label>IAQ-Baseline</label><select id="iaq-mode-select">__IAQ_MODE_OPTIONS__</select></div>
  </div>
  <div class="hint">IAQ "Fest": einmalige Kalibrierung aus den ersten Messungen nach dem Boot.
  "Rollierend": die Baseline passt sich laufend an. "Beide gleichzeitig" (Sensor-Modus) zeigt lokalen
  und Remote-Sensor nebeneinander.</div>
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
  <h2>Differenzdruck (Extern 1 - Extern 2)</h2>
  <div id="dp-status">lade...</div>
  <label class="layout-checkbox"><input type="checkbox" id="dp-invert">Umkehren (Extern 2 - Extern 1)</label>
  <label>Nullpunkt (Pa)</label>
  <input type="number" step="0.01" id="dp-zero">
  <div class="hint">Nullabgleich: beide Sensoren nebeneinander legen (gleicher Luftdruck) und
  "Nullabgleich" drücken - der aktuelle Rohwert wird als Nullpunkt gespeichert. Das
  Differenzdruck-Widget zeigt den Wert mit diesem Nullpunkt, auch rückwirkend für den
  angezeigten Verlauf.</div>
  <div class="btn-row">
    <button onclick="extrasSave('dp-save-status')">Speichern</button>
    <button class="secondary" onclick="extrasPost('/api/diff-zero', {action: 'zero'}, 'dp-save-status')">Nullabgleich</button>
    <button class="secondary" onclick="extrasPost('/api/diff-zero', {action: 'reset'}, 'dp-save-status')">Zurücksetzen</button>
  </div>
  <div id="dp-save-status" class="save-status"></div>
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
  (Schema "core2-sensorhub.data/1"): Extern 1/2, Differenzdruck mit Nullabgleich, Mikrofon und
  Beschleunigung des Tab5 - z.B. für einen Tracker, der die Werte regelmäßig abholt. Long-Poll:
  <code>/api/data?since=&lt;seq&gt;&amp;wait=25</code> antwortet erst, wenn neue Messwerte da sind.</div>
  <label class="layout-checkbox"><input type="checkbox" id="api-public">/api/data ohne Web-UI-Passwort erlauben (nur Messwerte)</label>
  <div class="btn-row">
    <button onclick="extrasSave('api-save-status')">Speichern</button>
  </div>
  <div id="api-save-status" class="save-status"></div>
</div>

<div class="hint">Rohdaten: <a href="/api/data">Daten-API (JSON)</a> &middot; <a href="/api/status">Aktuelle Messwerte (JSON)</a> &middot; <a href="/api/all">Alle Daten (JSON)</a></div>

<script>
window.PAGE_DATA = {externalSources: __EXTERNAL_SOURCES_JSON__};
</script>
<script src="/static/sensors.js?v=11"></script>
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
            '<summary>RSS-Quellen &amp; Einstellungen</summary>'
            '<div class="hint">Bis zu 6 Quellen, rotiert bei jedem Refresh eine weiter.</div>'
            '%s'
            '<label>Max. Schlagzeilen pro Quelle</label>'
            '<input type="number" class="f-max-items" value="%s">'
            '</details>'
        ) % (rows_html, w.get("max_items", 5))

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
            '<div class="hint">"Extern 1"/"Extern 2" beziehen sich auf die unter '
            '<a href="/sensors">/sensors</a> konfigurierten externen '
            'BME688-Quellen, "SensorHub: ..." auf die Sensoren des CM4-SensorHubs (ebenfalls '
            'unter /sensors einzuschalten). Zeigt nur, was das Tab5 bereits im Arbeitsspeicher an Verlauf hat '
            '(bis zu 6 h) - kein zusätzlicher Netzwerk-Abruf.</div>'
            '</details>'
        ) % (sensor_options, metric_options, range_options)

    if wtype == "gauge":
        sensor_options = "".join(_option(k, w.get("sensor", "ext1"), v)
                                 for k, v in _chart_sensor_labels(w.get("sensor")).items())
        metric_options = _metric_options(GAUGE_METRIC_LABELS, w.get("metric", "pressure_bar"))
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
            'Den Namen (z.B. "Hochdruck") oben im Feld "Titel" eintragen. "Druck (bar)" kommt vom '
            '4-20-mA-Messgerät (in Vorbereitung); bis dahin zeigt das Gauge "--". Der Sensor ist eine der '
            'Quellen von <a href="/sensors">/sensors</a>.</div>'
            '</details>'
        ) % (sensor_options, metric_options, _esc(str(w.get("decimals", 1))),
             _num("scale_min", 0), _num("scale_max", 35), _opt("yellow_min"), _num("green_min", 5),
             _num("green_max", 25), _opt("yellow_max"),
             low_options, high_options)

    if wtype == "pressure_diff":
        # Fester Aufbau (immer Extern 1 vs. Extern 2, immer Liniendiagramm,
        # siehe screens/widget_catalog.py::_build_pressure_diff()) - kein
        # Sensor/Messgröße-Auswahlfeld nötig, anders als bei bar_chart/
        # line_chart oben.
        range_options = "".join(
            '<option value="%d" %s>%s</option>' % (
                seconds, "selected" if w.get("range_s", 3600) == seconds else "", label)
            for seconds, label in CHART_RANGE_OPTIONS
        )
        source_options = "".join(_option(k, w.get("source", "ext"), v) for k, v in PRESSURE_DIFF_SOURCE_LABELS.items())
        return (
            '<details class="widget-details" open>'
            '<summary>Quelle &amp; Zeitraum</summary>'
            '<div class="row">'
            '<div><label>Quelle</label><select class="f-diff-source">%s</select></div>'
            '<div><label>Zeitraum</label><select class="f-chart-range">%s</select></div>'
            '</div>'
            '<div class="hint">"Extern 1 - Extern 2": Differenzdruck in Pa mit dem '
            'Nullabgleich und der Umkehrung von <a href="/sensors">/sensors</a> '
            '&rarr; Differenzdruck (derselbe Wert wie dort). Ein neuer Nullabgleich gilt sofort für den '
            'ganzen angezeigten Zeitraum. "SensorHub": der Differenzdruck, den der CM4-SensorHub selbst '
            'berechnet (Sensoren, Nullabgleich und Umkehrung werden am Hub eingestellt). '
            'Verlauf aus dem Arbeitsspeicher (bis zu 6 h).</div>'
            '</details>'
        ) % (source_options, range_options)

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
        cfg = _cfg_ro()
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
            '<div class="hint">Tab5 = eigener BME688. "Extern 1-5" und der CM4-SensorHub werden unter '
            '<a href="/sensors">/sensors</a> eingerichtet. Titel leer lassen = Name der Quelle.</div>'
            '</details>'
        ) % (options, url_field)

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
        ) % (LOGO_BIN_MAX_W, LOGO_BIN_MAX_H, w.get("file", ""))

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
    # Diagramm-Widgets (Nutzerwunsch: über ein "+"-Menü hinzufügbar/
    # editierbar/löschbar) sind - wie ha_entity/ha_switch - beliebig
    # oft instanziierbar, statt eines festen Katalog-Eintrags mit
    # genau einer Instanz. Anders als bei HA-Kacheln kommt ihr
    # Sensor/Messgröße/Zeitraum aber über die normale Details-Sektion
    # (siehe _widget_details_html) - hier nur der frei editierbare
    # Titel in der Zeile selbst plus der (nicht änderbare) Diagrammtyp.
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

    if is_ha:
        type_options = "".join(_option(t, wtype, label) for t, label in HA_TYPE_LABELS.items())
        # Schalter/Anzeigen sind seit Phase C NUR
        # noch Home Assistant - Atom-Relais laufen über das eigene
        # "relay_pair"-Widget (siehe Zweig unten), kein Backend-
        # Auswahlfeld hier mehr nötig.
        label_field = (
            '<input type="text" class="title-input" value="%s" placeholder="Titel">'
            '<input type="text" class="entity-input" value="%s" placeholder="entity_id">'
            '<select class="type-select">%s</select>'
        ) % (_esc(w.get("title", "")), _esc(w.get("entity_id", "")), type_options)
    elif wtype == "relay_pair":
        # Ein Widget pro physischem Atom-Board mit ZWEI frei
        # beschriftbaren Relais (Phase C) -
        # "board_index" (welches der beiden Boards) ist fest und wird
        # hier nur angezeigt, nicht editiert - welches Board gemeint
        # ist, ergibt sich aus der Config, nicht aus dem Editor.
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
    widget_json = _esc(json.dumps({k: v for k, v in w.items() if k not in SECRET_WIDGET_KEYS}))
    # Reihenfolge in der Zeile (Nutzerwunsch): Titel, dann eine Spalte
    # mit "an"-Checkbox + Breiten-Auswahl darunter, dann das
    # Klick-Raster IMMER ganz rechts (margin-left:auto in CSS), zum
    # Schluss der Entfernen-Button bei HA-Kacheln.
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


# Vorlagen fürs Menü "+ Kachel hinzufügen": (Typ, Menü-Text, Gruppe, Start-Felder)
ADD_MENU = [
    ("climate", "Klima (Quelle wählbar)", "Sensoren", {"sensor": "internal"}),
    ("air_quality", "Luftqualitäts-Ampel (Quelle wählbar)", "Sensoren", {"sensor": "internal"}),
    ("line_chart", "Liniendiagramm", "Diagramme", {"sensor": "internal", "metric": "temp_c", "range_s": 3600}),
    ("bar_chart", "Balkendiagramm", "Diagramme", {"sensor": "internal", "metric": "temp_c", "range_s": 3600}),
    ("gauge", "Gauge (Zeigerinstrument)", "Diagramme",
     {"sensor": "ext1", "metric": "pressure_bar", "decimals": 1, "scale_min": 0, "scale_max": 35,
      "green_min": 5, "green_max": 25, "low_color": "blue", "high_color": "red"}),
    ("pressure_diff", "Differenzdruck-Verlauf", "Diagramme", {"source": "ext", "range_s": 3600}),
    ("hub_noise", "Lärmpegel", "CM4 SensorHub", {}),
    ("hub_motion", "Erschütterung", "CM4 SensorHub", {}),
    ("hub_cooling", "Kälteanlage", "CM4 SensorHub", {}),
    ("hub_energy", "Energie", "CM4 SensorHub", {}),
    ("hub_system", "Hub-Status", "CM4 SensorHub", {}),
    ("hub_diff", "Differenzdruck (Wert)", "CM4 SensorHub", {}),
    ("ha_entity", "Home-Assistant-Anzeige", "Home Assistant", {"entity_id": "", "title": ""}),
    ("ha_switch", "Home-Assistant-Schalter", "Home Assistant", {"entity_id": "", "title": ""}),
]


def _add_menu_html(grid, cfg):
    """Auswahlfeld + <template>-Vorlagen fürs Hinzufügen. Die Vorlagen
    entstehen mit derselben Funktion wie die vorhandenen Zeilen - neue und
    gespeicherte Kacheln sehen dadurch garantiert gleich aus."""
    groups = []
    templates = []
    current = None
    for wtype, label, group, fields in ADD_MENU:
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


def _dashboard_page_html(cfg, profile_id=None):
    profiles = cfg.get("screens", {}).get("dashboards", [])
    active_id = cfg.get("screens", {}).get("active_dashboard_id")
    profile_ids = [p.get("id") for p in profiles]
    if not profile_id or profile_id not in profile_ids:
        profile_id = active_id if active_id in profile_ids else (profile_ids[0] if profile_ids else None)
    profile = next((p for p in profiles if p.get("id") == profile_id),
                    {"id": "dashboard1", "name": "Dashboard 1", "grid": {"cols": 4, "rows": 3}, "widgets": []})
    grid = profile.get("grid", {"cols": 4, "rows": 3})

    # Reiter zum Umschalten, WELCHES der (genau 2) Profile gerade
    # bearbeitet wird (Multi-Dashboard-Feature) - das
    # gerade am Gerät AKTIVE Profil bekommt einen Stern, unabhängig davon,
    # welches man sich hier gerade ansieht/bearbeitet (beides kann
    # auseinanderfallen: man kann "Dashboard 2" bearbeiten, während am
    # Tab5 weiterhin "Dashboard 1" läuft).
    tabs_html = "".join(
        '<a class="profile-tab%s" href="/dashboard?profile=%s">%s%s</a>' % (
            " active" if p.get("id") == profile_id else "",
            _esc(p.get("id")), _esc(p.get("name", p.get("id"))),
            " \u2605" if p.get("id") == active_id else "")
        for p in profiles
    )
    activate_button_html = "" if profile_id == active_id else (
        '<button class="secondary" onclick="setActiveDashboard()">Als aktives Dashboard am Gerät verwenden</button>'
    )

    body = DASHBOARD_BODY.replace("__DASHBOARD_TABS__", tabs_html)
    body = body.replace("__PROFILE_NAME__", _esc(profile.get("name", profile_id)))
    body = body.replace("__ACTIVATE_BUTTON__", activate_button_html)
    body = body.replace("__DASHBOARD_LAYOUT_ROWS__", _dashboard_layout_rows_html(profile.get("widgets", []), grid, cfg))
    body = body.replace("__COLS__", str(grid["cols"]))
    body = body.replace("__ROWS__", str(grid["rows"]))
    body = body.replace("__PROFILE_ID_JSON__", _json_script(profile_id or "dashboard1"))
    body = body.replace("__ADD_MENU__", _add_menu_html(grid, cfg))
    sc = cfg.get("screens", {})
    body = body.replace("__PROFILE_ROTATE__", "checked" if profile.get("rotate", True) else "")
    body = body.replace("__DISP_SWIPE__", "checked" if sc.get("swipe", True) else "")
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

  <div class="preview-wrap">
    <div class="preview-title">Vorschau <span class="hint" id="preview-warning"></span></div>
    <div id="layout-preview" class="layout-preview" style="--cols:__COLS__;--rows:__ROWS__;"></div>
    <div class="hint">Antippen einer Kachel in der Vorschau springt zu ihren Einstellungen.
    Überlappende Kacheln sind rot markiert.</div>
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
    <summary>Dashboard-Wechsel am Tab5 (für alle Dashboards)</summary>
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
    <button type="button" class="secondary" onclick="saveDisplaySettings()">Wechsel-Einstellungen speichern</button>
    <div id="display-status" class="save-status"></div>
  </details>

  <div class="hint">Position, Größe und An/Aus wirken nach dem Speichern sofort, ohne Neustart.
  Unter "Details" bzw. "Quelle" einer Kachel stehen ihre Einstellungen (z.B. RSS-Quellen,
  Standort, Sensor).</div>
</div>

<script>
window.PAGE_DATA = {cols: __COLS__, rows: __ROWS__, profileId: __PROFILE_ID_JSON__};
</script>
<script src="/static/dashboard.js?v=16"></script>

"""


# ---------------------------------------------------------------------------
# System-Seite - WLAN (Status/Verbinden/Access Point) + Theme + Sprache.
# Ersetzt die frühere eigenständige /wifi-Seite und den früheren Tab5-
# Settings-Screen (siehe screens/settings.py-Historie - Theme/
# Sprache werden jetzt hier statt auf dem Tab5-Display selbst eingestellt).
# ---------------------------------------------------------------------------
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
            .replace("__NOTE_MAX__", str(MAX_TODO_ITEMS)))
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

<script src="/static/notes.js?v=4"></script>
"""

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
    if (!j.ok) { status.textContent = 'Fehler: ' + (j.msg || r.status); return; }
    var shown = j.name;
    input.value = shown;
    var h = document.getElementById('atom-title-' + idx);
    if (h) h.textContent = shown;
    document.querySelectorAll('[data-board-title="' + idx + '"]').forEach(function (el) { el.textContent = shown; });
    status.textContent = 'Gespeichert - Tab5 übernimmt den Namen in ca. 1s.';
  } catch (e) {
    status.textContent = 'Fehler: ' + e;
  }
}
</script>
<script src="/static/switches.js?v=4"></script>
"""


def _system_page_html(cfg):
    wifi_cfg = cfg.get("wifi", {})
    theme_options = "".join(_option(k, cfg.get("theme_mode", "dark"), v) for k, v in THEME_LABELS.items())
    lang_options = "".join(_option(k, cfg.get("language", "de"), v) for k, v in LANGUAGE_LABELS.items())

    body = SYSTEM_BODY.replace("__CURRENT_SSID__", _esc(wifi_cfg.get("ssid", "")))
    body = body.replace("__WEB_AUTH_STATE__",
                        "aktiv" if cfg.get("web_ui", {}).get("auth_hash") else "aus (jeder im Netzwerk hat Zugriff)")
    body = body.replace("__THEME_OPTIONS__", theme_options)
    body = body.replace("__LANG_OPTIONS__", lang_options)

    # WLED-Lichtsteuerung (Nutzerwunsch) - bis zu 4 Geräte, feste Anzahl
    # Formularfelder wie bei den externen Sensor-Quellen auf /sensors.
    wled_devices = (cfg.get("wled_lights", {}).get("devices") or [])
    for i in range(1, 5):
        dev = wled_devices[i - 1] if i - 1 < len(wled_devices) else {}
        body = body.replace("__WLED%d_BASE_URL__" % i, _esc(dev.get("base_url", "")))
        body = body.replace("__WLED%d_ENABLED_CHECKED__" % i, "checked" if dev.get("enabled") else "")

    return _shell("System", body, "system")


SYSTEM_BODY = """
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
      var label = d.verdict === 'ueberlastet' ? 'überlastet' : d.verdict;
      el.innerHTML = '<span class="pill ' + kind + '"><i>' + icon + '</i>' + escHtml(label) + '</span>' +
        '<div style="margin-top:10px;">' +
        '<div class="kv"><span>Verzögerung</span><span>Ø ' + d.lag_avg_ms + ' ms, max. ' + d.lag_max_ms + ' ms</span></div>' +
        '<div class="kv"><span>Stockungen</span><span>' + d.slow_ticks + '× über 100 ms, ' + d.very_slow_ticks + '× über 500 ms</span></div>' +
        '<div class="kv"><span>Freier Speicher</span><span>' + fmtKb(d.mem_free) + ' (Minimum ' + fmtKb(d.mem_free_min) + ')</span></div>' +
        '</div>' +
        (d.top && d.top.length ? '<h3>Größte Rechenzeit (letzte 60 s)</h3>' + d.top.map(function (t) {
          return '<div class="kv"><span>' + escHtml(t.name) + '</span><span>' + t.n + '×, gesamt ' +
            t.total_ms + ' ms, max. ' + t.max_ms + ' ms</span></div>';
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
        ', DNS ' + esc(w.dns) + ' (' + ((d.wlan.config || {}).ip_mode === 'static' ? 'statisch' : 'DHCP') + ')<br>' +
        '<b>LAN:</b> <span style="color:' + lanColor + '">' + esc(l.state) + '</span>' +
        (l.ip ? ', ' + esc(l.ip) : '') + (l.msg ? '<br><small>' + esc(l.msg) + '</small>' : '');
      var ap = (d.sensor_ap || {}).current || {};
      $('net-status').innerHTML += '<br><b>Access Point:</b> ' + (ap.active ? esc(ap.ssid) + ', ' + esc(ap.ip) +
        ', ' + esc(ap.stations) + ' Gerät(e)' : 'aus');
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
    } catch (e) { st.textContent = 'Fehler: ' + e; }
  };
  window.netReboot = function () {
    if (!confirm('Tab5 jetzt neu starten?')) { return; }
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
  <h2>UIFlow2 starten</h2>
  <div class="hint">Startet den Tab5 neu und zeigt das UIFlow2-Startmenü der Firmware (Netzwerk-Einrichtung,
  UIFlow2-Verbindung). Dieses Programm startet danach wieder: Wählst du im Menü "starten/weiter", läuft es
  gleich an; bleibst du im UIFlow2-Modus, startet es beim nächsten Neustart (Reset-Taste oder Strom aus/an)
  von selbst. Dieses Web-UI ist im UIFlow2-Modus nicht erreichbar. Wichtig: In UIFlow2 nur RUN benutzen, nicht
  DOWNLOAD - das würde die Startdatei main.py dieses Programms überschreiben.</div>
  <button class="secondary" onclick="startUiflowMode()">UIFlow2 starten</button>
  <div id="uiflow-status" class="save-status"></div>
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

<div class="card">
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

<div class="card">
  <h2>Darstellung</h2>
  <label>Theme</label>
  <select id="theme-select">__THEME_OPTIONS__</select>
  <label>Sprache</label>
  <select id="lang-select">__LANG_OPTIONS__</select>
  <div class="hint">Baut das Dashboard automatisch innerhalb ca. 1 Sekunde neu
  auf (Live-Reload, kein Neustart nötig). Klappt der Neuaufbau ausnahmsweise
  nicht, hilft "Tab5 neu starten" auf der Dashboard-Seite als Rückfalloption.</div>
  <button onclick="saveSystemSettings()">Speichern</button>
  <div id="system-save-status" class="save-status"></div>
</div>

<script src="/static/system.js?v=4"></script>
"""


def _match_atom_board_by_peer(writer):
    """Bestimmt, von WELCHEM der konfigurierten Atom-Boards ein "/api/sync"-
    Aufruf kam - anhand der Quell-IP der eingehenden Verbindung, da das
    Atom-Sync-Protokoll selbst keine Board-Kennung mitschickt (siehe
    "/api/sync"-Docstring oben). Peer-IP wird gegen den Host-Teil jeder
    konfigurierten atom_boards[i].base_url verglichen. Gibt None zurück,
    falls keine passt (z.B. unbekannter Absender, oder get_extra_info()
    liefert auf dieser Firmware nichts Brauchbares - siehe UNVERIFIZIERT-
    Hinweis oben) - der Aufrufer ignoriert den Sync dann sicherheitshalber,
    statt zu raten, welches Board gemeint war."""
    try:
        peer = writer.get_extra_info("peername")
        peer_ip = peer[0] if peer else None
    except Exception:
        peer_ip = None
    if not peer_ip or not get_atom_boards_cfg:
        return None
    for i, board in enumerate(get_atom_boards_cfg()):
        base_url = board.get("base_url", "")
        host = base_url.split("//")[-1].split(":")[0].split("/")[0]
        if host and host == peer_ip:
            return i
    return None


# UIFlow2-Startmenue (Knopf auf /system): setzt im NVS boot_option = 1 (siehe /flash/boot.py der
# Firmware: 0 = main.py direkt, 1 = Startmenue + Netzwerk-Einrichtung, 2 = nur Netzwerk) und legt
# einen Merker an; nach dem Neustart zeigt boot.py das UIFlow2-Startmenue, und das Startskript
# main.py (siehe tools/main_stub.py) stellt boot_option wieder auf 0 zurueck (einmalig).
UIFLOW_MARKER = "/flash/uiflow_modus"
UIFLOW_BOOT_OPTION_MENU = 1


def _set_uiflow_boot_option(value):
    import esp32
    nvs = esp32.NVS("uiflow")
    nvs.set_u8("boot_option", value)
    nvs.commit()
APP_FILES = ("/flash/app.mpy", "/flash/app.py")   # ohne diese Aufteilung kann main.py nichts ueberspringen


def _file_exists(path):
    try:
        _os.stat(path)
        return True
    except Exception:
        return False


async def _delayed_reboot():
    # Kurze Pause, damit _send() oben die HTTP-Antwort sicher noch über
    # die (dann gleich getrennte) Verbindung hinausschreiben kann, bevor
    # machine.reset() den kompletten Prozess sofort beendet.
    await asyncio.sleep(1)
    # Eine per config.request_save() vorgemerkte, aber noch nicht
    # geschriebene Änderung (Debounce, siehe config.py) darf durch einen
    # Neustart nicht verloren gehen - force=True erzwingt den Schreib-
    # vorgang JETZT, unabhängig von der sonst üblichen Wartezeit.
    if cfg_flush_pending is not None:
        try:
            cfg_flush_pending(force=True)
        except Exception as e:
            print("Web-UI: flush_pending() vor Neustart fehlgeschlagen:", e)
    # WLAN sauber abmelden: sonst haelt der Router die alte Sitzung noch fuer gueltig und
    # die erste Anmeldung nach dem Neustart stockt ~5 s (siehe wifi_manager.disconnect_cleanly).
    if wifi_mgr is not None and hasattr(wifi_mgr, "disconnect_cleanly"):
        try:
            wifi_mgr.disconnect_cleanly()
        except Exception as e:
            print("Web-UI: WLAN-Abmeldung vor Neustart fehlgeschlagen:", e)
    import machine
    machine.reset()


# Sicherheits-Header fuer JEDE Antwort: kein Einbetten in fremde Seiten
# (Clickjacking auf Reboot-/WLAN-Buttons), kein MIME-Sniffing, kein Referrer.
_SECURITY_HEADERS = ("X-Frame-Options: DENY\r\nX-Content-Type-Options: nosniff\r\n"
                     "Referrer-Policy: no-referrer\r\n")
# Content-Security-Policy fuer HTML-Seiten: nur eigene Ressourcen laden und nur
# an das eigene Geraet senden - ein eingeschleustes Skript kann so keine Daten
# an fremde Server schicken oder fremden Code nachladen. ('unsafe-inline' ist
# noetig, weil die Seiten kleine Inline-Skripte/onclick-Handler nutzen.)
_CSP_HEADER = ("Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; "
               "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
               "frame-ancestors 'none'; base-uri 'none'; form-action 'self'\r\n")


def _close_after(writer):
    """Diese Verbindung nach der aktuellen Antwort schließen (z.B. weil ein
    Request-Body nicht gelesen wurde und sonst als nächste Anfrage
    missverstanden würde)."""
    st = _conn_state.get(id(writer))
    if st is not None:
        st["close"] = True


def _conn_header(writer):
    """Connection-/Keep-Alive-Header passend zum Verbindungszustand."""
    st = _conn_state.get(id(writer))
    if st is None or st.get("close"):
        return "Connection: close\r\n"
    return "Connection: keep-alive\r\nKeep-Alive: timeout=%d, max=%d\r\n" % (
        KEEPALIVE_IDLE_S, max(1, MAX_REQUESTS_PER_CONN - st.get("n", 0)))


_req_t0 = {}   # id(writer) -> Beginn der Antwort-Berechnung (Auslastungs-Karte)


async def _send(writer, status, content_type, body, extra_headers=""):
    t0 = _req_t0.pop(id(writer), None)
    if isinstance(body, str):
        body = body.encode()
    if t0 is not None and perf is not None:
        # Nur die Rechenzeit der Antwort (Seite/JSON bauen), NICHT das
        # Warten auf Netzwerk oder langsame Browser
        perf.add("Web: Antwort berechnen", t0)
    head = "HTTP/1.1 {}\r\nContent-Type: {}\r\nContent-Length: {}\r\n{}".format(
        status, content_type, len(body), _conn_header(writer))
    head += _SECURITY_HEADERS + "Cache-Control: no-store\r\n" + extra_headers
    if content_type.startswith("text/html"):
        head += _CSP_HEADER
    writer.write((head + "\r\n").encode())
    writer.write(body)
    await writer.drain()


def _parse_multipart(body, content_type):
    """Sehr einfacher multipart/form-data-Parser (Optimierungs-Backlog
    Punkt 7) - dieser minimale HTTP-Server hatte bisher
    gar keine Multipart-Unterstützung, nur x-www-form-urlencoded/JSON.
    Reicht für einen simplen Datei-Upload mit ein paar Textfeldern, ist
    aber NICHT RFC-vollständig (z.B. keine verschachtelten Multipart-
    Teile, kein Base64/Quoted-Printable-Transfer-Encoding). Gibt
    {feldname: {"data": bytes, "filename": str-oder-None}} zurück."""
    marker = "boundary="
    idx = content_type.find(marker)
    if idx == -1:
        raise ValueError("Kein boundary in Content-Type gefunden")
    boundary = content_type[idx + len(marker):].strip().strip('"')
    delimiter = ("--" + boundary).encode()

    fields = {}
    # Body an den Boundary-Markern zerlegen - der ERSTE (vor dem ersten
    # Marker) und der LETZTE (nur "--\r\n" nach dem Schluss-Marker) Teil
    # sind leer/irrelevant und werden unten übersprungen.
    for part in body.split(delimiter):
        part = part.strip(b"\r\n")
        if not part or part == b"--":
            continue
        header_end = part.find(b"\r\n\r\n")
        if header_end == -1:
            continue
        # decode() OHNE Keyword-Argument aufgerufen (kein "errors=...") -
        # MicroPythons eingebaute decode()-Methode akzeptiert keine
        # Keyword-Argumente ("function doesn't take keyword arguments"),
        # anders als CPython. Multipart-Header sind ohnehin praktisch
        # immer reines ASCII, daher hier unproblematisch.
        header_block = part[:header_end].decode()
        data = part[header_end + 4:]
        name = None
        filename = None
        for line in header_block.split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                for piece in line.split(";"):
                    piece = piece.strip()
                    if piece.startswith("name="):
                        name = piece[5:].strip('"')
                    elif piece.startswith("filename="):
                        filename = piece[9:].strip('"')
        if name:
            fields[name] = {"data": data, "filename": filename}
    return fields


def _peer_ip(writer):
    try:
        peer = writer.get_extra_info("peername")
        return peer[0] if peer else "?"
    except Exception:
        return "?"


def _auth_configured():
    web = _cfg_ro().get("web_ui", {})
    return bool(web.get("auth_hash"))


def _auth_locked(ip):
    rec = _auth_fails.get(ip)
    if rec is None or _time is None:
        return False
    if _time.time() - rec[1] >= AUTH_LOCK_S:
        _auth_fails.pop(ip, None)
        return False
    return rec[0] >= AUTH_MAX_FAILS


def _auth_failed(ip):
    if _time is None:
        return
    now = _time.time()
    rec = _auth_fails.get(ip)
    if rec is None or now - rec[1] >= AUTH_LOCK_S:
        if len(_auth_fails) > 40:
            _auth_fails.clear()
        _auth_fails[ip] = [1, now]
    else:
        rec[0] += 1


def _auth_ok(headers):
    """True, wenn der Passwortschutz aus ist ODER gueltige Basic-Zugangsdaten
    (Benutzer "admin" + gesetztes Passwort) mitgeschickt wurden."""
    global _auth_cache
    web = _cfg_ro().get("web_ui", {})
    stored = web.get("auth_hash", "")
    if not stored:
        return True
    if _hashlib is None:
        return False  # Schutz ist gesetzt, kann aber nicht geprueft werden -> sicherheitshalber sperren
    header = headers.get("authorization", "")
    if not header.startswith("Basic "):
        return False
    if _auth_cache is not None and _auth_cache[0] == stored and _consteq(_auth_cache[1], header):
        return True  # gleiche Zugangsdaten wie zuletzt - nicht bei jedem Request neu hashen
    try:
        raw = _binascii.a2b_base64(header[6:].strip()).decode()
    except Exception:
        return False
    user, _sep, password = raw.partition(":")
    if user != AUTH_USER:
        return False
    if _consteq(_hash_password(web.get("auth_salt", ""), password), stored):
        _auth_cache = (stored, header)
        return True
    return False


def _cfg_ro():
    """Gecachte NUR-LESE-Config (siehe config.load_readonly) - fuer die haeufig
    gepollten Endpunkte; Fallback auf cfg_load(). Ergebnis NIE veraendern."""
    return (cfg_load_ro or cfg_load)()


_bg_token = 0


async def _bg_call(key, fn, timeout_s=20):
    """Fuehrt fn() in einem HINTERGRUND-Thread aus und wartet (async, ohne die
    Event-Loop zu blockieren) auf das Ergebnis. Frueher liefen z.B. Geocode-
    Suche (bis 12s), Home-Assistant-, Atom- und Historien-Abfragen direkt im
    Web-Handler und froren waehrenddessen das ganze Geraet (Display, Touch,
    Uhr) ein. Rueckgabe: (True, wert) oder (False, fehlertext)."""
    global _bg_token
    _bg_token += 1
    token = _bg_token

    def run():
        try:
            return {"t": token, "v": fn()}
        except Exception as e:
            return {"t": token, "err": str(e)}

    waited = 0.0
    while not fetch_worker.bg_submit(key, run):
        if waited >= timeout_s:
            return False, "Gerät ist gerade beschäftigt"
        await asyncio.sleep(0.1)
        waited += 0.1
    while waited < timeout_s:
        value, _seq = fetch_worker.bg_get(key)
        if isinstance(value, dict) and value.get("t") == token:
            if "err" in value:
                return False, value["err"]
            return True, value["v"]
        await asyncio.sleep(0.05)
        waited += 0.05
    return False, "Zeitüberschreitung"


async def _send_static(writer, filename, req_headers):
    """Statische Datei blockweise senden (statt die komplette Datei - z.B.
    Chart.js, ~200 KB - erst als String UND dann nochmal als Bytes in den RAM
    zu laden), mit ETag (Browser fragt nur nach, laedt bei unveraenderter
    Datei nichts neu) und optional vorkomprimierter .gz-Variante."""
    ext = filename[filename.rfind("."):] if "." in filename else ""
    content_type = STATIC_CONTENT_TYPES.get(ext, "application/octet-stream")
    path = STATIC_DIR + "/" + filename
    encoding = None
    try:
        if "gzip" in req_headers.get("accept-encoding", ""):
            _os.stat(path + ".gz")
            path += ".gz"
            encoding = "gzip"
    except Exception:
        pass
    try:
        st = _os.stat(path)
    except Exception:
        await _send(writer, "404 Not Found", "text/plain",
                     "%s nicht gefunden - bitte die Datei nach %s/%s hochladen "
                     "(siehe README)." % (filename, STATIC_DIR, filename))
        return
    size = st[6]
    etag = '"%x-%x"' % (size, st[8])
    common = ("ETag: %s\r\nCache-Control: no-cache\r\nVary: Accept-Encoding\r\n" % etag) + _SECURITY_HEADERS
    if req_headers.get("if-none-match") == etag:
        writer.write(("HTTP/1.1 304 Not Modified\r\n%sContent-Length: 0\r\n%s\r\n"
                      % (common, _conn_header(writer))).encode())
        await writer.drain()
        return
    head = "HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %d\r\n%s" % (content_type, size, common)
    if encoding:
        head += "Content-Encoding: %s\r\n" % encoding
    writer.write((head + _conn_header(writer) + "\r\n").encode())
    with open(path, "rb") as f:
        while True:
            chunk = f.read(2048)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()


def _api_data_public():
    try:
        return bool(cfg_load().get("sensor_hub", {}).get("api_data_public"))
    except Exception:
        return False


def _json_body(body):
    try:
        data = json.loads(body) if body else {}
    except ValueError:
        data = None
    return data if isinstance(data, dict) else None


def _clamp_num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return lo if v < lo else (hi if v > hi else v)


def _save_sensor_extras(data):
    """POST /sensor-extras/save (JSON): Differenzdruck (Umkehrung, Nullpunkt)
    und Mikrofon-Kalibrier-Offset. -> (ok, msg)."""
    if data is None:
        return False, "Ungültige Anfrage."
    cfg = cfg_load()
    hc = cfg.setdefault("sensor_hub", {})
    dc = hc.setdefault("diff", {})
    if "invert" in data:
        dc["invert"] = bool(data.get("invert"))
    if "zero_offset_pa" in data:
        dc["zero_offset_pa"] = round(_clamp_num(data.get("zero_offset_pa"), -5000, 5000, 0.0), 2)
    if "api_data_public" in data:
        hc["api_data_public"] = bool(data.get("api_data_public"))
    nc = hc.setdefault("noise", {})
    if "calibration_offset_db" in data:
        nc["calibration_offset_db"] = round(_clamp_num(data.get("calibration_offset_db"), 40, 160, 100.0), 1)
    cfg_save(cfg)
    _apply_mic_offset(nc.get("calibration_offset_db", 100.0))
    return True, "Gespeichert - wirkt sofort."


def _apply_mic_offset(offset):
    try:
        mic = get_mic_source() if get_mic_source else None
        if mic is not None:
            mic.cal_offset_db = float(offset)
    except Exception as e:
        print("Mikrofon-Offset nicht übernommen:", e)


def _net_block(fields, prefix):
    block = {"ip_mode": fields.get(prefix + "_ip_mode", "dhcp")}
    for k in ("ip", "netmask", "gateway", "dns"):
        block[k] = (fields.get(prefix + "_" + k) or "").strip()
    if not block["netmask"]:
        block["netmask"] = "255.255.255.0"
    return block


def _pin(value):
    """GPIO-Nummer aus dem Formular: -1 (nicht belegt) oder 0..54 (ESP32-P4)."""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    return v if -1 <= v <= 54 else None


def _save_network(fields):
    """POST /network/save: prüft und speichert die IP-Einstellungen für WLAN
    und LAN (config.json "network"). Wirkt nach einem Neustart."""
    if net_config is None:
        return False, "Netzwerk-Modul nicht verfügbar."
    wlan = _net_block(fields, "wlan")
    lan = _net_block(fields, "lan")
    lan["enabled"] = fields.get("lan_enabled") == "1"
    lan["prefer"] = fields.get("lan_prefer") == "1"
    for k in ("cs", "rst", "int"):
        pin = _pin(fields.get("lan_" + k, "-1"))
        if pin is None:
            return False, "LAN: ungültiger %s-Pin (erlaubt: -1 oder 0-54)." % k.upper()
        lan[k] = pin
    err = net_config.validate_ip_block(wlan, "WLAN")
    if not err and lan["enabled"]:
        err = net_config.validate_ip_block(lan, "LAN")
        if not err and lan["cs"] < 0:
            err = "LAN: bitte einen CS-Pin eintragen (oder LAN deaktivieren)."
        if not err:
            used = [lan[k] for k in ("cs", "rst", "int") if lan[k] >= 0]
            if len(used) != len(set(used)):
                err = "LAN: ein Pin ist doppelt vergeben."
    if not err and wlan["ip_mode"] == "static" and lan["enabled"] and lan["ip_mode"] == "static" \
            and wlan["ip"] == lan["ip"]:
        err = "WLAN und LAN dürfen nicht dieselbe statische IP haben."
    cfg = cfg_load()
    net = cfg.setdefault("network", {})
    old_ap = net.get("sensor_ap", {}) or {}
    ap = {"mode": fields.get("ap_mode", old_ap.get("mode", "off")),
          "ssid": (fields.get("ap_ssid") or old_ap.get("ssid") or "Tab5-AP").strip(),
          "password": fields.get("ap_password") or "",
          "channel": fields.get("ap_channel", old_ap.get("channel", 6))}
    if not err:
        err = net_config.validate_sensor_ap(ap, lan["enabled"], bool(old_ap.get("password")))
    if err:
        return False, err
    if not ap["password"]:
        ap["password"] = old_ap.get("password", "")
    try:
        ap["channel"] = int(ap["channel"])
    except (TypeError, ValueError):
        ap["channel"] = 6
    net["wlan"] = wlan
    net["lan"] = lan
    net["sensor_ap"] = ap
    cfg_save(cfg)
    print("Web-UI: Netzwerk-Einstellungen gespeichert (WLAN %s, LAN %s)"
          % (wlan["ip_mode"], ("an/" + lan["ip_mode"]) if lan["enabled"] else "aus"))
    msg = "Gespeichert - wirkt nach einem Neustart (Button \"Tab5 neu starten\" direkt daneben)."
    if wlan["ip_mode"] == "static":
        msg += " Das Web-UI ist danach unter http://%s erreichbar." % wlan["ip"]
    if ap["mode"] == "lan":
        msg += (" Danach kein Heim-WLAN mehr: Web-UI über die LAN-Adresse (Router) oder über den"
                " Access Point \"%s\" unter http://192.168.4.1." % ap["ssid"])
    return True, msg


async def _apply_wifi_change(ssid, password):
    """Auf ein neues WLAN wechseln. Speichert die neuen Zugangsdaten nur bei
    Erfolg; bei einem Fehlschlag stellt wifi_manager.try_sta_async() den
    Access Point wieder her, die bisherigen (gespeicherten) Zugangsdaten
    bleiben erhalten und main.py::wifi_watchdog_task() versucht sie spaeter
    erneut."""
    global wifi_change_in_progress
    wifi_change_in_progress = True
    try:
        ok = await wifi_mgr.try_sta_async(ssid, password)
        if ok:
            cfg = cfg_load()
            cfg.setdefault("wifi", {})["ssid"] = ssid
            cfg["wifi"]["password"] = password
            cfg_save(cfg)
            print("Web-UI: WLAN gewechselt zu", ssid)
            if net_config is not None:
                net_config.apply_wlan_ip(cfg)
                # connect_sta_async() schaltet den AP ab - Sensor-AP wieder an
                if net_config.sensor_ap_mode(cfg) == "always":
                    net_config.start_sensor_ap(cfg)
        else:
            print("Web-UI: Verbindung zu %r fehlgeschlagen - Access Point wiederhergestellt, "
                  "bisherige Zugangsdaten bleiben gespeichert." % ssid)
    except Exception as e:
        print("Web-UI: WLAN-Wechsel fehlgeschlagen:", e)
    finally:
        wifi_change_in_progress = False


async def _handle_client(reader, writer):
    """Eine TCP-Verbindung: bedient mehrere Anfragen hintereinander (HTTP
    Keep-Alive), bis der Client "Connection: close" sendet, die Verbindung
    KEEPALIVE_IDLE_S lang ungenutzt ist, MAX_REQUESTS_PER_CONN erreicht ist
    oder eine Antwort das Schließen verlangt (_close_after())."""
    global _active_conns
    _active_conns += 1
    # Über dem Limit: diese Verbindung trotzdem bedienen, aber nicht offen halten
    state = {"close": _active_conns > MAX_KEEPALIVE_CONNS, "n": 0}
    _conn_state[id(writer)] = state
    try:
        while state["n"] < MAX_REQUESTS_PER_CONN:
            timeout = REQUEST_LINE_TIMEOUT_S if state["n"] == 0 else KEEPALIVE_IDLE_S
            try:
                request_line = await asyncio.wait_for(reader.readline(), timeout)
            except asyncio.TimeoutError:
                break  # Leerlauf - Verbindung schließen
            if not request_line:
                break  # Client hat geschlossen
            if request_line in (b"\r\n", b"\n"):
                continue  # vereinzelte Leerzeile zwischen zwei Anfragen tolerieren
            state["n"] += 1
            if state["n"] >= MAX_REQUESTS_PER_CONN:
                state["close"] = True
            await _handle_request(reader, writer, request_line)
            if state["close"]:
                break
    except Exception as e:
        print("Web-UI-Verbindungsfehler:", e)
    finally:
        _active_conns -= 1
        _conn_state.pop(id(writer), None)
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def _handle_request(reader, writer, request_line):
    global last_request_time
    try:
        if _time is not None:
            last_request_time = _time.time()
        parts = request_line.decode().split()
        method, raw_path = parts[0], parts[1]
        version = parts[2].upper() if len(parts) > 2 else "HTTP/1.0"
        path, _, query = raw_path.partition("?")
        query_fields = _parse_qs(query) if query else {}

        headers = {}
        header_lines = 0
        while True:
            line = await asyncio.wait_for(reader.readline(), REQUEST_LINE_TIMEOUT_S)
            if line in (b"\r\n", b""):
                break
            header_lines += 1
            if header_lines > MAX_HEADER_LINES:
                _close_after(writer)  # Rest der Header ungelesen
                await _send(writer, "431 Request Header Fields Too Large", "text/plain", "Zu viele Header")
                return
            k, v = line.decode().split(":", 1)
            headers[k.strip().lower()] = v.strip()

        # Keep-Alive-Entscheidung für diese Anfrage: Client will schließen
        # (oder spricht HTTP/1.0 ohne Keep-Alive) -> nach der Antwort zu.
        conn_hdr = headers.get("connection", "").lower()
        if "close" in conn_hdr or (version == "HTTP/1.0" and "keep-alive" not in conn_hdr):
            _close_after(writer)
        # Ein Body, der unten NICHT gelesen wird (alles außer POST), würde
        # sonst als nächste Anfrage missverstanden -> dann Verbindung schließen.
        try:
            declared_len = int(headers.get("content-length", 0) or 0)
        except ValueError:
            declared_len = -1
        if method != "POST" and declared_len != 0:
            _close_after(writer)
        if headers.get("transfer-encoding"):
            _close_after(writer)  # chunked o.ä. wird nicht unterstützt

        # Optionaler Passwortschutz (siehe /system, "Web-UI-Passwortschutz"). Vor dem
        # Lesen des Bodys geprueft. /api/sync bleibt frei: das Atom-Board kann keine
        # Zugangsdaten senden (es aktualisiert nur die Anzeige, siehe dortige Route).
        if path != "/api/sync" and not (path == "/api/data" and method == "GET" and _api_data_public()):
            peer_ip = _peer_ip(writer)
            if _auth_locked(peer_ip):
                if declared_len != 0:
                    _close_after(writer)  # Antwort kommt vor dem Lesen des Bodys
                await _send(writer, "429 Too Many Requests", "text/plain",
                             "Zu viele Fehlversuche - bitte eine Minute warten.", "Retry-After: 60\r\n")
                return
            if not _auth_ok(headers):
                if declared_len != 0:
                    _close_after(writer)  # Antwort kommt vor dem Lesen des Bodys
                if headers.get("authorization"):
                    _auth_failed(peer_ip)
                await _send(writer, "401 Unauthorized", "text/plain", "Anmeldung erforderlich",
                             'WWW-Authenticate: Basic realm="Tab5"\r\n')
                return
            _auth_fails.pop(peer_ip, None)

        if path == "/api/upload-logo-bin" and method == "POST":
            # Fertig umgewandeltes Logo (im Browser erzeugt) - wird direkt in
            # die Datei gestreamt statt erst komplett in den RAM gelesen.
            await _receive_logo_bin(reader, writer, headers, query_fields)
            return

        body = b""
        if method == "POST":
            try:
                length = int(headers.get("content-length", 0))
            except ValueError:
                length = -1
            if length < 0:
                _close_after(writer)
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Ungültige Content-Length."}))
                return
            # Generelle Obergrenze für JEDEN POST-Body (Optimierungs-
            # Backlog Punkt 7 - der Anlass war der neue
            # PNG-Upload-Endpunkt, gilt aber sinnvollerweise für alle
            # POST-Routen: die meisten erwarten ohnehin nur ein paar KB
            # JSON/Formulardaten, ein PNG-Logo-Upload braucht großzügiger
            # Platz, aber auch nicht unbegrenzt).
            if length > MAX_POST_BODY_BYTES:
                _close_after(writer)  # Body bleibt ungelesen
                await _send(writer, "413 Payload Too Large", "application/json",
                             json.dumps({"ok": False, "msg": "Anfrage zu groß (max. %d KB)."
                                         % (MAX_POST_BODY_BYTES // 1024)}))
                return
            body = await asyncio.wait_for(reader.readexactly(length), BODY_TIMEOUT_S)

            # CSRF-Schutz (Optimierungs-Backlog Punkt 6) -
            # zentral hier für ALLE POST-Routen auf einmal, bevor der
            # Dispatch unten überhaupt beginnt. Der Header wird vom
            # PAGE_SHELL-fetch()-Patch automatisch mitgeschickt (siehe
            # dort) - fehlt er oder stimmt er nicht, kam der Request nicht
            # von einer selbst ausgelieferten Seite dieses Geräts.
            if not _consteq(headers.get("x-csrf-token"), CSRF_TOKEN):
                _close_after(writer)
                await _send(writer, "403 Forbidden", "application/json",
                             json.dumps({"ok": False, "msg": "Ungültiges oder fehlendes CSRF-Token - "
                                         "bitte die Seite neu laden und erneut versuchen."}))
                return
            # Zusaetzlich (Defense in Depth): schickt der Browser einen Origin-Header
            # (immer bei seitenuebergreifenden POSTs), muss er zu diesem Geraet passen.
            origin = headers.get("origin")
            if origin is not None and origin.split("://", 1)[-1] != headers.get("host", ""):
                _close_after(writer)
                await _send(writer, "403 Forbidden", "application/json",
                             json.dumps({"ok": False, "msg": "Ungültiger Origin."}))
                return

        if perf is not None:
            if len(_req_t0) > 16:
                _req_t0.clear()   # Antworten ohne _send() (z.B. statische Dateien)
            _req_t0[id(writer)] = perf.ticks_ms()
        if path == "/" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8", _start_page_html(cfg))

        elif path == "/sensors" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8", _sensors_page_html(cfg))

        elif path == "/dashboard" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8",
                         _dashboard_page_html(cfg, query_fields.get("profile")))

        elif path == "/notes" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8", _notes_page_html(cfg))

        elif path == "/notes/save" and method == "POST":
            try:
                payload = json.loads(body.decode())
                items = payload.get("items", [])
                # Nur "text"/"done" übernehmen, alles andere ignorieren -
                # verhindert, dass über diesen Endpunkt beliebige Felder
                # ins Widget geschmuggelt werden.
                clean_items = [
                    {"text": str(it.get("text", ""))[:200], "done": bool(it.get("done"))}
                    for it in items if isinstance(it, dict) and str(it.get("text", "")).strip()
                ]
            except Exception:
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Ungültige Daten"}))
                return
            if len(clean_items) > MAX_TODO_ITEMS:
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False,
                                         "msg": "Maximal %d Notizen möglich." % MAX_TODO_ITEMS}))
                return
            cfg = cfg_load()
            # Gleicher Bugfix wie in _notes_page_html() oben.
            widgets = _get_active_dashboard_widgets(cfg)
            todo_widget = next((w for w in widgets if w.get("id") == "todo"), None)
            if todo_widget is None:
                await _send(writer, "404 Not Found", "application/json",
                             json.dumps({"ok": False, "msg": "Notiz-Widget nicht gefunden"}))
                return
            todo_widget["items"] = clean_items
            cfg_save(cfg)
            if request_reload:
                request_reload()
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/switches" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8", _switches_page_html(cfg))

        elif path == "/system" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8", _system_page_html(cfg))

        elif path == "/wifi/connect" and method == "POST":
            fields = _parse_qs(body.decode())
            ssid = fields.get("ssid", "")
            password = fields.get("password", "")
            if ssid and wifi_mgr is not None:
                # Zugangsdaten werden erst NACH erfolgreicher Verbindung
                # gespeichert (siehe _apply_wifi_change) - frueher sofort:
                # ein Tippfehler ueberschrieb das funktionierende Netz und
                # das Geraet war danach nicht mehr erreichbar.
                asyncio.create_task(_apply_wifi_change(ssid, password))
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/wifi/ap" and method == "POST":
            if wifi_mgr is not None:
                wifi_mgr.start_ap()  # sofort, kein Warten nötig
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/api/system-info" and method == "GET":
            info = {"mem_free": get_mem_free() if get_mem_free else None}
            info.update(get_battery_info() if get_battery_info else {"percent": None, "voltage_mv": None})
            await _send(writer, "200 OK", "application/json", json.dumps(info))

        elif path == "/api/all" and method == "GET":
            # Alle gesammelten Informationen in EINEM Aufruf (Nutzerwunsch,
            # z.B. für eine KI-Auswertung) - siehe main.py::_get_api_all().
            try:
                info = get_api_all() if get_api_all else {"error": "nicht verdrahtet"}
            except Exception as e:
                info = {"error": str(e)}
            await _send(writer, "200 OK", "application/json", json.dumps(info))

        elif path == "/api/load" and method == "GET":
            info = get_load_info() if get_load_info else {}
            await _send(writer, "200 OK", "application/json", json.dumps(info or {}))

        elif path == "/api/data" and method == "GET":
            # Alle Messwerte im Format des Core2 SensorHub (api_data.py):
            # Extern 1/2, Differenzdruck, Mikrofon und Beschleunigung des Tab5.
            # Long-Poll: ?since=<seq>&wait=<s> (max. 30 s)
            if api_data is None:
                await _send(writer, "503 Service Unavailable", "application/json",
                             json.dumps({"ok": False, "msg": "nicht verdrahtet"}))
            else:
                if "since" in query_fields:
                    try:
                        since = int(query_fields["since"])
                        wait = float(query_fields.get("wait") or 25)
                    except ValueError:
                        since, wait = None, 0
                    if since is not None:
                        await api_data.wait_for_change(since, wait)
                await _send(writer, "200 OK", "application/json", json.dumps(api_data.build(cfg_load())))

        elif path == "/api/sensor-extras" and method == "GET":
            # /sensors -> Differenzdruck und Mikrofon: aktueller Stand + Einstellungen
            _c = cfg_load()
            _hub = _c.get("sensor_hub", {}) or {}
            try:
                dp = get_pressure_diff() if get_pressure_diff else {"ok": False, "msg": "nicht verdrahtet"}
            except Exception as e:
                dp = {"ok": False, "msg": str(e)}
            try:
                nz = dict(get_noise()) if get_noise else {}
            except Exception:
                nz = {}
            nz.pop("t_ms", None)
            await _send(writer, "200 OK", "application/json", json.dumps({
                "diff": dp, "noise": nz,
                "config": {"diff": _hub.get("diff", {}), "noise": _hub.get("noise", {}),
                           "api_data_public": bool(_hub.get("api_data_public"))}}))

        elif path == "/sensor-extras/save" and method == "POST":
            ok, msg = _save_sensor_extras(_json_body(body))
            await _send(writer, "200 OK" if ok else "400 Bad Request", "application/json",
                         json.dumps({"ok": ok, "msg": msg}))

        elif path == "/api/diff-zero" and method == "POST":
            data = _json_body(body) or {}
            cfg = cfg_load()
            dc = cfg.setdefault("sensor_hub", {}).setdefault("diff", {})
            if data.get("action") == "reset":
                dc["zero_offset_pa"] = 0.0
                ok, msg = True, "Nullabgleich zurückgesetzt."
            else:
                dp = get_pressure_diff() if get_pressure_diff else {}
                if dp.get("ok"):
                    # Nullpunkt = aktueller (ggf. umgekehrter) Rohwert -> Anzeige 0 Pa
                    dc["zero_offset_pa"] = dp["signed_raw_pa"]
                    ok, msg = True, "Nullpunkt auf %.2f Pa gesetzt." % dp["signed_raw_pa"]
                else:
                    ok, msg = False, dp.get("msg") or "Beide Sensoren müssen aktuelle Werte liefern."
            if ok:
                cfg_save(cfg)
            await _send(writer, "200 OK" if ok else "400 Bad Request", "application/json",
                         json.dumps({"ok": ok, "msg": msg, "zero_offset_pa": dc.get("zero_offset_pa")}))

        elif path == "/api/noise-calibrate" and method == "POST":
            data = _json_body(body) or {}
            mic = get_mic_source() if get_mic_source else None
            nz = get_noise() if get_noise else {}
            try:
                ref = float(data.get("reference_db"))
            except (TypeError, ValueError):
                ref = None
            if ref is None or not (20 <= ref <= 140):
                ok, msg = False, "Referenzpegel zwischen 20 und 140 dB angeben."
            elif mic is None or not nz.get("ok") or nz.get("db") is None:
                ok, msg = False, "Noch kein aktueller Mikrofon-Messwert - kurz warten."
            else:
                cfg = cfg_load()
                nc = cfg.setdefault("sensor_hub", {}).setdefault("noise", {})
                old = float(nc.get("calibration_offset_db", mic.cal_offset_db))
                new = round(max(40.0, min(160.0, old + (ref - nz["db"]))), 1)
                nc["calibration_offset_db"] = new
                cfg_save(cfg)
                _apply_mic_offset(new)
                ok, msg = True, "Offset von %.1f auf %.1f dB geändert." % (old, new)
            await _send(writer, "200 OK" if ok else "400 Bad Request", "application/json",
                         json.dumps({"ok": ok, "msg": msg}))

        elif path == "/api/noise-reset" and method == "POST":
            if reset_noise_peak is not None:
                reset_noise_peak()
            await _send(writer, "200 OK", "application/json",
                         json.dumps({"ok": True, "msg": "Spitzenwert zurückgesetzt."}))

        elif path == "/api/network-status" and method == "GET":
            if net_config is None:
                info = {"error": "nicht verdrahtet"}
            else:
                try:
                    info = net_config.network_status(cfg_load())
                except Exception as e:
                    info = {"error": str(e)}
            await _send(writer, "200 OK", "application/json", json.dumps(info))

        elif path == "/network/save" and method == "POST":
            ok, msg = _save_network(_parse_qs(body.decode()))
            await _send(writer, "200 OK" if ok else "400 Bad Request", "application/json",
                         json.dumps({"ok": ok, "msg": msg}))

        elif path == "/api/wifi-status" and method == "GET":
            status = wifi_mgr.status() if wifi_mgr is not None else {}
            await _send(writer, "200 OK", "application/json", json.dumps(status))

        elif path == "/system/web-password" and method == "POST":
            global _auth_cache
            fields = _parse_qs(body.decode())
            pw = fields.get("password", "")
            pw2 = fields.get("confirm", "")
            if pw != pw2:
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Die Passwörter stimmen nicht überein."}))
            elif pw and len(pw) < 8:
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Mindestens 8 Zeichen."}))
            elif pw and (_hashlib is None or _os is None):
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Auf dieser Firmware nicht verfügbar (hashlib/urandom fehlt)."}))
            else:
                cfg = cfg_load()
                web = cfg.setdefault("web_ui", {})
                if pw:
                    salt = _binascii.hexlify(_os.urandom(16)).decode()
                    web["auth_salt"] = salt
                    web["auth_hash"] = _hash_password(salt, pw)
                    msg = "Passwortschutz aktiv - beim nächsten Seitenaufruf Benutzer admin und dieses Passwort eingeben."
                else:
                    web["auth_salt"] = ""
                    web["auth_hash"] = ""
                    msg = "Passwortschutz ausgeschaltet."
                cfg_save(cfg)
                _auth_cache = None
                _auth_fails.clear()
                await _send(writer, "200 OK", "application/json", json.dumps({"ok": True, "msg": msg}))

        elif path == "/system/save" and method == "POST":
            fields = _parse_qs(body.decode())
            cfg = cfg_load()
            if fields.get("theme_mode") in THEME_LABELS:
                cfg["theme_mode"] = fields["theme_mode"]
            if fields.get("language") in LANGUAGE_LABELS:
                cfg["language"] = fields["language"]
            cfg_save(cfg)
            if request_reload:
                request_reload()
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/save" and method == "POST":
            fields = _parse_qs(body.decode())
            cfg = cfg_load()
            if fields.get("mode") in MODE_LABELS:
                cfg["room_sensor"]["mode"] = fields["mode"]
                if set_mode is not None:
                    set_mode(fields["mode"])
            if fields.get("iaq_baseline_mode") in IAQ_MODE_LABELS:
                cfg.setdefault("iaq", {})["baseline_mode"] = fields["iaq_baseline_mode"]
            cfg_save(cfg)
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/recalibrate" and method == "POST":
            if iaq_reset is not None:
                iaq_reset()
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/sensor-offsets/save" and method == "POST":
            fields = _parse_qs(body.decode())
            try:
                offsets = {
                    "temp_c": float(fields.get("temp_c", 0) or 0),
                    "humidity": float(fields.get("humidity", 0) or 0),
                    "pressure_hpa": float(fields.get("pressure_hpa", 0) or 0),
                }
            except ValueError:
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Ungültige Zahl"}))
                return
            if set_sensor_offsets is not None:
                set_sensor_offsets(offsets)
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/external-sources/save" and method == "POST":
            # Extern 1-5 (config.py "room_sensor.external_sources"). Wirkt ohne
            # Neustart: der Live-Reload ruft main.py::_refresh_external_sources()
            # auf, der Abfrage-Task übernimmt Änderungen ebenfalls selbst.
            fields = _parse_qs(body.decode())
            cfg = cfg_load()
            sources = []
            for i in range(1, MAX_EXTERNAL + 1):
                sources.append({
                    "name": fields.get("ext%d_name" % i) or ("Extern %d" % i),
                    "base_url": (fields.get("ext%d_base_url" % i) or "").strip(),
                    "enabled": fields.get("ext%d_enabled" % i) == "1",
                })
            cfg["room_sensor"]["external_sources"] = sources
            cfg_save(cfg)
            # main.py übernimmt die Quellen beim Neuaufbau (_refresh_external_sources)
            if request_reload:
                request_reload()
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/system/wled-lights" and method == "POST":
            # Bis zu 4 WLED-Geräte fürs "WLED-Lichtsteuerung"-Dashboard-
            # Widget (siehe config.py DEFAULTS "wled_lights" und
            # screens/widget_catalog.py::_build_wled_light()) - genau wie
            # bei /external-sources/save wirkt das NICHT sofort: main.py
            # liest wled_devices_cfg nur einmal beim Boot ein, daher hier
            # bewusst KEIN request_reload()-Aufruf (der SYSTEM_BODY-
            # Hinweistext weist auf den nötigen Neustart hin).
            fields = _parse_qs(body.decode())
            cfg = cfg_load()
            devices = []
            for i in (1, 2, 3, 4):
                devices.append({
                    # AUDIT-FIX: fehlendes "http://" wird jetzt schon beim
                    # Speichern ergänzt (siehe widget_sources._normalize_
                    # wled_base_url()-Docstring) - wer nur die reine IP
                    # eintippt, bekommt trotzdem ein funktionierendes Gerät
                    # gespeichert, statt dass fetch_wled_state()/
                    # set_wled_state() später an einer URL ohne Schema
                    # scheitern.
                    "base_url": widget_sources._normalize_wled_base_url(fields.get("wled%d_base_url" % i)),
                    "enabled": fields.get("wled%d_enabled" % i) == "1",
                })
            cfg.setdefault("wled_lights", {})["devices"] = devices
            cfg_save(cfg)
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/api/list-logos" and method == "GET":
            # Für die Logo-Verwaltung im Dashboard-Editor (Ergänzung zu
            # Optimierungs-Backlog Punkt 7) - zeigt alle
            # bereits hochgeladenen/umgewandelten .bin-Dateien, damit man
            # nicht mehr gebrauchte per "/api/delete-logo" wieder
            # loswerden kann (Flash-Speicher ist begrenzt).
            logos = []
            if _os is not None:
                try:
                    for name in _os.listdir(STATIC_DIR):
                        if name.endswith(".bin"):
                            try:
                                size = _os.stat(STATIC_DIR + "/" + name)[6]
                            except Exception:
                                size = None
                            logos.append({"name": name, "path": STATIC_DIR + "/" + name, "size": size})
                except Exception as e:
                    print("Web-UI: /api/list-logos - Verzeichnis konnte nicht gelesen werden:", e)
            await _send(writer, "200 OK", "application/json", json.dumps(logos))

        elif path == "/api/delete-logo" and method == "POST":
            fields = _parse_qs(body.decode())
            filename = fields.get("filename", "")
            # Nur .bin-Dateien (Logos) - sonst liesse sich z.B. csrf.js oder
            # style.css loeschen und das Web-UI unbenutzbar machen.
            if (not filename or "/" in filename or "\\" in filename or ".." in filename
                    or not filename.endswith(".bin")):
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Ungültiger Dateiname."}))
            else:
                try:
                    if _os is not None:
                        _os.remove(STATIC_DIR + "/" + filename)
                    await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))
                except Exception as e:
                    await _send(writer, "400 Bad Request", "application/json",
                                 json.dumps({"ok": False, "msg": "Löschen fehlgeschlagen: %s" % e}))

        elif path == "/api/upload-logo" and method == "POST":
            # Optimierungs-Backlog Punkt 7 - ersetzt
            # den bisherigen manuellen Weg (tools/png_to_lvgl.py lokal
            # laufen lassen, dann per mpremote hochladen) durch einen
            # direkten Browser-Upload. Ziel-Binärformat bestätigt aus
            # screens/widget_catalog.py::_build_logo() (siehe
            # png_convert.py-Modul-Docstring für Details).
            content_type = headers.get("content-type", "")
            if "multipart/form-data" not in content_type:
                await _send(writer, "400 Bad Request", "application/json",
                             json.dumps({"ok": False, "msg": "Erwartet multipart/form-data (Datei-Upload)."}))
            else:
                try:
                    fields = _parse_multipart(body, content_type)
                    file_field = fields.get("file")
                    if not file_field or not file_field["data"]:
                        raise ValueError("Keine Datei hochgeladen.")
                    filename_field = fields.get("filename")
                    filename = (filename_field["data"].decode().strip()
                                if filename_field and filename_field["data"] else "") or "logo1.bin"
                    # Auf den reinen Dateinamen reduzieren statt einen
                    # ggf. enthaltenen Pfad rundheraus abzulehnen - das
                    # Web-UI trägt nach einem erfolgreichen Upload den
                    # VOLLEN Pfad ins Dateifeld ein (siehe dashboard.js::
                    # uploadLogo()), ein erneuter Upload sendet diesen bei
                    # einem JS-Bug sonst versehentlich als "Dateinamen"
                    # mit - lieber automatisch auf den Dateinamen kürzen
                    # als mit einer verwirrenden Fehlermeldung abbrechen.
                    # ".." bleibt verboten (echter Pfad-Ausbruchsversuch,
                    # kein normaler Anwendungsfall).
                    filename = _safe_logo_basename(filename)
                    if filename is None:
                        raise ValueError("Ungültiger Dateiname (erlaubt: Buchstaben, Ziffern, _ und -, max. 32 Zeichen).")
                    filename += ".bin"
                    png_data = file_field["data"]
                    save_path = STATIC_DIR + "/" + filename

                    def _convert_and_save():
                        # Laeuft im Hintergrund-Thread: die Umwandlung ist reine
                        # Python-Pixelarithmetik (bis 180.000 Pixel) und blockierte
                        # frueher mehrere Sekunden lang die ganze Oberflaeche.
                        converted = png_convert.convert(png_data)
                        with open(save_path, "wb") as f:
                            f.write(converted)
                        return save_path

                    ok, res = await _bg_call("png_convert", _convert_and_save, timeout_s=60)
                    fetch_worker.bg_clear("png_convert")  # keine ~0,5 MB im Cache behalten
                    if not ok:
                        raise ValueError(res)
                    await _send(writer, "200 OK", "application/json",
                                 json.dumps({"ok": True, "path": save_path}))
                except Exception as e:
                    await _send(writer, "400 Bad Request", "application/json",
                                 json.dumps({"ok": False, "msg": str(e)}))

        elif path == "/layout/dashboard/save" and method == "POST":
            # Multi-Dashboard-Feature - Body ist jetzt
            # ein JSON-OBJEKT {"profile_id", "name", "widgets"} statt
            # einer nackten Liste, damit klar ist, FÜR WELCHES der
            # (genau 2) Profile gespeichert wird. Löst nur dann einen
            # Live-Reload aus, wenn das gespeicherte Profil auch das
            # gerade AKTIVE ist - sonst würde man z.B. beim Umbauen von
            # "Dashboard 2" fürs Zuhause jedes Mal unnötig einen Reload
            # auf dem gerade laufenden "Dashboard 1" auslösen.
            try:
                payload = json.loads(body.decode())
                profile_id = payload["profile_id"]
                widgets = payload["widgets"]
                name = payload.get("name")
            except Exception:
                payload = None
            if not payload or not isinstance(widgets, list):
                await _send(writer, "400 Bad Request", "application/json", json.dumps({"ok": False}))
            else:
                cfg = cfg_load()
                profiles = cfg.setdefault("screens", {}).setdefault("dashboards", [])
                profile = next((p for p in profiles if p.get("id") == profile_id), None)
                if profile is None:
                    await _send(writer, "404 Not Found", "application/json",
                                 json.dumps({"ok": False, "msg": "Unbekanntes Profil."}))
                else:
                    # Geheime Felder kommen nie im Browser an (siehe SECRET_WIDGET_KEYS):
                    # fehlt ein solcher Schluessel im gesendeten Widget, den
                    # gespeicherten Wert behalten. (Ein leerer String loescht ihn.)
                    widgets = [w for w in widgets if isinstance(w, dict)]
                    old_by_id = {ow.get("id"): ow for ow in profile.get("widgets", []) if isinstance(ow, dict)}
                    for w in widgets:
                        old = old_by_id.get(w.get("id"))
                        if old:
                            for k in SECRET_WIDGET_KEYS:
                                if k not in w and k in old:
                                    w[k] = old[k]
                    profile["widgets"] = widgets
                    if "rotate" in payload:
                        profile["rotate"] = bool(payload.get("rotate"))
                    name = str(name).strip()[:40] if name else ""
                    if name:
                        profile["name"] = name
                    cfg_save(cfg)
                    if request_reload and profile_id == cfg["screens"].get("active_dashboard_id"):
                        request_reload()
                    await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/dashboard/display-settings" and method == "POST":
            # Wischen + automatischer Wechsel (config.py screens.swipe/
            # auto_rotate_s/auto_rotate_pause_s) - main.py liest das laufend
            # aus dem Cache, kein Neuaufbau nötig.
            try:
                data = json.loads(body.decode())
            except Exception:
                data = None
            if not isinstance(data, dict):
                await _send(writer, "400 Bad Request", "application/json", json.dumps({"ok": False}))
            else:
                cfg = cfg_load()
                sc = cfg.setdefault("screens", {})
                sc["swipe"] = bool(data.get("swipe", True))

                def _secs(v, default, lo):
                    try:
                        v = int(float(v))
                    except (TypeError, ValueError):
                        return default
                    return 0 if v <= 0 else max(lo, min(3600, v))
                sc["auto_rotate_s"] = _secs(data.get("auto_rotate_s"), 0, 5)
                sc["auto_rotate_pause_s"] = _secs(data.get("auto_rotate_pause_s"), 60, 0)
                cfg_save(cfg)
                await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/dashboard/set-active" and method == "POST":
            # Umschalten, welches Profil am GERÄT angezeigt wird, direkt
            # aus dem Web-UI heraus (zusätzlich zum Burger-Menü-Button am
            # Tab5 selbst - Nutzerwunsch).
            fields = _parse_qs(body.decode())
            profile_id = fields.get("profile_id", "")
            cfg = cfg_load()
            profiles = cfg.get("screens", {}).get("dashboards", [])
            if profile_id not in [p.get("id") for p in profiles]:
                await _send(writer, "404 Not Found", "application/json",
                             json.dumps({"ok": False, "msg": "Unbekanntes Profil."}))
            else:
                cfg["screens"]["active_dashboard_id"] = profile_id
                cfg_save(cfg)
                if request_reload:
                    request_reload()
                await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/api/status" and method == "GET":
            state = get_state() if get_state else {}
            await _send(writer, "200 OK", "application/json", json.dumps(state))

        elif path == "/api/ha-states" and method == "GET":
            cfg = _cfg_ro()
            # Bugfix (Multi-Dashboard-Feature) - suchte vorher nach der
            # nicht mehr existierenden Einzel-Dashboard-Struktur, fand
            # dadurch NIE ha_entity/ha_switch-Widgets, der Live-Spiegel
            # zeigte deren Werte deshalb nie an.
            entity_ids = [w["entity_id"] for w in _get_active_dashboard_widgets(cfg)
                          if "entity_id" in w]
            if get_ha_states and entity_ids:
                # Aus dem Hintergrund-Cache (alle 15s frisch) statt bei jedem
                # Browser-Poll (alle 5s pro Tab) synchron HA zu befragen.
                states, _seq = fetch_worker.submit_cached(
                    "ha_states_web", lambda: get_ha_states(entity_ids), 15)
                states = states or {}
            else:
                states = {}
            await _send(writer, "200 OK", "application/json", json.dumps(states))

        elif path.startswith("/api/atom-status/") and method == "GET":
            # Phase C: zwei unabhängige Boards statt
            # einem - Board-Index jetzt Teil des Pfads.
            try:
                board_index = int(path.rsplit("/", 1)[-1])
            except ValueError:
                board_index = -1
            if atom_get_status:
                # Gleicher Cache-Key wie das Dashboard (screens/dashboard.py) - ein
                # einziger Abruf alle 15s bedient Display UND alle offenen Browser-Tabs.
                status, _seq = fetch_worker.submit_cached(
                    "atom_status:%d" % board_index, lambda: atom_get_status(board_index), 15)
                if status is None:
                    status = {"ok": False, "msg": "wird geladen..."}
            else:
                status = {"ok": False, "msg": "nicht verdrahtet"}
            await _send(writer, "200 OK", "application/json", json.dumps(status))

        elif path.startswith("/static/") and method == "GET":
            # Ein GENERISCHER Handler für ALLE statischen Dateien
            # (Optimierungs-Backlog Punkte 1 und 5/7) -
            # Chart.js, das gemeinsame Stylesheet und alle pro Seite
            # ausgelagerten .js-Dateien liegen alle einfach als normale
            # Dateien auf dem Flash (siehe STATIC_DIR) statt im Python-
            # Quellcode eingebettet zu sein, und alle brauchen dieselbe,
            # simple "Datei lesen und ausliefern"-Logik - ein einzelner
            # Handler statt einer eigenen elif-Zeile pro Datei.
            filename = path[len("/static/"):]
            if not filename or "/" in filename or ".." in filename:
                # Rudimentärer Schutz gegen Pfad-Ausbruch (z.B.
                # "/static/../config.json") - dieser Server hat sonst
                # keinerlei Zugriffskontrolle auf Dateipfade.
                await _send(writer, "400 Bad Request", "text/plain", "Ungültiger Dateiname")
            else:
                await _send_static(writer, filename, headers)

        elif path == "/api/widget-snapshot" and method == "GET":
            # Für den Live-Spiegel auf "/" (Phase B) - siehe
            # get_widget_snapshot-Docstring oben.
            snapshot = get_widget_snapshot() if get_widget_snapshot else {}
            await _send(writer, "200 OK", "application/json", json.dumps(snapshot))

        elif path == "/api/cm4-hub-status" and method == "GET":
            # CM4 SensorHub (cm4_hub.py) - letzter Stand des Hintergrund-
            # Tasks, kein Live-Abruf.
            state = cm4_hub.status_for_api() if cm4_hub is not None else {"enabled": False, "msg": "nicht geladen"}
            await _send(writer, "200 OK", "application/json", json.dumps(state))

        elif path == "/cm4-hub/save" and method == "POST":
            try:
                data = json.loads(body.decode())
            except Exception:
                data = None
            if not isinstance(data, dict):
                await _send(writer, "400 Bad Request", "application/json", json.dumps({"ok": False}))
            else:
                cfg = cfg_load()
                hc = cfg.setdefault("cm4_hub", {})
                hc["enabled"] = bool(data.get("enabled"))
                hc["base_url"] = str(data.get("base_url") or "").strip()[:200]
                try:
                    hc["poll_interval_s"] = max(3, min(300, int(data.get("poll_interval_s") or 10)))
                except (TypeError, ValueError):
                    hc["poll_interval_s"] = 10
                if isinstance(data.get("alarms"), dict):
                    al = dict(CM4_ALARM_DEFAULTS)
                    al.update(hc.get("alarms") or {})
                    for key, default in CM4_ALARM_DEFAULTS.items():
                        if key not in data["alarms"]:
                            continue
                        v = data["alarms"][key]
                        if isinstance(default, bool):
                            al[key] = bool(v)
                        else:
                            try:
                                al[key] = max(0.0, min(1000.0, float(v or 0)))
                            except (TypeError, ValueError):
                                pass
                    hc["alarms"] = al
                cfg_save(cfg)
                await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/api/external-sensors-status" and method == "GET":
            # Für die /sensors-Seite (Phase B) - im Unterschied zu
            # /api/climate-ext-status HIER kein Live-Abruf, sondern die
            # zuletzt vom Hintergrund-Task geholten Werte (siehe
            # get_external_sensors_state-Docstring oben) - blockiert
            # diese Anfrage nie, egal wie langsam/unerreichbar eine
            # externe Quelle gerade ist.
            state = get_external_sensors_state() if get_external_sensors_state else []
            await _send(writer, "200 OK", "application/json", json.dumps(state))

        elif path == "/api/climate-ext-status" and method == "GET":
            # Für die Start-Seite (Live-Werte + Grafiken) - fragt das
            # externe Gerät (siehe widget_sources.py::fetch_climate_ext(),
            # z.B. Core2-MiniDash) frisch ab, unabhängig vom (selteneren)
            # Abruf-Takt des Dashboard-Widgets selbst.
            cfg = _cfg_ro()
            # Bugfix (Multi-Dashboard-Feature) - suchte vorher nach der
            # nicht mehr existierenden Einzel-Dashboard-Struktur, fand
            # dadurch NIE das climate_ext-Widget, der Live-Spiegel zeigte
            # dessen Werte deshalb nie an (immer "kein Widget konfiguriert").
            widgets = _get_active_dashboard_widgets(cfg)
            climate_ext_widget = next((w for w in widgets if w.get("type") == "climate_ext" or (
                w.get("type") == "climate" and w.get("sensor") == "url")), None)
            if climate_ext_widget is None:
                status = {"ok": False, "msg": "Kein Raumklima-Extern-Widget konfiguriert"}
            else:
                status, _seq = fetch_worker.submit_cached(
                    "climate_ext_web", lambda: widget_sources.fetch_climate_ext(climate_ext_widget), 10)
                if status is None:
                    status = {"ok": False, "msg": "wird geladen..."}
            await _send(writer, "200 OK", "application/json", json.dumps(status))

        elif path.startswith("/api/atom-toggle/") and method == "POST":
            # Phase C: Pfad jetzt "/api/atom-toggle/<board_index>/<relay_id>"
            # statt nur "/api/atom-toggle/<relay_id>".
            parts_of_path = path.split("/")
            try:
                board_index = int(parts_of_path[-2])
                relay_id = int(parts_of_path[-1])
            except (ValueError, IndexError):
                board_index, relay_id = -1, 0
            if relay_id and atom_toggle:
                ok, result = await _bg_call("web_atom_toggle:%d" % board_index,
                                             lambda: atom_toggle(board_index, relay_id))
                if not ok:
                    result = {"ok": False, "msg": result}
                fetch_worker.bg_expire("atom_status:%d" % board_index)
            else:
                result = {"ok": False, "msg": "nicht verdrahtet"}
            await _send(writer, "200 OK", "application/json", json.dumps(result))

        elif path == "/atom/save" and method == "POST":
            # Phase C: EIN Board pro Aufruf, per "board_index"-Formularfeld
            # unterschieden (siehe SWITCHES_BODY-JS - zwei getrennte
            # Verbindungs-Blöcke rufen dieselbe Route mit unterschiedlichem
            # board_index auf).
            fields = _parse_qs(body.decode())
            cfg = cfg_load()
            try:
                board_index = int(fields.get("board_index", 0))
            except ValueError:
                board_index = 0
            boards = cfg.setdefault("atom_boards", [])
            while len(boards) <= board_index:
                boards.append({"name": "Atom-Switch-%d" % (len(boards) + 1), "base_url": "", "enabled": False})
            boards[board_index]["enabled"] = fields.get("enabled") == "1"
            if "base_url" in fields:
                boards[board_index]["base_url"] = fields["base_url"]
            cfg_save(cfg)
            if request_reload:
                request_reload()
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/atom/rename" and method == "POST":
            # Nutzerwunsch: Atom-Switch 1/2 im Web-UI umbenennen. Eigene
            # Route statt /atom/save, weil /atom/save "enabled" immer aus
            # dem Formular übernimmt (fehlt es, wäre das Board danach aus).
            # Leerer Name = zurück auf den Standardnamen "Atom-Switch-N".
            fields = _parse_qs(body.decode())
            cfg = cfg_load()
            try:
                board_index = int(fields.get("board_index", 0))
            except ValueError:
                board_index = -1
            if not (0 <= board_index < 8):
                await _send(writer, "400 Bad Request", "application/json",
                            json.dumps({"ok": False, "msg": "Ungültiger Board-Index"}))
            else:
                name = " ".join((fields.get("name") or "").split())[:ATOM_NAME_MAX_LEN]
                boards = cfg.setdefault("atom_boards", [])
                while len(boards) <= board_index:
                    boards.append({"name": "Atom-Switch-%d" % (len(boards) + 1), "base_url": "", "enabled": False})
                boards[board_index]["name"] = name or ("Atom-Switch-%d" % (board_index + 1))
                cfg_save(cfg)
                if request_reload:
                    request_reload()
                await _send(writer, "200 OK", "application/json",
                            json.dumps({"ok": True, "name": boards[board_index]["name"]}))

        elif path == "/api/sync" and method == "GET":
            # Vom gepairten Atom-Relais-Board aufgerufen, wenn SICH DORT
            # lokal etwas geändert hat (Taster-Klick oder Atom-eigenes
            # Web-UI) - siehe atom_client.py-Docstring und die
            # sync_client.py::notify_partner()-Logik im Atom-Projekt
            # ("GET /api/sync?relay=<1|2>&state=<0|1>" an "partner_ip",
            # die dort auf DIESES Tab5 zeigen muss). Aktualisiert NUR die
            # Anzeige - löst KEINEN erneuten toggle() aus, sonst würden
            # sich Atom und Tab5 gegenseitig endlos hin- und herschalten.
            #
            # PHASE C: Mit ZWEI Boards verrät die
            # Anfrage selbst NICHT, von welchem der beiden sie kommt (das
            # Sync-Protokoll kennt kein Board-Feld) - daher wird die
            # QUELL-IP der eingehenden Verbindung gegen die konfigurierten
            # "atom_boards[i].base_url"-Hosts abgeglichen (siehe
            # _match_atom_board_by_peer() unten). UNVERIFIZIERT, ob
            # get_extra_info("peername") auf dieser MicroPython-
            # Portierung zuverlässig funktioniert - bitte auf Hardware
            # testen (z.B. beide Boards kurz nacheinander am physischen
            # Taster betätigen und prüfen, ob jeweils der RICHTIGE
            # Schalter im Dashboard reagiert).
            try:
                relay_id = int(query_fields.get("relay", 0))
                is_on = query_fields.get("state") == "1"
            except ValueError:
                relay_id, is_on = 0, False
            board_index = _match_atom_board_by_peer(writer)
            if relay_id and board_index is not None and relay_set_from_partner is not None:
                relay_set_from_partner(board_index, relay_id, is_on)
            await _send(writer, "200 OK", "text/plain", "OK")

        elif path == "/api/geocode" and method == "GET":
            # Standortsuche fürs Wetter-/Luftqualität-Widget im /dashboard-
            # Editor (siehe widget_sources.py::geocode_search, Open-Meteo).
            q = query_fields.get("q", "")
            results = []
            if q:
                ok, res = await _bg_call("geocode", lambda: widget_sources.geocode_search(q))
                if ok:
                    results = res
                else:
                    print("Geocode-Suche fehlgeschlagen:", res)
            await _send(writer, "200 OK", "application/json", json.dumps({"results": results}))

        elif path == "/api/ags-search" and method == "GET":
            # Regionalschlüssel-Suche fürs Warnungen-Widget im /dashboard-
            # Editor (siehe widget_sources.py::ags_search, openplzapi.org).
            q = query_fields.get("q", "")
            results = []
            if q:
                ok, res = await _bg_call("ags_search", lambda: widget_sources.ags_search(q))
                if ok:
                    results = res
                else:
                    print("ARS-Suche fehlgeschlagen:", res)
            await _send(writer, "200 OK", "application/json", json.dumps({"results": results}))

        elif path == "/system/uiflow-mode" and method == "POST":
            if not any(_file_exists(f) for f in APP_FILES):
                await _send(writer, "400 Bad Request", "application/json", json.dumps({
                    "ok": False, "msg": "Nicht verfügbar: main.py ist nicht in Startskript + app aufgeteilt "
                                        "(siehe tools/main_stub.py bzw. tools/build_mpy.sh)."}))
            else:
                try:
                    with open(UIFLOW_MARKER, "w") as f:
                        f.write("1")
                    try:
                        _set_uiflow_boot_option(UIFLOW_BOOT_OPTION_MENU)
                    except Exception:
                        try:
                            _os.remove(UIFLOW_MARKER)   # ohne gesetzte boot_option waere der Merker sinnlos
                        except Exception:
                            pass
                        raise
                except Exception as e:
                    await _send(writer, "500 Internal Server Error", "application/json",
                                 json.dumps({"ok": False, "msg": "UIFlow2-Startmenü konnte nicht vorbereitet werden: %s" % e}))
                else:
                    print("Web-UI: UIFlow2-Startmenü angefordert - Neustart...")
                    _close_after(writer)
                    await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))
                    asyncio.create_task(_delayed_reboot())

        elif path == "/system/reboot" and method == "POST":
            # Antwort ZUERST verschicken, dann erst neu starten (siehe
            # _delayed_reboot) - sonst bekäme der Browser gar keine
            # Bestätigung mehr, da machine.reset() sofort alles beendet.
            print("Web-UI: Neustart angefordert...")
            _close_after(writer)
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))
            asyncio.create_task(_delayed_reboot())

        else:
            await _send(writer, "404 Not Found", "text/plain", "Not found")

    except asyncio.TimeoutError:
        # Header/Body kamen nicht rechtzeitig - Verbindung schließen
        _close_after(writer)
    except Exception as e:
        print("Web-UI-Fehler:", e)
        _close_after(writer)  # Zustand unklar - lieber neu verbinden lassen


async def run(port=80):
    # Diagnose-Print VOR start_server(): damit im Log sichtbar wird, ob der
    # Task überhaupt anläuft, oder ob start_server() selbst hängt (z.B.
    # OSError: EADDRINUSE-Fall aus dem Handoff/Runbook - Port von einem
    # vorherigen main.py-Lauf noch belegt, weil nur ein Python-`reset`
    # statt eines echten Kabel-raus/rein-Power-Cycles gemacht wurde; der
    # darunterliegende lwIP-Netzwerk-Stack wird von einem reinen
    # MicroPython-Reset nicht zwangsläufig mitzurückgesetzt).
    print("Web-UI: starte Server auf Port", port, "...")
    try:
        server = await asyncio.start_server(_handle_client, "0.0.0.0", port)
    except Exception as e:
        print("Web-UI: start_server() fehlgeschlagen:", repr(e))
        raise
    print("Tab5 Web-UI läuft auf Port", port)
    while True:
        await asyncio.sleep(3600)
