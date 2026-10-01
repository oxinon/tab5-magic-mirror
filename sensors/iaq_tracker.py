"""
IAQ-Berechnung (Luftqualitäts-Score aus Gaswiderstand + Luftfeuchte),
1:1 übernommen aus main.py der T-Display-S3-Umweltstation (dort:
`IAQTracker`) - damit beide Projekte sich identisch verhalten und die
gleichen config.json-Begriffe ("baseline_mode", "burn_in_readings",
"tau_up_h", "tau_down_h", "hum_baseline", "hum_weight") verwenden.

Reines Python ohne Hardware-Abhängigkeit - deshalb komplett ohne Tab5
testbar (siehe tools/sim_test.py).

Zwei Baseline-Modi:
  "fixed"   - klassisch: sammelt einmalig burn_in_readings Gas-Messungen
              nach dem Boot, mittelt die obere Hälfte davon, und nutzt das
              danach dauerhaft als "gute Luft"-Referenz.
  "rolling" - die Baseline passt sich weiter an: steigt schnell, wenn
              sauberere Luft gemessen wird (tau_up_h), und "vergisst"
              alte gute Luft langsam wieder (tau_down_h) - ähnlich wie
              Boschs eigenes BSEC seine Baseline laufend neu lernt, und
              verzeiht eine unglückliche erste Kalibrierung.

Beide Modi durchlaufen jetzt dieselbe Burn-in-Phase, bevor überhaupt eine
Baseline gesetzt wird (Audit-Fix): vorher startete "rolling" die Baseline
mit einem EINZELNEN Rohwert - passierte die allererste Messung zufällig in
ungewöhnlich sauberer Luft (z.B. Boot direkt nach dem Lüften), wurde die
Baseline künstlich zu hoch gesetzt und drückte den Score für bis zu
tau_down_h Stunden (Standard 24h) künstlich nach unten. Jetzt wird auch im
"rolling"-Modus die Baseline aus dem Mittel der oberen Hälfte von
burn_in_readings Messungen gestartet (wie bei "fixed"), erst danach läuft
die EMA-Nachführung (alpha_up/alpha_down).
"""


