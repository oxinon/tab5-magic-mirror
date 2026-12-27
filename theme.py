"""
Zentrale Design-Tokens. COLORS wird als EIN Dict-Objekt exportiert und bei
einem Theme-Wechsel nur in-place verändert (COLORS.clear() + .update()),
nicht neu zugewiesen - so bleiben alle bestehenden `from theme import
COLORS`-Importe in den Widget-Dateien automatisch aktuell, ohne dass jede
einzelne Datei stattdessen `theme.COLORS` qualifiziert referenzieren müsste.

Ein Theme-Wechsel färbt nur NEU erzeugte Widgets um, weil LVGL Farben beim
Erzeugen einmalig setzt. Deshalb baut main.py nach dem Speichern im Web-UI
(/system -> Darstellung) das Dashboard neu auf (Live-Reload, ca. 1 s).

Farbschemata (config "theme_mode"):
  dark      Original (schwarz, Messing)       light     hell
  night     Nachtblau                         terminal  Schwarz/Grün
  contrast  hoher Kontrast                    custom    eigene Farben aus
                                                        config "theme_colors"
Eigene Farben: bg, fg, fg_dim, fg_faint, accent, up (gut), amber (Warnung),
red (Alarm) als "#rrggbb"; fg_dim/fg_faint leer = aus Hintergrund und Text
gemischt. accent_dim und down werden immer abgeleitet.
"""

DARK = {
    "bg": "#000000",
    "fg": "#eef0f2",
    "fg_dim": "#8b8f96",
    "fg_faint": "#52555b",
    "accent": "#c9a15a",
    "accent_dim": "#7d6738",
    "up": "#7fae7a",
    "down": "#b96a5a",
    "amber": "#f5b942",
    "red": "#ff5555",
}

LIGHT = {
    "bg": "#f5f3ef",
    "fg": "#1c1b19",
    "fg_dim": "#5a5852",
    "fg_faint": "#8f8c84",
    "accent": "#9c7a3c",      # gedämpfteres Messing, damit es auf hellem Grund nicht grell wirkt
    "accent_dim": "#c9b183",
    "up": "#4f8a49",
    "down": "#a14a3a",
    "amber": "#c98f1d",
    "red": "#d13f3f",
}

# Weitere Vorlagen (wie beim CM4Stack SensorHub); fg_dim/fg_faint "" = gemischt
NIGHT = {"bg": "#0a1424", "fg": "#e3ecf7", "fg_dim": "", "fg_faint": "",
         "accent": "#6fa8e8", "up": "#5cc48a", "amber": "#f2b544", "red": "#ff6b6b"}
TERMINAL = {"bg": "#000000", "fg": "#b8f5c0", "fg_dim": "", "fg_faint": "",
            "accent": "#3ddc84", "up": "#3ddc84", "amber": "#e5d14a", "red": "#ff5c5c"}
CONTRAST = {"bg": "#000000", "fg": "#ffffff", "fg_dim": "#c8c8c8", "fg_faint": "#8a8a8a",
            "accent": "#ffd400", "up": "#00e676", "amber": "#ffb300", "red": "#ff3b3b"}

PRESETS = {"dark": DARK, "light": LIGHT, "night": NIGHT, "terminal": TERMINAL, "contrast": CONTRAST}
# Einstellbare Rollen (Web-UI) - in dieser Reihenfolge
ROLES = ("bg", "fg", "fg_dim", "fg_faint", "accent", "up", "amber", "red")
MODES = ("dark", "light", "night", "terminal", "contrast", "custom")

# Anteil Text an gedimmtem/schwachem Text im Original (auf Schwarz)
_T_DIM = 0x8b / 0xee
_T_FAINT = 0x52 / 0xee

# Startet dunkel (Original-Magic-Mirror-Optik); set_mode() wechselt
COLORS = dict(DARK)
_current_mode = "dark"

# Verfügbare LVGL/Montserrat-Größen auf der Tab5-Firmware (siehe Handoff-Doku)
FONT_SIZES = [12, 14, 16, 18, 20, 22, 24, 30, 36, 40, 44, 48]


def parse_color(v):
    """"#rrggbb" / "rrggbb" / "#rgb" -> "#rrggbb" (klein) oder None."""
    s = str(v or "").strip().lstrip("#").lower()
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return None
    for ch in s:
        if ch not in "0123456789abcdef":
            return None
    return "#" + s


def _split(c):
    n = int(c[1:], 16)
    return (n >> 16) & 255, (n >> 8) & 255, n & 255


def mix(a, b, t):
    """Farbe zwischen a (t=0) und b (t=1), beide "#rrggbb"."""
    t = min(1.0, max(0.0, t))
    pa, pb = _split(a), _split(b)
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * t)) for x, y in zip(pa, pb))


def luminance(c):
    r, g, b = _split(c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def palette(mode, custom=None):
    """Vollständige Palette (alle Schlüssel von DARK) für ein Schema."""
    if mode == "custom":
        base = DARK
        src = custom if isinstance(custom, dict) else {}
        pal = {}
        for k in ROLES:
            c = parse_color(src.get(k))
            if c is None and k not in ("fg_dim", "fg_faint"):
                c = base[k]
            pal[k] = c or ""
    else:
        src = PRESETS.get(mode) or DARK
        pal = dict((k, src.get(k) or "") for k in ROLES)
    bg, fg = pal["bg"], pal["fg"]
    if not pal["fg_dim"]:
        pal["fg_dim"] = mix(bg, fg, _T_DIM)
    if not pal["fg_faint"]:
        pal["fg_faint"] = mix(bg, fg, _T_FAINT)
    src_full = PRESETS.get(mode) if mode in ("dark", "light") else None
    pal["accent_dim"] = src_full["accent_dim"] if src_full else mix(bg, pal["accent"], 0.62)
    pal["down"] = src_full["down"] if src_full else mix(pal["red"], pal["fg_dim"], 0.35)
    return pal


def set_mode(mode, custom=None):
    """mode: eines aus MODES (unbekannt -> "dark"). custom: Farben für "custom".
    Verändert COLORS in-place (siehe Modul-Docstring oben), damit bestehende
    `from theme import COLORS`-Importe den neuen Werten automatisch folgen."""
    global _current_mode
    if mode not in MODES:
        mode = "dark"
    pal = palette(mode, custom)
    COLORS.clear()
    COLORS.update(pal)
    _current_mode = mode


def get_mode():
    return _current_mode


def is_dark():
    """Dunkler Hintergrund? (für Farben außerhalb des Schemas, z.B. Gauge-Blau)"""
    return luminance(COLORS.get("bg", "#000000")) < 128


def bg_int():
    """Hintergrundfarbe als Zahl (m5ui.M5Page(bg_c=...))."""
    return int(COLORS.get("bg", "#000000")[1:], 16)
