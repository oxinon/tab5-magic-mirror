# tab5-dash

A dashboard for the [M5Stack Tab5](https://docs.m5stack.com/en/core/Tab5) (ESP32-P4), built on UIFlow2 / MicroPython, with **two operating modes** on one device:

- **Online** — an info dashboard in "magic mirror" style: news, finance, weather, warnings, calendar, PC/server status, Home Assistant, WLED, notes, the Tab5's own climate/air/noise sensors and the external sensors Extern 1/2.
- **HMI** — measurements and sensors at a glance: CM4 SensorHub values, the refrigeration cycle in the log p-h diagram, the air cooler in the h,x diagram, line/bar charts and gauges, the Tab5's own sensors incl. earthquake detection.

Both modes share clock, weather, logo, the AI widgets (dc-monitor/room-monitor), the Tab5 sensor tiles and the Atom relay switches. It runs a full-screen LVGL dashboard on the device itself and a built-in web UI for configuration — no companion app, no cloud service required.

![Dashboard preview](pictures/preview_dashboard.png)

## Operating modes

The mode is switched in the web UI under **System → Betriebsart**; the Tab5 then reboots. Only the active mode is loaded — its modules, background tasks and widget code — so the device stays as light as the former separate projects `tab5-online` and `tab5-hmi`, which this project replaces.

- **Only the active mode's tiles are offered** in the dashboard editor ("+ Kachel hinzufügen"), and the sensor sources follow the mode (Online: Tab5, Extern 1/2, other device by URL; HMI: Tab5 and SensorHub slots).
- **Each mode keeps its own four dashboards.** Switching parks the current mode's dashboards in `config.json` (`parked_screens`) and brings back the other mode's — so switching back and forth loses nothing. The first time a mode is used it starts with its default dashboards (four in both modes).
- **Everything else is shared**: Wi-Fi, network, display, colours, language, password, Atom boards, and the settings of both modes (SensorHub address and alarms, Home Assistant, WLED, Extern 1/2) stay in the same `config.json`.
- **Navigation follows the mode**: `/notes` in Online, `/kaelte` in HMI; the start and sensor pages only poll what the mode uses.
- **Existing devices**: a `config.json` from `tab5-online` or `tab5-hmi` without a `"mode"` entry is recognised by its tiles, so updating keeps the device in the mode it already had. A brand-new device starts in HMI mode.

`edition.py` reads the mode from `config.json` at boot and lists each mode's tile types and sensor sources.

## Highlights

- **Online widgets**: calendar (iCal), RSS news, crypto/stocks, quote, official warnings (NINA/BBK) with a frame in the severity colour, DEFCON, EWS, river level, Home Assistant entities and switches, PC/server status, notes/todo, compliments and WLED light control.
- **HMI widgets**: CM4 SensorHub tiles (noise, vibration, refrigeration plant, energy, hub status, differential pressure), earthquake/vibration (BMI270), line/bar charts, gauges and differential pressure history.
- **Refrigeration cycle in the log p-h diagram** (HMI): a tile (up to 2×2) draws the live cycle of the plant from the SensorHub readings; a separate performance-data tile (up to 2×2) shows COP, q0, w, qc, Carnot efficiency, pressure ratio, flash gas, estimated discharge temperature and — with the water flow — Q0/Qc in kW and the real EER. A large version is on `/kaelte`. The four changes of state are drawn in the dc-monitor colours (compression orange, condensation red, expansion purple, evaporation blue).
- **Air cooler in the h,x diagram** (HMI): shows the air cooler measurement calculated by the SensorHub (section `hx`): inlet and supply air, coil dew point K, bypass factor, dehumidification, coolant temperature and — with the air flow set at the hub — the cooling capacity.
- **CM4 SensorHub alarms** (HMI): hub offline, noise, vibration, superheat and pressure limits — warning symbol in the status bar and an alarm tone.
- **External sensor sources** (Online): up to two network sensors (Extern 1/2) polled in the background and shown as climate and air quality tiles.
- **In both modes**: clock, weather, logo, AI widgets, Tab5 climate/air quality/acoustics/equalizer/noise level, Atom relay switches; four dashboard profiles; landscape or portrait; colour schemes.
- **Web UI**: no-build-step HTML/CSS/JS served directly from the device — dashboard editor, widget configuration, switches, system settings incl. the mode switch, sensor values, Wi-Fi setup, and a live load monitor.
  It uses the oxinon design template like dc-monitor and the SensorHubs: logo header and a burger menu with the settings **language** (Deutsch/English, per browser), **colour scheme** blue/red (for all devices, `config.json`: `web_ui.color_variant`) and **dark mode** (per browser), plus the page list with line icons; fonts are served locally, no internet access needed. The web UI is written in German; English comes from `static/en.js` and is applied in the browser (including the texts in the JSON answers), nothing extra runs on the device.
- **JSON API for automation and AI**: `/api/all` returns everything the device knows in one call — current readings, 1 h / 6 h history summaries, SensorHub or Extern 1/2 state, widget data, relays, system state — including a `meta` section explaining units and value scales.
- **Runs entirely on-device**: pure MicroPython, no cloud dependency, no app to install.

## Hardware

- M5Stack Tab5 (ESP32-P4, 1280×720 IPS touch display)
- UIFlow2 firmware, tested on **v2.5.3** (MicroPython v1.27.0)
- Optional (prepared, not yet hardware-tested): M5Stack LAN Module W5500 with PoE V12 (SKU K012-C-V12) on the M5-Bus — see [Network settings](#network-settings)
- Optional (HMI): CM4Stack SensorHub (`/api/data`, schema `core2-sensorhub.data/1`)
- Optional (Online): up to two external network sensors (e.g. BME688-based) exposing a JSON status endpoint, for Extern 1/2
- Optional: up to two M5Stack Atom relay boards

## Getting started

1. Flash your Tab5 with UIFlow2 firmware (v2.5.3 or newer recommended).
2. Install the tools once: `pip install mpremote "mpy-cross==1.27.0.post2"`.
3. Put the device into a stable state (`mpremote connect /dev/ttyACM0`, Ctrl-C, then leave with Ctrl-]) and deploy everything with one command:
   ```bash
   sh deploy.sh /dev/ttyACM0            # compile, upload code + web files, remove obsolete files
   sh deploy.sh /dev/ttyACM0 --web      # only the web UI files (static/)
   sh deploy.sh /dev/ttyACM0 --dry-run  # show what would happen
   ```
   `deploy.sh` precompiles all modules to `.mpy` (faster boot, less RAM; `main.py` becomes a thin stub plus `app.mpy`), removes stale `.py` copies of compiled modules, uploads every file in `static/`, and deletes files that no longer exist in the project. It never touches `config.json`, logos or notes. `copy_to_tab5.sh` still works and is now the same as `deploy.sh --web`; `build_mpy.sh rollback` switches the device back to plain `.py` files.
4. Reboot the device. On first boot it starts in Wi-Fi access-point mode (`Tab5-Setup`, a random per-device password shown in the on-screen menu) so you can connect it to your Wi-Fi network from the web UI.
5. Open the device's IP address in a browser to configure widgets, dashboards, and sensors.

### Tests

The PC-side tests need no device: `python3 tests/run_tests.py` runs the whole suite once per mode (each in its own process, mode set via the environment variable `TAB5_MODE=online|hmi`). Tests that only make sense in one mode skip themselves in the other (`_helpers.require_mode`).

## Project structure

```
main.py                 App entry point: boot sequence, task scheduling, sensor loops, /api/all
config.py               Config load/save (atomic writes, defaults, migrations, read-only cache)
web_server.py           Built-in HTTP server: request handling, auth, API endpoints
web_pages.py            Web UI pages, dashboard editor building blocks, widget labels
fetch_worker.py         Background thread pool for network/blocking calls
wifi_manager.py         Wi-Fi STA/AP connection handling, early-connect boot optimization
net_config.py           DHCP/static IP for Wi-Fi, optional W5500 LAN module (PoE), own access point
edition.py              Operating mode (online/hmi) read at boot, tile types and sensor sources per mode
lgph.py                 Refrigeration cycle in the log p-h diagram (pure calculation, refrigerant tables)
hx_chart.py             h,x diagram of the air cooler: pixel geometry and German texts (the hub calculates)
sensor_hub.py           Non-blocking HTTP client and /api/data state (the old NanoC6 hub mode is removed)
cm4_hub.py              CM4Stack SensorHub as data source (HMI: sensors, diff pressure, noise, motion, cooling, energy)
perf.py                 Per-task timing for the load monitor
live_stats.py           Rolling 30 s window statistics (min/max/avg/Leq)
widget_sources.py       Data fetching for weather and the AI widgets (both modes)
widget_sources_online.py  Online-only fetchers: news, warnings, iCal, crypto, stocks, Extern 1/2, WLED, PC/server ...
ha_client.py            Home Assistant REST client (Online)
api_client.py           Generic HTTP API client (Online)
atom_client.py          Atom relay board client
ntp_clock.py            NTP time sync and local time zone handling
theme.py / i18n.py      Colors and translations
layout_view.py          Landscape/portrait: rotation, portrait grid 2x4/2x5, auto portrait layout
burger_menu.py          On-device menu (Wi-Fi, brightness, dashboard switch)

screens/                Dashboard screen (dashboard.py), shared widget catalog (widget_catalog.py),
                        Online tiles (online_widgets.py), HMI: charts/gauge (chart_widgets.py),
                        log p-h diagram + performance tiles (lgph_widget.py), h,x diagram + performance tiles (hx_widget.py)
widgets/                Reusable UI parts (card, grid, status bar, traffic lights, clock, ...)
sensors/                Sensor drivers and processing (BME688, IAQ, BMI270, microphone, RAM history)
static/                 Web UI assets: layout.css + components.css (design template), style.css (Tab5 elements), i18n.js + en.js (language),
                        shell.js (menu), icons.js, page JS, local fonts (*.woff2), logo.png and refrigerant tables (kmt_*.json)
tools/                  Tooling: boot stub, PNG conversion, microphone test, refrigerant tables (gen_refrigerants.py)
tools/archiv/           Old one-off hardware diagnostics (not deployed)
pictures/               README preview images

deploy.sh               One-step deploy: compile, upload code + web files, remove obsolete files
build_mpy.sh            Precompile only (used by deploy.sh) / rollback to .py
copy_to_tab5.sh         Same as deploy.sh --web (kept for old habits)
tests/                  PC-side tests (python3 tests/run_tests.py)
```

## Using the device

- **Burger menu** (top left): Wi-Fi status (incl. AP password in access-point mode), brightness slider, and buttons for Dashboard 1–4.
- **Status bar**: tabs for Dashboard 1–4 in the middle (can be switched off in the Dashboard editor → "Dashboard-Wechsel am Tab5"); on the right a warning symbol while a SensorHub alarm is active, plus Wi-Fi and battery. Battery percentage and voltage are shown on the web UI's System page.
- **Switching dashboards**: tap a tab, or swipe left/right. Optionally the Tab5 cycles through the dashboards automatically (Dashboard editor → "Dashboard-Wechsel am Tab5"); it pauses after a touch and only shows profiles marked "Beim automatischen Wechsel zeigen". Automatic switching does not write to flash.
- **Dashboards**: each profile has its own 4×3 grid. Widgets can span up to 2×2 (charts, gauges, noise level, AI widget, SensorHub tiles), depending on type.
- **Portrait mode**: Dashboard editor → "Anzeige am Tab5 (für alle Dashboards)" → Ausrichtung "Hochformat", then reboot. The whole device then runs at 720×1280. Each dashboard has its own portrait layout with a 2×4 (default) or 2×5 grid, chosen per dashboard in the editor's "Hochformat" view. Until a portrait layout is saved, it is derived automatically from the landscape layout (enabled tiles in reading order; what doesn't fit is off). Wide tiles are limited to 2 columns. The tabs become "Dash 1–4". If the picture is upside down, enable "Bild um 180° drehen" (also needs a reboot).

