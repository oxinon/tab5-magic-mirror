"""
Kältekreislauf im log-p-h-Diagramm (reine Rechnung, ohne LVGL - vom Gerät,
vom Web-UI und von den Tests genutzt).

Aus den Messwerten des CM4 SensorHubs (Hoch-/Niederdruck, Sauggas- und
Flüssigkeitstemperatur, Kaltwasser, Energiezähler) entsteht der einstufige
Kreisprozess:

    1  Verdichter-Eintritt   Niederdruck, Sauggastemperatur (überhitzt)
    2  Verdichter-Austritt   Hochdruck, aus der Isentrope und dem
                             isentropen Wirkungsgrad geschätzt (es gibt
                             keinen Heißgasfühler)
    3  Ventil-Eintritt       Hochdruck, Flüssigkeitstemperatur (unterkühlt)
    4  Verdampfer-Eintritt   Niederdruck, h4 = h3 (Drosselung)

Daraus: q0 = h1 - h4, w = h2 - h1, qc = h2 - h3, COP = q0 / w,
Carnot-COP, Gütegrad, Druckverhältnis, Flashgas-Anteil x4, geschätzte
Heißgastemperatur t2 und - mit Wasser-Volumenstrom - Q0/Qc in kW,
Massenstrom und mit dem Energiezähler die reale Leistungszahl.

Die Stoffwerte kommen aus kleinen Tabellen je Kältemittel
(static/kmt_<NAME>.json, erzeugt mit tools/gen_refrigerants.py aus
CoolProp). Einheiten: bar ABSOLUT, °C, kJ/kg, kJ/(kg K).
"""

import math

try:
    import ujson as json
except ImportError:
    import json

try:
    import os as _os
except ImportError:
    _os = None

# Verfügbare Kältemittel (je eine Datei static/kmt_<NAME>.json)
REFRIGERANTS = ("R410A", "R32", "R134a", "R407C", "R404A", "R507A", "R22", "R290", "R1270",
                "R600a", "R717", "R1234yf", "R1234zeE", "R454B", "R513A", "R448A", "R449A")
DEFAULT_REFRIGERANT = "R410A"
P_ATM = 1.01325            # bar - Manometer zeigen Überdruck
DEFAULT_ETA_IS = 0.70      # isentroper Wirkungsgrad des Verdichters (Schätzwert)
DEFAULT_ETA_MOTOR = 0.90   # Motor-/Antriebswirkungsgrad (EER-Schätzung ohne Wasser-Volumenstrom)
WATER_CP = 4.19            # kJ/(kg K)
WATER_RHO = 1000.0         # kg/m³

# Suchpfade der Tabellen: auf dem Gerät /flash/static, am PC ./static
TABLE_DIRS = ["/flash/static", "static"]

_cache = {}   # nur das zuletzt benutzte Kältemittel im RAM


def _norm(name):
    s = "".join(ch for ch in str(name or "").upper() if ch.isalpha() or ch.isdigit())
    return s


def resolve_name(name):
    """Freie Schreibweise ("r-410a", "R 1234ze(E)") -> Tabellenname oder None."""
    n = _norm(name)
    if not n:
        return None
    if not n.startswith("R"):
        n = "R" + n
    for r in REFRIGERANTS:
        if _norm(r) == n:
            return r
    return None


def load(name):
    """Tabelle eines Kältemittels laden (gecacht) oder None."""
    name = resolve_name(name)
    if name is None:
        return None
    if name in _cache:
        return _cache[name]
    for d in TABLE_DIRS:
        try:
            with open("%s/kmt_%s.json" % (d, name)) as f:
                data = json.load(f)
            break
        except OSError:
            continue
    else:
        return None
    _cache.clear()
    _cache[name] = Refrigerant(data)
    return _cache[name]


