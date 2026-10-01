"""
Laufzeit-Messung für die Auslastungs-Karte (/system): wie lange blockieren
einzelne Arbeitsschritte den Hauptthread (Display, Touch, Web-UI teilen
sich einen Kern)? Jeder Schritt wird mit add(name, t0) erfasst; alle 60 s
holt main.py::load_monitor_task() die Zusammenfassung (Anzahl, Summe,
Maximum je Schritt) und setzt die Zähler zurück.

Sehr leichtgewichtig: pro Messung ein ticks_diff und ein paar Additionen.
"""

import time

if hasattr(time, "ticks_ms"):
    _ticks_ms = time.ticks_ms
    _ticks_diff = time.ticks_diff
else:  # CPython (Tests)
    def _ticks_ms():
        return int(time.monotonic() * 1000)

    def _ticks_diff(a, b):
        return a - b

ticks_ms = _ticks_ms

_stats = {}   # name -> [anzahl, summe_ms, max_ms]


def add(name, t0):
    dt = _ticks_diff(_ticks_ms(), t0)
    s = _stats.get(name)
    if s is None:
        _stats[name] = [1, dt, dt]
    else:
        s[0] += 1
        s[1] += dt
        if dt > s[2]:
            s[2] = dt
    return dt


def timed(name, fn, *args, **kwargs):
    t0 = _ticks_ms()
    try:
        return fn(*args, **kwargs)
    finally:
        add(name, t0)


def take(limit=8):
    """Zusammenfassung seit dem letzten Aufruf (sortiert nach Gesamtzeit)
    und Zähler zurücksetzen. -> Liste von dicts."""
    global _stats
    items = sorted(_stats.items(), key=lambda kv: kv[1][1], reverse=True)
    _stats = {}
    return [{"name": k, "n": v[0], "total_ms": v[1], "max_ms": v[2],
             "avg_ms": v[1] // v[0] if v[0] else 0} for k, v in items[:limit]]
