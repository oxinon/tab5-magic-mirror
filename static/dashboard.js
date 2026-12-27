// JS für den Dashboard-Editor ("/dashboard", siehe web_server.py::
// _dashboard_page_html()/DASHBOARD_BODY). Ausgelagert aus einem
// Python-String (Optimierungs-Backlog Punkt 5/7).
// Erwartet window.PAGE_DATA.cols/rows (siehe kleines Inline-Script direkt
// vor dieser Datei im HTML - die einzigen pro Seitenaufruf wirklich
// dynamischen Werte hier, für das Positions-Raster und die Vorschau).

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
  const statusEl = block.querySelector('.f-logo-upload-status');
  block.querySelector('.f-file').value = path;
  const wid = (JSON.parse(block.dataset.widget || '{}').id) || '';
  const pid = (window.PAGE_DATA && PAGE_DATA.profileId) || '';
  fetch('/api/use-logo', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'filename=' + encodeURIComponent(name) + '&profile=' + encodeURIComponent(pid) + '&widget=' + encodeURIComponent(wid),
  }).then(r => r.json()).then(res => {
    const usedMsg = t('{n} wird verwendet - erscheint in ca. 1 s auf dem Tab5.', {n: name});
    statusEl.textContent = res.ok ? usedMsg : t('Fehler: {e}', {e: res.msg || t('unbekannt')});
    if (res.ok) logoShowExisting(buttonEl, name, usedMsg);
  }).catch(() => { statusEl.textContent = 'Gerät nicht erreichbar.'; });
}

function deleteLogo(buttonEl, name) {
  if (!confirm(t('Logo "{n}" wirklich löschen?', {n: name}))) return;
  fetch('/api/delete-logo', {
    method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'},
    body: 'filename=' + encodeURIComponent(name),
  }).then(r => r.json()).then(res => {
    const block = buttonEl.closest('.widget-block');
    if (res.ok) {
      loadLogoList(block);
    } else {
      alert(t('Löschen fehlgeschlagen: {e}', {e: res.msg || t('unbekannt')}));
    }
  }).catch(() => {
    alert(t('Gerät nicht erreichbar.'));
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
  // Als data:-URL laden (FileReader) statt blob:-URL: die Sicherheitsregeln
  // (Content-Security-Policy) der Tab5-Seiten erlauben Bilder nur von "self"
  // und "data:" - eine blob:-URL wurde blockiert, und JEDES Bild scheiterte
  // mit "Dieses Bild kann der Browser nicht lesen".
  statusEl.textContent = 'Bild wird gelesen...';
  const reader = new FileReader();
  reader.onerror = () => { statusEl.textContent = 'Datei konnte nicht gelesen werden.'; };
  reader.onload = () => {
    const img = new Image();
    img.onload = () => {
      block._logoImg = img;
      block._logoName = file.name.replace(/\.[^.]+$/, '');
      block._logoVector = /svg/i.test(file.type || file.name);
      logoConvert(inputEl);
    };
    img.onerror = () => { statusEl.textContent = t('Dieses Bild kann der Browser nicht lesen (Format: {f}).', {f: file.type || t('unbekannt')}); };
    img.src = reader.result;
  };
  reader.readAsDataURL(file);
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
    t('Neues Logo: {w} x {h} px, {k} KB - noch nicht hochgeladen.', {w: w, h: h, k: (block._logoBin.length / 1024).toFixed(0)});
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
  // Wie beim Core2: das Tab5 trägt die Datei direkt in diese Kachel ein und
  // baut das Dashboard neu auf - kein "Alles speichern" mehr nötig.
  const wid = (JSON.parse(block.dataset.widget || '{}').id) || '';
  const pid = (window.PAGE_DATA && PAGE_DATA.profileId) || '';
  const kb = (block._logoBin.length / 1024).toFixed(0);
  buttonEl.disabled = true;
  statusEl.textContent = t('Wird hochgeladen ({k} KB) ...', {k: kb});
  fetch('/api/upload-logo-bin?name=' + encodeURIComponent(name) + '&profile=' + encodeURIComponent(pid) +
        '&widget=' + encodeURIComponent(wid), {
    method: 'POST', headers: {'Content-Type': 'application/octet-stream'}, body: block._logoBin,
  }).then(r => r.json().catch(() => ({ok: false, msg: 'HTTP ' + r.status}))).then(res => {
    if (res.ok) {
      fileFieldEl.value = res.path;
      const enabledCb = block.querySelector('.enabled-cb');
      const off = enabledCb && !enabledCb.checked;
      statusEl.textContent = t('Hochgeladen: {w} x {h} px.', {w: res.w, h: res.h}) + ' ' + t(res.applied
        ? (off ? 'In der Kachel eingetragen - die Kachel ist aber ausgeschaltet: oben „An“ setzen und speichern.'
               : 'Erscheint in ca. 1 s auf dem Tab5.')
        : 'Bitte noch „Alles speichern“.');
      block._logoBin = null;
      loadLogoList(block);
    } else {
      buttonEl.disabled = false;
      statusEl.textContent = t('Fehler: {e}', {e: res.msg || t('unbekannt')});
    }
  }).catch(() => { buttonEl.disabled = false; statusEl.textContent = t('Gerät nicht erreichbar.'); });
}

function logoShowExisting(buttonEl, name, note) {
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
    statusEl.textContent = note || t('Vorschau: {n} ({w} x {h} px).', {n: name, w: w, h: h});
  }).catch(() => { statusEl.textContent = t('Vorschau von {n} nicht möglich.', {n: name}); });
}

