"""
Luftsensor des Tab5:
  - LocalBME688Source:   liest ein direkt am Tab5 per I2C angeschlossenes
                         BME688 aus (Grove-Port), über denselben Treiber
                         und dieselbe IAQ-Logik wie das T-Display-S3-
                         Projekt (siehe sensors/bme680_driver.py,
                         sensors/iaq_tracker.py) - beide Projekte
                         verhalten sich damit identisch.

SensorManager reicht die Messung an Screens/Tasks weiter.
"""

import time

# time.ticks_ms()/ticks_diff() sind MicroPython-spezifisch - siehe
# sensors/accelerometer.py für die ausführliche Begründung dieses Fallbacks.
try:
    _ticks_ms = time.ticks_ms
    _ticks_diff = time.ticks_diff
except AttributeError:
    def _ticks_ms():
        return int(time.time() * 1000)

    def _ticks_diff(a, b):
        return a - b

try:
    from sensors.bme680_driver import BME680_I2C
except ImportError:
    # bme680_driver.py nutzt `micropython`/`ubinascii` - auf dem Desktop
    # (z.B. tools/sim_test.py) nicht vorhanden. LocalBME688Source bleibt
    # trotzdem importierbar; is_available() liefert dann ehrlich False,
    # außer ein Test-Double überschreibt is_available()/_read_raw() selbst
    # (siehe tools/sim_test.py::FakeAirSource).
    BME680_I2C = None

from sensors.iaq_tracker import IAQTracker

BME688_I2C_ADDR = 0x77  # oder 0x76, je nach SDO-Pin - beim Anschluss prüfen


class SensorReading:
    def __init__(self, temp_c=None, humidity=None, pressure_hpa=None,
                 gas_ohm=None, iaq_score=None, iaq_confidence=None,
                 source="unknown", ok=True, msg=None):
        self.temp_c = temp_c
        self.humidity = humidity
        self.pressure_hpa = pressure_hpa
        self.gas_ohm = gas_ohm
        self.iaq_score = iaq_score
        self.iaq_confidence = iaq_confidence
        self.source = source  # "local"
        self.ok = ok
        self.msg = msg

    def as_dict(self):
        return {
            "temp_c": self.temp_c,
            "humidity": self.humidity,
            "pressure_hpa": self.pressure_hpa,
            "gas_ohm": self.gas_ohm,
            "iaq_score": self.iaq_score,
            "source": self.source,
        }

    def to_json(self):
        """Für die Web-UI (/api/status) - anders als as_dict() auch mit
        ok/msg/confidence, damit der Browser Fehler-/Kalibrierungszustände anzeigen kann."""
        d = self.as_dict()
        d["ok"] = self.ok
        d["msg"] = self.msg
        d["iaq_confidence"] = self.iaq_confidence
        return d


