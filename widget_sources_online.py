"""
Direkte API-Anbindungen der Online-Kacheln (nur Betriebsart "online", siehe
edition.py): News (RSS/Atom), Krypto, Aktien, Zitat, Warnungen (NINA) mit
Ortssuche, Luftqualität, EWS, DEFCON, Elbe-Pegel, Kalender (iCal), externes
Raumklima (Extern 1/2), WLED, Server-/PC-Status.

Wird nur in der Betriebsart "online" geladen - widget_sources.py übernimmt
dann alle Namen von hier, damit die Aufrufer (widget_sources.fetch_news ...)
gleich bleiben. Die gemeinsamen Teile (Wetter, KI-Widgets, _get_json) stehen
in widget_sources.py.
"""

try:
    import urequests as requests
except ImportError:
    import requests  # Desktop-Fallback für Tests ohne MicroPython


import sys


import time


from ascii_text import to_ascii
from widget_sources import _get_json


# Obergrenzen fuer Textantworten (RSS/iCal). Ohne Grenze lud `r.text` die KOMPLETTE
# Antwort (bytes + str = doppelter RAM): ein sehr grosser Kalender oder ein
# unerwartet riesiger Feed konnte den Speicher sprengen (MemoryError im
# Hintergrund-Thread). Ueber der Grenze wird abgeschnitten und geloggt.
MAX_FEED_BYTES = 256 * 1024


MAX_ICS_BYTES = 768 * 1024


def _read_text_limited(r, limit):
    """Antworttext (UTF-8) mit hoechstens `limit` Bytes."""
    raw = getattr(r, "raw", None)
    if raw is not None and hasattr(raw, "read") and getattr(r, "_cached", "n/a") is None:
        data = raw.read(limit + 1)      # urequests: Body noch nicht gelesen
    else:
        data = r.content                # anderer Client (Desktop-Tests)
    if data is None:
        data = b""
    if len(data) > limit:
        print("widget_sources: Antwort groesser als %d Bytes - abgeschnitten" % limit)
        data = data[:limit]
    try:
        return str(data, "utf-8")
    except Exception:
        for cut in (1, 2, 3):           # evtl. mitten in einem Mehrbyte-Zeichen abgeschnitten
            try:
                return str(data[:-cut], "utf-8")
            except Exception:
                pass
        return data.decode()


def ags_search(query):
    """Ortssuche für NINA-Warnungen (Amtlicher Regionalschlüssel). Stadt-
    staaten (Hamburg/Berlin/Bremen) haben keinen eigenen Kreis-Eintrag in
    der API-Antwort - fällt in dem Fall auf den Gemeindeschlüssel zurück."""
    is_plz = query.isdigit() and len(query) == 5
    param = "postalCode" if is_plz else "name"
    url = "https://openplzapi.org/de/Localities?%s=%s" % (param, query)
    data = _get_json(url)
    results = []
    seen = set()
    for loc in data if isinstance(data, list) else []:
        district = loc.get("district") or {}
        municipality = loc.get("municipality") or {}
        federal_state = loc.get("federalState") or {}
        key_source = district.get("key") or municipality.get("key")
        if not key_source:
            continue
        ars = key_source + "0" * (12 - len(key_source))
        if ars in seen:
            continue
        seen.add(ars)
        area_name = district.get("name") or municipality.get("name")
        parts = [loc.get("name"), area_name, federal_state.get("name")]
        results.append({"label": ", ".join(p for p in parts if p), "ars": ars})
        if len(results) >= 8:
            break
    return results


# ---------------------------------------------------------------------
# News (RSS/Atom, kein API-Key nötig) - eigener, sehr einfacher XML-Tag-
# Extraktor statt eines echten XML-Parsers (den MicroPython nicht
# mitbringt), reicht für die flache Struktur von RSS 2.0.
# ---------------------------------------------------------------------
# Pro Widget-id ein eigener Rotations-Zähler, damit mehrere News-Kacheln
# mit unterschiedlichen Quellen unabhängig voneinander durchrotieren.
_news_source_idx = {}


def _tag_content(text, tag, start=0):
    open_tag = "<" + tag
    close_tag = "</" + tag + ">"
    i = text.find(open_tag, start)
    if i == -1:
        return None, -1
    i = text.find(">", i)
    if i == -1:
        return None, -1
    i += 1
    j = text.find(close_tag, i)
    if j == -1:
        return None, -1
    return text[i:j], j + len(close_tag)


def _clean_xml_text(s):
    s = s.strip()
    if s.startswith("<![CDATA[") and s.endswith("]]>"):
        s = s[9:-3]
    s = s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    s = s.replace("&quot;", '"').replace("&#39;", "'").replace("&apos;", "'")
    s = _named_entities(_numeric_entities(s))
    return to_ascii(s.strip())


NEWS_TEXT_MAX = 420          # Zeichen Kurztext je Meldung (mehr passt auch auf 2x2 nicht)


_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}


def _strip_tags(s):
    out = []
    i = 0
    while True:
        j = s.find("<", i)
        if j == -1:
            out.append(s[i:])
            break
        out.append(s[i:j])
        k = s.find(">", j)
        if k == -1:
            break
        out.append(" ")
        i = k + 1
    return "".join(out)


