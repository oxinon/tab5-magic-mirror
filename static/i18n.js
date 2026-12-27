/* =====================================================================
   TAB5 – Mehrsprachigkeit der Web-UI (i18n.js), nach der oxinon-Designvorlage
   Im <head> einbinden, NACH /ui.js und VOR den Stylesheets.

   Ausgangssprache ist der Text im HTML (hier Deutsch). Für Englisch wird
   /static/en.js geladen, das window.I18N_PACK setzt:
       window.I18N_PACK = { comma: false, T: { 'Menü': 'Menu', … }, H: { … }, S: { … } };
   Schlüssel ist der deutsche Text selbst – so bleibt das HTML lesbar und
   es braucht keine data-i18n-Attribute:
     T  Text (Textknoten, placeholder/title/aria-label/alt, t() im JS)
     H  HTML eines Elements mit Inline-Auszeichnung (<b>, <code>, <a> …),
        Leerraum zusammengefasst
     S  Texte in den JSON-Antworten des Tab5 ({0} {1} … = eingesetzte Werte)
   Im JavaScript:
       t('Stand vor {a}', { a: '12 s' })   →  'Updated 12 s ago'
       fmt(12.345, 1)                      →  '12,3' (Deutsch) bzw. '12.3'
       LOCALE                              →  'de-DE' bzw. 'en-GB' für toLocaleString
   Nachgeladene Inhalte übersetzt ein MutationObserver von selbst (genauer
   Text-Treffer); Texte mit eingesetzten Werten laufen über t(). Die Texte in
   den JSON-Antworten übersetzt der Browser beim Lesen (Wörterbuch S) – auf
   dem Tab5 selbst läuft dafür nichts.
   Die Sprache der Web-UI ist unabhängig von der Sprache des Tab5-Bildschirms
   (System → Anzeige).
   ===================================================================== */