## Web UI pages

| Page | Purpose |
|---|---|
| `/` | Live mirror of the active dashboard |
| `/sensors` | Live values (onboard + SensorHub in HMI, Extern 1/2 in Online), SensorHub address and alarms (HMI) or Extern 1/2 addresses (Online), IAQ calibration, sensor offsets, microphone calibration |
| `/dashboard` | Layout editor for all four profiles (position, size, on/off, per-widget settings) |
| `/switches` | Toggle Atom relays, configure and rename the Atom boards |
| `/notes` | Online: notes/todo list shown by the notes widget |
| `/kaelte` | HMI: Refrigeration plant: large log p-h diagram with isotherms, state points 1–4 and all key figures |
| `/system` | **Operating mode** (Online/HMI), Wi-Fi, network settings (DHCP/static IP, LAN module), access point, password protection, colour scheme (presets or own colours for background, text, accent, status) and language of the Tab5 screen, WLED devices (Online), memory, battery, load monitor, reboot |

## JSON API

All endpoints are plain `GET` requests returning JSON (if a web UI password is set, use HTTP Basic Auth with user `admin`):

| Endpoint | Content |
|---|---|
| `/api/all` | **Everything in one call**: onboard sensors, CM4 SensorHub state (`hub`, HMI) or Extern 1/2 (`external`, Online), 1 h / 6 h history summaries (min/max/avg/latest/change per metric), widget data, relays, system state, plus a `meta` section with units and value scales. Reads only in-memory data — no network calls, no extra measurements. |
| `/api/status` | Current onboard readings (BME688 incl. IAQ confidence, microphone, accelerometer) |
| `/api/cm4-hub-status` | HMI: last state received from the CM4 SensorHub (sensors, diff, sections, alarms) |
| `/api/external-sensors-status` | Online: latest values of Extern 1/2 |
| `/api/ha-states` | Online: current Home Assistant states of the configured tiles |
| `/api/widget-snapshot` | Latest raw data of the internet widgets (weather, AI widgets; in Online also warnings, news, calendar, ...) |
| `/api/lgph` | HMI: refrigeration cycle: state points 1–4 (p, t, h), key figures, saturation dome and isotherms of the refrigerant |
| `/api/atom-status/<0\|1>` | Relay states of an Atom board |
| `/api/system-info` | Free memory, battery |
| `/api/load` | Main-loop load over the last 60 s |
| `/api/wifi-status` | Wi-Fi mode, SSID, IP, signal |
| `/api/data` | All readings in the former Core2 SensorHub format (`core2-sensorhub.data/1`): Tab5 microphone (level, 8 bands in dB, 30 s window with Leq); in HMI also the accelerometer (STA/LTA) — SensorHub values are under `/api/cm4-hub-status`; in Online Extern 1/2 and their pressure difference. Long-poll `?since=<seq>&wait=<s>` (max. 30 s). Optionally reachable without the web UI password (`/sensors` → *Daten-API*). |
| `/api/network-status` | IP configuration and current state of Wi-Fi, LAN module and own access point |