def _interp(x, xs, ys):
    """Lineare Interpolation (xs aufsteigend), außerhalb linear verlängert."""
    n = len(xs)
    if x <= xs[0]:
        i = 0
    elif x >= xs[-1]:
        i = n - 2
    else:
        lo, hi = 0, n - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if xs[mid] <= x:
                lo = mid
            else:
                hi = mid
        i = lo
    x0, x1 = xs[i], xs[i + 1]
    if x1 == x0:
        return ys[i]
    return ys[i] + (ys[i + 1] - ys[i]) * (x - x0) / (x1 - x0)


class Refrigerant:
    def __init__(self, data):
        self.name = data["name"]
        sat = data["sat"]
        self.T = [r[0] for r in sat]
        self.p_bub = [r[1] for r in sat]
        self.p_dew = [r[2] for r in sat]
        self.h_liq = [r[3] for r in sat]
        self.h_vap = [r[4] for r in sat]
        self.lnp_bub = [math.log(p) for p in self.p_bub]
        self.lnp_dew = [math.log(p) for p in self.p_dew]
        self.t_crit, self.p_crit, self.h_crit = data["crit"]
        self.dt = data["dt"]
        self.sh_lnp = [math.log(r[0]) for r in data["sh"]]
        self.sh_tdew = [r[1] for r in data["sh"]]
        self.sh_h = [r[2] for r in data["sh"]]
        self.sh_s = [r[3] for r in data["sh"]]
        self.glide = max(abs(a - b) for a, b in zip(self.p_bub, self.p_dew)) > 0.002 * max(self.p_dew)

    # --- Sättigung --------------------------------------------------------
    def t_dew(self, p):
        """Taupunkt-Temperatur (Verdampfung/Verflüssigung "Dampfseite") bei p."""
        return _interp(math.log(p), self.lnp_dew, self.T)

    def t_bub(self, p):
        """Siedepunkt-Temperatur (Flüssigkeitsseite) bei p."""
        return _interp(math.log(p), self.lnp_bub, self.T)

    def p_dew_at(self, t):
        return math.exp(_interp(t, self.T, self.lnp_dew))

    def p_bub_at(self, t):
        return math.exp(_interp(t, self.T, self.lnp_bub))

    def h_liquid(self, t):
        """Enthalpie der (unterkühlten) Flüssigkeit bei t - Druckeinfluss vernachlässigt."""
        return _interp(t, self.T, self.h_liq)

    def h_sat_liquid_p(self, p):
        return self.h_liquid(self.t_bub(p))

    def h_sat_vapor_p(self, p):
        return _interp(self.t_dew(p), self.T, self.h_vap)

    # --- Heißgas (Überhitzung über der Taulinie) --------------------------
    def _rows(self, p):
        lnp = math.log(p)
        xs = self.sh_lnp
        if lnp <= xs[0]:
            i = 0
        elif lnp >= xs[-1]:
            i = len(xs) - 2
        else:
            i = 0
            while xs[i + 1] < lnp:
                i += 1
        f = (lnp - xs[i]) / (xs[i + 1] - xs[i])
        return i, f

    def _row_value(self, table, i, f, dt):
        a = _interp(dt, self.dt, table[i])
        b = _interp(dt, self.dt, table[i + 1])
        return a + (b - a) * f

    def vapor(self, p, t):
        """(h, s) des überhitzten Dampfes bei p und t (t unter dem Taupunkt -> Taulinie)."""
        dt = max(0.0, t - self.t_dew(p))
        i, f = self._rows(p)
        return self._row_value(self.sh_h, i, f, dt), self._row_value(self.sh_s, i, f, dt)

    def vapor_at_s(self, p, s):
        """(h, t) auf der Isentrope s beim Druck p (Verdichtung)."""
        i, f = self._rows(p)
        s_row = [a + (b - a) * f for a, b in zip(self.sh_s[i], self.sh_s[i + 1])]
        h_row = [a + (b - a) * f for a, b in zip(self.sh_h[i], self.sh_h[i + 1])]
        dt = _interp(s, s_row, self.dt)
        h = _interp(dt, self.dt, h_row)
        return h, self.t_dew(p) + dt

    def t_vapor(self, p, h):
        """Temperatur des Heißgases bei p und h."""
        i, f = self._rows(p)
        h_row = [a + (b - a) * f for a, b in zip(self.sh_h[i], self.sh_h[i + 1])]
        return self.t_dew(p) + _interp(h, h_row, self.dt)

    # --- Diagramm ---------------------------------------------------------
    def dome(self, p_min=None):
        """Glockenkurve als Punktliste [(h, p), ...]: Siedelinie hinauf, über
        den kritischen Punkt, Taulinie hinab."""
        left = [(h, p) for h, p in zip(self.h_liq, self.p_bub) if p_min is None or p >= p_min]
        right = [(h, p) for h, p in zip(self.h_vap, self.p_dew) if p_min is None or p >= p_min]
        right.reverse()
        return left + [(self.h_crit, self.p_crit)] + right

    def isotherm_wet(self, t):
        """Isotherme im Nassdampfgebiet: [(h_liq, p_bub), (h_vap, p_dew)]."""
        return [(self.h_liquid(t), self.p_bub_at(t)), (_interp(t, self.T, self.h_vap), self.p_dew_at(t))]


