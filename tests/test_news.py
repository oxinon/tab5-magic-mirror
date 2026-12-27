"""News-Kachel: RSS und Atom mit Kurztext und Uhrzeit, Editor-Felder."""

import unittest

import _helpers  # noqa: F401
_helpers.require_mode("online")
import config
import web_pages
import widget_sources as W

RSS = """<?xml version="1.0"?><rss><channel><title>tagesschau</title>
<item><title>Bundestag beschlie&#223;t Haushalt</title>
<description><![CDATA[<p>Der Bundestag hat den Haushalt f&uuml;r 2027 beschlossen. Die Opposition kritisiert die
Neuverschuldung &amp; fordert Nachbesserungen.</p><img src="x.jpg"/>]]></description>
<pubDate>Sun, 18 Oct 2026 12:30:00 +0200</pubDate></item>
<item><title>Nur Titel</title></item>
<item><title>Lang</title><description>%s</description><pubDate>Sat, 17 Oct 2026 09:05:00 GMT</pubDate></item>
</channel></rss>""" % ("Wort " * 200)

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>heise</title>
<entry><title type="html">Neue CPU vorgestellt</title><link href="https://x"/>
<summary type="html">&lt;p&gt;Neue CPU vorgestellt: Der Hersteller zeigt &lt;b&gt;mehr Kerne&lt;/b&gt;.&lt;/p&gt;</summary>
<published>2026-10-18T11:15:00+02:00</published><updated>2026-10-18T11:20:00+02:00</updated></entry>
</feed>"""


class NewsParseTest(unittest.TestCase):
    def test_rss(self):
        items = W._news_entries(RSS, 5)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["title"], "Bundestag beschliesst Haushalt")
        self.assertEqual(items[0]["time"], "18.10. 12:30")
        self.assertTrue(items[0]["text"].startswith("Der Bundestag hat den Haushalt fuer 2027 beschlossen."))
        self.assertIn("Neuverschuldung & fordert", items[0]["text"])
        self.assertNotIn("<", items[0]["text"])
        self.assertEqual(items[1]["text"], "")
        self.assertLessEqual(len(items[2]["text"]), W.NEWS_TEXT_MAX + 3)
        self.assertTrue(items[2]["text"].endswith("..."))
        self.assertEqual(items[2]["time"], "17.10. 09:05")
        self.assertEqual(len(W._news_entries(RSS, 2)), 2)

    def test_atom(self):
        items = W._news_entries(ATOM, 5)
        self.assertEqual(items[0]["title"], "Neue CPU vorgestellt")
        self.assertEqual(items[0]["text"], "Der Hersteller zeigt mehr Kerne .")
        self.assertEqual(items[0]["time"], "18.10. 11:15")

    def test_time_formats(self):
        self.assertEqual(W._news_time("Mon, 5 Jan 2026 07:00:00 +0100"), "05.01. 07:00")
        self.assertEqual(W._news_time("kaputt"), "")
        self.assertEqual(W._news_time(None), "")


class NewsEditorTest(unittest.TestCase):
    def test_editor_fields(self):
        cfg = config._merge_defaults({}, config.DEFAULTS)
        config._migrate_widget_fields(cfg)
        prof = cfg["screens"]["dashboards"][0]
        news = next(w for w in prof["widgets"] if w["type"] == "news")
        news["title"] = "Welt"
        html = web_pages._dashboard_page_html(cfg, prof["id"])
        self.assertIn('class="f-title" value="Welt"', html)
        self.assertIn('class="f-rotation"', html)
        self.assertIn('class="f-news-text" checked', html)
        self.assertEqual(web_pages.DASHBOARD_ROW_SPAN_LIMITS["news"], 2)


if __name__ == "__main__":
    unittest.main()
