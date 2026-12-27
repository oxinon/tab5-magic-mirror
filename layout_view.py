"""
Quer- und Hochformat der Dashboards (reine Logik, ohne LVGL - vom Gerät,
vom Web-UI und von den Tests genutzt).

Das GERÄT läuft entweder quer (1280 x 720, Raster je Dashboard wie bisher,
z.B. 4 x 3) oder hochkant (720 x 1280, Raster 2 x 4 oder 2 x 5 je Dashboard).
Die Ausrichtung gilt für das ganze Gerät (config.json "display.orientation")
und wirkt nach einem Neustart.

Jedes Dashboard hat für hochkant ein EIGENES Layout - Position, Größe und
An/Aus jeder Kachel stehen dafür im Unterfeld "portrait" des Widgets:

    {"id": "weather", "type": "weather", "position": "r1-c4", "enabled": true,
     "portrait": {"position": "r1-c2", "col_span": 1, "row_span": 1, "enabled": true}}

Solange ein Dashboard noch kein eigenes Hochkant-Layout hat (Profil-Feld
"portrait_layout" fehlt), wird es automatisch aus dem Querformat abgeleitet:
die eingeschalteten Kacheln der Reihe nach (Zeile für Zeile) ins schmale
Raster gelegt; was nicht mehr passt, ist hochkant ausgeschaltet.
"""

LANDSCAPE = "landscape"
PORTRAIT = "portrait"
PORTRAIT_COLS = 2
PORTRAIT_ROWS = (4, 5)
DEFAULT_PORTRAIT_ROWS = 4
LAYOUT_KEYS = ("position", "col_span", "row_span", "enabled")

# setRotation()-Werte (M5GFX, 90°-Schritte): quer war bisher 3; hochkant 0.
# "flip" dreht jeweils um 180°, falls das Bild auf dem Kopf steht.
ROTATION = {(LANDSCAPE, False): 3, (LANDSCAPE, True): 1,
            (PORTRAIT, False): 0, (PORTRAIT, True): 2}
SCREEN_SIZE = {LANDSCAPE: (1280, 720), PORTRAIT: (720, 1280)}


def orientation(cfg):
    disp = (cfg or {}).get("display") or {}
    return PORTRAIT if disp.get("orientation") == PORTRAIT else LANDSCAPE


def rotation(cfg):
    disp = (cfg or {}).get("display") or {}
    return ROTATION[(orientation(cfg), bool(disp.get("flip")))]


def portrait_rows(profile):
    try:
        rows = int((profile or {}).get("portrait_rows", DEFAULT_PORTRAIT_ROWS))
    except (TypeError, ValueError):
        rows = DEFAULT_PORTRAIT_ROWS
    return rows if rows in PORTRAIT_ROWS else DEFAULT_PORTRAIT_ROWS


def grid_for(profile, orient):
    if orient == PORTRAIT:
        return {"cols": PORTRAIT_COLS, "rows": portrait_rows(profile)}
    return dict((profile or {}).get("grid") or {"cols": 4, "rows": 3})


def _pos(position):
    try:
        r, c = position.split("-")
        return int(r[1:]), int(c[1:])
    except (AttributeError, ValueError, IndexError):
        return 99, 99


def _span(value, limit):
    try:
        value = int(value or 1)
    except (TypeError, ValueError):
        value = 1
    return max(1, min(value, limit))


def auto_portrait_layout(profile, rows=None):
    """Querformat -> Hochformat: eingeschaltete Kacheln in Lesereihenfolge
    (Zeile, Spalte) ins 2-spaltige Raster legen, erste freie Stelle, Größe
    auf das schmale Raster begrenzt. -> {widget_id: {position, col_span,
    row_span, enabled}}"""
    rows = rows or portrait_rows(profile)
    cols = PORTRAIT_COLS
    taken = set()
    out = {}
    widgets = [w for w in (profile or {}).get("widgets", []) if w.get("enabled", True)]
    widgets.sort(key=lambda w: _pos(w.get("position", "r1-c1")))
    for w in widgets:
        cs = _span(w.get("col_span", 1), cols)
        rs = _span(w.get("row_span", 1), rows)
        placed = None
        for r in range(1, rows - rs + 2):
            for c in range(1, cols - cs + 2):
                cells = [(rr, cc) for rr in range(r, r + rs) for cc in range(c, c + cs)]
                if not any(cell in taken for cell in cells):
                    placed = (r, c, cells)
                    break
            if placed:
                break
        if placed is None and (cs > 1 or rs > 1):
            # Große Kachel passt nicht mehr - als 1x1 noch einmal versuchen
            for r in range(1, rows + 1):
                for c in range(1, cols + 1):
                    if (r, c) not in taken:
                        placed = (r, c, [(r, c)])
                        cs = rs = 1
                        break
                if placed:
                    break
        if placed is None:
            out[w.get("id")] = {"position": "r1-c1", "col_span": 1, "row_span": 1, "enabled": False}
            continue
        r, c, cells = placed
        taken.update(cells)
        out[w.get("id")] = {"position": "r%d-c%d" % (r, c), "col_span": cs, "row_span": rs, "enabled": True}
    return out


def effective_profile(profile, orient):
    """Profil so, wie es in der gegebenen Ausrichtung angezeigt wird: Raster
    und je Widget Position/Größe/An-Aus der Ausrichtung. Querformat: das
    gespeicherte Profil unverändert. Hochformat: Kopien der Widgets mit den
    Werten aus "portrait" (bzw. der automatischen Vorbelegung)."""
    if orient != PORTRAIT:
        return profile
    rows = portrait_rows(profile)
    auto = None if profile.get("portrait_layout") else auto_portrait_layout(profile, rows)
    widgets = []
    for w in profile.get("widgets", []):
        ew = dict(w)
        if auto is not None:
            p = auto.get(w.get("id")) or {"enabled": False}
        else:
            p = w.get("portrait") or {"enabled": False}
        for k in LAYOUT_KEYS:
            if k in p:
                ew[k] = p[k]
        if not p.get("enabled"):
            ew["enabled"] = False
        ew.setdefault("position", "r1-c1")
        widgets.append(ew)
    out = dict(profile)
    out["grid"] = {"cols": PORTRAIT_COLS, "rows": rows}
    out["widgets"] = widgets
    return out


def store_portrait_layout(profile, incoming, old_widgets):
    """Im Hochkant-Editor gespeicherte Widgets übernehmen: Position/Größe/
    An-Aus wandern nach "portrait", die Querformat-Werte bleiben, wie sie
    waren (neue Kacheln sind im Querformat zunächst aus). -> Widget-Liste."""
    old_by_id = dict((w.get("id"), w) for w in old_widgets or [] if isinstance(w, dict))
    result = []
    for w in incoming:
        nw = dict(w)
        nw["portrait"] = dict((k, w[k]) for k in LAYOUT_KEYS if k in w)
        nw["portrait"].setdefault("enabled", True)
        old = old_by_id.get(w.get("id"))
        for k in LAYOUT_KEYS:
            if old is not None and k in old:
                nw[k] = old[k]
            elif old is None:
                nw.pop(k, None)
        if old is None:
            nw["position"] = "r1-c1"
            nw["enabled"] = False
        result.append(nw)
    profile["portrait_layout"] = True
    return result
