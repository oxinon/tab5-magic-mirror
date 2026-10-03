// JS für den Dashboard-Editor ("/dashboard", siehe web_server.py::
// _dashboard_page_html()/DASHBOARD_BODY). Ausgelagert aus einem
// Python-String (Optimierungs-Backlog Punkt 5/7).
// Erwartet window.PAGE_DATA.cols/rows (siehe kleines Inline-Script direkt
// vor dieser Datei im HTML - die einzigen pro Seitenaufruf wirklich
// dynamischen Werte hier, für addHaRow()'s Klick-Raster).

function loadLogoList(block) {
  const listEl = block.querySelector('.f-logo-list');
  if (!listEl) return;
  const fileFieldEl = block.querySelector('.f-file');
  fetch('/api/list-logos').then(r => r.json()).then(logos => {
    if (!logos.length) {
      listEl.innerHTML = 'Noch keine Logos hochgeladen.';
      return;
    }
    // Bewusst per DOM-API statt innerHTML/Inline-onclick: der Dateiname
    // stammt vom Upload und darf nie als HTML/JS interpretiert werden.
    listEl.textContent = '';
    logos.forEach(logo => {
      const sizeKb = logo.size != null ? (logo.size / 1024).toFixed(0) + ' KB' : '';
      const row = document.createElement('div');
      row.style.cssText = 'display:flex;align-items:center;gap:8px;margin-top:4px;';
      const label = document.createElement('span');
      label.style.flex = '1';
      label.textContent = logo.name + (sizeKb ? ' (' + sizeKb + ')' : '');
      const makeBtn = (text, handler) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'secondary';
        b.style.cssText = 'margin:0;padding:4px 10px;font-size:0.78rem;';
        b.textContent = text;
        b.addEventListener('click', () => handler(b));
        return b;
      };
      row.appendChild(label);
      row.appendChild(makeBtn('ansehen', b => logoShowExisting(b, logo.name)));
      row.appendChild(makeBtn('verwenden', b => useExistingLogo(b, logo.name, logo.path)));
      row.appendChild(makeBtn('löschen', b => deleteLogo(b, logo.name)));
      listEl.appendChild(row);
    });
  }).catch(() => {
    listEl.textContent = 'Liste konnte nicht geladen werden.';
  });
}

function useExistingLogo(buttonEl, name, path) {
  const block = buttonEl.closest('.widget-block');
  block.querySelector('.f-file').value = path;
}

function deleteLogo(buttonEl, name) {
  if (!confirm('Logo "' + name + '" wirklich löschen?')) return;
  fetch('/api/delete-logo', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'filename=' + encodeURIComponent(name),
  }).then(r => r.json()).then(res => {
    const block = buttonEl.closest('.widget-block');
    if (res.ok) {
      loadLogoList(block);
    } else {
      alert('Löschen fehlgeschlagen: ' + (res.msg || 'unbekannt'));
    }
  }).catch(() => {
    alert('Gerät nicht erreichbar.');
  });
}

// ---- Logo: Umwandlung im Browser (wie beim Core2 SensorHub) ----------
// Der Browser liest das Bild (jedes Format, das er anzeigen kann),
// verkleinert es sauber und erzeugt direkt das Anzeigeformat des Tab5
// (RGB565A8: 2 Byte Breite, 2 Byte Höhe, B*H*2 Byte RGB565 little-endian,
// B*H Byte Alpha). Das Tab5 muss nichts mehr dekodieren - es prüft nur Kopf
// und Länge und speichert die Datei (web_server.py::_receive_logo_bin()).
const LOGO_ACCENT = [201, 161, 90];   // Akzentfarbe der Tab5-Oberfläche (theme.py)

function logoBlock(el) { return el.closest('.widget-block'); }

function logoLoad(inputEl) {
  const file = inputEl.files && inputEl.files[0];
  if (!file) return;
  const block = logoBlock(inputEl);
  const statusEl = block.querySelector('.f-logo-upload-status');
  const img = new Image();
  img.onload = () => {
    block._logoImg = img;
    block._logoName = file.name.replace(/\.[^.]+$/, '');
    block._logoVector = /svg/i.test(file.type || file.name);
    logoConvert(inputEl);
  };
  img.onerror = () => { statusEl.textContent = 'Dieses Bild kann der Browser nicht lesen.'; };
  img.src = URL.createObjectURL(file);
}

function logoScaled(img, iw, ih, w, h) {
  // in Halbierungsschritten verkleinern -> saubere Kanten auch bei großen Bildern
  let src = img, sw = iw, sh = ih;
  while (sw / 2 >= w && sh / 2 >= h) {
    const c = document.createElement('canvas');
    c.width = Math.round(sw / 2); c.height = Math.round(sh / 2);
    const g = c.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(src, 0, 0, c.width, c.height);
    src = c; sw = c.width; sh = c.height;
  }
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const g = c.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(src, 0, 0, w, h);
  return g.getImageData(0, 0, w, h);
}

function logoPixel(r, g, b, mode) {
  if (mode === 'white') return [238, 240, 242];
  if (mode === 'accent') return LOGO_ACCENT;
  if (mode === 'light') {
    // dunkle, (fast) farblose Pixel (graue/schwarze Schrift) aufhellen, Farben behalten
    const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
    if (mx - mn < 50 && (mx + mn) / 2 < 128) return [255 - r, 255 - g, 255 - b];
  }
  return [r, g, b];
}