def _num(v):
    try:
        if v is None:
            return None
        v = float(v)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _inp(cooling, key):
    i = ((cooling or {}).get("inputs") or {}).get(key) or {}
    return _num(i.get("value")) if i.get("ok", True) else None


def electric_power(energy, selection=None):
    """Summe der Wirkleistung (kW) der gewählten Energiezähler des Hubs.
    selection: Namen (Liste oder "A, B"), leer = alle Zähler."""
    if isinstance(selection, str):
        selection = [s.strip() for s in selection.split(",")]
    wanted = [s.lower() for s in (selection or []) if s]
    total = None
    for meter in ((energy or {}).get("meters") or []):
        if wanted and str(meter.get("name") or "").strip().lower() not in wanted:
            continue
        pw = _num(meter.get("power_w"))
        if pw is not None:
            total = (total or 0.0) + pw / 1000.0
    return total


def pressure_offset(ref, cooling, mode):
    """+1,013 bar (Manometer/Überdruck) oder 0 (absolut). "auto": die Variante,
    bei der die aus dem Druck berechnete Verdampfungstemperatur am besten zur
    vom Hub gemeldeten passt; ohne Hub-Wert Überdruck."""
    if mode == "abs":
        return 0.0
    if mode == "gauge":
        return P_ATM
    lp = _inp(cooling, "lp")
    hp = _inp(cooling, "hp")
    t0 = _num((cooling or {}).get("t_evap"))
    tc = _num((cooling or {}).get("t_cond"))
    best, best_err = P_ATM, None
    for off in (P_ATM, 0.0):
        err = 0.0
        n = 0
        if lp is not None and t0 is not None and lp + off > 0:
            err += abs(ref.t_dew(lp + off) - t0)
            n += 1
        if hp is not None and tc is not None and hp + off > 0:
            err += abs(ref.t_dew(hp + off) - tc)
            n += 1
        if n and (best_err is None or err < best_err):
            best, best_err = off, err
    return best


