"""
Zeitreihen-Ringpuffer für Sensormesswerte (RAM- und Flash-schonend).

Gedacht für MicroPython auf dem Tab5, funktioniert aber unverändert auch
unter CPython (siehe tools/sim_test.py) - genau deshalb lässt sich diese
Datei schon jetzt testen, ohne dass die Tab5 angekommen ist.
"""

import time

try:
    import ujson as json
except ImportError:
    import json


class SensorHistory:
    """
    Ringpuffer fester Größe für (timestamp, values-dict) Paare.

    - max_len begrenzt den RAM-Verbrauch (wichtig auf dem ESP32-P4)
    - downsample() reduziert die Historie für schmale Sparkline-Widgets
    - optionale Persistenz auf Flash, damit der Verlauf einen Reboot übersteht
    """

    def __init__(self, max_len=4320, persist_path=None):
        # Default passend zu config.py room_sensor.history_max_points -
        # 4320 Punkte * 20s Takt = 24h Verlauf (siehe dortigen Kommentar).
        self.max_len = max_len
        self.persist_path = persist_path
        self._buf = []  # Liste von (ts, dict)
        if persist_path:
            self._load()

    def add(self, values: dict, ts=None):
        ts = ts if ts is not None else time.time()
        self._buf.append((ts, dict(values)))
        # Nicht bei JEDEM Eintrag pop(0) (verschiebt die ganze Liste, O(n)), sondern
        # erst bei etwas Ueberlauf einmal auf max_len zurueckschneiden: amortisiert
        # ~O(1). Der Puffer bleibt eine chronologische Liste (andere Module lesen
        # _buf direkt) und ist zwischendurch hoechstens ~12% groesser als max_len.
        slack = max(8, self.max_len // 8)
        if len(self._buf) > self.max_len + slack:
            del self._buf[:len(self._buf) - self.max_len]

    def latest(self):
        return self._buf[-1] if self._buf else None

    def series(self, key, n=None):
        """Liefert (timestamps, values) für einen bestimmten Messwert-Key."""
        data = self._buf if n is None else self._buf[-n:]
        ts = [d[0] for d in data]
        vals = [d[1].get(key) for d in data]
        return ts, vals

    def downsample(self, key, points=40):
        """
        Reduziert die Historie auf `points` Werte (Mittelwert je Bucket) -
        für schmale Sparkline-Widgets, bei denen ohnehin nicht alle
        max_len Punkte sichtbar wären.
        """
        _, vals = self.series(key)
        vals = [v for v in vals if v is not None]
        if not vals:
            return []
        if len(vals) <= points:
            return vals
        bucket_size = len(vals) / points
        out = []
        for i in range(points):
            start = int(i * bucket_size)
            end = int((i + 1) * bucket_size) or (start + 1)
            chunk = vals[start:end] or [vals[start]]
            out.append(sum(chunk) / len(chunk))
        return out

    def save(self):
        if not self.persist_path:
            return
        try:
            with open(self.persist_path, "w") as f:
                json.dump(self._buf, f)
        except Exception as e:
            print("SensorHistory: save fehlgeschlagen:", e)

    def _load(self):
        try:
            with open(self.persist_path) as f:
                self._buf = json.load(f)
        except Exception:
            self._buf = []


class TieredHistory:
    """
    Messwert-Verlauf NUR im RAM, höchstens max_age_s (6 h) - genau so viel,
    wie die Diagramm-Widgets brauchen (Zeiträume 10 min bis 6 h, höchstens
    20 Punkte je Diagramm):

      - fein:  jeder Messwert der letzten fine_s Sekunden (Standard 65 min,
               bei 10-s-Takt ca. 390 Einträge) - für 10 min bis 1 h
      - grob:  ein Mittelwert je coarse_step_s (Standard 3 min) für den Rest
               bis 6 h (max. 120 Einträge) - für 2 h bis 6 h

    Gespeichert werden nur die Messgrößen aus keys (z.B. Temperatur, Feuchte,
    Luftdruck, IAQ, Pegel), nicht jeder Rohwert.

    Gleiche Schnittstelle wie SensorHistory (add(), latest(), _buf), damit
    alle bestehenden Leser unverändert funktionieren: _buf liefert die
    chronologische Liste (grob älterer Teil + fein), zwischengespeichert bis
    zum nächsten add().
    """

    def __init__(self, keys=None, fine_s=3900, coarse_step_s=180, max_age_s=21600):
        self.keys = tuple(keys) if keys else None
        self.fine_s = fine_s
        self.coarse_step_s = coarse_step_s
        self.max_age_s = max_age_s
        self._fine = []      # [(ts, dict)]
        self._coarse = []    # [(ts, dict)] - ts = Beginn des Zeitfensters
        self._acc_start = None
        self._acc = {}       # key -> [summe, anzahl]
        self._merged = None

    def _filter(self, values):
        if self.keys is None:
            return dict(values)
        return {k: values[k] for k in self.keys if values.get(k) is not None}

    def _flush_acc(self):
        if self._acc_start is not None and self._acc:
            vals = {}
            for k, (s, n) in self._acc.items():
                vals[k] = round(s / n, 3) if n else None
            self._coarse.append((self._acc_start, vals))
        self._acc_start = None
        self._acc = {}

    def add(self, values, ts=None):
        ts = ts if ts is not None else time.time()
        vals = self._filter(values)
        if not vals:
            return
        self._fine.append((ts, vals))
        # grobes Zeitfenster füllen (Mittelwert je coarse_step_s)
        if self._acc_start is not None and ts - self._acc_start >= self.coarse_step_s:
            self._flush_acc()
        if self._acc_start is None:
            self._acc_start = ts
        for k, v in vals.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                a = self._acc.get(k)
                if a is None:
                    self._acc[k] = [float(v), 1]
                else:
                    a[0] += v
                    a[1] += 1
        # Aufräumen: fein nur fine_s, grob nur max_age_s
        cut_fine = ts - self.fine_s
        i = 0
        while i < len(self._fine) and self._fine[i][0] < cut_fine:
            i += 1
        if i:
            del self._fine[:i]
        cut_all = ts - self.max_age_s
        i = 0
        while i < len(self._coarse) and self._coarse[i][0] < cut_all:
            i += 1
        if i:
            del self._coarse[:i]
        self._merged = None

    def latest(self):
        return self._fine[-1] if self._fine else (self._coarse[-1] if self._coarse else None)

    @property
    def _buf(self):
        if self._merged is None:
            start = self._fine[0][0] if self._fine else None
            self._merged = [r for r in self._coarse if start is None or r[0] < start] + self._fine
        return self._merged

    def __len__(self):
        return len(self._fine) + len(self._coarse)
