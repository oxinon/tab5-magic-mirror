"""
Sensor-Hub: das Tab5 fragt die externen M5 NanoC6 (mit BME688) selbst ab -
der Core2 SensorHub wird dafür nicht mehr gebraucht. Portiert aus dessen
sensor_client.py (gleiche Logik, gleiche Meldungen), nur mit eigenem
Zustand statt live_state und Tab5-Konfiguration (config.json
"sensor_hub", siehe config.py DEFAULTS).

Jeder NanoC6 liefert unter http://<ip>/api/status z.B.:

  {"device_name": "Extern 1",
   "bme680": {"ok": true, "temperature": 24.23, "humidity": 59.9,
              "pressure": 1017.71, "gas": 14285, "gas_seq": 423},
   "iaq": {"ok": true, "score": 91.7, "confidence": 100.0, "mode": "fixed"},
   "sensor_error": null, "mem_free": 139680, ...}

Ablauf (eigener uasyncio-Task, siehe run()):
  1. Suche: solange ein Slot leer/offline ist, wird alle scan_interval_s der
     Bereich x.x.x.<scan_start>..<scan_end> im Netz der Sensoren abgeklopft
     (Sensor-AP des Tab5: 192.168.4.x). Als Sensor zählt nur, wer auf
     api_path gültiges JSON mit "bme680" liefert.
  2. Zuordnung zu Slot 1/2 (compute_assignment):
       a) feste IP im Slot eingetragen          -> genau die
       b) "match_name" im Slot eingetragen       -> Sensor mit diesem device_name
       c) sonst automatisch, alphabetisch nach device_name
  3. Abfrage: alle poll_interval_s werden die zugeordneten Sensoren
     abgefragt; Ergebnis in STATE["sensors"] (Extern 1/2 im Tab5, /api/data).

Der HTTP-Client ist wie beim Core2 selbst geschrieben und nicht blockierend
(select.poll + kurze awaits) - ein nicht erreichbarer Sensor friert so
weder Display noch Web-UI ein, und der Socket wird immer geschlossen.
"""

import time
import json
import socket
import select
import errno

try:
    import uasyncio as asyncio
except ImportError:  # CPython (Tests)
    import asyncio

import live_stats

if hasattr(time, "ticks_ms"):
    ticks_ms = time.ticks_ms
    ticks_diff = time.ticks_diff
    ticks_add = time.ticks_add
else:  # pragma: no cover - nur CPython
    def ticks_ms():
        return int(time.monotonic() * 1000)

    def ticks_diff(a, b):
        return a - b

    def ticks_add(a, b):
        return a + b


async def sleep_ms(ms):
    if hasattr(asyncio, "sleep_ms"):
        await asyncio.sleep_ms(ms)
    else:
        await asyncio.sleep(ms / 1000)


# ---------------------------------------------------------------------
# Von main.py gesetzt
# ---------------------------------------------------------------------
cfg_load = None            # -> komplette Konfiguration (config.load_readonly)
get_own_ip = None          # -> eigene IP im Netz der Sensoren (net_config.sensor_net_ip)
get_station_count = None   # -> Anzahl Geräte im Sensor-AP oder None

DEFAULT_LABELS = ("Extern 1", "Extern 2")


def empty_sensor(slot):
    return {"slot": slot, "name": "Sensor %d" % slot, "device_name": None, "host": None,
            "online": False, "ok": False, "msg": None,
            "temperature": None, "humidity": None, "pressure": None, "gas": None,
            "gas_seq": None, "iaq": None, "mem_free": None,
            "errors": 0, "last_ok_ms": None, "reading_ms": None, "readings": 0}


# Zustand (entspricht live_state.STATE des Core2, soweit hier gebraucht)
STATE = {
    "sensors": [empty_sensor(1), empty_sensor(2)],
    "scan": {"running": False, "found": None, "last_ms": None},
    "seq": 0,          # Messzähler: neue Messrunde oder Erschütterungsalarm
    "version": 0,      # Anzeige-Version: jede Änderung an den Slots
    "updated": {},     # name -> ticks_ms (sensors, quake_event)
}


