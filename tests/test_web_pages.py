"""Web-UI-Seiten werden vollständig gerendert (keine offenen Platzhalter),
alle Kachel-Vorlagen fürs Hinzufügen-Menü existieren, JS ist syntaktisch ok."""

import os
import re
import shutil
import subprocess
import unittest

import _helpers
_helpers.require_mode("hmi")
from _helpers import sample_with_plant, reset_hub
import config
import cm4_hub
import edition
import web_server
import web_pages

PLACEHOLDER = re.compile(r"__[A-Z][A-Z0-9_]+__")


class PagesTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config._merge_defaults({}, config.DEFAULTS)
        config._migrate_widget_fields(self.cfg)
        self.cfg["cm4_hub"].update({"enabled": True, "base_url": "http://192.168.1.105"})
        prof = self.cfg["screens"]["dashboards"][0]
        prof["widgets"] += [
            {"id": "hn", "type": "hub_noise", "position": "r2-c1", "enabled": True},
            {"id": "c2", "type": "climate", "sensor": "hub1", "position": "r2-c2", "enabled": True},
            {"id": "g1", "type": "gauge", "sensor": "hubplant", "metric": "hp_bar", "position": "r1-c1", "enabled": False},
        ]
        web_server.cfg_load = lambda: self.cfg
        web_server._cfg_ro = lambda: self.cfg
        web_server.cm4_hub = cm4_hub
        reset_hub(cm4_hub, self.cfg)
        cm4_hub.apply(cm4_hub.parse_data(sample_with_plant()))
        self.prof = prof

    def _no_placeholders(self, html):
        left = [p for p in PLACEHOLDER.findall(html) if p != "__NEWID__"]
        self.assertEqual(left, [])

    def test_dashboard_editor(self):
        html = web_server._dashboard_page_html(self.cfg, self.prof["id"])
        self._no_placeholders(html)
        for wtype, _label, _group, _fields in web_pages.ADD_MENU:
            # nur die Kacheln der aktiven Betriebsart stehen zur Wahl
            if wtype in edition.WIDGET_TYPES:
                self.assertIn('id="tpl-%s"' % wtype, html)
            else:
                self.assertNotIn('id="tpl-%s"' % wtype, html)
        for gone in ("ha_entity", "news", "wled_light", "f-diff-source", 'value="ext1"', 'value="url"'):
            self.assertNotIn(gone, html)
        self.assertIn('value="hubplant" selected', html)
        self.assertIn('data-group="plant"', html)
        self.assertIn('id="disp-rotate"', html)
        self.assertIn('id="disp-tabs" checked', html)

    def test_sensors_page(self):
        html = web_server._sensors_page_html(self.cfg)
        self._no_placeholders(html)
        self.assertIn('id="cm4-al-sh-min" value="3"', html)
        self.assertIn('id="cm4-al-offline-beep" >', html, "Ton bei Hub offline standardmäßig aus")
        self.assertNotIn('id="mode-select"', html, "Sensor-Modus (Fernquelle) ist entfernt")
        self.assertNotIn('id="ext1-name"', html, "Extern 1/2 gibt es nur in tab5-online")
        self.assertNotIn('id="dp-zero"', html)

    def test_portrait_editor(self):
        html = web_pages._dashboard_page_html(self.cfg, self.prof["id"], "portrait")
        self._no_placeholders(html)
        self.assertIn('id="portrait-rows"', html)
        self.assertIn('layout: "portrait"', html)
        self.assertIn("layout-preview portrait", html)
        self.assertIn("Noch kein eigenes Hochkant-Layout", html)

    def test_running_orientation_drives_start_page(self):
        web_server.get_orientation = lambda: "portrait"
        try:
            self.cfg["screens"]["active_dashboard_id"] = self.prof["id"]
            html = web_server._start_page_html(self.cfg)
            self.assertIn("grid-template-columns:repeat(2, 1fr)", html)
            editor = web_pages._dashboard_page_html(self.cfg, self.prof["id"])
            self.assertIn("Hochformat (läuft gerade)", editor)
        finally:
            web_server.get_orientation = None

    def test_system_page_without_uiflow(self):
        self.cfg.setdefault("web_ui", {})
        html = web_server._system_page_html(self.cfg)
        self._no_placeholders(html)
        self.assertNotIn("UIFlow2 starten", html)
        self.assertNotIn("WLED", html)
        self.assertNotIn('href="/notes"', html)
        self.assertIn("Tab5 HMI", html)

    def test_start_page(self):
        self.cfg["screens"]["active_dashboard_id"] = self.prof["id"]
        html = web_server._start_page_html(self.cfg)
        self._no_placeholders(html)
        self.assertIn('data-type="hub_noise"', html)
        self.assertIn('data-sensor="hub1"', html)


@unittest.skipIf(shutil.which("node") is None, "node nicht installiert")
class JavaScriptSyntaxTest(unittest.TestCase):
    def test_static_js(self):
        static = os.path.join(_helpers.ROOT, "static")
        for name in sorted(os.listdir(static)):
            if not name.endswith(".js"):
                continue
            path = os.path.join(static, name)
            r = subprocess.run(["node", "--check", path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, "%s: %s" % (name, r.stderr))


if __name__ == "__main__":
    unittest.main()
