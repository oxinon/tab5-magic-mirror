"""
Leichter HTTP-Server (uasyncio, keine externen Abhängigkeiten) - DREI Seiten
seit dem Umbau auf ein einziges konsolidiertes Tab5-Dashboard (siehe
screens/dashboard.py):

  1. Start ("/")      - Live-Sensorwerte, Zeitverlauf-Grafiken, IAQ-Kalibrierung
                        (unverändert gegenüber der früheren Environment-Seite)
  2. Dashboard         - Kachel-Layout-Editor für ALLE Widgets des EINEN
     ("/dashboard")     Tab5-Dashboards (Position/Breite/Ein-Aus, plus
                        Titel/Entity bei Home-Assistant-Kacheln) - ersetzt
     ("/dashboard")     Tab5-Dashboards (Position/Breite/Ein-Aus, Quelle,
                        Diagramm-/Gauge-Einstellungen) - ersetzt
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
                                    Extern 1/2, Differenzdruck, Mikrofon;
                                    Mikrofon, Beschleunigung;
                                    Long-Poll ?since=<seq>&wait=<s>
  GET  /api/sensor-extras        -> Differenzdruck + Mikrofon (Stand und Einstellungen)
  POST /sensor-extras/save       -> Differenzdruck-Umkehrung/-Nullpunkt, Mikrofon-Offset (JSON)
  POST /api/upload-logo-bin?name=&profile=&widget= -> fertig umgewandeltes Logo (im Browser
                                     erzeugt), gestreamt; mit profile/widget sofort in der Kachel
  POST /api/noise-calibrate      -> {"reference_db": ..} Mikrofon-Offset aus Referenzpegel
  POST /api/noise-reset          -> Spitzenwert des Pegels zurücksetzen
  POST /network/save             -> DHCP/statisch für WLAN und LAN-Modul speichern
  POST /system/save              -> Theme/Sprache speichern (löst Live-Reload aus, siehe main.py)
  POST /system/web-variant       -> Farbschema der Web-UI (color_variant=blue|red) aus dem Burger-Menü, gilt für alle Geräte
  GET  /ui.js                     -> setzt vor dem ersten Zeichnen Hell/Dunkel (Browser) und das Farbschema (web_ui.color_variant)
  POST /system/mode               -> Betriebsart wechseln (online/hmi), speichert und startet neu
  POST /system/reboot             -> Tab5 neu starten (z.B. nach Layout-/Widget-Änderungen,
                                      damit nicht jedes Mal das USB-Kabel gezogen werden muss)
  POST /save                     -> Sensor-Modus/Grafik-Zeitraum/IAQ-Modus
  POST /recalibrate              -> IAQ-Baseline sofort neu kalibrieren
  POST /sensor-offsets/save      -> Korrekturfaktoren für lokalen BME688 speichern (wirkt sofort)
  POST /external-sources/save    -> bis zu 2 externe BME688-Quellen fürs Sensor-Dashboard
                                     speichern (wirkt erst nach Neustart, siehe dort)
  GET  /api/list-logos             -> bereits hochgeladene Logo-.bin-Dateien auflisten
  POST /api/use-logo               -> filename, profile, widget: vorhandenes Logo sofort in der Kachel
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
                                     Extern 1/2, Verlaufs-Zusammenfassung, Widgets,
                                     SensorHub, Verlaufs-Zusammenfassung, Widgets, Relais,
                                     System) inkl. Erklärung der Werte - z.B. für eine KI
  GET  /api/status                -> aktuelle Messwerte aller Sensoren als JSON
  GET  /api/ha-states              -> aktuelle Home-Assistant-Zustände der im
                                      Dashboard konfigurierten ha_entity/ha_switch-Kacheln
  GET  /api/geocode?q=...          -> Standortsuche für Wetter/Luftqualität (Open-Meteo)
  GET  /api/ags-search?q=...       -> Regionalschlüssel-Suche für Warnungen (openplzapi.org)
  GET  /api/climate-ext-status     -> aktueller Zustand des externen Raumklima-Geräts (für die Start-Seite)
  GET  /api/external-sensors-status -> aktuelle Werte ALLER konfigurierten externen
                                       Sensor-Quellen (Phase A, config.py room_sensor.
                                       external_sources) für die /sensors-Seite -
                                       liest aus dem Hintergrund-Ringpuffer, kein Live-Abruf
  GET  /api/sync?relay=N&state=0|1 -> Push-Update vom gepairten Atom-Relais-Board (siehe atom_client.py)
  GET  /api/atom-status            -> aktueller Zustand beider Atom-Relais (für /switches)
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
  GET  /switches                   -> Atom-Schalter: Relais schalten, Boards benennen/verbinden
  GET  /api/atom-status/<board>    -> Zustand beider Relais eines Atom-Boards
  POST /api/atom-toggle/<board>/<1|2> -> ein Atom-Relais umschalten
  POST /atom/save                  -> Atom-Board-Verbindung speichern (board_index, enabled, base_url)
  POST /atom/rename                -> Atom-Board umbenennen (board_index, name)
  GET  /api/sync?relay=N&state=0|1 -> Push vom Atom-Board (Taster), aktualisiert nur die Anzeige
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
import layout_view
# Seiten, Editor und Beschriftungen liegen in web_pages.py (Aufräumen)
from web_pages import (
    _dashboard_page_html, _sensors_page_html, _start_page_html, _system_page_html, _kaelte_page_html,
    _notes_page_html, _get_active_dashboard_widgets, _switches_page_html, ATOM_NAME_MAX_LEN,
    CM4_ALARM_DEFAULTS, IAQ_MODE_LABELS, THEME_LABELS, THEME_ROLE_LABELS, LANGUAGE_LABELS,
    MAX_EXTERNAL,
)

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
COLOR_VARIANTS = ("blue", "red")     # Farbvariante der Web-Oberfläche (web_ui.color_variant)


def _color_variant(cfg):
    v = ((cfg or {}).get("web_ui") or {}).get("color_variant")
    return v if v in COLOR_VARIANTS else COLOR_VARIANTS[0]


STATIC_CONTENT_TYPES = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".woff2": "font/woff2",     # Schriften der Layout-Vorlage (layout.css)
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
# Atom-Relais-Boards (main.py verdrahtet): Push vom Atom -> Anzeige,
# Funktion(board_index, relay_id, is_on); Status/Umschalten je Board;
# aktuelle "atom_boards"-Liste fuer _match_atom_board_by_peer().
relay_set_from_partner = None
atom_get_status = None
atom_toggle = None
get_atom_boards_cfg = None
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
get_pressure_diff = None # -> dict Differenzdruck (nur HMI-Projekt; hier None)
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
get_orientation = None   # -> "landscape"/"portrait", Ausrichtung seit dem letzten Start (main.py)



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
        # Wie beim Core2: hochgeladen = sofort in Gebrauch. Die Logo-Kachel des
        # Dashboards (profile/widget aus dem Editor) bekommt die Datei direkt
        # in die Config, das Dashboard baut sich neu auf - kein zweiter Schritt
        # ("Alles speichern") mehr noetig, damit das Logo erscheint.
        used = _use_logo_file(query_fields.get("profile"), query_fields.get("widget"), save_path)
        await _send(writer, "200 OK", "application/json",
                     json.dumps({"ok": True, "path": save_path, "w": w, "h": h,
                                 "applied": used is not None, "enabled": bool(used and used.get("enabled"))}))
    except Exception as e:
        try:
            _os.remove(tmp_path)
        except Exception:
            pass
        await _fail("400 Bad Request", "Upload fehlgeschlagen: %s" % e)


def _use_logo_file(profile_id, widget_id, path):
    """Logo-Kachel widget_id im Dashboard profile_id auf die Datei path setzen
    und speichern (gilt quer und hochkant). -> Widget-Dict oder None."""
    if not profile_id or not widget_id or cfg_load is None or cfg_save is None:
        return None
    try:
        cfg = cfg_load()
        profiles = cfg.get("screens", {}).get("dashboards", [])
        profile = next((p for p in profiles if p.get("id") == profile_id), None)
        if profile is None:
            return None
        hit = None
        for w in profile.get("widgets") or []:      # Hochkant-Werte stehen im selben Widget ("portrait")
            if isinstance(w, dict) and w.get("id") == widget_id and w.get("type") == "logo":
                w["file"] = path
                hit = w
        if hit is None:
            return None
        cfg_save(cfg)
        if request_reload and profile_id == cfg.get("screens", {}).get("active_dashboard_id"):
            request_reload()
        return hit
    except Exception as e:
        print("Web-UI: Logo konnte nicht in die Kachel uebernommen werden:", e)
        return None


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
               "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; "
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
    Suche (bis 12s), Home-Assistant- und Historien-Abfragen direkt im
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


def _lgph_settings(widget_id=None):
    """Einstellungen der log-p-h-Kachel: die Kachel mit dieser id, sonst die
    erste log-p-h-Kachel (Diagramm oder Leistungsdaten, aktives Profil
    zuerst), sonst Standardwerte."""
    cfg = _cfg_ro()
    sc = cfg.get("screens", {}) or {}
    profiles = sc.get("dashboards", []) or []
    active = sc.get("active_dashboard_id")
    profiles = sorted(profiles, key=lambda p: 0 if p.get("id") == active else 1)
    found = None
    for p in profiles:
        for w in p.get("widgets", []) or []:
            if w.get("type") not in ("hub_lgph", "hub_lgph_values"):
                continue
            if widget_id and w.get("id") == widget_id:
                return w
            if found is None:
                found = w
    return found or {}


def _lgph_payload(widget_id=None):
    import lgph
    settings = _lgph_settings(widget_id)
    if cm4_hub is None:
        cooling, energy = {"_offline": True, "msg": "SensorHub nicht geladen"}, None
    else:
        cooling, energy = cm4_hub.section("cooling"), cm4_hub.section("energy")
    if cooling.get("_offline"):
        data = lgph.api_payload({"refrigerant": settings.get("refrigerant") or ""}, settings)
        data.update({"ok": False, "msg": cooling.get("msg") or "SensorHub offline", "points": [], "values": {},
                     "lines": [("Status", cooling.get("msg") or "SensorHub offline")]})
        data.pop("isentrope", None)
        return data
    return lgph.api_payload(cooling, settings, None if (energy or {}).get("_offline") else energy)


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
                         _dashboard_page_html(cfg, query_fields.get("profile"), query_fields.get("layout")))

        elif path == "/switches" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8", _switches_page_html(cfg))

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

        elif path == "/system" and method == "GET":
            cfg = cfg_load()
            await _send(writer, "200 OK", "text/html; charset=utf-8", _system_page_html(cfg))

        elif path == "/kaelte" and method == "GET":
            await _send(writer, "200 OK", "text/html; charset=utf-8", _kaelte_page_html(_cfg_ro()))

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
            # eigene Farben (c_bg=#rrggbb ...): nur gueltige uebernehmen, gedimmte Texte leer = automatisch
            import theme
            colors = cfg.get("theme_colors") if isinstance(cfg.get("theme_colors"), dict) else {}
            bad = []
            for key, label, _ in THEME_ROLE_LABELS:
                if "c_" + key not in fields:
                    continue
                v = fields["c_" + key].strip()
                c = theme.parse_color(v)
                if c:
                    colors[key] = c
                elif v == "" and key in ("fg_dim", "fg_faint"):
                    colors[key] = ""
                else:
                    bad.append(label)
            if bad:
                await _send(writer, "400 Bad Request", "application/json",
                            json.dumps({"ok": False, "msg": "Keine gültige Farbe (#rrggbb): " + ", ".join(bad)}))
                return
            cfg["theme_colors"] = colors
            if fields.get("language") in LANGUAGE_LABELS:
                cfg["language"] = fields["language"]
            cfg_save(cfg)
            if request_reload:
                request_reload()
            await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

        elif path == "/save" and method == "POST":
            fields = _parse_qs(body.decode())
            cfg = cfg_load()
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
            # Extern 1/2 (config.py "room_sensor.external_sources"). Wirkt ohne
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

        elif path == "/api/use-logo" and method == "POST":
            # vorhandenes Logo (.bin) sofort in der Kachel verwenden (Editor: "verwenden")
            fields = _parse_qs(body.decode())
            name = _safe_logo_basename(fields.get("filename", ""))
            path_ = STATIC_DIR + "/" + name + ".bin" if name else None
            ok = False
            if path_ and _os is not None:
                try:
                    _os.stat(path_)
                    ok = _use_logo_file(fields.get("profile"), fields.get("widget"), path_) is not None
                except OSError:
                    ok = False
            await _send(writer, "200 OK" if ok else "400 Bad Request", "application/json",
                         json.dumps({"ok": ok, "path": path_} if ok else {"ok": False, "msg": "Logo oder Kachel nicht gefunden."}))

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
                    if payload.get("layout") == layout_view.PORTRAIT:
                        # Hochkant-Editor: Position/Größe/An-Aus ins Hochkant-Layout,
                        # das Querformat bleibt unverändert (layout_view.py)
                        widgets = layout_view.store_portrait_layout(profile, widgets, profile.get("widgets", []))
                        try:
                            rows = int(payload.get("portrait_rows") or 0)
                        except (TypeError, ValueError):
                            rows = 0
                        if rows in layout_view.PORTRAIT_ROWS:
                            profile["portrait_rows"] = rows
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
                disp = cfg.setdefault("display", {})
                orient_before = (disp.get("orientation"), bool(disp.get("flip")))
                if data.get("orientation") in (layout_view.LANDSCAPE, layout_view.PORTRAIT):
                    disp["orientation"] = data["orientation"]
                if "flip" in data:
                    disp["flip"] = bool(data.get("flip"))
                needs_reboot = (disp.get("orientation"), bool(disp.get("flip"))) != orient_before
                tabs_before = sc.get("show_tabs", True)
                sc["show_tabs"] = bool(data.get("show_tabs", True))

                def _secs(v, default, lo):
                    try:
                        v = int(float(v))
                    except (TypeError, ValueError):
                        return default
                    return 0 if v <= 0 else max(lo, min(3600, v))
                sc["auto_rotate_s"] = _secs(data.get("auto_rotate_s"), 0, 5)
                sc["auto_rotate_pause_s"] = _secs(data.get("auto_rotate_pause_s"), 60, 0)
                cfg_save(cfg)
                # Tabs ein/aus: Statusleiste sofort neu aufbauen (Live-Reload)
                if request_reload and tabs_before != sc["show_tabs"]:
                    request_reload()
                await _send(writer, "200 OK", "application/json", json.dumps({"ok": True, "reboot": needs_reboot}))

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

        elif path == "/ui.js" and method == "GET":
            # Im <head> jeder Seite (web_pages.PAGE_SHELL): Hell/Dunkel (vom Browser gemerkt, Standard
            # dunkel) und Farbschema (web_ui.color_variant, gilt für alle Geräte) vor dem ersten Zeichnen
            await _send(writer, "200 OK", "application/javascript; charset=utf-8",
                        "(function(){var t='dark';try{t=localStorage.getItem('oxinonTheme')||'dark'}catch(e){}"
                        "document.documentElement.dataset.theme=t;"
                        "document.documentElement.dataset.accent=%s;})();\n" % json.dumps(_color_variant(_cfg_ro())))

        elif path == "/system/web-variant" and method == "POST":
            fields = _parse_qs(body.decode())
            v = (fields.get("color_variant") or "").strip()
            if v not in COLOR_VARIANTS:
                await _send(writer, "400 Bad Request", "application/json",
                            json.dumps({"ok": False, "msg": "Unbekannte Farbvariante"}))
            else:
                cfg = cfg_load()
                cfg.setdefault("web_ui", {})["color_variant"] = v
                cfg_save(cfg)
                await _send(writer, "200 OK", "application/json", json.dumps({"ok": True}))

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

        elif path == "/api/cm4-hub-status" and method == "GET":
            # CM4 SensorHub (cm4_hub.py) - letzter Stand des Hintergrund-
            # Tasks, kein Live-Abruf.
            state = cm4_hub.status_for_api() if cm4_hub is not None else {"enabled": False, "msg": "nicht geladen"}
            await _send(writer, "200 OK", "application/json", json.dumps(state))

        elif path == "/api/lgph" and method == "GET":
            # Kältekreislauf im log-p-h-Diagramm (lgph.py) aus dem letzten
            # Hub-Stand - reine Rechnung, kein Netzwerkzugriff.
            await _send(writer, "200 OK", "application/json", json.dumps(_lgph_payload(query_fields.get("id"))))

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

        elif path == "/system/mode" and method == "POST":
            # Betriebsart wechseln (edition.py: "online" / "hmi"): Dashboards
            # der bisherigen Betriebsart parken, die der neuen holen
            # (config.switch_mode), speichern und neu starten - geladen wird
            # die neue Betriebsart erst beim Start.
            fields = _parse_qs(body.decode())
            new_mode = (fields.get("mode") or "").strip()
            import edition
            import config
            if new_mode not in edition.MODES:
                await _send(writer, "400 Bad Request", "application/json",
                            json.dumps({"ok": False, "msg": "Unbekannte Betriebsart"}))
            elif new_mode == edition.NAME:
                await _send(writer, "200 OK", "application/json",
                            json.dumps({"ok": True, "reboot": False, "msg": "Diese Betriebsart läuft schon."}))
            else:
                cfg = cfg_load()
                config.switch_mode(cfg, new_mode)
                cfg_save(cfg)
                print("Web-UI: Betriebsart -> %s, Neustart..." % new_mode)
                _close_after(writer)
                await _send(writer, "200 OK", "application/json", json.dumps({"ok": True, "reboot": True}))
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