# Häufige benannte HTML-Entities in deutschen Feeds (Rest bleibt stehen)
_NAMED_ENTITIES = {"auml": "ä", "ouml": "ö", "uuml": "ü", "Auml": "Ä", "Ouml": "Ö", "Uuml": "Ü",
                   "szlig": "ß", "euro": "€", "ndash": "–", "mdash": "—", "hellip": "...",
                   "bdquo": "„", "ldquo": "“", "rdquo": "”", "lsquo": "‘", "rsquo": "’",
                   "laquo": "«", "raquo": "»", "nbsp": " ", "eacute": "é", "egrave": "è"}


def _named_entities(s):
    if "&" not in s:
        return s
    for name, ch in _NAMED_ENTITIES.items():
        s = s.replace("&" + name + ";", ch)
    return s


def _numeric_entities(s):
    out = []
    i = 0
    while True:
        j = s.find("&#", i)
        if j == -1:
            out.append(s[i:])
            break
        k = s.find(";", j)
        if k == -1 or k - j > 9:
            out.append(s[i:j + 2])
            i = j + 2
            continue
        out.append(s[i:j])
        code = s[j + 2:k]
        try:
            out.append(chr(int(code[1:], 16) if code[:1] in ("x", "X") else int(code)))
        except (ValueError, OverflowError):
            pass
        i = k + 1
    return "".join(out)