def cycle(cooling, settings=None, energy=None):
    """Kreisprozess aus dem Hub-Bereich "cooling" (cm4_hub.section("cooling")).

    settings: {"refrigerant": "" (= vom Hub), "pressure_mode": "auto"|"gauge"|"abs",
               "eta_is": 0.7, "water_flow_m3h": 0, "water_cp": 4.19}
    energy:   cm4_hub.section("energy") für die reale Leistungszahl (optional)
    -> dict mit "ok", "msg", "refrigerant", "points" [{n, p, h, t}], "values" {...}
    """
    settings = settings or {}
    cooling = cooling or {}
    name = settings.get("refrigerant") or cooling.get("refrigerant") or ""
    ref_name = resolve_name(name) or (None if name else DEFAULT_REFRIGERANT)
    out = {"ok": False, "msg": None, "refrigerant": ref_name or name, "points": [], "values": {},
           "missing": [], "assumed_refrigerant": not name}
    if ref_name is None:
        out["msg"] = "Kältemittel %s unbekannt" % name
        return out
    ref = load(ref_name)
    if ref is None:
        out["msg"] = "Tabelle für %s fehlt (static/kmt_%s.json)" % (ref_name, ref_name)
        return out

    off = pressure_offset(ref, cooling, settings.get("pressure_mode") or "auto")
    lp = _inp(cooling, "lp")
    hp = _inp(cooling, "hp")
    p0 = lp + off if lp is not None else None
    pc = hp + off if hp is not None else None
    # Fehlen Drücke, aber der Hub kennt T0/Tc: Druck aus der Temperatur
    t0_hub = _num(cooling.get("t_evap"))
    tc_hub = _num(cooling.get("t_cond"))
    if p0 is None and t0_hub is not None:
        p0 = ref.p_dew_at(t0_hub)
    if pc is None and tc_hub is not None:
        pc = ref.p_dew_at(tc_hub)
    if p0 is None:
        out["missing"].append("Niederdruck")
    if pc is None:
        out["missing"].append("Hochdruck")
    if out["missing"]:
        out["msg"] = "Es fehlt: " + ", ".join(out["missing"])
        return out
    if p0 <= 0.05 or pc <= p0:
        out["msg"] = "Drücke unplausibel (HD %.1f / ND %.1f bar abs.)" % (pc, p0)
        return out
    if pc >= ref.p_crit:
        out["msg"] = "Hochdruck über dem kritischen Druck (%.1f bar) - überkritisch nicht darstellbar" % ref.p_crit
        return out

    t0 = ref.t_dew(p0)                 # Verdampfung (Taupunkt)
    tc = ref.t_dew(pc)                 # Verflüssigung (Taupunkt)
    tc_bub = ref.t_bub(pc)             # Verflüssigungsende (Siedepunkt)
    t0_bub = ref.t_bub(p0)

    # Punkt 1: Sauggas
    t1 = _inp(cooling, "t_suction")
    if t1 is None:
        sh = _num(cooling.get("superheat"))
        if sh is None:
            out["missing"].append("Sauggastemperatur")
            sh = 0.0
        t1 = t0 + sh
    h1, s1 = ref.vapor(p0, t1)
    # Punkt 3: Flüssigkeit vor dem Ventil
    t3 = _inp(cooling, "t_liquid")
    if t3 is None:
        sc = _num(cooling.get("subcooling"))
        if sc is None:
            out["missing"].append("Flüssigkeitstemperatur")
            sc = 0.0
        t3 = tc_bub - sc
    t3 = min(t3, tc_bub)
    h3 = ref.h_liquid(t3)
    # Punkt 2: Verdichtung
    try:
        eta = float(settings.get("eta_is") or DEFAULT_ETA_IS)
    except (TypeError, ValueError):
        eta = DEFAULT_ETA_IS
    eta = max(0.3, min(1.0, eta))
    h2s, _t2s = ref.vapor_at_s(pc, s1)
    h2 = h1 + (h2s - h1) / eta
    t2 = ref.t_vapor(pc, h2)
    # Punkt 4: nach der Drosselung
    h4 = h3
    hl0, hv0 = ref.h_sat_liquid_p(p0), ref.h_sat_vapor_p(p0)
    x4 = (h4 - hl0) / (hv0 - hl0) if hv0 > hl0 else None
    t4 = t0_bub + (t0 - t0_bub) * max(0.0, min(1.0, x4 or 0.0))

    q0 = h1 - h4
    w = h2 - h1
    qc = h2 - h3
    t0k, tck = t0 + 273.15, tc + 273.15
    carnot = t0k / (tck - t0k) if tck > t0k else None
    cop = q0 / w if w > 0 else None
    v = {
        "p0": p0, "pc": pc, "p0_gauge": p0 - P_ATM, "pc_gauge": pc - P_ATM, "pressure_offset": off,
        "t0": t0, "tc": tc, "tc_bubble": tc_bub, "glide": abs(tc - tc_bub) if ref.glide else 0.0,
        "t1": t1, "t2": t2, "t3": t3, "t4": t4,
        "superheat": t1 - t0, "subcooling": tc_bub - t3,
        "h1": h1, "h2": h2, "h3": h3, "h4": h4, "h2s": h2s,
        "q0": q0, "w": w, "qc": qc,
        "cop": cop, "cop_heat": qc / w if w > 0 else None,
        "cop_carnot": carnot, "efficiency": (cop / carnot) if (cop and carnot) else None,
        "pressure_ratio": pc / p0, "x4": x4, "eta_is": eta,
    }

    # Mit Wasser-Volumenstrom: Leistungen in kW und Massenstrom
    try:
        flow = float(settings.get("water_flow_m3h") or 0)
    except (TypeError, ValueError):
        flow = 0.0
    try:
        cp_w = float(settings.get("water_cp") or WATER_CP)
    except (TypeError, ValueError):
        cp_w = WATER_CP
    dtw = _num(cooling.get("water_dt"))
    if dtw is None:
        tw1, tw2 = _inp(cooling, "t_water1"), _inp(cooling, "t_water2")
        if tw1 is not None and tw2 is not None:
            dtw = tw2 - tw1
    v["water_dt"] = dtw
    if flow > 0 and dtw is not None:
        q_water = flow * WATER_RHO / 3600.0 * cp_w * abs(dtw)       # kW
        water_type = (cooling.get("water_type") or "chilled").lower()
        if water_type in ("chilled", "cold", "evaporator", "kaltwasser", ""):
            Q0 = q_water
            m = Q0 / q0 if q0 > 0 else None
            Qc = m * qc if m else None
        else:                                        # Wasser am Verflüssiger
            Qc = q_water
            m = Qc / qc if qc > 0 else None
            Q0 = m * q0 if m else None
        v.update({"Q0_kw": Q0, "Qc_kw": Qc, "mass_flow_kg_s": m,
                  "P_comp_kw": m * w if m else None})
    # EER mit dem Energiezähler des Hubs (elektrische Leistung der Anlage)
    p_el = electric_power(energy, settings.get("energy_meters"))
    v["P_el_kw"] = p_el
    v["eer"] = v["eer_source"] = None
    if p_el and p_el > 0:
        if v.get("Q0_kw"):
            # gemessen: Kälteleistung aus dem Kaltwasser / elektrische Leistung
            v["eer"] = v["eer_real"] = v["Q0_kw"] / p_el
            v["eer_source"] = "gemessen"
        elif w > 0:
            # ohne Wasser-Volumenstrom: Massenstrom aus der elektrischen
            # Leistung (Wellenleistung = P_el x Motorwirkungsgrad = m x w)
            try:
                eta_m = float(settings.get("eta_motor") or DEFAULT_ETA_MOTOR)
            except (TypeError, ValueError):
                eta_m = DEFAULT_ETA_MOTOR
            eta_m = max(0.5, min(1.0, eta_m))
            m = p_el * eta_m / w
            v.update({"mass_flow_kg_s": m, "Q0_kw": m * q0, "Qc_kw": m * qc, "P_comp_kw": m * w,
                      "kw_source": "P_el", "eta_motor": eta_m})
            v["eer"] = v["Q0_kw"] / p_el
            v["eer_source"] = "geschätzt"

    out["points"] = [
        {"n": 1, "p": p0, "h": h1, "t": t1},
        {"n": 2, "p": pc, "h": h2, "t": t2},
        {"n": 3, "p": pc, "h": h3, "t": t3},
        {"n": 4, "p": p0, "h": h4, "t": t4},
    ]
    out["values"] = v
    out["ok"] = True
    if out["missing"]:
        out["msg"] = "Angenommen (fehlt): " + ", ".join(out["missing"])
    return out


