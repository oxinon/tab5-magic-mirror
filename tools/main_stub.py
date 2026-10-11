# Startskript (main.py auf dem Geraet) - von build_mpy.sh/deploy.sh als
# build_mpy/main.py kopiert. Der eigentliche Code liegt vorkompiliert in
# app.mpy (main.py des Projekts), dieses Skript startet ihn nur.
#
# Einmaliges Aufraeumen: die fruehere Funktion "UIFlow2 starten" (entfernt)
# hat einen Merker /flash/uiflow_modus und im NVS boot_option = 1 gesetzt.
# Ist der Merker noch da, wird beides zurueckgesetzt, damit der Tab5 wieder
# direkt dieses Programm startet.
import os

try:
    os.stat("/flash/uiflow_modus")
    os.remove("/flash/uiflow_modus")
    try:
        import esp32
        nvs = esp32.NVS("uiflow")
        nvs.set_u8("boot_option", 0)
        nvs.commit()
    except Exception:
        pass
except OSError:
    pass

import app  # noqa: E402,F401