document.querySelectorAll('.f-logo-list').forEach(el => {
  const block = el.closest('.widget-block');
  loadLogoList(block);
  // aktuell verwendetes Logo gleich in der Vorschau zeigen (wie beim Core2)
  // nur ein wirklich hochgeladenes Logo (Pfad mit Ordner) - der Platzhalter "logo1.bin" ab Werk existiert nicht
  const curPath = block.querySelector('.f-file').value || '';
  if (curPath.indexOf('/') >= 0) logoShowExisting(el, curPath.split('/').pop());
});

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

// ---------------------------------------------------------------------
// Aufgeräumter Editor: aktive Kacheln oben (#active-rows), ausgeschaltete
// in der Bibliothek (#widget-library), Raster-Vorschau, ein Menü
// "+ Kachel hinzufügen". Neue Kacheln entstehen aus serverseitig
// gerenderten <template id="tpl-TYP">-Vorlagen (web_server.py::
// _add_menu_html) - dieselbe Funktion wie für gespeicherte Zeilen.
// ---------------------------------------------------------------------
let newTileCounter = 0;

function addTile(type) {
  const tpl = document.getElementById('tpl-' + type);
  if (!tpl) return;
  const newId = type + '_' + Date.now().toString(36) + (newTileCounter++);
  const holder = document.createElement('div');
  holder.innerHTML = tpl.innerHTML.split('__NEWID__').join(newId);
  const block = holder.firstElementChild;
  copyLgphSettings(block);
  document.getElementById('active-rows').appendChild(block);
  wireBlock(block);
  updateEditorState();
  block.classList.add('flash');
  block.scrollIntoView({behavior: 'smooth', block: 'center'});
  setTimeout(() => block.classList.remove('flash'), 1600);
}

// Neue log-p-h-Kachel (Diagramm oder Leistungsdaten): Einstellungen einer
// vorhandenen log-p-h-Kachel übernehmen (eingeschaltete zuerst), damit beide
// mit demselben Kältemittel, Volumenstrom ... rechnen.
const LGPH_FIELDS = ['.f-lgph-ref', '.f-lgph-pmode', '.f-lgph-eta', '.f-lgph-flow', '.f-lgph-cp',
  '.f-lgph-meters', '.f-lgph-etam'];