def chart_range(ref, result):
    """Sinnvoller Diagrammausschnitt: (h_min, h_max, p_min, p_max)."""
    pts = result.get("points") or []
    if pts:
        p0 = min(pt["p"] for pt in pts)
        h_hi = max(pt["h"] for pt in pts)
    else:
        p0 = ref.p_dew_at(-10)
        h_hi = max(ref.h_vap)
    p_min = max(ref.p_dew[0], p0 / 2.2)
    p_max = ref.p_crit * 1.2          # ganze Glocke inkl. kritischem Punkt sichtbar
    h_lo = ref.h_liquid(ref.t_bub(p_min)) - 15
    h_hi = max(h_hi, max(h for h, p in zip(ref.h_vap, ref.p_dew) if p >= p_min)) + 25
    return h_lo, h_hi, p_min, p_max


def nice_pressures(p_min, p_max):
    """Beschriftete Drücke für die log-Achse (1, 2, 5, 10, 20, ... bar)."""
    out = []
    dec = 10 ** int(math.floor(math.log10(p_min)))
    while dec <= p_max:
        for m in (1, 2, 5):
            p = m * dec
            if p_min <= p <= p_max:
                out.append(p)
        dec *= 10
    return out


def nice_enthalpies(h_min, h_max, count=6):
    step = 50 if (h_max - h_min) / 50 <= count + 2 else 100
    h = int(math.ceil(h_min / step)) * step
    out = []
    while h <= h_max:
        out.append(h)
        h += step
    return out


