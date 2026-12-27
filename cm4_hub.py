"""
CM4Stack SensorHub als zusätzliche Datenquelle (Nutzerwunsch: Widgets und
Diagramme mit den Sensoren des externen SensorHubs).

Der SensorHub liefert unter http://<adresse>/api/data ein JSON im Format
"core2-sensorhub.data/1" (dasselbe Format, das das Tab5 selbst unter
/api/data anbietet, siehe api_data.py), z.B.:

  {"schema": "core2-sensorhub.data/1", "device": "CM4Stack SensorHub",
   "seq": 811, "sensors": [
      {"slot": 1, "name": "Inlet", "used": true, "online": true, "ok": true,
       "msg": "OK", "temp_c": 25.84, "humidity": 49.2, "pressure_hpa": 1003.18,
       "gas_ohm": 111962, "iaq_score": 85.7, "gas_seq": 761, ...},
      ... bis zu 9 Slots ...],
   "diff": {"ok": true, "a": "Inlet", "b": "outlet", "dp_pa": 38.0, ...},
   "noise": {...}, "cooling": {...}, "motion": {...}, "system": {...}}

Dieses Modul
  - fragt die Adresse aus config.json "cm4_hub" im eigenen uasyncio-Task
    ab (run(), nicht blockierend über sensor_hub.http_get - ein nicht
    erreichbarer Hub friert weder Display noch Web-UI ein),
  - merkt sich den letzten Stand je Slot (STATE),
  - führt je benutztem Slot einen RAM-Verlauf (TieredHistory, max. 6 h,
    wie Extern 1-5) für die Diagramm-/Gauge-Widgets,
  - und einen Verlauf des Hub-Differenzdrucks (diff_history, in Pa, mit
    dem am Hub eingestellten Nullabgleich).

Sensoren werden im Tab5 als Quelle "hub1" ... "hub9" angesprochen (Slot-
Nummer des Hubs), siehe screens/widget_catalog.py und web_server.py.

Ein- und Ausschalten sowie eine neue Adresse wirken ohne Neustart: der Task
liest die Konfiguration bei jeder Runde neu.
"""

import time
import json

try:
    import uasyncio as asyncio
except ImportError:  # CPython (Tests)
    import asyncio

from sensors.history import TieredHistory

if hasattr(time, "ticks_ms"):
    ticks_ms = time.ticks_ms
    ticks_diff = time.ticks_diff
else:  # pragma: no cover - nur CPython
    def ticks_ms():
        return int(time.monotonic() * 1000)

    def ticks_diff(a, b):
        return a - b


MAX_SLOTS = 9
SOURCE_PREFIX = "hub"           # Quelle "hub1".."hub9" in Widget-Configs
METRIC_KEYS = ("temp_c", "humidity", "pressure_hpa", "iaq_score")
DEFAULT_PATH = "/api/data"
MAX_BYTES = 48 * 1024           # Beispiel-Antwort: ca. 7 KB

# ---------------------------------------------------------------------
# Von main.py gesetzt
# ---------------------------------------------------------------------
cfg_load = None      # -> komplette Konfiguration (config.load_readonly)
on_update = None     # Callback() nach jeder Runde mit neuen Werten (Hauptthread)
on_alarm = None      # Callback(liste neuer alarme, settings) bei steigender Flanke (Ton)

STATE = {
    "enabled": False,
    "ok": False,             # letzter Abruf erfolgreich UND nicht zu alt
    "msg": "Aus",
    "device": None,
    "url": None,
    "seq": None,
    "last_ok_ms": None,
    "errors": 0,
    "version": 0,            # zählt bei jeder neuen Messrunde hoch
    "sensors": {},           # slot (int) -> normalisierter Sensor-Datensatz
    "diff": None,
    "noise": None, "motion": None, "cooling": None, "energy": None, "system": None, "hx": None,
    "alarms": [],            # aktive Alarme: [{"key", "text", "level"}], siehe check_alarms()
}

