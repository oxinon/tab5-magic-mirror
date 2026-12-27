"""
Burger-Menü - seit dem Umbau auf ein konsolidiertes Haupt-Dashboard
(siehe screens/dashboard.py) im Kern ein Schnellzugriffs-Overlay für die
zwei Dinge, die man oft SOFORT auf dem Tab5-Display braucht, ohne erst
das Web-UI zu öffnen:

  1. WLAN-Status: Modus/Netzwerk/IP/Signal. Im Access-Point-Modus (kein
     bekanntes Heimnetz gefunden, siehe wifi_manager.connect_or_ap())
     zusätzlich das AP-Passwort - genau dann steht man ja typischerweise
     direkt vor dem Gerät und muss sich selbst erst mit "Tab5-Setup"
     verbinden, um die WLAN-Zugangsdaten übers Web-UI (/system)
     einzurichten. Alles Weitere an WLAN-Konfiguration passiert bewusst
     NICHT mehr hier (siehe screens/settings.py-Historie),
     sondern ausschließlich im Web-UI.
  2. Helligkeit: Slider, identisch zum früheren Settings-Screen.

Zusätzlich ein SCREEN-WECHSLER zwischen den (bis zu 4) Dashboard-
Profilen (siehe config.py "screens.dashboards"). Das frühere separate
Sensor-Dashboard wurde entfernt (zu rechenintensiv) und durch ein
viertes Dashboard-Profil ersetzt.

Live-Aktualisierung des WLAN-Status über einen LVGL-Timer, solange das
Menü offen ist (Timer wird beim Schließen sauber gelöscht).
"""

try:
    import lvgl as lv
    _HAS_LVGL = True
except ImportError:
    _HAS_LVGL = False

from theme import COLORS
from i18n import STRINGS
from widgets import lv_const
from lvgl_safety import lvgl_safe_callback
import wifi_manager
try:
    import net_config
except ImportError:
    net_config = None
import sys


def _hex(color_hex):
    return lv.color_hex(int(color_hex.lstrip("#"), 16))


