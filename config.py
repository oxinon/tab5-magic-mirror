"""
Lädt/speichert config.json auf dem Flash. Enthält WLAN, Dashboards, Online-
Dienste (Home Assistant, WLED, Extern 1/2), SensorHub-, Atom- und Sensor-
Einstellungen - für beide Betriebsarten (edition.py: "online" / "hmi").

Betriebsart: "mode" in config.json. cfg["screens"] sind immer die
Dashboards der AKTIVEN Betriebsart; die der anderen liegen unverändert in
cfg["parked_screens"][<mode>] und kommen beim Zurückwechseln wieder
(siehe switch_mode()).

Fehlende Keys werden immer rekursiv mit DEFAULTS aufgefüllt, damit eine
config.json aus einer älteren Version nicht plötzlich Felder vermissen
lässt, auf die neuer Code zugreift.
"""

try:
    import ujson as json
except ImportError:
    import json

try:
    import time
except ImportError:
    time = None

try:
    import uos as _os
except ImportError:
    import os as _os

import edition

CONFIG_PATH = "/flash/config.json"
# Sicheres Schreiben (siehe save()): erst in .tmp, dann atomar umbenennen;
# die jeweils vorherige Fassung bleibt als .bak erhalten (siehe load()).
CONFIG_TMP_SUFFIX = ".tmp"
CONFIG_BAK_SUFFIX = ".bak"

# ---------------------------------------------------------------------------
# Standard-Widget-Liste für ein Dashboard-Profil (Multi-Dashboard-Feature,
# siehe DEFAULTS["screens"]["dashboards"] unten) - VOR DEFAULTS definiert,
# damit beide Standard-Profile ("Dashboard 1"/"Dashboard 2") beim
# Erstinstall dieselbe Startbelegung bekommen, ohne die ganze Liste
# zweimal im Quellcode zu pflegen. _clone_default_dashboard_widgets()
# macht bei jedem Aufruf eine ECHTE Kopie (über JSON, siehe dort - dieses
# Modul hat kein copy.deepcopy() importiert und MicroPython hat das
# copy-Modul nicht in jeder Firmware) - sonst würden beide Profile
# dieselben Dict-/Listen-Objekte TEILEN und eine spätere Änderung an
# Profil 1 könnte sich unbeabsichtigt auf Profil 2 auswirken.
# ---------------------------------------------------------------------------
_DEFAULT_WIDGETS_ONLINE = [
    # --- Aktiv (12, passen ins 4x3-Raster) ---
    {"id": "clock", "type": "clock", "position": "r1-c1", "enabled": True,
     "format24h": True, "show_seconds": True, "show_date": True},
    {"id": "calendar", "type": "calendar", "position": "r1-c3", "enabled": True,
     "ical_url": "", "max_events": 5, "days_ahead": 14},
    {"id": "weather", "type": "weather", "position": "r1-c4", "enabled": True,
     "location": "Hamburg", "latitude": 53.5511, "longitude": 9.9937, "units": "celsius"},
    {"id": "news", "type": "news", "position": "r2-c1", "enabled": True,
     "rotation_s": 12, "max_items": 5, "show_text": True,
     "sources": [
         {"name": "Tagesschau", "feedUrl": "https://www.tagesschau.de/xml/rss2/"},
         {"name": "Spiegel", "feedUrl": "https://www.spiegel.de/schlagzeilen/index.rss"},
         {"name": "Heise", "feedUrl": "https://www.heise.de/rss/heise-atom.xml"},
     ]},
    {"id": "crypto", "type": "crypto", "position": "r2-c2", "enabled": True,
     "symbols": ["bitcoin", "ethereum"], "currency": "usd"},
    {"id": "quote", "type": "quote", "position": "r2-c3", "enabled": True},
    {"id": "env_sensor", "type": "env_sensor_mirror", "position": "r2-c4", "enabled": True},
    # Klima/Luftqualität: Quelle im Feld "sensor" ("internal" = Tab5-BME688,
    # "ext1"/"ext2", bei Klima auch "url") - weitere
    # Kacheln mit anderer Quelle über "+ Kachel hinzufügen" im Editor.
    {"id": "climate", "type": "climate", "position": "r3-c1", "enabled": True, "sensor": "internal"},
    {"id": "air_quality", "type": "air_quality", "position": "r3-c2", "enabled": True, "sensor": "internal"},
    {"id": "warnings", "type": "warnings", "position": "r3-c3", "enabled": True,
     "ars": ""},  # Amtlicher Regionalschlüssel - Suche unter warnung.bund.de
    {"id": "defcon", "type": "defcon", "position": "r3-c4", "enabled": True,
     "rotation_s": 15},
    {"id": "acoustic", "type": "acoustic", "position": "r1-c2", "enabled": True},
    # --- Im Katalog, aber standardmäßig AUS (passen nicht mehr
    # ins 4x3-Raster) - über das Web-UI (/dashboard) aktivierbar,
    # z.B. anstelle eines der obigen zwölf ---
    {"id": "stocks", "type": "stocks", "position": "r1-c1", "enabled": False,
     "symbols": ["AAPL", "SAP.DE"]},
    {"id": "server_status", "type": "server_status", "position": "r1-c1", "enabled": False,
     # Eigene IP/eigener An-Aus-Schalter, genau wie beim Computer-Status-
     # Widget (base_url) - vorher lief dieses Widget über die globale,
     # geteilte "server"-Sektion (cfg["server"]["enabled"]/["base_url"]),
     # die per Standard AUS war UND von keinem anderen Widget mehr benutzt
     # wird (alle anderen früheren Magic-Mirror-Server-Proxy-Widgets wurden
     # längst auf direkte Abrufe umgestellt, siehe widget_sources.py) -
     # dieses Widget war die letzte, leicht übersehbare Ausnahme und damit
     # die Ursache des gemeldeten "Docker-Widget-Problems": ohne die
     # separate Aktivierung in /system blieb die Kachel für immer auf
     # "nicht verfügbar" stehen, ohne dass in der Widget-eigenen
     # Konfiguration ein Hinweis darauf zu sehen war.
     "base_url": "", "rotation_s": 15},
    {"id": "air_quality_mirror", "type": "air_quality_mirror", "position": "r1-c1", "enabled": False,
     "location": "Hamburg", "latitude": 53.5511, "longitude": 9.9937},
    {"id": "equalizer", "type": "equalizer", "position": "r1-c1", "enabled": False},
    {"id": "pc_status", "type": "pc_status", "position": "r1-c1", "enabled": False,
     "base_url": "http://192.168.1.100:80"},
    {"id": "temp", "type": "ha_entity", "position": "r1-c1", "enabled": False,
     "entity_id": "sensor.wohnzimmer_temperatur", "title": "TEMPERATUR"},
    {"id": "co2", "type": "ha_entity", "position": "r1-c1", "enabled": False,
     "entity_id": "sensor.buero_co2", "title": "CO2"},
    {"id": "elbe_pegel", "type": "elbe_pegel", "position": "r1-c1", "enabled": False,
     "station_name": "ST. PAULI"},
    {"id": "ews", "type": "ews", "position": "r1-c1", "enabled": False},
    {"id": "compliments", "type": "compliments", "position": "r1-c1", "enabled": False,
     "rotation_s": 10,
     "items": ["Du machst das großartig.", "Heute wird ein guter Tag."]},
    {"id": "todo", "type": "todo", "position": "r1-c1", "enabled": False,
     "items": [{"text": "Beispiel-Eintrag", "done": False}]},
    {"id": "logo", "type": "logo", "position": "r1-c1", "enabled": False,
     "file": "logo1.bin", "col_span": 1},
    # Feste Katalog-Einträge: ein Typ taucht im Editor als (zunächst
    # deaktivierte) Zeile auf, weil er hier steht (_migrate_widget_fields()
    # zieht fehlende Einträge bei jedem config.load() nach). Beliebig oft
    # verwendbare Typen (Klima/Luftqualität mit anderer Quelle, HA) kommen
    # stattdessen über "+ Kachel hinzufügen".
    {"id": "wled_light", "type": "wled_light", "position": "r1-c1", "enabled": False},
    # Atom-Schalter: je ein Kachel pro M5Stack-Atom-Relais-Board (2 Relais,
    # Verbindung unter /switches, "board_index" -> config "atom_boards")
    {"id": "atom1_switches", "type": "relay_pair", "position": "r1-c1",
     "board_index": 0, "labels": ["Licht", "Steckdose"], "enabled": False},
    {"id": "atom2_switches", "type": "relay_pair", "position": "r1-c1",
     "board_index": 1, "labels": ["Licht", "Steckdose"], "enabled": False},
    # Lärmpegel (Nutzerwunsch, Noise-Level-Anzeige aus dem Core2-Projekt) -
    # aktualisiert sich sekündlich, solange das Widget auf dem aktiven
    # Dashboard ist (siehe main.py::noise_level_task()).
    {"id": "noise_level", "type": "noise_level", "position": "r1-c1", "enabled": False},
    # DC-Monitor (Micro-Datacenter-Überwachung, GET <base_url>/api/widget)
    {"id": "dc_monitor", "type": "dc_monitor", "position": "r1-c1", "enabled": False,
     "base_url": "http://192.168.1.10:5036", "col_span": 2, "row_span": 2},
    # DC-Monitor-Ampel (gleiche Datenquelle, Darstellung wie die anderen Ampeln)
    {"id": "dc_monitor_light", "type": "dc_monitor_light", "position": "r1-c1", "enabled": False,
     "base_url": "http://192.168.1.10:5036"},
]