def mark(name, bump=True):
    STATE["updated"][name] = ticks_ms()
    if bump:
        STATE["seq"] += 1


def hub_cfg(cfg=None):
    cfg = cfg if cfg is not None else (cfg_load() if cfg_load else {})
    return cfg.get("sensor_hub", {}) or {}


def is_enabled(cfg=None):
    return bool(hub_cfg(cfg).get("enabled"))


def window_s(cfg=None):
    return max(5, int(hub_cfg(cfg).get("window_s", 30)))


def _labels(cfg):
    srcs = (cfg.get("room_sensor", {}) or {}).get("external_sources") or []
    out = []
    for i in range(2):
        s = srcs[i] if i < len(srcs) else {}
        out.append((s.get("name") or DEFAULT_LABELS[i]).strip())
    return out


# ---------------------------------------------------------------------
# Minimaler, nicht blockierender HTTP/1.0-GET-Client (vom Core2)
# ---------------------------------------------------------------------
_EINPROGRESS = (115, 119, getattr(errno, "EINPROGRESS", 115))
_EAGAIN = (11, getattr(errno, "EAGAIN", 11))
_ETIMEDOUT = getattr(errno, "ETIMEDOUT", 110)
_POLLERR = getattr(select, "POLLERR", 8)
_POLLHUP = getattr(select, "POLLHUP", 16)


async def _wait_ready(poller, mask, deadline):
    while True:
        for item in poller.poll(0):
            ev = item[1]
            if ev & (mask | _POLLERR | _POLLHUP):
                return ev
        if ticks_diff(deadline, ticks_ms()) <= 0:
            raise OSError(_ETIMEDOUT)
        await sleep_ms(15)


def _dechunk(body):
    out = b""
    while body:
        i = body.find(b"\r\n")
        if i < 0:
            break
        try:
            n = int(body[:i].split(b";")[0].strip(), 16)
        except ValueError:
            break
        if n == 0:
            break
        out += body[i + 2:i + 2 + n]
        body = body[i + 2 + n + 2:]
    return out


def parse_response(raw):
    """-> (status_code, body_bytes). Wirft ValueError bei Müll."""
    i = raw.find(b"\r\n\r\n")
    sep = 4
    if i < 0:
        i = raw.find(b"\n\n")
        sep = 2
    if i < 0:
        raise ValueError("no HTTP header")
    head = raw[:i].decode()
    body = raw[i + sep:]
    lines = head.split("\n")
    parts = lines[0].split()
    if len(parts) < 2 or not parts[0].startswith("HTTP/"):
        raise ValueError("bad status line")
    status = int(parts[1])
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            if k.strip().lower() == "transfer-encoding" and "chunked" in v.lower():
                body = _dechunk(body)
    return status, body


def _content_length(raw):
    i = raw.find(b"\r\n\r\n")
    if i < 0:
        return None, None
    for line in raw[:i].split(b"\r\n")[1:]:
        if line.lower().startswith(b"content-length:"):
            try:
                return i + 4, int(line.split(b":", 1)[1].strip())
            except ValueError:
                return None, None
    return None, None


async def http_get(host, path="/", timeout_ms=3000, max_bytes=8192):
    """GET http://host[:port]/path -> (status, body_bytes)."""
    port = 80
    if ":" in host:
        host, p = host.rsplit(":", 1)
        port = int(p)
    deadline = ticks_add(ticks_ms(), timeout_ms)
    addr = socket.getaddrinfo(host, port)[0][-1]
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setblocking(False)
        try:
            s.connect(addr)
        except OSError as e:
            if e.args[0] not in _EINPROGRESS:
                raise
        poller = select.poll()
        poller.register(s, select.POLLOUT)
        ev = await _wait_ready(poller, select.POLLOUT, deadline)
        if ev & (_POLLERR | _POLLHUP):
            raise OSError("connect failed")

        req = ("GET {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\n"
               "Accept: application/json\r\n\r\n").format(path, host).encode()
        while req:
            try:
                n = s.send(req)
                req = req[n:]
            except OSError as e:
                if e.args[0] not in _EAGAIN:
                    raise
                await _wait_ready(poller, select.POLLOUT, deadline)

        poller.modify(s, select.POLLIN)
        raw = b""
        while True:
            await _wait_ready(poller, select.POLLIN, deadline)
            try:
                chunk = s.recv(512)
            except OSError as e:
                if e.args[0] in _EAGAIN:
                    continue
                if raw:  # Gegenstelle hat hart geschlossen, Daten sind aber da
                    break
                raise
            if not chunk:
                break
            raw += chunk
            if len(raw) > max_bytes:
                raise ValueError("response too large")
            start, cl = _content_length(raw)
            if cl is not None and len(raw) - start >= cl:
                break
        return parse_response(raw)
    finally:
        try:
            s.close()
        except Exception:
            pass


