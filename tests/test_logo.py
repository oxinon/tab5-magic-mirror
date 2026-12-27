"""Logo-Upload wie beim Core2: hochladen = sofort in der Kachel, LVGL-Bildbeschreibung robust."""

import asyncio
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import _helpers  # noqa: F401  (Pfade + Ersatzmodule)
import config
import web_server
from screens import widget_catalog


class _Reader:
    def __init__(self, raw):
        self.buf = raw

    async def readline(self):
        i = self.buf.find(b"\n")
        line, self.buf = (self.buf, b"") if i < 0 else (self.buf[:i + 1], self.buf[i + 1:])
        return line

    async def readexactly(self, n):
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    async def read(self, n=-1):
        n = len(self.buf) if n < 0 else n
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


class _Writer:
    def __init__(self):
        self.data = b""

    def write(self, b):
        self.data += bytes(b)

    async def drain(self):
        pass

    def close(self):
        pass

    async def wait_closed(self):
        pass

    def get_extra_info(self, *a):
        return ("127.0.0.1", 1)


def _logo_bin(w=3, h=2):
    return bytes((w & 255, w >> 8, h & 255, h >> 8)) + b"\x1f\xf8" * (w * h) + b"\xff" * (w * h)


class LogoUploadTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.old_static = web_server.STATIC_DIR
        web_server.STATIC_DIR = self.dir
        self.cfg = config._merge_defaults({}, config.DEFAULTS)
        prof = self.cfg["screens"]["dashboards"][0]
        prof["widgets"].append({"id": "lg", "type": "logo", "position": "r1-c1", "enabled": True, "file": "logo1.bin"})
        self.pid = prof["id"]
        self.cfg["screens"]["active_dashboard_id"] = self.pid
        self.saved, self.reloads = [], []
        web_server.cfg_load = lambda: self.cfg
        web_server._cfg_ro = lambda: self.cfg
        web_server.cfg_save = lambda c: self.saved.append(json.loads(json.dumps(c)))
        web_server.request_reload = lambda: self.reloads.append(1)

    def tearDown(self):
        web_server.STATIC_DIR = self.old_static
        shutil.rmtree(self.dir, ignore_errors=True)

    def _req(self, method, path, body, ctype):
        raw = ("%s %s HTTP/1.1\r\n" % (method, path)).encode()
        head = ("Host: tab5\r\nContent-Type: %s\r\nContent-Length: %d\r\nX-CSRF-Token: %s\r\n\r\n"
                % (ctype, len(body), web_server.CSRF_TOKEN)).encode()
        w = _Writer()
        rd = _Reader(head + body)
        asyncio.run(web_server._handle_request(rd, w, raw))
        out = w.data.decode("latin-1")
        return out.split("\r\n", 1)[0], json.loads(out.split("\r\n\r\n", 1)[1] or "{}")

    def test_upload_goes_straight_into_the_tile(self):
        status, res = self._req("POST", "/api/upload-logo-bin?name=Firma&profile=%s&widget=lg" % self.pid,
                                _logo_bin(), "application/octet-stream")
        self.assertIn("200", status)
        self.assertTrue(res["ok"] and res["applied"])
        path = os.path.join(self.dir, "Firma.bin")
        self.assertEqual(res["path"], path)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), _logo_bin())
        w = [x for x in self.saved[-1]["screens"]["dashboards"][0]["widgets"] if x["id"] == "lg"][0]
        self.assertEqual(w["file"], path)
        self.assertEqual(self.reloads, [1])                 # Dashboard baut sich neu auf

    def test_upload_without_tile_still_saves_file(self):
        status, res = self._req("POST", "/api/upload-logo-bin?name=x", _logo_bin(), "application/octet-stream")
        self.assertTrue(res["ok"])
        self.assertFalse(res["applied"])
        self.assertEqual(self.saved, [])

    def test_bad_data_rejected(self):
        status, res = self._req("POST", "/api/upload-logo-bin?name=x", _logo_bin()[:-1], "application/octet-stream")
        self.assertFalse(res["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "x.bin")))

    def test_use_existing_logo(self):
        with open(os.path.join(self.dir, "alt.bin"), "wb") as f:
            f.write(_logo_bin())
        body = ("filename=alt.bin&profile=%s&widget=lg" % self.pid).encode()
        status, res = self._req("POST", "/api/use-logo", body, "application/x-www-form-urlencoded")
        self.assertTrue(res["ok"])
        w = [x for x in self.saved[-1]["screens"]["dashboards"][0]["widgets"] if x["id"] == "lg"][0]
        self.assertTrue(w["file"].endswith("/alt.bin"))
        status, res = self._req("POST", "/api/use-logo", b"filename=fehlt.bin&profile=x&widget=lg",
                                "application/x-www-form-urlencoded")
        self.assertFalse(res["ok"])


class LogoDisplayTest(unittest.TestCase):
    def test_path_resolution_for_old_configs(self):
        d = tempfile.mkdtemp()
        try:
            with open(os.path.join(d, "logo1.bin"), "wb") as f:
                f.write(_logo_bin())
            with mock.patch.object(widget_catalog, "LOGO_DIR", d):
                self.assertEqual(widget_catalog._logo_path("logo1.bin"), os.path.join(d, "logo1.bin"))
                self.assertEqual(widget_catalog._logo_path("/abs/x.bin"), "/abs/x.bin")
                self.assertIsNone(widget_catalog._logo_path(""))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_dsc_with_magic_and_fallback(self):
        calls = []

        def dsc(d):
            calls.append(d)
            if "magic" in d["header"]:
                raise AttributeError("magic")      # aeltere Firmware kennt das Feld nicht
            return d
        lv = widget_catalog.lv
        with mock.patch.object(lv, "image_dsc_t", side_effect=dsc):
            out = widget_catalog._logo_dsc(3, 2, b"x" * 18)
        self.assertEqual(out["header"]["stride"], 6)
        self.assertNotIn("magic", out["header"])
        self.assertIn("magic", calls[0]["header"])


class LogoBrowserTest(unittest.TestCase):
    def test_image_is_not_blocked_by_csp(self):
        """Die Content-Security-Policy erlaubte nur 'self' und data: - das per blob:-URL
        geladene Bild wurde blockiert ("Dieses Bild kann der Browser nicht lesen")."""
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "static", "dashboard.js")) as f:
            js = f.read()
        load = js[js.index("function logoLoad"):js.index("function logoScaled")]
        self.assertIn("readAsDataURL", load)
        self.assertNotIn("createObjectURL", load)
        with open(web_server.__file__) as f:
            self.assertIn("img-src 'self' data: blob:", f.read())


if __name__ == "__main__":
    unittest.main()
