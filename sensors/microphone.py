"""
Lokales Mikrofon (ES7210, Dual-Mic-Array am Tab5) als Sensorquelle für den
Konferenzraum-Screen: keine Aufnahme/Diktierfunktion, sondern
  - ein grober Gesamt-Schallpegel ("wie laut ist es hier gerade") und
  - eine grobe Frequenzband-Zerlegung fürs Equalizer-Widget ("was für ein
    Geräusch ist das gerade").

Beides NICHT kalibriert (kein echtes SPL-Messgerät/Spektrumanalysator) -
reicht aber locker für eine Ampel/einen Verlauf + einen visuellen
Equalizer im Meeting-Raum.

Die Bänder werden per Goertzel-Algorithmus berechnet statt per vollem FFT:
Goertzel liefert die Magnitude für EINE bestimmte Frequenz sehr günstig
(kein externes DSP-Paket wie ulab nötig) - für 6-8 feste Bänder reicht das
locker und ist auf einem ESP32-P4 ohne Zusatzbibliothek machbar.
"""

import math
import time
import array

try:
    import uasyncio as _asyncio
except ImportError:
    try:
        import asyncio as _asyncio
    except ImportError:
        _asyncio = None

try:
    import M5
except ImportError:
    M5 = None  # Desktop-Test (tools/sim_test.py) - kein M5-Modul vorhanden


try:
    _ticks_ms = time.ticks_ms
    _ticks_diff = time.ticks_diff
except AttributeError:  # Desktop-Test
    def _ticks_ms():
        return int(time.time() * 1000)

    def _ticks_diff(a, b):
        return a - b


class MicReading:
    def __init__(self, rms=None, db=None, peak=None, bands=None, ok=True, msg=None,
                 bands_db=None, band_hz=None):
        self.rms = rms
        # Pegel je Band in dB (Core2-Berechnung, sensors/noise_bands.py) -
        # nur gesetzt, wenn der Sensor-Hub/api/data sie braucht.
        self.bands_db = bands_db
        self.band_hz = band_hz
        self.db = db
        self.peak = peak
        self.bands = bands or []  # Liste von 0-100-Werten, ein Eintrag je Frequenzband
        self.ok = ok
        self.msg = msg

    def as_dict(self):
        # bands wird bewusst NICHT für die SD-Karte geloggt (siehe sd_logger.py
        # FIELDS) - das wären 8 zusätzliche Spalten nur für eine Live-Anzeige.
        # Nur der Gesamtpegel (sound_rms/sound_db) wird dauerhaft aufgezeichnet.
        return {"sound_rms": self.rms, "sound_db": self.db, "sound_peak": self.peak}

    def to_json(self):
        """Für die Web-UI (/api/status) - hier DÜRFEN die bands mit rein,
        das geht direkt an den Equalizer im Browser, nicht auf die SD-Karte."""
        return {
            "ok": self.ok, "msg": self.msg,
            "rms": self.rms, "db": self.db, "peak": self.peak, "bands": self.bands,
        }