async def fetch_status(host, path, timeout_ms):
    """Fragt einen Sensor ab. -> dict oder wirft eine Exception."""
    status, body = await http_get(host, path, timeout_ms)
    if status != 200:
        raise OSError("HTTP {}".format(status))
    data = json.loads(body)
    if not isinstance(data, dict) or not ("bme680" in data or "bme688" in data):
        raise ValueError("not a sensor")
    return data


# ---------------------------------------------------------------------
# Geräteliste, Zuordnung zu den Slots
# ---------------------------------------------------------------------
# host -> {"name", "data", "last_ok_ms", "errors", "msg", "reading_key",
#          "readings", "reading_ms"}
_devices = {}
_last_scan_ms = None
_rescan_requested = False


def request_rescan():
    """Vom Web-UI ("Jetzt suchen"): nächste Runde sofort + mit Suche."""
    global _rescan_requested
    _rescan_requested = True


def _age_s(dev, now):
    if not dev or dev.get("last_ok_ms") is None:
        return None
    return ticks_diff(now, dev["last_ok_ms"]) / 1000.0


def _host_key(h):
    try:
        return int(h.rsplit(".", 1)[1].split(":")[0])
    except (ValueError, IndexError):
        return 0


def compute_assignment(slots_cfg, known):
    """slots_cfg: Liste mit 2 Slot-Konfigurationen; known: {host: device_name}.
    -> [host_or_None, host_or_None]. Reine Funktion (testbar)."""
    result = [None, None]
    taken = set()
    for i in range(2):
        h = (slots_cfg[i].get("host") or "").strip()
        if h:
            result[i] = h
            taken.add(h)
    reserved = set()
    for i in range(2):
        mn = (slots_cfg[i].get("match_name") or "").strip().lower()
        if result[i] is not None or not mn:
            continue
        reserved.add(mn)
        for h in sorted(known):
            if h not in taken and (known[h] or "").strip().lower() == mn:
                result[i] = h
                taken.add(h)
                break
    free = sorted(
        [((known[h] or "").lower(), _host_key(h), h) for h in known
         if h not in taken and (known[h] or "").strip().lower() not in reserved]
    )
    for i in range(2):
        if result[i] is None and not (slots_cfg[i].get("match_name") or "").strip() and free:
            result[i] = free.pop(0)[2]
    return result


def _num(v, off=0.0):
    try:
        return float(v) + float(off or 0)
    except (TypeError, ValueError):
        return None


def _slots_cfg(sc):
    slots = list(sc.get("slots") or [])
    while len(slots) < 2:
        slots.append({})
    return slots[:2]


