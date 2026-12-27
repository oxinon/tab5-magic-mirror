"""
h,x-Diagramm (Mollier) für die Kachel "h,x-Diagramm" (Typ hub_hx) - ohne
LVGL, damit testbar.

Gerechnet wird die Kühlermessung im CM4 SensorHub (hx.py dort, Block "hx" in
/api/data): Punkte 1 (vor Kühler) und 2 (nach Kühler), Kühler-Taupunkt K,
Temperatur des Kühlmediums, Kennzahlen und die Bewertung als Codes. Hier
entstehen nur noch die Pixel-Koordinaten des Diagramms (Sättigungslinie,
Linien gleicher relativer Feuchte, Isothermen) und die deutschen Texte.

Achsen wie im dc-monitor: waagerecht x in g/kg, senkrecht
y = 1,006 t + 0,00186 t x (Isothermen leicht ansteigend, bei x = 0 ist y = t).
"""

import math

P_STD = 1013.25
DEFAULT_RANGE = {"x_min": 0.0, "x_max": 20.0, "t_min": -10.0, "t_max": 48.0}
PHI_LINES = (20, 40, 60, 80)


def ps(t):
    t = max(-80.0, min(100.0, t))
    if t >= 0:
        return 6.112 * math.exp(17.62 * t / (243.12 + t))
    return 6.112 * math.exp(22.46 * t / (272.62 + t))


def x_of(t, phi, p=P_STD):
    pv = phi * ps(t)
    return 622.0 * pv / (p - pv)


def y_of(t, x):
    return 1.006 * t + 0.00186 * t * x


class Scale:
    """Pixel-Umrechnung für eine Zeichenfläche w x h (0/0 oben links)."""

    def __init__(self, rng, w, h):
        r = dict(DEFAULT_RANGE)
        r.update(rng or {})
        if r["x_max"] <= r["x_min"]:
            r["x_max"] = r["x_min"] + 20.0
        if r["t_max"] <= r["t_min"]:
            r["t_max"] = r["t_min"] + 58.0
        self.r, self.w, self.h = r, w, h

    def px(self, x):
        r = self.r
        return (x - r["x_min"]) * (self.w - 1) / (r["x_max"] - r["x_min"])

    def py(self, y):
        r = self.r
        return (self.h - 1) - (y - r["t_min"]) * (self.h - 1) / (r["t_max"] - r["t_min"])

    def pt(self, x, t):
        return (self.px(x), self.py(y_of(t, x)))

    def inside(self, x, t):
        r = self.r
        y = y_of(t, x)
        return r["x_min"] - 1e-6 <= x <= r["x_max"] + 1e-6 and r["t_min"] - 1e-6 <= y <= r["t_max"] + 1e-6


def _clip(pts, w, h):
    return [(max(0, min(w - 1, int(round(x)))), max(0, min(h - 1, int(round(y))))) for x, y in pts]


def grid(rng, w, h, p=None):
    """Hintergrund: Sättigungslinie, phi-Linien, Isothermen, Achsen-Teilung."""
    p = p if p and 500 < p < 1200 else P_STD
    S = Scale(rng, w, h)
    r = S.r
    xmax = r["x_max"]
    out = {"sat": [], "phi": [], "iso": [], "x_ticks": [], "y_ticks": [], "range": r}

    def curve(phi):
        a = []
        t = r["t_min"]
        step = (r["t_max"] - r["t_min"]) / 60.0
        while t <= r["t_max"] + 1:
            x = x_of(t, phi, p)
            if x > xmax:
                # Schnitt mit dem rechten Rand
                lo, hi = t - step, t
                for _ in range(20):
                    m = (lo + hi) / 2
                    if x_of(m, phi, p) > xmax:
                        hi = m
                    else:
                        lo = m
                if S.inside(xmax, lo):
                    a.append(S.pt(xmax, lo))
                break
            if S.inside(x, t):
                a.append(S.pt(x, t))
            t += step
        return _clip(a, w, h)

    out["sat"] = curve(1.0)
    for pc in PHI_LINES:
        c = curve(pc / 100.0)
        if len(c) >= 2:
            out["phi"].append((pc, c))
    # Isothermen alle 5 K (bzw. 10 K bei kleiner Fläche)
    step = 5 if h >= 220 else 10
    t = int(math.ceil(r["t_min"] / step)) * step
    while t <= r["t_max"] - 2:
        xe = min(xmax, x_of(t, 1.0, p))
        if xe > r["x_min"]:
            a = [S.pt(r["x_min"], t), S.pt(xe, t)]
            if 0 <= a[0][1] <= h - 1:
                out["iso"].append((t, _clip(a, w, h)))
                out["y_ticks"].append((int(a[0][1]), "%d" % t))
        t += step
    xs = 2 if w >= 360 else 4 if w >= 180 else 10
    x = int(math.ceil(r["x_min"] / xs)) * xs
    while x <= xmax + 1e-6:
        out["x_ticks"].append((int(S.px(x)), "%d" % x))
        x += xs
    return out