_DEFAULT_WIDGETS_HMI = [
    # --- Aktiv (12, passen ins 4x3-Raster) ---
    {"id": "clock", "type": "clock", "position": "r1-c1", "enabled": True,
     "format24h": True, "show_seconds": True, "show_date": True},
    {"id": "weather", "type": "weather", "position": "r1-c2", "enabled": True,
     "location": "Hamburg", "latitude": 53.5511, "longitude": 9.9937, "units": "celsius"},
    # Klima/Luftqualität: Quelle im Feld "sensor" ("internal" = Tab5-BME688,
    # "hub1".."hub9" = Sensor-Slot des CM4 SensorHubs) - weitere Kacheln
    # (auch Diagramme, Gauges, SensorHub-Kacheln) über "+ Kachel hinzufügen".
    {"id": "climate", "type": "climate", "position": "r1-c3", "enabled": True, "sensor": "internal"},
    {"id": "air_quality", "type": "air_quality", "position": "r1-c4", "enabled": True, "sensor": "internal"},
    {"id": "acoustic", "type": "acoustic", "position": "r2-c1", "enabled": True},
    {"id": "acceleration", "type": "acceleration", "position": "r2-c2", "enabled": True,
     "sta_tau_s": 0.5, "lta_tau_s": 30.0, "trigger_ratio": 3.0,
     # Alarm-Ton bei Auslösung (steigende Flanke), siehe
     # main.py::_play_alarm() - nach dem Core2-Referenzprojekt
     # (config_store.py "quake"), über M5.Speaker.tone().
     "alarm_beep": True,
     "alarm_tone1_hz": 1800,
     "alarm_tone2_hz": 1200,
     "alarm_beep_ms": 150,
     "alarm_gap_ms": 100,
     "alarm_repeats": 3,
     "alarm_volume_percent": 80},
    {"id": "atom1_switches", "type": "relay_pair", "position": "r2-c3",
     "board_index": 0, "labels": ["Licht", "Steckdose"], "enabled": True},
    {"id": "atom2_switches", "type": "relay_pair", "position": "r2-c4",
     "board_index": 1, "labels": ["Licht", "Steckdose"], "enabled": True},
    # Lärmpegel (aktualisiert sich sekündlich, solange das Widget auf dem
    # aktiven Dashboard ist, siehe main.py::noise_level_task()).
    {"id": "noise_level", "type": "noise_level", "position": "r3-c1", "enabled": True, "col_span": 2},
    {"id": "env_sensor", "type": "env_sensor_mirror", "position": "r3-c3", "enabled": True},
    # KI-Ampel (dc-monitor/room-monitor, GET <base_url>/api/widget)
    {"id": "dc_monitor_light", "type": "dc_monitor_light", "position": "r3-c4", "enabled": True,
     "base_url": "http://192.168.1.10:5036"},
    # --- Im Katalog, aber standardmäßig AUS ---
    {"id": "equalizer", "type": "equalizer", "position": "r1-c1", "enabled": False},
    {"id": "logo", "type": "logo", "position": "r1-c1", "enabled": False,
     "file": "logo1.bin", "col_span": 1},
    # KI-Widget mit Text (Status + KI-Kurzfassung)
    {"id": "dc_monitor", "type": "dc_monitor", "position": "r1-c1", "enabled": False,
     "base_url": "http://192.168.1.10:5036", "col_span": 2, "row_span": 2},
    # Beliebig oft verwendbare Typen (Klima/Luftqualität mit anderer Quelle,
    # Diagramme, Gauges, SensorHub-Kacheln) kommen über "+ Kachel hinzufügen".
]


# Standardbelegung der Dashboards je Betriebsart (siehe edition.py)
_DEFAULT_WIDGETS = {"online": _DEFAULT_WIDGETS_ONLINE, "hmi": _DEFAULT_WIDGETS_HMI}
_DEFAULT_DASHBOARD_WIDGETS = _DEFAULT_WIDGETS.get(edition.NAME, _DEFAULT_WIDGETS_HMI)


def _clone_default_dashboard_widgets(mode=None):
    return json.loads(json.dumps(_DEFAULT_WIDGETS.get(mode, _DEFAULT_DASHBOARD_WIDGETS) if mode
                                 else _DEFAULT_DASHBOARD_WIDGETS))


# Höchstzahl der Dashboards (beide Betriebsarten). Früher hatte hmi
# zusätzlich die festen Seiten "Kaelteanlage" (log p-h) und "Kuehler h,x" -
# das log-p-h- und das h,x-Diagramm sind jetzt normale Kacheln (bis 2x2,
# dazu je eine Leistungsdaten-Kachel), siehe _migrate_plant_pages().
MAX_DASHBOARDS = 4


def default_screens(mode):
    """Standard-Dashboards einer Betriebsart: 4 gleiche Profile."""
    profiles = [{"id": "dashboard%d" % n, "name": "Dashboard %d" % n, "grid": {"cols": 4, "rows": 3},
                 "widgets": _clone_default_dashboard_widgets(mode)} for n in range(1, MAX_DASHBOARDS + 1)]
    return {
        # Multi-Dashboard: je Profil eigenes Raster und eigene Kacheln;
        # "active_dashboard_id" merkt sich die zuletzt gewählte Ansicht.
        "dashboards": profiles,
        "active_dashboard_id": "dashboard1",
        # Dashboard-Wechsel am Gerät: Wischen nach links/rechts, und optional
        # automatisches Durchwechseln (0 = aus). Nach einer Berührung wartet
        # der automatische Wechsel auto_rotate_pause_s Sekunden. Welche
        # Dashboards mitlaufen, steht je Profil im Feld "rotate" (Standard ja).
        "swipe": True,
        # Dashboard-Tabs mittig in der Statusleiste (Web-UI: Dashboard-Editor
        # -> "Dashboard-Wechsel am Tab5")
        "show_tabs": True,
        "auto_rotate_s": 0,
        "auto_rotate_pause_s": 60,
    }