(function () {
    const SUP = ['de', 'en'];
    const pick = l => { l = String(l || '').toLowerCase(); return SUP.find(s => l === s || l.startsWith(s + '-')) || null; };
    let saved = null; try { saved = localStorage.getItem('oxinonLang'); } catch (e) { }
    const LANG = window.APP_LANG = (SUP.includes(saved) ? saved : null) || pick(navigator.language) || 'en';
    document.documentElement.lang = LANG;
    window.LOCALE = LANG === 'de' ? 'de-DE' : 'en-GB';

    // Sprachpaket synchron laden
    const BASE = 'de';
    if (LANG !== BASE) document.write('<script src="/static/' + LANG + '.js"><\/script>');

    const pack = () => window.I18N_PACK || { T: {}, H: {} };
    const norm = s => String(s).replace(/\s+/g, ' ').trim();
    window.t = function (key, vars, fallback) {
        let s = LANG === BASE ? null : pack().T[key];
        if (s == null) s = fallback != null ? fallback : key;
        if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => vars[k] != null ? vars[k] : m);
        return s;
    };
    window.fmt = function (v, digits) {
        if (v == null || v === '' || !isFinite(v)) return '–';
        const s = Number(v).toFixed(digits == null ? 1 : digits);
        return LANG === 'de' ? s.replace('.', ',') : s;
    };

    // ── Automatische Übersetzung (nur wenn nicht Deutsch) ──────────────
    const SKIP = /^(SCRIPT|STYLE|TEXTAREA|CODE|PRE)$/;
    const INLINE = /^(B|I|EM|STRONG|CODE|A|SUB|SUP|BR|SMALL|KBD|U)$/;
    const ATTRS = ['placeholder', 'title', 'aria-label', 'alt'];
    const miss = window.I18N_MISSING = new Set();     // Hilfe beim Pflegen: fehlende Texte
    const hasWord = s => /[A-Za-zÄÖÜäöüß]{2}/.test(s);
    function trText(n) {
        const v = n.nodeValue, k = norm(v);
        if (!k || !hasWord(k)) return;
        const T = pack().T, e = T[k];
        if (e != null) { if (e !== k) { const m = v.match(/^(\s*)[\s\S]*?(\s*)$/); n.nodeValue = m[1] + e + m[2]; } }
        else miss.add(k);
    }
    function inlineOnly(el) {
        let txt = false;
        for (const c of el.childNodes) {
            if (c.nodeType === 3) { if (hasWord(c.nodeValue)) txt = true; }
            else if (c.nodeType === 1) { if (!INLINE.test(c.tagName) || (c.id && c.tagName !== 'CODE') || c.querySelector('[id]:not(code)')) return false; }
        }
        return txt;
    }
    function walk(el) {
        if (el.nodeType === 3) { if (!el.parentNode || !SKIP.test(el.parentNode.nodeName)) trText(el); return; }
        if (el.nodeType !== 1 || SKIP.test(el.tagName) || (el.hasAttribute && el.hasAttribute('data-noi18n'))) return;
        const T = pack().T, H = pack().H || {};
        for (const a of ATTRS) if (el.hasAttribute(a)) { const k = norm(el.getAttribute(a)); if (T[k] != null) el.setAttribute(a, T[k]); else if (hasWord(k) && a !== 'alt') miss.add(k); }
        if (el.children.length && !el.id && inlineOnly(el)) {
            const k = norm(el.innerHTML);
            if (H[k] != null) { el.innerHTML = H[k]; return; }
            miss.add('HTML: ' + k);
        }
        for (const c of [...el.childNodes]) walk(c);
    }
    function apply(root) {
        const T = pack().T;
        root.querySelectorAll('[data-i18n]').forEach(e => { const v = T[e.dataset.i18n]; if (v != null) e.textContent = v; });
        root.querySelectorAll('[data-i18n-html]').forEach(e => { const v = (pack().H || {})[e.dataset.i18nHtml] || T[e.dataset.i18nHtml]; if (v != null) e.innerHTML = v; });
        root.querySelectorAll('[data-i18n-attr]').forEach(e => e.dataset.i18nAttr.split(';').forEach(p => {
            const [a, k] = p.split(':').map(x => x.trim()); const v = T[k]; if (a && v != null) e.setAttribute(a, v); }));
        walk(root.body || root);
        const tt = document.querySelector('title'); if (tt) { const v = T[norm(tt.textContent)]; if (v != null) document.title = v; }
    }
    let busy = false;
    function observe() {
        new MutationObserver(ms => {
            if (busy) return; busy = true;
            try {
                for (const m of ms) {
                    if (m.type === 'characterData') trText(m.target);
                    else m.addedNodes.forEach(n => walk(n));
                    if (m.type === 'attributes' && m.target.nodeType === 1) { const a = m.attributeName, k = norm(m.target.getAttribute(a) || ''), v = pack().T[k]; if (v != null && v !== k) m.target.setAttribute(a, v); }
                }
            } finally { busy = false; }
        }).observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    }
    // ── Server-Texte in den JSON-Antworten (Wörterbuch S) ──────────────
    // Maschinenschnittstellen und Einstellungen bleiben unverändert (nur deren "msg" wird übersetzt)
    // Antworten mit Inhalten des Nutzers oder fremder Dienste (Nachrichten, Orte, Home Assistant, Notizen,
    // Einstellungen) und Maschinenschnittstellen bleiben unverändert – nur deren "msg" wird übersetzt
    const RAW = /^\/(api\/(all|data|settings|ha-states|geocode|ags-search|list-logos|widget-snapshot)\b|static\/|notes\b)/;
    const KEEP = new Set(['verdict', 'summary_source', 'tile', 'sensor', 'metric', 'entity', 'entity_id', 'unit', 'ticker', 'currency', 'items', 'name', 'device', 'model', 'description', 'author', 'text', 'events', 'warnings', 'regions', 'containers', 'station_name', 'path', 'id', 'ids', 'key', 'keys', 'type', 'kind', 'mode', 'role', 'function', 'level', 'code', 'msg_code', 'unit', 'url',
        'host', 'ip', 'mac', 'netmask', 'gateway', 'dns', 'ssid', 'hostname', 'address', 'schema', 'source', 'state', 'status', 'channel',
        'registers', 'refrigerants', 'water_type', 'medium', 'ref_kind', 'kw_source', 'label_in', 'label_out', 'a', 'b',
        'device_name', 'name_cfg', 'match_name', 'on_text', 'off_text', 'settings', 'config', 'roles', 'presets', 'trigger', 'detect',
        'prompt', 'model_id', 'first_day', 'last_day', 'error_raw', 'headline', 'summary', 'alarms', 'title']);
    // Wörter der Ausgangssprache: zeigen, wie viel nach dem Übersetzen noch unübersetzt ist
    const EN_W = /(?:^|[^A-Za-zÄÖÜäöüß])(der|die|das|und|oder|nicht|kein|keine|ist|sind|war|von|zu|mit|für|bei|nach|vor|seit|bis|nur|als|noch|wird|werden|bitte|fehlt)(?=$|[^A-Za-zÄÖÜäöüß])/gi;
    const ABBR = ['z.B.', 'z. B.', 'd.h.', 'ca.', 'min.', 'max.', 'abs.', 'Nr.', 'inkl.', 'evtl.', 'ggf.', 'usw.', 'bzw.'];
    const SEPS = [' · ', '; ', ' – ', ' - ', ': ', ', ', ' / ', ' -> ', ' → ', ' und '];
    let SRV = null;
    function srv() {
        if (SRV) return SRV;
        const S = pack().S || {}, exact = {}, tmpl = [], W = /[A-Za-zÄÖÜäöüß]{3,}/g, src = new Set(), dst = new Set();
        const rxEsc = x => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        for (const k in S) {
            (k.match(W) || []).forEach(w => src.add(w.toLowerCase())); (S[k].match(W) || []).forEach(w => dst.add(w.toLowerCase()));
            if (k.indexOf('{') < 0) { exact[k] = S[k]; continue; }
            const parts = k.split(/\{(\w+)\}/), names = []; let rx = '', lit = 0;
            parts.forEach((p, i) => { if (i % 2 === 0) { rx += rxEsc(p); lit += p.length; } else { names.push(p); rx += '([\\s\\S]*?)'; } });
            tmpl.push({ lit, rx: new RegExp('^' + rx + '$'), names, out: S[k] });
        }
        tmpl.sort((a, b) => b.lit - a.lit);
        return SRV = { exact, tmpl, vocab: new Set([...src].filter(w => !dst.has(w))), cache: new Map() };
    }
    // wie viel Englisch übrig ist (kleiner = besser)
    const score = s => (s.match(EN_W) || []).length + (s.match(/[A-Za-zÄÖÜäöüß]{3,}/g) || []).filter(w => srv().vocab.has(w.toLowerCase())).length;
    const NUM = /^[+\-−]?\d+(?:[.,]\d+)?$/;
    function part(g, d) {
        if (!g || !g.trim()) return g;
        const m = g.match(/^(\s*)([\s\S]*?)(\s*)$/);
        return m[1] + (NUM.test(m[2]) ? m[2] : tr(m[2], d + 1)) + m[3];
    }
    function templates(s, d) {
        const out = [];
        for (const x of srv().tmpl) {
            const m = s.match(x.rx); if (!m) continue;
            const v = {}; x.names.forEach((n, i) => v[n] = part(m[i + 1], d));
            out.push(x.out.replace(/\{(\w+)\}/g, (a, n) => v[n] != null ? v[n] : a));
            if (out.length >= 6) break;
        }
        return out;
    }
    const best = c => c.reduce((a, b) => score(b) < score(a) ? b : a);
    function tr(s, d) {
        d = d || 0;
        if (typeof s !== 'string' || !/[A-Za-z]{2}/.test(s)) return s;
        const C = srv().cache;
        if (!d && C.has(s)) return C.get(s);
        const m = s.match(/^(\s*)([\s\S]*?)(\s*)$/), core = m[2];
        let r = core;
        if (srv().exact[core] != null) r = srv().exact[core];
        else {
            const cand = templates(core, d);
            if (!(cand.length && (!score(best(cand)) || d > 6)) && d <= 6) {
                if (core.endsWith('.') && !core.endsWith('..')) {
                    const e = srv().exact[core.slice(0, -1)]; const tt = e != null ? [e] : templates(core.slice(0, -1), d);
                    if (tt.length) cand.push(best(tt) + '.');
                }
                let pr = core; ABBR.forEach((x, i) => { pr = pr.split(x).join('\u0001' + i + '\u0002'); });
                const sent = pr.replace(/([.!?])\s+(?=[A-Z„"(0-9])/g, '$1\u0003').split('\u0003')
                    .map(x => x.replace(/\u0001(\d+)\u0002/g, (q, i) => ABBR[i]));
                if (sent.length > 1) { const rs = sent.map(x => tr(x, d + 1)); if (rs.join() !== sent.join()) cand.push(rs.join(' ')); }
                for (const sep of SEPS) if (core.indexOf(sep) >= 0) {
                    const ps = core.split(sep), rs = ps.map(p => part(p, d));
                    if (rs.join() !== ps.join()) cand.push(rs.join(sep === ' und ' ? ' and ' : sep));
                }
                const pm = core.match(/^([\s\S]*?)\s*\(([^()]*)\)([.:]?)$/);
                if (pm && pm[1]) { const a = tr(pm[1], d + 1), b = part(pm[2], d); if (a !== pm[1] || b !== pm[2]) cand.push(a + ' (' + b + ')' + pm[3]); }
            }
            if (cand.length) { const b = best(cand); if (score(b) <= score(core)) r = b; }
        }
        r = m[1] + r + m[3];
        if (!d) { if (C.size > 3000) C.clear(); C.set(s, r); }
        return r;
    }
    const finish = s => s;
    function trJSON(o, k) {
        if (k != null && KEEP.has(k)) return o;
        if (typeof o === 'string') return o.indexOf('\n') >= 0 ? o.split('\n').map(l => l.trim() ? finish(tr(l)) : l).join('\n') : finish(tr(o));
        if (Array.isArray(o)) return o.map(x => trJSON(x, k));
        if (o && typeof o === 'object') { const r = {}; for (const kk in o) r[kk] = trJSON(o[kk], kk); return r; }
        return o;
    }
    window.trServer = s => LANG === BASE ? s : finish(tr(String(s)));

    window.I18N = { lang: LANG, apply: (root) => { if (LANG !== BASE) apply(root || document); } };
    if (LANG === BASE) return;
    // jede JSON-Antwort des SensorHub läuft durch den Übersetzer
    const json0 = Response.prototype.json;
    Response.prototype.json = function () {
        let path = ''; try { path = new URL(this.url).pathname; } catch (e) { }
        return json0.call(this).then(o => {
            if (!o || typeof o !== 'object' || (this.url && new URL(this.url).origin !== location.origin)) return o;
            try {
                if (RAW.test(path)) { if (typeof o.msg === 'string') o.msg = finish(tr(o.msg)); return o; }
                return trJSON(o);
            } catch (e) { return o; }
        });
    };
    const start = () => { apply(document); observe(); };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