def build_slot(i, host, slot_cfg, sens_cfg, now, label):
    """Baut den Anzeige-Datensatz für Slot i (0/1) aus der Geräteliste.
    label = Name der Quelle im Tab5 (room_sensor.external_sources[i].name)."""
    st = empty_sensor(i + 1)
    mn = (slot_cfg.get("match_name") or "").strip()
    if host is None:
        st["name"] = label or st["name"]
        st["msg"] = "Waiting for '{}'...".format(mn) if mn else "Searching..."
        return st
    st["host"] = host
    dev = _devices.get(host)
    data = dev.get("data") if dev else None
    if dev:
        st["errors"] = dev.get("errors", 0)
        st["last_ok_ms"] = dev.get("last_ok_ms")
        st["reading_ms"] = dev.get("reading_ms")
        st["readings"] = dev.get("readings", 0)
    if not data:
        st["name"] = label or st["name"]
        st["msg"] = (dev.get("msg") if dev else None) or "Connecting to {}...".format(host)
        return st

    st["device_name"] = data.get("device_name")
    st["name"] = label or st["device_name"] or st["name"]
    bme = data.get("bme680") or data.get("bme688") or {}
    st["temperature"] = _num(bme.get("temperature"), slot_cfg.get("temp_offset"))
    hum = _num(bme.get("humidity"), slot_cfg.get("humidity_offset"))
    st["humidity"] = None if hum is None else max(0.0, min(100.0, hum))
    st["pressure"] = _num(bme.get("pressure"), slot_cfg.get("pressure_offset"))
    st["gas"] = bme.get("gas")
    st["gas_seq"] = bme.get("gas_seq")
    iaq = data.get("iaq")
    st["iaq"] = iaq if isinstance(iaq, dict) else None
    st["mem_free"] = data.get("mem_free")

    age = _age_s(dev, now)
    offline_after = max(10, sens_cfg.get("offline_after_s", 60))
    st["online"] = age is not None and age <= offline_after
    bme_ok = bme.get("ok", True) and st["temperature"] is not None
    st["ok"] = st["online"] and bool(bme_ok)
    if not st["online"]:
        st["msg"] = "Offline (no answer for {}s)".format(int(age)) if age is not None else "Offline"
    elif not bme_ok:
        st["msg"] = data.get("sensor_error") or "BME688 error on sensor"
    elif (dev.get("errors") or 0) > 0:
        st["msg"] = "Retrying ({} missed)".format(dev["errors"])
    else:
        st["msg"] = "OK"
    return st


def diff(cfg, sensors=None):
    """Differenzdruck/-temperatur/-feuchte zwischen den beiden Sensoren
    (Sensor 1 minus Sensor 2, bzw. umgekehrt bei invert). Die Slot-Offsets
    sind in den Einzelwerten schon enthalten, zero_offset_pa ist der
    Nullabgleich (Web-UI "Nullabgleich")."""
    sensors = sensors or STATE["sensors"]
    dc = hub_cfg(cfg).get("diff", {}) or {}
    invert = bool(dc.get("invert", False))
    zero = _num(dc.get("zero_offset_pa")) or 0.0
    a, b = (sensors[1], sensors[0]) if invert else (sensors[0], sensors[1])
    out = {"ok": False, "invert": invert, "zero_offset_pa": zero,
           "a": a.get("name"), "b": b.get("name")}
    if not (a.get("ok") and b.get("ok")):
        missing = [s.get("name") for s in (a, b) if not s.get("ok")]
        out["msg"] = "Waiting for " + " & ".join(str(m) for m in missing)
        return out
    if a.get("pressure") is None or b.get("pressure") is None:
        out["msg"] = "No pressure reading"
        return out
    raw_pa = (a["pressure"] - b["pressure"]) * 100.0
    dp = raw_pa - zero

    def r(v, n):  # "+ 0.0" macht aus -0.0 eine saubere 0.0
        return round(v, n) + 0.0

    out.update({
        "ok": True,
        "raw_pa": r(raw_pa, 2),
        "dp_pa": r(dp, 1),
        "dp_hpa": r(dp / 100.0, 3),
        "dt": None if a.get("temperature") is None or b.get("temperature") is None
        else r(a["temperature"] - b["temperature"], 2),
        "dh": None if a.get("humidity") is None or b.get("humidity") is None
        else r(a["humidity"] - b["humidity"], 1),
    })
    return out


def _signature(st):
    iaq = st.get("iaq") or {}
    return (st.get("host"), st.get("name"), st.get("online"), st.get("ok"), st.get("msg"),
            st.get("temperature"), st.get("humidity"), st.get("pressure"),
            st.get("gas"), iaq.get("score"), st.get("readings"))


