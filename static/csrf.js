// CSRF-Schutz (Optimierungs-Backlog Punkt 6, siehe HANDOFF.md) - patcht
// window.fetch() EINMALIG, BEVOR irgendein Seiten-eigenes Skript weiter
// unten seine fetch()-Aufrufe definiert, damit jeder bestehende POST-
// Aufruf in JEDER Seite automatisch den Header mitbekommt, ohne dass an
// den vielen einzelnen fetch()-Stellen selbst etwas geändert werden musste.
// Ausgelagert aus einem Python-String (Optimierungs-Backlog Punkt 5/7,
// siehe HANDOFF.md) - erwartet window.CSRF_TOKEN, gesetzt durch ein
// winziges Inline-Script direkt VOR dieser Datei im HTML (der einzige
// pro Boot wirklich dynamische Wert hier, siehe web_server.py::
// CSRF_TOKEN/_generate_csrf_token()).
// HTML-Escaping fuer ALLES, was per innerHTML eingesetzt wird und aus
// fremder Quelle stammt (RSS-Titel, Kalendertermine, Container-Namen,
// Fehlermeldungen, WLAN-Namen, ...) - sonst kann so ein Inhalt Skripte auf
// dieser Seite ausfuehren (dort ist das CSRF-Token bekannt -> Reboot, WLAN,
// Config aenderbar). Diese Datei wird auf JEDER Seite vor allen anderen
// Skripten geladen, daher steht die Funktion hier.
function escHtml(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// Regelmaessiges Abfragen (Polling) ohne den Tab5 unnoetig zu belasten:
//  - pausiert, solange der Browser-Tab nicht sichtbar ist (Hintergrund-Tabs
//    haben bisher weitergepollt - jede offene Seite = Dauerlast fuer das Geraet),
//  - startet keinen neuen Durchlauf, solange der vorherige noch laeuft (sonst
//    stauen sich Anfragen bei einem langsamen/nicht erreichbaren Geraet),
//  - holt beim Zurueckkehren in den Tab sofort frische Daten.
// fn soll ein Promise zurueckgeben (z.B. das fetch-Ergebnis).
function pollEvery(fn, ms) {
  let running = false;
  function tick() {
    if (document.hidden || running) return;
    running = true;
    Promise.resolve().then(fn).catch(() => {}).then(() => { running = false; });
  }
  setInterval(tick, ms);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(); });
}

const _originalFetch = window.fetch;
window.fetch = function(input, init) {
  init = init || {};
  if ((init.method || 'GET').toUpperCase() === 'POST') {
    init.headers = Object.assign({}, init.headers, {'X-CSRF-Token': window.CSRF_TOKEN});
  }
  return _originalFetch(input, init);
};

// ---------------------------------------------------------------------------
// Kopfzeilen-Status (v5, gemeinsames Design mit dc-monitor/NanoC6):
// zwei Pills oben rechts auf JEDER Seite - WLAN und Auslastung. Status wird
// nie nur über Farbe gezeigt, sondern immer mit Symbol + Text. Bewusst
// selten abgefragt (30 s) und über pollEvery(), also pausiert im
// Hintergrund-Tab - beide Endpunkte sind billig (reine Dict-Ausgabe).
// ---------------------------------------------------------------------------
function setPill(id, kind, icon, text, title) {
  const el = document.getElementById(id);
  if (!el) return;
  el.className = 'pill' + (kind ? ' ' + kind : '');
  el.innerHTML = '<i>' + icon + '</i>' + escHtml(text);
  if (title) el.title = title;
}

function updateHeaderStatus() {
  const wifi = fetch('/api/wifi-status').then(r => r.json()).then(s => {
    if (s.mode === 'sta') {
      const rssi = s.rssi;
      const weak = rssi != null && rssi < -75;
      setPill('hdr-wifi', weak ? 'warn' : 'ok', weak ? '!' : '✓',
              (s.ssid || 'WLAN') + (rssi != null ? ' · ' + rssi + ' dBm' : ''),
              'IP ' + (s.ip || '-'));
    } else if (s.mode === 'ap') {
      setPill('hdr-wifi', 'info', 'i', 'Access Point', 'IP ' + (s.ip || '-'));
    } else {
      setPill('hdr-wifi', 'warn', '?', 'WLAN unbekannt');
    }
  }).catch(() => setPill('hdr-wifi', 'bad', '×', 'Offline'));
  const load = fetch('/api/load').then(r => r.json()).then(d => {
    if (!d || !d.verdict) { setPill('hdr-load', '', '…', 'Messung läuft'); return; }
    const kind = d.verdict === 'entspannt' ? 'ok' : (d.verdict === 'ueberlastet' ? 'bad' : 'warn');
    setPill('hdr-load', kind, kind === 'ok' ? '✓' : '!',
            t(d.verdict === 'ueberlastet' ? 'überlastet' : d.verdict),
            t('Verzögerung Ø {a} ms, max. {m} ms', {a: d.lag_avg_ms, m: d.lag_max_ms}));
  }).catch(() => {});
  return Promise.all([wifi, load]);
}

if (document.getElementById('hdr-wifi')) {
  updateHeaderStatus();
  pollEvery(updateHeaderStatus, 30000);
}