DEFAULTS = {
    # ap_password: wird beim ersten Access-Point-Start zufaellig erzeugt (siehe
    # wifi_manager.ap_password()) - frueher fest "configure123" (oeffentlich im Repo).
    "wifi": {"ssid": "", "password": "", "ap_password": ""},
    # IP-Einstellungen für WLAN und das optionale LAN-Modul (W5500 mit PoE,
    # SKU K012-C-V12) - siehe net_config.py. Pins -1 = noch nicht gesetzt;
    # die richtigen Werte hängen von den DIP-Schaltern des Moduls ab.
    "network": {
        "wlan": {"ip_mode": "dhcp", "ip": "", "netmask": "255.255.255.0",
                 "gateway": "", "dns": ""},
        "lan": {"enabled": False, "cs": -1, "rst": -1, "int": -1, "prefer": True,
                "ip_mode": "dhcp", "ip": "", "netmask": "255.255.255.0",
                "gateway": "", "dns": ""},
        # Sensor-Access-Point für die NanoC6 (ersetzt den AP des Core2):
        #   "off"    - aus (WLAN wie bisher Heimnetz, Setup-AP nur als Notfall)
        #   "lan"    - Heimnetz über das LAN-Modul, WLAN NUR als Sensor-AP
        #   "always" - zusätzlich zum Heim-WLAN (AP+STA, experimentell; der
        #              AP-Kanal folgt dann dem Kanal des Heim-WLANs)
        # Gleiche SSID/Passwort wie beim Core2 -> die Sensoren buchen sich
        # ohne Umkonfiguration beim Tab5 ein (AP-Adresse ebenfalls 192.168.4.1).
        "sensor_ap": {"mode": "off", "ssid": "Tab5-AP", "password": "", "channel": 6},
    },
    # Sensor-Hub (sensor_hub.py): das Tab5 fragt die NanoC6/BME688 selbst
    # ab - ersetzt den Core2 SensorHub. Werte wie dessen config_store
    # ("sensors"/"diff"/"widgets.noise"). Extern 1/2 kommen bei enabled=True
    # aus Slot 1/2 (Namen aus room_sensor.external_sources). /api/data liefert
    # dieselbe Struktur wie der Core2.
    "sensor_hub": {
        "enabled": False,
        "poll_interval_s": 10,
        "offline_after_s": 60,
        "scan_start": 2,
        "scan_end": 12,
        "scan_interval_s": 20,
        "timeout_s": 3,
        "api_path": "/api/status",
        "window_s": 30,
        "slots": [
            {"host": "", "match_name": "", "temp_offset": 0.0, "humidity_offset": 0.0, "pressure_offset": 0.0},
            {"host": "", "match_name": "", "temp_offset": 0.0, "humidity_offset": 0.0, "pressure_offset": 0.0},
        ],
        "diff": {"invert": False, "zero_offset_pa": 0.0},
        # Mikrofon des Tab5 (gilt auch für die Lärm-Widgets). 100 = bisherige
        # Tab5-Kalibrierung (der Core2 hatte 94 für SEIN Mikrofon).
        "noise": {"enabled": True, "calibration_offset_db": 100.0,
                  "warn_threshold_db": 70, "alert_threshold_db": 85},
        # /api/data ohne Web-UI-Passwort erlauben (wie beim Core2, für den
        # Tracker) - enthält nur Messwerte.
        "api_data_public": False,
    },
    # CM4Stack SensorHub als zusätzliche Datenquelle (siehe cm4_hub.py) -
    # liefert unter <base_url>/api/data bis zu 9 BME688-Slots plus
    # Differenzdruck. Die Sensoren sind im Dashboard-Editor als Quelle
    # "SensorHub ..." für Diagramme, Gauge, Hub-Klima- und Hub-
    # Luftqualitäts-Kacheln wählbar. Wirkt ohne Neustart.
    "cm4_hub": {
        "enabled": False,
        "base_url": "",            # z.B. "http://192.168.1.105" oder komplette URL
        "api_path": "/api/data",   # gilt, wenn base_url keinen Pfad enthält
        "poll_interval_s": 10,
        "timeout_s": 5,
        "offline_after_s": 60,
        # Alarme (Ton + Warnsymbol in der Statusleiste), siehe cm4_hub.ALARM_DEFAULTS.
        # Grenzwert 0 = diese Prüfung aus.
        "alarms": {"beep": True, "repeat_min": 0, "offline": True, "offline_beep": False,
                   "noise": True, "motion": True,
                   "superheat_min_k": 3.0, "superheat_max_k": 0.0, "hp_max_bar": 0.0, "lp_min_bar": 0.0},
    },
    "general": {
        # Für die Uhr (widgets/clock_widget.py) und den Kalender
        # (widget_sources.py::fetch_calendar) - siehe ntp_clock.py.
        # utc_offset=1 = Deutschland/MEZ (Winterzeit). dst_auto=True
        # schaltet automatisch nach der EU-Regel auf Sommerzeit um
        # (letzter Sonntag im März bis letzter Sonntag im Oktober),
        # unabhängig davon utc_offset umstellen zu müssen.
        "utc_offset": 1,
        "dst_auto": True,
    },
    # AUDIT-FIX (Docker-Widget-Problem): diese Sektion
    # war zuletzt NUR NOCH vom server_status-Widget benutzt (über die
    # geteilte api_client.ApiClient-Instanz) - alle anderen früheren
    # Magic-Mirror-Server-Widgets (News, Krypto, Wetter, Aktien, Zitat,
    # Kalender, Warnungen, Luftqualität-Mirror, Elbe-Pegel, EWS, DEFCON)
    # laufen längst über direkte Abrufe (siehe widget_sources.py). server_status
    # hat jetzt (Nutzerwunsch) eine EIGENE "base_url" direkt am Widget,
    # wie das Computer-Status-Widget - diese Sektion bleibt nur noch aus
    # Kompatibilitätsgründen (ältere config.json) bestehen, wird aber von
    # keinem Widget/keiner Web-UI-Seite mehr gelesen oder geschrieben.
    "server": {
        "enabled": False,
        "base_url": "http://192.168.1.10:5031",
    },
    "atom_boards": [
        # Bis zu 2 M5Stack-Atom-Relais-Boards (je 2 Relais), einstellbar
        # unter /switches. Standardmaessig AUS, bis eine Adresse eingetragen
        # ist. Im Atom selbst "partner_ip" auf die IP DIESES Tab5 setzen,
        # dann meldet er Taster-Klicks sofort (GET /api/sync).
        {"name": "Atom-Switch-1", "base_url": "", "enabled": False},
        {"name": "Atom-Switch-2", "base_url": "", "enabled": False},
    ],
    "home_assistant": {
        # Standardmäßig AUS - noch kein Home-Assistant-Server vorhanden
        # (Nutzer ist noch unentschieden zwischen MQTT und einer eigenen
        # Lösung). Die ha_switch/ha_entity-Kacheln (Licht/Steckdose) im
        # Dashboard bleiben trotzdem sichtbar - siehe screens/dashboard.py -
        # sie zeigen nur "n/a" statt einen echten Zustand, solange "enabled"
        # hier False ist. Auf True setzen (z.B. per Hand in config.json oder
        # später über eine Web-UI-Erweiterung), sobald ein echter Home-
        # Assistant-Server (oder MQTT-Broker mit HA-kompatiblem REST-Proxy)
        # existiert - siehe ha_client.py::HomeAssistantClient.enabled.
        "enabled": False,
        "base_url": "http://homeassistant.local:8123",
        "token": "",  # Long-Lived Access Token, in HA unter Profil -> Sicherheit erzeugen
        "entities": [
            # Platzhalter - z.B. "sensor.wohnzimmer_temperatur", "light.buero"
            # Später gerne über einen kleinen Settings-Screen editierbar machen.
        ],
    },
    "room_sensor": {
        "poll_interval_s": 20,
        # Messtakt NUR für den lokalen BME688/Mikrofon-Zyklus (local_sensor_log_task)
        # - 10 s wie die Abfrage der externen Sensoren. poll_interval_s oben
        # bleibt der Takt für Dashboard-Refresh/Online-Widgets.
        "local_interval_s": 10,
        # Korrekturfaktoren für den lokalen BME688, wie im Core2-
        # Referenzprojekt (dort config.py "offsets") - additiv auf den
        # Rohwert, z.B. gegen einen selbst verursachten Eigenwärme-Versatz
        # durch die Nähe zu Display/Elektronik im Gehäuse.
        "offsets": {"temp_c": 0.0, "humidity": 0.0, "pressure_hpa": 0.0},
        # Bis zu 2 externe Core2-MiniDash-BME688-Sensoren fuer den
        # Sensor-Dashboard-Screen (Phase A) - dieselbe
        # API wie beim "climate_ext"-Widget im Haupt-Dashboard (siehe
        # widget_sources.py::fetch_climate_ext()), hier aber eigenstaendig
        # konfiguriert (unabhaengig davon, ob das climate_ext-Widget selbst
        # im Dashboard aktiv ist) und mit eigenem In-RAM-Ringpuffer pro
        # Quelle (siehe sensors/history.py, main.py::
        # external_sensor_log_task()). "enabled" pro Quelle einzeln, damit
        # z.B. nur eine der beiden konfiguriert werden kann. Kein
        # _migrate_widget_fields()-Eintrag noetig - das ist kein
        # Widget-Katalog-Eintrag, sondern ein normaler room_sensor-Key und
        # wird daher schon von _merge_defaults() automatisch nachgezogen,
        # sobald ein Geraet mit aelterer config.json neu bootet.
        "external_sources": [
            {"name": "Extern 1", "base_url": "", "enabled": False},
            {"name": "Extern 2", "base_url": "", "enabled": False},
        ],
    },
    "iaq": {
        # Gleiche Struktur wie im T-Display-S3-Projekt (config.py dort) -
        # siehe sensors/iaq_tracker.py
        "baseline_mode": "fixed",   # "fixed" (einmalig beim Boot) oder "rolling" (passt sich laufend an)
        "burn_in_readings": 10,     # Messungen, bevor der erste Score gezeigt wird
        "tau_up_h": 1.0,            # rolling: wie schnell die Baseline steigt, wenn die Luft besser wird
        "tau_down_h": 24.0,         # rolling: wie schnell die Baseline alte gute Luft "vergisst"
        # Feuchte-Anteil des IAQ-Scores (siehe sensors/iaq_tracker.py) - vorher nur
        # als Konstruktor-Default in IAQTracker gesetzt, nie aus der Config gelesen
        # (Audit-Fix). hum_baseline = "ideale" Luftfeuchtigkeit in %, hum_weight =
        # Anteil am Gesamtscore (0.25 = 25%, Rest = Gaswiderstand-Anteil).
        "hum_baseline": 40.0,
        "hum_weight": 0.25,
        # Zuletzt gelernte Gas-Baseline (Ohm) + Zeitstempel: ueberlebt Neustarts, damit nach
        # einem Stromausfall nicht jedes Mal neu kalibriert werden muss (siehe main.py).
        "saved_baseline": 0,
        "saved_at": 0,
    },
    "web_ui": {
        "enabled": True,
        "port": 80,
        # Optionaler Passwortschutz (Basic-Auth, Benutzer "admin") - gesetzt ueber
        # /system im Web-UI. Leer = kein Schutz. Gespeichert wird nur Salt + Hash.
        "auth_hash": "",
        "auth_salt": "",
        # Farbvariante der Web-Oberfläche (static/theme-<variante>.css, Route /theme.css):
        # "blue" = Blau der Layout-Vorlage mit Farbverlauf, "red" = einfarbig rot (#e40613)
        "color_variant": "blue",
    },
    "microphone": {
        "sample_window": 512,
    },
    # WLED-Lichtsteuerung (Nutzerwunsch: EIN Dashboard-Widget mit Farbrad +
    # Helligkeit, das ALLE konfigurierten WLED-ESP32 gleichzeitig/synchron
    # steuert, siehe widget_catalog.py::_build_wled_light()) - bis zu 4
    # Geräte, jedes mit eigener Basis-URL (z.B. "http://192.168.1.40"),
    # WLED beantwortet /json/state selbst unter dieser Adresse. Wie bei
    # "external_sources" wirkt eine Änderung dieser Liste erst nach einem
    # Neustart (siehe main.py, wird nur einmal beim Boot eingelesen).
    "wled_lights": {
        "devices": [
            {"base_url": "", "enabled": False},
            {"base_url": "", "enabled": False},
            {"base_url": "", "enabled": False},
            {"base_url": "", "enabled": False},
        ],
    },
    # Ein einziges konsolidiertes Dashboard (ersetzt die früheren drei
    # Screens Environment/Room-Dashboard/Magic-Mirror) - alle 25 Widgets
    # aus allen drei Vorgänger-Screens stehen als Katalog zur Verfügung,
    # aber es passen (wie vorher schon bei WidgetCatalogScreen) nur 12
    # gleichzeitig ins sichtbare 4x3-Raster (KEIN Scrollen - das Dashboard
    # soll auf einen Blick komplett sichtbar sein). Welche 12 aktiv sind
    # und wo, steuert "enabled"/"position" weiter unten und wird künftig
    # über das Web-UI unter /widgets bearbeitbar sein (siehe web_server.py)
    # - Web-UI überschreibt genau diesen Abschnitt, ohne dass die Tab5-
    # Firmware neu geflasht werden muss.
    # Dashboards der AKTIVEN Betriebsart (siehe default_screens() oben und
    # edition.py); die der anderen Betriebsart liegen in "parked_screens".
    "screens": default_screens(edition.NAME),
    "mode": edition.NAME,
    "parked_screens": {},
    "brightness": 80,
    # Ausrichtung des Displays (layout_view.py): "landscape" (1280x720) oder
    # "portrait" (720x1280, Raster 2x4/2x5 je Dashboard). Wirkt nach Neustart.
    # flip = um 180° gedreht, falls das Bild auf dem Kopf steht.
    "display": {"orientation": "landscape", "flip": False},
    "theme_mode": "dark",   # dark | light | night | terminal | contrast | custom - theme.py::set_mode(), Web-UI /system
    # Eigene Farben fuer theme_mode "custom" ("#rrggbb"; fg_dim/fg_faint leer = gemischt), siehe theme.py
    "theme_colors": {"bg": "#000000", "fg": "#eef0f2", "fg_dim": "", "fg_faint": "", "accent": "#c9a15a",
                     "up": "#7fae7a", "amber": "#f5b942", "red": "#ff5555"},
    "language": "de",       # "de" | "en" - siehe i18n.py::set_lang(), jetzt im Web-UI (/system) statt auf dem Tab5-Screen
}


