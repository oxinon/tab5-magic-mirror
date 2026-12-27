"""Atom-Schalter (relay_pair): Config, Migration, Seiten und Routen."""

import asyncio
import json
import unittest

import _helpers  # noqa: F401  (Pfade + Ersatzmodule)
import config
import edition
import web_pages
import web_server
from test_theme import _Reader, _Writer


def _cfg():
    cfg = config._merge_defaults({}, config.DEFAULTS)
    config._migrate_dashboard_profiles(cfg)
    config._migrate_missing_dashboards(cfg)
    config._migrate_widget_fields(cfg)
    return cfg


class AtomConfigTest(unittest.TestCase):
    def test_defaults(self):
        cfg = _cfg()
        self.assertIn("relay_pair", edition.WIDGET_TYPES)
        self.assertEqual([b["enabled"] for b in cfg["atom_boards"]], [False, False])
        for prof in cfg["screens"]["dashboards"]:
            pairs = [w for w in prof["widgets"] if w["type"] == "relay_pair"]
            self.assertEqual(sorted(w["board_index"] for w in pairs), [0, 1])

    def test_relay_pair_survives_load_filter(self):
        cfg = _cfg()
        cfg["screens"]["dashboards"][0]["widgets"][0:0] = []
        config._drop_foreign_widgets(cfg)
        ids = [w["id"] for w in cfg["screens"]["dashboards"][0]["widgets"]]
        self.assertIn("atom1_switches", ids)
        self.assertIn("atom2_switches", ids)

    def test_legacy_single_switches_merged(self):
        cfg = {"screens": {"dashboards": [{"id": "d1", "widgets": [
            {"id": "news", "type": "news"},
            {"id": "licht", "type": "ha_switch", "backend": "atom", "relay_id": 1, "title": "Licht",
             "position": "r2-c3", "enabled": True},
            {"id": "steckdose", "type": "ha_switch", "backend": "atom", "relay_id": 2, "title": "Dose",
             "position": "r2-c4", "enabled": False},
            {"id": "ha1", "type": "ha_switch", "entity_id": "switch.x"},
        ]}]}, "atom": {"base_url": "http://10.0.0.5", "enabled": True}}
        config._migrate_atom_config(cfg)
        config._migrate_atom_switch_widgets(cfg)
        once = json.dumps(cfg, sort_keys=True)
        config._migrate_atom_config(cfg)
        config._migrate_atom_switch_widgets(cfg)
        self.assertEqual(once, json.dumps(cfg, sort_keys=True), "idempotent")
        ws = cfg["screens"]["dashboards"][0]["widgets"]
        self.assertEqual([w["id"] for w in ws], ["news", "atom1_switches", "ha1"])
        self.assertEqual(ws[1]["labels"], ["Licht", "Dose"])
        self.assertEqual(ws[1]["position"], "r2-c3")
        self.assertTrue(ws[1]["enabled"])
        self.assertEqual(cfg["atom_boards"][0]["base_url"], "http://10.0.0.5")
        self.assertNotIn("atom", cfg)


class AtomWebTest(unittest.TestCase):
    def setUp(self):
        self.cfg = _cfg()
        self.cfg["atom_boards"][0].update({"name": "Schreibtisch", "base_url": "http://127.0.0.1", "enabled": True})
        prof = self.cfg["screens"]["dashboards"][0]
        self.cfg["screens"]["active_dashboard_id"] = prof["id"]
        for w in prof["widgets"]:
            if w["id"] == "atom1_switches":
                w.update({"enabled": True, "position": "r1-c1", "labels": ["Lampe", "Drucker"]})
        self.saved = []
        self.synced = []
        self.toggled = []
        web_server.cfg_load = lambda: self.cfg
        web_server._cfg_ro = lambda: self.cfg
        web_server.cfg_save = lambda c: self.saved.append(json.loads(json.dumps(c)))
        web_server.request_reload = lambda: None
        web_server.get_atom_boards_cfg = lambda: self.cfg["atom_boards"]
        web_server.relay_set_from_partner = lambda b, r, on: self.synced.append((b, r, on))
        web_server.atom_toggle = lambda b, r: (self.toggled.append((b, r)) or {"ok": True, "relay1_state": True})
        web_server.atom_get_status = lambda b: {"ok": True, "relay1_state": True, "relay2_state": False}

    def tearDown(self):
        for k in ("relay_set_from_partner", "atom_toggle", "atom_get_status", "get_atom_boards_cfg"):
            setattr(web_server, k, None)

    def _req(self, method, path, body=b""):
        raw = ("Host: tab5\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: %d\r\n"
               "X-CSRF-Token: %s\r\n\r\n" % (len(body), web_server.CSRF_TOKEN)).encode() + body
        w = _Writer()
        asyncio.run(web_server._handle_request(_Reader(raw), w, ("%s %s HTTP/1.1\r\n" % (method, path)).encode()))
        return w.data.decode()

    def test_switches_page(self):
        html = web_pages._switches_page_html(self.cfg)
        self.assertIn('data-board="0" data-relay="1"', html)
        self.assertIn("Lampe", html)
        self.assertIn('id="atom-name-0"', html)
        self.assertIn('value="http://127.0.0.1"', html)
        self.assertIn("/static/switches.js", html)
        self.assertNotRegex(html, r"__[A-Z][A-Z_]+__")
        out = self._req("GET", "/switches")
        self.assertIn("200 OK", out)
        self.assertIn('href="/switches" class="settings-row active"', out)

    def test_start_and_editor(self):
        start = web_pages._start_page_html(self.cfg)
        self.assertIn('data-type="relay_pair"', start)
        self.assertIn("Schreibtisch", start)
        editor = web_pages._dashboard_page_html(self.cfg, self.cfg["screens"]["active_dashboard_id"])
        self.assertIn('class="relay-label-input" data-slot="1" value="Drucker"', editor)

    def test_toggle_save_rename_sync(self):
        out = self._req("POST", "/api/atom-toggle/0/1")
        self.assertIn('"ok": true', out)
        self.assertEqual(self.toggled, [(0, 1)])

        self._req("POST", "/atom/save", b"board_index=1&enabled=1&base_url=http%3A%2F%2F192.168.1.40")
        self.assertEqual(self.saved[-1]["atom_boards"][1], {"name": "Atom-Switch-2",
                                                           "base_url": "http://192.168.1.40", "enabled": True})
        out = self._req("POST", "/atom/rename", b"board_index=1&name=Regal")
        self.assertIn('"name": "Regal"', out)

        # Push vom Atom: Quell-IP 127.0.0.1 = Board 0 (base_url), ohne CSRF-Token moeglich
        out = self._req("GET", "/api/sync?relay=2&state=1")
        self.assertIn("200 OK", out)
        self.assertEqual(self.synced, [(0, 2, True)])


class DeployTest(unittest.TestCase):
    def test_deploy_keeps_atom_files(self):
        import os
        src = open(os.path.join(_helpers.ROOT, "deploy.sh")).read()
        obsolete = src.split('OBSOLETE="', 1)[1].split('"', 1)[0].split()
        for name in ("atom_client.py", "atom_client.mpy", "static/switches.js"):
            self.assertNotIn(name, obsolete)


if __name__ == "__main__":
    unittest.main()
