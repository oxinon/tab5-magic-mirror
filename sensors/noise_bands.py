"""
Pegel je Frequenzband in dB - 1:1 die Berechnung aus dem Core2 SensorHub
(noise_meter.py): FFT mit Hann-Fenster, Energie aller FFT-Bins im Band
aufsummiert, auf derselben dB-Skala wie der Gesamtpegel (dBFS +
calibration_offset_db). Standard wie beim Core2: 8 log-verteilte Bänder
zwischen 150 und 4000 Hz bei 16 kHz / 512 Samples -> band_hz
[184, 277, 418, 630, 951, 1433, 2161, 3257].

Für /api/data ("noise.bands_db"/"band_hz"). Das Equalizer-Widget des Tab5
nutzt weiterhin seine eigenen 12 Goertzel-Bänder (0-100) aus
sensors/microphone.py - daran ändert sich nichts.

Rechenzeit: eine 512-Punkte-FFT in reinem MicroPython dauert auf dem
ESP32-P4 einige 10 ms. Falls die Firmware ulab enthält, wird dessen
(C-)FFT benutzt.
"""

import math

try:
    import uasyncio as _asyncio
except ImportError:
    try:
        import asyncio as _asyncio
    except ImportError:
        _asyncio = None


async def _yield():
    if hasattr(_asyncio, "sleep_ms"):
        await _asyncio.sleep_ms(0)
    else:
        await _asyncio.sleep(0)

try:
    from ulab import numpy as _np
except ImportError:
    try:
        import numpy as _np  # CPython-Tests
    except ImportError:
        _np = None


