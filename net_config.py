"""
Netzwerk-Einstellungen: IP-Konfiguration (DHCP oder statisch) für WLAN und
das optionale LAN-Modul (M5Stack "LAN Module W5500 with PoE V12",
SKU K012-C-V12, am M5-Bus auf der Rückseite des Tab5).

Konfiguration in config.json unter "network" (siehe config.py DEFAULTS):
    "network": {
        "wlan": {"ip_mode": "dhcp"|"static", "ip", "netmask", "gateway", "dns"},
        "lan":  {"enabled", "cs", "rst", "int", "prefer",
                 "ip_mode", "ip", "netmask", "gateway", "dns"},
    }

WLAN: die WLAN-Verbindung selbst baut weiterhin wifi_manager.py auf. Diese
Datei setzt nur DANACH die statische Adresse (apply_wlan_ip(), von main.py
nach jedem erfolgreichen Verbinden aufgerufen). Bei "dhcp" wird nichts
verändert. Ein Wechsel von "static" zurück auf "dhcp" wirkt sicher erst
nach einem Neustart.

LAN: lan_task() (von main.py als eigener Task gestartet) initialisiert das
W5500-Modul über die UIFlow2-Klasse module.LANModule(cs, rst, int), wartet
auf das Kabel, setzt ggf. die statische Adresse und macht LAN auf Wunsch
zur bevorzugten Verbindung (set_default_netif()). Die drei Pins hängen von
den DIP-Schaltern auf dem Modul UND von der Belegung des Tab5-M5-Bus ab -
deshalb sind sie einstellbar und standardmäßig nicht gesetzt (-1), bis das
Modul da ist und die richtigen Werte bekannt sind.

UNVERIFIZIERT: LANModule ist in der UIFlow2-Doku dokumentiert, die
Kombination mit dem Tab5 (ESP32-P4) ist aber nicht explizit aufgeführt und
hier noch nicht auf Hardware getestet. Fehler werden abgefangen und in
lan_status() gemeldet - das restliche Programm läuft in jedem Fall weiter.
"""

try:
    import uasyncio as asyncio
except ImportError:
    import asyncio

try:
    import network
except ImportError:
    network = None  # Desktop-Test

IP_MODES = ("dhcp", "static")

# Laufzeit-Zustand des LAN-Moduls (für /api/network-status und /system)
_lan = None
_lan_state = {"enabled": False, "state": "aus", "link": False, "ip": None, "msg": None}
_wlan_static_applied = False


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------
def valid_ip(value):
    """True für eine gültige IPv4-Adresse wie "192.168.0.50"."""
    if not isinstance(value, str):
        return False
    parts = value.strip().split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        if not p.isdigit() or len(p) > 3:
            return False
        if int(p) > 255:
            return False
    return True


def valid_netmask(value):
    """Gültige, zusammenhängende Subnetzmaske (z.B. 255.255.255.0)."""
    if not valid_ip(value):
        return False
    bits = 0
    for p in value.split("."):
        bits = (bits << 8) | int(p)
    if bits == 0:
        return False
    inv = (~bits) & 0xFFFFFFFF
    return (inv & (inv + 1)) == 0  # nur Einsen links, Nullen rechts


def validate_ip_block(block, label):
    """Prüft einen WLAN-/LAN-Block. Rückgabe: Fehlertext oder None."""
    mode = block.get("ip_mode", "dhcp")
    if mode not in IP_MODES:
        return "%s: unbekannter IP-Modus %r" % (label, mode)
    if mode == "static":
        if not valid_ip(block.get("ip", "")):
            return "%s: ungültige IP-Adresse" % label
        if not valid_netmask(block.get("netmask", "")):
            return "%s: ungültige Subnetzmaske" % label
        if not valid_ip(block.get("gateway", "")):
            return "%s: ungültiges Gateway" % label
        dns = (block.get("dns") or "").strip()
        if dns and not valid_ip(dns):
            return "%s: ungültiger DNS-Server" % label
    return None


def _ifconfig_tuple(block):
    dns = (block.get("dns") or "").strip() or block.get("gateway")
    return (block["ip"].strip(), block["netmask"].strip(), block["gateway"].strip(), dns.strip())


def _net_cfg(cfg):
    return (cfg or {}).get("network", {}) or {}


