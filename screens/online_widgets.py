"""
Online-Kacheln (Betriebsart "online", siehe edition.py) als Mixin für
DashboardScreen: Kalender, News, Krypto, Aktien, Zitat, Server-/PC-Status,
Warnungen (NINA), Luftqualität-Mirror, Elbe-Pegel, EWS, DEFCON,
Komplimente, Notizen (todo), WLED und das externe Raumklima.

Früher Teil von screens/widget_catalog.py im Projekt tab5-online - jetzt
eine eigene Datei, die nur in der Betriebsart "online" geladen wird
(screens/dashboard.py). Die gemeinsamen Hilfen (Karten, Farben, Text-
Umbruch, Hintergrund-Abruf) kommen aus screens/widget_catalog.py; die
Abrufe selbst aus widget_sources.py (bzw. widget_sources_online.py).
"""

try:
    import ujson as json
except ImportError:
    import json
try:
    import uasyncio as asyncio
except ImportError:
    import asyncio

import widget_sources
import fetch_worker
import ntp_clock
import config
from ascii_text import to_ascii
from theme import COLORS
from i18n import STRINGS
from lvgl_safety import lvgl_safe_callback
from widgets.card import HEADER_HEIGHT, HEADER_GAP
from widgets import lv_const
from widgets.air_quality_light import score_to_level, LEVEL_COLOR_KEY
from screens.widget_catalog import (
    _hex, _apply_text_align, _size_content, _font_line_height, _set_label_wrap, _set_label_dots,
    _format_price, _sign, _todo_rows_for_card, ROWS_PER_PAGE,
    _BACKGROUND_FETCHERS, _SHORT_BACKOFF_KWARGS, _HAS_LVGL)

try:
    import lvgl as lv
except ImportError:
    lv = None