# ---------------------------------------------------------------------------
# Debounced Save (Optimierungs-Backlog Punkt 3) -
# request_save() merkt eine Änderung nur vor (Dirty-Flag), statt sofort zu
# schreiben; flush_pending() (periodisch von main.py::
# config_save_debounce_task() aufgerufen) schreibt sie erst, wenn seit der
# LETZTEN request_save()-Änderung mind. DEBOUNCE_S Sekunden Stille
# vergangen sind - bündelt so mehrere schnelle Änderungen (z.B. jedes
# einzelne Event beim Ziehen des Helligkeits-Sliders im Burger-Menü, siehe
# save()-Docstring unten) zu EINEM Flash-Schreibvorgang, statt bei jedem
# einzelnen Event sofort zu schreiben (Flash hat nur begrenzt viele
# Schreibzyklen) UND mitten im LVGL-Callback für die Dauer des
# Datei-Zugriffs zu blockieren.
# ---------------------------------------------------------------------------
_dirty_cfg = None
_dirty_since = None
DEBOUNCE_S = 2


def load():
    if _dirty_cfg is not None:
        # Es gibt eine per request_save() vorgemerkte, aber noch nicht auf
        # den Flash geschriebene Änderung - JEDER Aufrufer von load() soll
        # trotzdem sofort den NEUEN Stand sehen (z.B. eine Web-Seite, die
        # kurz nach einer Helligkeits-Slider-Bewegung geladen wird), nicht
        # die ältere, physisch gespeicherte Version. _dirty_cfg kommt
        # selbst aus einem früheren load()-Aufruf (siehe request_save()-
        # Aufrufer) und ist daher bereits vollständig mit DEFAULTS gemergt -
        # kein erneutes _merge_defaults()/_migrate_widget_fields() nötig.
        return _dirty_cfg
    cfg = _load_raw()
    cfg = _merge_defaults(cfg, DEFAULTS)
    _migrate_mode(cfg)
    _migrate_atom_config(cfg)
    _migrate_atom_switches_to_relay_pairs(cfg)   # ganz alte Einzel-Dashboard-Config
    _migrate_dashboard_profiles(cfg)
    _migrate_plant_pages(cfg)
    _migrate_missing_dashboards(cfg)
    _migrate_sensor_tiles(cfg)
    _migrate_atom_switch_widgets(cfg)            # je Dashboard-Profil
    _drop_foreign_widgets(cfg)
    _migrate_widget_fields(cfg)
    _drop_obsolete_keys(cfg)
    return cfg


