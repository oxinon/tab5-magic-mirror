# tab5-dash

A customizable "magic mirror" style dashboard for the [M5Stack Tab5](https://docs.m5stack.com/en/core/Tab5) (ESP32-P4), built on UIFlow2 / MicroPython. It runs a full-screen LVGL dashboard on the device itself, plus a built-in web UI for configuration, widget management, and live sensor/system data — no companion app, no cloud service required.

![Dashboard preview](pictures/preview_dashboard.png)

## Highlights

- **25+ widgets**: clock, weather, calendar (iCal), RSS news, crypto/stocks, official warnings (NINA/BBK), Home Assistant entities, PC/server status, sensor readings, noise level meter, notes/todo, custom logos, bar/line history charts, WLED light control, Atom relay switches, and more.
- **Four dashboard profiles**: design up to four independent layouts in the web UI (e.g. home, work, sensors, night) and switch between them from the on-device menu.
- **Official warnings with colored frame**: the warnings widget (warnung.bund.de / NINA) draws a frame in the event's severity color (amber/red) around the active message. The frame grows with the text (2, 3, 4+ lines) up to the tile height, and the text follows the tile's column alignment (left/center/right).
- **Bar/line chart widgets**: graphed history tiles for the onboard sensor or an external source, with the value range above the chart and the covered time range below it. Redrawn every 20 s, staggered per tile.
- **External sensor sources**: poll up to two additional network sensors (e.g. Core2 devices with a BME688 exposing a JSON status endpoint) in the background and keep a 6 h in-RAM history for chart widgets, air quality tiles, and the web UI.
- **Onboard sensors**: BME688 (temperature/humidity/pressure/IAQ), BMI270 accelerometer with quake/shock detection and alarm tone, and the built-in dual microphone (sound level + frequency bands).
- **Unified 20 s sensor rhythm**: all sensors (onboard and external) are read every 20 s and the sensor tiles update immediately after each new reading.
- **Home Assistant & Atom relay integration**: read and toggle entities/relays from the dashboard or web UI. Atom boards can be renamed in the web UI; the name is used as the tile title.
- **PC/server status**: CPU, GPU, RAM and Docker status from a small companion server (`aida_sse_server.py`) running on a PC.
- **Web UI**: no-build-step HTML/CSS/JS served directly from the device — dashboard editor, widget configuration, notes, switches, system settings, sensor history, Wi-Fi setup, and a live load monitor.
- **JSON API for automation and AI**: `/api/all` returns everything the device knows in one call — current readings, 1 h / 6 h history summaries, widget data, relays, system state — including a `meta` section explaining units and value scales.
- **Runs entirely on-device**: pure MicroPython, no cloud dependency, no app to install.

## Hardware

- M5Stack Tab5 (ESP32-P4, 1280×720 IPS touch display)
- UIFlow2 firmware, tested on **v2.5.3** (MicroPython v1.27.0)
- Optional (prepared, not yet hardware-tested): M5Stack LAN Module W5500 with PoE V12 (SKU K012-C-V12) on the M5-Bus — see [Network settings](#network-settings)
- Optional: up to two external network sensors (e.g. BME688-based) exposing a JSON status endpoint, for the Extern 1/2 sensor sources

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

The PC-side tests need no device: `python3 tests/run_tests.py` (see `tests/`).

## Project structure

```
main.py                 App entry point: boot sequence, task scheduling, sensor loops, /api/all
config.py               Config load/save (atomic writes, defaults, migrations, read-only cache)
web_server.py           Built-in HTTP server: request handling, auth, API endpoints
web_pages.py            Web UI pages, dashboard editor building blocks, widget labels
fetch_worker.py         Background thread pool for network/blocking calls
wifi_manager.py         Wi-Fi STA/AP connection handling, early-connect boot optimization
net_config.py           DHCP/static IP for Wi-Fi, optional W5500 LAN module (PoE), own access point
sensor_hub.py           Non-blocking HTTP client and /api/data state (the old NanoC6 hub mode is removed)
cm4_hub.py              CM4Stack SensorHub as data source (sensors, diff pressure, noise, motion, cooling, energy)
perf.py                 Per-task timing for the load monitor
live_stats.py           Rolling 30 s window statistics (min/max/avg/Leq)
widget_sources.py       Data fetching for weather/news/warnings/iCal/external sensors/etc.
ha_client.py            Home Assistant REST client
atom_client.py          Atom relay board client
api_client.py           Generic HTTP API client
ntp_clock.py            NTP time sync and local time zone handling
theme.py / i18n.py      Colors and translations
burger_menu.py          On-device menu (Wi-Fi, brightness, dashboard switch)

screens/                Dashboard screen (dashboard.py), widget catalog (widget_catalog.py), charts/gauge (chart_widgets.py)
widgets/                Reusable UI parts (card, grid, status bar, traffic lights, clock, ...)
sensors/                Sensor drivers and processing (BME688, IAQ, BMI270, microphone, RAM history)
static/                 Web UI assets (CSS/JS)
tools/                  Tooling: boot stub, simulator, PNG conversion, microphone test
tools/archiv/           Old one-off hardware diagnostics (not deployed)
pictures/               README preview images

deploy.sh               One-step deploy: compile, upload code + web files, remove obsolete files
build_mpy.sh            Precompile only (used by deploy.sh) / rollback to .py
copy_to_tab5.sh         Same as deploy.sh --web (kept for old habits)
tests/                  PC-side tests (python3 tests/run_tests.py)
```

## Using the device

- **Burger menu** (top left): Wi-Fi status (incl. AP password in access-point mode), brightness slider, and buttons for Dashboard 1–4.
- **Status bar**: tabs for Dashboard 1–4 in the middle; on the right a warning symbol while a SensorHub alarm is active, plus Wi-Fi and battery. Battery percentage and voltage are shown on the web UI's System page.
- **Switching dashboards**: tap a tab, or swipe left/right. Optionally the Tab5 cycles through the dashboards automatically (Dashboard editor → "Dashboard-Wechsel am Tab5"); it pauses after a touch and only shows profiles marked "Beim automatischen Wechsel zeigen". Automatic switching does not write to flash.
- **Dashboards**: each profile has its own 4×3 grid. Widgets can span up to 4 columns (news, quote, compliments) or 2×2 (charts, notes, noise level, WLED, server status), depending on type.

## Web UI pages

| Page | Purpose |
|---|---|
| `/` | Live mirror of the active dashboard |
| `/sensors` | Live values (onboard + Extern 1/2), IAQ calibration, sensor offsets, external sources, differential pressure zero, microphone calibration |
| `/dashboard` | Layout editor for all four profiles (position, size, on/off, per-widget settings) |
| `/notes` | Notes/todo list shown by the notes widget |
| `/switches` | Toggle Atom relays, configure and rename the Atom boards |
| `/system` | Wi-Fi, network settings (DHCP/static IP, LAN module), access point, password protection, theme/language, WLED devices, memory, battery, load monitor, reboot, UIFlow2 menu |

## JSON API

All endpoints are plain `GET` requests returning JSON (if a web UI password is set, use HTTP Basic Auth with user `admin`):

| Endpoint | Content |
|---|---|
| `/api/all` | **Everything in one call**: onboard sensors, Extern 1/2, 1 h / 6 h history summaries (min/max/avg/latest/change per metric), widget data, relays, system state, plus a `meta` section with units and value scales. Reads only in-memory data — no network calls, no extra measurements. |
| `/api/status` | Current onboard readings (BME688 incl. IAQ confidence, microphone, accelerometer) |
| `/api/external-sensors-status` | Latest values of Extern 1/2 |
| `/api/widget-snapshot` | Latest raw data of all online widgets (weather, warnings, news, calendar, ...) |
| `/api/atom-status/<0\|1>` | Relay states of an Atom board |
| `/api/system-info` | Free memory, battery |
| `/api/load` | Main-loop load over the last 60 s |
| `/api/wifi-status` | Wi-Fi mode, SSID, IP, signal |
| `/api/data` | All readings in the former Core2 SensorHub format (`core2-sensorhub.data/1`): Extern 1/2 (sources configured on `/sensors`), differential pressure incl. zero offset, Tab5 microphone (level, 8 bands in dB, 30 s window with Leq) and accelerometer (STA/LTA). Long-poll `?since=<seq>&wait=<s>` (max. 30 s). Optionally reachable without the web UI password (`/sensors` → *Daten-API*). |
| `/api/network-status` | IP configuration and current state of Wi-Fi, LAN module and own access point |

**Value scales** (also contained in `/api/all` → `meta`):
- `iaq_score`: 0–100, **higher = better air** (≥80 excellent, 60–79 good, 40–59 moderate, 20–39 poor, <20 very poor). `iaq_confidence` shows how far the baseline calibration has progressed.
- `sound_db`: rough estimate (dBFS + 100) from the built-in microphone — quiet room ~30–45, conversation ~55–65, loud ≥70. Not a calibrated sound level meter.

The API contains personal data (e.g. calendar entries). Do not expose the device directly to the internet — see [Security](#security).

## Network settings

On `/system` → *Netzwerk* you can switch Wi-Fi and the optional LAN module between **DHCP** and a **static IP** (address, netmask, gateway, DNS — empty DNS = gateway). Changes take effect after a reboot. Wi-Fi still connects via `wifi_manager.py`; the static address is applied right after each successful connect.

The **LAN module** (W5500 with PoE, K012-C-V12) is prepared via UIFlow2's `module.LANModule(cs, rst, int)`. Its CS/RST/INT pins depend on the DIP switches on the module and on the Tab5 M5-Bus mapping, so they are configurable (default `-1` = not set) and must be entered once the module is available. With *prefer LAN* enabled and a cable plugged in, LAN becomes the default route and Wi-Fi stays connected as fallback. Errors (wrong pins, missing driver) are shown on `/system` and never stop the app.

If a wrong static IP makes the web UI unreachable: the current IP is shown in the burger menu; otherwise set `network.wlan.ip_mode` back to `"dhcp"` in `/flash/config.json`.

## Own access point

On `/system` → *Netzwerk* → *Eigener Access Point* the Tab5 can open its own Wi-Fi (192.168.4.1) for direct connections, e.g. a PC running the AI server (dc-monitor). Without a home network, the KI widgets are then fetched directly (non-blocking) from that PC — enter the PC's address in the access point (usually `http://192.168.4.2:<port>`) as the widget's base URL. Recommended mode: home network via the LAN module, Wi-Fi only as access point.

## Differential pressure

The pressure-difference chart widget shows Extern 1 minus Extern 2 in Pa, including the zero offset and inversion set on `/sensors` → *Differenzdruck* ("Nullabgleich"). Only the raw difference is recorded, so a new zero applies to the whole displayed history immediately.

## Companion PC/server status server

`aida_sse_server.py` is a small standalone Python server meant to run on a PC or home server, exposing CPU/GPU/RAM/Docker status over HTTP for the `pc_status` / `server_status` widgets. It samples system state in a background thread (so widget requests never block on `nvidia-smi` or Docker calls) and exposes a `/health` endpoint for basic monitoring. Run it with:
```bash
python3 aida_sse_server.py
```

## External sensor sources

The web UI's Sensors page lets you configure up to two additional network sensors ("Extern 1" / "Extern 2") — for example a Core2 running its own BME688 and exposing a JSON status endpoint. Once a source has a base URL and is enabled:

- It is polled in the background every 20 s, independently of whichever dashboard is currently displayed. Results are collected within ~1–2 s of arriving.
- Readings are kept in RAM for at most 6 h (every reading of the last hour, older ones as 3-minute averages), available to chart widgets, the air quality tiles (Extern 1/2), the pressure difference widget, the web UI live values, and `/api/all`.
- Data is kept in RAM only (no SD card logging, no downloads) and is lost on reboot.

Changes to external source settings take effect without a reboot (the Tab5 picks them up within one poll cycle; a changed address starts a fresh history for that source).

## CM4Stack SensorHub as data source

A CM4Stack SensorHub (JSON schema `core2-sensorhub.data/1` at `/api/data`, up to 9 BME688 slots plus differential pressure) can be added on the Sensors page ("CM4 SensorHub": enable, address, poll interval). It is handled by `cm4_hub.py`, polled with the non-blocking HTTP client, and takes effect without a reboot.

- Every used hub slot gets its own 6 h RAM history and appears as source "SensorHub: <name> (Slot n)" in bar/line charts and gauges.
- New dashboard tiles (any number, slot selectable): "SensorHub-Klima" (temperature, humidity, pressure, IAQ) and "SensorHub-Luftqualität" (IAQ traffic light).
- The differential pressure widget can use the hub's own `diff.dp_pa` (source "SensorHub").
- Further hub tiles (any number, added via "+ SensorHub-Kachel hinzufügen" in the editor): noise level (`noise`), vibration/quake (`motion`), refrigeration plant (`cooling`: HP/LP, T0/Tc, superheat/subcooling, chilled water; up to 2x2), energy meters (`energy`), hub system status (`system`) and the current differential pressure value (`diff`). Tiles show "--" plus the hub's message while a section has no sensor attached.
- Plant values (noise, high/low pressure, T0/Tc, superheat/subcooling, chilled-water dT, vibration, power) are recorded as source "SensorHub: Anlage" (`hubplant`) for line/bar charts and gauges; the editor only offers the matching metrics for that source.
- Alarms (Sensors page → CM4 SensorHub → Alarme): hub offline, noise above the hub's alert threshold, vibration alarm, superheat below/above a limit, high pressure above / low pressure below a limit. An active alarm shows a warning symbol in the Tab5 status bar (red = critical, amber = warning), beeps when it starts (optionally again every n minutes) and is listed on the start page and the Sensors page.
- The start page shows live values for all SensorHub tiles.
- `/api/cm4-hub-status` returns the last state the Tab5 received.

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
- Background fetch results are collected per-consumer, so an active dashboard never intercepts data meant for another background task, such as the external sensor logger.
- An invalid single BME688 gas measurement only skips the IAQ update for that cycle; temperature, humidity and pressure keep being recorded.
- If the main event loop ever crashes fatally, the device cleanly disconnects Wi-Fi and reboots itself rather than requiring a manual power cycle.

## Switching to the stock UIFlow2 menu

The System page in the web UI has a button to boot into the stock UIFlow2 startup menu (e.g. to reconfigure Wi-Fi using UIFlow2's own tools, or run UIFlow2 blockly programs). This requires the project to be deployed in precompiled form (`tools/build_mpy.sh`). When active, use only **RUN** from the UIFlow2 menu, never **DOWNLOAD** — DOWNLOAD overwrites `main.py` and will require re-deploying this project. The device automatically returns to running this app on the next boot after leaving the UIFlow2 menu.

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
- **BMI270 accelerometer**: may occasionally return all-zero readings. Detected and reported, avoiding false "calm" data.
- **Logo images**: the browser reads the picture (PNG, JPG, WebP, SVG, ...), scales it to the tile and converts it to the display format (RGB565 + alpha) before uploading; the Tab5 only checks header and length and streams the data to a file. No image decoding on the device, any source size, transparency preserved, live preview in the editor.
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
