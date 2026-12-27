"""
Globale Statusleiste (oben auf jedem Screen sichtbar) - analog zur
Statusleiste auf einem Smartphone: Burger-Menü links, WLAN- und Akku-
Anzeige rechts.

Nutzt LVGLs eingebaute Symbol-Font (lv.SYMBOL.*) statt eigener Icon-
Dateien - BARS (Hamburger), WIFI und BATTERY_* stehen auf jeder
LVGL-Firmware zur Verfügung, ohne zusätzliche Fonts einbetten zu müssen.

Aktuell instanziiert jeder Screen seine eigene StatusBar (siehe
screens/environment.py). Sobald main.py/ein Screen-Manager existiert,
sollte das idealerweise EINE Instanz auf einer eigenen Top-Layer sein,
die über allen Screens liegen bleibt, statt bei jedem Screen-Wechsel neu
aufgebaut zu werden - siehe TODO in README.md.
"""

from theme import COLORS
from widgets import screen
from lvgl_safety import lvgl_safe_callback

try:
    import lvgl as lv
    _HAS_LVGL = True
except ImportError:
    _HAS_LVGL = False

BAR_HEIGHT = 44

# Zuletzt angezeigter Akku-/Ladezustand (modulweit, überlebt den Neubau
# der StatusBar bei einem Live-Reload).
_last_state = {"percent": 100, "charging": False}

if _HAS_LVGL:
    # (Schwellwert in %, Symbol) - von voll nach leer, erster Treffer gewinnt
    _BATTERY_SYMBOLS = [
        (85, lv.SYMBOL.BATTERY_FULL),
        (60, lv.SYMBOL.BATTERY_3),
        (35, lv.SYMBOL.BATTERY_2),
        (15, lv.SYMBOL.BATTERY_1),
        (0, lv.SYMBOL.BATTERY_EMPTY),
    ]
else:
    _BATTERY_SYMBOLS = []


def _battery_symbol(percent):
    for threshold, symbol in _BATTERY_SYMBOLS:
        if percent >= threshold:
            return symbol
    return _BATTERY_SYMBOLS[-1][1]


def _hex(color_hex):
    return lv.color_hex(int(color_hex.lstrip("#"), 16))


# Dashboard-Tabs (Nutzerwunsch: direkt zwischen den Dashboards wechseln,
# ohne jedes Mal das Burger-Menü zu öffnen) - mittig in der Statusleiste.
# 4 x 180px + 3 x 10px Abstand = 750px -> x = 265..1015, also deutlich
# frei vom Burger-Icon links (inkl. erweiterter Trefferzone bis ~88px)
# und von WLAN/Akku rechts (ab 1140px).
TAB_WIDTH = 180
TAB_HEIGHT = 34
TAB_GAP = 10
TAB_MAX = 4


def _set_label_dots(label):
    # Zu lange Profilnamen mit "..." kürzen statt über den Tab
    # hinauszulaufen. LVGL 9: lv.label.LONG_MODE.DOTS, ältere Bindings:
    # lv.label.LONG.DOT (gleiche Logik wie widget_catalog._set_label_dots).
    for attr, name in (("LONG_MODE", "DOTS"), ("LONG", "DOT"), ("LONG", "DOTS")):
        group = getattr(lv.label, attr, None)
        mode = getattr(group, name, None) if group is not None else None
        if mode is not None:
            try:
                label.set_long_mode(mode)
                return
            except Exception:
                pass


def _tab_label(name, tab_w):
    """Schmale Tabs (hochkant): "Dashboard 3" -> "Dash 3"; eigene Namen
    bleiben und werden bei Bedarf mit "..." gekürzt."""
    if tab_w < 140 and name.lower().startswith("dashboard "):
        return "Dash " + name[10:].strip()
    return name


def _tab_font():
    # 20px passt gut in die 44px hohe Leiste; nicht jede Firmware hat
    # jede Montserrat-Größe einkompiliert -> auf 16 zurückfallen.
    for name in ("font_montserrat_20", "font_montserrat_18", "font_montserrat_16"):
        font = getattr(lv, name, None)
        if font is not None:
            return font
    return lv.font_montserrat_16


