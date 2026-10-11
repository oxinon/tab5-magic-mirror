# Architektur

Diese Datei erklärt, **wie** das tab5-dash-Projekt intern funktioniert:
welche Datei wofür zuständig ist, wie Daten vom Sensor bis auf den Bildschirm
bzw. in den Browser fließen, welche Threads/Tasks es gibt und warum manche
Entscheidungen so getroffen wurden, wie sie getroffen wurden. Sie richtet sich
an jemanden, der den Code verändern will, nicht an Endanwender - dafür siehe
[README.md](README.md) (Hardware, Setup, Features, API).

Ein Architektur-**Diagramm** (Kästen + Pfeile) findest du zusätzlich als
Artefakt: <https://claude.ai/artifact/QTfqCDhWReN1qu94DymJgr>. Es stammt aus
einem früheren Stand (noch mit separatem Sensor-Dashboard); dieses Dokument
ist maßgeblich.

---

## 1. Der große Überblick

Das Programm ist eine **einzige MicroPython-Anwendung**, die auf dem Tab5
(ESP32-P4) läuft und zwei Gesichter hat:

1. **Auf dem Bildschirm**: ein Vollbild-LVGL-Dashboard mit frei
   konfigurierbaren Kacheln (Uhr, Wetter, Sensoren, Diagramme, ...), in bis zu
   vier Profilen ("Dashboard 1-4").
2. **Im Browser**: ein Web-UI auf demselben Gerät, über das man diese
   Dashboards einrichtet, Sensoren konfiguriert, WLAN einstellt usw., plus
   eine JSON-API (u.a. `/api/all`).

Beide Gesichter laufen **im selben Prozess, im selben Haupt-Thread**, über
eine gemeinsame `asyncio`-Ereignisschleife. Es gibt keinen Cloud-Dienst, keine
Companion-App und (mit einer Ausnahme, siehe Abschnitt 3) keine zusätzlichen
Threads.

```
main.py  ─────────────────────────────────────────────────────────
   │  boot: WLAN, NTP, Sensoren initialisieren
   │  startet dann ALLE Tasks nebenläufig über asyncio.create_task():
   │
   ├─ LVGL-Dashboard (Kacheln, Touch, Burger-Menü)     ┐
   ├─ web_server.run()  (HTTP-Server, uasyncio)        │  EIN Thread,
   ├─ lokaler Sensor-Log-Task (20s)                     │  EINE
   ├─ externer Sensor-Log-Task (20s)                    │  Ereignis-
   ├─ WLAN-Watchdog, Config-Autosave, Statusleiste, ... │  schleife
   └─ Auslastungs-Monitor, Lärmpegel-Task, ...          ┘
```

Das ist bewusst so: LVGL ist **nicht thread-sicher**. Jeder Code, der ein
LVGL-Objekt anfasst (`.set_text()`, ein Widget erzeugen, `.invalidate()`, ...),
muss im Haupt-Thread laufen. `asyncio` erlaubt trotzdem "gleichzeitiges"
Arbeiten, weil einzelne Tasks bei jedem `await` kurz die Kontrolle abgeben -
kooperatives Multitasking, kein echter Parallelbetrieb. Die Kehrseite: alles,
was im Haupt-Thread blockiert (große Chart-Neuaufbauten, lange Datei-Zugriffe,
Mikrofon-Aufnahmen), verzögert Display, Touch und Web-Server gleichermaßen -
siehe Auslastungs-Monitor in Abschnitt 2.

---

## 2. Boot-Reihenfolge (main.py)

`main.py` ist der Einstiegspunkt. Grob in dieser Reihenfolge:

1. **Früh-Boot**: WLAN-Verbindungsversuch anstoßen (`wifi_manager.py`), dabei
   möglichst wenig Zeit bis zum ersten sichtbaren Bild verstreichen lassen.
2. **Config laden** (`config.py::load()`) - füllt fehlende Schlüssel
   rekursiv mit `DEFAULTS` auf und führt Migrationen aus (z.B. fehlende
   Dashboard-Profile nachziehen, siehe Abschnitt 8).