_histories = {}              # slot -> TieredHistory (erst beim 1. Messwert angelegt)
_last_keys = {}              # slot -> Kennung der zuletzt aufgezeichneten Messung
_last_diff_key = [None]
diff_history = TieredHistory(keys=("dp_pa",))

# Anlagenwerte des Hubs (Lärm, Kälteanlage, Bewegung, Energie) als eigene
# Quelle "hubplant" für Diagramme und Gauge - ein Eintrag je Abfragerunde,
# nur mit den Werten, die der Hub gerade liefert.
PLANT_SOURCE = "hubplant"
PLANT_KEYS = ("noise_db", "hp_bar", "lp_bar", "t_evap", "t_cond", "superheat_k", "subcooling_k",
              "water_dt_k", "deviation_g", "power_w")
plant_history = TieredHistory(keys=PLANT_KEYS)


def plant_values(parsed):
    """Aktuelle Anlagenwerte aus einer ausgewerteten Antwort (nur vorhandene)."""
    out = {}
    n = parsed.get("noise") or {}
    if n.get("present") and n.get("ok"):
        out["noise_db"] = n.get("db")
    c = parsed.get("cooling") or {}
    if c.get("present"):
        inp = c.get("inputs") or {}
        for key, name in (("hp", "hp_bar"), ("lp", "lp_bar")):
            i = inp.get(key) or {}
            if i.get("ok"):
                out[name] = i.get("value")
        for key, name in (("t_evap", "t_evap"), ("t_cond", "t_cond"), ("superheat", "superheat_k"),
                          ("subcooling", "subcooling_k"), ("water_dt", "water_dt_k")):
            out[name] = c.get(key)
    m = parsed.get("motion") or {}
    if m.get("present"):
        out["deviation_g"] = m.get("deviation_g")
    e = parsed.get("energy") or {}
    if e.get("enabled") and e.get("present"):
        powers = [x.get("power_w") for x in e.get("meters") or [] if x.get("power_w") is not None]
        if powers:
            out["power_w"] = sum(powers)
    return {k: v for k, v in out.items() if v is not None}


# ---------------------------------------------------------------------
# Konfiguration
# ---------------------------------------------------------------------
def hub_cfg(cfg=None):
    if cfg is None:
        cfg = cfg_load() if cfg_load else {}
    return (cfg or {}).get("cm4_hub", {}) or {}


def is_enabled(cfg=None):
    hc = hub_cfg(cfg)
    return bool(hc.get("enabled")) and bool((hc.get("base_url") or "").strip())


def split_url(base_url, default_path=DEFAULT_PATH):
    """'192.168.1.105', 'http://192.168.1.105:8080' oder die komplette URL
    'http://192.168.1.105/api/data' -> ('192.168.1.105[:port]', '/api/data').
    Leere Adresse -> None. https wird nicht unterstützt (lokales Gerät)."""
    url = (base_url or "").strip()
    if not url:
        return None
    if "://" in url:
        url = url.split("://", 1)[1]
    if "/" in url:
        host, path = url.split("/", 1)
        path = "/" + path
    else:
        host, path = url, ""
    host = host.strip()
    if not host:
        return None
    if path in ("", "/"):
        path = default_path or DEFAULT_PATH
    return host, path


# ---------------------------------------------------------------------
# Auswertung (reine Funktionen, unter CPython testbar)
# ---------------------------------------------------------------------
# Häufige englische Meldungen des Hubs fürs Display übersetzen
_MSG_DE = {
    "No microphone": "Kein Mikrofon am Hub",
    "No unit found": "Kein Messumformer gefunden",
    "Switched off": "Am Hub ausgeschaltet",
    "No sensor found": "Kein Sensor gefunden",
    "No I2C accelerometer found": "Kein Beschleunigungssensor",
}


def _de(msg):
    return _MSG_DE.get(msg, msg) if isinstance(msg, str) else msg


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _reading_key(s):
    """Kennung einer Messung: gas_seq bzw. readings zählt der Hub pro
    Messung hoch, sonst Zeitstempel bzw. die Messwerte selbst."""
    for k in ("gas_seq", "readings", "reading_at"):
        if s.get(k) is not None:
            return (k, s.get(k))
    return ("val",) + tuple(s.get(k) for k in METRIC_KEYS)