class OnlineWidgetsMixin:
    """Wird in der Betriebsart "online" von DashboardScreen geerbt."""

    def _make_rows(self, card, count, font=None):
        """N leere Zeilen-Labels vorab anlegen (für Listen-Widgets) - bei
        weniger Einträgen bleiben die überzähligen Zeilen einfach leer."""
        font = font or lv.font_montserrat_24
        return [card.add_label("", font=font, color=COLORS["fg"]) for _ in range(count)]

    # ---- Kalender ----
    def _build_calendar(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.cal.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Zeilen pro Termin (Titel, dann Datum/Zeit) statt einer
        # kombinierten Zeile - deshalb nur halb so viele Termine wie
        # Zeilen verfügbar sind, sonst würde die Kachel überlaufen.
        num_events = max(1, ROWS_PER_PAGE // 2)
        event_rows = []
        for _ in range(num_events):
            title_label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"])
            # Gleiche Farbe wie das Datum im Uhr-Widget (fg_dim) - siehe
            # widgets/clock_widget.py::date_label.
            datetime_label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
            event_rows.append((title_label, datetime_label))
        self._parts[cfg["id"]] = {"kind": "calendar", "event_rows": event_rows, "cfg": cfg}

    def _fetch_calendar(self, parts, data=None):
        # Direkter iCal-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - braucht eine private iCal-URL in der
        # Widget-Config ("ical_url").
        if data is None:
            data = widget_sources.fetch_calendar(parts["cfg"])
        event_rows = parts["event_rows"]

        def _paint_single_message(message):
            event_rows[0][0].set_text(message)
            event_rows[0][1].set_text("")
            for title_label, dt_label in event_rows[1:]:
                title_label.set_text("")
                dt_label.set_text("")

        if not data or not data.get("ok"):
            _paint_single_message((data or {}).get("msg") or STRINGS["mm.cal.unavailable"])
            return
        events = data.get("events", [])
        if not events:
            _paint_single_message(STRINGS["mm.cal.no_events"])
            return
        for i, (title_label, dt_label) in enumerate(event_rows):
            if i < len(events):
                title, when = self._format_event(events[i])
                title_label.set_text(title)
                dt_label.set_text(when)
            else:
                title_label.set_text("")
                dt_label.set_text("")

    def _format_event(self, ev):
        # "start" ist ein UTC-Epoch-Zeitstempel (siehe widget_sources.py::
        # fetch_calendar) - ntp_clock.from_epoch() rechnet den
        # konfigurierten utc_offset + automatische EU-Sommerzeit dazu
        # (dieselbe Logik wie das Uhr-Widget), statt roh in UTC anzuzeigen.
        t = ntp_clock.from_epoch(ev["start"])
        if ev.get("all_day"):
            when = "%04d-%02d-%02d" % (t[0], t[1], t[2])
        else:
            when = "%04d-%02d-%02d %02d:%02d" % (t[0], t[1], t[2], t[3], t[4])
        return ev.get("title", ""), when

    # ---- Externes Raumklima (z.B. Core2-MiniDash mit eigenem BME688) -
    # 1:1 dasselbe Layout wie das lokale Raumklima-Widget (screens/
    # dashboard.py::_build_climate), nur über die Web-API eines anderen
    # Geräts statt des lokalen Sensors, siehe widget_sources.py::
    # fetch_climate_ext() ----
    def _build_climate_ext(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.climate_ext.default_title"],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        self._parts[cfg["id"]] = {
            "kind": "climate_ext", "cfg": cfg,
            "temp": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "humidity": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "pressure": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "iaq": card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg_faint"]),
        }

    def _fetch_climate_ext(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_climate_ext(parts["cfg"])
        if not data or not data.get("ok"):
            parts["temp"].set_text("--")
            parts["humidity"].set_text("--")
            parts["pressure"].set_text("--")
            parts["iaq"].set_text((data or {}).get("msg") or STRINGS["mm.climate_ext.unavailable"])
            parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            return
        temp_c = data.get("temp_c")
        parts["temp"].set_text("%.1f°C" % temp_c if temp_c is not None else "--")
        humidity = data.get("humidity")
        parts["humidity"].set_text("%.0f%% rH" % humidity if humidity is not None else "--")
        pressure_hpa = data.get("pressure_hpa")
        parts["pressure"].set_text("%.0f hPa" % pressure_hpa if pressure_hpa is not None else "--")
        iaq_score = data.get("iaq_score")
        if iaq_score is not None:
            parts["iaq"].set_text(STRINGS["iaq.value_line"] % iaq_score)
            level = score_to_level(iaq_score)
            parts["iaq"].set_style_text_color(_hex(COLORS[LEVEL_COLOR_KEY[level]]), 0)
        else:
            parts["iaq"].set_text(STRINGS["iaq.calibrating"])
            parts["iaq"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)

    # ---- PC-Systemstatus (CPU/GPU, z.B. per Windows-PC oder Linux mit
    # github.com/oxinon/knob-esp32s3-aida-sse-server-linux) - fragt
    # denselben "/sse"-Endpunkt ab wie der echte Waveshare-Knob, siehe
    # widget_sources.py::fetch_pc_status() ----
    def _build_pc_status(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.pc_status.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        self._parts[cfg["id"]] = {
            "kind": "pc_status", "cfg": cfg,
            # CPU-Auslastung als "Hero-Zahl" (48pt, wie Uhr/Wetter/
            # Luftqualität), Rest kompakt darunter.
            "cpu_usage": card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"]),
            "cpu_detail": card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
            "gpu_usage": card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"]),
            "gpu_detail": card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"]),
        }

    def _fetch_pc_status(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_pc_status(parts["cfg"])
        if not data or not data.get("ok"):
            parts["cpu_usage"].set_text("--")
            parts["cpu_detail"].set_text((data or {}).get("msg") or "nicht erreichbar")
            parts["cpu_detail"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            parts["gpu_usage"].set_text("")
            parts["gpu_detail"].set_text("")
            return

        def _usage_color(usage):
            # Gemeinsame Ampel-Farblogik für CPU UND GPU - hohe Auslastung
            # rot statt neutral weiß, gleiche Schwellen für beide.
            if usage is None:
                return COLORS["fg"]
            if usage >= 85:
                return COLORS["red"]
            if usage >= 60:
                return COLORS["amber"]
            return COLORS["up"]

        cpu_usage = data.get("cpu_usage")
        parts["cpu_usage"].set_text("%.0f%%" % cpu_usage if cpu_usage is not None else "--")
        parts["cpu_usage"].set_style_text_color(_hex(_usage_color(cpu_usage)), 0)

        # Lüfterdrehzahl auf Wunsch entfernt - nur noch Takt + Temperatur.
        cpu_freq = data.get("cpu_freq")
        cpu_temp = data.get("cpu_temp")
        parts["cpu_detail"].set_style_text_color(_hex(COLORS["fg_dim"]), 0)
        parts["cpu_detail"].set_text("CPU %s MHz - %s°C" % (
            "%.0f" % cpu_freq if cpu_freq is not None else "--",
            "%.0f" % cpu_temp if cpu_temp is not None else "--",
        ))

        gpu_usage = data.get("gpu_usage")
        parts["gpu_usage"].set_text("GPU %s%%" % ("%.0f" % gpu_usage if gpu_usage is not None else "--"))
        parts["gpu_usage"].set_style_text_color(_hex(_usage_color(gpu_usage)), 0)

        gpu_freq = data.get("gpu_freq")
        gpu_temp = data.get("gpu_temp")
        parts["gpu_detail"].set_text("%s MHz - %s°C" % (
            "%.0f" % gpu_freq if gpu_freq is not None else "--",
            "%.0f" % gpu_temp if gpu_temp is not None else "--",
        ))

    # ---- News ----
    # Aufbau wie die übrigen Kacheln: Kopfzeile mit Titel (frei wählbar,
    # Standard "Nachrichten"), darunter Quelle | Uhrzeit | Nr., die
    # Schlagzeile (bis 3 Zeilen) und - wenn eingeschaltet - der Kurztext
    # der Meldung in kleinerer Schrift, der den Rest der Kachel füllt.
    def _build_news(self, card, cfg):
        card.add_title(to_ascii((cfg.get("title") or "").strip()) or STRINGS["mm.news.default_title"],
                       font=lv.font_montserrat_24, color=COLORS["accent"])
        font = lv.font_montserrat_24
        small = font
        for name in ("font_montserrat_20", "font_montserrat_18"):
            f = getattr(lv, name, None)
            if f is not None:
                small = f
                break
        line_h = _font_line_height(font, 27)
        small_h = _font_line_height(small, 22)
        width = max(card.w - 2 * card.padding, 40)
        body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 60)
        align = getattr(card, "align", None)

        source_label = lv.label(card.content_parent())
        source_label.set_width(width)
        source_label.set_height(small_h)
        source_label.set_style_text_font(small, 0)
        source_label.set_style_text_color(_hex(COLORS["accent"]), 0)
        _apply_text_align(source_label, align)
        _set_label_dots(source_label)
        source_label.set_text("")
        card.place(source_label)

        rest = body_h - small_h - 8
        show_text = cfg.get("show_text", True)
        head_lines = 3 if (not show_text or rest >= line_h * 5) else 2
        head_lines = max(1, min(head_lines, rest // line_h))
        headline_label = lv.label(card.content_parent())
        headline_label.set_width(width)
        headline_label.set_style_text_font(font, 0)
        headline_label.set_style_text_color(_hex(COLORS["fg"]), 0)
        _apply_text_align(headline_label, align)
        _set_label_wrap(headline_label)
        headline_label.set_height(_size_content())
        headline_label.set_style_max_height(line_h * head_lines + 2, 0)
        headline_label.set_text("")
        card.place(headline_label)

        text_label = None
        text_lines = (rest - line_h * head_lines - 6) // small_h
        if show_text and text_lines >= 1:
            text_label = lv.label(card.content_parent())
            text_label.set_width(width)
            text_label.set_height(small_h * text_lines)
            text_label.set_style_text_font(small, 0)
            text_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
            _apply_text_align(text_label, align)
            _set_label_dots(text_label)
            text_label.set_text("")
            card.place(text_label)

        self._parts[cfg["id"]] = {
            "kind": "news", "source_label": source_label, "headline_label": headline_label,
            "text_label": text_label,
            "sources": [], "source_idx": 0, "item_idx": 0, "cfg": cfg,
        }
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 8),
                                    lambda: self._repaint_news(cfg["id"]))

    def _fetch_news(self, parts, data=None):
        # Direkter RSS-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - holt bei jedem Aufruf EINE Quelle (reihum
        # wechselnd), deshalb hier immer genau ein "Source"-Eintrag statt
        # der früheren Liste mehrerer gleichzeitig geladener Quellen.
        if data is None:
            data = widget_sources.fetch_news(parts["cfg"])
        if not data or not data.get("ok") or not data.get("items"):
            parts["sources"] = []
            parts["source_label"].set_text((data or {}).get("source_name") or "")
            parts["headline_label"].set_text((data or {}).get("msg") or STRINGS["mm.news.no_sources"])
            if parts.get("text_label") is not None:
                parts["text_label"].set_text("")
            return
        parts["sources"] = [{
            "name": data.get("source_name", ""), "ok": True,
            # ältere Zwischenstände hatten nur Schlagzeilen als Text
            "items": [it if isinstance(it, dict) else {"title": it} for it in data["items"]],
        }]
        parts["source_idx"] = 0
        self._repaint_news_now(parts)

    def _repaint_news(self, widget_id):
        parts = self._parts.get(widget_id)
        if not parts or not parts["sources"]:
            return
        parts["item_idx"] += 1
        src = parts["sources"][parts["source_idx"]]
        items = src.get("items", [])
        if items and parts["item_idx"] >= len(items):
            parts["item_idx"] = 0
            parts["source_idx"] = (parts["source_idx"] + 1) % len(parts["sources"])
            src = parts["sources"][parts["source_idx"]]
            items = src.get("items", [])
        self._paint_news_item(parts, src, items)

    def _repaint_news_now(self, parts):
        src = parts["sources"][parts["source_idx"]]
        self._paint_news_item(parts, src, src.get("items", []))

    def _paint_news_item(self, parts, src, items):
        text_label = parts.get("text_label")
        if not src.get("ok") or not items:
            parts["source_label"].set_text(src.get("name") or "")
            parts["headline_label"].set_text(src.get("msg") or STRINGS["mm.news.no_items"])
            if text_label is not None:
                text_label.set_text("")
            return
        idx = min(parts["item_idx"], len(items) - 1)
        item = items[idx]
        meta = [src.get("name") or "", item.get("time") or "", "%d/%d" % (idx + 1, len(items))]
        parts["source_label"].set_text(" | ".join(m for m in meta if m))
        parts["headline_label"].set_text(item.get("title", ""))
        if text_label is not None:
            text_label.set_text(item.get("text") or "")

    # ---- Krypto ----
    def _build_crypto(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.crypto.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Labels pro Zeile (Ticker gedimmt, Wert farbig nach Kursrichtung)
        # statt einem kombinierten, zu langen Text - gleiches Prinzip wie
        # beim DEFCON-Widget. Passt so auf eine Zeile, z.B. "AAPL  325.59 $  +0.19%".
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 34)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            # Gleiche Farbe wie das Datum im Uhr-Widget (fg_dim) - siehe
            # widgets/clock_widget.py::date_label.
            name_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
            value_label = lv.label(row)
            value_label.set_style_text_font(lv.font_montserrat_24, 0)
            rows.append((name_label, value_label))
        self._parts[cfg["id"]] = {"kind": "crypto", "rows": rows, "cfg": cfg}

    def _fetch_crypto(self, parts, data=None):
        # Direkter CoinGecko-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_crypto(parts["cfg"])
        rows = parts["rows"]
        if not data or not data.get("ok") or not data.get("prices"):
            self._paint_message([n for n, v in rows], (data or {}).get("msg") or STRINGS["mm.crypto.no_data"])
            for _, v in rows:
                v.set_text("")
            return
        for i, (name_label, value_label) in enumerate(rows):
            if i < len(data["prices"]):
                p = data["prices"][i]
                change = p.get("change24h") or 0
                sign = "+" if change >= 0 else ""
                currency_symbol = widget_sources.CURRENCY_SYMBOLS.get(
                    (p.get("currency") or "").upper(), (p.get("currency") or "").upper())
                name_label.set_text(p.get("ticker", p.get("id", "?")))
                value_label.set_text("%s %s %s%.2f%%" % (
                    _format_price(p.get("price")), currency_symbol, sign, change))
                value_label.set_style_text_color(_hex(COLORS["up"] if change >= 0 else COLORS["down"]), 0)
            else:
                name_label.set_text("")
                value_label.set_text("")

    # ---- Aktien ----
    def _build_stocks(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.stocks.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Labels pro Zeile (Ticker gedimmt, Wert farbig) - siehe
        # _build_crypto oben für die ausführliche Begründung.
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 34)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            name_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
            value_label = lv.label(row)
            value_label.set_style_text_font(lv.font_montserrat_24, 0)
            rows.append((name_label, value_label))
        self._parts[cfg["id"]] = {"kind": "stocks", "rows": rows, "cfg": cfg}

    def _fetch_stocks(self, parts, data=None):
        # Direkter Yahoo-Finance-Abruf statt Magic-Mirror-Server-Proxy
        # (siehe widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_stocks(parts["cfg"])
        rows = parts["rows"]
        if not data or not data.get("ok") or not data.get("prices"):
            self._paint_message([n for n, v in rows], (data or {}).get("msg") or STRINGS["mm.crypto.no_data"])
            for _, v in rows:
                v.set_text("")
            return
        for i, (name_label, value_label) in enumerate(rows):
            if i >= len(data["prices"]):
                name_label.set_text("")
                value_label.set_text("")
                continue
            q = data["prices"][i]
            name_label.set_text(q.get("ticker", "?"))
            if q.get("price") is None:
                value_label.set_text(q.get("msg") or STRINGS["mm.stocks.na"])
                value_label.set_style_text_color(_hex(COLORS["fg_faint"]), 0)
                continue
            change = q.get("change24h") or 0
            sign = "+" if change >= 0 else ""
            value_label.set_text("%s%s %s%.2f%%" % (
                _format_price(q.get("price")), (" " + q["currency"]) if q.get("currency") else "", sign, change))
            value_label.set_style_text_color(_hex(COLORS["up"] if change >= 0 else COLORS["down"]), 0)

    # ---- Zitat ----
    def _build_quote(self, card, cfg):
        text = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"])
        author = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        self._parts[cfg["id"]] = {"kind": "quote", "text": text, "author": author}

    def _fetch_quote(self, parts, data=None):
        # Direkter ZenQuotes-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_quote({})
        if not data or not data.get("ok"):
            parts["text"].set_text((data or {}).get("msg") or STRINGS["mm.quote.unavailable"])
            parts["author"].set_text("")
            return
        parts["text"].set_text(data.get("text", ""))
        parts["author"].set_text(data.get("author", ""))

    # ---- Server-Status (Docker-Container, wie im ursprünglichen Magic-
    # Mirror-3000-Projekt) - echte farbige Kreise statt Text-Symbolen,
    # maximal 4 gleichzeitig sichtbar (ROWS_PER_PAGE), bei mehr Containern
    # rotiert die Anzeige seitenweise durch (wie News/Warnungen) ----
    def _build_server_status(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.server.default_title"],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        summary = card.add_label("", font=lv.font_montserrat_24, color=COLORS["accent"])
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 32)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.START, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            row.set_style_pad_column(10, 0)
            dot = lv.obj(row)
            dot.set_size(16, 16)
            dot.set_style_radius(lv_const.RADIUS_CIRCLE, 0)
            dot.set_style_border_width(0, 0)
            dot.remove_flag(lv.obj.FLAG.SCROLLABLE)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            name_label.set_style_text_color(_hex(COLORS["fg"]), 0)
            rows.append((dot, name_label))
        self._parts[cfg["id"]] = {
            "kind": "server_status", "summary": summary, "rows": rows,
            "containers": [], "page": 0, "cfg": cfg,
            # AUDIT-FIX: "cfg" fehlte hier bisher komplett, obwohl der
            # Hintergrund-Fetcher (_BACKGROUND_FETCHERS["server_status"])
            # exakt das über parts["cfg"] braucht (siehe widget_sources.py::
            # fetch_server_status(widget_cfg) - liest widget_cfg["base_url"]).
            # Ohne diesen Eintrag warf jeder einzelne Hintergrund-Abruf ein
            # KeyError("cfg"), das fetch_worker._worker() abfängt und in ein
            # ganz normal aussehendes "Hintergrund-Abruf fehlgeschlagen: 'cfg'"-
            # Fehlerergebnis verwandelt (siehe dortigen Except-Block) - das
            # Widget ging dadurch bei JEDEM Versuch in Backoff und zeigte nie
            # echte Container-Daten, unabhängig davon, ob der AIDA-SSE-Server
            # erreichbar war oder nicht. Das war der eigentliche Grund für
            # das gemeldete "Docker-Widget geht nicht zuverlässig".
        }
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 15),
                                    lambda: self._repaint_pages(cfg["id"], "containers",
                                                                 self._paint_server_page))

    def _fetch_server_status(self, parts, data=None):
        # AUDIT-FIX: früher über den alten, per Default deaktivierten
        # Magic-Mirror-Server-Mechanismus (cfg["server"]/ApiClient/
        # self._safe_get()). Läuft jetzt wie pc_status/climate_ext über
        # eine eigene, pro Widget konfigurierbare base_url (siehe
        # widget_sources.py::fetch_server_status()) - dafür muss ein
        # Server erreichbar sein, der unter /api/server-status ein JSON
        # wie {"ok": true, "running": 3, "total": 5, "containers": [{"name":
        # "...", "status": "running"|"..."}]} liefert (siehe
        # aida_sse_server.py und ursprüngliches Magic-Mirror-3000-Projekt).
        if data is None:
            data = widget_sources.fetch_server_status(parts["cfg"])
        if not data or not data.get("ok"):
            parts["summary"].set_text((data or {}).get("msg") or STRINGS["mm.server.unavailable"])
            self._paint_message([n for d, n in parts["rows"]], "")
            for d, n in parts["rows"]:
                d.set_style_bg_color(_hex(COLORS["fg_faint"]), 0)
            parts["containers"] = []
            return
        parts["summary"].set_text(STRINGS["mm.server.summary"] % (data.get("running", 0), data.get("total", 0)))
        parts["containers"] = data.get("containers", [])
        parts["page"] = 0
        self._paint_server_page(parts)

    def _paint_server_page(self, parts):
        rows = parts["rows"]
        containers = parts["containers"]
        if not containers:
            self._paint_message([n for d, n in rows], STRINGS["mm.server.no_containers"])
            for d, n in rows:
                d.set_style_bg_color(_hex(COLORS["fg_faint"]), 0)
            return
        chunk = containers[parts["page"] * ROWS_PER_PAGE: (parts["page"] + 1) * ROWS_PER_PAGE]
        for i, (dot, name_label) in enumerate(rows):
            if i < len(chunk):
                c = chunk[i]
                running = c.get("status") == "running"
                dot.set_style_bg_color(_hex(COLORS["up"] if running else COLORS["red"]), 0)
                name_label.set_text(c.get("name", "?"))
            else:
                dot.set_style_bg_color(_hex(COLORS["bg"]), 0)
                name_label.set_text("")

    # ---- Warnungen ----
    # Nutzerwunsch (wie im Magic-Mirror-Projekt): die aktive Meldung
    # bekommt einen RAHMEN in der Farbe des Ereignisses (amber/rot), der
    # die komplette Meldung umschließt - auch über ZWEI Zeilen.
    #
    # Dynamisch (Nutzerwunsch): Rahmen + Innenabstand kosten Textbreite,
    # wodurch Meldungen, die vorher genau in 2 Zeilen passten, auf 3
    # umbrachen. Deshalb wird pro Meldung gemessen und die erste Stufe aus
    # WARN_LAYOUTS genommen, bei der der Text in WARN_MAX_LINES Zeilen passt:
    #   1. normaler Rahmen (Abstand 8, Rand 3), Schrift 24
    #   2. schmaler Rahmen  (Abstand 3, Rand 2), Schrift 24
    #   3. schmaler Rahmen mit kleinerer Schrift (22/20/18 - nur die, die
    #      in der Firmware tatsächlich vorhanden sind)
    # Passt keine Stufe in 2 Zeilen, wächst der Rahmen dynamisch auf 3+
    # Zeilen (so viele, wie in die Kachel passen), siehe _fit_warning_text().
    WARN_MAX_LINES = 2
    WARN_PAD_V = 4
    # (Innenabstand links/rechts, Randstärke, Schriftname)
    WARN_LAYOUTS = (
        (8, 3, "font_montserrat_24"),
        (3, 2, "font_montserrat_24"),
        (3, 2, "font_montserrat_22"),
        (3, 2, "font_montserrat_20"),
        (3, 2, "font_montserrat_18"),
    )

    def _build_warnings(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.warn.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        frame_w = max(card.w - 2 * card.padding, 20)

        # Nur Stufen mit tatsächlich vorhandener Schrift behalten.
        layouts = []
        for pad_h, border, font_name in self.WARN_LAYOUTS:
            font = getattr(lv, font_name, None)
            if font is not None:
                layouts.append((pad_h, border, font, _font_line_height(font, 27)))

        # Rahmen-Container: Breite fest (volle Kachelbreite), Höhe folgt
        # dem Inhalt - 1 Zeile => flacher Rahmen, 2 Zeilen => Rahmen
        # wächst mit und umschließt beide Zeilen.
        frame = lv.obj(card.content_parent())
        frame.set_width(frame_w)
        frame.set_height(_size_content())
        frame.set_style_pad_top(self.WARN_PAD_V, 0)
        frame.set_style_pad_bottom(self.WARN_PAD_V, 0)
        frame.set_style_radius(10, 0)
        frame.set_style_border_width(0, 0)
        frame.set_style_bg_opa(0, 0)
        frame.remove_flag(lv.obj.FLAG.SCROLLABLE)
        frame.remove_flag(lv.obj.FLAG.CLICKABLE)

        text = lv.label(frame)
        _set_label_wrap(text)
        # Textausrichtung wie bei den anderen Kacheln: linke Spalte
        # linksbündig, Mitte zentriert, rechte Spalte rechtsbündig (card.align
        # kommt aus GridLayout.h_align()). Das Label hat im Rahmen eine feste
        # Breite, die Ausrichtung gilt daher für jede umbrochene Zeile.
        _apply_text_align(text, getattr(card, "align", None))
        text.set_height(_size_content())
        text.set_style_text_color(_hex(COLORS["up"]), 0)
        text.set_text("")

        # Verfügbare Höhe unter dem Titel - begrenzt, wie weit der Rahmen
        # bei langen Meldungen nach unten wachsen darf.
        body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 30)
        parts = {"kind": "warnings", "text": text, "frame": frame, "frame_w": frame_w, "body_h": body_h,
                 "layouts": layouts, "items": [], "idx": 0, "cfg": cfg}
        self._parts[cfg["id"]] = parts
        self._apply_warning_layout(parts, layouts[0], framed=False)
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 8),
                                    lambda: self._repaint_warning(cfg["id"]))

    def _apply_warning_layout(self, parts, layout, framed):
        """Eine Layout-Stufe (siehe WARN_LAYOUTS) anwenden. Die Textbreite
        hängt von Abstand+Rand ab; ohne Rahmen (keine Warnung/Fehler) wird
        der Rand nur unsichtbar, die Breite bleibt gleich wie gerahmt."""
        pad_h, border, font, line_h = layout
        frame, text = parts["frame"], parts["text"]
        frame.set_style_pad_left(pad_h, 0)
        frame.set_style_pad_right(pad_h, 0)
        frame.set_style_border_width(border if framed else 0, 0)
        text.set_width(max(parts["frame_w"] - 2 * (pad_h + border), 10))
        text.set_style_text_font(font, 0)
        # Begrenzung vorerst aufheben, damit gemessen werden kann.
        text.set_style_max_height(10000, 0)
        parts["layout"] = layout

    def _warning_max_lines(self, parts, layout):
        """Wie viele Zeilen passen mit dieser Layout-Stufe höchstens in die
        Kachel (Kachelhöhe minus Titel, Rahmen und Innenabstand)?"""
        pad_h, border, font, line_h = layout
        free_h = parts["body_h"] - 2 * (self.WARN_PAD_V + border) - 4
        return max(1, free_h // max(line_h, 1))

    def _measure_warning_lines(self, parts, layout, message, framed):
        """Layout anwenden, Text setzen und die Zeilenzahl messen. Gibt
        None zurück, wenn Messen auf dieser Firmware nicht geht."""
        text = parts["text"]
        self._apply_warning_layout(parts, layout, framed)
        text.set_text(message)
        try:
            text.update_layout()
            height = text.get_height()
        except Exception as e:
            print("Warnungen: Textmessung fehlgeschlagen:", e)
            return None
        line_h = max(layout[3], 1)
        return max(1, (height + line_h // 2) // line_h)

    def _fit_warning_text(self, parts, message, framed):
        """Text setzen und passende Layout-Stufe wählen (Nutzerwunsch:
        Rahmen wächst dynamisch mit der Meldung):
          1. Passt die Meldung in WARN_MAX_LINES (2) Zeilen, gewinnt die
             erste Stufe aus WARN_LAYOUTS, die das schafft (wie bisher).
          2. Sonst darf die Meldung - und damit der Rahmen - auf 3 oder
             mehr Zeilen wachsen, so viele wie in die Kachel passen. Dabei
             wird die größte Schrift genommen, mit der der komplette Text
             noch in die Kachel passt.
          3. Passt selbst das nicht, kleinste Stufe und nach der letzten
             Zeile, die in die Kachel passt, abschneiden."""
        text = parts["text"]
        layouts = parts["layouts"]
        measured = []
        chosen = None
        for layout in layouts:
            lines = self._measure_warning_lines(parts, layout, message, framed)
            if lines is None:
                # Messen nicht möglich -> schmalen Rahmen nehmen und bis
                # zur Kachelhöhe anzeigen.
                chosen = layouts[1] if len(layouts) > 1 else layouts[0]
                break
            measured.append((layout, lines))
            if lines <= self.WARN_MAX_LINES:
                chosen = layout
                break
        if chosen is None:
            for layout, lines in measured:
                if lines <= self._warning_max_lines(parts, layout):
                    chosen = layout
                    break
        if chosen is None:
            chosen = layouts[-1]
        if parts.get("layout") is not chosen:
            self._apply_warning_layout(parts, chosen, framed)
            text.set_text(message)
        # Höchstens so viele Zeilen, wie in die Kachel passen - der Rahmen
        # (Höhe = Inhalt) wächst dadurch mit und umschließt alle Zeilen.
        line_h = chosen[3]
        text.set_style_max_height(line_h * self._warning_max_lines(parts, chosen) + 4, 0)

    def _fetch_warnings(self, parts, data=None):
        # Direkter Abruf von warnung.bund.de statt Magic-Mirror-Server-
        # Proxy (siehe widget_sources.py) - braucht einen Amtlichen
        # Regionalschlüssel (ARS) in der Widget-Config.
        if data is None:
            data = widget_sources.fetch_warnings(parts["cfg"])
        if not data or not data.get("ok"):
            parts["items"] = []
            self._set_warning_frame(parts, None)
            parts["text"].set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            self._fit_warning_text(parts, (data or {}).get("msg") or STRINGS["mm.warn.unavailable"], False)
            return
        warnings = data.get("warnings", [])
        parts["items"] = warnings
        parts["idx"] = 0
        if not warnings:
            self._set_warning_frame(parts, None)
            parts["text"].set_style_text_color(_hex(COLORS["up"]), 0)
            self._fit_warning_text(parts, STRINGS["mm.warn.none"], False)
        else:
            self._paint_warning(parts, warnings[0])

    def _repaint_warning(self, widget_id):
        parts = self._parts.get(widget_id)
        if not parts:
            return
        items = parts["items"]
        if not items:
            return
        parts["idx"] = (parts["idx"] + 1) % len(items)
        self._paint_warning(parts, items[parts["idx"]])

    @staticmethod
    def _warning_color(warning):
        # Ampel-Prinzip wie bei der Luftqualität: amber/rot - "severity"
        # kommt schon fertig klassifiziert von widget_sources.py::
        # fetch_warnings() ("critical"/"moderate").
        severity_color = {"critical": COLORS["red"], "moderate": COLORS["amber"]}
        return severity_color.get(warning.get("severity"), COLORS["up"])

    def _set_warning_frame(self, parts, color_hex):
        """Rahmen in Ereignisfarbe (color_hex) setzen oder ausblenden (None).
        Leicht eingefärbter Hintergrund (ca. 12%) wie im Magic Mirror."""
        frame = parts.get("frame")
        if frame is None:
            return
        if color_hex is None:
            frame.set_style_border_width(0, 0)
            frame.set_style_bg_opa(0, 0)
        else:
            # Randstärke setzt _fit_warning_text() je nach Layout-Stufe.
            frame.set_style_border_color(_hex(color_hex), 0)
            frame.set_style_border_opa(255, 0)
            frame.set_style_bg_color(_hex(color_hex), 0)
            frame.set_style_bg_opa(30, 0)

    def _paint_warning(self, parts, warning):
        color = self._warning_color(warning)
        self._set_warning_frame(parts, color)
        parts["text"].set_style_text_color(_hex(color), 0)
        self._fit_warning_text(parts, warning.get("title", ""), True)

    def _paint_warning_text(self, label, warning):
        # Alte Signatur (nur Label) - bleibt für evtl. Aufrufer in
        # dashboard.py erhalten, setzt aber nur die Textfarbe.
        label.set_style_text_color(_hex(self._warning_color(warning)), 0)
        label.set_text(warning.get("title", ""))

    # ---- Luftqualität (Magic-Mirror-Variante, unabhängig vom eigenen BME688-Widget) ----
    def _build_air_quality_mirror(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.aqi.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # 48pt statt 24pt - wie die Temperatur im Wetter-Widget/der Score
        # im lokalen Luftqualität-Widget (screens/dashboard.py), damit alle
        # "Hero-Zahl"-Kacheln optisch einheitlich wirken.
        value = card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"])
        label = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        # Zusätzliche Messwerte (PM2.5/PM10/Ozon) wie im Core2-Referenz-
        # widget (dort als eigene Zeilen rechts neben der AQI-Ampel) - hier
        # als eine zusätzliche Zeile, gleiche Farbe wie die Windgeschwindigkeit
        # im Wetter-Widget (fg_faint).
        details = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        self._parts[cfg["id"]] = {"kind": "air_quality_mirror", "value": value, "label": label,
                                   "details": details, "cfg": cfg}

    def _fetch_air_quality_mirror(self, parts, data=None):
        # Direkter Open-Meteo-Abruf statt Magic-Mirror-Server-Proxy (siehe
        # widget_sources.py) - Außenluft, unabhängig vom lokalen BME688.
        if data is None:
            data = widget_sources.fetch_air_quality(parts["cfg"])
        if not data or not data.get("ok"):
            parts["value"].set_text("--")
            parts["label"].set_text((data or {}).get("msg") or STRINGS["mm.aqi.unavailable"])
            parts["details"].set_text("")
            return
        aqi = data.get("aqi")
        parts["value"].set_text(str(round(aqi)) if aqi is not None else "--")
        band = ("good" if aqi is not None and aqi <= 40 else
                "moderate" if aqi is not None and aqi <= 80 else "poor")
        band_key = {"good": "mm.aqi.good", "moderate": "mm.aqi.moderate", "poor": "mm.aqi.poor"}[band]
        parts["value"].set_style_text_color(_hex(
            COLORS["up"] if band == "good" else COLORS["amber"] if band == "moderate" else COLORS["red"]), 0)
        parts["label"].set_text("%s%s" % (STRINGS[band_key], (" - " + data["location"]) if data.get("location") else ""))

        # PM2.5/PM10 zusammen auf einer Zeile (kurz genug), Ozon auf einer
        # eigenen zweiten Zeile darunter (echter Zeilenumbruch statt
        # Trennzeichen, gleicher Grund wie beim Wetter-Widget oben).
        pm_bits = []
        if data.get("pm25") is not None:
            pm_bits.append("PM2.5 %.1f" % data["pm25"])
        if data.get("pm10") is not None:
            pm_bits.append("PM10 %.1f" % data["pm10"])
        lines = []
        if pm_bits:
            lines.append(" - ".join(pm_bits))
        if data.get("ozone") is not None:
            lines.append("%s %.1f" % (STRINGS["mm.aqi.ozone"], data["ozone"]))
        parts["details"].set_text("\n".join(lines))

    # ---- Elbe-Pegel ----
    def _build_elbe_pegel(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.pegel.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        value = card.add_label("--", font=lv.font_montserrat_24, color=COLORS["fg"])
        station = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_faint"])
        self._parts[cfg["id"]] = {"kind": "elbe_pegel", "value": value, "station": station, "cfg": cfg}

    def _fetch_elbe_pegel(self, parts, data=None):
        # Direkter PEGELONLINE/WSV-Abruf statt Magic-Mirror-Server-Proxy
        # (siehe widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_elbe_pegel(parts["cfg"])
        if not data or not data.get("ok"):
            parts["value"].set_text("--")
            parts["station"].set_text((data or {}).get("msg") or STRINGS["mm.pegel.unavailable"])
            return
        trend = {1: " (+)", -1: " (-)"}.get(_sign(data.get("trend")), "")
        parts["value"].set_text("%s %s%s" % (data.get("value_cm", "--"), data.get("unit", "cm"), trend))
        parts["station"].set_text(data.get("station_name", ""))

    # ---- Apocalypse EWS ----
    def _build_ews(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.ews.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # 48pt statt 24pt - wie Uhr/Wetter/Luftqualität/Raumklima, damit
        # alle "Hero-Zahl"-Kacheln optisch einheitlich wirken.
        level = card.add_label("--", font=lv.font_montserrat_48, color=COLORS["fg"])
        stats = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg_dim"])
        self._parts[cfg["id"]] = {"kind": "ews", "level": level, "stats": stats}

    def _fetch_ews(self, parts, data=None):
        # Direkter Abruf des öffentlichen JSON-Snapshots statt Magic-
        # Mirror-Server-Proxy (siehe widget_sources.py) - kein API-Key nötig.
        if data is None:
            data = widget_sources.fetch_ews({})
        if not data or not data.get("ok"):
            parts["level"].set_text("--")
            parts["stats"].set_text((data or {}).get("msg") or STRINGS["mm.ews.unavailable"])
            return
        lvl = data.get("emergency_level")
        parts["level"].set_text(str(lvl) if lvl is not None else "--")
        color_key = "up" if (lvl or 0) <= 2 else "amber" if lvl == 3 else "red"
        parts["level"].set_style_text_color(_hex(COLORS[color_key]), 0)
        z = data.get("z_score")
        parts["stats"].set_text(STRINGS["mm.ews.stats"] % (
            round(data.get("concurrent_count") or 0), round(data.get("baseline_mean") or 0),
            ("%.2f" % z) if z is not None else "--"))

    # ---- DEFCON ----
    def _build_defcon(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.defcon.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        # Zwei Labels pro Zeile (Name gedimmt, Wert farbig nach
        # Schweregrad) statt einem kombinierten Text - ein einzelnes LVGL-
        # Label kann nur EINE Farbe auf einmal haben, siehe Core2-Vorbild
        # (dort zwei getrennte d.text()-Aufrufe für Name/Wert).
        rows = []
        row_w = card.w - 2 * card.padding
        for _ in range(ROWS_PER_PAGE):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 34)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_BETWEEN, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            name_label = lv.label(row)
            name_label.set_style_text_font(lv.font_montserrat_24, 0)
            name_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)
            value_label = lv.label(row)
            value_label.set_style_text_font(lv.font_montserrat_24, 0)
            value_label.set_style_text_color(_hex(COLORS["fg"]), 0)
            rows.append((name_label, value_label))
        self._parts[cfg["id"]] = {"kind": "defcon", "rows": rows, "regions": [], "page": 0, "cfg": cfg}
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 15),
                                    lambda: self._repaint_pages(cfg["id"], "regions",
                                                                 self._paint_defcon_page))

    def _fetch_defcon(self, parts, data=None):
        # Direkter Abruf des nutzereigenen DEFCON-Endpunkts statt Magic-
        # Mirror-Server-Proxy (siehe widget_sources.py) - URL/API-Key
        # kommen aus der Widget-Config ("url"/"api_key").
        if data is None:
            data = widget_sources.fetch_defcon(parts["cfg"])
        if not data or not data.get("ok"):
            self._paint_message([n for n, v in parts["rows"]], (data or {}).get("msg") or STRINGS["mm.defcon.unavailable"])
            for _, v in parts["rows"]:
                v.set_text("")
            parts["regions"] = []
            return
        parts["regions"] = data.get("regions", [])
        parts["page"] = 0
        if not parts["regions"]:
            self._paint_message([n for n, v in parts["rows"]], STRINGS["mm.defcon.no_regions"])
            for _, v in parts["rows"]:
                v.set_text("")
        else:
            self._paint_defcon_page(parts)

    def _paint_defcon_page(self, parts):
        rows = parts["rows"]
        chunk = parts["regions"][parts["page"] * ROWS_PER_PAGE:(parts["page"] + 1) * ROWS_PER_PAGE]
        # Farbe nach Schweregrad, wie im Core2-Referenzwidget (rot/amber/
        # grün) - severity kommt schon fertig klassifiziert von
        # widget_sources.py::_defcon_severity() mit.
        severity_color = {"critical": COLORS["red"], "warning": COLORS["amber"], "normal": COLORS["up"]}
        for i, (name_label, value_label) in enumerate(rows):
            if i < len(chunk):
                r = chunk[i]
                name_label.set_text(r.get("name", "?"))
                value_label.set_text("%.1f" % r.get("value", 0))
                value_label.set_style_text_color(_hex(severity_color.get(r.get("severity"), COLORS["fg"])), 0)
            else:
                name_label.set_text("")
                value_label.set_text("")

    # ---- Komplimente (lokale Konfigurationsdaten, kein API-Call) ----
    def _build_compliments(self, card, cfg):
        text = card.add_label("", font=lv.font_montserrat_24, color=COLORS["fg"])
        self._parts[cfg["id"]] = {"kind": "compliments", "text": text,
                                   "items": cfg.get("items", []), "idx": 0}
        self._start_rotation_timer(cfg["id"], cfg.get("rotation_s", 10),
                                    lambda: self._repaint_compliment(cfg["id"]))
        self._repaint_compliment(cfg["id"])

    def _repaint_compliment(self, widget_id):
        parts = self._parts[widget_id]
        items = [i for i in parts["items"] if i]
        if not items:
            parts["text"].set_text(STRINGS["mm.compliments.no_items"])
            return
        parts["idx"] = (parts["idx"] + 1) % len(items)
        parts["text"].set_text(to_ascii(items[parts["idx"]]))

    def _build_todo(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.todo.default_title"], font=lv.font_montserrat_24, color=COLORS["accent"])
        row_w = card.w - 2 * card.padding
        rows_per_page = _todo_rows_for_card(card, cfg.get("_row_span", 1))
        rows = []
        for _ in range(rows_per_page):
            row = lv.obj(card.content_parent())
            row.set_size(row_w, 40)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            # Antippbar machen (fürs Abhaken direkt auf dem Display, siehe
            # _toggle_todo_item()) - erweiterter Treffbereich wie bei den
            # Licht/Steckdose-Schaltern, da eine ganze Zeile ein kleineres
            # Ziel als ein Schalter ist.
            row.add_flag(lv.obj.FLAG.CLICKABLE)
            row.set_ext_click_area(10)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.START, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
            row.set_style_pad_column(12, 0)

            box = lv.obj(row)
            box.set_size(26, 26)
            box.set_style_radius(4, 0)
            box.set_style_border_width(2, 0)
            box.set_style_border_color(_hex(COLORS["fg_faint"]), 0)
            box.set_style_bg_opa(0, 0)
            box.remove_flag(lv.obj.FLAG.SCROLLABLE)

            label = lv.label(row)
            label.set_style_text_font(lv.font_montserrat_24, 0)
            label.set_style_text_color(_hex(COLORS["fg"]), 0)

            rows.append({"row": row, "box": box, "label": label})

        widget_id = cfg["id"]
        self._parts[widget_id] = {
            "kind": "todo", "rows": rows, "items": list(cfg.get("items", [])),
            "page": 0, "rows_per_page": rows_per_page,
        }
        for i, r in enumerate(rows):
            r["row"].add_event_cb(self._make_todo_toggle_handler(widget_id, i), lv.EVENT.CLICKED, None)

        self._paint_todo_page(widget_id)
        # Nur rotieren lassen, wenn tatsächlich mehr Einträge da sind, als
        # auf eine Seite passen - sonst unnötig alle paar Sekunden dieselbe
        # Seite neu zeichnen.
        if len(cfg.get("items", [])) > rows_per_page:
            self._start_rotation_timer(widget_id, cfg.get("rotation_s", 8),
                                        lambda: self._advance_todo_page(widget_id))

    def _make_todo_toggle_handler(self, widget_id, row_index_in_page):
        # Eigene Methode statt Lambda direkt in der Schleife oben, damit
        # jede Zeile ihren EIGENEN, zum Aufbauzeitpunkt festen Index
        # bekommt (das übliche "späte Bindung in Schleifen"-Problem, siehe
        # gleiches Muster bei den Atom-Schalter-Handlern). Absicherung
        # läuft über @lvgl_safe_callback (Optimierungs-Backlog Punkt 2)
        # statt über ein eigenes try/except.
        @lvgl_safe_callback(label="Notiz-Umschaltung %s[%d]" % (widget_id, row_index_in_page))
        def _handler(e):
            self._toggle_todo_item(widget_id, row_index_in_page)
        return _handler

    def _toggle_todo_item(self, widget_id, row_index_in_page):
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        abs_index = parts["page"] * parts["rows_per_page"] + row_index_in_page
        if abs_index >= len(items):
            return  # leere Zeile angetippt (weniger Einträge als Zeilen) - nichts zu tun
        items[abs_index]["done"] = not items[abs_index].get("done")
        self._paint_todo_page(widget_id)

        # AUDIT-FIX (Nutzer-Meldung: der Haken erscheint immer erst mit
        # spürbarer Verzögerung) - config.save() schreibt BLOCKIEREND auf
        # den Flash-Speicher und lief bisher direkt hier, im selben
        # Hauptthread-Callback wie der obige _paint_todo_page()-Aufruf.
        # Da genau dieser Hauptthread auch für das LVGL-Rendering
        # zuständig ist, wurde das fertig gezeichnete Bild erst NACH dem
        # Flash-Zugriff tatsächlich an den Bildschirm geschickt - der
        # Haken "hing" dadurch sichtbar nach. Gleiches Prinzip wie bei den
        # Licht-/Steckdosen-Schaltern und dem WLED-Widget (siehe
        # dashboard.py::_make_atom_toggle_handler()/_ha_send_desired(),
        # widget_catalog.py::_wled_send_desired()): das eigentliche
        # Speichern läuft jetzt im Hintergrund-Thread (fetch_worker.
        # bg_submit(), KEIN LVGL-Zugriff dort) - der sichtbare Haken kommt
        # dadurch ohne Verzögerung direkt vom obigen _paint_todo_page().
        fetch_worker.bg_submit("todo_save:%s" % widget_id,
                                lambda: self._save_todo_items(widget_id))

    def _save_todo_items(self, widget_id):
        """Läuft im Hintergrund-Thread (KEIN LVGL-Zugriff!) - siehe
        _toggle_todo_item() oben. Liest self._parts[widget_id]["items"]
        ERST HIER ab (kein Snapshot vom Antipp-Zeitpunkt) - bei mehreren
        schnellen Antipp-Vorgängen hintereinander wird so immer der
        zuletzt gültige Stand gespeichert ("letzter Tipp gewinnt", gleiches
        Prinzip wie bei _wled_send_desired()/_ha_send_desired())."""
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        # Frisch von der Platte laden, NICHT ein evtl. veraltetes
        # cfg-Objekt weiterverwenden (gleiches Prinzip wie bei den
        # Speichern-Endpunkten in web_server.py), damit ein gleichzeitig
        # im Web-UI geöffnetes /notes nach einem Neuladen den aktuellen
        # Stand sieht statt etwas zu überschreiben.
        try:
            fresh_cfg = config.load()
            # Bugfix (Multi-Dashboard-Feature): hier
            # stand noch fresh_cfg["screens"]["dashboard"]["widgets"] - die
            # alte Einzel-Struktur, die es seit "screens.dashboards"
            # (Liste aus 2 Profilen) nicht mehr gibt. todo_widget war
            # dadurch IMMER None, das Speichern lief still ins Leere -
            # ein auf dem Display abgehaktes Notiz-Item sah zwar sofort
            # richtig aus (_paint_todo_page() lief ja), verschwand aber
            # beim nächsten Neustart/Live-Reload wieder, ohne dass
            # irgendwo eine sichtbare Fehlermeldung aufgetaucht wäre.
            # Das Widget gehört zwangsläufig zum gerade AKTIVEN Profil
            # (nur dessen DashboardScreen ist überhaupt gebaut/sichtbar,
            # wenn diese Methode durch einen Antipp-Callback ausgelöst wurde).
            profiles = fresh_cfg.get("screens", {}).get("dashboards", [])
            active_id = fresh_cfg.get("screens", {}).get("active_dashboard_id")
            active_profile = next((p for p in profiles if p.get("id") == active_id),
                                   profiles[0] if profiles else {})
            widgets = active_profile.get("widgets", [])
            todo_widget = next((w for w in widgets if w.get("id") == widget_id), None)
            if todo_widget is not None:
                todo_widget["items"] = items
                config.save(fresh_cfg)
        except Exception as e:
            print("Notiz-Speichern fehlgeschlagen:", e)

    def _advance_todo_page(self, widget_id):
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        rpp = parts["rows_per_page"]
        page_count = max(1, (len(items) + rpp - 1) // rpp)
        parts["page"] = (parts["page"] + 1) % page_count
        self._paint_todo_page(widget_id)

    def _paint_todo_page(self, widget_id):
        parts = self._parts.get(widget_id)
        if parts is None:
            return
        items = parts["items"]
        rpp = parts["rows_per_page"]
        start = parts["page"] * rpp
        chunk = items[start:start + rpp]
        for i, r in enumerate(parts["rows"]):
            if i < len(chunk):
                it = chunk[i]
                done = bool(it.get("done"))
                r["label"].set_text(to_ascii(it.get("text", "")))
                r["label"].set_style_text_color(_hex(COLORS["fg_faint"] if done else COLORS["fg"]), 0)
                # Umrandung bewusst IMMER grau (Nutzerwunsch), auch wenn erledigt:
                # erledigt = grün gefüllt, offen = grau umrandet und leer.
                r["box"].remove_flag(lv.obj.FLAG.HIDDEN)
                r["box"].set_style_bg_color(_hex(COLORS["up"]), 0)
                r["box"].set_style_bg_opa(255 if done else 0, 0)
                r["box"].set_style_border_color(_hex(COLORS["fg_faint"]), 0)
            else:
                r["label"].set_text("" if items else STRINGS["mm.todo.no_items"])
                # Leere Zeile (weniger Einträge als Zeilen): Box ausblenden.
                # Vorher blieb hier die Farbe der vorherigen Seite stehen
                # (grüne Umrandung an Zeilen ohne Eintrag nach dem Umblättern).
                r["box"].set_style_bg_opa(0, 0)
                r["box"].set_style_border_color(_hex(COLORS["fg_faint"]), 0)
                r["box"].add_flag(lv.obj.FLAG.HIDDEN)

    # ---- WLED-Lichtsteuerung (Nutzerwunsch: ein Widget, Farbrad +
    # Helligkeit + Ein/Aus, steuert ALLE konfigurierten WLED-Geräte
    # synchron, siehe config.py DEFAULTS["wled_lights"]) ----
    def _build_wled_light(self, card, cfg):
        card.add_title(cfg.get("title") or STRINGS["mm.wled.default_title"],
                        font=lv.font_montserrat_24, color=COLORS["accent"])
        widget_id = cfg["id"]
        if not _HAS_LVGL:
            return
        r_slider = g_slider = b_slider = slider = switch = status_label = None
        try:
            body_w = max(card.w - 2 * card.padding, 10)
            body_h = max(card.h - HEADER_HEIGHT - HEADER_GAP - 2 * card.padding, 10)

            row = lv.obj(card.content_parent())
            row.set_size(body_w, body_h)
            row.set_style_bg_opa(0, 0)
            row.set_style_border_width(0, 0)
            row.set_style_pad_all(0, 0)
            row.remove_flag(lv.obj.FLAG.SCROLLABLE)
            row.set_flex_flow(lv.FLEX_FLOW.ROW)
            row.set_flex_align(lv.FLEX_ALIGN.SPACE_EVENLY, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)

            # AUDIT-FIX (Nutzer-Meldung + Boot-Log: "'module' object has no
            # attribute 'colorwheel'"): "lv.colorwheel" existiert auf
            # diesem lvgl-Binding NICHT (vermutlich ein schlankerer Build
            # ohne dieses "Extra"-Widget, ähnliche Einschränkung wie beim
            # bereits bekannten lv.chart ohne set_axis_tick()) - der
            # gesamte Widget-Aufbau brach deshalb bei JEDEM Boot mit einer
            # Exception ab und zeigte nur die statische "nicht erreichbar"-
            # Ersatzkachel, unabhängig vom tatsächlichen WLAN-/Geräte-
            # Zustand. Ersatz: drei einfache R/G/B-Schieberegler
            # (lv.slider - an anderer Stelle im Projekt bereits
            # nachweislich funktionsfähig, siehe burger_menu.py-
            # Helligkeitsregler) statt eines LVGL-"Extra"-Widgets, dessen
            # Verfügbarkeit auf dieser Firmware nicht gegeben ist.
            colors_w = max(int(body_w * 0.5), 90)
            colors = lv.obj(row)
            colors.set_size(colors_w, body_h)
            colors.set_style_bg_opa(0, 0)
            colors.set_style_border_width(0, 0)
            colors.set_style_pad_all(0, 0)
            colors.remove_flag(lv.obj.FLAG.SCROLLABLE)
            colors.set_flex_flow(lv.FLEX_FLOW.COLUMN)
            colors.set_flex_align(lv.FLEX_ALIGN.SPACE_EVENLY, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)

            def _make_color_slider(parent, accent_hex):
                s = lv.slider(parent)
                s.set_width(max(colors_w - 16, 40))
                s.set_range(0, 255)
                s.set_value(255, lv_const.ANIM_OFF)
                # ANNAHME (nicht auf echter Hardware verifiziert): PART.
                # INDICATOR/PART.KNOB sind Standard-LVGL-Enums (kein
                # "Extra"-Feature wie colorwheel) - falls die Regler
                # trotzdem farblos bleiben, bitte melden, ist aber rein
                # kosmetisch (Funktion/Steuerung bleibt unabhängig davon
                # intakt, siehe try/except).
                try:
                    s.set_style_bg_color(_hex(accent_hex), lv.PART.INDICATOR)
                    s.set_style_bg_color(_hex(accent_hex), lv.PART.KNOB)
                except Exception:
                    pass
                return s

            r_slider = _make_color_slider(colors, "#e05a4e")
            g_slider = _make_color_slider(colors, "#4caf6a")
            b_slider = _make_color_slider(colors, "#4a7fd6")

            side_w = max(body_w - colors_w - 24, 60)
            side = lv.obj(row)
            side.set_size(side_w, body_h)
            side.set_style_bg_opa(0, 0)
            side.set_style_border_width(0, 0)
            side.set_style_pad_all(0, 0)
            side.remove_flag(lv.obj.FLAG.SCROLLABLE)
            side.set_flex_flow(lv.FLEX_FLOW.COLUMN)
            side.set_flex_align(lv.FLEX_ALIGN.SPACE_EVENLY, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)

            # Nutzerwunsch: Schalter-Optik/Treffbereich wie bei den Atom-/
            # Home-Assistant-Schaltern (siehe dashboard.py::_style_switch()/
            # _build_relay_pair() - grauer AUS-, grüner AN-Zustand, plus
            # vergrößerter Treffbereich per set_ext_click_area). Dieselben
            # beiden set_style_bg_color()-Aufrufe hier direkt inline, da
            # widget_catalog.py (Basisklasse) nicht von dashboard.py
            # importiert - _style_switch() dort ist umgekehrt für ALLE
            # Schalter-Widgets gedacht und kann diese Basisklasse nicht
            # zusätzlich importieren, ohne einen Zirkelbezug zu riskieren.
            switch = lv.switch(side)
            switch.set_size(80, 40)
            switch.set_style_bg_color(_hex(COLORS["fg_dim"]), lv.PART.MAIN)
            switch.set_style_bg_color(_hex(COLORS["up"]), lv.PART.INDICATOR | lv.STATE.CHECKED)
            switch.set_ext_click_area(20)

            slider = lv.slider(side)
            slider.set_width(max(side_w - 16, 40))
            slider.set_range(0, 255)
            slider.set_value(128, lv_const.ANIM_OFF)

            # Nutzerwunsch: die Status-Beschriftung unter dem Helligkeits-
            # regler weg - der Schalter zeigt AN/AUS jetzt schon selbst
            # farblich an (wie bei den Atom-/HA-Schaltern). Label bleibt wie
            # bei _build_ha_switch()/_build_relay_pair() bewusst bestehen
            # (nur unsichtbar), damit _fetch_wled_light() beim Anwenden von
            # Fehlermeldungen/Zustand nicht extra abgesichert werden muss.
            status_label = lv.label(side)
            status_label.set_text("--")
            status_label.set_style_text_font(lv.font_montserrat_24, 0)
            status_label.set_style_text_color(_hex(COLORS["fg_faint"]), 0)
            status_label.add_flag(lv.obj.FLAG.HIDDEN)
        except Exception as e:
            print("_build_wled_light: Aufbau fehlgeschlagen (%s):" % widget_id, e)
            card.add_label(STRINGS["mm.wled.unavailable"], font=lv.font_montserrat_24, color=COLORS["fg_faint"])
            r_slider = g_slider = b_slider = slider = switch = status_label = None

        self._parts[widget_id] = {
            "kind": "wled_light", "r_slider": r_slider, "g_slider": g_slider,
            "b_slider": b_slider, "slider": slider, "switch": switch,
            "status": status_label, "cfg": cfg,
        }

        # Events NUR hier im Hauptthread verdrahtet - die Handler selbst
        # lesen die LVGL-Objekte ebenfalls nur hier (siehe
        # _make_wled_handler()), der eigentliche Netzwerk-Versand läuft
        # danach im Hintergrund-Thread über fetch_worker.bg_submit(),
        # ohne dass dieser je ein LVGL-Objekt anfasst.
        for s in (r_slider, g_slider, b_slider, slider):
            if s is not None:
                s.add_event_cb(self._make_wled_handler(widget_id), lv.EVENT.RELEASED, None)
        if switch is not None:
            switch.add_event_cb(self._make_wled_handler(widget_id), lv.EVENT.VALUE_CHANGED, None)

    def _make_wled_handler(self, widget_id):
        """Geschlossen über widget_id - gleiches "letzter Tipp gewinnt"-
        Prinzip wie dashboard.py::_make_ha_toggle_handler(): Werte werden
        HIER im Hauptthread aus den LVGL-Objekten gelesen (das darf NUR
        hier passieren, NIE im Hintergrund-Thread) und als reines Zahlen-
        Dict an self._wled_desired übergeben; der Hintergrund-Thread
        (_wled_send_desired()) schickt danach nur noch diese Zahlen los,
        ohne selbst je ein LVGL-Objekt zu berühren. Absicherung gegen eine
        Exception im Callback über @lvgl_safe_callback (siehe
        lvgl_safety.py-Docstring)."""
        @lvgl_safe_callback(label="WLED-Widget %s" % widget_id)
        def _handler(e):
            parts = self._parts.get(widget_id)
            if parts is None:
                return
            cmd = {}
            r_slider = parts.get("r_slider")
            g_slider = parts.get("g_slider")
            b_slider = parts.get("b_slider")
            if r_slider is not None and g_slider is not None and b_slider is not None:
                cmd["rgb"] = (r_slider.get_value(), g_slider.get_value(), b_slider.get_value())
            slider = parts.get("slider")
            if slider is not None:
                cmd["bri"] = slider.get_value()
            switch = parts.get("switch")
            if switch is not None:
                cmd["on"] = switch.has_state(lv.STATE.CHECKED)
            self._wled_desired[widget_id] = cmd
            fetch_worker.bg_submit("wled_cmd:%s" % widget_id,
                                    lambda: self._wled_send_desired(widget_id))
        return _handler

    def _wled_send_desired(self, widget_id):
        """Läuft im Hintergrund-Thread (KEIN LVGL-Zugriff!) - schickt den
        ZULETZT gewünschten Zustand an ALLE konfigurierten WLED-Geräte
        (siehe widget_sources.py::set_wled_state()). Der tatsächliche
        Erfolg/Status spiegelt sich erst beim nächsten regulären
        _fetch_wled_light()-Zyklus (FETCH_INTERVAL_S["wled_light"], siehe
        oben) im Widget wider, NICHT direkt hier - diese Funktion darf ja
        kein LVGL anfassen."""
        cmd = self._wled_desired.pop(widget_id, None)
        if cmd is None:
            return
        widget_sources.set_wled_state(self.wled_devices, **cmd)

    def _fetch_wled_light(self, parts, data=None):
        if data is None:
            data = widget_sources.fetch_wled_state(self.wled_devices)
        status = parts.get("status")
        if not data or not data.get("ok"):
            if status is not None:
                status.set_text((data or {}).get("msg") or STRINGS["mm.wled.unavailable"])
            return
        if status is not None:
            status.set_text(STRINGS["mm.wled.on"] if data.get("on") else STRINGS["mm.wled.off"])
        r_slider = parts.get("r_slider")
        if r_slider is not None and data.get("r") is not None:
            r_slider.set_value(data.get("r"), lv_const.ANIM_OFF)
        g_slider = parts.get("g_slider")
        if g_slider is not None and data.get("g") is not None:
            g_slider.set_value(data.get("g"), lv_const.ANIM_OFF)
        b_slider = parts.get("b_slider")
        if b_slider is not None and data.get("b") is not None:
            b_slider.set_value(data.get("b"), lv_const.ANIM_OFF)
        slider = parts.get("slider")
        if slider is not None and data.get("bri") is not None:
            slider.set_value(data.get("bri"), lv_const.ANIM_OFF)
        switch = parts.get("switch")
        if switch is not None:
            if data.get("on"):
                switch.add_state(lv.STATE.CHECKED)
            else:
                switch.clear_state(lv.STATE.CHECKED)

    # ------------------------------------------------------------------
    # Gemeinsame Helfer
    # ------------------------------------------------------------------
    def _safe_get(self, path):
        try:
            return self.api.get_json(path)
        except Exception as e:
            return {"ok": False, "msg": str(e)}

    def _paint_message(self, rows, message):
        if rows:
            rows[0].set_text(message)
            for row in rows[1:]:
                row.set_text("")

    def _repaint_pages(self, widget_id, list_key, paint_fn):
        parts = self._parts.get(widget_id)
        if not parts or not parts.get(list_key):
            return
        page_count = max(1, (len(parts[list_key]) + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE)
        parts["page"] = (parts["page"] + 1) % page_count
        paint_fn(parts)

    def update_pc_status(self):
        """Eigener, schneller (3s) Update-Pfad für Computer-Status-Widgets,
        unabhängig vom trägen 20s-Grundtakt der übrigen Online-Widgets -
        aufgerufen von main.py::pc_status_task(). Docker-Status bleibt
        bewusst am normalen, gedrosselten Weg (FETCH_INTERVAL_S) - eine
        lokale, aber nicht ganz so zeitkritische Info wie die CPU/GPU-
        Auslastung.

        WICHTIG: Läuft jetzt auch über den Hintergrund-Thread (siehe
        fetch_worker.py) statt blockierend im Hauptthread - das lief
        bisher versehentlich synchron, obwohl gerade DIESES Widget am
        häufigsten (alle 3s statt alle 15 Minuten) einen Netzwerk-Zugriff
        auslöst und damit der wahrscheinlichste verbleibende Grund für
        das gemeldete gelegentliche Hängen der Uhr war."""
        pc_status_ids = [wid for wid, parts in self._parts.items() if parts.get("kind") == "pc_status"]
        if not pc_status_ids:
            return

        # 1. Ergebnisse von einem vorherigen Aufruf anwenden, falls
        # inzwischen fertig geworden (siehe collect_results()-Docstring -
        # NUR unsere eigenen IDs, nicht die des normalen 20s-Zyklus).
        for widget_id, data in fetch_worker.collect_results(widget_ids=pc_status_ids).items():
            self._last_data[widget_id] = data  # Web-UI-Live-Spiegel, siehe __init__-Docstring
            parts = self._parts.get(widget_id)
            if parts is not None:
                try:
                    self._fetch_pc_status(parts, data=data)
                except Exception as e:
                    print("Fehler beim Anwenden von PC-Status-Daten:", e)

        # 2. Neuen Abruf im Hintergrund anstoßen (nicht abwarten!). Gleicher
        # zentraler kurzer Backoff wie für alle anderen _BACKGROUND_
        # FETCHERS-Kinds (siehe _SHORT_BACKOFF_KWARGS-Kommentar oben) -
        # vorher eine eigene, leicht abweichende Einzelfall-Regel
        # (3s..15s) an dieser Stelle.
        for widget_id in pc_status_ids:
            fetch_worker.submit(widget_id, _BACKGROUND_FETCHERS["pc_status"], self,
                                self._parts[widget_id], **_SHORT_BACKOFF_KWARGS)
