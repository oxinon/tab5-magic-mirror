#!/bin/sh
# tab5-dash (Betriebsarten online + hmi, siehe edition.py) - EIN Skript fuer alles, was aufs Geraet muss:
#   1. Module vorkompilieren (.py -> .mpy, wie build_mpy.sh build)
#   2. .mpy-Dateien + Start-Stub hochladen (alte gleichnamige .py loeschen,
#      sonst gewinnt die .py vor der .mpy)
#   3. Web-Dateien (static/) hochladen - automatisch ALLE Dateien im Ordner
#   4. Dateien loeschen, die es im Projekt nicht mehr gibt (OBSOLETE unten)
# config.json und Logos/Notizen auf dem Geraet werden NICHT angefasst.
#
# Voraussetzung (einmalig):
#   pip install "mpy-cross==1.27.0.post2" mpremote
#
# Vor dem Aufruf das Geraet in einen stabilen Zustand bringen (wie bisher:
# "mpremote connect PORT", Strg-C, dann mit Strg-] verlassen). Alle Aufrufe
# nutzen "resume" (kein Reset - siehe copy_to_tab5.sh).
#
# Benutzung (im Projekt-Hauptordner):
#   sh deploy.sh [PORT]              # alles: bauen, Code, Web-Dateien, aufraeumen
#   sh deploy.sh [PORT] --web        # nur Web-Dateien (static/)
#   sh deploy.sh [PORT] --dry-run    # nur anzeigen, was passieren wuerde
#   Standard-PORT: /dev/ttyACM1
set -e

PORT="/dev/ttyACM1"
WEB_ONLY=""
DRY=""
for arg in "$@"; do
  case "$arg" in
    --web) WEB_ONLY="1" ;;
    --dry-run) DRY="1" ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) PORT="$arg" ;;
  esac
done

ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT="$ROOT/build_mpy"
DEVROOT="/flash"

# Dateien, die frueher aufs Geraet kamen und inzwischen entfernt/verschoben
# sind. Fehlende Dateien werden still uebersprungen.
# (tab5-online und tab5-hmi sind wieder EIN Projekt: beide Teile bleiben auf
# dem Geraet, geladen wird nur der Teil der Betriebsart - nichts davon loeschen.)
OBSOLETE="
screens/magic_mirror.py screens/magic_mirror.mpy
screens/settings.py screens/settings.mpy
mic_test_tab5.py
widgets/quake_indicator.py widgets/quake_indicator.mpy widgets/level_meter.py widgets/level_meter.mpy
widgets/sparkline.py widgets/sparkline.mpy
static/layout.js static/theme-blue.css static/theme-red.css static/favicon.png static/logo-dark.png static/logo-light.png
"

run() { if [ -n "$DRY" ]; then echo "  [dry-run] $*"; else "$@"; fi; }
MP() { run mpremote connect "$PORT" resume "$@"; }

# Mehrere mpremote-Befehle in EINEM Aufruf ("+"-Verkettung) - deutlich
# schneller als ein Verbindungsaufbau pro Datei.
CHAIN=""
chain_add() { if [ -z "$CHAIN" ]; then CHAIN="$*"; else CHAIN="$CHAIN + $*"; fi; }
chain_run() {
  [ -z "$CHAIN" ] && return 0
  # shellcheck disable=SC2086
  if [ -n "$DRY" ]; then echo "  [dry-run] mpremote connect $PORT resume $CHAIN"; else eval "mpremote connect $PORT resume $CHAIN"; fi
  CHAIN=""
}

# Python-Code auf dem Geraet: Dateien loeschen, ohne bei fehlenden abzubrechen
remove_on_device() {
  list=""
  for f in "$@"; do list="$list'$DEVROOT/$f',"; done
  [ -z "$list" ] && return 0
  MP exec "import os
for f in [$list]:
    try:
        os.remove(f); print('geloescht:', f)
    except OSError:
        pass"
}

upload_static() {
  echo ">>> Web-Dateien (static/)"
  MP fs mkdir ":$DEVROOT/static" 2>/dev/null || true
  for f in "$ROOT"/static/*; do
    [ -f "$f" ] || continue
    chain_add fs cp "\"$f\"" ":$DEVROOT/static/$(basename "$f")"
  done
  chain_run
}

if [ -n "$WEB_ONLY" ]; then
  upload_static
  echo "Fertig - Web-Dateien hochgeladen (Browser-Seite neu laden)."
  exit 0
fi

echo ">>> 1. Vorkompilieren"
(cd "$ROOT" && sh build_mpy.sh build)

echo ">>> 2. mpy-Format der Firmware pruefen (erwartet: 'mpy-Format: 6 . 3')"
MP exec "import sys; v=sys.implementation._mpy; print('mpy-Format:', v & 0xff, '.', (v >> 8) & 3)"

echo ">>> 3. Code hochladen"
dirs=$(cd "$OUT" && find . -name '*.mpy' | while read -r f; do dirname "$f"; done | sort -u)
for d in $dirs; do [ "$d" = "." ] || MP fs mkdir ":$DEVROOT/${d#./}" 2>/dev/null || true; done
# alte .py-Varianten der vorkompilierten Module entfernen
pyfiles=$(cd "$OUT" && find . -name '*.mpy' | sed 's#^\./##; s#\.mpy$#.py#' | grep -v '^app\.py$' || true)
# shellcheck disable=SC2086
remove_on_device $pyfiles
for f in $(cd "$OUT" && find . -name '*.mpy' | sort); do
  rel="${f#./}"
  chain_add fs cp "\"$OUT/$rel\"" ":$DEVROOT/$rel"
done
chain_add fs cp "\"$OUT/main.py\"" ":$DEVROOT/main.py"
chain_run

upload_static

echo ">>> 4. Nicht mehr benutzte Dateien entfernen"
# shellcheck disable=SC2086
remove_on_device $OBSOLETE

echo "Fertig. Geraet neu starten (Kabel raus/rein oder 'mpremote connect $PORT reset') und den Boot-Log ansehen."
