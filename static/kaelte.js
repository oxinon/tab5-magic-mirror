// Kälte-Seite ("/kaelte"): log p-h-Diagramm der Kälteanlage als SVG.
// Daten aus /api/lgph (lgph.py): Glockenkurve, Isothermen, Kreisprozess
// 1-2-3-4 und die Kennzahlen. Erwartet escHtml()/pollEvery() aus csrf.js.

const SVG_NS = 'http://www.w3.org/2000/svg';
const W = 900, H = 560;
const M = {l: 58, r: 16, t: 14, b: 40};

function el(tag, attrs, text) {
  const e = document.createElementNS(SVG_NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text != null) e.textContent = text;
  return e;
}

function niceTicksLog(pMin, pMax) {
  const out = [];
  let dec = Math.pow(10, Math.floor(Math.log10(pMin)));
  while (dec <= pMax) {
    [1, 2, 5].forEach(m => { const p = m * dec; if (p >= pMin && p <= pMax) out.push(p); });
    dec *= 10;
  }
  return out;
}

function niceTicksLin(a, b) {
  const step = (b - a) / 50 <= 9 ? 50 : 100;
  const out = [];
  for (let h = Math.ceil(a / step) * step; h <= b; h += step) out.push(h);
  return out;
}

function draw(d) {
  const svg = document.getElementById('lgph-svg');
  svg.innerHTML = '';
  if (!d.range) return;
  const r = d.range;
  const pw = W - M.l - M.r, ph = H - M.t - M.b;
  const lpMin = Math.log(r.p_min), lpMax = Math.log(r.p_max);
  const X = h => M.l + (h - r.h_min) / (r.h_max - r.h_min) * pw;
  const Y = p => M.t + (lpMax - Math.log(p)) / (lpMax - lpMin) * ph;
  const path = pts => pts.map((q, i) => (i ? 'L' : 'M') + X(q[0]).toFixed(1) + ' ' + Y(q[1]).toFixed(1)).join(' ');

  const defs = el('defs', {});
  const clip = el('clipPath', {id: 'plotclip'});
  clip.appendChild(el('rect', {x: M.l, y: M.t, width: pw, height: ph}));
  defs.appendChild(clip);
  svg.appendChild(defs);

  // Raster + Achsen
  const grid = el('g', {class: 'lgph-grid'});
  niceTicksLog(r.p_min, r.p_max).forEach(p => {
    grid.appendChild(el('line', {x1: M.l, x2: M.l + pw, y1: Y(p), y2: Y(p)}));
    svg.appendChild(el('text', {x: M.l - 8, y: Y(p) + 4, 'text-anchor': 'end', class: 'lgph-tick'}, String(p)));
  });
  niceTicksLin(r.h_min, r.h_max).forEach(h => {
    grid.appendChild(el('line', {x1: X(h), x2: X(h), y1: M.t, y2: M.t + ph}));
    svg.appendChild(el('text', {x: X(h), y: M.t + ph + 18, 'text-anchor': 'middle', class: 'lgph-tick'}, String(h)));
  });
  svg.appendChild(grid);
  svg.appendChild(el('rect', {x: M.l, y: M.t, width: pw, height: ph, class: 'lgph-frame'}));
  svg.appendChild(el('text', {x: M.l + 6, y: M.t + 16, class: 'lgph-axis'}, 'p (bar abs.)'));
  svg.appendChild(el('text', {x: M.l + pw, y: M.t + ph + 34, 'text-anchor': 'end', class: 'lgph-axis'}, 'h (kJ/kg)'));

  const plot = el('g', {'clip-path': 'url(#plotclip)'});
  // Isothermen
  (d.isotherms || []).forEach(it => {
    plot.appendChild(el('path', {d: path(it.line), class: 'lgph-iso'}));
    const wet = it.line[2];
    if (wet) plot.appendChild(el('text', {x: X(wet[0]) + 4, y: Y(wet[1]) - 4, class: 'lgph-isolabel'}, it.t + ' °C'));
  });
  // Glockenkurve
  plot.appendChild(el('path', {d: path(d.dome), class: 'lgph-dome'}));
  if (d.crit) plot.appendChild(el('circle', {cx: X(d.crit.h), cy: Y(d.crit.p), r: 3, class: 'lgph-crit'}));
  // Kreisprozess
  const pts = d.points || [];
  if (pts.length === 4) {
    if (d.isentrope) plot.appendChild(el('path', {d: path(d.isentrope), class: 'lgph-isentrope'}));
    const cyc = pts.map(p => [p.h, p.p]);
    cyc.push(cyc[0]);
    plot.appendChild(el('path', {d: path(cyc), class: 'lgph-cycle'}));
    const v = d.values || {};
    plot.appendChild(el('text', {x: X(pts[2].h) + 8, y: Y(pts[2].p) - 8, class: 'lgph-isolabel lgph-strong'},
      t('HD') + ' ' + (v.pc_gauge != null ? v.pc_gauge.toFixed(1) : '--') + ' bar · Tc ' + (v.tc != null ? v.tc.toFixed(1) : '--') + ' °C'));
    plot.appendChild(el('text', {x: X(pts[3].h) + 8, y: Y(pts[3].p) + 18, class: 'lgph-isolabel lgph-strong'},
      t('ND') + ' ' + (v.p0_gauge != null ? v.p0_gauge.toFixed(1) : '--') + ' bar · T0 ' + (v.t0 != null ? v.t0.toFixed(1) : '--') + ' °C'));
    pts.forEach(p => {
      const x = X(p.h), y = Y(p.p);
      plot.appendChild(el('circle', {cx: x, cy: y, r: 7, class: 'lgph-point'}));
      const dx = (p.n === 1 || p.n === 2) ? 12 : -22, dy = (p.n === 2 || p.n === 3) ? -10 : 20;
      plot.appendChild(el('text', {x: x + dx, y: y + dy, class: 'lgph-pnum'}, String(p.n)));
    });
  }
  svg.appendChild(plot);
}