function logoMakeBin(id) {
  const w = id.width, h = id.height, n = w * h, d = id.data;
  const out = new Uint8Array(4 + n * 3);
  out[0] = w & 255; out[1] = w >> 8; out[2] = h & 255; out[3] = h >> 8;
  for (let i = 0; i < n; i++) {
    const r = d[i * 4], g = d[i * 4 + 1], b = d[i * 4 + 2];
    const v = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3);
    out[4 + i * 2] = v & 255; out[5 + i * 2] = v >> 8;
    out[4 + n * 2 + i] = d[i * 4 + 3];
  }
  return out;
}

function logoDrawPreview(block, id) {
  // Vorschau in Originalgröße auf dunklem Grund (wie die Kachel auf dem Tab5)
  const canvas = block.querySelector('.f-logo-preview');
  canvas.height = Math.max(170, id.height + 20);
  const g = canvas.getContext('2d');
  g.fillStyle = '#000'; g.fillRect(0, 0, canvas.width, canvas.height);
  const tmp = document.createElement('canvas'); tmp.width = id.width; tmp.height = id.height;
  tmp.getContext('2d').putImageData(id, 0, 0);
  g.drawImage(tmp, Math.round((canvas.width - id.width) / 2), Math.round((canvas.height - id.height) / 2));
}

function logoConvert(el) {
  const block = logoBlock(el);
  const img = block._logoImg;
  const scale = parseInt(block.querySelector('.f-logo-scale').value, 10) || 100;
  block.querySelector('.f-logo-scale-val').textContent = scale;
  if (!img) return;
  const canvas = block.querySelector('.f-logo-preview');
  const maxW = parseInt(canvas.dataset.maxW, 10) || 560, maxH = parseInt(canvas.dataset.maxH, 10) || 320;
  const fit = block.querySelector('.f-logo-fit').value.split('x').map(Number);
  const boxW = Math.min(fit[0], maxW) * scale / 100, boxH = Math.min(fit[1], maxH) * scale / 100;
  const iw = img.naturalWidth || 300, ih = img.naturalHeight || 150;   // SVG ohne feste Größe
  // Pixelbilder nie über ihre Originalgröße hinaus vergrößern (würde unscharf)
  const f = Math.min(boxW / iw, boxH / ih, block._logoVector ? Infinity : 1);
  const w = Math.max(1, Math.round(iw * f)), h = Math.max(1, Math.round(ih * f));
  const id = logoScaled(img, iw, ih, w, h), d = id.data;
  const mode = block.querySelector('.f-logo-color').value;
  if (mode !== 'original') {
    for (let i = 0; i < d.length; i += 4) {
      const c = logoPixel(d[i], d[i + 1], d[i + 2], mode);
      d[i] = c[0]; d[i + 1] = c[1]; d[i + 2] = c[2];
    }
  }
  logoDrawPreview(block, id);
  block._logoBin = logoMakeBin(id);
  block.querySelector('.f-logo-upload-btn').disabled = false;
  block.querySelector('.f-logo-upload-status').textContent =
    'Neues Logo: ' + w + ' x ' + h + ' px, ' + (block._logoBin.length / 1024).toFixed(0) + ' KB - noch nicht hochgeladen.';
}

function logoUpload(buttonEl) {
  const block = logoBlock(buttonEl);
  if (!block._logoBin) return;
  const statusEl = block.querySelector('.f-logo-upload-status');
  const fileFieldEl = block.querySelector('.f-file');
  statusEl.textContent = 'Wird hochgeladen...';
  // Name der ausgewählten Bilddatei (Bereinigung auf erlaubte Zeichen hier
  // UND serverseitig, siehe web_server.py::_safe_logo_basename())
  const name = (block._logoName || 'logo1').replace(/[^A-Za-z0-9_-]/g, '_').slice(0, 32) || 'logo1';
  fetch('/api/upload-logo-bin?name=' + encodeURIComponent(name), {
    method: 'POST', headers: {'Content-Type': 'application/octet-stream'}, body: block._logoBin,
  }).then(r => r.json()).then(res => {
    if (res.ok) {
      fileFieldEl.value = res.path;
      statusEl.textContent = 'Hochgeladen: ' + res.path + ' (' + res.w + ' x ' + res.h + ' px) - "Alles speichern" nicht vergessen.';
      block._logoBin = null;
      buttonEl.disabled = true;
      loadLogoList(block);
    } else {
      statusEl.textContent = 'Fehler: ' + (res.msg || 'unbekannt');
    }
  }).catch(() => { statusEl.textContent = 'Gerät nicht erreichbar.'; });
}

function logoShowExisting(buttonEl, name) {
  // Bereits hochgeladenes Logo (.bin) vom Tab5 laden und in der Vorschau zeigen
  const block = logoBlock(buttonEl);
  const statusEl = block.querySelector('.f-logo-upload-status');
  fetch('/static/' + encodeURIComponent(name) + '?t=' + Date.now()).then(r => r.arrayBuffer()).then(buf => {
    const u = new Uint8Array(buf);
    const w = u[0] | (u[1] << 8), h = u[2] | (u[3] << 8), n = w * h;
    if (!w || !h || u.length < 4 + n * 3) throw new Error('Format');
    const id = new ImageData(w, h), d = id.data;
    for (let i = 0; i < n; i++) {
      const v = u[4 + i * 2] | (u[5 + i * 2] << 8);
      d[i * 4] = ((v >> 11) & 31) * 255 / 31; d[i * 4 + 1] = ((v >> 5) & 63) * 255 / 63;
      d[i * 4 + 2] = (v & 31) * 255 / 31; d[i * 4 + 3] = u[4 + n * 2 + i];
    }
    logoDrawPreview(block, id);
    statusEl.textContent = 'Vorschau: ' + name + ' (' + w + ' x ' + h + ' px).';
  }).catch(() => { statusEl.textContent = 'Vorschau von ' + name + ' nicht möglich.'; });
}