def diagram(hx, w, h):
    """Prozess 1 -> 2, Verlängerung bis K, Kühlmedium, Taupunkt der Ansaugluft
    als Pixel-Linien und -Punkte (leer ohne gültige Messung)."""
    S = Scale((hx or {}).get("range"), w, h)
    d = {"process": [], "ext": [], "ref": [], "ref_label": None, "dew": [], "points": []}
    if not hx or not hx.get("ok"):
        return d
    pts = hx.get("points") or {}
    v = hx.get("values") or {}
    p = hx.get("p_hpa") or P_STD
    P1, P2, K = pts.get("1"), pts.get("2"), pts.get("K")
    a, b = S.pt(*P1), S.pt(*P2)
    d["process"] = _clip([a, b], w, h)
    d["points"].append(("1",) + d["process"][0])
    d["points"].append(("2",) + d["process"][1])
    if K:
        k = S.pt(*K)
        d["ext"] = _clip([b, k], w, h)
        d["points"].append(("K",) + d["ext"][1])
    rt = v.get("ref_t")
    if rt is not None and S.r["t_min"] < rt < S.r["t_max"]:
        xe = min(S.r["x_max"], x_of(rt, 1.0, p))
        d["ref"] = _clip([S.pt(S.r["x_min"], rt), S.pt(xe, rt)], w, h)
        d["ref_label"] = d["ref"][0]
    td = v.get("td1")
    if td is not None and S.inside(P1[0], td):
        d["dew"] = _clip([a, S.pt(P1[0], td)], w, h)
    return d


# ---------------------------------------------------------------- Texte
def f(v, n=1, unit=""):
    return "--" if v is None else ("%." + str(n) + "f%s") % (v, unit)


def medium_name(hx, short=False):
    m = (hx or {}).get("medium")
    if m == "refrigerant":
        if short:
            return "t0"
        return "Kaeltemittel t0" + (" (%s)" % hx["refrigerant"] if hx.get("refrigerant") else "")
    if m == "water":
        return "Wasser-VL" if short else "Wasser-Vorlauf"
    return "Kuehlmedium"


MSG_DE = {
    "missing": "Messwerte fehlen (Temperatur/Feuchte vor oder nach Kuehler)",
    "sensor_offline": "Luftsensor vor/nach Kuehler ohne Messwert",
    "same_slot": "Vor und nach Kuehler ist derselbe Sensor eingestellt",
    "disabled": "h,x-Auswertung am Hub ausgeschaltet",
    "no_coolant": "Keine Temperatur des Kuehlmediums - K und Bypassfaktor trotzdem berechnet",
    "error": "Rechenfehler im Hub",
}


def message(hx):
    """Status-Text (deutsch) - leer, wenn alles in Ordnung ist."""
    if not hx:
        return "Hub liefert kein h,x (SensorHub aktualisieren)"
    if hx.get("_offline"):
        return hx.get("msg") or "SensorHub offline"
    code = hx.get("msg_code") or ""
    if code in MSG_DE:
        txt = MSG_DE[code]
        if code == "sensor_offline":
            names = [n for n in (hx.get("label_in"), hx.get("label_out")) if n]
            if names:
                txt += " (%s)" % " / ".join(names)
        return txt
    return hx.get("msg") or ("" if hx.get("ok") else "keine Daten")


def note_text(n, hx=None):
    """Bewertung code + args -> kurzer deutscher Text für die Kachel."""
    a = n.get("args") or {}
    c = n.get("code")
    med = medium_name(hx, short=True)
    g = lambda k, d=1: f(a.get(k), d)  # noqa: E731
    texts = {
        "no_cooling": "t2 nicht kleiner als t1 - kuehlt nicht oder Fuehler vertauscht",
        "x_rises": "Wassergehalt steigt um %s g/kg - Feuchtefuehler pruefen" % g("dx", 2),
        "no_k": "Entfeuchtung %s g/kg bei %s K unmoeglich - Feuchtefuehler pruefen" % (g("dx", 2), g("dt")),
        "dehum": "Kuehler entfeuchtet %s g/kg%s" % (g("dx", 2), (", ca. %s kg/h Kondensat" % g("cond"))
                                                    if a.get("cond") else ""),
        "dry": "Trockene Kuehlung - kein Kondensat",
        "ref_below_dew": "%s %s C unter Taupunkt Ansaugluft %s C - Kondensat" % (med, g("ref"), g("td1")),
        "ref_above_dew": "%s ueber Taupunkt Ansaugluft - Lamellen trocken" % med,
        "k_below_ref": "K %s C unter %s - Messwerte pruefen" % (g("k"), med),
        "small_approach": "Zuluft nur %s K ueber %s" % (g("dt"), med),
        "sh_low": "Ueberhitzung %s K gering - Fluessigkeitsschlag" % g("sh"),
        "sh_high": "Ueberhitzung %s K hoch - Verdampfer unterversorgt" % g("sh"),
        "supply_range": "Zuluft %s C ausserhalb %s-%s C" % (g("t"), f(a.get("lo"), 0), f(a.get("hi"), 0)),
        "supply_humid": "Zuluft %s %% / Taupunkt %s C ueber Grenze (%s %% / %s C)"
                        % (f(a.get("rh"), 0), g("td"), f(a.get("rh_max"), 0), f(a.get("dew_max"), 0)),
        "near_saturation": "Zuluft nahe Saettigung - Feuchtefuehler ungenau",
    }
    return texts.get(c, c or "")