def parse_data(data):
    """Antwort des Hubs -> {"device", "seq", "sensors": {slot: {...}},
    "diff": {...} oder None}. Wirft ValueError, wenn es kein SensorHub-
    JSON ist."""
    if not isinstance(data, dict) or not isinstance(data.get("sensors"), list):
        raise ValueError("kein SensorHub-JSON (Feld 'sensors' fehlt)")
    sensors = {}
    for raw in data["sensors"]:
        if not isinstance(raw, dict):
            continue
        try:
            slot = int(raw.get("slot"))
        except (TypeError, ValueError):
            continue
        if slot < 1 or slot > MAX_SLOTS:
            continue
        s = {
            "slot": slot,
            "name": (raw.get("name") or "").strip() or ("Sensor %d" % slot),
            "device_name": raw.get("device_name"),
            "model": raw.get("model"),
            "source": raw.get("source"),
            "host": raw.get("host"),
            "used": bool(raw.get("used")),
            "online": bool(raw.get("online")),
            "ok": bool(raw.get("ok")),
            "msg": _de(raw.get("msg")),
            "gas_ohm": _num(raw.get("gas_ohm")),
            "iaq_confidence": _num(raw.get("iaq_confidence")),
            "reading_age_s": _num(raw.get("reading_age_s")),
        }
        for k in METRIC_KEYS:
            s[k] = _num(raw.get(k))
        if s["humidity"] is not None:
            s["humidity"] = max(0.0, min(100.0, s["humidity"]))
        # Ohne Temperatur ist es keine brauchbare BME-Messung
        s["ok"] = s["ok"] and s["online"] and s["temp_c"] is not None
        s["key"] = _reading_key(raw)
        sensors[slot] = s

    diff = None
    d = data.get("diff")
    if isinstance(d, dict):
        diff = {"ok": bool(d.get("ok")), "msg": _de(d.get("msg")),
                "a": d.get("a"), "b": d.get("b"),
                "dp_pa": _num(d.get("dp_pa")), "dt_c": _num(d.get("dt_c")),
                "dh_pct": _num(d.get("dh_pct"))}
        w = d.get("window")
        if isinstance(w, dict):
            diff["avg"] = _num(w.get("avg"))
            diff["min"] = _num(w.get("min"))
            diff["max"] = _num(w.get("max"))
        if diff["dp_pa"] is None:
            diff["ok"] = False
    return {"device": data.get("device"), "seq": data.get("seq"),
            "sensors": sensors, "diff": diff,
            "noise": _parse_noise(data.get("noise")),
            "motion": _parse_motion(data.get("motion")),
            "cooling": _parse_cooling(data.get("cooling")),
            "energy": _parse_energy(data.get("energy")),
            "system": _parse_system(data.get("system")),
            "hx": _parse_hx(data.get("hx"))}


# --- weitere Bereiche des Hub-JSON (für die Kacheln Lärm, Bewegung,
# Kälteanlage, Energie, System). Fehlt ein Bereich, liefert die Funktion
# None; die Kachel zeigt dann "keine Daten".
def _parse_noise(n):
    if not isinstance(n, dict):
        return None
    w = n.get("window") if isinstance(n.get("window"), dict) else {}
    bands = n.get("bands_db")
    return {"enabled": bool(n.get("enabled", True)), "present": bool(n.get("present")),
            "ok": bool(n.get("ok")) and _num(n.get("db")) is not None, "msg": _de(n.get("msg")),
            "db": _num(n.get("db")), "peak_db": _num(n.get("peak_db")),
            "leq": _num(w.get("leq")), "avg": _num(w.get("avg")),
            "min": _num(w.get("min")), "max": _num(w.get("max")),
            "bands_db": [_num(b) for b in bands] if isinstance(bands, list) else None,
            "warn_db": _num(n.get("warn_threshold_db")), "alert_db": _num(n.get("alert_threshold_db"))}