document.querySelectorAll('.f-logo-list').forEach(el => loadLogoList(el.closest('.widget-block')));

function recomputeSpanOptions(row) {
  const group = row.querySelector('.span-radio-group');
  if (!group) return; // Widget-Typ ohne Breiten-Auswahl (fester 1x)
  const cols = parseInt(row.dataset.cols, 10);
  const typeMax = parseInt(group.dataset.typeMax, 10);
  const posMatch = /-c(\d+)$/.exec(row.querySelector('.position-select').value);
  const col = posMatch ? parseInt(posMatch[1], 10) : 1;
  const fitMax = cols - col + 1;
  const maxSpan = Math.max(1, Math.min(typeMax, fitMax));

  const currentChecked = group.querySelector('input:checked');
  const current = Math.min(currentChecked ? parseInt(currentChecked.value, 10) : 1, maxSpan);
  const name = (group.querySelector('input') || {}).name || ('span_' + Date.now());
  group.innerHTML = '';
  for (let s = 1; s <= maxSpan; s++) {
    const label = document.createElement('label');
    label.className = 'span-option';
    const input = document.createElement('input');
    input.type = 'radio';
    input.className = 'span-radio';
    input.name = name;
    input.value = s;
    if (s === current) input.checked = true;
    label.appendChild(input);
    label.appendChild(document.createTextNode(s + 'x'));
    group.appendChild(label);
  }
}

function recomputeRowSpanOptions(row) {
  // Exakt dieselbe Logik wie recomputeSpanOptions() oben, nur Zeilen
  // statt Spalten (Nutzerwunsch: Notiz-Widget soll auch nach UNTEN
  // mehrere Kacheln nutzen dürfen) - eigene Funktion statt Parametrisierung,
  // da die Positions-Regex (Zeile vs. Spalte) und die CSS-Klassen
  // ("row-span-radio-group" vs. "span-radio-group") sich unterscheiden.
  const group = row.querySelector('.row-span-radio-group');
  if (!group) return; // Widget-Typ ohne Höhen-Auswahl (fester 1x)
  const rows = parseInt(row.dataset.rows, 10);
  const typeMax = parseInt(group.dataset.typeMax, 10);
  const posMatch = /^r(\d+)-/.exec(row.querySelector('.position-select').value);
  const posRow = posMatch ? parseInt(posMatch[1], 10) : 1;
  const fitMax = rows - posRow + 1;
  const maxSpan = Math.max(1, Math.min(typeMax, fitMax));

  const currentChecked = group.querySelector('input:checked');
  const current = Math.min(currentChecked ? parseInt(currentChecked.value, 10) : 1, maxSpan);
  const name = (group.querySelector('input') || {}).name || ('rowspan_' + Date.now());
  group.innerHTML = '';
  for (let s = 1; s <= maxSpan; s++) {
    const label = document.createElement('label');
    label.className = 'span-option';
    const input = document.createElement('input');
    input.type = 'radio';
    input.className = 'row-span-radio';
    input.name = name;
    input.value = s;
    if (s === current) input.checked = true;
    label.appendChild(input);
    label.appendChild(document.createTextNode(s + 'x'));
    group.appendChild(label);
  }
}

function buildPositionGridHtml(cols, rows, selected) {
  let cells = '';
  for (let r = 1; r <= rows; r++) {
    for (let c = 1; c <= cols; c++) {
      const pos = 'r' + r + '-c' + c;
      cells += '<button type="button" class="pos-cell' + (pos === selected ? ' selected' : '') +
        '" data-pos="' + pos + '"></button>';
    }
  }
  return '<input type="hidden" class="position-select" value="' + selected + '">' +
    '<div class="pos-grid" style="grid-template-columns:repeat(' + cols + ', 20px);" ' +
    'data-cols="' + cols + '" data-rows="' + rows + '">' + cells + '</div>';
}

function wirePositionGrid(row) {
  const grid = row.querySelector('.pos-grid');
  const hiddenInput = row.querySelector('.position-select');
  if (!grid || !hiddenInput) return;
  grid.querySelectorAll('.pos-cell').forEach(cell => {
    cell.addEventListener('click', () => {
      grid.querySelectorAll('.pos-cell').forEach(c => c.classList.remove('selected'));
      cell.classList.add('selected');
      hiddenInput.value = cell.dataset.pos;
      hiddenInput.dispatchEvent(new Event('change'));
    });
  });
}

function addHaRow() {
  const block = document.createElement('div');
  block.className = 'widget-block';
  block.innerHTML =
    '<div class="layout-row" data-cols="' + PAGE_DATA.cols + '" data-rows="' + PAGE_DATA.rows + '" data-ha="true">' +
    '<input type="text" class="title-input" placeholder="Titel">' +
    '<input type="text" class="entity-input" placeholder="entity_id">' +
    '<select class="type-select"><option value="ha_entity">Anzeige (Sensor)</option>' +
    '<option value="ha_switch">Schalter (Home Assistant)</option></select>' +
    '<div class="widget-controls-col">' +
    '<label class="layout-checkbox"><input type="checkbox" class="enabled-cb" checked>an</label>' +
    '<span class="span-fixed">1x</span>' +
    '</div>' +
    '<div class="pos-grid-wrap">' + buildPositionGridHtml(PAGE_DATA.cols, PAGE_DATA.rows, 'r1-c1') + '</div>' +
    '<button type="button" class="remove secondary" onclick="this.closest(\'.widget-block\').remove()">&times;</button>' +
    '</div>';
  // In die "Home Assistant"-Kategorie einhängen, falls es schon eine
  // gibt (an ihrem Titel erkannt) - sonst direkt in den Container
  // (passiert nur, wenn noch gar keine HA-Kachel existiert und die
  // Kategorie deshalb noch gar nicht gerendert wurde).
  let targetBody = null;
  document.querySelectorAll('.widget-category summary').forEach(summary => {
    if (summary.textContent.indexOf('Home Assistant') !== -1) {
      targetBody = summary.parentElement.querySelector('.category-body');
    }
  });
  (targetBody || document.getElementById('dashboard-layout-rows')).appendChild(block);
  wirePositionGrid(block.querySelector('.layout-row'));
}