function copyLgphSettings(block) {
  if (!block.querySelector('.f-lgph-ref')) return;
  const src = document.querySelector('#active-rows .f-lgph-ref') || document.querySelector('.f-lgph-ref');
  if (!src) return;
  const from = src.closest('.widget-block');
  if (!from) return;
  LGPH_FIELDS.forEach(cls => {
    const a = from.querySelector(cls), b = block.querySelector(cls);
    if (a && b) b.value = a.value;
  });
}

function wireBlock(block) {
  const row = block.querySelector('.layout-row');
  const pos = row.querySelector('.position-select');
  pos.addEventListener('change', () => {
    recomputeSpanOptions(row);
    recomputeRowSpanOptions(row);
    renderPreview();
  });
  wirePositionGrid(row);
  wireGeoSearch(block);
  wireAgsSearch(block);
  const chartSensor = block.querySelector('.f-chart-sensor');
  if (chartSensor) chartSensorChanged(chartSensor);
  const cb = row.querySelector('.enabled-cb');
  cb.addEventListener('change', () => moveOnToggle(block, cb.checked));
  recomputeSpanOptions(row);
  recomputeRowSpanOptions(row);
}

// An/Aus verschiebt die Zeile zwischen "Auf diesem Dashboard" und der Bibliothek
function moveOnToggle(block, enabled) {
  if (enabled) {
    document.getElementById('active-rows').appendChild(block);
  } else {
    document.getElementById('library-recent').prepend(block);
  }
  updateEditorState();
}

function updateEditorState() {
  const active = document.querySelectorAll('#active-rows .widget-block').length;
  const lib = document.querySelectorAll('#widget-library .widget-block').length;
  const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text; };
  set('active-count', '(' + active + ')');
  set('library-count', '(' + lib + ')');
  const empty = document.getElementById('active-empty');
  if (empty) empty.style.display = active ? 'none' : '';
  document.querySelectorAll('#widget-library details.widget-category').forEach(cat => {
    const n = cat.querySelectorAll('.widget-block').length;
    const cnt = cat.querySelector('.category-count');
    if (cnt) cnt.textContent = '(' + n + ')';
    cat.style.display = n ? '' : 'none';
  });
  renderPreview();
}

function blockTitle(block) {
  const titleEl = block.querySelector('.layout-row .title-input');
  const labelEl = block.querySelector('.layout-row .layout-row-label');
  const typeSel = block.querySelector('.layout-row .type-select');
  const own = titleEl && titleEl.value.trim();
  if (own) return own;
  // Kurzform für die Vorschau: Klammerzusatz weg, bei Klima/Luftqualität die Quelle dazu
  let text = labelEl ? labelEl.textContent.trim().replace(/\s*\(.*\)\s*$/, '') :
    (typeSel ? typeSel.options[typeSel.selectedIndex].text : 'Kachel');
  text = t(text);   // Vorschau läuft vor der Übersetzung der Seite
  const src = block.querySelector('.f-tile-sensor');
  if (src) text += ' - ' + t(src.options[src.selectedIndex].text.replace(/^Extern \d: /, '').replace(/^SensorHub: /, 'Hub ').replace(/ \(.*\)$/, ''));
  return text;
}

function blockSpan(row, cls) {
  const el = row.querySelector('.' + cls + ':checked');
  return el ? parseInt(el.value, 10) : 1;
}

// Größte erlaubte Breite/Höhe einer Kachel (Typ-Grenze aus data-type-max,
// begrenzt durch den Platz bis zum Rand)
function spanMax(block, groupCls, total, start) {
  const group = block.querySelector('.layout-row .' + groupCls);
  const typeMax = group ? parseInt(group.dataset.typeMax || '1', 10) : 1;
  return Math.max(1, Math.min(typeMax, total - start + 1));
}

// Rasterzelle (Zeile/Spalte, 1-basiert) unter dem Zeiger
function previewCellAt(box, x, y) {
  const rect = box.getBoundingClientRect();
  const cols = PAGE_DATA.cols, rows = PAGE_DATA.rows;
  const c = Math.floor((x - rect.left) / (rect.width / cols)) + 1;
  const r = Math.floor((y - rect.top) / (rect.height / rows)) + 1;
  return {r: Math.max(1, Math.min(rows, r)), c: Math.max(1, Math.min(cols, c))};
}