def _parse_motion(m):
    if not isinstance(m, dict):
        return None
    q = m.get("quake") if isinstance(m.get("quake"), dict) else {}
    return {"enabled": bool(m.get("enabled", True)), "present": bool(m.get("present")),
            "magnitude_g": _num(m.get("magnitude_g")), "deviation_g": _num(m.get("deviation_g")),
            "triggered": bool(q.get("triggered")), "alarm_active": bool(q.get("alarm_active")),
            "ratio": _num(q.get("ratio")), "peak_ratio": _num(q.get("peak_ratio")),
            "trigger_ratio": _num(q.get("trigger_ratio")), "events": q.get("events"),
            "last_event_age_s": _num(q.get("last_event_age_s"))}


HX_POINTS = ("1", "2", "K")


def _parse_hx(h):
    """Block "hx" (Kühlermessung im h,x-Diagramm, gerechnet vom Hub, hx.py).
    Werte als Zahlen, Punkte als [x g/kg, t °C], Bewertung als code + args."""
    if not isinstance(h, dict):
        return None
    vals = h.get("values") if isinstance(h.get("values"), dict) else {}
    pts = h.get("points") if isinstance(h.get("points"), dict) else {}
    rng = h.get("range") if isinstance(h.get("range"), dict) else {}
    points = {}
    for k in HX_POINTS:
        q = pts.get(k)
        if isinstance(q, (list, tuple)) and len(q) == 2 and _num(q[0]) is not None and _num(q[1]) is not None:
            points[k] = (_num(q[0]), _num(q[1]))
        else:
            points[k] = None
    notes = []
    for n in h.get("notes") or []:
        if isinstance(n, dict) and n.get("code"):
            a = n.get("args") if isinstance(n.get("args"), dict) else {}
            notes.append({"level": n.get("level") or "ok", "code": str(n["code"]),
                          "args": dict((k, _num(v)) for k, v in a.items())})
    out = {"ok": bool(h.get("ok")) and points["1"] is not None and points["2"] is not None,
           "msg": h.get("msg") or "", "msg_code": h.get("msg_code") or "",
           "level": h.get("level") or "ok", "medium": h.get("medium") or "",
           "refrigerant": h.get("refrigerant") or "", "p_hpa": _num(h.get("p_hpa")),
           "label_in": h.get("label_in") or "", "label_out": h.get("label_out") or "",
           "values": dict((k, _num(v)) for k, v in vals.items() if _num(v) is not None),
           "points": points, "notes": notes,
           "range": dict((k, _num(rng.get(k))) for k in ("x_min", "x_max", "t_min", "t_max")
                         if _num(rng.get(k)) is not None)}
    return out


COOLING_INPUTS = ("hp", "lp", "t_suction", "t_liquid", "t_water1", "t_water2", "p_water1", "p_water2")
COOLING_CALC = ("t_evap", "t_cond", "superheat", "subcooling", "water_dt", "water_dp")


def _parse_cooling(c):
    if not isinstance(c, dict):
        return None
    out = {"present": bool(c.get("present")), "ok": bool(c.get("ok")),
           "refrigerant": c.get("refrigerant") or "", "water_type": c.get("water_type") or "",
           "inputs": {}}
    inputs = c.get("inputs") if isinstance(c.get("inputs"), dict) else {}
    for key in COOLING_INPUTS:
        i = inputs.get(key)
        if not isinstance(i, dict):
            continue
        val = _num(i.get("value"))
        out["inputs"][key] = {"name": i.get("name") or key, "unit": i.get("unit") or "",
                              "value": val if i.get("ok") else None, "ok": bool(i.get("ok")) and val is not None,
                              "msg": _de(i.get("msg"))}
    for key in COOLING_CALC:
        out[key] = _num(c.get(key))
    return out