// "+ Balkendiagramm/Liniendiagramm hinzufügen" (Nutzerwunsch) - dasselbe
// Grundprinzip wie addHaRow() oben (beliebig oft instanziierbarer Typ,
// daher kein fester Katalog-Eintrag), aber MIT einem vollen data-widget-
// JSON von Anfang an (statt der isHa-Sonderbehandlung in
// saveDashboardLayout()) - so läuft ein neu hinzugefügtes Diagramm beim
// Speichern über exakt denselben Code-Pfad wie ein vom Server bereits
// gerenderter Diagramm-Block (JSON.parse(dataset.widget) +
// applyWidgetDetails()), keine Sonderfälle nötig.
function addChartRow(chartType) {
  const typeLabel = chartType === 'bar_chart' ? 'Balkendiagramm' : 'Liniendiagramm';
  const widget = {
    id: 'chart_' + Date.now().toString(36),
    type: chartType, title: '', position: 'r1-c1', col_span: 1, row_span: 1,
    enabled: true, sensor: 'internal', metric: 'temp_c', range_s: 3600,
  };
  const sensorOptions = Object.entries(PAGE_DATA.chartSensors)
    .map(([k, v]) => '<option value="' + k + '"' + (k === widget.sensor ? ' selected' : '') + '>' + v + '</option>').join('');
  const metricOptions = Object.entries(PAGE_DATA.chartMetrics)
    .map(([k, v]) => '<option value="' + k + '"' + (k === widget.metric ? ' selected' : '') + '>' + v + '</option>').join('');
  const rangeOptions = PAGE_DATA.chartRanges
    .map(([seconds, label]) => '<option value="' + seconds + '"' + (seconds === widget.range_s ? ' selected' : '') + '>' + label + '</option>').join('');

  const block = document.createElement('div');
  block.className = 'widget-block';
  block.dataset.widget = JSON.stringify(widget);
  block.innerHTML =
    '<div class="layout-row" data-cols="' + PAGE_DATA.cols + '" data-rows="' + PAGE_DATA.rows + '" data-ha="false">' +
    '<input type="text" class="title-input" value="" placeholder="Titel (optional)" style="width:170px;">' +
    '<div class="layout-row-label">' + typeLabel + '</div>' +
    '<div class="widget-controls-col">' +
    '<label class="layout-checkbox"><input type="checkbox" class="enabled-cb" checked>an</label>' +
    '<div class="span-radio-group" data-type-max="2"><label class="span-option">' +
    '<input type="radio" class="span-radio" name="span_' + widget.id + '" value="1" checked>1x</label></div>' +
    '<div class="row-span-radio-group" data-type-max="2"><label class="span-option">' +
    '<input type="radio" class="row-span-radio" name="rowspan_' + widget.id + '" value="1" checked>1x</label></div>' +
    '</div>' +
    '<div class="pos-grid-wrap">' + buildPositionGridHtml(PAGE_DATA.cols, PAGE_DATA.rows, 'r1-c1') + '</div>' +
    '<button type="button" class="remove secondary" onclick="this.closest(\'.widget-block\').remove()">&times;</button>' +
    '</div>' +
    '<details class="widget-details" open>' +
    '<summary>Sensor, Messgröße &amp; Zeitraum</summary>' +
    '<div class="row">' +
    '<div><label>Sensor</label><select class="f-chart-sensor">' + sensorOptions + '</select></div>' +
    '<div><label>Messgröße</label><select class="f-chart-metric">' + metricOptions + '</select></div>' +
    '<div><label>Zeitraum</label><select class="f-chart-range">' + rangeOptions + '</select></div>' +
    '</div>' +
    '</details>';

  let targetBody = null;
  document.querySelectorAll('.widget-category summary').forEach(summary => {
    if (summary.textContent.indexOf('Diagramme') !== -1) {
      targetBody = summary.parentElement.querySelector('.category-body');
    }
  });
  (targetBody || document.getElementById('dashboard-layout-rows')).appendChild(block);
  const row = block.querySelector('.layout-row');
  wirePositionGrid(row);
  row.querySelector('.position-select').addEventListener('change', () => {
    recomputeSpanOptions(row);
    recomputeRowSpanOptions(row);
  });
  // Sofort auf 1x/2x aufklappen (statt erst beim ersten Positionswechsel) -
  // der Radio-"name" oben ist schon eindeutig genug (enthält widget.id),
  // recomputeSpanOptions() ersetzt ihn beim ersten Aufruf ohnehin 1:1.
  recomputeSpanOptions(row);
  recomputeRowSpanOptions(row);
}

