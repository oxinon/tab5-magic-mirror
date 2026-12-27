"""
Direkte API-Anbindungen der Online-Kacheln - der Teil, den beide
Betriebsarten brauchen (edition.py). News, Krypto, Kalender, Warnungen,
WLED, Extern 1/2 usw. stehen in widget_sources_online.py und werden nur in
der Betriebsart "online" geladen (am Ende dieser Datei übernommen):
  - Wetter: Open-Meteo (key-los), dazu die Ortssuche für den Editor
  - KI-Widgets: eigener KI-/Status-Server (dc-monitor, room-monitor, ...)

Jede fetch_*(widget_cfg)-Funktion nimmt DIREKT das Widget-Config-Dict aus
config.json entgegen und gibt ein Dict mit mindestens "ok" (bool) zurück -
bei Erfolg die Datenfelder, bei Fehlschlag "msg" mit einer kurzen
Fehlerbeschreibung. Wird von screens/widget_catalog.py aufgerufen.
"""

try:
    import urequests as requests
except ImportError:
    import requests  # Desktop-Fallback für Tests ohne MicroPython

import time

from ascii_text import to_ascii

# Deutsche Kurzbeschreibungen statt der englischen Originale aus dem
# Core2-Projekt, damit es zur restlichen (deutschen) Oberfläche passt.
WEATHER_CODES = {
    0: ("Klar", "clear"), 1: ("Meist klar", "clear"),
    2: ("Teilweise bewölkt", "cloudy"), 3: ("Bedeckt", "cloudy"),
    45: ("Nebel", "fog"), 48: ("Reifnebel", "fog"),
    51: ("Leichter Nieselregen", "rain"), 53: ("Nieselregen", "rain"), 55: ("Dichter Nieselregen", "rain"),
    56: ("Gefrierender Nieselregen", "rain"), 57: ("Gefrierender Nieselregen", "rain"),
    61: ("Leichter Regen", "rain"), 63: ("Regen", "rain"), 65: ("Starker Regen", "rain"),
    66: ("Gefrierender Regen", "rain"), 67: ("Gefrierender Regen", "rain"),
    71: ("Leichter Schnee", "snow"), 73: ("Schnee", "snow"), 75: ("Starker Schnee", "snow"),
    77: ("Schneegriesel", "snow"),
    80: ("Regenschauer", "rain"), 81: ("Regenschauer", "rain"), 82: ("Heftige Schauer", "rain"),
    85: ("Schneeschauer", "snow"), 86: ("Schneeschauer", "snow"),
    95: ("Gewitter", "storm"), 96: ("Gewitter mit Hagel", "storm"), 99: ("Schweres Gewitter", "storm"),
}


def _get_json(url, timeout=10, headers=None):
    r = requests.get(url, timeout=timeout, headers=headers) if headers else requests.get(url, timeout=timeout)
    try:
        return r.json()
    finally:
        try:
            r.close()
        except Exception:
            pass


# ---------------------------------------------------------------------
# Orts-Suche fürs Web-UI (Standort für Wetter/Luftqualität, Regional-
# schlüssel für Warnungen) - kein API-Key nötig.
# ---------------------------------------------------------------------
def geocode_search(query):
    """Standortsuche für Wetter/Luftqualität (Open-Meteo-Geocoding)."""
    url = "https://geocoding-api.open-meteo.com/v1/search?name=%s&count=5&language=de&format=json" % query
    data = _get_json(url)
    results = []
    for res in data.get("results", []) or []:
        parts = [res.get("name")]
        if res.get("admin1"):
            parts.append(res["admin1"])
        if res.get("country"):
            parts.append(res["country"])
        results.append({
            "label": ", ".join(p for p in parts if p),
            "latitude": res.get("latitude"),
            "longitude": res.get("longitude"),
        })
    return results