class LocalBME688Source:
    """
    Liest ein direkt am Tab5-Grove-Port (I2C) angeschlossenes BME688 über
    denselben Treiber (bme680_driver.BME680_I2C) und dieselbe IAQ-Logik
    (iaq_tracker.IAQTracker) wie das T-Display-S3-Projekt.

    sample_interval_s MUSS zum tatsächlichen Poll-Takt passen (config.json
    "room_sensor.poll_interval_s"), sonst stimmen die Zeitkonstanten der
    IAQTracker-Baseline nicht.
    """

    RECHECK_INTERVAL_MS = 30000  # siehe accelerometer.py::LocalAccelSource für Begründung

    def __init__(self, i2c=None, addr=BME688_I2C_ADDR, iaq_cfg=None,
                 sample_interval_s=30.0, offsets=None):
        self.i2c = i2c
        self.addr = addr
        self._driver = None
        self._init_error = None
        self._last_scan_ms = None
        self._available_cached = False
        # AUDIT-FIX 2.0 (Verdacht: "Lokal" liefert dauerhaft ok=False, ohne
        # dass main.py/local_sensor_log_task() je eine Exception meldet -
        # genau das Bild, das entsteht, wenn is_available() den Sensor
        # unter der angenommenen Adresse schlicht nicht findet). Der
        # Modul-Kommentar zu BME688_I2C_ADDR sagt es selbst: "0x77 oder
        # 0x76, je nach SDO-Pin - beim Anschluss prüfen" - dieses Prüfen
        # ist bisher nie passiert, `addr` wird beim Aufruf in main.py nicht
        # gesetzt, bleibt also immer beim Default 0x77. Jetzt wird bei
        # jedem (durch RECHECK_INTERVAL_MS gedrosselten) Scan zusätzlich
        # die jeweils ANDERE Standardadresse probiert, falls die erste
        # nicht antwortet - kostet im Erfolgsfall nichts extra (die
        # richtige Adresse wird gefunden und in self.addr übernommen,
        # danach probiert is_available() nur noch die), und im
        # "wirklich nicht angeschlossen"-Fall nur einen zusätzlichen
        # I2C-Zugriff alle RECHECK_INTERVAL_MS (30s) - kein spürbarer Preis.
        self._addr_candidates = [addr] + [a for a in (0x76, 0x77) if a != addr]
        # Korrekturfaktoren wie im Core2-Referenzprojekt (dort
        # config.py "offsets": {"temp_bme680", "humidity", "pressure"}) -
        # additiv auf den Rohwert angewendet, siehe read() unten. Bewusst
        # ein MUTABLES Dict statt Kopie: web_server.py aktualisiert es bei
        # jedem Speichern direkt in-place (siehe main.py-Wiring), damit
        # eine neue Kalibrierung sofort beim nächsten read() wirkt, ohne
        # dass main.py diesen Sensor-Quellen-Objekt neu bauen müsste.
        self.offsets = offsets if offsets is not None else {}
        # Letzter gültiger IAQ-Wert - wird weiter angezeigt, wenn eine
        # einzelne Gasmessung ungültig ist (siehe read()).
        self._last_iaq = None
        self._gas_invalid_logged_ms = None

        iaq_cfg = iaq_cfg or {}
        self.iaq_tracker = IAQTracker(
            mode=iaq_cfg.get("baseline_mode", "fixed"),
            hum_baseline=iaq_cfg.get("hum_baseline", 40.0),
            hum_weight=iaq_cfg.get("hum_weight", 0.25),
            burn_in_readings=iaq_cfg.get("burn_in_readings", 10),
            tau_up_h=iaq_cfg.get("tau_up_h", 1.0),
            tau_down_h=iaq_cfg.get("tau_down_h", 24.0),
            sample_interval_s=sample_interval_s,
        )
        # Gespeicherte Baseline aus einem frueheren Lauf uebernehmen (hoechstens
        # 7 Tage alt; ist die Uhr noch nicht gestellt, wird sie akzeptiert).
        saved = iaq_cfg.get("saved_baseline") or 0
        if saved:
            age_s = time.time() - (iaq_cfg.get("saved_at") or 0)
            if age_s < 0 or age_s < 7 * 86400:
                if self.iaq_tracker.load_state(saved):
                    print("IAQ: gespeicherte Baseline %.0f Ohm uebernommen" % float(saved))

    def is_available(self):
        # Scan-Ergebnis zwischenspeichern statt bei jedem Poll neu zu
        # scannen - siehe accelerometer.py::LocalAccelSource.is_available()
        # für die ausführliche Begründung (verhindert Timeout-Spam +
        # blockierte asyncio-Schleife).
        if self.i2c is None or BME680_I2C is None:
            self._available_cached = False
            return False

        now = _ticks_ms()
        if self._last_scan_ms is not None and \
                _ticks_diff(now, self._last_scan_ms) < self.RECHECK_INTERVAL_MS:
            return self._available_cached

        self._last_scan_ms = now

        # AUDIT-FIX 2.0 (siehe __init__-Kommentar zu _addr_candidates) -
        # solange noch kein Treiber steht, ALLE bekannten Adressen probieren
        # (0x77 zuerst, dann 0x76, bzw. umgekehrt falls addr=0x76 übergeben
        # wurde) statt blind bei self.addr zu bleiben. Sobald eine Adresse
        # antwortet, wird sie als self.addr übernommen - ab dann verhält
        # sich alles wie vorher (nur noch EIN writeto() pro Scan).
        candidates = [self.addr] if self._driver is not None else self._addr_candidates
        found_addr = None
        for addr in candidates:
            try:
                # writeto() mit leerem Payload statt scan() - siehe
                # accelerometer.py::LocalAccelSource.is_available() für die
                # ausführliche Begründung (nur 1 Adresse statt ~112).
                self.i2c.writeto(addr, b"")
                found_addr = addr
                break
            except OSError:
                continue
            except Exception:
                continue

        if found_addr is None:
            self._available_cached = False
            return False
        if found_addr != self.addr:
            print("LocalBME688Source: Sensor unter I2C-Adresse 0x%02x gefunden "
                  "(nicht der angenommene Default) - uebernehme diese Adresse." % found_addr)
            self.addr = found_addr

        if self._driver is None and self._init_error is None:
            try:
                self._driver = BME680_I2C(self.i2c, address=self.addr)
            except Exception as e:
                self._init_error = str(e)
                self._available_cached = False
                return False
        self._available_cached = self._driver is not None
        return self._available_cached

    def _read_raw(self):
        # Eine einzige Messung statt vier (siehe bme680_driver.read_all()).
        read_all = getattr(self._driver, "read_all", None)
        if read_all is not None:
            return read_all()
        t = self._driver.temperature
        p = self._driver.pressure
        h = self._driver.humidity
        gas = self._driver.gas
        return t, p, h, gas

    def read(self):
        if not self.is_available():
            return SensorReading(source="local", ok=False,
                                  msg=self._init_error or "BME688 nicht am I2C-Bus gefunden")
        try:
            t, p, h, gas = self._read_raw()
        except Exception as e:
            return SensorReading(source="local", ok=False, msg=str(e))

        # Korrekturfaktoren additiv anwenden (siehe __init__-Docstring) -
        # NACH dem Rohwert-Lesen, aber VOR der IAQ-Berechnung, damit ein
        # korrigierter Feuchte-Wert auch in die IAQ-Baseline einfließt.
        if t is not None:
            t += self.offsets.get("temp_c", 0.0)
        if h is not None:
            h += self.offsets.get("humidity", 0.0)
        if p is not None:
            p += self.offsets.get("pressure_hpa", 0.0)
        if t is None and h is None and p is None:
            return SensorReading(source="local", ok=False, msg="BME688 lieferte keine Messwerte")

        # BUGFIX (Log: "TypeError: unsupported types for __lt__: 'NoneType',
        # 'int'" in iaq_tracker.update()): der Treiber liefert gas=None, wenn
        # eine einzelne Gasmessung ungültig ist (Heizplatte nicht stabil /
        # Messung nicht fertig). Das riss bisher die KOMPLETTE Messung mit -
        # local_sensor_log_task() übersprang den Zyklus, Temperatur/Feuchte/
        # Druck kamen nicht mehr in den Verlauf und die Diagramme blieben
        # stehen. Jetzt: ungültige Gasmessung -> IAQ-Berechnung für diesen
        # einen Zyklus auslassen (letzter IAQ-Wert bleibt stehen), alle
        # anderen Werte laufen normal weiter.
        iaq = self._last_iaq
        if gas is not None and h is not None:
            try:
                iaq = self.iaq_tracker.update(gas, h)
                self._last_iaq = iaq
            except Exception as e:
                print("LocalBME688Source: IAQ-Berechnung übersprungen:", e)
        else:
            now = _ticks_ms()
            if self._gas_invalid_logged_ms is None or _ticks_diff(now, self._gas_invalid_logged_ms) >= 300000:
                self._gas_invalid_logged_ms = now
                print("LocalBME688Source: ungültige Gasmessung (gas=None) - IAQ bleibt beim letzten Wert, "
                      "Temperatur/Feuchte/Druck laufen weiter (Meldung max. alle 5 min)")
        return SensorReading(
            temp_c=t, humidity=h, pressure_hpa=p, gas_ohm=gas,
            iaq_score=iaq, iaq_confidence=self.iaq_tracker.confidence(),
            source="local", ok=True,
            msg="Baseline wird noch kalibriert..." if iaq is None else None,
        )


class SensorManager:
    """Liefert die Messung des eigenen BME688 (Tab5, Grove-Port). Die frühere
    Fernquelle (T-Display-S3 über den Magic-Mirror-Proxy) und die Sensor-Modi
    sind entfernt; Screens sprechen weiterhin nur mit dem Manager."""

    def __init__(self, local_source, history=None):
        self.local = local_source
        self.history = history

    def read(self):
        reading = self.local.read()
        if reading.ok and self.history is not None:
            self.history.add(reading.as_dict())
        return reading

    def read_all(self):
        return {"local": self.local.read()}