class BurgerMenu:
    """
    page: die (einzige) m5ui.M5Page, über der das Overlay erscheint - wird
    auch für den Bildschirmwechsel wiederverwendet (siehe
    switch_to_dashboard/switch_to_sensor_screen unten), NICHT durch eine
    zweite Page ersetzt (zwei komplette 1280x720-Bildschirme gleichzeitig
    im Speicher haben beim ersten Test zu einem weißen, eingefrorenen
    Display geführt - vermutlich Speichererschöpfung).
    switch_to_dashboard / switch_to_sensor_screen: Callback()-Funktionen
    aus main.py, die den aktuellen Screen sauber abbauen (destroy()) und
    den jeweils anderen auf DERSELBEN Page neu aufbauen - genau das
    Prinzip, das der Live-Reload (siehe main.py::_do_reload()) schon
    nutzt. None -> kein "SENSOR-DASHBOARD"-Button.
    wifi_mgr: wifi_manager.WifiManager-Instanz (dasselbe Singleton, das
    main.py beim Boot für connect_or_ap() genutzt hat) oder None -> fällt
    auf das Modul-Singleton wifi_manager zurück.
    cfg / cfg_save: config.py-Funktionen bzw. das geladene Config-Dict,
    fürs Speichern der Helligkeit.
    on_brightness_changed: optionaler Callback(percent) für die echte
    Backlight-PWM (siehe main.py - TODO, noch ein reiner Print-Stub).
    """

    def __init__(self, page, wifi_mgr=None, cfg=None, cfg_save=None,
                 on_brightness_changed=None, switch_to_dashboard=None,
                 switch_to_sensor_screen=None, switch_dashboard_profile=None,
                 get_dashboard_profiles=None, get_active_dashboard_id=None):
        if not _HAS_LVGL:
            raise RuntimeError("BurgerMenu benötigt lvgl/m5ui (nur auf der Tab5 verfügbar)")
        self.page = page
        self.wifi_mgr = wifi_mgr or wifi_manager
        self.cfg = cfg or {}
        self.cfg_save = cfg_save
        self.on_brightness_changed = on_brightness_changed
        self.switch_to_dashboard = switch_to_dashboard
        self.switch_to_sensor_screen = switch_to_sensor_screen
        # Multi-Dashboard-Feature - switch_dashboard_
        # profile: Funktion(profile_id). get_dashboard_profiles: Funktion()
        # -> Liste von {"id","name"} (genau 2 Einträge erwartet, siehe
        # config.py "screens.dashboards"). get_active_dashboard_id:
        # Funktion() -> aktuell aktive profile_id, fürs Hervorheben des
        # richtigen Buttons beim Öffnen. Alle drei None -> kein Profil-
        # Umschalter im Menü (z.B. falls main.py sie nicht mitgibt).
        self.switch_dashboard_profile = switch_dashboard_profile
        self.get_dashboard_profiles = get_dashboard_profiles
        self.get_active_dashboard_id = get_active_dashboard_id
        self._overlay = None
        self._status_timer = None

    def open(self):
        if self._overlay is not None:
            return  # schon offen - zweites Antippen ignorieren

        self._overlay = lv.obj(self.page)
        from widgets import screen
        self._overlay.set_size(screen.W, screen.H)   # quer oder hochkant
        self._overlay.set_pos(0, 0)
        # Blickdicht statt halbtransparent (Nutzerwunsch: Geschwindigkeit
        # vor "Dashboard schimmert schwach durch") - eine halbtransparente
        # Fläche über den KOMPLETTEN 1280x720-Bildschirm hat LVGL zu einem
        # spürbaren (~2s) Alpha-Blending-Vorgang beim Öffnen gezwungen;
        # bg_opa=255 (voll deckend) braucht kein Blending mehr, sollte
        # praktisch sofort erscheinen. COLORS["bg"] statt reinem Schwarz,
        # damit es zum übrigen dunklen Theme passt statt wie ein hartes
        # schwarzes Loch zu wirken.
        self._overlay.set_style_bg_color(_hex(COLORS["bg"]), 0)
        self._overlay.set_style_bg_opa(255, 0)
        self._overlay.set_style_border_width(0, 0)
        self._overlay.set_style_pad_all(0, 0)
        self._overlay.add_flag(lv.obj.FLAG.CLICKABLE)  # Klicks aufs Overlay selbst schlucken

        panel = lv.obj(self._overlay)
        # Höhe 650 (Nutzerwunsch: zurück zu gestapelten Vollbreite-Buttons
        # statt der kompakten Nebeneinander-Reihen, dafür jetzt 3 Buttons
        # statt 2 - siehe _build_screen_switch_section() unten für die
        # genaue Höhen-Kontrollrechnung, die zu diesem Wert geführt hat).
        panel.set_size(460, 650)
        panel.set_pos(20, 60)
        panel.set_style_bg_color(_hex(COLORS["bg"]), 0)
        panel.set_style_border_width(1, 0)
        panel.set_style_border_color(_hex(COLORS["accent"]), 0)
        panel.set_style_pad_all(24, 0)
        panel.remove_flag(lv.obj.FLAG.SCROLLABLE)
        panel.set_flex_flow(lv.FLEX_FLOW.COLUMN)
        # CENTER auf der Querachse (zweiter Parameter) - vorher fehlte das
        # komplett, wodurch LVGL alle Kinder standardmäßig LINKSBÜNDIG
        # ausgerichtet hat: schmalere Elemente (z.B. die 360px-Buttons bei
        # ~412px verfügbarer Breite) ließen dadurch rechts sichtbar mehr
        # Leerraum als links (Asymmetrie-Meldung).
        panel.set_flex_align(lv.FLEX_ALIGN.START, lv.FLEX_ALIGN.CENTER, lv.FLEX_ALIGN.CENTER)
        panel.set_style_pad_row(8, 0)

        self._build_wifi_section(panel)
        self._build_brightness_section(panel)
        self._build_screen_switch_section(panel)

        close_btn = lv.button(panel)
        close_btn.set_size(360, 50)
        close_btn.set_style_bg_color(_hex(COLORS["fg_faint"]), 0)
        close_label = lv.label(close_btn)
        close_label.set_text(STRINGS.get("menu.close", "Schließen"))
        close_label.set_style_text_font(lv.font_montserrat_24, 0)
        close_label.center()
        close_btn.add_event_cb(lambda e: self.close(), lv.EVENT.CLICKED, None)

    # ------------------------------------------------------------------
    # WLAN-Status (+ AP-Passwort im AP-Modus)
    # ------------------------------------------------------------------
    def _build_wifi_section(self, panel):
        title = lv.label(panel)
        title.set_text(STRINGS["settings.wifi"])
        title.set_style_text_font(lv.font_montserrat_24, 0)
        title.set_style_text_color(_hex(COLORS["accent"]), 0)
        title.set_style_text_letter_space(2, 0)

        self._wifi_mode_label = lv.label(panel)
        self._wifi_mode_label.set_style_text_font(lv.font_montserrat_24, 0)
        self._wifi_mode_label.set_style_text_color(_hex(COLORS["fg"]), 0)

        self._wifi_ssid_label = lv.label(panel)
        self._wifi_ssid_label.set_style_text_font(lv.font_montserrat_24, 0)
        self._wifi_ssid_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)

        self._wifi_ip_label = lv.label(panel)
        self._wifi_ip_label.set_style_text_font(lv.font_montserrat_24, 0)
        self._wifi_ip_label.set_style_text_color(_hex(COLORS["fg_dim"]), 0)

        self._wifi_signal_label = lv.label(panel)
        self._wifi_signal_label.set_style_text_font(lv.font_montserrat_24, 0)
        self._wifi_signal_label.set_style_text_color(_hex(COLORS["fg_faint"]), 0)

        # Nur im AP-Modus sichtbar/gefüllt (siehe _refresh_wifi_status) -
        # genau dann braucht man das Passwort, um sich selbst erst mit
        # "Tab5-Setup" zu verbinden.
        self._wifi_password_label = lv.label(panel)
        self._wifi_password_label.set_style_text_font(lv.font_montserrat_24, 0)
        self._wifi_password_label.set_style_text_color(_hex(COLORS["amber"]), 0)

        self._refresh_wifi_status()
        # AUDIT-FIX (Nutzer-Log: "RuntimeError: schedule queue full" direkt
        # nach dem WLAN-Verbindungsaufbau) - dieser 3s-Timer lief bisher
        # OHNE @lvgl_safe_callback-Sicherheitsnetz, anders als jeder andere
        # lv.timer_create()-Aufruf in diesem Projekt (siehe dashboard.py/
        # widget_catalog.py/sensor_history_screen.py). Eine Exception in
        # self.wifi_mgr.status() (z.B. während des WLAN-Verbindungsaufbaus,
        # wenn sich Modus/IP mitten in der Abfrage ändern) reißt dadurch
        # unbehandelt den m5ui/LVGL-Scheduler mit - genau der Mechanismus,
        # der schon in config.py::save() dokumentiert ist.
        self._status_timer = lv.timer_create(
            lvgl_safe_callback(label="Burger-Menü-WLAN-Status")(lambda t: self._refresh_wifi_status()),
            3000, None)

    def _refresh_wifi_status(self):
        status = self.wifi_mgr.status()
        mode = status.get("mode")
        mode_text = {
            "sta": STRINGS["wifi.mode_sta"],
            "ap": STRINGS["wifi.mode_ap"],
        }.get(mode, STRINGS["wifi.mode_unknown"])
        self._wifi_mode_label.set_text("%s: %s" % (STRINGS["wifi.mode"], mode_text))
        ssid_text = status.get("ssid") or "--"
        ip_text = status.get("ip") or "--"
        # LAN-Modul / Sensor-AP (net_config.py): im Modus "nur mit LAN" hat
        # das WLAN keine Heimnetz-Adresse - dann die LAN-Adresse zeigen,
        # damit das Web-UI auffindbar bleibt.
        if net_config is not None:
            try:
                ap = net_config.sensor_ap_status()
                lan = net_config.lan_status()
                if mode not in ("sta", "ap") and ap.get("active"):
                    self._wifi_mode_label.set_text("%s: Eigener AP" % STRINGS["wifi.mode"])
                    ssid_text = "%s (%s)" % (ap.get("ssid") or "--", ap.get("ip") or "--")
                if lan.get("ip"):
                    ip_text = ("LAN %s" % lan["ip"]) if ip_text == "--" else ("%s / LAN %s" % (ip_text, lan["ip"]))
                elif lan.get("enabled"):
                    ip_text = "%s / LAN: %s" % (ip_text, lan.get("state"))
            except Exception:
                pass
        self._wifi_ssid_label.set_text("%s: %s" % (STRINGS["wifi.ssid"], ssid_text))
        self._wifi_ip_label.set_text("%s: %s" % (STRINGS["wifi.ip"], ip_text))
        rssi = status.get("rssi")
        # Ein leeres Label nimmt im Flex-Layout trotzdem eine eigene Zeile
        # PLUS einen vollen pad_row-Abstand ein - bei ohnehin schon knapper
        # Höhe (siehe open()-Kommentar zu PANEL-Höhe) lieber ganz
        # ausblenden, statt nur den Text zu leeren.
        if rssi is not None:
            self._wifi_signal_label.set_text("%s: %d dBm" % (STRINGS["wifi.signal"], rssi))
            self._wifi_signal_label.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self._wifi_signal_label.add_flag(lv.obj.FLAG.HIDDEN)

        if mode == "ap":
            self._wifi_password_label.set_text(
                "%s: %s" % (STRINGS["wifi.ap_password"], wifi_manager.ap_password()))
            self._wifi_password_label.remove_flag(lv.obj.FLAG.HIDDEN)
        else:
            self._wifi_password_label.add_flag(lv.obj.FLAG.HIDDEN)

    # ------------------------------------------------------------------
    # Helligkeit
    # ------------------------------------------------------------------
    def _build_brightness_section(self, panel):
        title = lv.label(panel)
        title.set_text(STRINGS["settings.brightness"])
        title.set_style_text_font(lv.font_montserrat_24, 0)
        title.set_style_text_color(_hex(COLORS["accent"]), 0)
        title.set_style_text_letter_space(2, 0)

        row = lv.obj(panel)
        row.set_size(400, 54)
        row.set_style_bg_opa(0, 0)
        row.set_style_border_width(0, 0)
        row.set_style_pad_all(0, 0)

        self._brightness_slider = lv.slider(row)
        self._brightness_slider.set_pos(0, 16)
        self._brightness_slider.set_size(280, 20)
        self._brightness_slider.set_range(10, 100)
        self._brightness_slider.set_value(self.cfg.get("brightness", 80), lv_const.ANIM_OFF)
        self._brightness_slider.add_event_cb(self._on_brightness_changed, lv.EVENT.VALUE_CHANGED, None)

        self._brightness_value_label = lv.label(row)
        self._brightness_value_label.set_pos(300, 14)
        self._brightness_value_label.set_style_text_font(lv.font_montserrat_24, 0)
        self._brightness_value_label.set_style_text_color(_hex(COLORS["fg"]), 0)
        self._brightness_value_label.set_text("%d%%" % self.cfg.get("brightness", 80))

    def _build_screen_switch_section(self, panel):
        # Reihenfolge: Dashboard 1-4 (Schließen-Button separat unten in open()).
        # WICHTIG: JEDER Button läuft über self._switch() statt den
        # jeweiligen Callback direkt aufzurufen - self._switch() schließt
        # das Menü ZUERST (löscht Overlay/Panel/Timer sauber), BEVOR der
        # eigentliche Wechsel (der auf main.py-Seite u.a. page.clean()
        # auslöst) überhaupt läuft. Ein früherer Versuch mit einem
        # eigenen Umschalt-Button, der NACH dem Wechsel noch sein
        # eigenes Label aktualisieren wollte, ist genau daran gescheitert
        # (LvReferenceError: page.clean() hatte das Label da schon
        # gelöscht).
        title = lv.label(panel)
        title.set_text("BILDSCHIRM")
        title.set_style_text_font(lv.font_montserrat_24, 0)
        title.set_style_text_color(_hex(COLORS["accent"]), 0)
        title.set_style_text_letter_space(2, 0)

        def _add_button(text, switch_fn):
            btn = lv.button(panel)
            btn.set_size(360, 50)
            btn.set_style_bg_color(_hex(COLORS["accent"]), 0)
            label = lv.label(btn)
            label.set_text(text)
            label.set_style_text_font(lv.font_montserrat_24, 0)
            label.center()
            btn.add_event_cb(lambda e: self._switch(switch_fn), lv.EVENT.CLICKED, None)

        # Dashboard-Profil-Buttons (Multi-Dashboard-Feature)
        # - je einer pro Profil (inzwischen 4, siehe
        # config.py DEFAULTS["screens"]["dashboards"]), ersetzt den
        # früheren einzelnen generischen "DASHBOARD"-Button. Fällt auf
        # genau diesen alten generischen Button zurück, falls main.py die
        # nötigen Callbacks (noch) nicht mitgibt - z.B. während einer
        # Übergangsphase ohne Multi-Dashboard-Wiring. [:4]: die Panel-Höhe
        # oben ist auf 4 Bildschirm-Buttons ausgelegt (vorher 3 Profile +
        # Sensor-Dashboard) - ein fünftes Profil würde einfach nicht mehr
        # angezeigt, statt das Panel zu sprengen.
        profiles = []
        if self.switch_dashboard_profile is not None and self.get_dashboard_profiles is not None:
            profiles = self.get_dashboard_profiles()[:4]

        if len(profiles) >= 2:
            for p in profiles:
                pid = p["id"]
                _add_button(p.get("name", pid).upper(),
                            lambda pid=pid: self.switch_dashboard_profile(pid))
        else:
            _add_button("DASHBOARD", self.switch_to_dashboard)


    @lvgl_safe_callback(label="Bildschirmwechsel")
    def _switch(self, switch_fn):
        # Absicherung läuft jetzt über @lvgl_safe_callback (Optimierungs-
        # Backlog Punkt 2) statt über ein eigenes
        # try/except - der Decorator übernimmt inzwischen genau das hier
        # zuerst eingeführte sys.print_exception()-Verhalten (voller
        # Traceback mit Zeilennummer statt nur der Fehlermeldung, sonst
        # sieht man im Log oft nur etwas wie "function takes 3 positional
        # arguments but 2 were given" ohne zu wissen, WELCHER Aufruf das
        # war) - besonders wichtig hier, da das Sensor-Dashboard als
        # erster Screen in diesem Projekt lv.chart nutzt und noch nicht
        # auf echter Hardware bewährt ist.
        if switch_fn is None:
            return
        self.close()
        switch_fn()

    @lvgl_safe_callback(label="Helligkeits-Slider")
    def _on_brightness_changed(self, e):
        # cfg_save wird von main.py inzwischen als config.request_save
        # (nicht mehr config.save) hereingereicht - siehe Optimierungs-
        # Backlog Punkt 3 (Debounced Config-Save): genau
        # DIESER Slider war der eigentliche Auslöser für diesen Backlog-
        # Punkt (siehe config.py::save()-Docstring) - ein Sliderzug feuert
        # potenziell viele VALUE_CHANGED-Events in schneller Folge, und
        # request_save() bündelt die zu EINEM Schreibvorgang 2s nach dem
        # Loslassen, statt bei jedem einzelnen Event den Flash zu
        # beschreiben. Für den Aufrufer hier ändert sich nichts (gleiche
        # Signatur cfg_save(cfg)) - main.py entscheidet, welche der
        # beiden Funktionen hereingereicht wird.
        percent = self._brightness_slider.get_value()
        self._brightness_value_label.set_text("%d%%" % percent)
        self.cfg["brightness"] = percent
        if self.cfg_save is not None:
            self.cfg_save(self.cfg)
        if self.on_brightness_changed is not None:
            self.on_brightness_changed(percent)

    # ------------------------------------------------------------------
    @lvgl_safe_callback(label="Burger-Menü schließen")
    def close(self):
        if self._status_timer is not None:
            self._status_timer.delete()
            self._status_timer = None
        if self._overlay is not None:
            self._overlay.delete()
            self._overlay = None
