"""Zerlegt gerade Wände in einzelne Ziegel (Verlegeplan).

Eingabe je Wand: lokale Box (Länge entlang x, Dicke entlang y, Höhe entlang z),
Öffnungen in lokalen Koordinaten und die Welt-Matrix der Wand.
Ausgabe: Steine und Stürze mit Abmessungen und Welt-Matrix (Ecke min. x/y/z).

Regeln (vereinfacht, Planziegel mit Dünnbettmörtel):
- Schichthöhe 250 mm (249 mm Stein + 1 mm Fuge), Raster 250 mm
- Läuferverband: jede zweite Schicht um 125 mm versetzt
- Teilstücke an Wandenden und Öffnungen sind Passziegel (Zuschnitt)
- über jeder Öffnung ein Sturz mit je 125 mm Auflager
- Restschicht oben wird als Ausgleichsschicht (geringere Höhe) ausgeführt
"""
from dataclasses import dataclass, field

import numpy as np

COURSE = 0.25
PITCH = 0.25
JOINT = 0.002
MIN_PIECE = 0.06
LINTEL_BEARING = 0.125


@dataclass
class WallSpec:
    guid: str
    name: str
    storey: str
    matrix: np.ndarray            # Welt-Matrix des lokalen Wandsystems (Meter)
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    z1: float
    openings: list = field(default_factory=list)   # (ox0, ox1, oz0, oz1)

    @property
    def thickness(self):
        return self.y1 - self.y0


def _subtract(intervals, a, b):
    out = []
    for s, e in intervals:
        if b <= s or a >= e:
            out.append((s, e))
            continue
        if a > s:
            out.append((s, a))
        if b < e:
            out.append((b, e))
    return out


def _T(x, y, z):
    m = np.eye(4)
    m[:3, 3] = [x, y, z]
    return m


def decompose(wall: WallSpec):
    """Gibt Liste von dicts: kind, course, x, dims(l,t,h), matrix(4x4 Welt), cut."""
    items = []
    H = wall.z1 - wall.z0
    n_full = int(np.floor(H / COURSE + 1e-6))
    rest = H - n_full * COURSE
    courses = [(wall.z0 + c * COURSE, COURSE) for c in range(n_full)]
    if rest > 0.05:
        courses.append((wall.z0 + n_full * COURSE, rest))

    # Stürze: in der ersten Schicht oberhalb der Öffnung
    lintels = {}
    for (ox0, ox1, oz0, oz1) in wall.openings:
        for ci, (cz, ch) in enumerate(courses):
            if cz >= oz1 - 0.01:
                a, b = max(wall.x0, ox0 - LINTEL_BEARING), min(wall.x1, ox1 + LINTEL_BEARING)
                lintels.setdefault(ci, []).append((a, b))
                break

    for ci, (cz, ch) in enumerate(courses):
        segs = [(wall.x0, wall.x1)]
        for (ox0, ox1, oz0, oz1) in wall.openings:
            if oz0 < cz + ch - 1e-3 and oz1 > cz + 1e-3:
                segs = _subtract(segs, ox0, ox1)
        for (a, b) in lintels.get(ci, []):
            segs = _subtract(segs, a, b)
            L = b - a
            items.append(dict(kind="sturz", course=ci, x=a, dims=(L, wall.thickness, ch - 0.001), cut=0,
                              matrix=wall.matrix @ _T(a, wall.y0, cz)))
        offset = (ci % 2) * PITCH / 2
        for (s, e) in segs:
            k0 = int(np.floor((s - wall.x0 - offset) / PITCH))
            k1 = int(np.ceil((e - wall.x0 - offset) / PITCH))
            for k in range(k0, k1 + 1):
                gs = wall.x0 + offset + k * PITCH
                ps, pe = max(gs, s), min(gs + PITCH, e)
                length = pe - ps - JOINT
                if length < MIN_PIECE:
                    continue
                cut = int(length < PITCH - JOINT - 1e-3)
                kind = "ausgleich" if ch < COURSE - 1e-3 else "ziegel"
                items.append(dict(kind=kind, course=ci, x=ps, dims=(length, wall.thickness, ch - 0.001), cut=cut,
                                  matrix=wall.matrix @ _T(ps, wall.y0, cz)))
    items.sort(key=lambda d: (d["course"], d["x"]))
    return items, len(courses)
