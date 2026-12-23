"""Die drei Kennzeichnungs-Varianten.

fest       GS1 Digital Link, nie verändert:      {BASE}/01/{GTIN}/21/{Seriennr}
dynamisch  neues Etikett je Übergabe:            {BASE}/d/{ID}/{Version}#<Daten zlib+base64url>
punktcode  unsichtbares Punktraster (tiptoi/Anoto-Prinzip): 6×6-Kachel, je Punkt 2 bit über Versatzrichtung,
           Kachel wiederholt sich über die ganze Oberfläche; Inhalt = Sync, Bauteil-ID (32 bit), Zone (8 bit), CRC-16.
"""
import base64
import hashlib
import io
import json
import math
import random
import zlib

import segno

from app import config

# ---------------------------------------------------------------- GS1 (Prototyp-Nummernkreis)
FIRMA = "4012345"   # fiktives GS1-Basisnummer-Präfix


def _gtin_pruef(s13):
    tot = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(s13)))
    return str((10 - tot % 10) % 10)


def gtin(kategorie):
    from app.kategorien import KAT
    ref = list(KAT).index(kategorie) + 1 if kategorie in KAT else 99
    s13 = f"0{FIRMA}{ref:05d}"
    return s13 + _gtin_pruef(s13)


def url_fest(b):
    return f"{config.BASE_URL}/01/{gtin(b['kategorie'])}/21/{b['nr']:06d}"


# ---------------------------------------------------------------- dynamischer QR-Code
KERN = ("id", "name", "kategorie", "material", "masse_kg")


def payload_dynamisch(b, version, schritt, vorgaenger_hash):
    """Was auf dem Etikett selbst steht (offline lesbar). Bewusst klein – ein QR-Code fasst max. ~2,9 kB."""
    d = {k: b.get(k) for k in KERN}
    d.update(v=version, s=schritt, vh=vorgaenger_hash)
    daten = b.get("daten") or {}
    if "produktion" in daten:
        p = daten["produktion"]
        d.update(werk=p.get("werk"), charge=p.get("charge"), pd=p.get("datum"), co2=p.get("co2_kg"), pk=p.get("prozess_kurz"))
    if "einbau" in daten:
        d.update(eb=daten["einbau"].get("datum"), gew=daten["einbau"].get("gewerk"))
    if "betrieb" in daten:
        d.update(zst=b.get("zustand"), lw=daten["betrieb"].get("letzte_wartung"))
    if "rueckbau" in daten:
        d.update(vw=daten["rueckbau"].get("verwertung"))
    return d


def kodieren(d):
    raw = zlib.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode(), 9)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def dekodieren(s):
    s += "=" * (-len(s) % 4)
    return json.loads(zlib.decompress(base64.urlsafe_b64decode(s)).decode())


def url_dynamisch(b, version, d):
    return f"{config.BASE_URL}/d/{b['id']}/{version}#{kodieren(d)}"


def kurzhash(text):
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def qr_svg(text, scale=4):
    q = segno.make(text, error="m")
    buf = io.BytesIO()
    q.save(buf, kind="svg", scale=scale, border=2, xmldecl=False, svgns=True, dark="#1f1f1d", omitsize=True)
    return buf.getvalue().decode(), q.version, len(text.encode())


# ---------------------------------------------------------------- Punktcode
N = 6                    # Kachel N × N Zellen
SYNC, RES = 0xB5, 0x5A   # feste Muster zur Lage-/Fehlererkennung
OFF = 0.25               # Versatz des Punkts vom Rasterknoten (in Zellbreiten)
DIRS = [(0, OFF), (OFF, 0), (0, -OFF), (-OFF, 0)]   # 00 oben, 01 rechts, 10 unten, 11 links


def crc16(data: bytes):
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def pc_bits(bauteil_nr: int, zone: int):
    body = bauteil_nr.to_bytes(4, "big") + bytes([zone & 0xFF])
    val = (SYNC << 64) | (int.from_bytes(body, "big") << 24) | (crc16(body) << 8) | RES
    return [(val >> (70 - 2 * k)) & 3 for k in range(N * N)]   # 36 Zellen à 2 bit, MSB zuerst


def pc_code(bauteil_nr: int):
    return f"PC-{bauteil_nr:08X}"


def pc_punkte(bauteil_nr, zonen=3, breite=24, hoehe=12):
    """Punkte (x, y, zone) für eine Bauteiloberfläche: Fläche in `zonen` Streifen geteilt, je Streifen eigene Zone."""
    pts = []
    for y in range(hoehe):
        for x in range(breite):
            z = min(zonen - 1, x * zonen // breite) + 1
            bits = pc_bits(bauteil_nr, z)
            dx, dy = DIRS[bits[(y % N) * N + (x % N)]]
            pts.append((x + 0.5 + dx, y + 0.5 + dy, z))
    return pts


def pc_svg(bauteil_nr, zonen_namen, breite=24, hoehe=12, zelle=14, sichtbar=True):
    pts = pc_punkte(bauteil_nr, len(zonen_namen), breite, hoehe)
    w, h = breite * zelle, hoehe * zelle
    farbe = "#3d3d3a" if sichtbar else "#d8d4cb"
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h + 18}" class="pc" data-zelle="{zelle}">',
           f'<rect width="{w}" height="{h}" fill="#f3efe6"/>']
    zn = len(zonen_namen)
    for i, name in enumerate(zonen_namen):
        x0 = i * breite // zn * zelle
        x1 = (i + 1) * breite // zn * zelle
        out.append(f'<rect x="{x0}" y="0" width="{x1 - x0}" height="{h}" fill="none" stroke="#c9c2b3" stroke-dasharray="3 3"/>')
        out.append(f'<text x="{(x0 + x1) / 2}" y="{h + 12}" font-size="8" text-anchor="middle" fill="#6b675e">Zone {i + 1}: {name[:22]}</text>')
    for x, y, _ in pts:
        out.append(f'<circle cx="{x * zelle:.1f}" cy="{y * zelle:.1f}" r="{zelle * 0.09:.1f}" fill="{farbe}"/>')
    out.append("</svg>")
    return "".join(out)


