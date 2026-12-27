"""KI-Kurzfassung (dc_monitor): Herkunft (KI/Regel) und Zeitpunkt."""

import time
import unittest

import _helpers  # noqa: F401
import ntp_clock
import web_pages
import widget_sources as W


def _payload(**kw):
    d = {"schema": "dc-monitor.widget/1", "ts": 1000000, "level": 1, "status_text": "Beobachten",
         "health": 91, "headline": "Beobachten: Filter", "summary": "Text"}
    d.update(kw)
    return d


class KiMetaTest(unittest.TestCase):
    def setUp(self):
        # ntp_clock rechnet mit MicroPythons mktime(8er-Tupel) - unter CPython
        # reicht fuer diese Tests die lokale Zeit des PCs
        self._orig = ntp_clock.from_epoch
        ntp_clock.from_epoch = lambda t: time.localtime(t)

    def tearDown(self):
        ntp_clock.from_epoch = self._orig

    def test_ki_text_with_time_and_age(self):
        d = W.parse_dc_monitor(_payload(summary_source="ki", summary_ts=1000000 - 360, summary_age_s=360,
                                        summary_model="qwen3"))
        self.assertEqual(d["summary_source"], "ki")
        self.assertAlmostEqual(time.time() - d["summary_at"], 360, delta=2)
        t = ntp_clock.from_epoch(int(d["summary_at"]))
        self.assertEqual(d["summary_clock"], "%02d:%02d" % (t[3], t[4]))
        meta = W.dc_summary_meta(d)
        self.assertEqual(meta, "KI-Kurzfassung | %s | vor 6 min" % d["summary_clock"])
        # aus dem Zwischenspeicher 10 min spaeter angezeigt -> Alter waechst mit
        self.assertTrue(W.dc_summary_meta(d, now=d["summary_at"] + 960).endswith("vor 16 min"))

    def test_analysis_and_rule(self):
        d = W.parse_dc_monitor(_payload(summary_source="ki-analyse", summary_age_s=3 * 3600 + 120))
        self.assertTrue(W.dc_summary_meta(d).startswith("KI-Analyse | "))
        self.assertTrue(W.dc_summary_meta(d).endswith("vor 3 h 02 min"))
        r = W.parse_dc_monitor(_payload(summary_source="regel", summary_age_s=0, data_age_s=40))
        self.assertEqual(W.dc_summary_meta(r), "Regel (ohne KI) | Stand %s" % r["summary_clock"])
        self.assertAlmostEqual(time.time() - r["summary_at"], 40, delta=2)

    def test_old_backend_and_errors(self):
        d = W.parse_dc_monitor(_payload())                      # Backend ohne Herkunftsangabe
        self.assertEqual(W.dc_summary_meta(d), "")
        d = W.parse_dc_monitor(_payload(summary_ts=1000000 - 7200))  # nur Zeitstempel
        self.assertTrue(W.dc_summary_meta(d).endswith("vor 2 h 00 min"))
        self.assertEqual(W.dc_summary_meta({"ok": False}), "")

    def test_age_texts(self):
        self.assertEqual(W._age_text(30), "gerade eben")
        self.assertEqual(W._age_text(26 * 3600), "vor 1 Tag")
        self.assertEqual(W._age_text(3 * 86400), "vor 3 Tagen")

    def test_web_mirror_has_ki_tiles(self):
        self.assertIn("dc_monitor", web_pages.SNAPSHOT_TYPES)


if __name__ == "__main__":
    unittest.main()