class LocalMicSource:
    """
    Nutzt M5.Mic.begin()/record()/end() - die offizielle UIFlow2-API für
    das eingebaute Mikrofon (siehe m5-docs "Tab5 Mic": "Mic der Tab5 nutzt
    die Mic_Class aus M5Unified", KEIN manuelles I2S-Pin-Setup nötig -
    anders als beim Core2-Referenzprojekt läuft das komplett über
    M5.begin()). Standardmäßig bleibt das Mikrofon dauerhaft an; liefert es
    nur Stille, wird automatisch auf "pro Messung neu starten" (wie im
    Core2-Referenzprojekt) gewechselt - jeweils mit Vorlauf-Aufnahme, weil
    der ES7210 direkt nach begin() zunächst nur Nullen liefert.

    WICHTIG - Mic/Speaker-Exklusivität: Laut M5Stack-Doku können Mikrofon
    und Lautsprecher auf der Tab5 NICHT gleichzeitig aktiv sein (gemeinsame
    Audio-Hardware). Der Erdbeben-Alarmton (main.py::_play_alarm(), nutzt
    M5.Speaker.tone()) ruft deshalb vor dem Tönen sicherheitshalber
    M5.Mic.end() auf. Umgekehrt hier: vor JEDEM Mic-Read wird zur
    Sicherheit M5.Speaker.end() aufgerufen, falls der Lautsprecher gerade
    noch aktiv war.
    """

    REFERENCE_RMS = 1000.0  # Nenner der Pseudo-Skala für die Equalizer-Bänder (0-100)

    # Gesamtpegel als grober Schätzwert in dB (SPL) = dBFS + CAL_OFFSET_DB.
    # Aus dem Mikrofon-Test (mic_test_tab5.py, magnification=2, Mono,
    # 16 kHz): stiller Raum ca. -60 bis -70 dBFS, lautes Sprechen/Klatschen
    # nah am Gerät ca. -20 bis -25 dBFS. Mit +100 ergibt das ca. 30-40 dB
    # (leise) bis 75-80 dB (laut) - passt grob zu einer Handy-Messapp. Bei
    # Bedarf mit einem echten Messgerät/einer App daneben nachjustieren.
    # KEIN kalibriertes Messgerät.
    CAL_OFFSET_DB = 100.0

    # Grobe, für Sprache/Konferenzraum sinnvolle Frequenzstützstellen (Hz),
    # log-artig verteilt zwischen tiefem Brummen und Zischlauten (12 Bänder
    # für ein etwas feineres Equalizer-Bild als bei 8)
    EQ_BANDS_HZ = [120, 170, 240, 350, 500, 710, 1000, 1450, 2050, 2950, 4200, 6000]

    def __init__(self, i2s=None, sample_window=512, sample_rate=16000):
        # "i2s"-Parameter bleibt aus Abwärtskompatibilität erhalten (main.py
        # übergibt ihn weiterhin), wird von M5.Mic aber nicht gebraucht -
        # M5.begin() konfiguriert die Mikrofon-Hardware (ES7210) bereits
        # passend zur erkannten Tab5. KEINE eigenen Pins setzen (die Core2-
        # Pins aus noise_meter.py würden die Tab5-Konfiguration zerstören).
        self.i2s = i2s
        self.sample_window = sample_window
        self.sample_rate = sample_rate
        # PERFORMANCE: direkt in ein 16-bit-Array aufnehmen - vorher bytearray
        # plus Python-Schleife, die jedes Sample aus zwei Bytes zusammensetzte.
        self._buf = array.array("h", [0] * sample_window)   # 16-bit PCM, MONO
        self._warmup = array.array("h", [0] * 256)          # Vorlauf, wird verworfen
        # Optional (main.py): Funktion ohne Argumente -> True, wenn gerade ein
        # Widget die Frequenzbänder braucht (Equalizer, Lärmpegel-Balken).
        # Sonst wird die (teure) Bandberechnung übersprungen.
        self.bands_wanted = None
        self.perf_add = None         # optional (main.py): perf.add(name, t0) für die Auslastungs-Karte
        self._lock = None            # asyncio.Lock (erst bei Bedarf, siehe read_async)
        self._last_reading = None
        self._last_ms = None
        self._last_mean = 0.0
        self._last_bands_db = None
        self._bands_db_ms = None
        self._warned_zero = False
        # Optional (von main.py gesetzt): Funktion ohne Argumente; True = JETZT
        # nicht aufnehmen (z.B. Alarmton laeuft - M5.Speaker.end() beim Lesen
        # wuerde ihn abschneiden).
        self.skip_if = None
        self._silent_streak = 0
        self._last_attempt_ms = None
        # BUGFIX-Versuch "Mikrofon liefert nur Stille" (siehe _read_samples()):
        # zwei Betriebsarten, zwischen denen bei anhaltender Stille
        # automatisch gewechselt wird:
        #   restart_each=False: Mikrofon bleibt dauerhaft an (Standard)
        #   restart_each=True:  pro Messung begin()/end() wie beim Core2,
        #                       aber MIT Vorlauf-Aufnahme (siehe unten)
        self.restart_each = False
        # Kalibrier-Offset (dBFS -> dB), aus config.json sensor_hub.noise.
        # calibration_offset_db - main.py setzt ihn; Standard wie bisher.
        self.cal_offset_db = self.CAL_OFFSET_DB
        # Optional (main.py): sensors.noise_bands.BandAnalyzer für die
        # Core2-kompatiblen Bänder in dB (/api/data)
        self.band_analyzer = None
        self._mic_running = False
        self._mode_switches = 0

    def is_available(self):
        return M5 is not None

    def _mic_enabled(self):
        fn = getattr(M5.Mic, "isEnabled", None)
        if fn is None:
            return self._mic_running
        try:
            return bool(fn())
        except Exception:
            return self._mic_running

    async def _record_async(self, buf):
        """Wie _record(), wartet aber mit await - die ~32 ms Aufnahmezeit
        blockieren den Hauptthread (Display, Touch, Web-UI) nicht mehr."""
        ok = M5.Mic.record(buf, self.sample_rate, False)
        if ok is False:
            raise OSError("M5.Mic.record() lieferte False zurück")
        waited_ms = 0
        while M5.Mic.isRecording() and waited_ms < 500:
            await _asyncio.sleep_ms(5)
            waited_ms += 5

    def _record(self, buf):
        """Eine MONO-Aufnahme in buf, wartet bis sie fertig ist."""
        # BUGFIX: vorher record(buf, rate, True) - das dritte Argument ist
        # "stereo", die Daten kamen also abwechselnd links/rechts im Puffer
        # an, wurden aber als Mono-Folge ausgewertet.
        ok = M5.Mic.record(buf, self.sample_rate, False)
        if ok is False:
            raise OSError("M5.Mic.record() lieferte False zurück")
        waited_ms = 0
        while M5.Mic.isRecording() and waited_ms < 500:
            time.sleep_ms(5)
            waited_ms += 5

    def _start_mic(self):
        # Lautsprecher und Mikrofon teilen sich die Audio-Hardware (siehe
        # Klassen-Docstring) - Lautsprecher zuerst aus.
        try:
            M5.Speaker.end()
        except Exception:
            pass
        try:
            M5.Mic.begin()
        except Exception as e:
            raise OSError("M5.Mic.begin() fehlgeschlagen: %s" % e)
        self._mic_running = True
        # BUGFIX: direkt nach begin() liefert die I2S-/DMA-Kette des ES7210
        # erst einmal Nullen (Anlaufphase). Vorher lag die komplette,
        # nur ~32 ms lange Messung genau in dieser Phase -> "nur Stille".
        # Ein kurzer Vorlauf wird deshalb aufgenommen und verworfen.
        try:
            self._record(self._warmup)
        except Exception:
            pass

    def _stop_mic(self):
        try:
            M5.Mic.end()
        except Exception:
            pass
        self._mic_running = False

    def _read_samples(self):
        if M5 is None:
            raise NotImplementedError("M5-Modul nicht verfügbar (Desktop-Test?)")

        # Mikrofon kann von außen gestoppt worden sein (z.B. main.py::
        # _play_alarm() ruft M5.Mic.end() vor dem Alarmton) - dann neu starten.
        if self._mic_running and not self._mic_enabled():
            self._mic_running = False
        if not self._mic_running:
            self._start_mic()

        try:
            self._record(self._buf)
        except OSError:
            # Einmal mit frisch gestartetem Mikrofon wiederholen
            self._stop_mic()
            self._start_mic()
            self._record(self._buf)
        finally:
            if self.restart_each:
                self._stop_mic()

        return self._after_record()

    async def _read_samples_async(self):
        if M5 is None:
            raise NotImplementedError("M5-Modul nicht verfügbar (Desktop-Test?)")
        if self._mic_running and not self._mic_enabled():
            self._mic_running = False
        if not self._mic_running:
            self._start_mic()   # Vorlauf-Aufnahme nur beim (seltenen) Neustart des Mikrofons
        try:
            await self._record_async(self._buf)
        except OSError:
            self._stop_mic()
            self._start_mic()
            await self._record_async(self._buf)
        finally:
            if self.restart_each:
                self._stop_mic()
        return self._after_record()

    def _after_record(self):
        samples = self._buf
        if not self._warned_zero and not any(samples):
            # Einmaliger Hinweis statt Log-Spam bei jedem Read.
            self._warned_zero = True
            print("LocalMicSource: M5.Mic.record() liefert Stille (nur Nullen) - "
                  "versuche automatisch die andere Betriebsart (siehe read()). "
                  "Zum Prüfen: mic_test_tab5.py ausführen.")

        return samples

    GOERTZEL_N = 512      # Samples für die Bänder
    _coeff_cache = None

    def _goertzel_int(self, samples, target_freq, mean_i):
        """Goertzel in Ganzzahl-Arithmetik: Samples um 3 Bit verkleinert
        (|x| <= 4096), Koeffizient in Q8 - die Zwischenwerte bleiben bei
        normalen Pegeln unter 2^30 und damit "kleine" Ganzzahlen, für die
        MicroPython keinen Speicher anfordern muss (nur bei sehr lauten,
        tiefen Tönen kurz größer - dann weiterhin richtig, nur langsamer).
        Die Gleitkomma-Variante erzeugte pro
        Band und Sample mehrere neue float-Objekte -> viel Garbage und
        lange Speicherbereinigungen. Ergebnis auf derselben Skala wie
        _goertzel_magnitude()."""
        n = min(self.GOERTZEL_N, len(samples))
        cache = self._coeff_cache
        if cache is None or cache[0] != n:
            cache = self._coeff_cache = (n, {})
        coeffs = cache[1]
        c = coeffs.get(target_freq)
        if c is None:
            k = int(0.5 + (n * target_freq) / self.sample_rate)
            c = coeffs[target_freq] = int(round(2 * math.cos(2 * math.pi * k / n) * 256))
        s1 = 0
        s2 = 0
        for i in range(n):
            s0 = ((samples[i] - mean_i) >> 3) + ((c * s1) >> 8) - s2
            s2 = s1
            s1 = s0
        power = s2 * s2 + s1 * s1 - ((c * s1) >> 8) * s2
        # zurück auf die ursprüngliche Skala (x8) und wie bisher / n
        return math.sqrt(max(power, 0)) * 8 / n

    def _goertzel_magnitude(self, samples, target_freq):
        n = len(samples)
        k = int(0.5 + (n * target_freq) / self.sample_rate)
        omega = (2 * math.pi * k) / n
        coeff = 2 * math.cos(omega)
        s_prev = 0.0
        s_prev2 = 0.0
        for s in samples:
            s0 = s + coeff * s_prev - s_prev2
            s_prev2 = s_prev
            s_prev = s0
        power = s_prev2 * s_prev2 + s_prev * s_prev - coeff * s_prev * s_prev2
        return math.sqrt(max(power, 0)) / n

    def _db_scaled(self, magnitude):
        db = 20 * math.log10(magnitude / self.REFERENCE_RMS) if magnitude > 0 else -100.0
        return max(0, min(100, db + 60))

    # Nach so vielen stillen Fenstern hintereinander liefert das Mikrofon
    # offenbar nichts (bekannter Firmware-Bug) - dann nur noch alle
    # SILENT_RETRY_S Sekunden neu versuchen statt bei JEDEM Zyklus (jede
    # Aufnahme blockiert bis zu 0,5s den Hauptthread).
    SILENT_LIMIT = 3          # stille Fenster hintereinander, bevor die Betriebsart wechselt
    SILENT_RETRY_S = 60       # danach nur noch alle 60 s versuchen

    def read(self):
        pre = self._precheck()
        if pre is not None:
            return pre
        try:
            samples = self._read_samples()
        except Exception as e:
            return MicReading(ok=False, msg=str(e))
        return self._evaluate(samples)

    # Bänder in dB für /api/data (FFT, sensors/noise_bands.py) höchstens so
    # oft - die FFT in reinem MicroPython ist teuer (Messung: mehrere 100 ms).
    BANDS_DB_INTERVAL_MS = 10000

    async def read_async(self, max_age_ms=0):
        """Wie read(), aber ohne den Hauptthread lange zu blockieren:
        - die Aufnahme wartet mit await (siehe _record_async),
        - die Frequenzbänder werden Band für Band mit kurzen Pausen berechnet,
        - die FFT-Bänder (/api/data) nur alle BANDS_DB_INTERVAL_MS, ebenfalls
          in Häppchen.
        max_age_ms > 0: eine höchstens so alte Messung (z.B. vom Lärmpegel-
        Takt) wiederverwenden statt erneut aufzunehmen.
        Mehrere Tasks dürfen das gleichzeitig aufrufen - ein Lock sorgt dafür,
        dass nie zwei Aufnahmen in denselben Puffer laufen."""
        if _asyncio is None:
            return self.read()
        if (max_age_ms and self._last_reading is not None and self._last_ms is not None
                and _ticks_diff(_ticks_ms(), self._last_ms) <= max_age_ms):
            return self._last_reading
        if self._lock is None:
            self._lock = _asyncio.Lock()
        async with self._lock:
            pre = self._precheck()
            if pre is not None:
                return pre
            try:
                samples = await self._read_samples_async()
            except Exception as e:
                return MicReading(ok=False, msg=str(e))
            t0 = _ticks_ms()
            reading = self._evaluate(samples, with_bands=False)
            self._perf("Mikrofon: Pegel berechnen", t0)
            if not reading.ok:
                return reading
            if self._bands_needed():
                mean_i = int(self._last_mean)
                bands = []
                for f in self.EQ_BANDS_HZ:
                    t0 = _ticks_ms()
                    bands.append(round(self._db_scaled(self._goertzel_int(samples, f, mean_i)), 1))
                    self._perf("Mikrofon: Equalizer-Band", t0)
                    await _asyncio.sleep_ms(0)   # nach jedem Band andere Tasks ranlassen
                reading.bands = bands
            if self.band_analyzer is not None and (
                    self._bands_db_ms is None
                    or _ticks_diff(_ticks_ms(), self._bands_db_ms) >= self.BANDS_DB_INTERVAL_MS):
                self._bands_db_ms = _ticks_ms()
                try:
                    copy = array.array("h", samples)   # Puffer wird von der nächsten Aufnahme überschrieben
                    self._last_bands_db = await self.band_analyzer.analyse_async(copy, self.cal_offset_db)
                    reading.bands_db = self._last_bands_db
                except Exception as e:
                    print("Frequenzbänder (dB) fehlgeschlagen:", e)
            self._last_reading = reading
            self._last_ms = _ticks_ms()
            return reading

    def _precheck(self):
        if self.skip_if is not None:
            try:
                if self.skip_if():
                    return MicReading(ok=False, msg="Alarmton aktiv")
            except Exception:
                pass
        # Erst wenn BEIDE Betriebsarten (dauerhaft an / pro Messung neu
        # starten) nur Stille geliefert haben, seltener versuchen.
        if (self._silent_streak >= self.SILENT_LIMIT and self._mode_switches >= 2
                and self._last_attempt_ms is not None):
            if _ticks_diff(_ticks_ms(), self._last_attempt_ms) < self.SILENT_RETRY_S * 1000:
                return MicReading(ok=False, msg="Mikrofon liefert nur Stille")
        self._last_attempt_ms = _ticks_ms()
        return None

    def _evaluate(self, samples, with_bands=True):
        if not samples:
            return MicReading(ok=False, msg="keine Samples gelesen")

        # Komplett stilles Fenster (alle Samples 0) = kein echtes Mikrofonsignal
        # (bekannter Firmware-Bug, siehe _read_samples()). Frueher wurde daraus
        # db=0 mit ok=True ("leise") plus 12 sinnlose Goertzel-Durchlaeufe.
        if not any(samples):
            self._silent_streak += 1
            if self._silent_streak >= self.SILENT_LIMIT and self._mode_switches < 2:
                # Andere Betriebsart probieren (dauerhaft an <-> pro Messung neu)
                self._stop_mic()
                self.restart_each = not self.restart_each
                self._mode_switches += 1
                self._silent_streak = 0
                print("LocalMicSource: Stille - wechsle auf Betriebsart %s"
                      % ("'pro Messung neu starten'" if self.restart_each else "'dauerhaft an'"))
            return MicReading(ok=False, msg="Mikrofon liefert nur Stille")
        if self._silent_streak or self._mode_switches:
            if self._mode_switches:
                print("LocalMicSource: Mikrofon liefert Werte (Betriebsart %s)"
                      % ("'pro Messung neu starten'" if self.restart_each else "'dauerhaft an'"))
                self._mode_switches = 0  # funktionierende Betriebsart beibehalten
        self._silent_streak = 0

        # PERFORMANCE: ein Durchlauf statt drei (Mittelwert, RMS, Spitze)
        n = len(samples)
        total = 0
        sq = 0.0
        lo = 32767
        hi = -32768
        for v in samples:
            total += v
            sq += v * v
            if v < lo:
                lo = v
            if v > hi:
                hi = v
        mean = total / n
        rms = math.sqrt(max(sq / n - mean * mean, 0.0))
        peak = max(hi - mean, mean - lo)
        # Gesamtpegel als grober dB-Schätzwert (siehe CAL_OFFSET_DB)
        dbfs = 20 * math.log10(rms / 32768.0) if rms > 0 else -120.0
        db_scaled = round(max(20.0, min(120.0, dbfs + self.cal_offset_db)), 1)

        # Frequenzbänder nur, wenn ein Widget sie gerade anzeigt (teuerster
        # Teil der Auswertung) - und dann in Ganzzahl-Rechnung (siehe
        # _goertzel_int), ohne Gleitkomma-Objekte je Schritt.
        self._last_mean = mean
        bands = []
        if with_bands and self._bands_needed():
            mean_i = int(mean)
            bands = [
                round(self._db_scaled(self._goertzel_int(samples, f, mean_i)), 1)
                for f in self.EQ_BANDS_HZ
            ]
        # Bänder in dB (/api/data) werden in read_async() zeitversetzt und in
        # Häppchen berechnet - hier nur den letzten Stand mitgeben.
        return MicReading(rms=rms, db=db_scaled, peak=peak, bands=bands, ok=True,
                          bands_db=self._last_bands_db,
                          band_hz=self.band_analyzer.band_hz if self.band_analyzer else None)

    def _perf(self, name, t0):
        if self.perf_add is not None:
            try:
                self.perf_add(name, t0)
            except Exception:
                pass

    def _bands_needed(self):
        want = self.bands_wanted
        return want is None or want()