# Mögliche Feldnamen je Messgröße eines Energiezählers (das Format der
# "meters"-Einträge ist am Hub noch nicht festgelegt - bekannte Varianten
# werden der Reihe nach probiert).
ENERGY_FIELDS = (
    ("power_w", ("power_w", "p_w", "power", "watt", "w")),
    ("energy_kwh", ("energy_kwh", "kwh", "energy", "total_kwh", "import_kwh")),
    ("voltage_v", ("voltage_v", "u_v", "voltage", "v")),
    ("current_a", ("current_a", "i_a", "current", "a")),
)


def _parse_energy(e):
    if not isinstance(e, dict):
        return None
    meters = []
    for i, m in enumerate(e.get("meters") or []):
        if not isinstance(m, dict):
            continue
        entry = {"name": m.get("name") or m.get("label") or ("Zaehler %d" % (i + 1)),
                 "ok": m.get("ok", True) is not False}
        for key, names in ENERGY_FIELDS:
            val = None
            for n in names:
                val = _num(m.get(n))
                if val is not None:
                    break
            entry[key] = val
        meters.append(entry)
    return {"enabled": bool(e.get("enabled")), "present": bool(e.get("present")),
            "ok": bool(e.get("ok")), "msg": _de(e.get("msg")), "meters": meters}


def _parse_system(y):
    if not isinstance(y, dict):
        return None
    wifi = y.get("wifi") if isinstance(y.get("wifi"), dict) else {}
    i2c = y.get("i2c") if isinstance(y.get("i2c"), dict) else {}
    scan = y.get("scan") if isinstance(y.get("scan"), dict) else {}
    return {"uptime_s": _num(y.get("uptime_s")), "cpu_temp_c": _num(y.get("cpu_temp_c")),
            "mem_free": _num(y.get("mem_free")), "booting": bool(y.get("booting")),
            "net_mode": wifi.get("mode"), "ip": wifi.get("ip"), "ssid": wifi.get("ssid"),
            "rssi": _num(wifi.get("rssi")),
            "i2c_ok": i2c.get("ok"), "i2c_sensors": i2c.get("sensors"),
            "scan_found": scan.get("found"), "poll_interval_s": _num(y.get("poll_interval_s"))}


def apply(parsed, ts=None):
    """Übernimmt eine ausgewertete Antwort in STATE und die Verläufe.
    -> True, wenn mindestens eine NEUE Messung dabei war."""
    ts = ts if ts is not None else time.time()
    fresh = False
    for slot, s in parsed["sensors"].items():
        if not s["ok"]:
            continue
        if _last_keys.get(slot) == s["key"]:
            continue   # unveränderte Messung nicht doppelt eintragen
        _last_keys[slot] = s["key"]
        values = {k: s[k] for k in METRIC_KEYS if s.get(k) is not None}
        if not values:
            continue
        hist = _histories.get(slot)
        if hist is None:
            hist = _histories[slot] = TieredHistory(keys=METRIC_KEYS)
        hist.add(values, ts=ts)
        fresh = True

    diff = parsed.get("diff")
    if diff and diff.get("ok"):
        key = (parsed.get("seq"), diff.get("dp_pa"))
        if key != _last_diff_key[0]:
            _last_diff_key[0] = key
            diff_history.add({"dp_pa": diff["dp_pa"]}, ts=ts)
            fresh = True

    plant = plant_values(parsed)
    if plant:
        plant_history.add(plant, ts=ts)

    STATE["device"] = parsed.get("device")
    STATE["seq"] = parsed.get("seq")
    STATE["sensors"] = parsed["sensors"]
    STATE["diff"] = diff
    for key in ("noise", "motion", "cooling", "energy", "system", "hx"):
        STATE[key] = parsed.get(key)
    STATE["ok"] = True
    STATE["msg"] = "OK"
    STATE["errors"] = 0
    STATE["last_ok_ms"] = ticks_ms()
    if fresh:
        STATE["version"] += 1
    return fresh


# ---------------------------------------------------------------------
# Lesen (Widgets, Web-UI)
# ---------------------------------------------------------------------
def _stale(cfg=None):
    """True, wenn seit offline_after_s keine Antwort mehr kam."""
    last = STATE.get("last_ok_ms")
    if last is None:
        return True
    limit = max(10, int(hub_cfg(cfg).get("offline_after_s", 60) or 60))
    return ticks_diff(ticks_ms(), last) > limit * 1000


