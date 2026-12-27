# Änderungen: oxinon-Designvorlage, Deutsch/Englisch (Web-UI)

## Design
- Web-UI auf die **oxinon-Designvorlage** umgestellt (gleicher Stand wie dc-monitor, CM4Stack- und Core2-SensorHub):
  Kopfzeile mit Hexagon-Logo, „TAB5 HMI“ bzw. „TAB5 ONLINE“ und Domain, Seitenkopf `.page-head` mit WLAN- und
  Auslastungs-Pille, Hauptcard mit Panels.
- Neue Dateien in `static/` (flach, wie bisher): `layout.css` (Vorlage, ersetzt die alte), `components.css`,
  `i18n.js`, `en.js`, `shell.js`, `icons.js`, `logo.png`.
- Entfernt: `static/layout.js`, `theme-blue.css`, `theme-red.css`, `favicon.png`, `logo-dark.png`, `logo-light.png`,
  Route `/theme.css` und die Karte „Web-Oberfläche“ auf `/system`. Neu: Route `/ui.js` (Hell/Dunkel und Farbschema
  vor dem ersten Zeichnen). `deploy.sh` löscht die alten Dateien auf dem Gerät.
- `static/style.css`: bisherige Variablen zeigen auf die Tokens der Vorlage (Hell/Dunkel und Rot stimmen überall),
  Kopf- und Reiter-Regeln der alten Vorlage entfernt.

## Burger-Menü
- **Einstellungen**: Sprache (nur Deutsch und English, pro Browser), Farbschema Blau/Rot (gilt für alle Geräte,
  `web_ui.color_variant`, gespeichert über `POST /system/web-variant`), Dunkelmodus (pro Browser).
- **Seiten** mit Linien-Icons der Vorlage und Unterzeile (Start, Sensoren, Dashboard, Schalter, Notizen bzw. Kälte,
  System); die aktive Seite ist markiert. Die Reiterleiste unter dem Seitenkopf entfällt – Navigation über das Menü
  wie bei den anderen Geräten.
- **Info**: Alle Daten (JSON), oxinon.com.

## Icons
- Die Emoji-Symbole der Navigation sind durch die Linien-Icons der Vorlage ersetzt (home, thermometer, dashboard,
  plug, document, snowflake, settings, language, palette, braces, globe). Dazu gibt es `icons.js` mit dem ganzen Satz
  (inkl. der ergänzten `screen`, `cpu`, `wave`).

## Deutsch / Englisch
- Ausgangssprache der Web-UI ist Deutsch. Englisch kommt aus `static/en.js` (Schlüssel = deutscher Text) und wird
  im Browser angewendet: Seitentexte, Absätze mit Auszeichnung, Meldungen der Seiten-Skripte (über `t()`), und die
  Texte in den JSON-Antworten des Tab5 (Wörterbuch `S`, z. B. „nicht erreichbar: …“, Kältekreis-Kennzahlen,
  SensorHub-Meldungen). Auf dem Tab5 läuft dafür nichts zusätzlich.
- Unverändert bleiben Nutzer- und Fremdinhalte (News, Notizen, Home Assistant, Orte, Wetterbeschreibung) sowie die
  Maschinenschnittstellen (`/api/all`, `/api/data`).
- Die Sprache des Tab5-Bildschirms (`/system` → Darstellung) bleibt eine eigene Einstellung.

## Tests
- `tests/test_variant.py`: `/ui.js`, Farbschema speichern, Seitenrahmen mit Menü, Design-Dateien, und dass jeder
  `t('…')`-Text der Seiten in `en.js` steht. Angepasst: `test_theme.py`, `test_atom.py`, `test_lgph.py`.
