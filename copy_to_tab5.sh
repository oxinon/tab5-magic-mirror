#!/bin/bash
# Kopiert alle Projektdateien auf die Tab5 - nutzt überall "resume",
# damit kein Reset ausgelöst wird (der würde den bekannten Launcher-Crash
# auf der aktuellen Firmware wieder auslösen).
#
# WICHTIG: Vor dem Ausführen muss das Gerät bereits in einem stabilen
# Zustand sein (z.B. per "mpremote connect $PORT" + Strg-C abgefangen,
# dann mit Strg-] sauber verlassen - siehe Chat-Verlauf).
#
# Aufruf: bash copy_to_tab5.sh [PORT]
# Beispiel: bash copy_to_tab5.sh /dev/ttyACM1

set -e  # bei einem echten Fehler abbrechen, statt stumm weiterzumachen

PORT="${1:-/dev/ttyACM1}"
MP="mpremote connect $PORT resume"


echo ">>> static web/ kopieren"
$MP cp static/style.css :static/style.css
$MP cp static/logo-dark.png :static/logo-dark.png
$MP cp static/logo-light.png :static/logo-light.png
$MP cp static/start.js :static/start.js
$MP cp static/sensors.js :static/sensors.js
$MP cp static/dashboard.js :static/dashboard.js
$MP cp static/switches.js :static/switches.js
$MP cp static/system.js :static/system.js
$MP cp static/csrf.js :static/csrf.js
$MP cp static/notes.js :static/notes.js


echo ">>> Fertig! Alle Dateien kopiert."
