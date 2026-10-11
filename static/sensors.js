// JS für die Sensor-Seite ("/sensors", siehe web_server.py::SENSORS_BODY).
// Nur Live-Werte und Einstellungen - keine Diagramme und kein CSV-Export
// mehr (Messwerte hält das Tab5 nur noch im RAM für die Diagramm-Widgets,
// max. 6 h). Erwartet window.PAGE_DATA.externalSources (Inline-Script im
// HTML) sowie escHtml()/pollEvery() aus csrf.js.

const EXTERNAL_SOURCES = PAGE_DATA.externalSources;
// Farbe steht für die QUELLE (gleiche Zuordnung wie im gemeinsamen Design):
// Lokal = --s1, Extern 1 = --s2, Extern 2 = --s3.
const SOURCE_DOT = {local: 'var(--s1)', remote: 'var(--muted)', ext: ['var(--s2)', 'var(--s3)', 'var(--s4)', 'var(--s5)', 'var(--s6)']};

function metricHtml(label, value, unit) {
  return '<div class="metric"><div class="label">' + label + '</div><div class="value">' +
    (value != null ? value : '-') + (unit || '') + '</div></div>';
}

function sourceLabelHtml(title, dot) {
  return '<span class="source-label">' + (dot ? '<span class="dot" style="background:' + dot + '"></span>' : '') +
    escHtml(title) + '</span>';
}

function sourceBlockHtml(title, reading, dot) {
  if (!reading) return '';
  if (!reading.ok) {
    return sourceLabelHtml(title, dot) + '<div class="hint"><span class="pill warn"><i>!</i>nicht verfügbar</span>' +
      (reading.msg ? (' ' + escHtml(reading.msg)) : '') + '</div>';
  }
  return sourceLabelHtml(title, dot) + '<div class="metric-grid">' +
    metricHtml('Temperatur', reading.temp_c != null ? reading.temp_c.toFixed(1) : null, '°C') +
    metricHtml('Feuchte', reading.humidity != null ? reading.humidity.toFixed(0) : null, '%') +
    metricHtml('Luftdruck', reading.pressure_hpa != null ? reading.pressure_hpa.toFixed(0) : null, ' hPa') +
    metricHtml('IAQ-Score', reading.iaq_score != null ? reading.iaq_score.toFixed(0) : null, '') +
    '</div>';
}

function updateStatus() {
  const statusRequest = fetch('/api/status').then(r => r.json()).then(s => {
    let html = '';
    const air = s.air || {};
    if (air.local) html += sourceBlockHtml('Lokal (BME688)', air.local, SOURCE_DOT.local);
    if (air.remote) html += sourceBlockHtml('Remote (T-Display-S3)', air.remote, SOURCE_DOT.remote);
    // Erschütterung als Status-Pill (Symbol + Text, nie nur Farbe).
    let quake = null;
    if (s.accel && s.accel.ok && s.accel.quake) {
      quake = s.accel.quake.triggered ? '<span class="pill bad"><i>!</i>Erschütterung</span>'
                                      : '<span class="pill ok"><i>\u2713</i>ruhig</span>';
    }
    html += sourceLabelHtml('Akustik / Beschleunigung', SOURCE_DOT.local) + '<div class="metric-grid">' +
      metricHtml('Schallpegel', s.mic && s.mic.ok && s.mic.db != null ? s.mic.db.toFixed(0) : null, ' dB') +
      metricHtml('Beschleunigung', s.accel && s.accel.ok && s.accel.magnitude != null ? s.accel.magnitude.toFixed(2) : null, ' g') +
      '<div class="metric"><div class="label">Erschütterung</div><div class="value small" style="margin-top:6px;">' +
        (quake || '-') + '</div></div>' +
      '</div>';
    document.getElementById('live-local').innerHTML = html;

    const localAir = air.local;
    if (localAir && localAir.ok && localAir.iaq_confidence != null) {
      document.getElementById('iaq-confidence').textContent = localAir.iaq_confidence.toFixed(0) + '%';
    }
  }).catch(() => {});

  // Externe Quellen (0-2, siehe EXTERNAL_SOURCES oben) - eigener Abruf,
  // damit ein nicht erreichbares externes Gerät die übrige Anzeige oben
  // nicht blockiert. Liest den zuletzt vom Hintergrund-Task geholten
  // Wert (siehe get_external_sensors_state-Docstring in web_server.py),
  // kein Live-Abruf bei jedem Seiten-Reload.
  if (EXTERNAL_SOURCES.length === 0) return statusRequest;
  const externalRequest = fetch('/api/external-sensors-status').then(r => r.json()).then(list => {
    let html = '';
    list.forEach((reading, i) => {
      html += sourceBlockHtml(reading.name || ('Extern ' + (i + 1)), reading, SOURCE_DOT.ext[i] || 'var(--muted)');
    });
    document.getElementById('live-external').innerHTML = html;
  }).catch(() => {
    document.getElementById('live-external').innerHTML = '';
  });
  return Promise.all([statusRequest, externalRequest]);
}