3. **Sensoren initialisieren**: lokaler BME688 (`sensors/bme680_driver.py` +
   `sensors/iaq_tracker.py`), BMI270-Beschleunigungssensor, Mikrofon
   (`sensors/microphone.py`) - jeweils mit Verfügbarkeits-Check.
4. **NTP-Zeitsync** versuchen (`ntp_clock.py`) - nicht kritisch für den
   Boot-Erfolg, wird später nachgeholt/täglich aufgefrischt.
5. **Dashboard aufbauen** (das zuletzt aktive Profil laut
   `screens.active_dashboard_id`).
6. **Alle Hintergrund-Tasks starten**, jeweils über einen gemeinsamen
   Supervisor `_supervised(name, coro_fn, *args)` (siehe unten).
7. `main()` bleibt in einer Keep-Alive-Schleife, damit `asyncio.run()` nicht
   zurückkehrt.

### Dashboard-Wechsel

Tab in der Statusleiste und Burger-Menü rufen `_switch_dashboard_profile()`
direkt auf. Wischgeste (`lv.EVENT.GESTURE` auf der Page) und automatischer
Wechsel (`dashboard_rotate_task`, `screens.auto_rotate_s`) merken den Wechsel
nur vor (`_pending_switch`); `dashboard_switch_task` führt ihn alle 50 ms
außerhalb des Touch-Ereignisses aus. Der automatische Wechsel setzt nur
`_runtime_profile_id` und speichert nichts. `_build_dashboard_screen()` liest
die Konfiguration aus `config.load_readonly()` (Cache, jede Speicherung
leert ihn) statt sie bei jedem Wechsel neu vom Flash zu laden.

### Die laufenden Tasks

| Task | Takt | Zweck |
|---|---|---|
| `accel_task` | 20 Hz | Beschleunigungssensor, STA/LTA-Erschütterungserkennung, ggf. Alarmton |
| `accel_display_task` | 1 s | Beschleunigungs-Kachel aktualisieren |
| `pc_status_task` | 3 s | PC-Status (`aida_sse_server.py`-Endpunkt), entkoppelt vom Grundtakt |
| `network_state_task` | 2 s | Home-Assistant-/Atom-Ergebnisse aus dem Hintergrund anwenden |
| `local_sensor_log_task` | 10 s | BME688 + Mikrofon lesen, in den RAM-Verlauf schreiben, Sensor-Kacheln **sofort** aktualisieren (`_push_sensor_display()`) |
| `external_sensor_log_task` | 20 s | Extern 1/2 über `fetch_worker` abfragen; Ergebnisse werden **jede Sekunde** abgeholt, in die Historie geschrieben und sofort angezeigt |
| `noise_level_task` | 1 s | Mikrofon für das Lärmpegel-Widget - nur solange es auf dem aktiven Dashboard ist (Aufnahme mit `await`, Bänder in Häppchen) |
| `dashboard_refresh_task` | 20 s (4 s in den ersten 90 s) | `refresh()`-Zyklus des Dashboards: Online-Widgets, lokale Sensor-Kacheln, HA |
| `load_monitor_task` | 200 ms | misst die Verspätung der Haupt-Schleife, Zusammenfassung alle 60 s (Log + `/api/load`) |
| `config_save_debounce_task` | 1 s | verzögertes, gesammeltes Schreiben von `config.json` |
| `reload_watcher_task` | 0,5 s | Live-Reload nach Layout-/Theme-/Sprach-Änderungen aus dem Web-UI |
| `status_bar_task` | 1-5 s | WLAN-Symbol, Akku-Symbol |
| `wifi_watchdog_task` | 30 s | siehe Abschnitt 6 |
| `lan_task` | 10 s | LAN-Modul (W5500/PoE) starten und Kabel überwachen - endet sofort, wenn LAN nicht aktiviert ist (`net_config.py`) |
| `web_server.run()` | - | der komplette HTTP-Server (siehe Abschnitt 7) |

Jeder dieser Tasks läuft durch `_supervised()`:

```python
async def _supervised(name, coro_fn, *args):
    while True:
        try:
            await coro_fn(*args)
            return
        except Exception as e:
            print("TASK-ABSTURZ in %s - Neustart in 5s:" % name)
            ...
            await asyncio.sleep(5)
```