# Alte, nach Quelle getrennte Kachel-Typen -> zusammengefasste Typen
# "climate"/"air_quality" mit Quelle im Feld "sensor" (Aufräumen).
_LEGACY_SENSOR_TILES = {
    "climate_ext": ("climate", "url"),
    "hub_climate": ("climate", None),        # sensor ("hubN") bleibt
    "hub_air_quality": ("air_quality", None),
    "air_quality_ext1": ("air_quality", "ext1"),
    "air_quality_ext2": ("air_quality", "ext2"),
    "air_quality_ext3": ("air_quality", "ext3"),
    "air_quality_ext4": ("air_quality", "ext4"),
    "air_quality_ext5": ("air_quality", "ext5"),
}
_OLD_CLIMATE_EXT_DEFAULT_URL = "http://192.168.1.30"


def _migrate_sensor_tiles(cfg):
    """Stellt alte Kachel-Typen auf die zusammengefassten Typen um
    (idempotent). Nie benutzte, deaktivierte Platzhalter (Luftqualität
    Extern 1-5, Raumklima Extern mit der Beispiel-Adresse) werden dabei
    entfernt - sie wären sonst nur Ballast im Editor; jede aktive oder
    vom Nutzer eingerichtete Kachel bleibt erhalten."""
    for profile in (cfg.get("screens", {}) or {}).get("dashboards", []) or []:
        widgets = profile.get("widgets") or []
        kept = []
        for w in widgets:
            wtype = w.get("type")
            if wtype in ("climate", "air_quality") and not w.get("sensor"):
                w["sensor"] = "internal"
            legacy = _LEGACY_SENSOR_TILES.get(wtype)
            if legacy is None:
                kept.append(w)
                continue
            new_type, sensor = legacy
            unused = not w.get("enabled") and (
                wtype.startswith("air_quality_ext")
                or (wtype == "climate_ext" and (w.get("base_url") or "") in ("", _OLD_CLIMATE_EXT_DEFAULT_URL)))
            if unused:
                continue
            w["type"] = new_type
            if sensor is not None:
                w["sensor"] = sensor
            elif not w.get("sensor"):
                w["sensor"] = "hub1"
            if wtype == "climate_ext" and w.get("title") == "RAUMKLIMA EXT.":
                del w["title"]
            kept.append(w)
        profile["widgets"] = kept


def _migrate_atom_config(cfg):
    """Ganz alte Configs: EIN "atom"-Key statt der Liste "atom_boards". Idempotent."""
    legacy = cfg.pop("atom", None)
    if not isinstance(legacy, dict):
        return
    boards = cfg.setdefault("atom_boards", [])
    if boards and boards[0].get("base_url"):
        return
    if not boards:
        boards.append({})
    boards[0]["name"] = boards[0].get("name") or "Atom-Switch-1"
    boards[0]["base_url"] = legacy.get("base_url", "")
    boards[0]["enabled"] = legacy.get("enabled", False)


def _migrate_atom_switch_widgets(cfg):
    """Alte Einzel-Schalter (ha_switch mit backend "atom", je ein Relais) zu
    EINER relay_pair-Kachel (Board 1) zusammenfuehren - je Dashboard-Profil.
    Titel werden zu den Relais-Beschriftungen, Position/an-aus vom ersten.
    Laeuft vor _migrate_widget_fields(), damit dort kein zweites
    atom1_switches angehaengt wird. Idempotent."""
    for profile in (cfg.get("screens", {}) or {}).get("dashboards", []) or []:
        widgets = profile.get("widgets") or []
        legacy = [w for w in widgets if w.get("type") == "ha_switch" and w.get("backend") == "atom"]
        if not legacy:
            continue
        legacy.sort(key=lambda w: w.get("relay_id") or 0)
        first = legacy[0]
        labels = [w.get("title") or ("Relais %s" % w.get("relay_id", "?")) for w in legacy][:2]
        while len(labels) < 2:
            labels.append("Relais %d" % (len(labels) + 1))
        insert_at = widgets.index(first)
        for w in legacy:
            widgets.remove(w)
        if any(w.get("id") == "atom1_switches" for w in widgets):
            continue
        widgets.insert(insert_at, {
            "id": "atom1_switches", "type": "relay_pair",
            "position": first.get("position", "r1-c1"), "board_index": 0, "labels": labels,
            "enabled": any(w.get("enabled", True) for w in legacy),
        })


def _migrate_mode(cfg):
    """Betriebsart in der Config festhalten (edition.py hat sie beim Start
    schon aus derselben Datei gelesen bzw. bei alten Configs erraten) und
    "parked_screens" anlegen. Idempotent."""
    if cfg.get("mode") not in edition.MODES:
        cfg["mode"] = edition.NAME
    if not isinstance(cfg.get("parked_screens"), dict):
        cfg["parked_screens"] = {}
    cfg["parked_screens"].pop(cfg["mode"], None)   # die aktive liegt in "screens"


def switch_mode(cfg, new_mode):
    """Betriebsart wechseln (Web-UI /system): Dashboards der bisherigen
    Betriebsart parken, die der neuen zurückholen (oder deren Standard).
    Wirkt nach dem Neustart, den der Aufrufer auslöst. -> True bei Wechsel."""
    if new_mode not in edition.MODES or new_mode == cfg.get("mode"):
        return False
    parked = cfg.get("parked_screens")
    if not isinstance(parked, dict):
        parked = cfg["parked_screens"] = {}
    parked[cfg.get("mode") or edition.NAME] = cfg.get("screens")
    cfg["screens"] = parked.pop(new_mode, None) or default_screens(new_mode)
    cfg["mode"] = new_mode
    return True


def _drop_foreign_widgets(cfg):
    """Kacheln entfernen, die es in der aktiven Betriebsart nicht gibt (siehe
    edition.py) - z.B. nach einem Wechsel von tab5-online/tab5-hmi oder
    tab5-dash. Betrifft nur cfg["screens"], die geparkten Dashboards der
    anderen Betriebsart bleiben unangetastet. Klima/Luftqualität bleiben nur
    mit einer hier verfügbaren Quelle. Idempotent."""
    for profile in (cfg.get("screens", {}) or {}).get("dashboards", []) or []:
        kept = []
        for w in profile.get("widgets") or []:
            wtype = w.get("type")
            if wtype not in edition.WIDGET_TYPES:
                continue
            if wtype in ("climate", "air_quality") and (w.get("sensor") or "internal") not in edition.TILE_SOURCES:
                continue
            kept.append(w)
        profile["widgets"] = kept


def _drop_obsolete_keys(cfg):
    """Nicht mehr benutzte Einstellungen entfernen (Messwerte nur noch im RAM,
    kein SD-Logging, keine Web-Grafik mehr) - idempotent."""
    cfg.pop("sd_logging", None)
    # Sensor-Hub (NanoC6) ist stillgelegt - ein altes "enabled": true würde
    # die externen Quellen (Adresse unter /sensors) lahmlegen
    hub = cfg.get("sensor_hub")
    if isinstance(hub, dict) and hub.get("enabled"):
        hub["enabled"] = False
    # Diagramm-Widgets: Zeitraum max. 6 h (Länge des RAM-Verlaufs)
    for profile in (cfg.get("screens", {}) or {}).get("dashboards", []) or []:
        for w in profile.get("widgets", []) or []:
            try:
                if int(w.get("range_s", 0)) > 21600:
                    w["range_s"] = 21600
            except (TypeError, ValueError):
                pass
    rs = cfg.get("room_sensor")
    if isinstance(rs, dict):
        # "mode"/"recheck_local_every_s": frühere Fernquelle (T-Display-S3), entfernt
        for k in ("sd_log_interval_s", "web_chart_hours", "history_max_points", "mode", "recheck_local_every_s"):
            rs.pop(k, None)