# ---------------------------------------------------------------------
# Wetter (Open-Meteo, kein API-Key nötig)
# ---------------------------------------------------------------------
def fetch_weather(widget_cfg):
    """widget_cfg (aus config.json) braucht: "latitude"/"longitude"
    (float), optional "units" ("celsius"|"fahrenheit", Default celsius)
    und "location" (nur als Anzeigename, nicht für die Abfrage nötig)."""
    lat, lon = widget_cfg.get("latitude"), widget_cfg.get("longitude")
    if lat is None or lon is None:
        return {"ok": False, "msg": "Kein Standort konfiguriert (Breiten-/Längengrad fehlt)"}
    units = widget_cfg.get("units", "celsius")
    temp_unit = "fahrenheit" if units == "fahrenheit" else "celsius"
    url = (
        "https://api.open-meteo.com/v1/forecast?latitude={}&longitude={}"
        "&current=temperature_2m,apparent_temperature,relative_humidity_2m,"
        "wind_speed_10m,wind_gusts_10m,weather_code,is_day"
        "&temperature_unit={}&wind_speed_unit=kmh&timezone=auto"
    ).format(lat, lon, temp_unit)
    try:
        data = _get_json(url)
        cur = data.get("current", {})
        code = cur.get("weather_code", 0)
        desc, group = WEATHER_CODES.get(int(code), ("Unbekannt", "cloudy"))
        # Nachts + klarer Himmel -> eigene Icon-Gruppe (Mond+Sterne statt
        # Sonne, siehe screens/widget_catalog.py::_draw_weather_icon()).
        # is_day fehlt im Response nur in seltenen Fehlerfällen - dann
        # lieber "Tag" annehmen (Sonne ist der unauffälligere Default als
        # ein Mond am helllichten Tag).
        is_day = cur.get("is_day", 1)
        if group == "clear" and not is_day:
            group = "clear_night"
        return {
            "ok": True,
            "location": to_ascii(widget_cfg.get("location", "")),
            "group": group,
            "description": to_ascii(desc),
            "temperature": cur.get("temperature_2m"),
            "feels_like": cur.get("apparent_temperature"),
            "humidity": cur.get("relative_humidity_2m"),
            "wind": cur.get("wind_speed_10m"),
            "gusts": cur.get("wind_gusts_10m"),
            "unit": "F" if units == "fahrenheit" else "C",
        }
    except Exception as e:
        return {"ok": False, "msg": "Wetter-Fehler: %s" % e}


# ---------------------------------------------------------------------------
# DC-Monitor (Micro-Datacenter-Überwachung mit KI-Kurzfassung) - kompakte
# Widget-API "GET <base_url>/api/widget" (Schema "dc-monitor.widget/1").
# ?ascii=1: Umlaute umschreiben (die Tab5-Schriften können keine),
# ?fields=...: nur die Felder, die das Widget wirklich anzeigt (kleinere
# Antwort, weniger RAM). Der Server liefert laut Doku nie einen leeren
# Text: ist die KI aus/nicht erreichbar, erzeugt er die Sätze regelbasiert.
# ---------------------------------------------------------------------------
_DC_MONITOR_FIELDS = "level,status_text,headline,summary,health,summary_source,summary_age_s,rack"


def _normalize_base_url(raw):
    """Fehlendes "http://" ergänzen und abschließenden "/" entfernen - wer nur
    die IP eintippt (z.B. "192.168.1.40"), bekäme sonst von requests sofort
    einen Fehler ("invalid URL")."""
    base_url = (raw or "").strip().rstrip("/")
    if base_url and "://" not in base_url:
        base_url = "http://" + base_url
    return base_url


def dc_monitor_url(widget_cfg):
    """Vollständige Abruf-URL oder None (keine Adresse eingetragen).

    Universell für alle KI-/Status-Backends (dc-monitor, room-monitor, ...):
      - nur Adresse ("http://192.168.1.10:5036")  -> "<Adresse>/api/widget"
        (mit ?ascii=1&fields=... - Backends, die das nicht kennen,
        ignorieren die Parameter)
      - Adresse MIT Pfad ("http://host:8080/api/raum/widget") -> genau diese
        URL, unverändert."""
    base_url = _normalize_base_url(widget_cfg.get("base_url"))
    if not base_url:
        return None
    rest = base_url.split("://", 1)[-1]
    if "/" in rest:
        return base_url          # vollständige URL mit eigenem Pfad
    return "%s/api/widget?ascii=1&fields=%s" % (base_url, _DC_MONITOR_FIELDS)