def worst_note(hx):
    """Wichtigster Hinweis (bad vor warn vor ok) oder None."""
    notes = (hx or {}).get("notes") or []
    for lv in ("bad", "warn", "ok"):
        for n in notes:
            if n.get("level") == lv:
                return n
    return None


def hero(hx):
    """Großer Wert: Kälteleistung, sonst Enthalpiedifferenz."""
    v = (hx or {}).get("values") or {}
    if not hx or not hx.get("ok"):
        return "Q --"
    if v.get("q_total_kw") is not None:
        return "Q %s kW" % f(v["q_total_kw"])
    return "dh %s kJ/kg" % f(v.get("dh"))


def summary_lines(hx):
    """Kennzahlen als (Label, Wert)."""
    if not hx or not hx.get("ok"):
        return [("Status", message(hx) or "keine Daten")]
    v = hx.get("values") or {}
    lines = [
        ("1 " + (hx.get("label_in") or "vor Kuehler"), "%s C / %s %%" % (f(v.get("t1")), f(v.get("rh1"), 0))),
        ("2 " + (hx.get("label_out") or "nach Kuehler"), "%s C / %s %%" % (f(v.get("t2")), f(v.get("rh2"), 0))),
        ("x1 / x2", "%s / %s g/kg" % (f(v.get("x1"), 2), f(v.get("x2"), 2))),
        ("h1 / h2", "%s / %s kJ/kg" % (f(v.get("h1")), f(v.get("h2")))),
        ("Taupunkt 1 / 2", "%s / %s C" % (f(v.get("td1")), f(v.get("td2")))),
        ("dt / dx", "%s K / %s g/kg" % (f(v.get("dt")), f(v.get("dx"), 2))),
        ("Kuehler-Taupunkt K", f(v.get("k_t"), 1, " C")),
        ("Bypassfaktor", f(v.get("bypass"), 2)),
        (medium_name(hx), f(v.get("ref_t"), 1, " C")),
    ]
    if hx.get("medium") == "refrigerant" and v.get("superheat") is not None:
        lines.append(("Ueberhitzung", f(v.get("superheat"), 1, " K")))
    if v.get("q_total_kw") is not None:
        lines += [("Q sensibel / latent", "%s / %s kW" % (f(v.get("q_sens_kw")), f(v.get("q_lat_kw")))),
                  ("SHR", f(v.get("shr"), 2)),
                  ("Kondensat", f(v.get("condensate_kg_h"), 1, " kg/h")),
                  ("Luft-Volumenstrom", f(v.get("airflow_m3h"), 0, " m3/h"))]
    else:
        lines.append(("Luft-Volumenstrom", "nicht eingestellt"))
    if hx.get("p_hpa"):
        lines.append(("Luftdruck", f(hx["p_hpa"], 0, " hPa")))
    return lines


# ---------------------------------------------------------------- Farben
# Linienfarben wie im dc-monitor (static/dc.css: --s1, --s2, --s4, --critical),
# je eine Variante für dunkle und helle Themes.
LINE_COLORS = {
    "dark":  {"s1": "#3987e5", "s2": "#d95926", "s3": "#199e70", "s4": "#b07ad9", "critical": "#ef4444"},
    "light": {"s1": "#2a78d6", "s2": "#eb6834", "s3": "#1baf7a", "s4": "#8e5bc4", "critical": "#ef4444"},
}


def line_colors(bg_hex):
    """Farbsatz passend zum Hintergrund (dunkel/hell)."""
    try:
        c = int(str(bg_hex).lstrip("#"), 16)
        lum = 0.2126 * ((c >> 16) & 255) + 0.7152 * ((c >> 8) & 255) + 0.0722 * (c & 255)
    except Exception:
        lum = 0.0
    return LINE_COLORS["light" if lum > 128 else "dark"]


LEVEL_COLOR = {"ok": "up", "warn": "amber", "bad": "red"}