# ---------------------------------------------------------------------------
# load_readonly(): gecachte, NUR-LESE-Variante von load() fuer haeufig
# aufgerufene Stellen (Web-Polling, Watchdog, Logging-Tasks). load() parst
# bei JEDEM Aufruf die ganze config.json (~10 KB) und fuehrt alle Migrationen
# aus - bei mehreren offenen Browser-Tabs mit 4-5s-Polling sind das viele
# Parse-Vorgaenge pro Minute. Das zurueckgegebene Dict wird GETEILT: NIE
# veraendern (wer aendern will, nimmt load() und speichert mit save()).
# ---------------------------------------------------------------------------
RO_CACHE_TTL_MS = 5000
_ro_cache = None
_ro_cache_ms = 0


def _now_ms():
    if time is None:
        return 0
    if hasattr(time, "ticks_ms"):
        return time.ticks_ms()
    return int(time.time() * 1000)


def _ticks_diff_ms(a, b):
    if time is not None and hasattr(time, "ticks_diff"):
        return time.ticks_diff(a, b)
    return a - b


def load_readonly():
    global _ro_cache, _ro_cache_ms
    if _dirty_cfg is not None:
        return _dirty_cfg  # ausstehende (noch nicht geschriebene) Aenderung sofort sichtbar
    now = _now_ms()
    if _ro_cache is not None and _ticks_diff_ms(now, _ro_cache_ms) < RO_CACHE_TTL_MS:
        return _ro_cache
    _ro_cache = load()
    _ro_cache_ms = now
    return _ro_cache


def _invalidate_ro_cache():
    global _ro_cache
    _ro_cache = None


def _try_read_json(path):
    """Liefert das geparste Dict oder None (Datei fehlt/kaputt/leer)."""
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except OSError:
        return None  # Datei existiert nicht - normal (z.B. erster Start)
    except Exception as e:
        print("config: %s ist beschaedigt (%r)" % (path, e))
        return None


def _load_raw():
    """Liest die Config mit Rueckfall-Kette: config.json -> config.json.tmp
    (fertig geschrieben, aber noch nicht umbenannt - Stromausfall mitten in
    save()) -> config.json.bak (vorherige Fassung). Frueher wurde bei JEDEM
    Lesefehler still auf leere Defaults zurueckgefallen - und der naechste
    save() hat die (eigentlich noch rettbare) Config dann endgueltig
    ueberschrieben."""
    cfg = _try_read_json(CONFIG_PATH)
    if cfg is not None:
        return cfg
    for suffix in (CONFIG_TMP_SUFFIX, CONFIG_BAK_SUFFIX):
        cfg = _try_read_json(CONFIG_PATH + suffix)
        if cfg is not None:
            print("config: %s nicht lesbar - verwende %s" % (CONFIG_PATH, CONFIG_PATH + suffix))
            return cfg
    return {}


def _remove_quiet(path):
    try:
        _os.remove(path)
    except OSError:
        pass


def _write_atomic(cfg):
    """config.json ersetzen, OHNE dass sie zwischendurch leer/halb ist:
    1) komplett nach .tmp schreiben (nur wenn das klappt, geht es weiter),
    2) alte config.json -> .bak (FAT verweigert Umbenennen auf eine
       existierende Datei, daher .bak vorher entfernen),
    3) .tmp -> config.json.
    Bricht der Strom irgendwo ab, existiert immer mindestens eine
    vollstaendige Fassung (siehe _load_raw())."""
    tmp = CONFIG_PATH + CONFIG_TMP_SUFFIX
    bak = CONFIG_PATH + CONFIG_BAK_SUFFIX
    with open(tmp, "w") as f:
        json.dump(cfg, f)
    try:
        _os.stat(CONFIG_PATH)
        have_old = True
    except OSError:
        have_old = False
    if have_old:
        _remove_quiet(bak)
        _os.rename(CONFIG_PATH, bak)
    _os.rename(tmp, CONFIG_PATH)


def save(cfg):
    """
    WICHTIG: Darf NIEMALS eine unbehandelte Exception werfen. Ein Aufrufer
    ist u.a. ein LVGL-Event-Callback (z.B. Helligkeits-Slider) über
    m5ui/port.py::task_handler - eine Exception dort hat sich als fatal
    herausgestellt: sie reißt den kompletten m5ui/LVGL-Scheduler mit
    ("RuntimeError: schedule queue full" als Folgefehler direkt danach im
    Log), was auch die gesamte übrige asyncio-Verarbeitung (inkl. Web-
    Server, der dadurch für den Browser unerreichbar wurde) lahmgelegt hat.
    Ursache des ursprünglichen ENODEV-Fehlers: "/" ist auf dieser Firmware
    nur ein virtueller Wurzel-Mountpunkt (siehe `os.listdir("/")` ->
    ["system", "flash"]) - der eigentlich beschreibbare interne Speicher
    liegt unter "/flash" (siehe CONFIG_PATH oben). Der try/except bleibt
    trotzdem als Sicherheitsnetz stehen: sollte sich der Mountpunkt in
    einer künftigen Firmware-Version nochmal ändern, geht dadurch nur die
    Persistenz verloren (Einstellung gilt nur für die aktuelle Sitzung)
    statt die komplette Oberfläche mitzureißen.

    Schreibt SOFORT und SYNCHRON - für Änderungen, die unmittelbar
    anderswo sichtbar sein müssen (z.B. bevor main.py::request_reload()
    das Dashboard mit der gerade gespeicherten config.json neu aufbaut,
    siehe web_server.py-Routen) oder die nur EINMAL passieren (kein
    Debounce-Vorteil). Für potenziell sehr schnell wiederholte Aufrufe
    (z.B. ein per Touch gezogener Slider) stattdessen request_save()
    weiter unten verwenden.
    """
    _invalidate_ro_cache()
    try:
        _write_atomic(cfg)
    except Exception as e:
        print("config.save(): Speichern fehlgeschlagen (Einstellung bleibt nur für diese "
              "Sitzung aktiv):", repr(e))


def request_save(cfg):
    """Wie save(cfg), aber gebündelt (siehe Modul-Docstring oben zum
    Debounce) - merkt cfg nur als "zu speichern" vor, der eigentliche
    Schreibvorgang passiert erst über flush_pending(), spätestens
    DEBOUNCE_S Sekunden nach der LETZTEN request_save()-Änderung. Für
    Aufrufer aus einem LVGL-Event-Callback gedacht, die potenziell SEHR
    SCHNELL hintereinander aufgerufen werden (z.B. der Helligkeits-Slider
    im Burger-Menü) - direktes save() bei JEDEM einzelnen Slider-Event
    würde sowohl den Flash unnötig oft beschreiben als auch bei jedem
    Event kurz blockieren (Datei-I/O mitten im LVGL-Callback). load()
    gibt eine noch ausstehende Änderung sofort zurück (siehe dort), sie
    ist für andere Aufrufer also nicht "unsichtbar", nur noch nicht
    physisch geschrieben."""
    global _dirty_cfg, _dirty_since
    _dirty_cfg = cfg
    _invalidate_ro_cache()
    if time is not None:
        _dirty_since = time.time()  # bei JEDEM Aufruf neu gesetzt (echtes Debounce, kein Throttle) -
        # der Schreibvorgang wartet auf DEBOUNCE_S Sekunden Stille NACH
        # der letzten Änderung, erfasst also den endgültigen Endzustand
        # (z.B. die Slider-Position beim Loslassen), nicht einen
        # Zwischenstand mitten in der Bewegung.