function setBlockPosition(block, r, c) {
  const row = block.querySelector('.layout-row');
  const input = row.querySelector('.position-select');
  const pos = 'r' + r + '-c' + c;
  if (input.value === pos) return;
  input.value = pos;
  row.querySelectorAll('.pos-cell').forEach(cell => cell.classList.toggle('selected', cell.dataset.pos === pos));
  input.dispatchEvent(new Event('change'));   // Breite/Höhe neu begrenzen + Vorschau
}

function setBlockSpan(block, cls, value) {
  const radio = block.querySelector('.layout-row .' + cls + '[value="' + value + '"]');
  if (radio && !radio.checked) { radio.checked = true; return true; }
  return false;
}

function startPreviewDrag(e, el, tile, mode, onClick) {
  if (e.button !== undefined && e.button !== 0) return;
  e.preventDefault();
  e.stopPropagation();
  const box = document.getElementById('layout-preview');
  const sx = e.clientX, sy = e.clientY;
  let moved = false;
  let cell = null;
  el.setPointerCapture && el.setPointerCapture(e.pointerId);
  el.classList.add('dragging');
  const onMove = ev => {
    if (!moved && Math.abs(ev.clientX - sx) + Math.abs(ev.clientY - sy) < 6) return;
    moved = true;
    const at = previewCellAt(box, ev.clientX, ev.clientY);
    if (mode === 'move') {
      // Kachel bleibt ganz im Raster
      const c = Math.min(at.c, PAGE_DATA.cols - tile.cs + 1);
      const r = Math.min(at.r, PAGE_DATA.rows - tile.rs + 1);
      cell = {r, c};
      el.style.gridArea = r + ' / ' + c + ' / span ' + tile.rs + ' / span ' + tile.cs;
    } else {
      const cs = Math.max(1, Math.min(at.c - tile.c + 1, spanMax(tile.block, 'span-radio-group', PAGE_DATA.cols, tile.c)));
      const rs = Math.max(1, Math.min(at.r - tile.r + 1, spanMax(tile.block, 'row-span-radio-group', PAGE_DATA.rows, tile.r)));
      cell = {cs, rs};
      el.style.gridArea = tile.r + ' / ' + tile.c + ' / span ' + rs + ' / span ' + cs;
    }
  };
  const onUp = () => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    window.removeEventListener('pointercancel', onUp);
    el.classList.remove('dragging');
    if (!moved) { if (onClick) onClick(); return; }
    if (cell && mode === 'move') {
      setBlockPosition(tile.block, cell.r, cell.c);
    } else if (cell) {
      setBlockSpan(tile.block, 'span-radio', cell.cs);
      setBlockSpan(tile.block, 'row-span-radio', cell.rs);
    }
    renderPreview();
    const status = document.getElementById('layout-status');
    if (status) status.textContent = 'Geändert - zum Übernehmen "Alles speichern".';
  };
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
  window.addEventListener('pointercancel', onUp);
}