# Status-Wörter -> Level, falls ein Backend kein numerisches "level" liefert
_STATUS_LEVELS = {
    "ok": 0, "good": 0, "normal": 0, "green": 0, "gut": 0,
    "watch": 1, "info": 1, "notice": 1, "hinweis": 1, "beobachten": 1,
    "warn": 2, "warning": 2, "degraded": 2, "serious": 2, "warnung": 2, "yellow": 2, "orange": 2,
    "crit": 3, "critical": 3, "alarm": 3, "error": 3, "down": 3, "kritisch": 3, "red": 3,
}
_LEVEL_TEXTS = ("OK", "Hinweis", "Warnung", "Kritisch")


# Herkunft der Kurzfassung ("summary_source" der Widget-API) -> Anzeige
SUMMARY_SOURCE_TEXTS = {"ki": "KI-Kurzfassung", "ki-analyse": "KI-Analyse", "regel": "Regel (ohne KI)"}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _clock_text(t_utc, now_utc=None):
    """Epoch -> "13:42" (heute) bzw. "17.10. 13:42" in Ortszeit; None, solange
    die Uhr des Tab5 noch nicht gestellt ist (dann nur "vor N min")."""
    if t_utc is None:
        return None
    try:
        if time.localtime(t_utc)[0] < 2024:
            return None
        import ntp_clock
        t = ntp_clock.from_epoch(int(t_utc))
        n = ntp_clock.from_epoch(int(now_utc if now_utc is not None else time.time()))
    except Exception:
        return None
    if (t[0], t[1], t[2]) == (n[0], n[1], n[2]):
        return "%02d:%02d" % (t[3], t[4])
    return "%02d.%02d. %02d:%02d" % (t[2], t[1], t[3], t[4])


