"""Web-UI-Seiten werden vollständig gerendert (keine offenen Platzhalter),
alle Kachel-Vorlagen fürs Hinzufügen-Menü existieren, JS ist syntaktisch ok."""

import os
import re
import shutil
import subprocess
import unittest

import _helpers
from _helpers import sample_with_plant, reset_hub
import config
import cm4_hub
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
            self.assertIn('id="tpl-%s"' % wtype, html)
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

    def test_system_page_without_uiflow(self):
        self.cfg.setdefault("web_ui", {})
        html = web_server._system_page_html(self.cfg)
        self._no_placeholders(html)
        self.assertNotIn("UIFlow2 starten", html)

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