Ohne diesen Wrapper würde eine unbehandelte Exception in irgendeinem Task den
ganzen `asyncio`-Loop mitreißen. Mit `_supervised()` startet nur der eine
betroffene Task nach 5 Sekunden neu.

### Auslastungs-Monitor

`load_monitor_task` will alle 200 ms laufen. Kommt er später dran, war der
Haupt-Thread so lange blockiert. Pro Minute werden Durchschnitt, Maximum und
die Anzahl der Stockungen über 100/500 ms ausgewertet und als "entspannt",
"gut ausgelastet" oder "überlastet" eingestuft (Log-Zeile `LAST 60s: ...`,
`/api/load`, Karte "Auslastung" auf `/system`). Genau diese Messung hat
gezeigt, dass das frühere Vollbild-Sensor-Dashboard den Haupt-Thread bei jedem
Refresh 2-4 s blockiert hat - es wurde deshalb durch ein viertes normales
Dashboard-Profil ersetzt.

---

## 3. Threading-Modell: ein Haupt-Thread, ein Hintergrund-Pool

Fast der gesamte Code läuft in **genau einem** Thread (kooperativ über
`asyncio`). Die einzige Ausnahme ist `fetch_worker.py` (3 Worker-Threads):

```
Haupt-Thread (asyncio)                    Hintergrund (_thread, echte Threads)
─────────────────────                     ───────────────────────────────────
LVGL rendern, Touch                       fetch_worker: 3 Worker - HTTP-Calls
Web-Server                       submit() an Wetter/News/HA/externe Sensoren/
refresh()-Zyklen           ──────────►    SD-Lesezugriffe (widget_sources.py, ...)
   liest Ergebnisse         ◄──────────   schreibt NUR ein Daten-Dict zurück,
   per collect_results(ids)               fasst NIEMALS LVGL-Objekte an
```

**Die feste Sicherheitsregel**: Code im Hintergrund-Thread darf niemals
`.set_text()`, Widget-Erzeugung oder sonst einen LVGL-Aufruf machen. Das
Anzeigen passiert immer im Haupt-Thread.

**`collect_results(widget_ids=...)`**: jeder Verbraucher holt nur die
Ergebnisse ab, die er selbst angefordert hat. Früher hat das Dashboard auch die
Ergebnisse von `external_sensor_log_task()` "verschluckt".

**Exponentielles Backoff pro `widget_id`** für nicht antwortende Quellen, mit
einem kurzen, zentralen Backoff für alle Widget-Abrufe (damit ein Fehlschlag
direkt nach dem Boot, WLAN noch nicht da, nicht 30 Minuten nachwirkt).

**Nicht alles gehört in den Pool**: reine Speicherzugriffe (z.B. der
RAM-Verlauf für `/api/all`) werden direkt im Haupt-Thread erledigt. Sind
alle drei Worker mit langsamen Abrufen belegt, würden solche Anfragen sonst
unnötig warten oder leer zurückkommen.

---

## 4. Widget-System (Dashboard am Gerät)

Zwei Klassen:

- **`WidgetCatalogScreen`** (`screens/widget_catalog.py`) - die Basis. Enthält
  das Karten-/Raster-System (`GridLayout`/`Card` aus `widgets/`) und die
  "klassischen" Widget-Typen (Uhr, Kalender, News, Krypto, Wetter, Aktien,
  Zitat, Server-Status, Warnungen, Luftqualität, Elbe-Pegel, EWS, DEFCON,
  Komplimente, Notizen, Umweltstation, Logo, Diagramme, WLED, PC-Status,
  externes Raumklima).
- **`DashboardScreen`** (`screens/dashboard.py`, erbt davon) - ergänzt die
  lokalen Sensor- und Schalter-Typen: Klima, Luftqualität (lokal/Extern 1/2),
  Akustik-Ampel, Equalizer, **Lärmpegel**, Beschleunigung, Home Assistant,
  Atom-Relais-Paar.

### Der Dispatch-Mechanismus

Jede Kachel hat in `config.json` ein `"type"`-Feld. `_build_widget(cfg)`
findet die Baumethode automatisch:

```python
builder = getattr(self, "_build_" + widget_type, None)
```