def flush_pending(force=False):
    """Schreibt eine per request_save() vorgemerkte Änderung, FALLS seit
    der letzten request_save()-Änderung mind. DEBOUNCE_S Sekunden Stille
    vergangen sind (oder force=True, z.B. main.py vor einem Neustart über
    /system/reboot, damit eine gerade erst gezogene, aber noch nicht
    geschriebene Änderung nicht verloren geht) - von main.py periodisch
    aufgerufen (siehe main.py::config_save_debounce_task()). Reine No-Op,
    wenn gerade nichts aussteht."""
    global _dirty_cfg, _dirty_since
    if _dirty_cfg is None:
        return
    if not force and (time is None or (time.time() - _dirty_since) < DEBOUNCE_S):
        return
    cfg_to_save = _dirty_cfg
    _dirty_cfg = None
    _dirty_since = None
    save(cfg_to_save)


def _clone(obj):
    """Tiefe Kopie fuer JSON-artige Daten (dict/list/Grundtypen) - dieses Modul
    hat kein copy.deepcopy() (nicht in jeder MicroPython-Firmware vorhanden)."""
    if isinstance(obj, dict):
        return {k: _clone(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clone(v) for v in obj]
    return obj


def _merge_defaults(cfg, defaults):
    """Fehlende Schluessel aus DEFAULTS auffuellen. Werte, die NICHT aus der
    Datei kommen, werden KOPIERT: frueher zeigte das Ergebnis dafuer direkt auf
    die Objekte in DEFAULTS (dict(defaults) ist nur eine flache Kopie) - wer die
    Config dann im Speicher veraenderte (z.B. Notiz abhaken), veraenderte
    damit unbemerkt die Standardwerte des ganzen Programms."""
    result = {}
    for k, dv in defaults.items():
        if k in cfg:
            v = cfg[k]
            if isinstance(v, dict) and isinstance(dv, dict):
                result[k] = _merge_defaults(v, dv)
            else:
                result[k] = v
        else:
            result[k] = _clone(dv)
    for k, v in cfg.items():
        if k not in result:
            result[k] = v
    return result


def _migrate_atom_switches_to_relay_pairs(cfg):
    """Frühere Version: Licht/Steckdose waren zwei GETRENNTE ha_switch-
    Widgets (jeweils backend="atom", eigener relay_id) - jetzt EIN
    "relay_pair"-Widget pro physischem Atom-Board (Phase C). Führt gefundene Alt-Widgets zu GENAU EINEM relay_pair-
    Widget zusammen (board_index=0, da es vorher nur ein einziges Board
    gab), unter Beibehaltung selbst vergebener Titel als "labels" und der
    Position/aktiviert-Status des ERSTEN (niedrigste relay_id) Alt-
    Widgets. Läuft VOR _migrate_widget_fields(), damit dessen "fehlt
    komplett -> aus DEFAULTS anhängen"-Regel nicht zusätzlich ein
    doppeltes relay_pair-Widget für board_index=0 anhängt. Reine No-Op,
    sobald einmal migriert (dann gibt es keine ha_switch/atom-Widgets
    mehr zu finden).

    WICHTIG: liest über .get() statt .setdefault() - .setdefault() hätte
    den alten Einzel-Schlüssel "dashboard" nach der Umstellung auf
    mehrere Profile (siehe _migrate_dashboard_profiles()) bei JEDEM
    weiteren Hochfahren künstlich als leeres {"widgets": []} wieder
    angelegt (reiner Lesezugriff, der versehentlich schreibt) - das hat
    _migrate_dashboard_profiles() fälschlich glauben lassen, es gäbe noch
    echte Alt-Daten zu migrieren, und die bereits migrierten "dashboards"
    mit einer leeren Neu-Migration überschrieben (dabei gingen alle
    nutzereigenen Widgets verloren, nur die Katalog-Standardwidgets kamen
    zurück) - beim Testen aufgefallen-Empfehlung, jede
    Migration auf Idempotenz zu prüfen."""
    widgets = cfg.get("screens", {}).get("dashboard", {}).get("widgets", [])
    legacy_widgets = [w for w in widgets if w.get("type") == "ha_switch" and w.get("backend") == "atom"]
    if not legacy_widgets:
        return
    legacy_widgets.sort(key=lambda w: w.get("relay_id") or 0)
    first = legacy_widgets[0]
    labels = [w.get("title") or ("Relais %s" % w.get("relay_id", "?")) for w in legacy_widgets]
    merged = {
        "id": "atom1_switches",
        "type": "relay_pair",
        "position": first.get("position", "r3-c3"),
        "board_index": 0,
        "labels": labels,
        "enabled": any(w.get("enabled", True) for w in legacy_widgets),
    }
    insert_at = widgets.index(first)
    for w in legacy_widgets:
        widgets.remove(w)
    widgets.insert(insert_at, merged)


def _migrate_dashboard_profiles(cfg):
    """Frühere Version: EIN Dashboard (cfg["screens"]["dashboard"]) - jetzt
    "dashboards", eine Liste mit genau 2 Profilen (Multi-Dashboard-
    Feature, z.B. Arbeit/Zuhause, umschaltbar ohne Widgets neu
    einzutragen). Das bisherige Dashboard wird 1:1 in BEIDE Profile
    kopiert (über JSON, siehe _clone_default_dashboard_widgets()-Docstring
    für die Begründung - kein geteiltes Objekt zwischen beiden Profilen) -
    nichts geht verloren, "Dashboard 2" kann der Nutzer danach frei
    umbauen. Läuft VOR _migrate_widget_fields(), damit dessen Default-
    Auffüll-Logik schon die neue "dashboards"-Struktur vorfindet.

    WICHTIG: KEIN "schon migriert"-Guard über cfg["screens"]["dashboards"]
    selbst (anders als z.B. bei _migrate_atom_config()) - _merge_defaults()
    oben füllt "dashboards" bei einer alten config.json bereits MIT
    FRISCHEN STANDARD-PROFILEN auf (da "dashboards" ein neuer Top-Level-
    Key in DEFAULTS ist, den die alte gespeicherte config.json noch nicht
    hat), BEVOR diese Funktion überhaupt läuft - ein Guard "ist schon
    gefüllt?" würde also fälschlich JEDES ERSTE Hochfahren nach dem
    Update überspringen und die echten, gerade erst gefundenen Nutzer-
    Widgets stillschweigend verwerfen. Der korrekte Guard ist stattdessen
    "gibt es überhaupt noch die alte, einzelne 'dashboard'-Angabe zu
    migrieren" (siehe legacy-Prüfung unten) - danach wird "dashboards"
    IMMER aus der gefundenen Legacy-Angabe neu aufgebaut, auch wenn schon
    (Default-)Werte drinstehen. Reine No-Op ab dem zweiten Hochfahren
    (dann gibt es "dashboard" nicht mehr, nur noch "dashboards")."""
    screens = cfg.setdefault("screens", {})
    legacy = screens.pop("dashboard", None)
    if legacy is None:
        return
    profile1 = legacy
    profile1["id"] = "dashboard1"
    profile1.setdefault("name", "Dashboard 1")
    profile2 = json.loads(json.dumps(legacy))
    profile2["id"] = "dashboard2"
    profile2["name"] = "Dashboard 2"
    screens["dashboards"] = [profile1, profile2]
    screens.setdefault("active_dashboard_id", "dashboard1")


# Frühere feste Seiten (hmi): Name -> Kachel-Typ der Seite
_PLANT_PAGES = {"Kaelteanlage": "hub_lgph", "Kuehler h,x": "hub_hx"}
_LGPH_SETTING_KEYS = ("refrigerant", "pressure_mode", "eta_is", "water_flow_m3h", "water_cp",
                      "energy_meters", "eta_motor")


def _page_tile(profile, tile_type):
    """Die eine eingeschaltete Kachel einer unveränderten festen Seite
    (sonst None - dann hat der Nutzer die Seite selbst umgebaut)."""
    on = [w for w in profile.get("widgets", []) if w.get("enabled", True)]
    if len(on) == 1 and on[0].get("type") == tile_type:
        return on[0]
    return None


def _migrate_plant_pages(cfg):
    """Höchstens MAX_DASHBOARDS Dashboards. Die früheren festen Seiten
    "Kaelteanlage" (Dashboard 4, log p-h über die ganze Seite) und "Kuehler
    h,x" (Dashboard 5) entfallen: Dashboard 4 wird ein normales Dashboard
    mit den Diagrammen als 2x2-Kacheln oben und ihren Leistungsdaten (2x1)
    darunter - die Einstellungen der log-p-h-Kachel bleiben erhalten.
    Weitere Profile ab dem fünften werden entfernt. Idempotent (danach gibt
    es weder die Namen noch ein fünftes Profil)."""
    screens = cfg.setdefault("screens", {})
    profiles = screens.get("dashboards")
    if not isinstance(profiles, list):
        return
    lgph_tile = hx_tile = None
    page4 = None
    keep = []
    for p in profiles:
        page_type = _PLANT_PAGES.get(p.get("name"))
        if page_type == "hub_hx" and p.get("id") == "dashboard5":
            hx_tile = _page_tile(p, "hub_hx")
            continue                       # Seite "Kuehler h,x" entfällt
        if page_type == "hub_lgph" and p.get("id") == "dashboard4":
            lgph_tile = _page_tile(p, "hub_lgph")
            page4 = p
        keep.append(p)
    del keep[MAX_DASHBOARDS:]
    profiles[:] = keep
    if page4 is not None and page4 in keep and lgph_tile is not None:
        # Unveränderte Seite -> normales Dashboard (eine selbst umgebaute
        # Seite bleibt, wie sie ist; nur die Kacheln werden auf 2x2 begrenzt)
        page4["name"] = "Dashboard %d" % (keep.index(page4) + 1)
        # Hochkant wieder automatisch aus dem Querformat ableiten
        page4.pop("portrait_layout", None)
        page4.pop("portrait_rows", None)
        widgets = page4.setdefault("widgets", [])
        lgph_tile.update({"position": "r1-c1", "col_span": 2, "row_span": 2})
        values = {"id": "lgph_values", "type": "hub_lgph_values", "position": "r3-c1",
                  "col_span": 2, "row_span": 1, "enabled": True}
        for k in _LGPH_SETTING_KEYS:
            if k in lgph_tile:
                values[k] = json.loads(json.dumps(lgph_tile[k]))
        widgets.append(values)
        if hx_tile is not None:
            hx = dict(hx_tile)
            hx.update({"position": "r1-c3", "col_span": 2, "row_span": 2})
            widgets.append(hx)
            widgets.append({"id": "hx_values", "type": "hub_hx_values", "position": "r3-c3",
                            "col_span": 2, "row_span": 1, "enabled": True})
        for w in widgets:
            w.pop("portrait", None)
    ids = [p.get("id") for p in keep]
    if screens.get("active_dashboard_id") not in ids and ids:
        screens["active_dashboard_id"] = ids[0]


def _migrate_missing_dashboards(cfg):
    """Hängt alle Standard-Profile aus DEFAULTS an, deren id in der
    gespeicherten config.json noch fehlt (z.B. "dashboard4" auf einem Gerät,
    das bisher nur 3 Profile gespeichert hat). Rein additiv und idempotent -
    vorhandene Profile bleiben unangetastet."""
    profiles = cfg.setdefault("screens", {}).setdefault("dashboards", [])
    existing = set(p.get("id") for p in profiles)
    for default_profile in DEFAULTS["screens"]["dashboards"]:
        if default_profile.get("id") not in existing:
            profiles.append(json.loads(json.dumps(default_profile)))


def _migrate_widget_fields(cfg):
    """Behebt ein wiederkehrendes Problem: _merge_defaults() oben mischt
    nur fehlende TOP-LEVEL-Keys ein - eine Liste wie "screens.dashboard.
    widgets" wird komplett 1:1 aus der gespeicherten config.json
    übernommen, sobald sie einmal existiert. Wird später ein neues Feld zu
    einem in DEFAULTS bereits vorhandenen Widget hinzugefügt (z.B.
    "backend"/"relay_id" bei den Schalter-Widgets, als das Atom-Relais-
    Board dazukam), erreicht dieses Feld ein Gerät, das schon einmal eine
    config.json gespeichert hat, NIEMALS automatisch - sichtbar z.B.
    daran, dass ein Schalter-Widget sich nicht mit dem echten Relais
    synchronisiert, weil es beim fehlenden "backend"-Feld auf den alten
    Home-Assistant-Pfad zurückfällt.

    Holt für jedes gespeicherte Widget (per "id" gegen DEFAULTS
    abgeglichen) alle Felder nach, die im Default-Eintrag existieren, im
    gespeicherten aber fehlen - OHNE etwas zu überschreiben, das der
    Nutzer bereits selbst gesetzt hat (Position, enabled, Titel, ein
    bewusst gewähltes anderes Backend, ...).

    ZUSÄTZLICH (das hat gerade tatsächlich gefehlt): fügt jedes Widget aus
    DEFAULTS, das in der gespeicherten Liste noch GAR NICHT vorkommt (z.B.
    "climate_ext", ein komplett neuer Katalog-Eintrag, den es vorher nicht
    gab), am Ende hinzu - sonst bleibt ein neu hinzugefügter Widget-Typ auf
    einem Gerät, das schon einmal eine config.json gespeichert hat, für
    immer unsichtbar im /dashboard-Editor, ganz unabhängig davon, wie gut
    die Seite sonst aufgeräumt ist.

    DRITTENS: räumt bekannte, inzwischen entfernte fest einprogrammierte
    Alt-Titel auf (siehe _STALE_HARDCODED_TITLES) - z.B. war "PC STATUS"
    früher als Text direkt in config.py hinterlegt, damit ein Gerät mit
    bereits gespeicherter config.json den späteren, übersetzbaren Titel
    ("Computer Status"/"Computer Status" je nach Sprache) nie zu sehen
    bekäme, weil der alte feste Titel weiterhin Vorrang hätte (exakt das
    Problem, das schon bei LICHT/STECKDOSE/RAUMKLIMA EXT. auftrat) - nur
    entfernt, wenn der gespeicherte Titel GENAU dem alten Hardcode
    entspricht, ein selbst gewählter Titel bleibt also unangetastet.

    Läuft seit dem Multi-Dashboard-Feature (siehe
    _migrate_dashboard_profiles()) für JEDES der (genau 2) Profile
    einzeln - jedes Profil bekommt unabhängig dieselben fehlenden Felder/
    neuen Widget-Typen nachgezogen, unabhängig davon, wie unterschiedlich
    der Nutzer die beiden Profile inzwischen bestückt hat."""
    default_widgets_by_id = {w["id"]: w for w in _DEFAULT_DASHBOARD_WIDGETS}
    profiles = cfg.setdefault("screens", {}).setdefault("dashboards", [])
    for profile in profiles:
        widgets = profile.setdefault("widgets", [])
        existing_ids = set()
        for w in widgets:
            existing_ids.add(w.get("id"))
            default_w = default_widgets_by_id.get(w.get("id"))
            if not default_w:
                continue
            for key, value in default_w.items():
                w.setdefault(key, value)
            stale_title = _STALE_HARDCODED_TITLES.get(w.get("id"))
            if stale_title is not None and w.get("title") == stale_title:
                del w["title"]

        for widget_id, default_w in default_widgets_by_id.items():
            if widget_id not in existing_ids:
                widgets.append(dict(default_w))


# Frühere fest einprogrammierte Titel, die inzwischen durch übersetzbare
# STRINGS-Fallbacks ersetzt wurden (siehe _migrate_widget_fields()-
# Docstring, Punkt DRITTENS) - bei Bedarf hier weitere Einträge ergänzen,
# falls nochmal ein hart codierter Titel nachträglich übersetzbar gemacht
# wird.
_STALE_HARDCODED_TITLES = {
    "licht": "LICHT",
    "steckdose": "STECKDOSE",
    "climate_ext": "RAUMKLIMA EXT.",
    "pc_status": "PC STATUS",
}
