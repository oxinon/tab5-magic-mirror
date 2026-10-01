"""
Gleitende Fensterstatistik (min/max/Mittel, beim Pegel zusätzlich Leq) über
die letzten window_s Sekunden - für /api/data (siehe api_data.py), gleiche
Ausgabe wie live_state.stats(...).summary() im Core2 SensorHub:

    {"min": .., "max": .., "avg": .., "window_s": 30, "n": 25}   (+ "leq")

Speichersparend: statt jeden Einzelwert (Beschleunigung: 20 pro Sekunde)
aufzuheben, wird pro Sekunde ein "Eimer" mit Anzahl/Summe/Min/Max
(und Energiesumme für Leq) geführt - höchstens window_s + 1 Eimer.
"""

import math
import time

if hasattr(time, "ticks_ms"):
    _ticks_ms = time.ticks_ms
    _ticks_diff = time.ticks_diff
else:  # CPython (Tests)
    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b


class WindowStats:
    def __init__(self, window_s=30, leq=False):
        self.window_s = int(window_s)
        self.leq = leq
        # je Eimer: [start_ms, n, summe, min, max, energiesumme]
        self._b = []

    def set_window(self, window_s):
        self.window_s = max(1, int(window_s))

    def _prune(self, now):
        limit = self.window_s * 1000
        b = self._b
        while b and _ticks_diff(now, b[0][0]) >= limit:
            b.pop(0)

    def add(self, v):
        if v is None:
            return
        try:
            v = float(v)
        except (TypeError, ValueError):
            return
        now = _ticks_ms()
        b = self._b
        if not b or _ticks_diff(now, b[-1][0]) >= 1000:
            b.append([now, 0, 0.0, v, v, 0.0])
            self._prune(now)
        e = b[-1]
        e[1] += 1
        e[2] += v
        if v < e[3]:
            e[3] = v
        if v > e[4]:
            e[4] = v
        if self.leq:
            e[5] += 10.0 ** (v / 10.0)

    def summary(self, nd=1):
        self._prune(_ticks_ms())
        n = 0
        s = 0.0
        es = 0.0
        mn = None
        mx = None
        for e in self._b:
            n += e[1]
            s += e[2]
            es += e[5]
            if mn is None or e[3] < mn:
                mn = e[3]
            if mx is None or e[4] > mx:
                mx = e[4]
        out = {"window_s": self.window_s, "n": n}
        if n:
            out["min"] = round(mn, nd) + 0.0
            out["max"] = round(mx, nd) + 0.0
            out["avg"] = round(s / n, nd) + 0.0
        else:
            out["min"] = out["max"] = out["avg"] = None
        if self.leq:
            out["leq"] = round(10.0 * math.log10(es / n), nd) + 0.0 if n and es > 0 else None
        return out


_stats = {}


def stats(name, window_s=30, leq=False):
    """Benannte Statistik (wird beim ersten Aufruf angelegt)."""
    st = _stats.get(name)
    if st is None:
        st = _stats[name] = WindowStats(window_s, leq=leq)
    elif st.window_s != int(window_s):
        st.set_window(window_s)
    return st