def diagram(result, width, height, ref=None):
    """Alles fürs Zeichnen in Pixel-Koordinaten (0,0 = links oben):
    {"dome": [(x,y)...], "cycle": [(x,y)...5 Punkte, geschlossen],
     "points": [(n,x,y)], "x_ticks": [(x,label)], "y_ticks": [(y,label)],
     "isobars": [(y, text)]}"""
    if ref is None:
        ref = load(result.get("refrigerant")) if result.get("refrigerant") else None
    if ref is None:
        return None
    h_lo, h_hi, p_lo, p_hi = chart_range(ref, result)
    lp_lo, lp_hi = math.log(p_lo), math.log(p_hi)

    def xy(h, p):
        x = (h - h_lo) / (h_hi - h_lo) * (width - 1)
        y = (lp_hi - math.log(p)) / (lp_hi - lp_lo) * (height - 1)
        return int(round(x)), int(round(y))

    dome = [xy(h, p) for h, p in ref.dome(p_lo)]
    d = {"dome": dome, "range": (h_lo, h_hi, p_lo, p_hi),
         "x_ticks": [(xy(h, p_lo)[0], "%d" % h) for h in nice_enthalpies(h_lo, h_hi)],
         "y_ticks": [(xy(h_lo, p)[1], ("%g" % p)) for p in nice_pressures(p_lo, p_hi)],
         "cycle": [], "points": [], "isobars": []}
    pts = result.get("points") or []
    if pts:
        c = [xy(pt["h"], pt["p"]) for pt in pts]
        # 1 -> 2 -> 3 -> 4 -> 1, dazu der Knick auf der Taulinie im Verflüssiger
        d["cycle"] = c + [c[0]]
        d["points"] = [(pt["n"], x, y) for pt, (x, y) in zip(pts, c)]
        v = result.get("values") or {}
        d["isobars"] = [(c[1][1], "HD %.1f bar  Tc %.1f C" % (v.get("pc_gauge", 0), v.get("tc", 0))),
                        (c[0][1], "ND %.1f bar  T0 %.1f C" % (v.get("p0_gauge", 0), v.get("t0", 0)))]
    return d