def _age_text(age_s):
    if age_s is None:
        return None
    age_s = max(0, int(age_s))
    if age_s < 90:
        return "gerade eben"
    if age_s < 3600:
        return "vor %d min" % (age_s // 60)
    if age_s < 86400:
        h, m = age_s // 3600, (age_s % 3600) // 60
        return "vor %d h %02d min" % (h, m) if h < 6 else "vor %d h" % h
    return "vor %d Tagen" % (age_s // 86400) if age_s >= 172800 else "vor 1 Tag"


def dc_summary_meta(d, now=None):
    """Zeile "Herkunft · Uhrzeit · Alter" zur Kurzfassung, z.B.
    "KI-Kurzfassung | 13:42 | vor 6 min" oder "Regel (ohne KI) | Stand 13:47".
    d: Ergebnis von parse_dc_monitor(). Alter wird zum Anzeigezeitpunkt neu
    gerechnet (gilt auch für Daten aus dem Zwischenspeicher)."""
    if not d or not d.get("ok"):
        return ""
    now = time.time() if now is None else now
    src = d.get("summary_source")
    at = d.get("summary_at")
    age = (now - at) if at is not None else None
    parts = [SUMMARY_SOURCE_TEXTS.get(src) or (("Quelle: " + src) if src else "")]
    clock = d.get("summary_clock")
    if src == "regel":
        # Regeltext entsteht bei jedem Abruf neu aus den Messwerten - Zeit = Stand der Messwerte
        if clock:
            parts.append("Stand " + clock)
        elif age is not None:
            parts.append(_age_text(age))
    else:
        if clock:
            parts.append(clock)
        if age is not None:
            parts.append(_age_text(age))
    return " | ".join(p for p in parts if p)


def _first_text(*values):
    for v in values:
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def parse_dc_monitor(data):
    """Antwort eines KI-/Status-Backends -> Anzeige-dict (gemeinsam für den
    Abruf im Hintergrund-Thread und den direkten Abruf im Access-Point-Modus).

    Bewusst tolerant, damit verschiedene Backends ohne Anpassung
    funktionieren (bekannt: "dc-monitor.widget/1", "room-monitor.widget/1").
    Erwartet werden nur diese Kernfelder - alles andere wird ignoriert:
      level        0-3 (0 OK, 1 Hinweis, 2 Warnung, 3 Kritisch) - ersatzweise
                   wird "status" ("ok"/"watch"/"warn"/"critical" ...) ausgewertet
      status_text  kurzer Statustext (sonst aus level abgeleitet)
      health       0-100 (optional; auch "score")
      headline     Überschrift (auch "title" oder advice.title)
      summary      Fließtext (auch "text"/"message" oder advice.text)"""
    if not isinstance(data, dict):
        return {"ok": False, "msg": "Unerwartetes Antwortformat"}
    advice = data.get("advice") if isinstance(data.get("advice"), dict) else {}
    level = None
    try:
        if data.get("level") is not None:
            level = int(data.get("level"))
    except (TypeError, ValueError):
        level = None
    if level is None:
        level = _STATUS_LEVELS.get(str(data.get("status") or "").strip().lower(), 0)
    level = max(0, min(3, level))
    headline = _first_text(data.get("headline"), data.get("title"), advice.get("title"))
    summary = _first_text(data.get("summary"), data.get("text"), data.get("message"), advice.get("text"))
    if not headline and not summary and data.get("level") is None and not data.get("status"):
        return {"ok": False, "msg": "Antwort ohne level/status/headline/summary"}
    health = data.get("health")
    if health is None:
        health = data.get("score")
    # Herkunft + Zeitpunkt der Kurzfassung. Gerechnet wird mit dem ALTER
    # (summary_age_s), nicht mit dem Zeitstempel des Servers - so stimmt die
    # Angabe auch, wenn die Uhren von Server und Tab5 auseinanderlaufen.
    src = str(data.get("summary_source") or "").strip().lower() or None
    age = _num(data.get("summary_age_s"))
    if age is None and _num(data.get("summary_ts")) is not None and _num(data.get("ts")) is not None:
        age = _num(data.get("ts")) - _num(data.get("summary_ts"))
    if src == "regel" and _num(data.get("data_age_s")) is not None:
        age = _num(data.get("data_age_s"))      # Regeltext = Stand der Messwerte
    received = time.time()
    summary_at = received - max(0.0, age) if age is not None else None
    return {
        "ok": True,
        "level": level,
        "status_text": to_ascii(_first_text(data.get("status_text"), data.get("level_text")) or _LEVEL_TEXTS[level]),
        "headline": to_ascii(headline),
        "summary": to_ascii(summary),
        "health": health,
        "summary_source": src,
        "summary_age_s": data.get("summary_age_s"),
        "summary_at": summary_at,
        "summary_clock": _clock_text(summary_at, received),
        "summary_model": to_ascii(_first_text(data.get("summary_model"))) or None,
        "rack": to_ascii(_first_text(data.get("rack"), data.get("name"))),
        "schema": data.get("schema"),
    }


def fetch_dc_monitor(widget_cfg):
    """widget_cfg braucht "base_url" (z.B. "http://192.168.1.10:5036")."""
    url = dc_monitor_url(widget_cfg)
    if not url:
        return {"ok": False, "msg": "Keine Server-Adresse konfiguriert"}
    try:
        return parse_dc_monitor(_get_json(url, timeout=8))
    except Exception as e:
        return {"ok": False, "msg": "KI-Server nicht erreichbar: %s" % e}


# ---------------------------------------------------------------------
# Betriebsart "online": die Abrufe der Online-Kacheln dazuladen und unter
# demselben Namen anbieten (widget_sources.fetch_news ...). Im HMI-Betrieb
# bleibt das Modul ungeladen (weniger RAM).
# ---------------------------------------------------------------------
import edition  # noqa: E402

if edition.IS_ONLINE:
    import widget_sources_online as _online  # noqa: E402
    for _name in dir(_online):
        if not _name.startswith("__") and _name not in globals():
            globals()[_name] = getattr(_online, _name)
    del _name
