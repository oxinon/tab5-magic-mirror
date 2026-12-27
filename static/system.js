// JS für die System-Seite ("/system", siehe web_server.py::
// _system_page_html()/SYSTEM_BODY). Ausgelagert aus einem Python-String
// (Optimierungs-Backlog Punkt 5/7, siehe HANDOFF.md) - keine
// serverseitig eingebetteten dynamischen Werte nötig, alles kommt über
// die üblichen API-Endpunkte.

function updateSystemInfo() {
  return fetch('/api/system-info').then(r => r.json()).then(s => {
    document.getElementById('mem-status').innerHTML = s.mem_free != null ?
      ('<div class="metric-grid"><div class="metric"><div class="label">Freier Speicher</div><div class="value">' +
        (s.mem_free / 1024).toFixed(0) + ' KB</div></div></div>') :
      '<div class="hint">Nicht verfügbar.</div>';

    const batteryEl = document.getElementById('battery-status');
    if (s.percent != null || s.voltage_mv != null) {
      let html = '<div class="metric-grid">';
      if (s.percent != null) {
        html += '<div class="metric"><div class="label">Ladestand</div><div class="value">' + s.percent + '%</div></div>';
      }
      if (s.voltage_mv != null) {
        html += '<div class="metric"><div class="label">Spannung</div><div class="value">' + (s.voltage_mv / 1000).toFixed(1) + ' V</div></div>';
      }
      html += '</div>';
      batteryEl.innerHTML = html;
    } else {
      batteryEl.innerHTML = '<div class="hint">Nicht verfügbar.</div>';
    }
  }).catch(() => {
    document.getElementById('mem-status').innerHTML = '<div class="hint">Gerät nicht erreichbar.</div>';
    document.getElementById('battery-status').innerHTML = '<div class="hint">Gerät nicht erreichbar.</div>';
  });
}

function modeLabel(mode) {
  if (mode === 'sta') return 'Verbunden (Station)';
  if (mode === 'ap') return 'Eigener Access Point';
  return 'Unbekannt';
}

function updateWifiStatus() {
  return fetch('/api/wifi-status').then(r => r.json()).then(s => {
    let html = '<div class="metric-grid">' +
      '<div class="metric"><div class="label">Modus</div><div class="value small">' + modeLabel(s.mode) + '</div></div>' +
      '<div class="metric"><div class="label">Netzwerk</div><div class="value small">' + escHtml(s.ssid || '-') + '</div></div>' +
      '<div class="metric"><div class="label">IP-Adresse</div><div class="value small">' + escHtml(s.ip || '-') + '</div></div>';
    if (s.rssi != null) {
      html += '<div class="metric"><div class="label">Signal</div><div class="value">' + s.rssi + ' dBm</div></div>';
    }
    html += '</div>';
    document.getElementById('wifi-status').innerHTML = html;
  }).catch(() => {
    document.getElementById('wifi-status').innerHTML = '<div class="hint">Gerät nicht erreichbar.</div>';
  });
}

function connectWifi() {
  const ssid = document.getElementById('wifiSsid').value;
  const password = document.getElementById('wifiPassword').value;
  if (!ssid) return;
  document.getElementById('connect-status').textContent =
    'Verbinde... (bis zu 15s) - die Zugangsdaten werden erst nach erfolgreicher Verbindung gespeichert. ' +
    'Klappt es nicht, startet das Gerät wieder den Access Point "Tab5-Setup".';
  fetch('/wifi/connect', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'ssid=' + encodeURIComponent(ssid) + '&password=' + encodeURIComponent(password),
  }).then(r => r.json()).then(() => {
    // Verbindung läuft im Hintergrund weiter - Status pollt automatisch.
    // Achtung: falls die Verbindung klappt, wechselt das Gerät die IP -
    // diese Seite (auf 192.168.4.1) ist dann evtl. nicht mehr erreichbar,
    // das ist normal, kein Fehler.
    setTimeout(updateWifiStatus, 3000);
    setTimeout(updateWifiStatus, 8000);
    setTimeout(updateWifiStatus, 15000);
  }).catch(() => {
    document.getElementById('connect-status').textContent =
      'Anfrage gesendet - falls die Verbindung klappt, wechselt die IP-Adresse und diese Seite lädt nicht mehr neu (normal).';
  });
}

function startAp() {
  if (!confirm(t('Wirklich in den Access-Point-Modus wechseln? Das Gerät ist danach nur noch über das WLAN "Tab5-Setup" erreichbar.'))) return;
  document.getElementById('ap-status').textContent = 'Wechsle in Access-Point-Modus...';
  fetch('/wifi/ap', {method: 'POST'}).then(r => r.json()).then(() => {
    updateWifiStatus();
    document.getElementById('ap-status').textContent = 'Access Point aktiv.';
  }).catch(() => {
    document.getElementById('ap-status').textContent = 'Gerät nicht erreichbar.';
  });
}

// ---- Farbschema des Tab5 (theme.py): Vorlagen + eigene Farben ----
const THEME = JSON.parse(document.getElementById('theme-grid').dataset.theme || '{}');
const AUTO_SHARE = {fg_dim: 0x8b / 0xee, fg_faint: 0x52 / 0xee};

