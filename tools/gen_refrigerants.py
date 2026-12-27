"""
Kältemittel-Tabellen für das log-p-h-Diagramm erzeugen (läuft am PC, nicht
auf dem Tab5).

    pip install CoolProp
    python3 tools/gen_refrigerants.py

Schreibt je Kältemittel eine kleine JSON-Datei static/kmt_<NAME>.json, die
deploy.sh mit den Web-Dateien aufs Gerät lädt. lgph.py lädt nur die Datei
des gerade benutzten Kältemittels.

Inhalt (Einheiten: bar absolut, °C, kJ/kg, kJ/(kg K)):
  "sat":  Sättigung je Temperatur: [T, p_siede, p_tau, h_fluessig, h_dampf, s_dampf]
          (bei Gemischen mit Temperaturgleit liegen Siede- und Taudruck
          auseinander; Reinstoffe/azeotrope: gleich)
  "crit": [T_krit, p_krit, h_krit]
  "dt":   Überhitzungs-Stufen über der Taulinie (K)
  "sh":   je Druck p (log-verteilt): [p, T_tau, [h je Stufe], [s je Stufe]]

Bezugszustand wie in üblichen Diagrammen (IIR): siedende Flüssigkeit bei
0 °C hat h = 200 kJ/kg und s = 1,0 kJ/(kg K).
"""

import json
import math
import os

import CoolProp.CoolProp as CP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "static")

# Name -> CoolProp-Fluid bzw. Gemisch (Massenanteile)
REFRIGERANTS = {
    "R410A": "R410A",
    "R32": "R32",
    "R134a": "R134a",
    "R407C": "R407C",
    "R404A": "R404A",
    "R507A": "R507A",
    "R22": "R22",
    "R290": "R290",
    "R1270": "R1270",
    "R600a": "R600a",
    "R717": "R717",
    "R1234yf": "R1234yf",
    "R1234zeE": "R1234ze(E)",
    "R454B": [("R32", 0.689), ("R1234yf", 0.311)],
    "R513A": [("R1234yf", 0.56), ("R134a", 0.44)],
    "R448A": [("R32", 0.26), ("R125", 0.26), ("R1234yf", 0.20), ("R1234ze(E)", 0.07), ("R134a", 0.21)],
    "R449A": [("R32", 0.243), ("R125", 0.247), ("R1234yf", 0.253), ("R134a", 0.257)],
}

DT_STEPS = [0, 2, 5, 10, 15, 20, 30, 40, 50, 60, 80, 100, 120, 150]
T_MIN = -50.0


def state(spec):
    if isinstance(spec, str):
        return CP.AbstractState("HEOS", spec)
    st = CP.AbstractState("HEOS", "&".join(n for n, _ in spec))
    st.set_mass_fractions([f for _, f in spec])
    return st


class Fluid:
    def __init__(self, spec):
        self.st = state(spec)
        self.dh = 0.0
        self.ds = 0.0
        h0, s0 = self.tq(273.15, 0)[1:3]
        self.dh = 200.0 - h0
        self.ds = 1.0 - s0

    def tq(self, T, q):
        self.st.update(CP.QT_INPUTS, q, T)
        return self.st.p() / 1e5, self.st.hmass() / 1e3 + self.dh, self.st.smass() / 1e3 + self.ds

    def pq(self, p, q):
        self.st.update(CP.PQ_INPUTS, p * 1e5, q)
        return self.st.T() - 273.15, self.st.hmass() / 1e3 + self.dh, self.st.smass() / 1e3 + self.ds

    def pt(self, p, T):
        self.st.update(CP.PT_INPUTS, p * 1e5, T)
        return self.st.hmass() / 1e3 + self.dh, self.st.smass() / 1e3 + self.ds


def critical(fl, spec):
    try:
        Tc = fl.st.T_critical() - 273.15
        pc = fl.st.p_critical() / 1e5
    except Exception:
        Tc, pc = None, None
    return Tc, pc


def build(name, spec):
    fl = Fluid(spec)
    Tc, pc = critical(fl, spec)
    sat = []
    T = T_MIN
    fails = 0
    while fails < 6:
        if Tc is not None and T > Tc - 0.3:
            break
        point = None
        # Gemische: der Gleichgewichts-Löser scheitert vereinzelt - dann
        # leicht versetzt erneut versuchen bzw. den Punkt auslassen
        for off in (0.0, 0.05, -0.05, 0.15):
            try:
                pb, hl, _sl = fl.tq(T + off + 273.15, 0)
                pd, hv, sv = fl.tq(T + off + 273.15, 1)
                point = [round(T + off, 2), round(pb, 4), round(pd, 4), round(hl, 2), round(hv, 2), round(sv, 5)]
                break
            except Exception:
                continue
        step = 2.0 if Tc is None or T < Tc - 12 else (1.0 if T < Tc - 4 else 0.5)
        T += step
        if point is None:
            fails += 1
            continue
        if point[4] - point[3] < 2:     # kurz vor dem kritischen Punkt
            break
        if sat and (point[1] <= sat[-1][1] or point[3] <= sat[-1][3]):
            fails += 1                  # unplausibler Sprung des Lösers
            continue
        fails = 0
        sat.append(point)
    # kritischer Punkt (für die Glockenspitze): Mitte der letzten Werte
    lt = sat[-1]
    hcrit = None
    if Tc is not None:
        try:
            fl.st.update(CP.PT_INPUTS, pc * 1e5, Tc + 273.15)
            hcrit = fl.st.hmass() / 1e3 + fl.dh
        except Exception:
            hcrit = None
    if hcrit is None or not (lt[3] < hcrit < lt[4]):
        hcrit = (lt[3] + lt[4]) / 2
        pc = (lt[1] + lt[2]) / 2 * 1.02
        Tc = lt[0] + 0.3
    # Heißgas-Gitter: Drücke log-verteilt zwischen Taudruck bei T_MIN und ~95 % p_krit
    p_lo = sat[0][2]
    p_hi = min(pc * 0.95, sat[-1][2])
    n = 20
    sh = []
    for i in range(n):
        p = math.exp(math.log(p_lo) + (math.log(p_hi) - math.log(p_lo)) * i / (n - 1))
        try:
            Td, hd, sd = fl.pq(p, 1)
        except Exception:
            continue
        hs, ss = [], []
        for dt in DT_STEPS:
            if dt == 0:
                h, s = hd, sd
            else:
                try:
                    h, s = fl.pt(p, Td + dt + 273.15)
                except Exception:
                    h, s = None, None
            if h is None:
                break
            hs.append(round(h, 2))
            ss.append(round(s, 5))
        if len(hs) < len(DT_STEPS):
            continue
        sh.append([round(p, 4), round(Td, 3), hs, ss])
    return {"name": name, "ref": "IIR (h=200 kJ/kg, s=1 kJ/kgK bei 0 C siedend)",
            "source": "CoolProp %s" % CP.get_global_param_string("version"),
            "crit": [round(Tc, 2), round(pc, 3), round(hcrit, 2)],
            "sat": sat, "dt": DT_STEPS, "sh": sh}


def main():
    for name, spec in REFRIGERANTS.items():
        data = build(name, spec)
        path = os.path.join(OUT, "kmt_%s.json" % name)
        with open(path, "w") as f:
            json.dump(data, f, separators=(",", ":"))
        print("%-9s %3d Sättigungspunkte, %2d Heißgas-Drücke, %5.1f KB, T_krit %.1f C" % (
            name, len(data["sat"]), len(data["sh"]), os.path.getsize(path) / 1024, data["crit"][0]))


if __name__ == "__main__":
    main()