// "+ Gauge hinzufügen" - gleiches Prinzip wie addChartRow(), dazu Skala
// und Ampel-Bereich (siehe web_server.py::_widget_details_html()).
function addGaugeRow() {
  const widget = {
    id: 'gauge_' + Date.now().toString(36),
    type: 'gauge', title: '', position: 'r1-c1', col_span: 1, row_span: 1,
    enabled: true, sensor: 'ext1', metric: 'pressure_bar', decimals: 1,
    scale_min: 0, scale_max: 35, green_min: 5, green_max: 25, low_color: 'blue', high_color: 'red',
  };
  const opts = (map, sel) => Object.entries(map)
    .map(([k, v]) => '<option value="' + k + '"' + (k === sel ? ' selected' : '') + '>' + v + '</option>').join('');
  const num = (cls, v) => '<input type="number" step="any" class="' + cls + '" value="' + v + '">';

  const block = document.createElement('div');
  block.className = 'widget-block';
  block.dataset.widget = JSON.stringify(widget);
  block.innerHTML =
    '<div class="layout-row" data-cols="' + PAGE_DATA.cols + '" data-rows="' + PAGE_DATA.rows + '" data-ha="false">' +
    '<input type="text" class="title-input" value="" placeholder="Titel (optional)" style="width:170px;">' +
    '<div class="layout-row-label">Gauge</div>' +
    '<div class="widget-controls-col">' +
    '<label class="layout-checkbox"><input type="checkbox" class="enabled-cb" checked>an</label>' +
    '<div class="span-radio-group" data-type-max="2"><label class="span-option">' +
    '<input type="radio" class="span-radio" name="span_' + widget.id + '" value="1" checked>1x</label></div>' +
    '<div class="row-span-radio-group" data-type-max="2"><label class="span-option">' +
    '<input type="radio" class="row-span-radio" name="rowspan_' + widget.id + '" value="1" checked>1x</label></div>' +
    '</div>' +
    '<div class="pos-grid-wrap">' + buildPositionGridHtml(PAGE_DATA.cols, PAGE_DATA.rows, 'r1-c1') + '</div>' +
    '<button type="button" class="remove secondary" onclick="this.closest(\'.widget-block\').remove()">&times;</button>' +
    '</div>' +
    '<details class="widget-details" open>' +
    '<summary>Sensor, Messgröße, Skala &amp; Farben</summary>' +
    '<div class="row">' +
    '<div><label>Sensor</label><select class="f-chart-sensor">' + opts(PAGE_DATA.chartSensors, widget.sensor) + '</select></div>' +
    '<div><label>Messgröße</label><select class="f-chart-metric">' + opts(PAGE_DATA.gaugeMetrics, widget.metric) + '</select></div>' +
    '<div><label>Nachkommastellen</label><input type="number" class="f-gauge-decimals" min="0" max="3" step="1" value="1"></div>' +
    '</div>' +
    '<div class="row">' +
    '<div><label>Skala von</label>' + num('f-gauge-scale-min', widget.scale_min) + '</div>' +
    '<div><label>Skala bis</label>' + num('f-gauge-scale-max', widget.scale_max) + '</div>' +
    '</div>' +
    '<div class="row">' +
    '<div><label>Amber ab (leer = kein Amber)</label>' + num('f-gauge-yellow-min', '') + '</div>' +
    '<div><label>Grün ab (Min)</label>' + num('f-gauge-green-min', widget.green_min) + '</div>' +
    '<div><label>Grün bis (Max)</label>' + num('f-gauge-green-max', widget.green_max) + '</div>' +
    '<div><label>Amber bis (leer = kein Amber)</label>' + num('f-gauge-yellow-max', '') + '</div>' +
    '</div>' +
    '<div class="row">' +
    '<div><label>Farbe ganz unten</label><select class="f-gauge-low-color">' + opts(PAGE_DATA.gaugeColors, widget.low_color) + '</select></div>' +
    '<div><label>Farbe ganz oben</label><select class="f-gauge-high-color">' + opts(PAGE_DATA.gaugeColors, widget.high_color) + '</select></div>' +
    '</div>' +
    '<div class="hint">Beispiel: Skala 0 bis 35 bar, grün von 5 bis 25, amber bis 30 - darüber rot, unter 5 blau. ' +
    'Den Namen (z.B. "Hochdruck") oben im Feld "Titel" eintragen.</div>' +
    '</details>';

  let targetBody = null;
  document.querySelectorAll('.widget-category summary').forEach(summary => {
    if (summary.textContent.indexOf('Diagramme') !== -1) {
      targetBody = summary.parentElement.querySelector('.category-body');
    }
  });
  (targetBody || document.getElementById('dashboard-layout-rows')).appendChild(block);
  const row = block.querySelector('.layout-row');
  wirePositionGrid(row);
  row.querySelector('.position-select').addEventListener('change', () => {
    recomputeSpanOptions(row);
    recomputeRowSpanOptions(row);
  });
  recomputeSpanOptions(row);
  recomputeRowSpanOptions(row);
}