Für einen neuen Typ reicht eine Methode `_build_<typ>()` (Aufbau) und optional
`_fetch_<typ>()` (Aktualisierung). Ein `try/except` um jeden Builder sorgt
dafür, dass ein fehlerhafter Typ nur diese eine Kachel leer lässt. Für feste
Katalog-Typen braucht es zusätzlich einen Eintrag in `config.py`
(`_DEFAULT_DASHBOARD_WIDGETS`, damit er im Editor erscheint) und in
`web_server.py` (Anzeigename, Kategorie, ggf. Span-Limits); Span-Limits
stehen doppelt in `SPAN_LIMITS`/`ROW_SPAN_LIMITS` (Gerät) und
`DASHBOARD_SPAN_LIMITS`/`DASHBOARD_ROW_SPAN_LIMITS` (Web-UI).

### Aktualisierungswege

1. **Online-Widgets** (Wetter, News, Warnungen, Krypto, ...): über
   `_BACKGROUND_FETCHERS`/`FETCH_INTERVAL_S` (meist 15 min) +
   `fetch_worker.submit()`. Pro Zyklus werden höchstens
   `MAX_FETCHES_PER_CYCLE` (3) neue Abrufe angestoßen, sortiert nach
   Dringlichkeit.
2. **Sensor-Widgets mit eigenem Abruf** (`climate_ext`, `env_sensor_mirror`):
   ebenfalls über `FETCH_INTERVAL_S`, aber mit 20 s, **ohne** Anrechnung auf
   `MAX_FETCHES_PER_CYCLE` (`SENSOR_KINDS`), damit sie nicht von fälligen
   Online-Widgets verdrängt werden. Weil `time.time()` nur Sekunden-Auflösung
   hat und der äußere Takt selbst 20 s ist, gilt eine Toleranz von 2 s
   (`FETCH_TOLERANCE_S`) - sonst würde "19 s vergangen" einen ganzen Zyklus
   überspringen.
3. **Lokale Sensor-Kacheln** (`dashboard.py::_refresh_local_sensors()`):
   bekommen die zuletzt gemessenen Werte aus `main.py`, direkt nach jeder
   Messung (`_push_sensor_display()`) und zusätzlich in jedem `refresh()`.
4. **RAM-Diagramme** (`bar_chart`, `line_chart`, `pressure_diff`): lesen
   direkt aus den `SensorHistory`-Puffern, eigener Timer
   (`CHART_REFRESH_S = 20`, plus `(n % 5) * 2` s Versatz je Kachel).

### Diagramm-Widgets im Detail

`bar_chart`/`line_chart` zeigen eine Messgröße einer Quelle (intern/Extern 1/
Extern 2) über einen wählbaren Zeitraum. `pressure_diff` hat einen festen
Aufbau (Luftdruck Extern 1 minus Extern 2). Die Rohwerte werden **Index-
basiert** in gleich große Buckets aufgeteilt und gemittelt (10/20 Punkte bei
Linie, 6/12 bei Balken, je nach Kachelbreite).

Jede Quelle (intern, Extern 1/2) liefert über `TieredHistory._buf` fein
(letzte Stunde) und grob (3-Minuten-Mittel bis 6 h) als eine Liste - siehe
Abschnitt 5.

**Technische Falle**: `lv.chart.set_point_count()` reallokiert auf dieser
LVGL-Portierung **alle** Serien-Puffer eines Charts. Die Punktanzahl wird
deshalb nur beim Aufbau gesetzt, nie bei jedem Repaint. Große Charts sind
generell teuer (Software-Rendering) - Diagramme bleiben deshalb bewusst
kachelgroß.

### Warnungen-Widget (NINA)

`_build_warnings()` legt einen Rahmen-Container (Höhe = Inhalt) mit einem
Label fester Breite an. Bei aktiver Warnung bekommt der Rahmen die Farbe des
Ereignisses (amber = mittel, rot = schwer/extrem) und einen leicht eingefärbten
Hintergrund. `_fit_warning_text()` misst die Meldung und wählt:
1. die erste Layout-Stufe aus `WARN_LAYOUTS` (Rahmen/Abstand, Schriftgröße),
   bei der der Text in 2 Zeilen passt,