function renderPreview() {
  const box = document.getElementById('layout-preview');
  if (!box) return;
  const cols = PAGE_DATA.cols, rows = PAGE_DATA.rows;
  const occupied = {};
  const tiles = [];
  document.querySelectorAll('#active-rows .widget-block').forEach(block => {
    const row = block.querySelector('.layout-row');
    const m = /r(\d+)-c(\d+)/.exec(row.querySelector('.position-select').value) || [0, 1, 1];
    const r = parseInt(m[1], 10), c = parseInt(m[2], 10);
    const cs = Math.max(1, Math.min(blockSpan(row, 'span-radio'), cols - c + 1));
    const rs = Math.max(1, Math.min(blockSpan(row, 'row-span-radio'), rows - r + 1));
    const t = {block, r, c, cs, rs, conflict: false};
    for (let rr = r; rr < r + rs; rr++) {
      for (let cc = c; cc < c + cs; cc++) {
        const key = rr + '-' + cc;
        if (occupied[key]) { occupied[key].conflict = true; t.conflict = true; } else { occupied[key] = t; }
      }
    }
    tiles.push(t);
  });
  box.innerHTML = '';
  for (let rr = 1; rr <= rows; rr++) {
    for (let cc = 1; cc <= cols; cc++) {
      if (occupied[rr + '-' + cc]) continue;
      const cell = document.createElement('div');
      cell.className = 'preview-empty';
      cell.style.gridArea = rr + ' / ' + cc;
      cell.title = t('frei') + ' (r' + rr + '-c' + cc + ')';
      box.appendChild(cell);
    }
  }
  // Kacheln mit identischer Fläche zu EINEM Feld zusammenfassen ("A / B"),
  // sonst würden sich die Beschriftungen überdecken
  // (gleiche linke obere Ecke -> ein Feld in der Größe der größten Kachel)
  const byArea = {};
  tiles.forEach(t => {
    const key = t.r + '-' + t.c;
    (byArea[key] = byArea[key] || []).push(t);
  });
  Object.keys(byArea).forEach(key => {
    const group = byArea[key];
    const t0 = group[0];
    const area = t0.r + ' / ' + t0.c + ' / span ' + Math.max(...group.map(t => t.rs)) +
      ' / span ' + Math.max(...group.map(t => t.cs));
    const el = document.createElement('div');
    el.className = 'preview-tile' + (group.some(t => t.conflict) ? ' conflict' : '');
    el.style.gridArea = area;
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    const label = document.createElement('span');
    label.textContent = group.map(t => blockTitle(t.block)).join(' / ');
    el.appendChild(label);
    el.title = label.textContent + ' - ' + t('ziehen zum Verschieben');
    let next = 0;
    const jump = () => {
      // mehrfach antippen springt reihum zu allen Kacheln dieses Feldes
      const t = group[next++ % group.length];
      t.block.scrollIntoView({behavior: 'smooth', block: 'center'});
      t.block.classList.add('flash');
      setTimeout(() => t.block.classList.remove('flash'), 1600);
    };
    el.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); jump(); } });
    // Drag & Drop: ziehen verschiebt, Ecke unten rechts ändert die Größe
    const target = group[0];
    const maxC = spanMax(target.block, 'span-radio-group', cols, target.c);
    const maxR = spanMax(target.block, 'row-span-radio-group', rows, target.r);
    if (maxC > 1 || maxR > 1) {
      const handle = document.createElement('span');
      handle.className = 'preview-resize';
      handle.title = 'Größe ändern';
      el.appendChild(handle);
      handle.addEventListener('pointerdown', e => startPreviewDrag(e, el, target, 'resize', null));
    }
    el.addEventListener('pointerdown', e => {
      if (e.target.classList.contains('preview-resize')) return;
      startPreviewDrag(e, el, target, 'move', jump);
    });
    box.appendChild(el);
  });
  const warn = document.getElementById('preview-warning');
  const n = tiles.filter(t => t.conflict).length;
  if (warn) warn.textContent = n ? '- ' + t('{n} Kacheln liegen übereinander - bitte eine verschieben oder ausschalten', {n: n}) : '';
}

// Klima: Adressfeld nur bei Quelle "Anderes Gerät"
function tileSensorChanged(sel) {
  const wrap = sel.closest('.widget-details').querySelector('.f-url-wrap');
  if (wrap) wrap.style.display = sel.value === 'url' ? '' : 'none';
}