def _publish(cfg, now):
    sc = hub_cfg(cfg)
    slots_cfg = _slots_cfg(sc)
    labels = _labels(cfg)
    forget_ms = max(600, 10 * sc.get("offline_after_s", 60)) * 1000
    # lange verschwundene Geräte vergessen (z.B. Sensor dauerhaft entfernt)
    for h in list(_devices):
        dev = _devices[h]
        ref = dev.get("last_ok_ms")
        if ref is None or ticks_diff(now, ref) > forget_ms:
            if not any(((s.get("host") or "").strip() == h) for s in slots_cfg):
                del _devices[h]
    known = {h: d.get("name") for h, d in _devices.items() if d.get("data")}
    assignment = compute_assignment(slots_cfg, known)
    changed = False
    new = []
    for i in range(2):
        st = build_slot(i, assignment[i], slots_cfg[i], sc, now, labels[i])
        if _signature(st) != _signature(STATE["sensors"][i]):
            changed = True
        new.append(st)
    STATE["sensors"] = new
    if changed:
        STATE["version"] += 1
    return assignment


_fresh = False  # True, sobald in der laufenden Runde eine NEUE Messung kam


def _reading_key(data):
    """Kennung einer Messung: gas_seq (zählt der NanoC6 pro BME688-Messung
    hoch), sonst ersatzweise die Messwerte selbst."""
    bme = data.get("bme680") or data.get("bme688") or {}
    seq = bme.get("gas_seq")
    if seq is not None:
        return ("seq", seq)
    return ("val", bme.get("temperature"), bme.get("humidity"), bme.get("pressure"), bme.get("gas"))


def _record(host, data, now):
    global _fresh
    name = data.get("device_name")
    prev = _devices.get(host)
    # Gleicher Sensor unter neuer IP (neuer DHCP-Lease)? Alten Eintrag weg,
    # Messzähler aber mitnehmen.
    if name:
        for h in list(_devices):
            if h != host and _devices[h].get("name") == name:
                if prev is None or not prev.get("data"):
                    prev = _devices[h]
                del _devices[h]
    key = _reading_key(data)
    readings = (prev or {}).get("readings", 0)
    reading_ms = (prev or {}).get("reading_ms")
    if prev is None or prev.get("reading_key") != key:
        readings += 1
        reading_ms = now
        _fresh = True
    _devices[host] = {"name": name, "data": data, "last_ok_ms": now, "errors": 0, "msg": "OK",
                      "reading_key": key, "readings": readings, "reading_ms": reading_ms}


async def _poll_host(host, path, timeout_ms):
    try:
        data = await fetch_status(host, path, timeout_ms)
        _record(host, data, ticks_ms())
        return True
    except Exception as e:
        dev = _devices.setdefault(host, {"name": None, "data": None, "last_ok_ms": None, "errors": 0})
        dev["errors"] = dev.get("errors", 0) + 1
        dev["msg"] = "No answer from {} ({})".format(host, e.__class__.__name__)
        return False


async def _probe(host, path, timeout_ms, found):
    try:
        data = await fetch_status(host, path, timeout_ms)
        _record(host, data, ticks_ms())
        found.append(host)
    except Exception:
        pass


async def scan(cfg, own_ip, exclude=()):
    """Klopft den konfigurierten Adressbereich im Sensor-Netz ab (je 4 parallel)."""
    global _last_scan_ms
    sc = hub_cfg(cfg)
    prefix = own_ip.rsplit(".", 1)[0]
    own_last = own_ip.rsplit(".", 1)[1]
    start = max(1, int(sc.get("scan_start", 2)))
    end = min(254, int(sc.get("scan_end", 12)))
    path = sc.get("api_path", "/api/status")
    timeout_ms = int(min(2.0, max(0.5, float(sc.get("timeout_s", 3)))) * 1000)
    hosts = ["{}.{}".format(prefix, n) for n in range(start, end + 1)
             if str(n) != own_last and "{}.{}".format(prefix, n) not in exclude]
    found = []
    STATE["scan"]["running"] = True
    try:
        for i in range(0, len(hosts), 4):
            await asyncio.gather(*[_probe(h, path, timeout_ms, found) for h in hosts[i:i + 4]])
    finally:
        _last_scan_ms = ticks_ms()
        STATE["scan"] = {"running": False, "last_ms": _last_scan_ms, "found": len(found)}
    return found