2. sonst die größte Schrift, mit der der **ganze** Text in die Kachel passt
   (der Rahmen wächst auf 3, 4, ... Zeilen),
3. sonst die kleinste Stufe, abgeschnitten an der Kachelunterkante.

Die Textausrichtung folgt der Spalte (`card.align`: links/Mitte/rechts,
Fallback zentriert).

### Lärmpegel-Widget

`_build_noise_level()` zeigt den geschätzten dB-Wert (grün < 55, amber < 70,
rot ab 70 - dieselben Grenzen wie die Akustik-Ampel in
`widgets/sound_light.py`), den Spitzenwert der letzten Minute und je
Frequenzband einen Balken. Die Balkenhöhe ist die Bandverteilung (relativ zum
lautesten Band) mal dem Gesamtpegel, damit ein leiser Raum keine vollen Balken
zeigt. Aktualisiert bei jeder Mikrofonmessung und über `noise_level_task`.

### Atom-Relais

Ein `relay_pair`-Widget pro Board. Der Board-Name (`atom_boards[i].name`,
im Web-UI unter `/switches` umbenennbar) wird als Kacheltitel übergeben, sofern
er vom Standardnamen "Atom-Switch-N" abweicht.

---

## 5. Sensor-Daten

### Speicher (nur RAM, max. 6 h)

Messwerte werden ausschließlich im RAM gehalten (`sensors/history.py::TieredHistory`),
kein SD-Karten-Logging, keine Downloads/CSV, keine Web-Grafik. Gespeichert wird
nur, was die Diagramm-Widgets (10 min bis 6 h, höchstens 20 Punkte) und
`/api/all` brauchen (Diagramm-Zeiträume 10 min bis 6 h):

| | fein | grob |
|---|---|---|
| Inhalt | jeder Messwert der letzten ~65 min | 3-Minuten-Mittelwert bis 6 h zurück |
| Einträge (10-s-Takt) | ca. 390 | max. 120 |
| Messgrößen | lokal: `temp_c`, `humidity`, `pressure_hpa`, `iaq_score`, `sound_db`; Extern 1/2: die ersten vier | |

`_buf` liefert beide Teile als eine chronologische Liste (zwischengespeichert bis
zum nächsten `add()`), daher funktionieren alle Leser wie bisher. Nach einem
Neustart ist der Verlauf leer.

### BME688 und IAQ

`LocalBME688Source.read()` liest Temperatur, Feuchte, Druck und Gaswiderstand
in einer Messung und berechnet den IAQ-Score über `IAQTracker` (Skala 0-100,
**höher = bessere Luft**). Liefert der Treiber für eine einzelne Messung keinen
Gaswert (`gas=None`, z.B. Heizplatte noch nicht stabil), wird nur die
IAQ-Berechnung für diesen Zyklus übersprungen und der letzte IAQ-Wert
beibehalten - früher riss das die ganze Messung mit, und der Verlauf blieb
stehen.

### Mikrofon

Das Tab5 hat zwei MEMS-Mikrofone an einem ES7210-Audio-ADC (I2S, gemeinsamer
Takt mit dem ES8388-Lautsprecher-Codec). `M5.begin()` konfiguriert das selbst -
**keine eigenen Pins setzen**. Erkenntnisse aus `mic_test_tab5.py`:
- Mono, 16 kHz, `magnification` = 2 (Standard) funktioniert; 16+ übersteuert.
- Das Mikrofon muss **dauerhaft laufen**. Direkt nach `Mic.begin()` liefert
  die DMA-Kette zunächst Nullen - ein Neustart pro Messung (wie beim Core2)
  ergab Stille oder Artefakte.

`LocalMicSource` lässt das Mikrofon deshalb an, nimmt nach jedem Start einen
kurzen Vorlauf auf und verwirft ihn, startet neu, wenn es von außen gestoppt
wurde (Alarmton ruft `M5.Mic.end()`), und wechselt bei anhaltender Stille
automatisch die Betriebsart. Der Gesamtpegel ist ein Schätzwert
`dBFS + CAL_OFFSET_DB` (100), die Frequenzbänder kommen per Goertzel-Algorithmus
(0-100-Skala).