function saveSettings() {
  const mode = document.getElementById('mode-select').value;
  const iaqMode = document.getElementById('iaq-mode-select').value;
  fetch('/save', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'mode=' + encodeURIComponent(mode) + '&iaq_baseline_mode=' + encodeURIComponent(iaqMode),
  }).then(r => r.json()).then(() => {
    const t = 'Gespeichert um ' + new Date().toLocaleTimeString() + ' - wirkt sofort, kein Neustart nötig.';
    ['save-status', 'iaq-save-status'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.textContent = t;
    });
  }).catch(() => {
    document.getElementById('save-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function recalibrate() {
  fetch('/recalibrate', {method: 'POST'}).then(r => r.json()).then(() => {
    document.getElementById('recalibrate-status').textContent =
      'Neu kalibriert um ' + new Date().toLocaleTimeString() + '.';
  }).catch(() => {
    document.getElementById('recalibrate-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function saveSensorOffsets() {
  const body = 'temp_c=' + encodeURIComponent(document.getElementById('offset-temp').value) +
    '&humidity=' + encodeURIComponent(document.getElementById('offset-humidity').value) +
    '&pressure_hpa=' + encodeURIComponent(document.getElementById('offset-pressure').value);
  fetch('/sensor-offsets/save', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: body,
  }).then(r => r.json()).then(() => {
    document.getElementById('offsets-save-status').textContent =
      'Gespeichert um ' + new Date().toLocaleTimeString() + ' - wirkt sofort, kein Neustart nötig.';
  }).catch(() => {
    document.getElementById('offsets-save-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function saveExternalSources() {
  const parts = [];
  for (let i = 1; i <= 5; i++) {
    const name = document.getElementById('ext' + i + '-name');
    if (!name) continue;
    parts.push('ext' + i + '_name=' + encodeURIComponent(name.value));
    parts.push('ext' + i + '_base_url=' + encodeURIComponent(document.getElementById('ext' + i + '-base-url').value));
    parts.push('ext' + i + '_enabled=' + (document.getElementById('ext' + i + '-enabled').checked ? '1' : '0'));
  }
  const body = parts.join('&');
  fetch('/external-sources/save', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: body,
  }).then(r => r.json()).then(() => {
    document.getElementById('external-sources-save-status').textContent =
      'Gespeichert um ' + new Date().toLocaleTimeString() + ' - wirkt ohne Neustart, erste Werte nach bis zu 20 s.';
  }).catch(() => {
    document.getElementById('external-sources-save-status').textContent = 'Gerät nicht erreichbar.';
  });
}

// --- Differenzdruck + Mikrofon ----------------------------------------
function fmt(v, n) { return v == null ? '--' : Number(v).toFixed(n); }
function kv(label, value) { return '<div class="kv"><span>' + label + '</span><span>' + value + '</span></div>'; }
function setStatus(id, text, bad) {
  const el = document.getElementById(id);
  el.textContent = text;
  el.style.borderLeftColor = bad ? 'var(--critical)' : '';
}
let extrasLoaded = false;

function loadExtras(withConfig) {
  return fetch('/api/sensor-extras').then(r => r.json()).then(d => {
    const dp = d.diff || {};
    document.getElementById('dp-status').innerHTML = dp.ok
      ? kv('Differenzdruck', '<b>' + (dp.dp_pa >= 0 ? '+' : '') + fmt(dp.dp_pa, 1) + ' Pa</b>') +
        kv('Rohwert', fmt(dp.raw_pa, 2) + ' Pa') + kv('Nullpunkt', fmt(dp.zero_offset_pa, 2) + ' Pa')
      : '<span class="pill warn"><i>!</i>keine Daten</span> <span class="hint">' + escHtml(dp.msg || '') + '</span>';
    const nz = d.noise || {};
    document.getElementById('noise-status').innerHTML = nz.ok
      ? kv('Pegel', '<b>' + fmt(nz.db, 1) + ' dB</b>') + kv('Spitze seit Start/Reset', fmt(nz.peak_db, 1) + ' dB')
      : '<span class="pill warn"><i>!</i>keine Messung</span> <span class="hint">' + escHtml(nz.msg || '') + '</span>';
    if (withConfig || !extrasLoaded) {
      const c = d.config || {}, dc = c.diff || {}, nc = c.noise || {};
      document.getElementById('dp-invert').checked = !!dc.invert;
      document.getElementById('dp-zero').value = dc.zero_offset_pa || 0;
      document.getElementById('noise-cal').value = nc.calibration_offset_db != null ? nc.calibration_offset_db : 100;
      document.getElementById('api-public').checked = !!c.api_data_public;
      extrasLoaded = true;
    }
  }).catch(() => {});
}

function extrasPost(url, body, statusId) {
  return fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
    .then(r => r.json()).then(r => {
      setStatus(statusId, r.msg || (r.ok ? 'OK' : 'Fehler'), !r.ok);
      return loadExtras(true);
    }).catch(() => setStatus(statusId, 'Gerät nicht erreichbar.', true));
}

function extrasSave(statusId) {
  if (!extrasLoaded) return;
  const num = (id, def) => { const v = parseFloat(document.getElementById(id).value); return isNaN(v) ? def : v; };
  extrasPost('/sensor-extras/save', {
    invert: document.getElementById('dp-invert').checked,
    zero_offset_pa: num('dp-zero', 0),
    calibration_offset_db: num('noise-cal', 100),
    api_data_public: document.getElementById('api-public').checked,
  }, statusId);
}

function extrasCalibrate() {
  const v = parseFloat(document.getElementById('noise-ref').value);
  if (isNaN(v)) { setStatus('noise-save-status', 'Bitte einen Referenzpegel eintragen.', true); return; }
  extrasPost('/api/noise-calibrate', {reference_db: v}, 'noise-save-status');
}

updateStatus();
pollEvery(updateStatus, 5000);
loadExtras(true);
pollEvery(() => loadExtras(false), 10000);

// --- CM4 SensorHub (weitere Datenquelle, siehe cm4_hub.py) -------------
function loadCm4Hub() {
  return fetch('/api/cm4-hub-status').then(r => r.json()).then(h => {
    const el = document.getElementById('cm4-status');
    if (!el) return;
    if (!h.enabled) {
      el.innerHTML = '<span class="pill warn"><i>!</i>aus</span>';
      return;
    }
    let html = h.ok
      ? '<span class="pill ok"><i>✓</i>verbunden</span> <span class="hint">' + escHtml(h.device || '') +
        (h.age_s != null ? ' &middot; vor ' + h.age_s.toFixed(0) + ' s' : '') + '</span>'
      : '<span class="pill warn"><i>!</i>keine Daten</span> <span class="hint">' + escHtml(h.msg || '') + '</span>';
    // Aktive Alarme (gleiche Prüfung wie das Warnsymbol am Tab5)
    (h.alarms || []).forEach(a => {
      html += ' <span class="pill ' + (a.level === 'crit' ? 'bad' : 'warn') + '"><i>!</i>' + escHtml(a.text) + '</span>';
    });
    (h.sensors || []).forEach((s, i) => {
      html += sourceBlockHtml('Slot ' + s.slot + ': ' + (s.name || '') + (s.model ? ' (' + s.model + ')' : ''),
        s, SOURCE_DOT.ext[i % SOURCE_DOT.ext.length]);
    });
    const d = h.diff;
    if (d) {
      html += d.ok
        ? kv('Differenzdruck ' + escHtml((d.a || '') + ' - ' + (d.b || '')),
             '<b>' + (d.dp_pa >= 0 ? '+' : '') + fmt(d.dp_pa, 1) + ' Pa</b>')
        : kv('Differenzdruck', escHtml(d.msg || 'keine Daten'));
    }
    el.innerHTML = html;
  }).catch(() => {});
}

function numVal(id) {
  const v = parseFloat(document.getElementById(id).value);
  return isNaN(v) || v < 0 ? 0 : v;
}

function saveCm4Hub() {
  const poll = parseInt(document.getElementById('cm4-poll').value, 10);
  fetch('/cm4-hub/save', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      enabled: document.getElementById('cm4-enabled').checked,
      base_url: document.getElementById('cm4-base-url').value.trim(),
      poll_interval_s: isNaN(poll) ? 10 : poll,
      alarms: {
        beep: document.getElementById('cm4-al-beep').checked,
        offline: document.getElementById('cm4-al-offline').checked,
        noise: document.getElementById('cm4-al-noise').checked,
        motion: document.getElementById('cm4-al-motion').checked,
        superheat_min_k: numVal('cm4-al-sh-min'),
        superheat_max_k: numVal('cm4-al-sh-max'),
        hp_max_bar: numVal('cm4-al-hp-max'),
        lp_min_bar: numVal('cm4-al-lp-min'),
        repeat_min: numVal('cm4-al-repeat'),
      },
    }),
  }).then(r => r.json()).then(r => {
    setStatus('cm4-save-status', r.ok ? 'Gespeichert um ' + new Date().toLocaleTimeString() +
      ' - wirkt ohne Neustart (erste Werte nach einigen Sekunden).' : 'Fehler beim Speichern.', !r.ok);
    setTimeout(loadCm4Hub, 4000);
  }).catch(() => setStatus('cm4-save-status', 'Gerät nicht erreichbar.', true));
}

loadCm4Hub();
pollEvery(loadCm4Hub, 5000);