function themeMix(a, b, t) {
  const p = h => [1, 3, 5].map(i => parseInt(h.substr(i, 2), 16));
  const x = p(a), y = p(b);
  return '#' + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, '0')).join('');
}
function themeBuild() {
  document.getElementById('theme-grid').innerHTML = (THEME.roles || []).map(r =>
    '<div class="tc"><input type="color" id="tc-' + r[0] + '" oninput="themeCustom()">' +
    '<div class="tl">' + escHtml(r[1]) + '<small>' + escHtml(r[2]) + '</small>' + (AUTO_SHARE[r[0]] ?
      '<label class="tauto"><input type="checkbox" id="tc-' + r[0] + '-auto" onchange="themeCustom()"> auto</label>' : '') +
    '</div></div>').join('');
}
function themeAuto() {
  Object.keys(AUTO_SHARE).forEach(k => {
    const auto = document.getElementById('tc-' + k + '-auto').checked;
    const el = document.getElementById('tc-' + k);
    el.disabled = auto;
    if (auto) el.value = themeMix(document.getElementById('tc-bg').value, document.getElementById('tc-fg').value, AUTO_SHARE[k]);
  });
}
function themeFill(pal, autoEmpty) {
  (THEME.roles || []).forEach(r => {
    const v = pal[r[0]] || '';
    if (AUTO_SHARE[r[0]]) document.getElementById('tc-' + r[0] + '-auto').checked = autoEmpty && !v;
    if (v) document.getElementById('tc-' + r[0]).value = v;
  });
  themeAuto();
}
function themePreset() {
  const m = document.getElementById('theme-select').value;
  if (m === 'custom') themeFill(THEME.custom || {}, true);
  else themeFill((THEME.presets || {})[m] || {}, false);
}
function themeCustom() { document.getElementById('theme-select').value = 'custom'; themeAuto(); }
themeBuild();
themePreset();

function saveSystemSettings() {
  const theme = document.getElementById('theme-select').value;
  const lang = document.getElementById('lang-select').value;
  let body = 'theme_mode=' + encodeURIComponent(theme) + '&language=' + encodeURIComponent(lang);
  if (theme === 'custom') {
    (THEME.roles || []).forEach(r => {
      const auto = AUTO_SHARE[r[0]] && document.getElementById('tc-' + r[0] + '-auto').checked;
      body += '&c_' + r[0] + '=' + encodeURIComponent(auto ? '' : document.getElementById('tc-' + r[0]).value);
    });
  }
  fetch('/system/save', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: body,
  }).then(r => r.json()).then(res => {
    document.getElementById('system-save-status').textContent = res.ok === false ? res.msg :
      t('Gespeichert um {t} - wirkt innerhalb ca. 1s ohne Neustart.', {t: new Date().toLocaleTimeString(LOCALE)});
  }).catch(() => {
    document.getElementById('system-save-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function saveWebPassword() {
  const status = document.getElementById('web-password-status');
  const pw = document.getElementById('web-password').value;
  const pw2 = document.getElementById('web-password2').value;
  if (pw !== pw2) { status.textContent = 'Die Passwörter stimmen nicht überein.'; return; }
  if (pw !== '' && pw.length < 8) { status.textContent = 'Mindestens 8 Zeichen.'; return; }
  if (pw === '' && !confirm(t('Passwortschutz wirklich ausschalten? Danach hat jeder im Netzwerk Zugriff.'))) return;
  fetch('/system/web-password', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'password=' + encodeURIComponent(pw) + '&confirm=' + encodeURIComponent(pw2),
  }).then(r => r.json()).then(res => {
    status.textContent = res.msg || (res.ok ? 'Gespeichert.' : 'Fehler.');
    if (res.ok) {
      document.getElementById('web-password').value = '';
      document.getElementById('web-password2').value = '';
      setTimeout(() => location.reload(), 2500);
    }
  }).catch(() => { status.textContent = 'Gerät nicht erreichbar.'; });
}

function saveWledDevices() {
  let body = '';
  for (let i = 1; i <= 4; i++) {
    if (i > 1) body += '&';
    body += 'wled' + i + '_base_url=' + encodeURIComponent(document.getElementById('wled' + i + '-base-url').value) +
      '&wled' + i + '_enabled=' + (document.getElementById('wled' + i + '-enabled').checked ? '1' : '0');
  }
  fetch('/system/wled-lights', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: body,
  }).then(r => r.json()).then(() => {
    document.getElementById('wled-save-status').textContent =
      t('Gespeichert um {t} - wirkt erst nach einem Neustart.', {t: new Date().toLocaleTimeString(LOCALE)});
  }).catch(() => {
    document.getElementById('wled-save-status').textContent = 'Gerät nicht erreichbar.';
  });
}

updateWifiStatus();
pollEvery(updateWifiStatus, 8000);
updateSystemInfo();
pollEvery(updateSystemInfo, 15000);

// Betriebsart umschalten (online / hmi) - speichert und startet das Tab5 neu
function saveMode() {
  var sel = document.getElementById('mode-select');
  var status = document.getElementById('mode-save-status');
  status.textContent = 'Speichere...';
  fetch('/system/mode', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'mode=' + encodeURIComponent(sel.value),
  }).then(function (r) { return r.json(); }).then(function (d) {
    if (!d.ok) { status.textContent = d.msg || 'Fehler beim Umschalten.'; return; }
    if (!d.reboot) { status.textContent = d.msg || 'Läuft schon.'; return; }
    status.textContent = 'Umgeschaltet - das Tab5 startet neu, die Seite lädt in ca. 40 s neu.';
    setTimeout(function () { location.reload(); }, 40000);
  }).catch(function () { status.textContent = 'Gerät nicht erreichbar.'; });
}