// "+ Differenzdruck hinzufügen" (Nutzerwunsch: Luftdruck Extern 1 vs.
// Extern 2 gegenüberstellen) - gleiches Grundprinzip wie addChartRow()
// oben, aber ohne Sensor/Messgröße-Auswahl (fester Aufbau, siehe
// web_server.py::_widget_details_html()).
function addPressureDiffRow() {
  const widget = {
    id: 'pdiff_' + Date.now().toString(36),
    type: 'pressure_diff', title: '', position: 'r1-c1', col_span: 1, row_span: 1,
    enabled: true, range_s: 3600,
  };
  const rangeOptions = PAGE_DATA.chartRanges
    .map(([seconds, label]) => '<option value="' + seconds + '"' + (seconds === widget.range_s ? ' selected' : '') + '>' + label + '</option>').join('');

  const block = document.createElement('div');
  block.className = 'widget-block';
  block.dataset.widget = JSON.stringify(widget);
  block.innerHTML =
    '<div class="layout-row" data-cols="' + PAGE_DATA.cols + '" data-rows="' + PAGE_DATA.rows + '" data-ha="false">' +
    '<input type="text" class="title-input" value="" placeholder="Titel (optional)" style="width:170px;">' +
    '<div class="layout-row-label">Differenzdruck</div>' +
    '<div class="widget-controls-col">' +
    '<label class="layout-checkbox"><input type="checkbox" class="enabled-cb" checked>an</label>' +
    '<div class="span-radio-group" data-type-max="2"><label class="span-option">' +
    '<input type="radio" class="span-radio" name="span_' + widget.id + '" value="1" checked>1x</label></div>' +
    '<div class="row-span-radio-group" data-type-max="2"><label class="span-option">' +
    '<input type="radio" class="row-span-radio" name="rowspan_' + widget.id + '" value="1" checked>1x</label></div>' +
    '</div>' +
    '<div class="pos-grid-wrap">' + buildPositionGridHtml(PAGE_DATA.cols, PAGE_DATA.rows, 'r1-c1') + '</div>' +
    '<button type="button" class="remove secondary" onclick="this.closest(\'.widget-block\').remove()">&times;</button>' +
    '</div>' +
    '<details class="widget-details" open>' +
    '<summary>Zeitraum</summary>' +
    '<div class="row">' +
    '<div><label>Zeitraum</label><select class="f-chart-range">' + rangeOptions + '</select></div>' +
    '</div>' +
    '<div class="hint">Zeigt immer die Luftdruck-Differenz zwischen "Extern 1" und "Extern 2" ' +
    '(siehe <a href="/sensors">/sensors</a>) - kein Sensor/Messgröße-Feld nötig.</div>' +
    '</details>';

  let targetBody = null;
  document.querySelectorAll('.widget-category summary').forEach(summary => {
    if (summary.textContent.indexOf('Diagramme') !== -1) {
      targetBody = summary.parentElement.querySelector('.category-body');
    }
  });
  (targetBody || document.getElementById('dashboard-layout-rows')).appendChild(block);
  const row = block.querySelector('.layout-row');
  wirePositionGrid(row);
  row.querySelector('.position-select').addEventListener('change', () => {
    recomputeSpanOptions(row);
    recomputeRowSpanOptions(row);
  });
  recomputeSpanOptions(row);
  recomputeRowSpanOptions(row);
}

