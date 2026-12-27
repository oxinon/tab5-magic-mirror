"""Farbschema des Tab5 (theme.py): Vorlagen, eigene Farben, System-Seite und Speichern."""

import asyncio
import json
import re
import unittest

import _helpers  # noqa: F401  (Pfade + Ersatzmodule)
import config
import theme
import web_pages
import web_server


class _Reader:
    def __init__(self, raw):
        self.lines = [ln + b"\r\n" for ln in raw.split(b"\r\n")]
        self.body = b""

    async def readline(self):
        return self.lines.pop(0) if self.lines else b""

    async def readexactly(self, n):
        rest = b"".join(self.lines)
        self.lines = []
        return rest[:n]

    async def read(self, n=-1):
        return await self.readexactly(n if n >= 0 else 1 << 20)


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


class ThemeTest(unittest.TestCase):
    def tearDown(self):
        theme.set_mode("dark")

    def test_dark_and_light_unchanged(self):
        theme.set_mode("dark")
        self.assertEqual(theme.COLORS, theme.DARK)
        theme.set_mode("light")
        self.assertEqual(theme.COLORS, theme.LIGHT)
        theme.set_mode("unknown")
        self.assertEqual(theme.get_mode(), "dark")

    def test_presets_complete_and_readable(self):
        for mode in theme.PRESETS:
            pal = theme.palette(mode)
            self.assertEqual(set(pal), set(theme.DARK), mode)
            for k, v in pal.items():
                self.assertRegex(v, r"^#[0-9a-f]{6}$", (mode, k))
            bg, fg = theme.luminance(pal["bg"]), theme.luminance(pal["fg"])
            self.assertGreater(abs(bg - fg), 150, mode)

    def test_custom_colours_auto_and_inplace(self):
        ref = theme.COLORS
        theme.set_mode("custom", {"bg": "#102030", "fg": "#FFF", "fg_dim": "", "accent": "#40e0d0", "up": "nonsense"})
        self.assertIs(theme.COLORS, ref)                  # Importe bleiben gueltig
        self.assertEqual(theme.COLORS["bg"], "#102030")
        self.assertEqual(theme.COLORS["fg"], "#ffffff")
        self.assertEqual(theme.COLORS["up"], theme.DARK["up"])          # ungueltig -> Standard
        self.assertEqual(theme.COLORS["fg_dim"], theme.mix("#102030", "#ffffff", 0x8b / 0xee))
        self.assertEqual(theme.bg_int(), 0x102030)
        self.assertTrue(theme.is_dark())
        theme.set_mode("light")
        self.assertFalse(theme.is_dark())

    def test_config_default(self):
        cfg = config._merge_defaults({}, config.DEFAULTS)
        self.assertEqual(cfg["theme_mode"], "dark")
        self.assertEqual(theme.palette("custom", cfg["theme_colors"])["bg"], "#000000")


class SystemPageTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config._merge_defaults({}, config.DEFAULTS)
        self.saved = []
        web_server.cfg_load = lambda: self.cfg
        web_server._cfg_ro = lambda: self.cfg
        web_server.cfg_save = lambda c: self.saved.append(json.loads(json.dumps(c)))
        web_server.request_reload = lambda: None

    def test_page_has_presets_and_roles(self):
        self.cfg["theme_mode"] = "custom"
        self.cfg["theme_colors"]["fg_dim"] = ""
        html = web_pages._system_page_html(self.cfg)
        self.assertNotRegex(html, r"__THEME_[A-Z]+__")
        m = re.search(r'id="theme-grid" data-theme="([^"]*)"', html)
        data = json.loads(m.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))
        self.assertEqual(set(data["presets"]), {"dark", "light", "night", "terminal", "contrast"})
        self.assertEqual([r[0] for r in data["roles"]], list(theme.ROLES))
        self.assertEqual(data["custom"]["fg_dim"], "")
        self.assertIn('value="custom" selected', html)

    def _post(self, body):
        body = body.encode()
        raw = ("Host: tab5\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: %d\r\n"
               "X-CSRF-Token: %s\r\n\r\n" % (len(body), web_server.CSRF_TOKEN)).encode() + body
        w = _Writer()
        asyncio.run(web_server._handle_request(_Reader(raw), w, b"POST /system/save HTTP/1.1\r\n"))
        return w.data.decode()

    def test_save_custom_colours(self):
        out = self._post("theme_mode=custom&language=de&c_bg=%23102030&c_fg=%23ffffff&c_fg_dim=&c_fg_faint=&"
                         "c_accent=%2340E0D0&c_up=%2300ff00&c_amber=%23ffaa00&c_red=%23ff0000")
        self.assertIn("200 OK", out)
        c = self.saved[-1]
        self.assertEqual(c["theme_mode"], "custom")
        self.assertEqual(c["theme_colors"]["bg"], "#102030")
        self.assertEqual(c["theme_colors"]["accent"], "#40e0d0")
        self.assertEqual(c["theme_colors"]["fg_dim"], "")

    def test_save_rejects_bad_colour_and_preset_only(self):
        out = self._post("theme_mode=custom&language=de&c_bg=blau")
        self.assertIn("400", out)
        self.assertIn("Hintergrund", out)
        self.assertEqual(self.saved, [])
        out = self._post("theme_mode=night&language=de")
        self.assertIn("200 OK", out)
        self.assertEqual(self.saved[-1]["theme_mode"], "night")


if __name__ == "__main__":
    unittest.main()