// Diagramm/Gauge: bei Quelle "SensorHub: Anlage" nur die Anlagenwerte als
// Messgröße anbieten, sonst nur die BME-Werte
function chartSensorChanged(sel) {
  const block = sel.closest('.widget-details') || sel.closest('.widget-block');
  const metric = block && block.querySelector('.f-chart-metric');
  if (!metric) return;
  const plant = sel.value === 'hubplant';
  let firstVisible = null;
  metric.querySelectorAll('optgroup').forEach(og => {
    const show = (og.dataset.group === 'plant') === plant;
    og.hidden = !show;
    og.disabled = !show;
    if (show && !firstVisible) firstVisible = og.querySelector('option');
  });
  const cur = metric.options[metric.selectedIndex];
  if ((!cur || cur.parentElement.disabled) && firstVisible) metric.value = firstVisible.value;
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
        selectedEl.textContent = t('Aktuell: {l}', {l: r.label}) + ' (' + r.latitude.toFixed(4) + ', ' + r.longitude.toFixed(4) + ')';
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
        selectedEl.textContent = t('Regionalschlüssel (ARS): {a}', {a: r.ars}) + ' (' + r.label + ')';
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
    widget.max_items = Math.max(1, Math.min(15, parseInt(block.querySelector('.f-max-items').value || '5', 10) || 5));
    const rotEl = block.querySelector('.f-rotation');
    if (rotEl) widget.rotation_s = Math.max(4, Math.min(120, parseInt(rotEl.value || '8', 10) || 8));
    const textEl = block.querySelector('.f-news-text');
    if (textEl) widget.show_text = textEl.checked;
    const titleEl = block.querySelector('.f-title');
    if (titleEl) widget.title = titleEl.value.trim().slice(0, 24);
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
  } else if (type === 'climate' || type === 'air_quality') {
    const sensorEl = block.querySelector('.f-tile-sensor');
    if (sensorEl) widget.sensor = sensorEl.value;
    const urlEl = block.querySelector('.f-base-url');
    if (urlEl && widget.sensor === 'url') widget.base_url = urlEl.value.trim();
    const titleEl = block.querySelector('.title-input');
    if (titleEl) widget.title = titleEl.value.trim();
  } else if (type === 'hub_lgph' || type === 'hub_lgph_values') {
    // log p-h-Diagramm / -Leistungsdaten: Kältemittel, Druckart, Wirkungsgrad, Wasser-Volumenstrom
    const num = (cls, dflt, lo, hi) => {
      const v = parseFloat(block.querySelector(cls).value);
      return isNaN(v) ? dflt : Math.min(hi, Math.max(lo, v));
    };
    widget.refrigerant = block.querySelector('.f-lgph-ref').value;
    widget.pressure_mode = block.querySelector('.f-lgph-pmode').value;
    widget.eta_is = num('.f-lgph-eta', 0.7, 0.3, 1);
    widget.water_flow_m3h = num('.f-lgph-flow', 0, 0, 10000);
    widget.water_cp = num('.f-lgph-cp', 4.19, 2, 4.3);
    widget.energy_meters = block.querySelector('.f-lgph-meters').value.split(',').map(s => s.trim()).filter(Boolean);
    widget.eta_motor = num('.f-lgph-etam', 0.9, 0.5, 1);
    const titleEl = block.querySelector('.title-input');
    if (titleEl) widget.title = titleEl.value.trim();
  } else if (type.indexOf('hub_') === 0) {
    // Alle CM4-SensorHub-Kacheln: Titel, bei Klima/Luftqualität zusätzlich der Sensor-Slot
    const sensorEl = block.querySelector('.f-hub-sensor');
    if (sensorEl) widget.sensor = sensorEl.value;
    const titleEl = block.querySelector('.title-input');
    if (titleEl) widget.title = titleEl.value.trim();
  } else if (type === 'pressure_diff') {
    // Fester Aufbau (Differenzdruck des SensorHubs) - nur Zeitraum +
    // optionaler Titel sind hier wählbar.
    widget.source = 'hub';
    widget.range_s = parseInt(block.querySelector('.f-chart-range').value, 10);
    const titleEl = block.querySelector('.title-input');
    if (titleEl) widget.title = titleEl.value.trim();
  } else if (type === 'relay_pair') {
    // Atom-Schalter: zwei frei beschriftbare Relais direkt in der Zeile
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
      rotate: (document.getElementById('profile-rotate') || {checked: true}).checked,
      layout: PAGE_DATA.layout,
      portrait_rows: document.getElementById('portrait-rows') ? parseInt(document.getElementById('portrait-rows').value, 10) : null,
      widgets: widgets,
    }),
  }).then(r => r.json()).then(res => {
    if (res.ok) {
      document.getElementById('layout-status').textContent =
        t('Gespeichert um {t} - wirkt sofort.', {t: new Date().toLocaleTimeString(LOCALE)});
      // Hochkant-Raster (2x4/2x5) geändert: Seite mit dem neuen Raster neu laden
      const rowsEl = document.getElementById('portrait-rows');
      if (rowsEl && parseInt(rowsEl.value, 10) !== PAGE_DATA.rows) setTimeout(() => location.reload(), 600);
    } else {
      document.getElementById('layout-status').textContent = t('Fehler: {e}', {e: res.msg || t('unbekannt')});
    }
  }).catch(() => {
    document.getElementById('layout-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function saveDisplaySettings() {
  const num = id => { const v = parseInt(document.getElementById(id).value, 10); return isNaN(v) ? 0 : v; };
  fetch('/dashboard/display-settings', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      orientation: document.getElementById('disp-orientation').value,
      flip: document.getElementById('disp-flip').checked,
      show_tabs: document.getElementById('disp-tabs').checked,
      swipe: document.getElementById('disp-swipe').checked,
      auto_rotate_s: num('disp-rotate'),
      auto_rotate_pause_s: num('disp-pause'),
    }),
  }).then(r => r.json()).then(res => {
    const el = document.getElementById('display-status');
    if (!res.ok) { el.textContent = 'Fehler beim Speichern.'; return; }
    el.textContent = t(res.reboot ? 'Gespeichert um {t} - die Ausrichtung wirkt nach einem Neustart.' : 'Gespeichert um {t} - wirkt sofort.',
      {t: new Date().toLocaleTimeString(LOCALE)});
    if (res.reboot && confirm(t('Ausrichtung geändert. Tab5 jetzt neu starten?'))) {
      fetch('/system/reboot', {method: 'POST'}).catch(() => {});
      el.textContent = 'Neustart angefordert - Seite lädt in 15 s neu.';
      setTimeout(() => location.href = '/dashboard', 15000);
    }
  }).catch(() => {
    document.getElementById('display-status').textContent = 'Gerät nicht erreichbar.';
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
      document.getElementById('layout-status').textContent = t('Fehler: {e}', {e: res.msg || t('unbekannt')});
    }
  }).catch(() => {
    document.getElementById('layout-status').textContent = 'Gerät nicht erreichbar.';
  });
}