function debounce(fn, ms) {  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

function wireGeoSearch(block) {
  const input = block.querySelector('.f-geosearch');
  if (!input) return;
  const resultsEl = block.querySelector('.f-georesults');
  const selectedEl = block.querySelector('.f-geoselected');
  const latEl = block.querySelector('.f-latitude');
  const lonEl = block.querySelector('.f-longitude');
  const locEl = block.querySelector('.f-location');
  input.addEventListener('input', debounce(async (e) => {
    resultsEl.innerHTML = '';
    const q = e.target.value;
    if (!q || q.length < 2) return;
    const res = await (await fetch('/api/geocode?q=' + encodeURIComponent(q))).json();
    (res.results || []).forEach(r => {
      const div = document.createElement('div');
      div.textContent = r.label;
      div.onclick = () => {
        latEl.value = r.latitude;
        lonEl.value = r.longitude;
        // Nur den Ortsnamen selbst (erster Teil vor dem Komma) als
        // Kachel-Titel merken, nicht "Ort, Region, Land" komplett.
        locEl.value = r.label.split(',')[0].trim();
        selectedEl.textContent = 'Aktuell: ' + r.label + ' (' + r.latitude.toFixed(4) + ', ' + r.longitude.toFixed(4) + ')';
        resultsEl.innerHTML = '';
        input.value = '';
      };
      resultsEl.appendChild(div);
    });
  }, 400));
}

function wireAgsSearch(block) {
  const input = block.querySelector('.f-agssearch');
  if (!input) return;
  const resultsEl = block.querySelector('.f-agsresults');
  const selectedEl = block.querySelector('.f-agsselected');
  const arsEl = block.querySelector('.f-ars');
  input.addEventListener('input', debounce(async (e) => {
    resultsEl.innerHTML = '';
    const q = e.target.value;
    if (!q || q.length < 2) return;
    const res = await (await fetch('/api/ags-search?q=' + encodeURIComponent(q))).json();
    (res.results || []).forEach(r => {
      const div = document.createElement('div');
      div.textContent = r.label;
      div.onclick = () => {
        arsEl.value = r.ars;
        selectedEl.textContent = 'Regionalschlüssel (ARS): ' + r.ars + ' (' + r.label + ')';
        resultsEl.innerHTML = '';
        input.value = '';
      };
      resultsEl.appendChild(div);
    });
  }, 400));
}

function applyWidgetDetails(widget, block) {
  const type = widget.type;
  if (type === 'weather' || type === 'air_quality_mirror') {
    const lat = block.querySelector('.f-latitude').value;
    const lon = block.querySelector('.f-longitude').value;
    if (lat) widget.latitude = parseFloat(lat);
    if (lon) widget.longitude = parseFloat(lon);
    const locEl = block.querySelector('.f-location');
    if (locEl && locEl.value) widget.location = locEl.value;
    const unitsEl = block.querySelector('.f-units');
    if (unitsEl) widget.units = unitsEl.value;
  } else if (type === 'warnings') {
    widget.ars = block.querySelector('.f-ars').value;
  } else if (type === 'news') {
    const sources = [];
    block.querySelectorAll('.f-news-name').forEach((nameEl, i) => {
      const urlEl = block.querySelectorAll('.f-news-url')[i];
      const url = urlEl.value.trim();
      if (url) sources.push({ name: nameEl.value.trim() || ('Quelle ' + (i + 1)), feedUrl: url });
    });
    widget.sources = sources;
    widget.max_items = parseInt(block.querySelector('.f-max-items').value || '5', 10);
  } else if (type === 'crypto') {
    widget.symbols = block.querySelector('.f-symbols').value.split(',').map(s => s.trim()).filter(Boolean);
    widget.currency = block.querySelector('.f-currency').value;
  } else if (type === 'stocks') {
    widget.symbols = block.querySelector('.f-symbols').value.split(',').map(s => s.trim()).filter(Boolean);
  } else if (type === 'defcon') {
    widget.url = block.querySelector('.f-url').value.trim();
    applySecretField(widget, 'api_key', block.querySelector('.f-api-key'));
  } else if (type === 'calendar') {
    applySecretField(widget, 'ical_url', block.querySelector('.f-ical-url'));
    widget.max_events = parseInt(block.querySelector('.f-max-events').value || '5', 10);
    widget.days_ahead = parseInt(block.querySelector('.f-days-ahead').value || '14', 10);
  } else if (type === 'elbe_pegel') {
    widget.station_name = block.querySelector('.f-station-name').value.trim();
  } else if (type === 'climate_ext' || type === 'pc_status' || type === 'server_status' || type === 'dc_monitor' ||
             type === 'dc_monitor_light') {
    // AUDIT-FIX: 'server_status' fehlte hier - das eigene base_url-Feld
    // dieses Widgets (siehe web_server.py::_widget_details_html(),
    // ".f-base-url"-Select im server_status-Zweig) wurde dadurch beim
    // Speichern nie aus dem Eingabefeld übernommen, sondern blieb immer
    // auf dem Wert von data-widget zum Zeitpunkt des Seitenaufbaus stehen
    // - eine neu eingetragene Server-Adresse ging beim Klick auf "Alles
    // speichern" also stillschweigend wieder verloren.
    widget.base_url = block.querySelector('.f-base-url').value.trim();
    // Eigener Kachel-Titel für die KI-Widgets (Typ dc_monitor / dc_monitor_light) (leer = Standardtitel auf dem Tab5)
    const dcTitle = block.querySelector('.f-title');
    if (dcTitle) widget.title = dcTitle.value.trim().slice(0, 24);
  } else if (type === 'logo') {
    widget.file = block.querySelector('.f-file').value.trim();
  } else if (type === 'compliments') {
    widget.items = block.querySelector('.f-messages').value.split(String.fromCharCode(10)).map(s => s.trim()).filter(Boolean);
  } else if (type === 'clock') {
    widget.format24h = block.querySelector('.f-format24h').checked;
    widget.show_seconds = block.querySelector('.f-show-seconds').checked;
    widget.show_date = block.querySelector('.f-show-date').checked;
  } else if (type === 'acceleration') {
    widget.sta_tau_s = parseFloat(block.querySelector('.f-sta-tau').value);
    widget.lta_tau_s = parseFloat(block.querySelector('.f-lta-tau').value);
    widget.trigger_ratio = parseFloat(block.querySelector('.f-trigger-ratio').value);
    widget.alarm_beep = block.querySelector('.f-alarm-beep').checked;
    widget.alarm_tone1_hz = parseInt(block.querySelector('.f-alarm-tone1').value, 10);
    widget.alarm_tone2_hz = parseInt(block.querySelector('.f-alarm-tone2').value, 10);
    widget.alarm_beep_ms = parseInt(block.querySelector('.f-alarm-beep-ms').value, 10);
    widget.alarm_gap_ms = parseInt(block.querySelector('.f-alarm-gap-ms').value, 10);
    widget.alarm_repeats = parseInt(block.querySelector('.f-alarm-repeats').value, 10);
    widget.alarm_volume_percent = parseInt(block.querySelector('.f-alarm-volume').value, 10);
  } else if (type === 'bar_chart' || type === 'line_chart') {
    widget.sensor = block.querySelector('.f-chart-sensor').value;
    widget.metric = block.querySelector('.f-chart-metric').value;
    widget.range_s = parseInt(block.querySelector('.f-chart-range').value, 10);
    const titleEl = block.querySelector('.title-input');
    if (titleEl) widget.title = titleEl.value.trim();
  } else if (type === 'gauge') {
    const num = (cls, dflt) => { const v = parseFloat(block.querySelector(cls).value); return isNaN(v) ? dflt : v; };
    widget.sensor = block.querySelector('.f-chart-sensor').value;
    widget.metric = block.querySelector('.f-chart-metric').value;
    widget.decimals = Math.min(3, Math.max(0, Math.round(num('.f-gauge-decimals', 1))));
    let lo = num('.f-gauge-scale-min', 0), hi = num('.f-gauge-scale-max', 35);
    if (hi < lo) { const t = lo; lo = hi; hi = t; }
    let g0 = num('.f-gauge-green-min', lo), g1 = num('.f-gauge-green-max', hi);
    if (g1 < g0) { const t = g0; g0 = g1; g1 = t; }
    widget.scale_min = lo; widget.scale_max = hi; widget.green_min = g0; widget.green_max = g1;
    const y0 = parseFloat(block.querySelector('.f-gauge-yellow-min').value);
    const y1 = parseFloat(block.querySelector('.f-gauge-yellow-max').value);
    if (isNaN(y0)) delete widget.yellow_min; else widget.yellow_min = Math.min(y0, g0);
    if (isNaN(y1)) delete widget.yellow_max; else widget.yellow_max = Math.max(y1, g1);
    widget.low_color = block.querySelector('.f-gauge-low-color').value;
    widget.high_color = block.querySelector('.f-gauge-high-color').value;
    const titleEl = block.querySelector('.title-input');
    if (titleEl) widget.title = titleEl.value.trim();
  } else if (type === 'pressure_diff') {
    // Fester Aufbau (immer Extern 1 vs. Extern 2, siehe
    // web_server.py::_widget_details_html()) - nur Zeitraum + optionaler
    // Titel sind hier wählbar, kein Sensor/Messgröße-Feld wie bei
    // bar_chart/line_chart.
    widget.range_s = parseInt(block.querySelector('.f-chart-range').value, 10);
    const titleEl = block.querySelector('.title-input');
    if (titleEl) widget.title = titleEl.value.trim();
  } else if (type === 'relay_pair') {
    // Zwei frei beschriftbare Relais-Labels, direkt in der Zeile selbst
    // (nicht in einer aufklappbaren Details-Sektion) - siehe
    // web_server.py::_build_block() relay_pair-Zweig.
    const inputs = Array.from(block.querySelectorAll('.relay-label-input'));
    inputs.sort((a, b) => parseInt(a.dataset.slot, 10) - parseInt(b.dataset.slot, 10));
    widget.labels = inputs.map(el => el.value.trim() || 'Relais');
  }
}

// Geheime Werte (Kalender-URL, API-Key) werden nie an den Browser ausgeliefert.
// Leeres Feld = unveraendert (der Server behaelt den gespeicherten Wert),
// "-" = Wert loeschen, sonst neuen Wert setzen.
function applySecretField(widget, key, inputEl) {
  const v = inputEl.value.trim();
  if (v === '') { delete widget[key]; return; }
  widget[key] = (v === '-') ? '' : v;
}

function saveDashboardLayout() {
  const widgets = [];
  document.querySelectorAll('.widget-block').forEach((block, idx) => {
    const row = block.querySelector('.layout-row');
    const isHa = row.dataset.ha === 'true';
    let widget;
    if (isHa) {
      const existing = block.dataset.widget ? JSON.parse(block.dataset.widget) : null;
      widget = {
        id: existing ? existing.id : ('custom_' + Date.now() + '_' + idx),
        type: row.querySelector('.type-select').value,
        title: row.querySelector('.title-input').value,
        entity_id: row.querySelector('.entity-input').value,
      };
    } else {
      widget = JSON.parse(block.dataset.widget);
      applyWidgetDetails(widget, block);
    }
    widget.position = row.querySelector('.position-select').value;
    const spanGroup = row.querySelector('.span-radio-group');
    if (spanGroup) {
      const checkedSpan = spanGroup.querySelector('input:checked');
      widget.col_span = checkedSpan ? parseInt(checkedSpan.value, 10) : 1;
    }
    const rowSpanGroup = row.querySelector('.row-span-radio-group');
    if (rowSpanGroup) {
      const checkedRowSpan = rowSpanGroup.querySelector('input:checked');
      widget.row_span = checkedRowSpan ? parseInt(checkedRowSpan.value, 10) : 1;
    }
    widget.enabled = row.querySelector('.enabled-cb').checked;
    widgets.push(widget);
  });
  const nameInput = document.getElementById('profile-name-input');
  fetch('/layout/dashboard/save', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      profile_id: PAGE_DATA.profileId,
      name: nameInput ? nameInput.value.trim() : null,
      widgets: widgets,
    }),
  }).then(r => r.json()).then(res => {
    if (res.ok) {
      document.getElementById('layout-status').textContent =
        'Gespeichert um ' + new Date().toLocaleTimeString() + ' - wirkt sofort.';
    } else {
      document.getElementById('layout-status').textContent = 'Fehler: ' + (res.msg || 'unbekannt');
    }
  }).catch(() => {
    document.getElementById('layout-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function setActiveDashboard() {
  fetch('/dashboard/set-active', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'profile_id=' + encodeURIComponent(PAGE_DATA.profileId),
  }).then(r => r.json()).then(res => {
    if (res.ok) {
      document.getElementById('layout-status').textContent =
        'Als aktives Dashboard gesetzt - wirkt sofort.';
      setTimeout(() => location.reload(), 1000);
    } else {
      document.getElementById('layout-status').textContent = 'Fehler: ' + (res.msg || 'unbekannt');
    }
  }).catch(() => {
    document.getElementById('layout-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function rebootDevice() {
  if (!confirm('Tab5 wirklich neu starten? Nicht gespeicherte Änderungen gehen dabei verloren.')) return;
  document.getElementById('layout-status').textContent = 'Neustart angefordert...';
  fetch('/system/reboot', {method: 'POST'}).catch(() => {});
  // Die Verbindung bricht durch den Neustart normalerweise sofort ab -
  // das ist erwartet, kein Fehler. Kurz warten und dann die Seite neu
  // laden, in der Hoffnung, dass der Tab5 bis dahin wieder online ist
  // (im Heimnetz meist ~10-15s, je nach WLAN-Verbindungsdauer).
  setTimeout(() => location.reload(), 15000);
}

document.querySelectorAll('.widget-block').forEach(block => {
  const row = block.querySelector('.layout-row');
  row.querySelector('.position-select').addEventListener('change', () => {
    recomputeSpanOptions(row);
    recomputeRowSpanOptions(row);
  });
  wirePositionGrid(row);
  wireGeoSearch(block);
  wireAgsSearch(block);
});