def parse_source(source):
    """'hub3' -> 3, alles andere -> None."""
    if not isinstance(source, str) or not source.startswith(SOURCE_PREFIX):
        return None
    try:
        slot = int(source[len(SOURCE_PREFIX):])
    except ValueError:
        return None
    return slot if 1 <= slot <= MAX_SLOTS else None


def history(slot):
    return _histories.get(slot)


def slot_label(slot):
    s = STATE["sensors"].get(slot)
    if s and s.get("used") and s.get("name"):
        return s["name"]
    return "Sensor %d" % slot


def reading(slot):
    """Aktueller Stand eines Slots für die Kacheln:
    {"ok", "msg", "name", "temp_c", "humidity", "pressure_hpa", "iaq_score"}."""
    name = slot_label(slot)
    if not (STATE["enabled"] or is_enabled()):
        return {"ok": False, "msg": "SensorHub aus (/sensors)", "name": name}
    s = STATE["sensors"].get(slot)
    if STATE["last_ok_ms"] is None:
        msg = STATE.get("msg")
        return {"ok": False, "msg": msg if msg and msg != "Aus" else "Verbinde...", "name": name}
    if _stale():
        return {"ok": False, "msg": "Hub offline", "name": name}
    if s is None or not s.get("used"):
        return {"ok": False, "msg": "Slot %d nicht belegt" % slot, "name": name}
    if not s.get("ok"):
        return {"ok": False, "msg": s.get("msg") or "Offline", "name": name}
    out = {"ok": True, "msg": s.get("msg"), "name": name}
    for k in METRIC_KEYS:
        out[k] = s.get(k)
    return out


def section(name):
    """Bereich "noise"/"motion"/"cooling"/"energy"/"system"/"diff"/"hx" für die
    Kacheln - oder {"_offline": True, "msg": ...}, wenn der Hub aus/offline
    ist bzw. den Bereich nicht liefert."""
    if not (STATE["enabled"] or is_enabled()):
        return {"_offline": True, "msg": "SensorHub aus (/sensors)"}
    if STATE["last_ok_ms"] is None:
        msg = STATE.get("msg")
        return {"_offline": True, "msg": msg if msg and msg != "Aus" else "Verbinde..."}
    if _stale():
        return {"_offline": True, "msg": "Hub offline"}
    data = STATE.get(name)
    if data is None:
        return {"_offline": True, "msg": "Keine Daten vom Hub"}
    return data


def diff_reading():
    d = STATE.get("diff")
    if not STATE["enabled"] or d is None or _stale():
        return {"ok": False, "msg": "Keine Hub-Daten"}
    return d


def slot_options():
    """[(slot, label, used)] für die Auswahlfelder im Web-UI. Solange noch
    keine Antwort da ist, alle 9 Slots (der Hub meldet seine Belegung erst
    mit der ersten Antwort)."""
    sensors = STATE["sensors"]
    out = []
    for slot in range(1, MAX_SLOTS + 1):
        s = sensors.get(slot)
        used = bool(s and s.get("used"))
        if sensors and not used:
            continue
        out.append((slot, slot_label(slot), used))
    return out


def status_for_api():
    """Für /api/cm4-hub-status (Web-UI /sensors)."""
    age = None
    if STATE["last_ok_ms"] is not None:
        age = round(ticks_diff(ticks_ms(), STATE["last_ok_ms"]) / 1000.0, 1)
    sensors = []
    for slot in sorted(STATE["sensors"]):
        s = STATE["sensors"][slot]
        if not s.get("used"):
            continue
        sensors.append({k: s.get(k) for k in (
            "slot", "name", "device_name", "model", "source", "host", "online", "ok", "msg",
            "temp_c", "humidity", "pressure_hpa", "iaq_score", "gas_ohm", "reading_age_s")})
    return {"enabled": STATE["enabled"], "ok": STATE["ok"] and not _stale(),
            "msg": STATE["msg"], "device": STATE["device"], "url": STATE["url"],
            "age_s": age, "errors": STATE["errors"], "sensors": sensors,
            "diff": STATE["diff"], "alarms": STATE["alarms"],
            "alarm_settings": alarm_settings(),
            # Für die Live-Vorschau der SensorHub-Kacheln auf der Startseite
            "sections": {k: STATE.get(k) for k in ("noise", "motion", "cooling", "energy", "system", "hx")}}


