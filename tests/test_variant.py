"""Design der Web-UI (oxinon-Designvorlage): Farbschema (web_ui.color_variant, /ui.js,
Umschalter im Burger-Menü -> POST /system/web-variant), Seitenrahmen mit Menü und
Sprachpaket. Läuft in beiden Betriebsarten."""

import asyncio
import json
import os
import unittest

import _helpers  # noqa: F401  (Pfade + Ersatzmodule)
import config
import web_pages
import web_server
from test_theme import _Reader, _Writer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VariantTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config._merge_defaults({}, config.DEFAULTS)
        self.saved = []
        self._old = (web_server.cfg_load, web_server._cfg_ro, web_server.cfg_save, web_server.STATIC_DIR)
        web_server.cfg_load = lambda: self.cfg
        web_server._cfg_ro = lambda: self.cfg
        web_server.cfg_save = lambda c: self.saved.append(json.loads(json.dumps(c)))
        web_server.STATIC_DIR = os.path.join(ROOT, "static")

    def tearDown(self):
        web_server.cfg_load, web_server._cfg_ro, web_server.cfg_save, web_server.STATIC_DIR = self._old

    def _req(self, method, path, body=b""):
        raw = ("Host: tab5\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: %d\r\n"
               "X-CSRF-Token: %s\r\n\r\n" % (len(body), web_server.CSRF_TOKEN)).encode() + body
        w = _Writer()
        asyncio.run(web_server._handle_request(_Reader(raw), w, ("%s %s HTTP/1.1\r\n" % (method, path)).encode()))
        return w.data.decode("utf-8", "replace")

    def test_default_blue(self):
        self.assertEqual(self.cfg["web_ui"]["color_variant"], "blue")
        out = self._req("GET", "/ui.js")
        self.assertIn("200 OK", out)
        self.assertIn("javascript", out)
        self.assertIn('dataset.accent="blue"', out)
        self.assertIn("oxinonTheme", out)

    def test_switch_to_red_and_back(self):
        out = self._req("POST", "/system/web-variant", b"color_variant=red")
        self.assertIn('"ok": true', out)
        self.assertEqual(self.saved[-1]["web_ui"]["color_variant"], "red")
        self.cfg["web_ui"]["color_variant"] = "red"
        self.assertIn('dataset.accent="red"', self._req("GET", "/ui.js"))
        self._req("POST", "/system/web-variant", b"color_variant=blue")
        self.assertEqual(self.saved[-1]["web_ui"]["color_variant"], "blue")

    def test_unknown_variant(self):
        out = self._req("POST", "/system/web-variant", b"color_variant=green")
        self.assertIn("400", out.split("\r\n", 1)[0])
        self.assertEqual(self.saved, [])
        self.cfg["web_ui"]["color_variant"] = "green"          # Handarbeit in config.json
        self.assertIn('dataset.accent="blue"', self._req("GET", "/ui.js"))

    def test_page_frame_and_menu(self):
        html = web_pages._system_page_html(self.cfg)
        for ref in ('src="/ui.js"', "/static/i18n.js", "/static/layout.css", "/static/components.css", "/static/style.css",
                    "/static/shell.js", 'id="langSel"', 'value="en"', 'data-set-accent="blue"', 'data-set-accent="red"',
                    'class="page-head"', 'href="/system" class="settings-row active" aria-current="page"'):
            self.assertIn(ref, html)
        # Ausgangssprache der Seiten ist Deutsch, Reihenfolge im Kopf wie in der Vorlage
        self.assertLess(html.index('src="/ui.js"'), html.index("/static/i18n.js"))
        self.assertLess(html.index("/static/i18n.js"), html.index("/static/layout.css"))
        self.assertLess(html.index("/static/components.css"), html.index("/static/style.css"))
        self.assertNotIn("/theme.css", html)
        self.assertNotIn("web-variant-select", html)
        self.assertNotRegex(html, r"__[A-Z][A-Z_]+__")

    def test_static_files_of_the_design(self):
        for name, typ in (("layout.css", "text/css"), ("components.css", "text/css"), ("i18n.js", "javascript"),
                          ("shell.js", "javascript"), ("icons.js", "javascript"), ("en.js", "javascript"), ("logo.png", "image/png")):
            out = self._req("GET", "/static/" + name)
            self.assertIn("200 OK", out, name)
            self.assertIn(typ, out, name)
        for gone in ("theme-blue.css", "theme-red.css", "layout.js"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, "static", gone)), gone)

    def test_language_pack_covers_t_keys(self):
        import re
        js = open(os.path.join(ROOT, "static", "en.js"), encoding="utf-8").read()
        pack = json.loads(re.sub(r"^(comma|T|H|S):", r'"\1":', js[js.index("{"):].rstrip().rstrip(";"), flags=re.M))
        keys = set()
        for f in [os.path.join(ROOT, "web_pages.py")] + [os.path.join(ROOT, "static", n) for n in os.listdir(os.path.join(ROOT, "static")) if n.endswith(".js")]:
            keys |= set(re.findall(r"\bt\(\s*'((?:[^'\\]|\\.)*)'", open(f, encoding="utf-8").read()))
        missing = sorted(k for k in keys if k.replace("\\'", "'") not in pack["T"])
        self.assertEqual(missing, [])
        for k in ("Gerät nicht erreichbar.", "Speichern", "Kein Messumformer gefunden", "nicht erreichbar: {0}"):
            self.assertTrue(k in pack["T"] or k in pack["S"], k)


if __name__ == "__main__":
    unittest.main()