class IAQTracker:
    # Plausibler Bereich fuer eine Gas-Baseline in Ohm (BME688: typisch 10 kOhm-1 MOhm)
    BASELINE_MIN_OHM = 1000
    BASELINE_MAX_OHM = 50000000

    def __init__(self, mode="fixed", hum_baseline=40.0, hum_weight=0.25,
                 burn_in_readings=10, tau_up_h=1.0, tau_down_h=24.0,
                 sample_interval_s=30.0):
        self.mode = mode
        self.hum_baseline = hum_baseline
        self.hum_weight = hum_weight
        self.burn_in_readings = burn_in_readings
        self.sample_interval_s = sample_interval_s

        tau_up_s = tau_up_h * 3600.0
        tau_down_s = tau_down_h * 3600.0
        self.alpha_up = sample_interval_s / (tau_up_s + sample_interval_s)
        self.alpha_down = sample_interval_s / (tau_down_s + sample_interval_s)
        # Anzahl Messungen, die "ein volles Gedächtnisfenster" darstellen -
        # für die Kalibrierungs-Konfidenz in Prozent.
        self.confidence_target = max(1, int(tau_down_s / sample_interval_s))

        self.gas_readings = []
        self.gas_baseline = None
        self.readings_count = 0

    def _is_plausible_baseline(self, value):
        return self.BASELINE_MIN_OHM < value < self.BASELINE_MAX_OHM

    def load_state(self, baseline_ohm):
        """Gespeicherte Baseline uebernehmen (nach einem Neustart), damit nicht jedes
        Mal 10 neue Messungen (ca. 200s, ggf. in verbrauchter Luft) noetig sind.
        Unplausible Werte werden ignoriert. Gibt True zurueck, wenn uebernommen."""
        try:
            value = float(baseline_ohm)
        except (TypeError, ValueError):
            return False
        if not self._is_plausible_baseline(value):
            return False
        self.gas_baseline = value
        self.gas_readings = []
        if self.mode == "rolling":
            # Baseline stammt aus einem frueheren, bereits eingeschwungenen
            # Lauf - nicht wieder bei ~0% Konfidenz starten (Audit-Fix: vorher
            # wurde readings_count nur auf burn_in_readings gesetzt, wodurch
            # confidence() im rolling-Modus direkt nach dem Boot faelschlich
            # eine sehr niedrige Konfidenz anzeigte, obwohl die geladene
            # Baseline vertrauenswuerdig ist).
            self.readings_count = max(self.readings_count, self.confidence_target)
        else:
            self.readings_count = max(self.readings_count, self.burn_in_readings)
        return True

    def reset(self):
        """Kalibrierung manuell neu starten (z.B. nach dem Lüften des Raums)."""
        self.gas_readings = []
        self.gas_baseline = None
        self.readings_count = 0

    def update(self, gas_ohm, humidity):
        self.readings_count += 1

        if self.gas_baseline is None:
            # Burn-in-Phase - gilt jetzt fuer BEIDE Modi (Audit-Fix Punkt 2):
            # sammelt Rohmessungen und startet die Baseline aus dem Mittel
            # der oberen Haelfte davon, statt (wie frueher im rolling-Modus)
            # aus einem einzelnen, potenziell ungluecklich getroffenen
            # Rohwert.
            self.gas_readings.append(gas_ohm)
            if len(self.gas_readings) < self.burn_in_readings:
                return None
            sorted_vals = sorted(self.gas_readings)
            top_half = sorted_vals[len(sorted_vals) // 2:]
            candidate = sum(top_half) / len(top_half)
            self.gas_readings = []
            # Audit-Fix Punkt 3: dieselbe Plausibilitaetspruefung wie in
            # load_state() auch beim erstmaligen Setzen anwenden - ein
            # Sensor-Ausreisser/Startup-Glitch (z.B. Gaswiderstand nahe 0,
            # bevor der BME680-Heizer eingeschwungen ist) soll nicht
            # unbemerkt als Baseline einfrieren. Bei einem unplausiblen
            # Mittelwert wird das Burn-in-Fenster einfach neu gesammelt.
            if self._is_plausible_baseline(candidate):
                self.gas_baseline = candidate
            return None

        if self.mode == "rolling":
            if gas_ohm > self.gas_baseline:
                self.gas_baseline += self.alpha_up * (gas_ohm - self.gas_baseline)
            else:
                self.gas_baseline += self.alpha_down * (gas_ohm - self.gas_baseline)

        if not self.gas_baseline or self.gas_baseline <= 0:
            return None  # ungueltige Baseline - keine Division durch 0

        hum_offset = humidity - self.hum_baseline
        hum_weight_pct = self.hum_weight * 100
        if hum_offset > 0:
            hum_score = (100 - self.hum_baseline - hum_offset) / (100 - self.hum_baseline) * hum_weight_pct
        else:
            hum_score = (self.hum_baseline + hum_offset) / self.hum_baseline * hum_weight_pct
        hum_score = max(0.0, min(hum_score, hum_weight_pct))

        gas_weight_pct = 100 - hum_weight_pct
        if gas_ohm >= self.gas_baseline:
            gas_score = gas_weight_pct
        else:
            gas_score = (gas_ohm / self.gas_baseline) * gas_weight_pct
        gas_score = max(0.0, min(gas_score, gas_weight_pct))

        return round(hum_score + gas_score, 1)

    def confidence(self):
        """Grobe 0-100%-Angabe, wie vertrauenswürdig die aktuelle Baseline ist."""
        if self.mode == "fixed":
            if self.gas_baseline is not None:
                return 100.0
            return round(100.0 * len(self.gas_readings) / self.burn_in_readings, 1)
        else:
            return round(100.0 * min(self.readings_count, self.confidence_target) / self.confidence_target, 1)