def pc_lesestift(bauteil_nr, zonen, px, py, breite=24, hoehe=12, fenster=10, rauschen=0.05, verlust=0.05,
                 drehung=None, rng=None):
    """Simuliert die Kamera des Lesestifts: Ausschnitt fenster×fenster Zellen um (px, py), zufällig gedreht,
    mit Lagerauschen und fehlenden Punkten (Schmutz). Liefert die rohen Punktkoordinaten im Kamerabild."""
    rng = rng or random.Random()
    pts = pc_punkte(bauteil_nr, zonen, breite, hoehe)
    x0, y0 = px - fenster / 2, py - fenster / 2
    sub = [(x - x0, y - y0) for x, y, _ in pts if x0 <= x < x0 + fenster and y0 <= y < y0 + fenster]
    rot = rng.randrange(4) if drehung is None else drehung
    out = []
    for x, y in sub:
        if rng.random() < verlust:
            continue
        for _ in range(rot):
            x, y = -y, x
        out.append((x + rng.gauss(0, rauschen), y + rng.gauss(0, rauschen)))
    return out, rot


def _raster(points):
    """Rasterphase schätzen (Punkte liegen um ±OFF neben den Knoten) und je Zelle die 2 bit bestimmen."""
    best = None
    for ix in range(20):
        for iy in range(20):
            phx, phy = ix / 20, iy / 20
            err = 0.0
            for x, y in points:
                dx = x - phx - round(x - phx)
                dy = y - phy - round(y - phy)
                err += min(math.hypot(dx - ox, dy - oy) for ox, oy in DIRS)
            if best is None or err < best[0]:
                best = (err, phx, phy)
    _, phx, phy = best
    zellen = {}
    for x, y in points:
        cx, cy = round(x - phx), round(y - phy)
        dx, dy = x - phx - cx, y - phy - cy
        k = min(range(4), key=lambda i: math.hypot(dx - DIRS[i][0], dy - DIRS[i][1]))
        zellen[(cx, cy)] = k
    return zellen


def _check(bits):
    val = 0
    for b in bits:
        val = (val << 2) | b
    if (val >> 64) != SYNC or (val & 0xFF) != RES:
        return None
    body = ((val >> 24) & ((1 << 40) - 1)).to_bytes(5, "big")
    if crc16(body) != (val >> 8) & 0xFFFF:
        return None
    return int.from_bytes(body[:4], "big"), body[4]


def pc_dekodieren(points):
    """Echter Decoder: probiert 4 Drehungen, Teilfenster (Zonen-Grenzen!) und alle 36 zyklischen Verschiebungen.
    Da sich die Kachel wiederholt, werden mehrfach gesehene Zellen per Mehrheitsentscheid zusammengeführt –
    fehlende Punkte (Schmutz) werden so ausgeglichen; bis zu 2 ganz fehlende Zellen werden durchprobiert."""
    import itertools
    from collections import Counter
    versuche = 0
    for rot in range(4):
        p = points
        for _ in range((4 - rot) % 4):
            p = [(-y, x) for x, y in p]
        zellen = _raster(p)
        if len(zellen) < N * N * 0.7:
            continue
        xs = sorted({c[0] for c in zellen}); ys = sorted({c[1] for c in zellen})
        fenster_x = [(x, x + N) for x in xs if x + N - 1 <= xs[-1]] or [(xs[0], xs[-1] + 1)]
        fenster_y = [(ys[0], ys[-1] + 1)] + [(y, y + N) for y in ys if y + N - 1 <= ys[-1]]
        for (ax, bx), (ay, by) in itertools.product(fenster_x, fenster_y):
            sub = {c: v for c, v in zellen.items() if ax <= c[0] < bx and ay <= c[1] < by}
            for sy in range(N):
                for sx in range(N):
                    stimmen = {}
                    for (cx, cy), v in sub.items():
                        stimmen.setdefault(((cy - ay + sy) % N) * N + (cx - ax + sx) % N, Counter())[v] += 1
                    fehlend = [k for k in range(N * N) if k not in stimmen]
                    if len(fehlend) > 2:
                        continue
                    basis = [stimmen[k].most_common(1)[0][0] if k in stimmen else 0 for k in range(N * N)]
                    for fill in itertools.product(range(4), repeat=len(fehlend)):
                        versuche += 1
                        bits = list(basis)
                        for k, v in zip(fehlend, fill):
                            bits[k] = v
                        r = _check(bits)
                        if r:
                            return dict(ok=True, nr=r[0], zone=r[1], drehung=rot, versuche=versuche, punkte=len(points))
    return dict(ok=False, versuche=versuche, punkte=len(points))