function rebootDevice() {
  if (!confirm(t('Tab5 wirklich neu starten? Nicht gespeicherte Änderungen gehen dabei verloren.'))) return;
  document.getElementById('layout-status').textContent = 'Neustart angefordert...';
  fetch('/system/reboot', {method: 'POST'}).catch(() => {});
  // Die Verbindung bricht durch den Neustart normalerweise sofort ab -
  // das ist erwartet, kein Fehler. Kurz warten und dann die Seite neu
  // laden, in der Hoffnung, dass der Tab5 bis dahin wieder online ist
  // (im Heimnetz meist ~10-15s, je nach WLAN-Verbindungsdauer).
  setTimeout(() => location.reload(), 15000);
}

document.querySelectorAll('#dashboard-layout-rows .widget-block').forEach(wireBlock);
// Titel/Breite/Höhe ändern -> Vorschau nachziehen
const layoutRoot = document.getElementById('dashboard-layout-rows');
if (layoutRoot) {
  layoutRoot.addEventListener('input', e => { if (e.target.classList.contains('title-input')) renderPreview(); });
  layoutRoot.addEventListener('change', e => {
    if (e.target.classList.contains('span-radio') || e.target.classList.contains('row-span-radio') ||
        e.target.classList.contains('type-select')) renderPreview();
  });
}
updateEditorState();
