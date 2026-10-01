"""
Daten-API im Format des Core2 SensorHub:  GET /api/data

Gleiches Schema ("core2-sensorhub.data/1"), gleiche Feldnamen und
Bedeutungen wie beim Core2 (dessen api_data.py), damit Abnehmer wie der
Raum-Monitor-Tracker im Docker-Stack nur die Adresse ändern müssen:

  - sensors: die beiden NanoC6/BME688 (sensor_hub.py) - Werte eines
    Sensors, der offline ist / Fehler meldet, sind null
  - diff:    Differenzdruck/-temperatur/-feuchte zwischen den beiden
  - noise:   Mikrofon DES TAB5 (Pegel, Spitzenwert, 8 Bänder in dB,
             30-s-Fenster mit Leq)
  - motion:  Beschleunigungssensor DES TAB5 (STA/LTA-Erschütterungstrigger)
  - system:  Tab5 (Laufzeit, Speicher, WLAN/Sensor-AP, Akku, Uhr)
  - seq:     Messzähler (neue Messrunde der Sensoren oder Erschütterungs-
             alarm) - Long-Poll: /api/data?since=<seq>&wait=<s> (max. 30)

Abweichung zum Core2: "device" = "Tab5 SensorHub" (Schema unverändert).

Zeitangaben: *_age_s = Sekunden seit dem Ereignis (immer verfügbar),
*_at = Unix-Zeit (nur, wenn die Uhr gestellt ist, sonst null).
"""

import gc

import live_stats
import sensor_hub

SCHEMA = "core2-sensorhub.data/1"
DEVICE = "Tab5 SensorHub"

UNITS = {
    "temp_c": "°C", "humidity": "% rF", "pressure_hpa": "hPa", "gas_ohm": "Ohm",
    "iaq_score": "0-100, hoeher = bessere Luft", "dp_pa": "Pa", "dt_c": "K", "dh_pct": "% rF",
    "sound_db": "dB (dBFS + calibration_offset_db, nicht geeicht)",
    "accel": "g", "vib_ratio": "STA/LTA-Verhaeltnis",
}

# ---------------------------------------------------------------------
# Von main.py gesetzt (liefern jeweils ein dict, siehe main.py)
# ---------------------------------------------------------------------
get_noise = None     # {"ok","msg","db","peak_db","bands_db","band_hz","t_ms"}
get_motion = None    # {"ok","x","y","z","t_ms","quake":{...},"alarm_active","events","last_event_ms","trigger_ratio","enabled"}
get_system = None    # {"booting","uptime_s","wifi":{...},"time":{...},"power":{...}}
unix_time = None     # -> Unix-Zeit (int) oder None, wenn die Uhr nicht gestellt ist
get_sensors = None   # optional: Liste der beiden Sensor-dicts (Format wie sensor_hub.STATE["sensors"]);
                     # ohne = Sensor-Hub (NanoC6). main.py setzt es auf die normalen externen Quellen.


def _r(v, n):
    if v is None:
        return None
    try:
        return round(float(v), n) + 0.0
    except (TypeError, ValueError):
        return None


def _age(now, tk):
    return None if tk is None else round(sensor_hub.ticks_diff(now, tk) / 1000.0, 1)


def _at(unix, age):
    return None if unix is None or age is None else int(unix - age)


def _call(fn):
    try:
        return (fn() if fn else None) or {}
    except Exception as e:
        return {"ok": False, "msg": str(e)}


def _sensor(s, now, unix):
    ok = bool(s.get("ok"))
    iaq = s.get("iaq") or {}
    poll_age = _age(now, s.get("last_ok_ms"))
    read_age = _age(now, s.get("reading_ms"))
    return {
        "slot": s.get("slot"),
        "name": s.get("name"),
        "device_name": s.get("device_name"),
        "host": s.get("host"),
        "online": bool(s.get("online")),
        "ok": ok,
        "msg": s.get("msg"),
        "temp_c": _r(s.get("temperature"), 2) if ok else None,
        "humidity": _r(s.get("humidity"), 2) if ok else None,
        "pressure_hpa": _r(s.get("pressure"), 2) if ok else None,
        "gas_ohm": s.get("gas") if ok else None,
        "iaq_score": _r(iaq.get("score"), 1) if ok and iaq.get("ok", True) else None,
        "iaq_confidence": _r(iaq.get("confidence"), 0) if ok else None,
        "iaq_mode": iaq.get("mode") if ok else None,
        "gas_seq": s.get("gas_seq"),
        "readings": s.get("readings", 0),
        "reading_age_s": read_age,
        "reading_at": _at(unix, read_age),
        "poll_age_s": poll_age,
        "sensor_mem_free": s.get("mem_free"),
    }


def _diff(cfg, sensors, win):
    df = sensor_hub.diff(cfg, sensors)
    return {
        "ok": bool(df.get("ok")),
        "msg": df.get("msg"),
        "a": df.get("a"), "b": df.get("b"),
        "invert": df.get("invert"),
        "dp_pa": df.get("dp_pa"),
        "dp_hpa": df.get("dp_hpa"),
        "raw_pa": df.get("raw_pa"),
        "zero_offset_pa": df.get("zero_offset_pa"),
        "dt_c": df.get("dt"),
        "dh_pct": df.get("dh"),
        "window": live_stats.stats("dp_pa", win).summary(1),
    }