def _news_text(raw, limit=NEWS_TEXT_MAX):
    """RSS-description / Atom-summary -> reiner Kurztext: CDATA, maskiertes
    HTML und Tags entfernen, Entities auflösen, Leerraum zusammenfassen,
    auf `limit` Zeichen kürzen (am Wortende, mit "...")."""
    if not raw:
        return ""
    s = raw.strip()[:3000]
    if s.startswith("<![CDATA[") and s.endswith("]]>"):
        s = s[9:-3]
    s = s.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    s = _strip_tags(s)
    s = s.replace("&nbsp;", " ").replace("&quot;", '"').replace("&#39;", "'").replace("&apos;", "'")
    s = s.replace("&amp;", "&")
    s = _named_entities(_numeric_entities(s))
    s = " ".join(s.split())
    s = to_ascii(s)
    if len(s) > limit:
        cut = s.rfind(" ", 0, limit)
        s = s[:cut if cut > limit // 2 else limit].rstrip(" ,;:-") + "..."
    return s


def _news_time(raw):
    """pubDate ("Sun, 18 Oct 2026 12:30:00 +0200") oder Atom-Datum
    ("2026-10-18T12:30:00+02:00") -> "18.10. 12:30" (Zeitzone der Quelle)."""
    s = (raw or "").strip()
    if not s:
        return ""
    try:
        if len(s) >= 16 and s[4] == "-" and s[10] in "T ":
            return "%s.%s. %s" % (s[8:10], s[5:7], s[11:16])
        p = s.replace(",", " ").split()
        if p and not p[0][:1].isdigit():
            p = p[1:]
        mon = _MONTHS.get(p[1][:3].lower())
        if mon and ":" in p[3]:
            return "%02d.%02d. %s" % (int(p[0]), mon, p[3][:5])
    except (IndexError, ValueError):
        pass
    return ""


def _news_entries(text, max_items):
    """RSS (<item>) und Atom (<entry>) -> [{"title", "text", "time"}]."""
    tag = "item" if text.find("<item") != -1 else "entry"
    items = []
    pos = 0
    while len(items) < max_items:
        block, next_pos = _tag_content(text, tag, pos)
        if block is None:
            break
        pos = next_pos
        title, _ = _tag_content(block, "title")
        if not title:
            continue
        desc = None
        for t in (("description", "content:encoded") if tag == "item" else ("summary", "content")):
            desc, _ = _tag_content(block, t)
            if desc and desc.strip():
                break
        when = None
        for t in (("pubDate", "dc:date") if tag == "item" else ("published", "updated")):
            when, _ = _tag_content(block, t)
            if when:
                break
        title = _clean_xml_text(title)
        body = _news_text(desc)
        if body.startswith(title):          # manche Feeds wiederholen die Schlagzeile
            body = body[len(title):].lstrip(" .:-")
        items.append({"title": title, "text": body, "time": _news_time(when)})
    return items


def fetch_news(widget_cfg):
    """widget_cfg braucht: "id" (fürs unabhängige Rotieren mehrerer
    Widgets), "sources" (Liste von {"name": .., "feedUrl": ..}), optional
    "max_items" (Default 5). Holt bei jedem Aufruf EINE Quelle (reihum
    wechselnd, wie im Original-Docker-Projekt) statt alle gleichzeitig -
    einfacher und schneller als mehrere Feeds pro Zyklus zu laden.
    items: [{"title", "text" (Kurztext), "time" ("18.10. 12:30")}] - RSS und Atom."""
    widget_id = widget_cfg.get("id", "news")
    sources = [s for s in (widget_cfg.get("sources") or []) if (s.get("feedUrl") or "").strip()]
    if not sources:
        return {"ok": False, "msg": "Keine Quelle konfiguriert", "items": [], "source_name": ""}

    idx = _news_source_idx.get(widget_id, 0) % len(sources)
    _news_source_idx[widget_id] = idx + 1
    src = sources[idx]
    name = src.get("name") or "News"
    url = src["feedUrl"].strip()
    max_items = int(widget_cfg.get("max_items", 5) or 5)

    r = None
    try:
        r = requests.get(url, timeout=12)
        text = _read_text_limited(r, MAX_FEED_BYTES)
        items = _news_entries(text, max_items)
        text = None
        if not items:
            return {"ok": False, "msg": "Keine Meldungen im Feed", "items": [], "source_name": to_ascii(name)}
        return {"ok": True, "items": items, "source_name": to_ascii(name)}
    except Exception as e:
        return {"ok": False, "msg": "News-Fehler: %s" % e, "items": [], "source_name": to_ascii(name)}
    finally:
        # Socket IMMER schliessen (frueher nur im Erfolgsfall -> bei einem Fehler
        # im Lesen/Parsen blieb der Socket bis zum GC offen).
        if r is not None:
            try:
                r.close()
            except Exception:
                pass


# ---------------------------------------------------------------------
# Luftqualität (Außenluft, Open-Meteo - unabhängig vom lokalen BME688-
# "air_quality"-Widget, das die Innenraumluft misst)
# ---------------------------------------------------------------------
def fetch_air_quality(widget_cfg):
    lat, lon = widget_cfg.get("latitude"), widget_cfg.get("longitude")
    if lat is None or lon is None:
        return {"ok": False, "msg": "Kein Standort konfiguriert (Breiten-/Längengrad fehlt)"}
    url = (
        "https://air-quality-api.open-meteo.com/v1/air-quality?latitude={}"
        "&longitude={}&current=european_aqi,pm10,pm2_5,ozone&timezone=auto"
    ).format(lat, lon)
    try:
        data = _get_json(url)
        cur = data.get("current", {})
        return {
            "ok": True,
            "location": to_ascii(widget_cfg.get("location", "")),
            "aqi": cur.get("european_aqi"),
            "pm10": cur.get("pm10"),
            "pm25": cur.get("pm2_5"),
            "ozone": cur.get("ozone"),
        }
    except Exception as e:
        return {"ok": False, "msg": "Luftqualität-Fehler: %s" % e}


# ---------------------------------------------------------------------
# Amtliche Warnungen (warnung.bund.de / NINA-BBK, kein API-Key nötig)
# ---------------------------------------------------------------------
def fetch_warnings(widget_cfg):
    """widget_cfg braucht "ars" (Amtlicher Regionalschlüssel, 12-stellig -
    z.B. über die Gemeindesuche auf warnung.bund.de ermitteln)."""
    ars = (widget_cfg.get("ars") or "").strip()
    if not ars:
        return {"ok": False, "msg": "Kein Regionalschlüssel (ARS) konfiguriert", "warnings": []}
    url = "https://warnung.bund.de/api31/dashboard/%s.json" % ars
    try:
        data = _get_json(url)
        warnings = []
        for item in data if isinstance(data, list) else []:
            payload = item.get("payload", {}) or {}
            pdata = payload.get("data", {}) or {}
            title = pdata.get("headline") or "Warnung"
            sev_raw = pdata.get("severity", "")
            severity = "critical" if sev_raw in ("Severe", "Extreme") else "moderate"
            warnings.append({"title": to_ascii(title), "severity": severity})
        return {"ok": True, "warnings": warnings}
    except Exception as e:
        return {"ok": False, "msg": "Warnungen-Fehler: %s" % e, "warnings": []}


# ---------------------------------------------------------------------
# Krypto-Kurse (CoinGecko, kein API-Key nötig)
# ---------------------------------------------------------------------
def fetch_crypto(widget_cfg):
    """widget_cfg braucht "symbols" (Liste von CoinGecko-IDs, z.B.
    ["bitcoin","ethereum"] - NICHT die Börsenkürzel), optional "currency"
    (Default "usd")."""
    symbols = widget_cfg.get("symbols") or []
    currency = (widget_cfg.get("currency") or "usd").lower()
    if not symbols:
        return {"ok": False, "msg": "Keine Coins konfiguriert", "prices": []}

    ids = ",".join(symbols)
    url = ("https://api.coingecko.com/api/v3/simple/price?ids=%s&vs_currencies=%s"
           "&include_24hr_change=true") % (ids, currency)
    try:
        # CoinGecko blockt Anfragen ohne "beschreibenden" User-Agent mit 403.
        r = requests.get(url, timeout=12, headers={"User-Agent": "Tab5Dash/1.0 (MicroPython; ESP32)"})
        data = r.json()
        try:
            r.close()
        except Exception:
            pass
        prices = []
        for sym in symbols:
            entry = data.get(sym, {}) or {}
            prices.append({
                "id": sym,
                "ticker": sym[:4].upper(),
                "price": entry.get(currency),
                "change24h": entry.get(currency + "_24h_change"),
                "currency": currency,
            })
        return {"ok": True, "prices": prices}
    except Exception as e:
        return {"ok": False, "msg": "Krypto-Fehler: %s" % e, "prices": []}


# ---------------------------------------------------------------------
# Aktienkurse (Yahoo-Finance-Chart-Endpunkt, kein API-Key nötig)
# ---------------------------------------------------------------------
CURRENCY_SYMBOLS = {
    # ASCII-Symbole, wo es welche gibt ($ ist schon ASCII) - bei
    # Euro/Pfund/Yen bewusst KEIN Unicode-Symbol (€/£/¥), da die LVGL-
    # Fonts auf dieser Firmware nur ASCII (0x20-0x7E) unterstützen (siehe
    # ascii_text.py) - hier wird aber direkt der Ländercode statt eines
    # Symbols gezeigt, da diese Werte nicht durch ascii_text.to_ascii()
    # laufen (Card.add_label() deckt nur Text ab, der bei Kachel-Aufbau
    # gesetzt wird, nicht bei jedem Refresh direkt gesetzten Text).
    "USD": "$", "EUR": "EUR", "GBP": "GBP", "GBp": "GBP", "CHF": "CHF",
    "JPY": "JPY", "CAD": "C$", "AUD": "A$", "HKD": "HK$",
}


def fetch_stocks(widget_cfg):
    """widget_cfg braucht "symbols" (Yahoo-Finance-Ticker, z.B.
    ["AAPL","SAP.DE"])."""
    symbols = widget_cfg.get("symbols") or []
    if not symbols:
        return {"ok": False, "msg": "Keine Symbole konfiguriert", "prices": []}

    prices = []
    for sym in symbols:
        url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?range=5d&interval=1d" % sym
        try:
            r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0 (compatible; Tab5Dash/1.0)"})
            data = r.json()
            try:
                r.close()
            except Exception:
                pass
            result_list = ((data.get("chart") or {}).get("result")) or [None]
            result = result_list[0]
            if not result:
                prices.append({"ticker": sym.upper(), "price": None, "change24h": None, "currency": ""})
                continue
            meta = result.get("meta", {}) or {}
            price = meta.get("regularMarketPrice")
            prev_close = meta.get("previousClose") or meta.get("chartPreviousClose")
            change_pct = ((price - prev_close) / prev_close * 100) if (price is not None and prev_close) else None
            currency_code = meta.get("currency") or ""
            prices.append({
                "ticker": (meta.get("symbol") or sym).upper(),
                "price": price,
                "change24h": change_pct,
                "currency": CURRENCY_SYMBOLS.get(currency_code, currency_code),
            })
        except Exception as e:
            prices.append({"ticker": sym.upper(), "price": None, "change24h": None, "currency": "", "msg": str(e)})
    return {"ok": True, "prices": prices}


# ---------------------------------------------------------------------
# Zitat des Tages (ZenQuotes, kein API-Key nötig)
# ---------------------------------------------------------------------
def fetch_quote(widget_cfg):
    try:
        data = _get_json("https://zenquotes.io/api/today")
        entry = data[0] if isinstance(data, list) and data else {}
        text = entry.get("q")
        author = entry.get("a")
        if not text:
            return {"ok": False, "msg": "Kein Zitat erhalten"}
        return {"ok": True, "text": to_ascii(text), "author": to_ascii(author or "")}
    except Exception as e:
        return {"ok": False, "msg": "Zitat-Fehler: %s" % e}


# ---------------------------------------------------------------------
# Apocalypse EWS (öffentlicher JSON-Snapshot, kein API-Key nötig)
# ---------------------------------------------------------------------
EWS_DASHBOARD_URL = "https://pub-49bb6a6f314c47be9b481c25e5f6ca9e.r2.dev/dashboard.json"


def fetch_ews(widget_cfg):
    try:
        data = _get_json(EWS_DASHBOARD_URL, timeout=15)
        cur = data.get("current", {}) or {}
        return {
            "ok": True,
            "emergency_level": cur.get("emergencyLevel"),
            "alert_level": cur.get("alertLevel"),
            "concurrent_count": cur.get("concurrentCount"),
            "baseline_mean": cur.get("baselineMean"),
            "z_score": cur.get("zScore"),
        }
    except Exception as e:
        return {"ok": False, "msg": "EWS nicht erreichbar: %s" % e}


# ---------------------------------------------------------------------
# DEFCON (nutzereigener JSON-Endpunkt, z.B. ai-defcon.com - optionaler
# API-Key als Header)
# ---------------------------------------------------------------------
def _defcon_severity(value):
    """DEFCON-Prinzip: kleinere Zahl = kritischer."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "normal"
    if v <= 2:
        return "critical"
    if v <= 3.5:
        return "warning"
    return "normal"


def fetch_defcon(widget_cfg):
    url = (widget_cfg.get("url") or "").strip()
    api_key = (widget_cfg.get("api_key") or "").strip()
    if not url:
        return {"ok": False, "msg": "Keine Quell-URL konfiguriert", "regions": []}
    try:
        headers = {"X-API-Key": api_key} if api_key else {}
        data = _get_json(url, headers=headers)
        regions = []
        for entry in data.get("regions", []) or []:
            name = entry.get("name")
            value = entry.get("value")
            if not name or value is None:
                continue
            regions.append({"name": to_ascii(name), "value": value, "severity": _defcon_severity(value)})
        return {"ok": True, "regions": regions}
    except Exception as e:
        return {"ok": False, "msg": "DEFCON-Fehler: %s" % e, "regions": []}


# ---------------------------------------------------------------------
# Elbe-Pegel (PEGELONLINE/WSV REST-API, kein API-Key nötig, Lizenz
# DL-DE->Zero-2.0). Anders als bei den übrigen Quellen wird hier NICHT
# mit einer fest hinterlegten Stations-UUID gearbeitet (die pro Pegel
# unterschiedlich und schwer im Voraus zu verifizieren ist), sondern die
# Stationsliste der Elbe nach "station_name" durchsucht (Groß-/Klein-
# schreibung egal, Teilstring reicht, z.B. "ST. PAULI") - etwas mehr
# Datenverkehr pro Abruf, dafür robust ohne eine möglicherweise falsche
# UUID hart zu codieren.
# ---------------------------------------------------------------------
def fetch_elbe_pegel(widget_cfg):
    station_name = (widget_cfg.get("station_name") or "ST. PAULI").strip().upper()
    url = ("https://www.pegelonline.wsv.de/webservices/rest-api/v2/stations.json"
           "?waters=ELBE&includeTimeseries=true&includeCurrentMeasurement=true")
    try:
        stations = _get_json(url, timeout=15)
        match = None
        for st in stations if isinstance(stations, list) else []:
            name = (st.get("longname") or st.get("shortname") or "").upper()
            if station_name in name:
                match = st
                break
        if match is None:
            return {"ok": False, "msg": "Pegel '%s' nicht gefunden" % station_name}

        water_series = None
        for ts in match.get("timeseries", []) or []:
            if ts.get("shortname") == "W":
                water_series = ts
                break
        current = (water_series or {}).get("currentMeasurement") or {}
        if "value" not in current:
            return {"ok": False, "msg": "Kein aktueller Messwert verfügbar"}

        return {
            "ok": True,
            "station_name": to_ascii(match.get("longname") or match.get("shortname") or station_name),
            "value_cm": current.get("value"),
            "unit": (water_series or {}).get("unit", "cm"),
            "trend": current.get("trend"),
            "timestamp": current.get("timestamp"),
        }
    except Exception as e:
        return {"ok": False, "msg": "Pegel-Fehler: %s" % e}


# ---------------------------------------------------------------------
# Kalender (private iCal-URL, read-only, kein OAuth/API-Key). MicroPython
# hat keine icalendar-Bibliothek - eigener, schlanker ICS-Zeilen-Parser.
# RRULE-Wiederholungen werden NICHT expandiert (wie im Core2-Original).
# ---------------------------------------------------------------------
def _unfold_ics(text):
    lines = text.replace("\r\n", "\n").split("\n")
    out = []
    for line in lines:
        if line and (line[0] == " " or line[0] == "\t") and out:
            out[-1] += line[1:]
        else:
            out.append(line)
    return out


def _ics_unescape(s):
    return (s.replace("\\n", " ").replace("\\N", " ")
             .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\"))


def _ics_split_line(line):
    if ":" not in line:
        return None, "", None
    left, value = line.split(":", 1)
    parts = left.split(";")
    return parts[0], ";".join(parts[1:]), value


def _parse_ics_dt(value, params):
    import time as _time
    value = value.strip()
    try:
        is_date_only = "VALUE=DATE" in params or (len(value) == 8 and value.isdigit())
        if is_date_only:
            y, mo, dd = int(value[0:4]), int(value[4:6]), int(value[6:8])
            return _time.mktime((y, mo, dd, 0, 0, 0, 0, 0)), True
        is_utc = value.endswith("Z")
        v = value[:-1] if is_utc else value
        y, mo, dd = int(v[0:4]), int(v[4:6]), int(v[6:8])
        hh, mi, ss = int(v[9:11]), int(v[11:13]), int(v[13:15])
        return _time.mktime((y, mo, dd, hh, mi, ss, 0, 0)), False
    except Exception:
        return None


def fetch_calendar(widget_cfg):
    """widget_cfg braucht "ical_url" (private iCal-Adresse, z.B. der
    "geheime" Google-Kalender-Link), optional "max_events" (Default 5),
    "days_ahead" (Default 14)."""
    import time as _time
    url = (widget_cfg.get("ical_url") or "").strip()
    if not url:
        return {"ok": False, "msg": "Keine iCal-URL konfiguriert", "events": []}

    max_events = int(widget_cfg.get("max_events", 5) or 5)
    days_ahead = int(widget_cfg.get("days_ahead", 14) or 14)

    r = None
    try:
        r = requests.get(url, timeout=15)
        text = _read_text_limited(r, MAX_ICS_BYTES)
        lines = _unfold_ics(text)

        now = _time.time()
        window_start = now - 20 * 3600
        horizon = now + days_ahead * 86400

        events = []
        in_event = False
        cur = {}
        for line in lines:
            if line.startswith("BEGIN:VEVENT"):
                in_event = True
                cur = {}
                continue
            if line.startswith("END:VEVENT"):
                in_event = False
                dt = cur.get("dtstart")
                if dt is not None:
                    start, all_day = dt
                    if window_start <= start <= horizon:
                        events.append({"title": cur.get("summary", "Ohne Titel"),
                                       "start": start, "all_day": all_day})
                continue
            if not in_event:
                continue
            key, params, value = _ics_split_line(line)
            if key == "SUMMARY":
                cur["summary"] = to_ascii(_ics_unescape(value))
            elif key == "DTSTART":
                parsed = _parse_ics_dt(value, params)
                if parsed is not None:
                    cur["dtstart"] = parsed

        events.sort(key=lambda e: e["start"])
        return {"ok": True, "events": events[:max_events]}
    except Exception as e:
        return {"ok": False, "msg": "Kalender-Fehler: %s" % e, "events": []}
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:
                pass


# ---------------------------------------------------------------------
# Externes Raumklima (z.B. Core2-MiniDash mit eigenem BME688) - fragt
# dessen Web-API ab. Feldnamen bestätigt aus dem tatsächlichen Quellcode
# des Referenzprojekts (webserver.py::updateStatus() JS - GET /api/status
# liefert {"bme680": {"ok", "temperature", "humidity", "pressure", "gas"},
# "iaq": {"ok", "score", "confidence", "mode"}, ...}, siehe live_state.py
# für die Grundstruktur).
# ---------------------------------------------------------------------
def fetch_climate_ext(widget_cfg):
    """widget_cfg braucht "base_url" (z.B. "http://192.168.1.30")."""
    # Adresse tolerant annehmen: "192.168.0.150", "http://192.168.0.150/" und
    # versehentlich mitkopierte Pfade ("/api/status") funktionieren alle
    base_url = _normalize_wled_base_url(widget_cfg.get("base_url"))
    if base_url.endswith("/api/status"):
        base_url = base_url[:-len("/api/status")]
    if not base_url:
        return {"ok": False, "msg": "Keine IP-Adresse konfiguriert"}
    try:
        data = _get_json(base_url + "/api/status", timeout=8)
        bme = data.get("bme680") or {}
        iaq = data.get("iaq") or {}
        ok = bool(bme.get("ok", False))
        temp_c = bme.get("temperature")
        humidity = bme.get("humidity")
        pressure_hpa = bme.get("pressure")
        iaq_score = iaq.get("score")
        msg = bme.get("msg") or iaq.get("msg")
        # Drucksensor (4-20 mA, in Vorbereitung): Block "ain" {ok, bar, ma}
        # in /api/status des Messgeraets - fuer das Gauge-Widget
        ain = data.get("ain") or {}
        pressure_bar = ain.get("bar") if ain.get("ok", True) else None
        if not ok and temp_c is None:
            msg = msg or "Sensor am externen Gerät nicht verfügbar"
        # Zusatzfelder für /api/data (Core2-SensorHub-Format, siehe api_data.py)
        return {"ok": ok, "msg": msg, "temp_c": temp_c, "humidity": humidity,
                "pressure_hpa": pressure_hpa, "iaq_score": iaq_score,
                "gas_ohm": bme.get("gas"), "gas_seq": bme.get("gas_seq"),
                "iaq_ok": iaq.get("ok", True), "iaq_confidence": iaq.get("confidence"),
                "iaq_mode": iaq.get("mode"), "device_name": data.get("device_name"),
                "mem_free": data.get("mem_free"), "sensor_error": data.get("sensor_error"),
                "pressure_bar": pressure_bar}
    except Exception as e:
        return {"ok": False, "msg": "Externes Raumklima nicht erreichbar: %s" % e}


# ---------------------------------------------------------------------
# WLED-Lichtsteuerung (Nutzerwunsch: ein Dashboard-Widget mit Farbrad +
# Helligkeit, das ALLE konfigurierten WLED-ESP32 synchron steuert, siehe
# widget_catalog.py::_build_wled_light()) - WLED beantwortet unter
# "<base_url>/json/state" seinen eigenen Zustand (GET) bzw. nimmt dort
# per POST Befehle an ({"on":bool, "bri":0-255, "seg":[{"col":[[r,g,b]]}]},
# siehe https://kno.wled.ge/interfaces/json-api/). "devices" ist die Liste
# aus config.py DEFAULTS["wled_lights"]["devices"] (main.py liest sie
# einmal beim Boot ein, siehe dortigen Kommentar).
# ---------------------------------------------------------------------
def _normalize_wled_base_url(raw):
    """AUDIT-FIX: NIRGENDS im Projekt wird ein fehlendes URL-Schema
    ergänzt (geprüft per grep über alle base_url-Stellen) - wer im
    /system-Feld "WLED n - Adresse" nur die reine IP eintippt (z.B.
    "192.168.1.40" statt "http://192.168.1.40", wie es das Hinweis-Feld
    über der Tabelle zwar empfiehlt, aber kein Platzhalter direkt am
    Feld erzwingt), bekommt von requests.get()/.post() sofort einen
    Fehler ("invalid URL"/fehlendes Schema) - synchron und dauerhaft,
    unabhängig von WLAN-Zustand oder Backoff-Timing. Das passt exakt zum
    gemeldeten Symptom ("IP-Adresse stimmt, trotzdem nie erreichbar").
    Deshalb hier zusätzlich defensiv normalisieren, statt sich nur auf
    die Nutzereingabe zu verlassen."""
    base_url = (raw or "").strip().rstrip("/")
    if base_url and "://" not in base_url:
        base_url = "http://" + base_url
    return base_url


def fetch_wled_state(devices):
    """Liest den Zustand des ERSTEN aktivierten Geräts als Referenz für
    die Widget-Anzeige (Farbrad-Position/Helligkeitsregler/Schalter) -
    bei "alle synchron" reicht ein Gerät als Quelle, alle bekommen ja
    ohnehin denselben Befehl. Geräte ohne "base_url"/"enabled" werden
    übersprungen; ist keins übrig, gilt die Quelle als nicht konfiguriert
    (dieselbe Prüfung wie bei den externen Klimasensoren)."""
    for dev in devices or []:
        base_url = _normalize_wled_base_url(dev.get("base_url"))
        if not (dev.get("enabled") and base_url):
            continue
        try:
            data = _get_json(base_url + "/json/state", timeout=6)
            seg = (data.get("seg") or [{}])[0]
            col = (seg.get("col") or [[255, 255, 255]])[0]
            return {"ok": True, "on": bool(data.get("on")), "bri": data.get("bri", 128),
                    "r": col[0], "g": col[1], "b": col[2]}
        except Exception as e:
            return {"ok": False, "msg": "WLED nicht erreichbar: %s" % e}
    return {"ok": False, "msg": "Kein WLED-Gerät konfiguriert/aktiviert"}


def set_wled_state(devices, on=None, bri=None, rgb=None):
    """Schickt denselben Befehl an ALLE aktivierten Geräte (Nutzerwunsch:
    "alle synchron") - best effort: ein einzelnes nicht erreichbares
    Gerät wird übersprungen, damit es die übrigen nicht blockiert. Läuft
    im Hintergrund-Thread (siehe widget_catalog.py::_wled_send_desired()),
    macht selbst KEINEN LVGL-Zugriff."""
    payload = {}
    if on is not None:
        payload["on"] = bool(on)
    if bri is not None:
        payload["bri"] = max(0, min(255, int(bri)))
    if rgb is not None:
        r, g, b = rgb
        payload["seg"] = [{"col": [[int(r), int(g), int(b)]]}]
    if not payload:
        return {"ok": False, "msg": "Kein Befehl"}
    total = 0
    ok_count = 0
    last_err = None
    for dev in devices or []:
        base_url = _normalize_wled_base_url(dev.get("base_url"))
        if not (dev.get("enabled") and base_url):
            continue
        total += 1
        try:
            r = requests.post(base_url + "/json/state", json=payload, timeout=6)
            try:
                r.close()
            except Exception:
                pass
            ok_count += 1
        except Exception as e:
            last_err = e
    if total == 0:
        return {"ok": False, "msg": "Kein WLED-Gerät konfiguriert/aktiviert"}
    if ok_count == 0:
        return {"ok": False, "msg": "Kein WLED-Gerät erreichbar: %s" % last_err}
    if ok_count < total:
        return {"ok": True, "msg": "%d/%d Geräte erreicht" % (ok_count, total)}
    return {"ok": True}


def fetch_server_status(widget_cfg):
    base_url = (widget_cfg.get("base_url") or "").strip()
    if not base_url:
        return {"ok": False, "msg": "Keine IP-Adresse konfiguriert"}
    url = base_url.rstrip("/") + "/api/server-status"
    try:
        data = _get_json(url, timeout=8)
        if not isinstance(data, dict):
            return {"ok": False, "msg": "Unerwartetes Antwortformat"}
        data.setdefault("ok", True)
        return data
    except Exception as e:
        return {"ok": False, "msg": "Server-Status nicht erreichbar: %s" % e}


# ---------------------------------------------------------------------
# PC-Systemstatus (CPU/GPU) - fragt denselben "/sse"-Endpunkt ab wie der
# echte Waveshare-ESP32-S3-Knob, siehe
# github.com/oxinon/knob-esp32s3-aida-sse-server-linux (PROTOCOL.md).
# WICHTIG: Trotz "text/event-stream"-Header ist das laut Projekt-Doku KEIN
# echtes SSE-Streaming - der Server antwortet einmalig pro Anfrage mit
# einer einzelnen "data: ..."-Zeile, genau wie eine normale HTTP-Antwort.
# Format: "data: Page0|{|}Simple1|CPU usage 17^{|}Simple2|CPU freq 1600^{|}..."
# - Positionen sind FEST (nicht per ID), in exakt dieser Reihenfolge:
# 1=CPU usage, 2=CPU freq, 3=CPU temp, 4=CPU fan, 5=GPU usage, 6=GPU freq,
# 7=GPU temp, 8=GPU fan. Ein Slot kann leer sein (z.B. keine GPU-Auslastung
# gemeldet) oder einen nicht-numerischen Platzhalter enthalten (z.B.
# "GPU temp TRIAL" bei einer AIDA64-Testversion auf dem PC) - beides wird
# hier als "kein Wert" (None) behandelt statt eines Absturzes.
# ---------------------------------------------------------------------
_PC_STATUS_SLOTS = ["cpu_usage", "cpu_freq", "cpu_temp", "cpu_fan",
                    "gpu_usage", "gpu_freq", "gpu_temp", "gpu_fan"]


def fetch_pc_status(widget_cfg):
    """widget_cfg braucht "base_url" (z.B. "http://192.168.1.50:80").

    Nutzt einen EIGENEN, rohen Socket statt urequests: der Server sendet
    laut PROTOCOL.md des Projekts bewusst nur "\\n" statt korrektem
    "\\r\\n" als Zeilenumbruch (damit die echte Knob-Firmware klarkommt,
    die strikt nach "\\n\\n" scannt) - Browser/curl sind damit tolerant,
    urequests dagegen nicht: dessen Status-Zeilen-Parsing (`proto, status,
    msg = line.split(None, 2)`) bricht mit "need more than 1 values to
    unpack", noch bevor unser eigener Code überhaupt drankommt (bestätigt
    per vollständigem Traceback). Ein roher Socket macht keine Annahmen
    über Zeilenumbrüche - wir lesen einfach alle Bytes und trennen den
    Body selbst ab, tolerant gegenüber "\\n\\n" UND "\\r\\n\\r\\n"."""
    base_url = (widget_cfg.get("base_url") or "").strip()
    if not base_url:
        return {"ok": False, "msg": "Keine IP-Adresse konfiguriert"}

    host_port = base_url.split("://", 1)[-1].split("/", 1)[0]
    if ":" in host_port:
        host, port_str = host_port.split(":", 1)
        port = int(port_str)
    else:
        host, port = host_port, 80

    sock = None
    try:
        import socket
        addr = socket.getaddrinfo(host, port)[0][-1]
        sock = socket.socket()
        sock.settimeout(5)
        sock.connect(addr)
        # Unsere EIGENE Anfrage darf ganz normales HTTP/1.1 mit "\r\n"
        # sein - das Problem betrifft nur die ANTWORT des Servers.
        request = "GET /sse HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n" % host
        sock.send(request.encode())

        chunks = []
        while True:
            chunk = sock.recv(512)
            if not chunk:
                break
            chunks.append(chunk)
        raw = b"".join(chunks).decode("utf-8", "ignore")
    except Exception as e:
        print("widget_sources.fetch_pc_status: Socket-Anfrage fehlgeschlagen:")
        sys.print_exception(e)
        return {"ok": False, "msg": "PC-Status nicht erreichbar: %s" % e}
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    # Body nach der Leerzeile abtrennen - tolerant gegenüber "\n\n" (dieser
    # Server) UND "\r\n\r\n" (falls doch mal Standard-konform), siehe
    # Docstring oben.
    text = raw
    for sep in ("\r\n\r\n", "\n\n"):
        if sep in raw:
            text = raw.split(sep, 1)[1]
            break

    if "data:" in text:
        text = text.split("data:", 1)[1]

    values = {}
    try:
        for seg in text.split("{|}"):
            seg = seg.strip()
            if "|" not in seg or not seg.startswith("Simple"):
                continue
            slot, content = seg.split("|", 1)
            try:
                idx = int(slot[len("Simple"):]) - 1
            except ValueError:
                continue
            if not (0 <= idx < len(_PC_STATUS_SLOTS)):
                continue
            content = content.rstrip("^").strip()
            if not content:
                continue  # leerer Slot, siehe Docstring oben
            parts = content.rsplit(" ", 1)
            if len(parts) != 2:
                continue
            try:
                values[_PC_STATUS_SLOTS[idx]] = float(parts[1])
            except ValueError:
                values[_PC_STATUS_SLOTS[idx]] = None  # z.B. "GPU temp TRIAL"
    except Exception as e:
        # Einmaliger Rohtext-Ausdruck ins Log statt eines kryptischen
        # Fehlers im Widget selbst - falls das tatsächliche Antwortformat
        # von der PROTOCOL.md-Doku abweicht (z.B. andere .rslcd-Konfiguration,
        # anderer GPU-Codepfad), sehen wir hier sofort, woran es liegt.
        print("widget_sources.fetch_pc_status: Parsing fehlgeschlagen (%s), Rohtext: %r" % (e, raw))
        return {"ok": False, "msg": "Antwortformat nicht erkannt: %s" % e}

    if not values:
        print("widget_sources.fetch_pc_status: keine Werte gefunden, Rohtext: %r" % raw)
        return {"ok": False, "msg": "Antwort konnte nicht gelesen werden"}
    values["ok"] = True
    return values