### Externe Quellen

`external_sensor_log_task()` stößt alle 20 s pro Quelle einen Abruf an
(`widget_sources.fetch_climate_ext`) und holt die Ergebnisse jede Sekunde ab.
Werte landen in `external_histories`; Klima-/Luftqualitäts-Kacheln mit Quelle
"Extern n", die Diagramme und `/api/external-sensors-status` lesen von dort.
Eine Klima-Kachel mit Quelle "Anderes Gerät" (`sensor: "url"`, intern Kind
`climate_ext`) fragt ihr Gerät dagegen selbst ab.

### Zusammengefasste Sensor-Kacheln

`climate` und `air_quality` gibt es nur einmal als Typ; die Quelle steht im
Feld `sensor` - dieselben Werte wie bei den Diagrammen: `internal` (Tab5),
`ext1`..`ext5`, `hub1`..`hub9` (CM4 SensorHub), bei Klima zusätzlich `url`.
`DashboardScreen._build_climate()/_build_air_quality()` verzweigen danach.
Die früheren Einzeltypen (`climate_ext`, `air_quality_ext1-5`, `hub_climate`,
`hub_air_quality`) stellt `config._migrate_sensor_tiles()` beim Laden um;
unbenutzte, ausgeschaltete Platzhalter fallen dabei weg.

### CM4 SensorHub (`cm4_hub.py`)

Eigener asyncio-Task, fragt `<adresse>/api/data` (Schema
`core2-sensorhub.data/1`) über `sensor_hub.http_get` ab. Je benutztem Slot ein
RAM-Verlauf (`TieredHistory`), dazu der Hub-Differenzdruck
(`diff_history`). Lärm, Erschütterung, Kälteanlage, Energie und System
stehen als `cm4_hub.section(...)` für die SensorHub-Kacheln bereit
(`screens/dashboard.py::_hub_tile_lines()`); nach jeder Runde ruft der Task
`DashboardScreen.refresh_hub_widgets()` auf.

Zusätzlich: `plant_history` (Quelle `hubplant`) mit den Anlagenwerten je
Runde für Diagramme und Gauge, und `update_alarms()` nach jeder Runde.
`check_alarms()` ist eine reine Funktion über `STATE` und
`config.cm4_hub.alarms`; neue Alarme (steigende Flanke bzw. Erinnerung nach
`repeat_min`) meldet `on_alarm` an main.py (Ton über `_play_alarm`), das
Warnsymbol setzt `StatusBar.set_alarm()` aus `_show_hub_alarms()`.

---

## 6. Netzwerk & Widerstandsfähigkeit

- **`wifi_manager.py`**: STA-/AP-Modus, "early-connect" im Boot.
- **`wifi_watchdog_task`** (alle 30 s): erkennt eine verlorene Verbindung oder
  einen ungenutzten Access-Point-Zustand und verbindet automatisch neu. Greift
  nicht ein, während gerade jemand im Web-UI das Netz wechselt.
- **`net_config.py`**: IP-Einstellungen aus `config.json` → `network`.
  WLAN: bei "statisch" setzt `apply_wlan_ip()` direkt nach jedem erfolgreichen
  Verbinden (Boot, Watchdog, Web-UI-Netzwechsel) die feste Adresse per
  `network.WLAN(STA_IF).ifconfig(...)`; bei DHCP bleibt alles wie bisher.
  LAN: `lan_task()` initialisiert `module.LANModule(cs, rst, int)` (UIFlow2),
  wartet auf das Kabel, setzt ggf. die statische Adresse und macht LAN mit
  `set_default_netif()` zur bevorzugten Verbindung. Ein LAN mit Link zählt für
  den Watchdog als "Netz vorhanden". Fehler landen nur im Status
  (`/api/network-status`), nie als Absturz. Pins und Kombination mit dem Tab5
  sind noch nicht auf Hardware verifiziert.
- **Eigener Access Point** (`network.sensor_ap`): Modus "lan" = Heimnetz über LAN, WLAN
  nur als Access Point für Direktverbindungen, z.B. PC mit KI-Server (kein WLAN-Frühstart, kein
  `wifi_manager`-Verbindungsaufbau; der Watchdog verfolgt den LAN-Link und
  startet den AP bei Bedarf neu). Modus "always" = AP zusätzlich zum
  Heim-WLAN (experimentell).