def _noise(nc, now, win):
    nz = _call(get_noise)
    ok = bool(nz.get("ok"))
    return {
        "enabled": nc.get("enabled", True),
        "ok": ok,
        "msg": None if ok else nz.get("msg"),
        "db": nz.get("db") if ok else None,
        "peak_db": nz.get("peak_db"),
        "bands_db": nz.get("bands_db") if ok else None,
        "band_hz": nz.get("band_hz") if ok else None,
        "age_s": _age(now, nz.get("t_ms")),
        "window": live_stats.stats("noise_db", win, leq=True).summary(1),
        "calibration_offset_db": nc.get("calibration_offset_db"),
        "warn_threshold_db": nc.get("warn_threshold_db"),
        "alert_threshold_db": nc.get("alert_threshold_db"),
    }


def _motion(now, unix, win):
    m = _call(get_motion)
    x, y, z = m.get("x") or 0.0, m.get("y") or 0.0, m.get("z") or 0.0
    mag = (x * x + y * y + z * z) ** 0.5
    q = m.get("quake") or {}
    ev_age = _age(now, m.get("last_event_ms"))
    return {
        "enabled": m.get("enabled", True),
        "accel": {"x": _r(x, 4), "y": _r(y, 4), "z": _r(z, 4)},
        "magnitude_g": _r(mag, 4),
        "deviation_g": _r(abs(mag - 1.0), 4),
        "age_s": _age(now, m.get("t_ms")),
        "window": {
            "deviation_g": live_stats.stats("accel_dev_g", win).summary(4),
            "vib_ratio": live_stats.stats("vib_ratio", win).summary(2),
        },
        "quake": {
            "triggered": bool(q.get("triggered")),
            "alarm_active": bool(m.get("alarm_active")),
            "ratio": q.get("ratio"),
            "peak_ratio": q.get("peak_ratio"),
            "trigger_ratio": m.get("trigger_ratio"),
            "sta": q.get("sta"),
            "lta": q.get("lta"),
            "events": m.get("events", 0),
            "last_event_age_s": ev_age,
            "last_event_at": _at(unix, ev_age),
        },
    }


def _system(hc, now, unix):
    sysd = _call(get_system)
    scan = sensor_hub.STATE.get("scan") or {}
    wifi = dict(sysd.get("wifi") or {})
    wifi["stations"] = sensor_hub.station_count()
    return {
        "booting": bool(sysd.get("booting")),
        "uptime_s": sysd.get("uptime_s"),
        "mem_free": gc.mem_free() if hasattr(gc, "mem_free") else None,
        "wifi": wifi,
        "time": sysd.get("time") or {"valid": unix is not None, "source": None},
        "scan": {"running": bool(scan.get("running")), "found": scan.get("found"),
                 "age_s": _age(now, scan.get("last_ms"))},
        "power": sysd.get("power"),
        "poll_interval_s": hc.get("poll_interval_s"),
    }


def _unix():
    try:
        return unix_time() if unix_time else None
    except Exception:
        return None


def build(cfg):
    st = sensor_hub.STATE
    hc = sensor_hub.hub_cfg(cfg)
    nc = hc.get("noise", {}) or {}
    now = sensor_hub.ticks_ms()
    unix = _unix()
    win = sensor_hub.window_s(cfg)
    sensors = st["sensors"]
    if get_sensors is not None:
        try:
            sensors = get_sensors()
        except Exception as e:
            print("api_data: Sensoren nicht lesbar:", e)
    upd = st["updated"]
    return {
        "schema": SCHEMA,
        "device": DEVICE,
        "seq": st["seq"],
        "ts": unix,
        "time_valid": unix is not None,
        "sensors_age_s": _age(now, upd.get("sensors")),
        "window_s": win,
        "sensors": [_sensor(s, now, unix) for s in sensors],
        "diff": _diff(cfg, sensors, win),
        "noise": _noise(nc, now, win),
        "motion": _motion(now, unix, win),
        "system": _system(hc, now, unix),
        "units": UNITS,
    }


def parse_query(path):
    q = {}
    if "?" not in path:
        return q
    for part in path.split("?", 1)[1].split("&"):
        if "=" in part:
            k, v = part.split("=", 1)
            q[k] = v
        elif part:
            q[part] = ""
    return q


async def wait_for_change(since, wait_s):
    """Long-Poll: wartet, bis STATE["seq"] != since oder wait_s abgelaufen.
    -> True, wenn sich etwas geändert hat."""
    wait_ms = int(max(0.0, min(30.0, wait_s)) * 1000)
    t0 = sensor_hub.ticks_ms()
    while sensor_hub.STATE["seq"] == since:
        if sensor_hub.ticks_diff(sensor_hub.ticks_ms(), t0) >= wait_ms:
            return False
        await sensor_hub.sleep_ms(100)
    return True
