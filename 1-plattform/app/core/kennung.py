"""Kennzeichnung der Bauteile: QR-Code dauerhaft, TipToi online oder TipToi offline – in der Plattform umschaltbar.

  fest          QR-Code mit fester GS1-Digital-Link-URL (wie bisher). Alle Daten in der Begleitkarte (Datenbank).
  punktcode     TipToi online: unsichtbares Punktraster (IR-Tinte) trägt nur Nummer + Zone; Inhalt aus der Datenbank.
  punktoffline  TipToi offline: wie online, aber bei jedem Schritt wird eine Zone mit den Kerndaten dazugedruckt –
                der Lesestift liest diese Kerndaten auch ohne Datenbank (Kapazität ca. 1 kB je Objekt, Annahme).

Die Wahl gilt für die ganze Plattform (Einstellung „kennzeichnung“). Funktionen und Daten bleiben gleich, es ändert
sich nur, wie die Kennung am Objekt aussieht, wie sie gelesen wird und was ohne Datenbank lesbar ist.
"""
import html
import json
import zlib

VARIANTEN = {
    "fest": dict(titel="QR-Code dauerhaft", kurz="QR-Code",
                 text="QR-Code mit fester Adresse (GS1 Digital Link). Ändert sich nie; alle Daten liegen in der Begleitkarte und "
                      "erscheinen beim Scannen mit dem Smartphone."),
    "punktcode": dict(titel="TipToi online (Punktraster)", kurz="TipToi online",
                      text="Unsichtbares Punktraster (IR-Tinte) wie bei tiptoi-Büchern. Der Lesestift erkennt Nummer und Zone; "
                           "der Inhalt kommt aus der Begleitkarte (Datenbank). Ohne Datenbank nur die Nummer."),
    "punktoffline": dict(titel="TipToi offline (Punktraster mit Infos vor Ort)", kurz="TipToi offline",
                         text="Wie TipToi online, aber bei jedem Schritt wird eine Zone mit den Kerndaten dazugedruckt "
                              "(Werk, Handdrucker, Druckkopf am Greifer). Diese Kerndaten sind auch ohne Datenbank lesbar."),
}
KAPAZITAET_B = 1024     # Annahme: lesbare Rasterkapazität je Objekt
KOPF_B = 4              # je Zone: Schritt, Länge, Prüfsumme
ZONEN_ONLINE = ["Allgemein", "Anschluss", "Oberfläche"]
_CACHE = {"v": None}
_PC = {}                # Nummer -> "kind:key" (zusätzlich in den Einstellungen gespeichert)


# ------------------------------------------------------------------ Einstellung
def aktuell() -> str:
    if _CACHE["v"] is None:
        try:
            from app.auth import STORE
            v = STORE.setting("kennzeichnung")
        except Exception:  # noqa: BLE001
            v = None
        _CACHE["v"] = v if v in VARIANTEN else "fest"
    return _CACHE["v"]


def setzen(v: str):
    if v not in VARIANTEN:
        raise ValueError(f"Unbekannte Kennzeichnung: {v}")
    from app.auth import STORE
    STORE.set_setting("kennzeichnung", v)
    _CACHE["v"] = v


def info_allgemein() -> dict:
    v = aktuell()
    return dict(variante=v, **VARIANTEN[v], varianten=VARIANTEN, kapazitaet_b=KAPAZITAET_B)


# ------------------------------------------------------------------ Nummer im Punktraster
def nummer(kind: str, key: str) -> str:
    """Kurze, feste Nummer im Raster (wie die OID-Nummer beim tiptoi-Stift)."""
    n = f"PC-{zlib.crc32(f'{kind}:{key}'.encode()):08X}"
    if n not in _PC:
        _PC[n] = f"{kind}:{key}"
        try:
            from app.auth import STORE
            if STORE.setting("pc:" + n) is None:
                STORE.set_setting("pc:" + n, f"{kind}:{key}")
        except Exception:  # noqa: BLE001
            pass
    return n


def aufloesen(n: str):
    """Nummer aus dem Lesestift -> (kind, key) oder None."""
    n = n.strip().upper()
    if not n.startswith("PC-"):
        return None
    ref = _PC.get(n)
    if not ref:
        try:
            from app.auth import STORE
            ref = STORE.setting("pc:" + n)
        except Exception:  # noqa: BLE001
            ref = None
    if not ref or ":" not in ref:
        return None
    k, key = ref.split(":", 1)
    return k, key


# ------------------------------------------------------------------ Zonen (TipToi offline)
def zonen_offline(timeline) -> dict:
    """Je Schritt der Begleitkarte eine gedruckte Zone mit Kerndaten, bis das Raster voll ist."""
    zonen, belegt, voll = [], 0, False
    for t in timeline or []:
        kern = f"{(t.get('time') or '')[:10]} {t.get('step_de', '')}: {t.get('summary', '')}".strip()
        if len(kern.encode()) > 90:
            kern = kern.encode()[:88].decode(errors="ignore") + "…"
        b = len(kern.encode()) + KOPF_B
        if belegt + b > KAPAZITAET_B:
            voll = True
            break
        belegt += b
        zonen.append(dict(nr=len(zonen) + 1, schritt=t.get("step_de", ""), zeit=(t.get("time") or "")[:16].replace("T", " "),
                          kerndaten=kern, bytes=b))
    return dict(zonen=zonen, bytes=belegt, kapazitaet=KAPAZITAET_B, voll=voll)