- **Direktabruf im Access-Point-Modus**: ohne Heimnetz ist der Thread-Pool
  gesperrt; die KI-Widgets (dc_monitor/dc_monitor_light) werden dann über
  `sensor_hub.http_get` (asyncio, nicht blockierend) direkt abgefragt
  (`widget_catalog.local_only_mode`). Der frühere NanoC6-Hub-Betrieb ist
  entfernt; `sensor_hub.py` liefert nur noch HTTP-Client und /api/data-Zustand.
- **NTP-Resync einmal täglich**.
- **`config_save_debounce_task`**: sammelt schnelle Folge-Änderungen (z.B.
  Helligkeits-Slider) und schreibt `config.json` erst nach einer Ruhephase.
- **Fataler Crash der Haupt-Loop**: das Gerät trennt sich vom WLAN und startet
  neu.

---

## 7. Web-UI und API (`web_server.py`, `web_pages.py`)

`web_server.py` enthält Server, Anmeldung/CSRF und die Anfrage-Behandlung,
`web_pages.py` alles, was HTML erzeugt (Seiten, Editor, Beschriftungen).
Werte, die main.py zur Laufzeit an `web_server` hängt, liest `web_pages`
über `_ws()` (kein Kreis-Import). Diagramm-/Gauge-Kacheln des Geräts liegen
in `screens/chart_widgets.py` (`ChartWidgetsMixin`, von
`WidgetCatalogScreen` geerbt).

Ein abhängigkeitsfreier HTTP-Server auf `uasyncio`, im selben Prozess wie das
Dashboard. Seiten:

| Route | Zweck |
|---|---|
| `/` | Live-Spiegel des aktiven Dashboards |
| `/sensors` | Live-Werte (lokal + Extern 1/2), IAQ-Kalibrierung, Offsets, externe Sensoren, Differenzdruck, Mikrofon |
| `/dashboard` | Layout-Editor, ein Reiter pro Profil (`?profile=<id>`) |
| `/notes` | Notizen |
| `/switches` | Atom-Relais schalten, Boards konfigurieren/umbenennen (`/atom/save`, `/atom/rename`) |
| `/system` | WLAN, AP, Passwort, Theme/Sprache, WLED, Speicher, Akku, Auslastung, Neustart, UIFlow2-Menü |

Seitenbreite max. 1100 px (`static/style.css`). Statische Dateien werden mit
Versions-Parameter (`?v=N`) eingebunden - nach Änderungen an `static/*` die
Nummer in `web_server.py` erhöhen, damit Browser nicht aus dem Cache laden.

### API

Die vollständige Routenliste steht im Docstring von `web_server.py`. Für
externe Auswertung (Home Assistant, Skripte, KI) ist **`/api/all`** gedacht
(`main.py::_get_api_all()`): aktuelle Werte, Verlaufs-Zusammenfassung
(1 h/6 h: min/max/avg/latest/change je Messgröße), Widget-Rohdaten, Relais,
System und eine `meta`-Sektion mit Einheiten und Skalen. Sie liest nur, was
ohnehin im Speicher liegt - keine neue Messung, kein Netzwerkzugriff, also
kein Blockieren.

### Editor-Architektur (`/dashboard`)

Der Editor rendert jede Kachel serverseitig und liefert das komplette
Widget-JSON im `data-widget`-Attribut mit. Beim Speichern
(`static/dashboard.js::saveDashboardLayout()`) schreibt `applyWidgetDetails()`
die Formularfelder zurück ins JSON - unbekannte Felder bleiben erhalten.
`POST /layout/dashboard/save` persistiert generisch, was der Client schickt.