def summary_lines(result):
    """Werte als Textzeilen (Label, Wert) für Kachel und Web-UI."""
    if not result.get("ok"):
        return [("Status", result.get("msg") or "keine Daten")]
    v = result["values"]

    def f(x, n=1, unit=""):
        return "--" if x is None else ("%." + str(n) + "f%s") % (x, unit)
    lines = [
        ("COP Kälte", f(v.get("cop"), 2)),
        ("COP Heizen", f(v.get("cop_heat"), 2)),
        ("q0 Kälte", f(v.get("q0"), 1, " kJ/kg")),
        ("w Verdichter", f(v.get("w"), 1, " kJ/kg")),
        ("qc Verflüssiger", f(v.get("qc"), 1, " kJ/kg")),
        ("Carnot / Gütegrad", "%s / %s" % (f(v.get("cop_carnot"), 2),
                                         f((v.get("efficiency") or 0) * 100 if v.get("efficiency") else None, 0, " %"))),
        ("T0 / Tc", "%s / %s °C" % (f(v.get("t0")), f(v.get("tc")))),
        ("Überh. / Unterk.", "%s / %s K" % (f(v.get("superheat")), f(v.get("subcooling")))),
        ("Druckverhältnis", f(v.get("pressure_ratio"), 2)),
        ("t2 Heißgas (ca.)", f(v.get("t2"), 0, " °C")),
        ("Flashgas x4", f((v.get("x4") or 0) * 100 if v.get("x4") is not None else None, 0, " %")),
    ]
    if v.get("Q0_kw") is not None:
        ca = " (ca.)" if v.get("kw_source") == "P_el" else ""
        lines += [("Q0 Kälteleistung" + ca, f(v.get("Q0_kw"), 1, " kW")),
                  ("Qc Verflüssiger" + ca, f(v.get("Qc_kw"), 1, " kW")),
                  ("Massenstrom" + ca, f((v.get("mass_flow_kg_s") or 0) * 3600 if v.get("mass_flow_kg_s") else None, 0, " kg/h"))]
    if v.get("P_el_kw") is not None:
        lines.append(("P elektrisch", f(v.get("P_el_kw"), 2, " kW")))
    if v.get("eer") is not None:
        lines.append(("EER " + v["eer_source"], f(v.get("eer"), 2)))
    return lines


def isotherms(ref, p_min, p_max, step=10):
    """Isothermen fürs Web-Diagramm: je Temperatur eine Linie [(h, p), ...]
    - in der Flüssigkeit senkrecht, im Nassdampf waagerecht (bei Gemischen
    leicht schräg), im Heißgas aus der Überhitzungs-Tabelle."""
    out = []
    t = int(math.ceil(ref.T[0] / step)) * step
    while t < ref.t_crit - 2:
        pb, pd = ref.p_bub_at(t), ref.p_dew_at(t)
        if pd < p_max and pb > p_min:
            hl, hv = ref.h_liquid(t), _interp(t, ref.T, ref.h_vap)
            line = [(hl, p_max), (hl, pb), (hv, pd)]
            for lnp in reversed(ref.sh_lnp):
                p = math.exp(lnp)
                if p >= pd * 0.999 or p < p_min:
                    continue
                if t <= ref.t_dew(p):
                    continue
                line.append((ref.vapor(p, t)[0], p))
            out.append({"t": t, "line": line})
        t += step
    return out


def api_payload(cooling, settings=None, energy=None):
    """Alles für /api/lgph und die Web-Seite /kaelte."""
    result = cycle(cooling, settings, energy)
    ref = load(result.get("refrigerant")) or load(DEFAULT_REFRIGERANT)
    out = {"ok": result["ok"], "msg": result.get("msg"), "refrigerant": result.get("refrigerant"),
           "assumed_refrigerant": result.get("assumed_refrigerant"),
           "points": result["points"], "values": result["values"],
           "lines": summary_lines(result), "refrigerants": list(REFRIGERANTS)}
    if ref is not None:
        h_lo, h_hi, p_lo, p_hi = chart_range(ref, result)
        out.update({
            "table": ref.name,
            "range": {"h_min": h_lo, "h_max": h_hi, "p_min": p_lo, "p_max": p_hi},
            "crit": {"t": ref.t_crit, "p": ref.p_crit, "h": ref.h_crit},
            "dome": [[round(h, 1), round(p, 4)] for h, p in ref.dome(p_lo)],
            "isotherms": [{"t": it["t"], "line": [[round(h, 1), round(p, 4)] for h, p in it["line"]]}
                          for it in isotherms(ref, p_lo, p_hi)],
        })
        if result["points"]:
            # Verdichtung als Kurve: ideale Isentrope 1 -> 2s zum Vergleich
            v = result["values"]
            out["isentrope"] = [[round(v["h1"], 1), round(v["p0"], 4)], [round(v["h2s"], 1), round(v["pc"], 4)]]
    return out