**Value scales** (also contained in `/api/all` → `meta`):
- `iaq_score`: 0–100, **higher = better air** (≥80 excellent, 60–79 good, 40–59 moderate, 20–39 poor, <20 very poor). `iaq_confidence` shows how far the baseline calibration has progressed.
- `sound_db`: rough estimate (dBFS + 100) from the built-in microphone — quiet room ~30–45, conversation ~55–65, loud ≥70. Not a calibrated sound level meter.

In Online mode the API contains personal data (e.g. calendar entries). Do not expose the device directly to the internet — see [Security](#security).

## Network settings

On `/system` → *Netzwerk* you can switch Wi-Fi and the optional LAN module between **DHCP** and a **static IP** (address, netmask, gateway, DNS — empty DNS = gateway). Changes take effect after a reboot. Wi-Fi still connects via `wifi_manager.py`; the static address is applied right after each successful connect.

The **LAN module** (W5500 with PoE, K012-C-V12) is prepared via UIFlow2's `module.LANModule(cs, rst, int)`. Its CS/RST/INT pins depend on the DIP switches on the module and on the Tab5 M5-Bus mapping, so they are configurable (default `-1` = not set) and must be entered once the module is available. With *prefer LAN* enabled and a cable plugged in, LAN becomes the default route and Wi-Fi stays connected as fallback. Errors (wrong pins, missing driver) are shown on `/system` and never stop the app.

If a wrong static IP makes the web UI unreachable: the current IP is shown in the burger menu; otherwise set `network.wlan.ip_mode` back to `"dhcp"` in `/flash/config.json`.

## Own access point

On `/system` → *Netzwerk* → *Eigener Access Point* the Tab5 can open its own Wi-Fi (192.168.4.1) for direct connections, e.g. a PC running the AI server (dc-monitor). Without a home network, the KI widgets are then fetched directly (non-blocking) from that PC — enter the PC's address in the access point (usually `http://192.168.4.2:<port>`) as the widget's base URL. Recommended mode: home network via the LAN module, Wi-Fi only as access point.

## Differential pressure

The differential pressure chart and the "SensorHub-Differenzdruck" tile show the value the CM4 SensorHub calculates (`diff.dp_pa`); sensors, zero offset and inversion are set on the hub itself.

## External sensor sources (Online)

The web UI's Sensors page lets you configure up to two additional network sensors ("Extern 1" / "Extern 2") — for example a Core2 running its own BME688 and exposing a JSON status endpoint. Once a source has a base URL and is enabled:

- It is polled in the background every 20 s, independently of whichever dashboard is currently displayed.
- Readings are kept in RAM for at most 6 h (every reading of the last hour, older ones as 3-minute averages), used by the climate and air quality tiles (source "Extern 1/2"), the web UI live values, and `/api/all`.
- Changes take effect without a reboot (picked up within one poll cycle; a changed address starts a fresh history for that source).

## PC/server status (Online)

The `pc_status` / `server_status` widgets read CPU/GPU/RAM/Docker status from a small companion server running on a PC or home server (`aida_sse_server.py`, not part of this repository).

## CM4Stack SensorHub as data source (HMI)

A CM4Stack SensorHub (JSON schema `core2-sensorhub.data/1` at `/api/data`, up to 9 BME688 slots plus differential pressure) can be added on the Sensors page ("CM4 SensorHub": enable, address, poll interval). It is handled by `cm4_hub.py`, polled with the non-blocking HTTP client, and takes effect without a reboot.

- Every used hub slot gets its own 6 h RAM history and appears as source "SensorHub: <name> (Slot n)" in bar/line charts and gauges.
- New dashboard tiles (any number, slot selectable): "SensorHub-Klima" (temperature, humidity, pressure, IAQ) and "SensorHub-Luftqualität" (IAQ traffic light).
- The differential pressure widget can use the hub's own `diff.dp_pa` (source "SensorHub").
- Further hub tiles (any number, added via "+ SensorHub-Kachel hinzufügen" in the editor): noise level (`noise`), vibration/quake (`motion`), refrigeration plant (`cooling`: HP/LP, T0/Tc, superheat/subcooling, chilled water; up to 2x2), energy meters (`energy`), hub system status (`system`) and the current differential pressure value (`diff`). Tiles show "--" plus the hub's message while a section has no sensor attached.
- Plant values (noise, high/low pressure, T0/Tc, superheat/subcooling, chilled-water dT, vibration, power) are recorded as source "SensorHub: Anlage" (`hubplant`) for line/bar charts and gauges; the editor only offers the matching metrics for that source.
- Alarms (Sensors page → CM4 SensorHub → Alarme): hub offline, noise above the hub's alert threshold, vibration alarm, superheat below/above a limit, high pressure above / low pressure below a limit. An active alarm shows a warning symbol in the Tab5 status bar (red = critical, amber = warning), beeps when it starts (optionally again every n minutes; "hub offline" is silent unless "Ton auch bei Hub offline" is ticked) and is listed on the start page and the Sensors page.
- The start page shows live values for all SensorHub tiles.
- `/api/cm4-hub-status` returns the last state the Tab5 received.

## Refrigeration cycle (log p-h diagram, HMI)

The tile **"log p-h-Diagramm Kälteanlage"** (editor → "+ Kachel hinzufügen" → Kälte-Diagramme) draws the single-stage cycle of the refrigeration plant into the log p-h diagram of its refrigerant, from the SensorHub's `cooling` section:

| Point | State | From |
|---|---|---|
| 1 | compressor inlet (suction gas) | low pressure + suction gas temperature (or T0 + superheat) |
| 2 | compressor outlet (hot gas) | high pressure, isentrope through 1 and the isentropic efficiency (default 0.7 — there is no discharge sensor) |
| 3 | liquid before the expansion valve | high pressure + liquid line temperature (or Tc − subcooling) |
| 4 | evaporator inlet | low pressure, h4 = h3 (throttling) |

Key figures: COP (cooling) = q0/w with q0 = h1 − h4, w = h2 − h1, qc = h2 − h3, COP heating, Carnot COP and efficiency, pressure ratio, flash gas x4, estimated discharge temperature t2, superheat/subcooling.

**EER with the SensorHub energy meter** (shown next to the COP): EER = Q0 / P_el, with P_el the sum of the selected meters (tile setting, empty = all meters).
- With the water flow (m³/h) of the chilled-water side the EER is **measured**: Q0 = flow × ρ × cp × ΔT of the water; Qc and the refrigerant mass flow follow from the cycle.
- Without the water flow it is **estimated**: mass flow = P_el × motor efficiency (default 0.9) / w, so Q0/Qc in kW are approximations and the EER equals motor efficiency × COP. Marked "geschätzt"/"(ca.)".

- **Two tiles, each 1×1 up to 2×2, on any dashboard**: the **diagram** ("log p-h-Diagramm Kälteanlage", like the line/bar charts: title, diagram, below it COP and EER) and the **performance data** ("Kälteanlage Leistungsdaten (log p-h)": COP large, EER beside it, below that all key figures — one column when narrow, two columns when 2 tiles wide). Both tiles have the same calculation settings; a newly added one copies them from an existing log p-h tile in the editor.
- **Refrigerant**: taken from the hub (`cooling.refrigerant`) or chosen at the tile. Tables for R410A, R32, R134a, R407C, R404A, R507A, R22, R290, R1270, R600a, R717, R1234yf, R1234ze(E), R454B, R513A, R448A, R449A (`static/kmt_*.json`, generated from CoolProp with `tools/gen_refrigerants.py`, reference IIR). Zeotropic blends keep their temperature glide (dew point for T0/Tc, bubble point for subcooling). Transcritical CO₂ (R744) is not supported.
- **Pressures**: the hub's pressures are gauge readings in most installations. "automatisch" picks gauge or absolute by comparing with the hub's own T0/Tc; it can be fixed at the tile.
- Accuracy against CoolProp: q0/w/COP within about 0.5 %, t2 within 1 K.

## Air cooler (h,x diagram, HMI)

The tile **"h,x-Diagramm Kühler"** (editor → "+ Kachel hinzufügen" → Kälte-Diagramme) draws the change of state across the air cooler in the h,x (Mollier) diagram. The calculation runs on the **CM4Stack SensorHub** (`hx.py`, same as in the dc-monitor); the Tab5 reads the compact block `hx` from the hub's `/api/data` — no extra request.

- **At the hub** (Settings → Sensor board → h,x diagram): sensor slot before the coil (point 1) and after the coil (point 2), coolant (automatic: refrigerant t0 from the low pressure if a refrigerant is set, otherwise the water supply temperature on terminal 5), air flow (m³/h) and supply air limits (ASHRAE A1: 18–27 °C, 60 % RH, dew point 15 °C).
- **Diagram**: saturation line and 20/40/60/80 % lines red, isotherms grey, process 1 → 2 blue with the extension to the coil dew point K (on the saturation line), coolant temperature purple, dew point of the inlet air — colours as in the dc-monitor (dark/light variant chosen by the theme).
- **Values**: cooling capacity (or Δh) large, K and bypass factor, states 1/2 (t, φ, x, h, dew point), Δt/Δx, coolant, superheat, sensible/latent capacity, SHR, condensate, air pressure; the most important evaluation note in colour (the hub sends codes, the Tab5 shows German texts).
- **Two tiles, each 1×1 up to 2×2, on any dashboard**: the **diagram** (with Q and K below it) and **"Kühler Leistungsdaten (h,x)"** with all values above (the evaluation note from 2 tiles high).
- **Earlier versions** had the fixed pages "Kaelteanlage" (Dashboard 4) and "Kuehler h,x" (Dashboard 5). On the first start after the update there are four dashboards again: an unchanged "Kaelteanlage" page becomes a normal Dashboard 4 with both diagrams (2×2) at the top and their performance data (2×1) below, the log p-h settings are kept; the fifth page is removed. A page you had rebuilt yourself keeps its tiles (limited to 2×2).

## Performance and load monitoring

The display, touch, sensors and web server share one main loop. The System page shows a **load** card (also `/api/load` and a log line every minute) that measures how late the main loop runs:
- max. delay < 500 ms, few stalls: **relaxed**
- occasional stalls > 500 ms: **busy**, usually unnoticeable
- frequent stalls > 500 ms or single stalls > 2 s: **overloaded** — check which widget causes it

Higher values right after boot or while switching dashboards are normal.

## Security

The web UI is unauthenticated by default (suitable for a trusted home network) but supports:
- **Optional HTTP Basic Auth**: set a password in System settings to require login for the web UI and API.
- **CSRF protection**: a per-boot random token is required on all state-changing requests.
- **Per-device random AP password**: the Wi-Fi setup access point uses a randomly generated password persisted to the device, not a hardcoded default.
- **Secret masking**: API keys and calendar URLs are never echoed back to the browser once saved.
- **Security headers**: CSP, X-Frame-Options, and related headers are set on all responses.

Basic Auth runs over plain HTTP. If you need access from outside your network (e.g. for an AI service reading `/api/all`), use a VPN or a small relay service inside your network instead of exposing the device directly; if you must expose it, put it behind a reverse proxy with HTTPS and enable the web UI password.

## Stability

The device is designed to run unattended for long periods:
- Config writes are atomic (write-temp, rotate backup, rename) to survive power loss mid-write.
- Background tasks are individually supervised and auto-restart on unexpected errors instead of taking down the whole app.
- A Wi-Fi watchdog detects a dropped connection or an idle access-point state and reconnects automatically.
- Network-dependent widgets read from a background-refreshed cache via a persistent thread pool, so a slow or failing network call never blocks the UI. Sensor widgets are prioritized over online widgets so they keep their 20 s rhythm.
- Background fetch results are collected per-consumer, so an active dashboard never intercepts data meant for another background task.
- An invalid single BME688 gas measurement only skips the IAQ update for that cycle; temperature, humidity and pressure keep being recorded.
- If the main event loop ever crashes fatally, the device cleanly disconnects Wi-Fi and reboots itself rather than requiring a manual power cycle.

## Microphone test

`tools/mic_test_tab5.py` checks the built-in microphone (ES7210 dual-mic front end) with different settings and prints min/max, share of zero samples, RMS and dBFS per measurement:
```bash
mpremote connect /dev/ttyACM0 run tools/mic_test_tab5.py
```
Stop the dashboard app first (Ctrl+C), otherwise two programs access the microphone at the same time. Findings on the reference device: mono at 16 kHz with the microphone kept running and the default magnification (2) works best; restarting the microphone for every measurement returns zeros/artifacts, magnification 16+ clips.

## Known limitations

These are upstream MicroPython/UIFlow2/hardware limitations, not bugs in this project. Where possible, the app detects and reports them gracefully instead of silently producing bad data:
- **Fonts**: the firmware's LVGL fonts are ASCII only — umlauts are transliterated on the device (e.g. "LAERMPEGEL"). The web UI is not affected.
- **Microphone and speaker** share the audio hardware and cannot be used at the same time; the quake alarm tone briefly stops the microphone, which restarts automatically afterwards.
- **BMI270 accelerometer** (HMI): may occasionally return all-zero readings. Detected and reported, avoiding false "calm" data.
- **Logo images**: the browser reads the picture (PNG, JPG, WebP, SVG, ...), scales it to the tile and converts it to the display format (RGB565 + alpha) before uploading; the Tab5 only checks header and length and streams the data to a file. Like on the Core2 SensorHub, an uploaded logo is used right away: the Tab5 writes it into the logo tile and rebuilds the dashboard (no extra "save all"); "use" in the list of uploaded logos does the same. No image decoding on the device, any source size, transparency preserved, live preview in the editor (the current logo is shown when the editor opens).
- **lv.chart redraws are expensive** on this LVGL port (software rendering, buffer reallocation on point-count changes). Chart widgets are kept small, use a fixed point count and staggered redraws. A former full-screen sensor dashboard was removed for this reason.

## License

MIT License — see below.

```
MIT License

Copyright (c) 2026 oxinon

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
