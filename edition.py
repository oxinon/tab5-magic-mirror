"""
Betriebsart des Tab5 - "online" (Info-Dashboard) oder "hmi" (Messwerte).

Früher waren das zwei getrennte Projekte (tab5-online und tab5-hmi, beide
aus dem Gesamtprojekt tab5-dash entstanden, damit das Tab5 nicht alles
gleichzeitig laden muss). Jetzt ist es wieder EIN Projekt, aber die
Betriebsart wird beim Start festgelegt und nur deren Teil geladen:

  online: Internet-Kacheln (News, Krypto, Aktien, Wetter, Warnungen,
          DEFCON, Kalender ...), PC-/Server-Status, KI-Widgets, Home
          Assistant, WLED, Atom-Schalter, Notizen/Logo/Komplimente, die
          Tab5-Sensoren (Klima, Luftqualität, Lärm) und Extern 1/2.
  hmi:    Messwerte und Sensoren - CM4 SensorHub (log p-h, h,x, Kälte-
          anlage, Energie ...), Tab5-Sensoren inkl. Erdbeben, Diagramme und
          Gauges, Atom-Schalter, dazu Uhr, Wetter, Logo und die KI-Widgets.

Umgeschaltet wird im Web-UI unter /system ("Betriebsart"); danach startet
das Tab5 neu. Die Betriebsart steht in config.json unter "mode"; jede
Betriebsart behält ihre eigenen Dashboards (config.py: "parked_screens").
Ältere Configs ohne "mode" werden an ihren Kacheln erkannt.

Dieses Modul liest config.json selbst (config.py importiert edition, nicht
umgekehrt). Tests setzen die Betriebsart mit der Umgebungsvariable TAB5_MODE.
"""

try:
    import ujson as _json
except ImportError:
    import json as _json

CONFIG_PATH = "/flash/config.json"      # wie config.CONFIG_PATH
DEFAULT_MODE = "hmi"                    # neues Gerät ohne config.json

# Kacheltypen je Betriebsart (der Rest steht im Editor nicht zur Wahl und
# wird beim Laden aus den aktiven Dashboards entfernt, siehe config.py)
_COMMON_TYPES = ("clock", "weather", "logo", "dc_monitor", "dc_monitor_light",
                 "climate", "air_quality", "acoustic", "equalizer", "noise_level",
                 "env_sensor_mirror", "relay_pair")

MODES = {
    "online": {
        "title": "Tab5 Online",
        "label": "Online-Dashboard (News, Kalender, Home Assistant ...)",
        "widget_types": _COMMON_TYPES + (
            "calendar", "news", "crypto", "stocks", "quote",
            "warnings", "air_quality_mirror", "elbe_pegel", "ews", "defcon",
            "pc_status", "server_status", "ha_entity", "ha_switch", "wled_light",
            "compliments", "todo"),
        # Mögliche Quellen ("sensor") der Klima-/Luftqualitäts-Kacheln
        "tile_sources": ("internal", "ext1", "ext2", "url"),
        "max_external": 2,      # Extern 1/2 (Adresse unter /sensors)
    },
    "hmi": {
        "title": "Tab5 HMI",
        "label": "HMI / Messwerte (SensorHub, log p-h, h,x, Diagramme ...)",
        "widget_types": _COMMON_TYPES + (
            "hub_lgph", "hub_lgph_values", "hub_hx", "hub_hx_values", "acceleration",
            "bar_chart", "line_chart", "gauge", "pressure_diff",
            "hub_noise", "hub_motion", "hub_cooling", "hub_energy", "hub_system", "hub_diff"),
        "tile_sources": ("internal",) + tuple("hub%d" % i for i in range(1, 10)),
        "max_external": 0,      # Sensoren kommen vom CM4 SensorHub
    },
}

# Kacheln, an denen eine alte config.json ohne "mode" erkannt wird
_ONLY = {m: set(MODES[m]["widget_types"]) - set(_COMMON_TYPES) for m in MODES}


def _read_cfg():
    for path in (CONFIG_PATH, CONFIG_PATH + ".tmp", CONFIG_PATH + ".bak"):
        try:
            with open(path) as f:
                cfg = _json.load(f)
            if isinstance(cfg, dict):
                return cfg
        except Exception:
            pass
    return None


def guess_mode(cfg):
    """Betriebsart einer config.json: "mode", sonst an den Kacheln erkannt
    (tab5-online/tab5-hmi haben die Kacheln des anderen Projekts entfernt)."""
    if not isinstance(cfg, dict):
        return DEFAULT_MODE
    mode = cfg.get("mode")
    if mode in MODES:
        return mode
    score = {m: 0 for m in MODES}
    screens = cfg.get("screens") if isinstance(cfg.get("screens"), dict) else {}
    for profile in screens.get("dashboards") or []:
        for w in (profile.get("widgets") or []) if isinstance(profile, dict) else []:
            t = w.get("type") if isinstance(w, dict) else None
            for m in MODES:
                if t in _ONLY[m]:
                    score[m] += 2 if w.get("enabled", True) else 1
    best = max(score, key=lambda m: score[m])
    if score[best] == 0:
        # keine eindeutigen Kacheln: SensorHub eingerichtet -> HMI
        hub = cfg.get("cm4_hub") if isinstance(cfg.get("cm4_hub"), dict) else {}
        return "hmi" if hub.get("enabled") or hub.get("base_url") else DEFAULT_MODE
    return best


def _detect():
    try:
        import os
        env = os.environ.get("TAB5_MODE")       # nur CPython (Tests)
        if env in MODES:
            return env
    except Exception:
        pass
    return guess_mode(_read_cfg())


def _apply(mode):
    """Modul-Konstanten auf eine Betriebsart setzen (beim Start; Tests)."""
    global NAME, TITLE, WIDGET_TYPES, TILE_SOURCES, MAX_EXTERNAL, IS_ONLINE, IS_HMI
    m = MODES[mode]
    NAME = mode
    TITLE = m["title"]
    WIDGET_TYPES = m["widget_types"]
    TILE_SOURCES = m["tile_sources"]
    MAX_EXTERNAL = m["max_external"]
    IS_ONLINE = mode == "online"
    IS_HMI = mode == "hmi"


NAME = TITLE = None
WIDGET_TYPES = TILE_SOURCES = ()
MAX_EXTERNAL = 0
IS_ONLINE = IS_HMI = False
_apply(_detect())