class StatusBar:
    """
    on_menu_pressed: Callback ohne Argumente, aufgerufen beim Antippen des
    Burger-Icons (öffnet burger_menu.py - noch nicht Teil dieses Pakets).
    tabs: optionale Liste von {"id","name"} (die Dashboard-Profile) - wird
    als Tab-Leiste mittig in der Statusleiste angezeigt (max. 4).
    active_tab_id: id des aktuell angezeigten Profils (wird hervorgehoben).
    on_tab_selected: Callback(profile_id) beim Antippen eines ANDEREN Tabs.
    """

    def __init__(self, parent, on_menu_pressed=None, tabs=None,
                 active_tab_id=None, on_tab_selected=None):
        if not _HAS_LVGL:
            raise RuntimeError("StatusBar benötigt lvgl/m5ui (nur auf der Tab5 verfügbar)")

        self.bar = lv.obj(parent)
        w = screen.W   # 1280 quer, 720 hochkant
        self.bar.set_size(w, BAR_HEIGHT)
        self.bar.set_pos(0, 0)
        self.bar.set_style_bg_color(_hex(COLORS["bg"]), 0)
        self.bar.set_style_border_width(0, 0)
        self.bar.set_style_pad_all(0, 0)
        self.bar.remove_flag(lv.obj.FLAG.SCROLLABLE)

        # Burger-Menü (oben links) - eigener klickbarer Container statt nur
        # des Symbol-Labels, damit der Touch-Bereich groß genug ist (min.
        # ca. 48x48px Richtwert für Touch-Ziele, hier großzügiger für den
        # Grove-typischen "auf großem Screen tippen"-Anwendungsfall)
        self.menu_btn = lv.obj(self.bar)
        self.menu_btn.set_size(64, BAR_HEIGHT)
        self.menu_btn.set_pos(0, 0)
        self.menu_btn.set_style_bg_opa(0, 0)
        self.menu_btn.set_style_border_width(0, 0)
        self.menu_btn.set_style_pad_all(0, 0)
        self.menu_icon = lv.label(self.menu_btn)
        self.menu_icon.set_text(lv.SYMBOL.BARS)
        self.menu_icon.set_style_text_font(lv.font_montserrat_16, 0)
        self.menu_icon.set_style_text_color(_hex(COLORS["fg"]), 0)
        self.menu_icon.center()
        if on_menu_pressed:
            self.menu_btn.add_flag(lv.obj.FLAG.CLICKABLE)
            # Trefferzone zusätzlich über die sichtbaren 64x44px hinaus
            # vergrößern (Nutzerwunsch: "schwer zu treffen") - set_ext_
            # click_area() erweitert NUR den Touch-Bereich, nicht die
            # Optik/das Layout (Standard-LVGL-API genau für diesen Fall:
            # kleines Symbol, aber großzügigerer Antipp-Bereich). 24px
            # auf allen Seiten macht aus 64x44 effektiv ~112x92 -
            # praktisch verdoppelt, ohne dass der Button optisch größer
            # wirkt oder benachbarte StatusBar-Icons überlappt (WLAN/Akku-
            # Symbole sitzen alle rechts, mit deutlichem Abstand).
            self.menu_btn.set_ext_click_area(24)

            # Bisher OHNE jede Absicherung - eine Exception in
            # on_menu_pressed() (z.B. burger_menu.py) hätte den kompletten
            # m5ui/LVGL-Scheduler mitgerissen (siehe lvgl_safety.py-
            # Docstring). Optimierungs-Backlog Punkt 2.
            @lvgl_safe_callback(label="Burger-Menü-Button")
            def _on_menu_click(e):
                on_menu_pressed()
            self.menu_btn.add_event_cb(_on_menu_click, lv.EVENT.CLICKED, None)

        # Alarm-Symbol (CM4 SensorHub, siehe cm4_hub.check_alarms) - links vom
        # WLAN-Symbol, nur sichtbar, solange ein Alarm aktiv ist. Rot bei
        # kritischen, amber bei Warnungen; daneben die Anzahl bei mehreren.
        self.alarm_icon = lv.label(self.bar)
        self.alarm_icon.set_style_text_font(lv.font_montserrat_16, 0)
        self.alarm_icon.set_pos(w - 185, 20)
        self.alarm_icon.add_flag(lv.obj.FLAG.HIDDEN)
        self._alarm_state = None

        # WLAN-Icon (oben rechts, links vom Akku)
        self.wifi_icon = lv.label(self.bar)
        self.wifi_icon.set_style_text_font(lv.font_montserrat_16, 0)
        self.wifi_icon.set_text(lv.SYMBOL.WIFI)
        self.wifi_icon.set_pos(w - 140, 20)

        # Lade-Symbol (nur sichtbar, wenn USB-Strom anliegt - siehe set_battery)
        # Textfarbe explizit aus dem Theme setzen (wie WLAN/Akku). Vorher
        # fehlte das: Das Label nutzte die LVGL-Standardfarbe (dunkelgrau)
        # und war im Dark-Mode auf schwarzem Hintergrund unsichtbar.
        self.charge_icon = lv.label(self.bar)
        self.charge_icon.set_style_text_font(lv.font_montserrat_16, 0)
        self.charge_icon.set_style_text_color(_hex(COLORS["fg"]), 0)
        self.charge_icon.set_text(lv.SYMBOL.CHARGE)
        self.charge_icon.set_pos(w - 102, 20)
        self.charge_icon.add_flag(lv.obj.FLAG.HIDDEN)

        # Akku-Icon (ganz rechts). Nutzerwunsch: keine Prozent-/Spannungs-
        # Anzeige mehr in der Statusleiste - die Werte stehen weiterhin auf
        # der /system-Seite im Web-UI.
        self.battery_icon = lv.label(self.bar)
        self.battery_icon.set_style_text_font(lv.font_montserrat_16, 0)
        self.battery_icon.set_pos(w - 80, 20)
        self.battery_icon.set_style_text_color(_hex(COLORS["fg"]), 0)

        self._tab_switching = False
        self.tab_buttons = []
        if tabs and on_tab_selected is not None and len(tabs) >= 2:
            self._build_tabs(tabs[:TAB_MAX], active_tab_id, on_tab_selected)

        self.set_wifi_connected(False)
        # Letzten bekannten Akku-/Ladezustand übernehmen: Bei einem Live-
        # Reload (z.B. Theme-Wechsel) wird die Leiste neu gebaut - sonst
        # wäre der Blitz bis zum nächsten 5-s-Zyklus kurz verschwunden.
        self.set_battery(_last_state["percent"], charging=_last_state["charging"])

    def _build_tabs(self, tabs, active_tab_id, on_tab_selected):
        count = len(tabs)
        # Platz zwischen Burger-Icon (links, inkl. Trefferzone) und Alarm/
        # WLAN/Akku (rechts). Quer passen die Tabs mittig in voller Breite;
        # hochkant (720 px) werden sie schmaler und füllen den freien Platz.
        left, right = 92, screen.W - 190
        tab_w, gap = TAB_WIDTH, TAB_GAP
        total_w = count * tab_w + (count - 1) * gap
        if (screen.W - total_w) // 2 >= left and (screen.W + total_w) // 2 <= right:
            x = (screen.W - total_w) // 2
        else:
            gap = 6
            tab_w = max(48, (right - left - (count - 1) * gap) // count)
            total_w = count * tab_w + (count - 1) * gap
            x = left + max(0, (right - left - total_w) // 2)
        y = (BAR_HEIGHT - TAB_HEIGHT) // 2
        font = _tab_font() if tab_w >= 140 else lv.font_montserrat_16

        for tab in tabs:
            pid = tab["id"]
            active = (pid == active_tab_id)

            btn = lv.obj(self.bar)
            btn.set_size(tab_w, TAB_HEIGHT)
            btn.set_pos(x, y)
            btn.set_style_radius(8, 0)
            btn.set_style_pad_all(0, 0)
            btn.remove_flag(lv.obj.FLAG.SCROLLABLE)
            btn.set_style_border_width(1, 0)
            if active:
                # Aktiver Tab: gefüllt in Akzentfarbe (wie die Buttons im
                # Burger-Menü), Text in Hintergrundfarbe für Kontrast.
                btn.set_style_bg_color(_hex(COLORS["accent"]), 0)
                btn.set_style_bg_opa(255, 0)
                btn.set_style_border_color(_hex(COLORS["accent"]), 0)
                text_color = COLORS["bg"]
            else:
                btn.set_style_bg_opa(0, 0)
                btn.set_style_border_color(_hex(COLORS["fg_faint"]), 0)
                text_color = COLORS["fg_dim"]

            label = lv.label(btn)
            label.set_text(_tab_label(tab.get("name", pid), tab_w))
            label.set_style_text_font(font, 0)
            label.set_style_text_color(_hex(text_color), 0)
            label.set_width(tab_w - 12)
            _set_label_dots(label)
            try:
                label.set_style_text_align(lv.TEXT_ALIGN.CENTER, 0)
            except Exception:
                pass
            label.center()

            if not active:
                btn.add_flag(lv.obj.FLAG.CLICKABLE)
                # Etwas großzügigere Trefferzone nach oben/unten, ohne die
                # Nachbar-Tabs zu überlappen (Abstand 10px -> max. 5px).
                btn.set_ext_click_area(5)
                btn.add_event_cb(self._make_tab_handler(pid, on_tab_selected),
                                 lv.EVENT.CLICKED, None)

            self.tab_buttons.append(btn)
            x += tab_w + gap

    def _make_tab_handler(self, profile_id, on_tab_selected):
        # Gleicher Ablauf wie die Profil-Buttons im Burger-Menü: der
        # Callback baut den kompletten Screen (inkl. dieser Statusleiste)
        # per destroy()/page.clean() neu auf. Danach dürfen hier KEINE
        # LVGL-Objekte dieser Leiste mehr angefasst werden.
        # _tab_switching verhindert, dass ein Doppel-Tipp zwei Wechsel
        # hintereinander auf einem halb abgebauten Screen auslöst.
        @lvgl_safe_callback(label="Dashboard-Tab")
        def _handler(e):
            if self._tab_switching:
                return
            self._tab_switching = True
            on_tab_selected(profile_id)
        return _handler

    def set_alarm(self, count, critical=False):
        """count: Anzahl aktiver Alarme (0 = Symbol aus)."""
        state = (count, bool(critical))
        if state == self._alarm_state:
            return
        self._alarm_state = state
        if not count:
            self.alarm_icon.add_flag(lv.obj.FLAG.HIDDEN)
            return
        text = lv.SYMBOL.WARNING if count == 1 else "%s %d" % (lv.SYMBOL.WARNING, count)
        self.alarm_icon.set_text(text)
        self.alarm_icon.set_style_text_color(_hex(COLORS["red" if critical else "amber"]), 0)
        self.alarm_icon.remove_flag(lv.obj.FLAG.HIDDEN)

    def set_wifi_connected(self, connected):
        color = COLORS["fg"] if connected else COLORS["fg_faint"]
        self.wifi_icon.set_style_text_color(_hex(color), 0)

    def set_battery(self, percent, charging=False, voltage_mv=None):
        percent = max(0, min(100, percent))
        # Nutzerwunsch: Symbol IMMER hell (keine rote Warnfarbe mehr) - ohne
        # eingesteckten Akku (Versorgung nur über USB) schwankt der
        # gemessene Wert um die 15%-Schwelle, und das Symbol wechselte
        # ständig zwischen Rot und Weiß. Nur das Symbol selbst neu setzen,
        # wenn es sich ändert (spart unnötiges Neuzeichnen).
        symbol = _battery_symbol(percent)
        if symbol != getattr(self, "_last_symbol", None):
            self._last_symbol = symbol
            self.battery_icon.set_text(symbol)

        _last_state["percent"] = percent
        _last_state["charging"] = bool(charging)
        if charging:
            self.charge_icon.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self.charge_icon.add_flag(lv.obj.FLAG.HIDDEN)