class BandAnalyzer:
    def __init__(self, sample_rate=16000, num_samples=512, num_bands=8,
                 band_min_hz=150, band_max_hz=4000):
        self.sample_rate = sample_rate
        p2 = 64
        while p2 * 2 <= num_samples:
            p2 *= 2
        self.num_samples = p2
        self._set_bands(num_bands, band_min_hz, band_max_hz)
        self._setup()

    def _set_bands(self, num_bands, band_min_hz, band_max_hz):
        n = self.num_samples
        bin_hz = self.sample_rate / float(n)
        nyquist = self.sample_rate / 2.0
        lo = max(bin_hz, float(band_min_hz))
        hi = min(nyquist - bin_hz, max(lo * 1.5, float(band_max_hz)))
        nb = max(1, int(num_bands))
        edges = [lo * ((hi / lo) ** (i / float(nb))) for i in range(nb + 1)]
        self.band_freqs = []
        self._band_bins = []
        for b in range(nb):
            k0 = int(math.ceil(edges[b] / bin_hz))
            k1 = int(math.ceil(edges[b + 1] / bin_hz))
            if b == nb - 1:
                k1 = int(edges[b + 1] / bin_hz) + 1
            if k1 <= k0:
                k0 = int(round(math.sqrt(edges[b] * edges[b + 1]) / bin_hz))
                k1 = k0 + 1
            self._band_bins.append((max(1, k0), min(n // 2, max(k0 + 1, k1))))
            self.band_freqs.append(math.sqrt(edges[b] * edges[b + 1]))
        self.band_hz = [int(f) for f in self.band_freqs]

    def _setup(self):
        n = self.num_samples
        levels = 0
        while (1 << levels) < n:
            levels += 1
        rev = [0] * n
        for i in range(n):
            r, x = 0, i
            for _ in range(levels):
                r = (r << 1) | (x & 1)
                x >>= 1
            rev[i] = r
        self._rev = rev
        self._cos = [math.cos(2.0 * math.pi * k / n) for k in range(n // 2)]
        self._sin = [math.sin(2.0 * math.pi * k / n) for k in range(n // 2)]
        self._win = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / n) for i in range(n)]
        self._win_sq = sum(w * w for w in self._win)

    def _fft(self, re, im):
        n = len(re)
        rev = self._rev
        for i in range(n):
            j = rev[i]
            if j > i:
                re[i], re[j] = re[j], re[i]
                im[i], im[j] = im[j], im[i]
        cos_t = self._cos
        sin_t = self._sin
        size = 2
        while size <= n:
            half = size >> 1
            step = n // size
            for start in range(0, n, size):
                k = 0
                for a in range(start, start + half):
                    b = a + half
                    c = cos_t[k]
                    s = sin_t[k]
                    tr = re[b] * c + im[b] * s
                    ti = im[b] * c - re[b] * s
                    re[b] = re[a] - tr
                    im[b] = im[a] - ti
                    re[a] += tr
                    im[a] += ti
                    k += step
            size <<= 1

    def power_spectrum(self, windowed):
        """|X[k]|^2 für k = 0..n/2."""
        n = self.num_samples
        if _np is not None:
            try:
                arr = _np.array(windowed)
                if hasattr(_np, "fft") and hasattr(_np.fft, "fft"):
                    spec = _np.fft.fft(arr)
                    if isinstance(spec, tuple):          # ulab: (re, im)
                        re, im = spec
                    else:                                # numpy: komplex
                        re, im = spec.real, spec.imag
                    return [float(re[k]) ** 2 + float(im[k]) ** 2 for k in range(n // 2 + 1)]
            except Exception:
                pass
        re = list(windowed)
        im = [0.0] * n
        self._fft(re, im)
        return [re[k] * re[k] + im[k] * im[k] for k in range(n // 2 + 1)]

    def analyse(self, samples, offset_db):
        """samples: Liste 16-bit-Werte (mind. num_samples). -> bands_db."""
        n = self.num_samples
        if len(samples) < n:
            return None
        mean = sum(samples[:n]) / n
        win = self._win
        windowed = [(samples[i] - mean) / 32768.0 * win[i] for i in range(n)]
        p = self.power_spectrum(windowed)
        norm = 2.0 / (n * self._win_sq)
        out = []
        for k0, k1 in self._band_bins:
            s = 0.0
            for k in range(k0, k1):
                s += p[k]
            ms = s * norm
            out.append(round((10.0 * math.log10(ms) if ms > 1e-12 else -120.0) + offset_db, 1))
        return out

    async def analyse_async(self, samples, offset_db):
        """Wie analyse(), aber in Häppchen: nach dem Fenstern, nach jeder der
        log2(n) FFT-Stufen und nach der Bandsumme kommen die anderen Tasks
        dran (wie beim Core2) - kein langer Block des Hauptthreads."""
        n = self.num_samples
        if len(samples) < n:
            return None
        t0 = self._t()
        mean = sum(samples[:n]) / n
        win = self._win
        re = [(samples[i] - mean) / 32768.0 * win[i] for i in range(n)]
        self._perf(t0)
        await _yield()
        if _np is not None:
            t0 = self._t()
            p = self.power_spectrum(re)
            self._perf(t0)
        else:
            im = [0.0] * n
            t0 = self._t()
            for _ in self._fft_steps(re, im):
                self._perf(t0)
                await _yield()
                t0 = self._t()
            p = [re[k] * re[k] + im[k] * im[k] for k in range(n // 2 + 1)]
            self._perf(t0)
        await _yield()
        norm = 2.0 / (n * self._win_sq)
        out = []
        for k0, k1 in self._band_bins:
            s = 0.0
            for k in range(k0, k1):
                s += p[k]
            ms = s * norm
            out.append(round((10.0 * math.log10(ms) if ms > 1e-12 else -120.0) + offset_db, 1))
        return out

    def _fft_steps(self, re, im):
        """Wie _fft(), aber als Generator: gibt nach dem Umsortieren und nach
        jeder Stufe die Kontrolle ab."""
        n = len(re)
        rev = self._rev
        for i in range(n):
            j = rev[i]
            if j > i:
                re[i], re[j] = re[j], re[i]
                im[i], im[j] = im[j], im[i]
        yield
        cos_t = self._cos
        sin_t = self._sin
        size = 2
        while size <= n:
            half = size >> 1
            step = n // size
            for start in range(0, n, size):
                k = 0
                for a in range(start, start + half):
                    b = a + half
                    c = cos_t[k]
                    s = sin_t[k]
                    tr = re[b] * c + im[b] * s
                    ti = im[b] * c - re[b] * s
                    re[b] = re[a] - tr
                    im[b] = im[a] - ti
                    re[a] += tr
                    im[a] += ti
                    k += step
            size <<= 1
            yield

    perf_add = None   # optional (main.py): perf.add(name, t0)

    def _t(self):
        import time
        return time.ticks_ms() if hasattr(time, "ticks_ms") else int(time.time() * 1000)

    def _perf(self, t0):
        if self.perf_add is not None:
            try:
                self.perf_add("FFT-Baender /api/data (je Schritt)", t0)
            except Exception:
                pass