Aufbau der Seite: oben eine Raster-Vorschau (JS, aus den Zeilen berechnet,
markiert Überlappungen), darunter alle eingeschalteten Kacheln nach Position
sortiert, ganz unten die zugeklappte Bibliothek der ausgeschalteten Kacheln
nach Kategorie (`DASHBOARD_CATEGORIES`). An/Aus verschiebt eine Zeile live
zwischen beiden Bereichen. Beliebig oft instanziierbare Typen
(`MULTI_WIDGET_TYPES`: Klima/Luftqualität, Diagramme, SensorHub-Kacheln, HA)
kommen über das eine Menü "+ Kachel hinzufügen": `_add_menu_html()` rendert
für jeden Typ eine `<template>`-Vorlage mit derselben Funktion
(`_widget_block_html()`) wie die gespeicherten Zeilen; `addTile()` klont sie
nur noch und vergibt eine neue id.

### Sicherheit

- **CSRF-Token** pro Boot für alle zustandsändernden Anfragen.
- **Optionale HTTP-Basic-Auth** (gilt auch für die API), Zufalls-AP-Passwort,
  Geheimnisse (API-Keys, Kalender-URLs) werden nie an den Browser
  zurückgegeben, Security-Header (CSP, X-Frame-Options, ...).
- Basic-Auth läuft unverschlüsselt über HTTP - das Gerät nicht direkt ins
  Internet stellen.

---

## 8. Zentrale, gemeinsam genutzte Module

- **`config.py`**: einzige Quelle für `config.json`. Schreibt atomar (`.tmp`,
  dann umbenennen, vorherige Fassung als `.bak`). `_merge_defaults()` füllt
  nur **fehlende** Top-Level-Schlüssel auf; Listen wie
  `screens.dashboards[].widgets` werden von eigenen Migrationen gepflegt:
  `_migrate_missing_dashboards()` hängt fehlende Standard-Profile an (z.B.
  "Dashboard 4"), `_migrate_widget_fields()` ergänzt neue Katalog-Widgets und
  fehlende Felder in jedem Profil. Alle Migrationen sind idempotent.
- **`burger_menu.py`**: Overlay mit WLAN-Status, Helligkeit und je einem
  Button pro Dashboard-Profil (max. 4, passend zur Panel-Höhe).
- **`i18n.py`**: zwei Sprachtabellen, `STRINGS` wird bei einem Sprachwechsel
  in-place verändert. Nur ASCII-Text, weil die LVGL-Fonts dieser Firmware
  keine Umlaute können (Web-UI nicht betroffen).
- **`theme.py`**: ein `COLORS`-Dict mit semantischen Namen
  (`COLORS["accent"]`, `COLORS["up"]`, ...).
- **`widgets/status_bar.py`**: Burger-Button, WLAN- und Akku-Symbol (immer
  hell, ohne Prozent/Spannung - die stehen auf `/system`).
- **`ntp_clock.py`**: NTP-Zeitsync + lokale Zeitzonen-Umrechnung.
- **`fetch_worker.py`**: siehe Abschnitt 3.
- **`widget_sources.py`**: Daten-Abrufe gegen öffentliche, key-lose APIs
  (Open-Meteo, RSS, CoinGecko, Yahoo Finance, ZenQuotes, warnung.bund.de,
  PEGELONLINE, iCal) sowie externe Sensoren, WLED, PC-/Server-Status.
- **`ha_client.py` / `atom_client.py` / `api_client.py`**: HTTP-Clients für
  Home Assistant, Atom-Relais-Boards bzw. generische APIs.

---

## 9. Bekannte Hardware-/Firmware-Einschränkungen

- **Mikrofon/Lautsprecher**: teilen sich die Audio-Hardware, nie gleichzeitig.
- **BMI270**: kann gelegentlich Nur-Null-Werte liefern, wird erkannt.
- **Schriften**: nur ASCII auf dem Gerät.
- **Kein Hardware-PNG-Decoder**: Logos werden beim Hochladen per
  Python-Decoder umgewandelt (mit Obergrenze gegen Decompression-Bombs).
- **`lv.chart`**: Neuaufbau großer Charts blockiert den Haupt-Thread spürbar
  (Grund für das Entfernen des Vollbild-Sensor-Dashboards).
- **`RuntimeError: schedule queue full`** aus `m5ui/port.py`: einzelne
  Meldungen nach dem Boot sind harmlos (Haupt-Thread kurz beschäftigt). Treten
  sie regelmäßig auf, blockiert irgendwo etwas zu lange - Auslastungs-Monitor
  prüfen.