# ---------------------------------------------------------------------------
# WLAN
# ---------------------------------------------------------------------------
def apply_wlan_ip(cfg):
    """Nach erfolgreicher WLAN-Verbindung aufrufen: setzt bei "static" die
    feste Adresse. Gibt True zurück, wenn eine statische Adresse gesetzt
    wurde. Fehler werden nur geloggt (die DHCP-Adresse bleibt dann aktiv)."""
    global _wlan_static_applied
    block = _net_cfg(cfg).get("wlan", {}) or {}
    if block.get("ip_mode", "dhcp") != "static" or network is None:
        return False
    err = validate_ip_block(block, "WLAN")
    if err:
        print("net_config: statische WLAN-IP nicht gesetzt -", err)
        return False
    try:
        wlan = network.WLAN(network.STA_IF)
        wlan.ifconfig(_ifconfig_tuple(block))
        _wlan_static_applied = True
        print("net_config: statische WLAN-IP gesetzt:", wlan.ifconfig())
        return True
    except Exception as e:
        print("net_config: statische WLAN-IP fehlgeschlagen:", e)
        return False


def wlan_status():
    info = {"ip": None, "netmask": None, "gateway": None, "dns": None,
            "static_applied": _wlan_static_applied}
    if network is None:
        return info
    try:
        wlan = network.WLAN(network.STA_IF)
        if wlan.isconnected():
            ip, mask, gw, dns = wlan.ifconfig()
            info.update({"ip": ip, "netmask": mask, "gateway": gw, "dns": dns})
    except Exception as e:
        info["msg"] = str(e)
    return info


# ---------------------------------------------------------------------------
# LAN (W5500-Modul)
# ---------------------------------------------------------------------------
def lan_status():
    return dict(_lan_state)


def lan_connected():
    """True, wenn das LAN-Modul läuft und ein Kabel mit Link steckt."""
    return _lan_state.get("state") == "verbunden"


def _set_state(state, msg=None, **extra):
    _lan_state["state"] = state
    _lan_state["msg"] = msg
    _lan_state.update(extra)


async def lan_task(cfg_load):
    """Eigener Task (main.py): initialisiert das LAN-Modul, falls aktiviert,
    und überwacht danach alle 10 s die Kabelverbindung. cfg_load: Funktion,
    die die aktuelle Konfiguration liefert (config.load_readonly)."""
    global _lan
    block = _net_cfg(cfg_load()).get("lan", {}) or {}
    _lan_state["enabled"] = bool(block.get("enabled"))
    if not block.get("enabled"):
        _set_state("aus")
        return

    pins = (int(block.get("cs", -1)), int(block.get("rst", -1)), int(block.get("int", -1)))
    if pins[0] < 0:
        _set_state("fehler", "Kein CS-Pin eingestellt (siehe /system -> Netzwerk)")
        return
    err = validate_ip_block(block, "LAN")
    if err:
        _set_state("fehler", err)
        return

    try:
        from module import LANModule
    except Exception as e:
        _set_state("fehler", "LANModule in dieser Firmware nicht verfügbar: %s" % e)
        return

    try:
        _set_state("start")
        _lan = LANModule(cs=pins[0], rst=pins[1], int=pins[2])
        _lan.active(True)
    except Exception as e:
        _lan = None
        _set_state("fehler", "Initialisierung fehlgeschlagen (Pins/DIP-Schalter prüfen): %s" % e)
        return

    configured = False
    while True:
        try:
            link = bool(_lan.isconnected())
        except Exception as e:
            _set_state("fehler", "Statusabfrage fehlgeschlagen: %s" % e, link=False)
            await asyncio.sleep(10)
            continue

        if link and not configured:
            try:
                if block.get("ip_mode") == "static":
                    _lan.ifconfig(_ifconfig_tuple(block))
                if block.get("prefer", True) and hasattr(_lan, "set_default_netif"):
                    _lan.set_default_netif()
                configured = True
            except Exception as e:
                _set_state("fehler", "IP-Konfiguration fehlgeschlagen: %s" % e, link=True)
                await asyncio.sleep(10)
                continue
        if not link:
            configured = False  # nach Kabel-Wiedereinstecken neu konfigurieren

        ip = None
        if link:
            try:
                ip = _lan.ifconfig()[0]
            except Exception:
                pass
        _set_state("verbunden" if link else "kein Kabel", None, link=link, ip=ip)
        await asyncio.sleep(10)


# ---------------------------------------------------------------------------
# Sensor-Netz (für sensor_hub.py)
# ---------------------------------------------------------------------------
def _ap():
    if network is None:
        return None
    try:
        ap = network.WLAN(network.AP_IF)
        return ap if ap.active() else None
    except Exception:
        return None


SENSOR_AP_MODES = ("off", "lan", "always")


def sensor_ap_cfg(cfg):
    return _net_cfg(cfg).get("sensor_ap", {}) or {}


def sensor_ap_mode(cfg):
    """Tatsächlich wirksamer Modus: "lan" nur, wenn das LAN-Modul aktiviert ist
    (sonst wäre das Tab5 ohne Heimnetz) - dann ersatzweise "off"."""
    mode = sensor_ap_cfg(cfg).get("mode", "off")
    if mode == "lan" and not (_net_cfg(cfg).get("lan", {}) or {}).get("enabled"):
        return "off"
    return mode if mode in SENSOR_AP_MODES else "off"