# ---------------------------------------------------------------------
# Abruf-Task
# ---------------------------------------------------------------------
async def poll_once(hc):
    """Eine Abfrage. -> True bei neuen Messwerten."""
    target = split_url(hc.get("base_url"), hc.get("api_path") or DEFAULT_PATH)
    if target is None:
        STATE["ok"] = False
        STATE["msg"] = "Keine Adresse eingetragen"
        return False
    host, path = target
    STATE["url"] = "http://%s%s" % (host, path)
    import sensor_hub   # nicht blockierender HTTP-Client (select.poll)
    timeout_ms = int(max(1.0, float(hc.get("timeout_s", 5) or 5)) * 1000)
    try:
        status, body = await sensor_hub.http_get(host, path, timeout_ms=timeout_ms, max_bytes=MAX_BYTES)
        if status != 200:
            raise OSError("HTTP %s" % status)
        parsed = parse_data(json.loads(body))
    except Exception as e:
        STATE["errors"] += 1
        STATE["ok"] = False
        STATE["msg"] = "Nicht erreichbar (%s: %s)" % (e.__class__.__name__, e)
        return False
    return apply(parsed)


# ---------------------------------------------------------------------
# Alarme (Ton + Warnsymbol in der Statusleiste)
# ---------------------------------------------------------------------
ALARM_DEFAULTS = {
    "beep": True,               # Ton bei neuem Alarm
    "repeat_min": 0,            # solange aktiv alle n Minuten erneut piepen (0 = nur einmal)
    "offline": True,            # Hub antwortet nicht mehr (Warnsymbol)
    "offline_beep": False,      # ... und dabei auch piepen (Standard: still)
    "noise": True,              # Lärm >= Alarmschwelle des Hubs
    "motion": True,             # Erschütterungs-Alarm des Hubs
    "superheat_min_k": 3.0,     # Überhitzung darunter -> Alarm (0 = aus)
    "superheat_max_k": 0.0,     # Überhitzung darüber -> Alarm (0 = aus)
    "hp_max_bar": 0.0,          # Hochdruck darüber -> Alarm (0 = aus)
    "lp_min_bar": 0.0,          # Niederdruck darunter -> Alarm (0 = aus)
}


def alarm_settings(cfg=None):
    a = dict(ALARM_DEFAULTS)
    a.update(hub_cfg(cfg).get("alarms") or {})
    return a


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def check_alarms(settings=None):
    """Aktive Alarme aus dem aktuellen Zustand -> [{"key", "text", "level"}].
    Reine Funktion über STATE (unter CPython testbar). level "crit" = rot."""
    a = settings or alarm_settings()
    out = []
    if not STATE["enabled"]:
        return out
    if STATE["last_ok_ms"] is not None and _stale():
        if a.get("offline"):
            out.append({"key": "offline", "text": "SensorHub offline", "level": "crit",
                        "beep": bool(a.get("offline_beep"))})
        return out   # ohne frische Daten keine weiteren Prüfungen
    n = STATE.get("noise") or {}
    if a.get("noise") and n.get("ok") and n.get("db") is not None and n.get("alert_db") is not None \
            and n["db"] >= n["alert_db"]:
        out.append({"key": "noise", "text": "Lärm %.0f dB" % n["db"], "level": "warn"})
    m = STATE.get("motion") or {}
    if a.get("motion") and m.get("present") and (m.get("alarm_active") or m.get("triggered")):
        out.append({"key": "motion", "text": "Erschütterung", "level": "crit"})
    c = STATE.get("cooling") or {}
    if c.get("present"):
        sh = c.get("superheat")
        lo, hi = _f(a.get("superheat_min_k")), _f(a.get("superheat_max_k"))
        if sh is not None and lo > 0 and sh < lo:
            out.append({"key": "superheat_low", "text": "Überhitzung %.1f K" % sh, "level": "crit"})
        if sh is not None and hi > 0 and sh > hi:
            out.append({"key": "superheat_high", "text": "Überhitzung %.1f K" % sh, "level": "warn"})
        inp = c.get("inputs") or {}
        hp = (inp.get("hp") or {}).get("value")
        lp = (inp.get("lp") or {}).get("value")
        if hp is not None and _f(a.get("hp_max_bar")) > 0 and hp > _f(a.get("hp_max_bar")):
            out.append({"key": "hp_high", "text": "Hochdruck %.1f bar" % hp, "level": "crit"})
        if lp is not None and _f(a.get("lp_min_bar")) > 0 and lp < _f(a.get("lp_min_bar")):
            out.append({"key": "lp_low", "text": "Niederdruck %.1f bar" % lp, "level": "crit"})
    return out