def station_count():
    try:
        return get_station_count() if get_station_count else None
    except Exception:
        return None


def _scan_due(cfg, now, online_hosts):
    sc = hub_cfg(cfg)
    if _last_scan_ms is None:
        return True
    if ticks_diff(now, _last_scan_ms) < max(5, sc.get("scan_interval_s", 20)) * 1000:
        return False
    # Nur suchen, wenn überhaupt ein weiteres Gerät im AP hängt, das noch
    # kein bekannter Sensor ist (spart Funkverkehr).
    n = station_count()
    return n is None or n > len(online_hosts)


def _commit_round(cfg):
    """Nach einer Abfragerunde: kam eine neue Messung, Messzähler EINMAL
    hochzählen und den Differenzdruck in die Fensterstatistik aufnehmen."""
    global _fresh
    if not _fresh:
        return False
    _fresh = False
    df = diff(cfg, STATE["sensors"])
    if df.get("ok"):
        live_stats.stats("dp_pa", window_s(cfg)).add(df["dp_pa"])
    mark("sensors")
    return True


async def cycle(cfg, own_ip, force_scan=False):
    """Eine Runde: zugeordnete Sensoren abfragen, bei Bedarf suchen, publizieren."""
    sc = hub_cfg(cfg)
    path = sc.get("api_path", "/api/status")
    timeout_ms = int(max(0.5, float(sc.get("timeout_s", 3))) * 1000)

    assignment = _publish(cfg, ticks_ms())
    hosts = [h for h in assignment if h]
    if hosts:
        await asyncio.gather(*[_poll_host(h, path, timeout_ms) for h in hosts])
    now = ticks_ms()
    _publish(cfg, now)

    sensors = STATE["sensors"]
    fixed = [(s.get("host") or "").strip() for s in _slots_cfg(sc)]
    need = any(sensors[i]["host"] is None or (not sensors[i]["online"] and not fixed[i])
               for i in range(2))
    online_hosts = [s["host"] for s in sensors if s["online"]]
    if own_ip and (force_scan or (need and _scan_due(cfg, now, online_hosts))):
        await scan(cfg, own_ip, exclude=online_hosts)
        _publish(cfg, ticks_ms())
    _commit_round(cfg)


async def run():
    """Endlosschleife als uasyncio-Task (von main.py über _supervised
    gestartet). Ist der Hub in der Konfiguration aus, wartet der Task nur
    (Einschalten wirkt nach einem Neustart, wie bei den übrigen Quellen)."""
    global _rescan_requested
    if not is_enabled():
        return
    while True:
        force = _rescan_requested
        _rescan_requested = False
        t0 = ticks_ms()
        cfg = cfg_load()
        try:
            ip = get_own_ip() if get_own_ip else None
            await cycle(cfg, ip, force_scan=force)
        except Exception as e:
            print("sensor_hub cycle error:", e)
        interval_ms = max(2, int(hub_cfg(cfg).get("poll_interval_s", 10))) * 1000
        while ticks_diff(ticks_ms(), t0) < interval_ms and not _rescan_requested:
            await sleep_ms(200)


# ---------------------------------------------------------------------
# Für das Tab5 (Extern 1/2) und das Web-UI
# ---------------------------------------------------------------------
def _rnd(v, n):
    return None if v is None else round(v, n)


def slot_values(i):
    """Werte von Slot i (0/1) im Format der bisherigen externen Quellen
    (widget_sources.fetch_climate_ext) - plus "readings" zum Erkennen
    neuer Messungen."""
    st = STATE["sensors"][i]
    iaq = st.get("iaq") or {}
    ok = bool(st.get("ok"))
    return {"ok": ok, "msg": st.get("msg"),
            "temp_c": _rnd(st.get("temperature"), 2) if ok else None,
            "humidity": _rnd(st.get("humidity"), 2) if ok else None,
            "pressure_hpa": _rnd(st.get("pressure"), 2) if ok else None,
            "iaq_score": iaq.get("score") if ok and iaq.get("ok", True) else None,
            "readings": st.get("readings", 0)}
