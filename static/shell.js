/* =====================================================================
   TAB5 – Menü und Einstellungen der Web-UI (shell.js), nach der oxinon-Designvorlage
   Burger-Menü · Hell/Dunkel · Farbschema Blau/Rot · Sprache Deutsch/Englisch
   Am Ende von <body> einbinden. /ui.js im <head> setzt Theme und Farbschema
   schon vor dem ersten Zeichnen.

   Hell/Dunkel und Sprache merkt sich jeder Browser selbst (oxinonTheme, oxinonLang).
   Das Farbschema ist eine Einstellung des Tab5 (web_ui.color_variant) und gilt
   für alle Geräte – der Umschalter im Menü speichert es auf dem Tab5
   (POST /system/web-variant, CSRF-Token hängt csrf.js an).
   ===================================================================== */
const STORE = 'oxinon';   // Präfix der im Browser gespeicherten Einstellungen: oxinonTheme, oxinonLang

/* ── Burger-Menü ──────────────────────────────────────────────────── */
function toggleMenu() {
    const open = document.getElementById('menuPanel').classList.toggle('open');
    document.getElementById('menuOverlay').classList.toggle('open', open);
    document.querySelector('.menu-btn').setAttribute('aria-expanded', open ? 'true' : 'false');
}
function closeMenu() {
    document.getElementById('menuPanel').classList.remove('open');
    document.getElementById('menuOverlay').classList.remove('open');
    document.querySelector('.menu-btn').setAttribute('aria-expanded', 'false');
}
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeMenu(); });

/* ── Hell / Dunkel ────────────────────────────────────────────────── */
const ICON_SUN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/></svg>';
const ICON_MOON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/></svg>';
function applyTheme(theme, notify) {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem(STORE + 'Theme', theme); } catch (e) { }
    const ic = document.getElementById('themeIcon'), lb = document.getElementById('themeStateLabel');
    if (ic) ic.innerHTML = theme === 'dark' ? ICON_SUN : ICON_MOON;
    if (lb) lb.textContent = theme === 'dark' ? t('An') : t('Aus');
    // Seiten mit Diagrammen (Chart.js) zeichnen bei diesem Ereignis mit den neuen Farben neu
    if (notify) window.dispatchEvent(new CustomEvent('themechange', { detail: theme }));
}
function toggleDarkMode() { applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark', true); }
applyTheme(document.documentElement.dataset.theme || 'dark', false);

/* ── Farbschema (global, Einstellung web_ui.color_variant) ────────── */
async function setAccent(a) {
    const old = document.documentElement.dataset.accent;
    document.documentElement.dataset.accent = a;
    markSettings();
    window.dispatchEvent(new CustomEvent('themechange', { detail: document.documentElement.dataset.theme }));
    try {
        const r = await fetch('/system/web-variant', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: 'color_variant=' + encodeURIComponent(a) });
        const d = await r.json(); if (!d.ok) throw new Error('save');
    } catch (e) { document.documentElement.dataset.accent = old; markSettings(); }
}

/* ── Sprache ──────────────────────────────────────────────────────── */
function setLang(l) {
    try { localStorage.setItem(STORE + 'Lang', l); } catch (e) { }
    location.reload();   // neu laden, damit Sprachpaket, Zahlenformat und Server-Texte sauber wechseln
}
function markSettings() {
    const acc = document.documentElement.dataset.accent || 'blue';
    document.querySelectorAll('[data-set-accent]').forEach(b => b.setAttribute('aria-pressed', b.dataset.setAccent === acc ? 'true' : 'false'));
    const ls = document.getElementById('langSel'); if (ls) ls.value = window.APP_LANG || 'de';
}
markSettings();
