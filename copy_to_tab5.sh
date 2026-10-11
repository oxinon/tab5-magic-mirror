#!/bin/sh
# Frueher: Web-Dateien einzeln kopieren. Jetzt erledigt das deploy.sh
# (automatisch ALLE Dateien in static/). Dieses Skript bleibt nur, damit
# alte Gewohnheiten weiter funktionieren:
#   bash copy_to_tab5.sh [PORT]   ==   sh deploy.sh [PORT] --web
# Alles auf einmal (Code + Web-Dateien + Aufraeumen): sh deploy.sh [PORT]
exec sh "$(dirname "$0")/deploy.sh" "${1:-/dev/ttyACM1}" --web