def info(kind, key, timeline=None) -> dict:
    v = aktuell()
    out = dict(variante=v, titel=VARIANTEN[v]["titel"], kurz=VARIANTEN[v]["kurz"])
    if v != "fest":
        out["nummer"] = nummer(kind, key)
        out["lesegeraet"] = "IR-Lesestift"
    else:
        out["lesegeraet"] = "Smartphone-Kamera"
    if v == "punktoffline":
        out.update(zonen_offline(timeline))
    elif v == "punktcode":
        out["zonen"] = [dict(nr=i + 1, schritt=z, kerndaten="nur Nummer + Zone – Inhalt aus der Datenbank") for i, z in enumerate(ZONEN_ONLINE)]
    return out


# ------------------------------------------------------------------ Bild des Punktrasters (SVG)
def _bits(n: str, zone: int):
    v = int(n[3:], 16)
    crc = zlib.crc32(f"{v}:{zone}".encode()) & 0xFFFF
    word = (0xA5 << 64) | (v << 32) | (zone << 24) | (crc << 8)
    return [(word >> (70 - 2 * i)) & 3 for i in range(36)]           # 36 Punkte × 2 bit = 72 bit


def raster_svg(n: str, zonen_titel, gefuellt=None, scale=4, untertitel="") -> str:
    """Punktraster wie beim tiptoi-Stift: je Zone ein Feld, darin der 6×6-Block mit Punktversatz (2 bit je Punkt)."""
    gefuellt = len(zonen_titel) if gefuellt is None else gefuellt
    nz = max(1, len(zonen_titel))
    zw, h, pad = 56, 92, 6
    w = pad * 2 + nz * zw
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h + 30}" width="{w * scale // 2}" height="{(h + 30) * scale // 2}" '
           f'font-family="system-ui,sans-serif">',
           f'<rect x="0" y="0" width="{w}" height="{h + 30}" rx="5" fill="#f6ead9"/>']
    for zi, titel in enumerate(zonen_titel):
        x0 = pad + zi * zw
        aktiv = zi < gefuellt
        fill = "#efd3a8" if aktiv else "#fbf4ea"
        dash = "" if aktiv else 'stroke-dasharray="2 2"'
        out.append(f'<rect x="{x0 + 1}" y="{pad}" width="{zw - 2}" height="{h - pad - 14}" rx="3" fill="{fill}" '
                   f'stroke="#c9a36a" stroke-width="0.6" {dash}/>')
        if aktiv:
            bits = _bits(n, zi + 1)
            cell = 7.2
            bx, by = x0 + (zw - 6 * cell) / 2, pad + 6
            for i in range(6):
                for j in range(6):
                    cx, cy = bx + (j + .5) * cell, by + (i + .5) * cell
                    dx, dy = [(0, -1.6), (1.6, 0), (0, 1.6), (-1.6, 0)][bits[i * 6 + j]]
                    out.append(f'<circle cx="{cx + dx:.1f}" cy="{cy + dy:.1f}" r="0.95" fill="#3a2418"/>')
            out.append(f'<text x="{x0 + zw / 2}" y="{pad + 6 * cell + 16}" font-size="6.5" text-anchor="middle" fill="#6b4a2a">Zone {zi + 1}</text>')
        out.append(f'<text x="{x0 + zw / 2}" y="{h - 4}" font-size="6.2" text-anchor="middle" fill="#3a3650">{html.escape(str(titel)[:14])}</text>')
    out.append(f'<text x="{pad}" y="{h + 12}" font-size="8" font-weight="700" fill="#3a3650">{html.escape(n)}</text>')
    out.append(f'<text x="{pad}" y="{h + 23}" font-size="6.2" fill="#6b6880">{html.escape(untertitel)}</text>')
    out.append("</svg>")
    return "".join(out)


def bild(card_or_none, kind, key, url, mode="url", scale=4):
    """SVG der Kennung je nach gewählter Variante. Gibt (svg, version_oder_None) zurück."""
    from app.core import qr
    v = aktuell()
    if v == "fest":
        return qr.svg(url if mode == "url" or not card_or_none else card_or_none.get("compact", url), scale)
    n = nummer(kind, key)
    if v == "punktcode":
        return raster_svg(n, ZONEN_ONLINE, untertitel="TipToi online · Nr. + Zone, Daten in der DB", scale=scale), None
    z = zonen_offline((card_or_none or {}).get("timeline") or [])
    titel = [x["schritt"] for x in z["zonen"]] or ["Werk"]
    frei = 1 if not z["voll"] else 0
    titel = titel[-7:] + (["frei"] * frei)
    gef = len(titel) - frei
    unter = f"TipToi offline · {len(z['zonen'])} Zonen · {z['bytes']} / {KAPAZITAET_B} B" + (" · voll" if z["voll"] else "")
    return raster_svg(n, titel, gefuellt=gef, untertitel=unter, scale=scale), None


def bild_url(url, scale=4):
    """Für Etiketten ohne Begleitkarte (Druck im Werk): QR bzw. Grundraster."""
    from app.core import qr
    v = aktuell()
    if v == "fest":
        return qr.svg(url, scale)[0]
    try:
        from app.main import parse_code
        kind, key = parse_code(url)
    except Exception:  # noqa: BLE001
        kind, key = "url", url
    n = nummer(kind, key)
    if v == "punktcode":
        return raster_svg(n, ZONEN_ONLINE, untertitel="TipToi online", scale=scale)
    return raster_svg(n, ["Werk", "frei"], gefuellt=1, untertitel="TipToi offline · Grundraster, Zonen kommen je Schritt dazu", scale=scale)