def validate_sensor_ap(block, lan_enabled, has_stored_password):
    mode = block.get("mode", "off")
    if mode not in SENSOR_AP_MODES:
        return "Sensor-AP: unbekannter Modus"
    if mode == "off":
        return None
    if mode == "lan" and not lan_enabled:
        return "Sensor-AP \"nur mit LAN\": zuerst das LAN-Modul aktivieren."
    ssid = block.get("ssid") or ""
    if not (1 <= len(ssid) <= 32):
        return "Sensor-AP: Name (SSID) 1-32 Zeichen."
    pw = block.get("password") or ""
    if pw and not (8 <= len(pw) <= 63):
        return "Sensor-AP: Passwort 8-63 Zeichen."
    if not pw and not has_stored_password:
        return "Sensor-AP: bitte ein Passwort (mind. 8 Zeichen) eintragen."
    try:
        ch = int(block.get("channel", 6))
    except (TypeError, ValueError):
        ch = 0
    if not 1 <= ch <= 13:
        return "Sensor-AP: Kanal 1-13."
    return None


def start_sensor_ap(cfg):
    """Access Point für die NanoC6 starten (Name/Passwort wie beim Core2).
    -> True bei Erfolg. Kanal nur im Modus "lan" (bei AP+STA bestimmt das
    Heim-WLAN den Kanal)."""
    if network is None:
        return False
    block = sensor_ap_cfg(cfg)
    mode = sensor_ap_mode(cfg)
    ssid = block.get("ssid") or "Core2"
    pw = block.get("password") or ""
    try:
        if mode == "lan":
            # WLAN nur als AP: eine noch bestehende Heimnetz-Verbindung trennen
            # (der WLAN-Chip ESP32-C6 kann einen Neustart des Tab5 verbunden
            # "überleben", siehe wifi_manager.early_connect)
            try:
                sta = network.WLAN(network.STA_IF)
                if sta.active():
                    try:
                        sta.disconnect()
                    except Exception:
                        pass
                    sta.active(False)
            except Exception as e:
                print("net_config: WLAN-Station nicht abgeschaltet:", e)
        ap = network.WLAN(network.AP_IF)
        ap.active(True)
        kw = {"essid": ssid}
        if pw:
            kw["password"] = pw
            kw["authmode"] = getattr(network, "AUTH_WPA2_PSK", 3)
        else:
            kw["authmode"] = getattr(network, "AUTH_OPEN", 0)
        if mode == "lan":
            kw["channel"] = int(block.get("channel", 6))
        try:
            ap.config(**kw)
        except Exception:
            # manche Ports nehmen nicht alle Schlüssel auf einmal
            for k, v in kw.items():
                try:
                    ap.config(**{k: v})
                except Exception as e:
                    print("net_config: AP-Einstellung %s nicht gesetzt: %s" % (k, e))
        print("net_config: Sensor-AP aktiv:", ssid, ap.ifconfig()[0])
        return True
    except Exception as e:
        print("net_config: Sensor-AP konnte nicht gestartet werden:", e)
        return False


def ap_station_count():
    """Anzahl der Geräte im Access Point des Tab5 (None = unbekannt/kein AP)."""
    ap = _ap()
    if ap is None:
        return None
    try:
        return len(ap.status("stations"))
    except Exception:
        return None


def sensor_ap_status():
    ap = _ap()
    if ap is None:
        return {"active": False}
    info = {"active": True}
    try:
        info["ip"] = ap.ifconfig()[0]
    except Exception:
        pass
    try:
        info["ssid"] = ap.config("essid")
    except Exception:
        pass
    info["stations"] = ap_station_count()
    return info


def sensor_net_ip():
    """Eigene IP in dem Netz, in dem die NanoC6-Sensoren hängen: der Access
    Point des Tab5, sonst das Heim-WLAN, sonst LAN (dann Sensoren im selben
    Netz, Suche im Netz dieser IP - wie beim Core2 im Station-Modus)."""
    ap = _ap()
    if ap is not None:
        try:
            return ap.ifconfig()[0]
        except Exception:
            pass
    w = wlan_status()
    if w.get("ip"):
        return w["ip"]
    return _lan_state.get("ip")


def network_status(cfg):
    """Für /api/network-status und die /system-Seite."""
    net = _net_cfg(cfg)
    ap_conf = dict(net.get("sensor_ap", {}) or {})
    ap_conf["has_password"] = bool(ap_conf.pop("password", ""))   # Passwort nie ausliefern
    return {
        "wlan": {"config": net.get("wlan", {}), "current": wlan_status()},
        "lan": {"config": net.get("lan", {}), "current": lan_status()},
        "sensor_ap": {"config": ap_conf, "current": sensor_ap_status(),
                      "effective_mode": sensor_ap_mode(cfg)},
    }
