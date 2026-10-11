"""
Mikrofon-Test für das M5Stack Tab5 (UIFlow2 / MicroPython).

Das Tab5 hat KEIN einfaches PDM-Mikrofon wie der Core2, sondern zwei
MEMS-Mikrofone an einem ES7210-Audio-ADC (I2S, gemeinsamer Takt mit dem
ES8388-Codec des Lautsprechers). M5.begin() richtet das normalerweise
selbst ein - eigene Pin-Angaben (z.B. die Core2-Pins 34/0 aus
noise_meter.py) würden die Tab5-Konfiguration kaputt machen.

Dieses Skript prüft der Reihe nach:
  1. die aktuelle Mic-Konfiguration nach M5.begin()
  2. Aufnahmen mit verschiedenen Einstellungen (Mono/Stereo, Abtastrate)
  3. verschiedene Verstärkungen ("magnification")
  4. ob das Mikrofon dauerhaft laufen kann oder pro Messung neu
     gestartet werden muss
und gibt pro Messung Min/Max, Anteil Nullwerte, RMS und dBFS aus.

WICHTIG: das Dashboard-Programm vorher stoppen (Strg+C in mpremote),
sonst greifen zwei Programme gleichzeitig auf das Mikrofon zu.

Benutzung:
    mpremote connect /dev/ttyACM1 run mic_test_tab5.py

Während der Messungen abwechselnd leise sein und laut sprechen/klatschen -
bei einem funktionierenden Mikrofon ändern sich RMS/dBFS deutlich.
"""

import time
import math
import array

import M5

N = 1024            # Samples pro Messung
ROUNDS = 6          # Messungen pro Einstellung


def stats(buf, n):
    mn = 32767
    mx = -32768
    zeros = 0
    sq = 0
    for i in range(n):
        v = buf[i]
        if v < mn:
            mn = v
        if v > mx:
            mx = v
        if v == 0:
            zeros += 1
        sq += v * v
    rms = math.sqrt(sq / n) if n else 0
    dbfs = 20 * math.log10(rms / 32768) if rms > 0 else -120.0
    return mn, mx, zeros * 100 // n, rms, dbfs


def record_once(buf, rate, stereo):
    ok = M5.Mic.record(buf, rate, stereo)
    if ok is False:
        return False
    t0 = time.ticks_ms()
    while M5.Mic.isRecording():
        if time.ticks_diff(time.ticks_ms(), t0) > 2000:
            print("    !! Timeout: isRecording() endet nicht")
            return False
        time.sleep_ms(5)
    return True


def dump_config(title):
    print(title)
    for key in ("pin_data_in", "pin_bck", "pin_mck", "pin_ws", "sample_rate", "stereo",
                "magnification", "over_sampling", "noise_filter_level", "use_adc",
                "i2s_port", "dma_buf_len", "dma_buf_count"):
        try:
            val = M5.Mic.config(key)
        except Exception as e:
            val = "<Fehler: %s>" % e
        print("  %-20s = %s" % (key, val))


def run_series(label, rate, stereo, restart_each=False):
    n = N * 2 if stereo else N
    buf = array.array("h", [0] * n)
    print("\n--- %s (rate=%d, stereo=%s, neu starten pro Messung=%s) ---"
          % (label, rate, stereo, restart_each))
    for r in range(ROUNDS):
        if restart_each:
            M5.Mic.end()
            M5.Mic.begin()
        if not record_once(buf, rate, stereo):
            print("  #%d: record() fehlgeschlagen" % (r + 1))
            continue
        if stereo:
            # MicroPython kann Arrays nicht mit Schrittweite slicen -> von Hand trennen
            half = n // 2
            left = array.array("h", [0] * half)
            right = array.array("h", [0] * half)
            for i in range(half):
                left[i] = buf[2 * i]
                right[i] = buf[2 * i + 1]
            l = stats(left, half)
            rr = stats(right, half)
            print("  #%d  L: min %6d max %6d null %3d%% rms %7.1f %6.1f dBFS | "
                  "R: min %6d max %6d null %3d%% rms %7.1f %6.1f dBFS"
                  % ((r + 1,) + l + rr))
        else:
            s = stats(buf, n)
            print("  #%d  min %6d  max %6d  null %3d%%  rms %7.1f  %6.1f dBFS" % ((r + 1,) + s))
        time.sleep_ms(400)
        M5.update()


def main():
    M5.begin()
    print("=" * 70)
    print("Tab5 Mikrofon-Test")
    print("=" * 70)

    # Lautsprecher und Mikrofon teilen sich die Audio-Hardware und können
    # laut M5Stack-Doku NICHT gleichzeitig laufen.
    try:
        M5.Speaker.end()
    except Exception as e:
        print("Speaker.end():", e)

    dump_config("\n[1] Mic-Konfiguration nach M5.begin():")

    print("\n[2] Mic.begin() ->", M5.Mic.begin())
    print("    isEnabled ->", getattr(M5.Mic, "isEnabled", lambda: "n/a")())

    print("\nJetzt abwechselnd leise sein und laut sprechen/klatschen ...")
    time.sleep(2)

    run_series("A: Standard, Mono", 16000, False)
    run_series("B: Stereo (beide Mikrofone getrennt)", 16000, True)
    run_series("C: Mono 44.1 kHz", 44100, False)
    run_series("D: Mono, Mic pro Messung neu gestartet", 16000, False, restart_each=True)

    # Verstärkung testen - magnification kann nur bei gestopptem Mic
    # geändert werden.
    try:
        orig_mag = M5.Mic.config("magnification")
    except Exception:
        orig_mag = None
    for mag in (1, 16, 64):
        try:
            M5.Mic.end()
            M5.Mic.config(magnification=mag)
            M5.Mic.begin()
            run_series("E: magnification=%d" % mag, 16000, False)
        except Exception as e:
            print("magnification=%d nicht setzbar: %s" % (mag, e))
    if orig_mag is not None:
        try:
            M5.Mic.end()
            M5.Mic.config(magnification=orig_mag)
        except Exception:
            pass

    M5.Mic.end()
    print("\n" + "=" * 70)
    print("Auswertung:")
    print(" - 'null' ~100% und rms 0 bei ALLEN Varianten: Mikrofon liefert nichts")
    print("   (Treiber/Firmware) -> Log bitte an Claude schicken.")
    print(" - Werte ändern sich beim Sprechen/Klatschen deutlich: Mikrofon ok.")
    print("   Die Variante mit der besten Reaktion bitte merken (A-E).")
    print(" - Nur Stereo-Kanal L oder R reagiert: nur dieser Kanal ist belegt.")
    print(" - Nur Variante D reagiert: Mic muss pro Messung neu gestartet werden.")
    print("=" * 70)


main()