_alarm_since = {}      # key -> ticks_ms des letzten Tons


def update_alarms():
    """Prüft die Alarme, merkt sie in STATE["alarms"] und meldet NEUE (bzw.
    fällige Erinnerungen) über on_alarm. -> Liste der neu gemeldeten."""
    a = alarm_settings()
    active = check_alarms(a)
    STATE["alarms"] = active
    now = ticks_ms()
    repeat_ms = int(_f(a.get("repeat_min")) * 60000)
    keys = set(x["key"] for x in active)
    for k in list(_alarm_since):
        if k not in keys:
            del _alarm_since[k]      # vorbei -> beim nächsten Mal wieder als neu melden
    new = []
    for x in active:
        last = _alarm_since.get(x["key"])
        if last is None or (repeat_ms > 0 and ticks_diff(now, last) >= repeat_ms):
            _alarm_since[x["key"]] = now
            new.append(x)
    if new and on_alarm is not None:
        try:
            on_alarm(new, a)
        except Exception as e:
            print("cm4_hub: Alarm-Meldung fehlgeschlagen:", e)
    return new


async def run():
    """Endlosschleife als uasyncio-Task (main.py startet sie über
    _supervised). Ist der Hub aus, wird nur alle 3 s die Konfiguration
    geprüft - Einschalten wirkt dadurch ohne Neustart."""
    while True:
        hc = hub_cfg()
        if not is_enabled():
            if STATE["enabled"]:
                STATE.update({"enabled": False, "ok": False, "msg": "Aus", "alarms": []})
                _alarm_since.clear()
                _notify()
            await asyncio.sleep(3)
            continue
        if not STATE["enabled"] and STATE["last_ok_ms"] is None:
            STATE["msg"] = "Verbinde..."
        STATE["enabled"] = True
        t0 = ticks_ms()
        try:
            fresh = await poll_once(hc)
        except Exception as e:   # Sicherheitsnetz, der Task soll nie sterben
            print("cm4_hub: Fehler beim Abruf:", e)
            fresh = False
        # Auch ohne neue Messung melden, wenn sich der Zustand (z.B. offline)
        # geändert haben kann - die Kacheln zeigen dann die Meldung.
        # Nach JEDER Runde melden: Lärm/Bewegung/Anlage ändern sich auch
        # ohne neue BME-Messung. Unveränderte Kacheln zeichnen nicht neu.
        update_alarms()
        _notify(True)
        interval_ms = max(3, int(hc.get("poll_interval_s", 10) or 10)) * 1000
        while ticks_diff(ticks_ms(), t0) < interval_ms:
            await asyncio.sleep(0.5)


def _notify(changed=True):
    if changed and on_update is not None:
        try:
            on_update()
        except Exception as e:
            print("cm4_hub: Anzeige-Update fehlgeschlagen:", e)