function fmt(v, n) { return v == null ? '--' : Number(v).toFixed(n); }

function render(d) {
  document.getElementById('lgph-ref').textContent = d.table ? '(' + d.table + (d.assumed_refrigerant && d.ok ? ', ' + t('angenommen') : '') + ')' : '';
  const msg = document.getElementById('lgph-msg');
  msg.innerHTML = d.msg ? '<span class="pill ' + (d.ok ? 'warn' : 'bad') + '"><i>!</i>' + escHtml(d.msg) + '</span>' : '';
  draw(d);
  const v = d.values || {};
  const eer = v.eer != null ? '<span class="lgph-eer">EER <b>' + fmt(v.eer, 2) + '</b><small>' +
    escHtml(v.eer_source || '') + '</small></span>' : '';
  const hero = d.ok ? '<div class="lgph-hero"><span>COP <b>' + fmt(v.cop, 2) + '</b></span>' + eer + '</div>' : '';
  const lines = (d.lines || []).slice(d.ok ? 1 : 0);   // COP steht schon groß darüber
  document.getElementById('lgph-values').innerHTML = hero + lines.map(l =>
    '<div class="kv"><span>' + escHtml(l[0]) + '</span><span>' + escHtml(l[1]) + '</span></div>').join('');
  const names = {1: '1 Verdichter-Eintritt', 2: '2 Verdichter-Austritt', 3: '3 vor dem Ventil', 4: '4 Verdampfer-Eintritt'};
  document.querySelector('#lgph-points tbody').innerHTML = (d.points || []).map(p =>
    '<tr><td>' + t(names[p.n]) + '</td><td>' + fmt(p.p, 2) + '</td><td>' + fmt(p.t, 1) + '</td><td>' + fmt(p.h, 1) + '</td></tr>').join('');
}

function load() {
  return fetch('/api/lgph').then(r => r.json()).then(render).catch(() => {
    document.getElementById('lgph-msg').textContent = 'Gerät nicht erreichbar.';
  });
}

load();
pollEvery(load, 5000);
