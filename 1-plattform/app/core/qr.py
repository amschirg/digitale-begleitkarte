"""QR-Codes für die Begleitkarte.

Modus "url"     : QR enthält nur die feste GS1-Digital-Link-URL (empfohlen, ändert sich nie).
Modus "kompakt" : QR enthält zusätzlich eine verdichtete Zusammenfassung aller bisherigen
                  Schritte. Damit sieht man, wie der Code mit jedem Schritt wächst
                  (höhere QR-Version) – und warum das in der Praxis nicht skaliert.
"""
import io
import re

import segno


def svg(data: str, scale: int = 4) -> tuple[str, int]:
    try:
        q = segno.make(data, error="m", micro=False)
    except segno.DataOverflowError:
        txt = "Datenmenge zu groß für einen QR-Code (max. ca. 2,3 kB) – deshalb enthält der QR nur die URL"
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 120"><rect width="200" height="120" fill="#fcebeb"/>'
                f'<foreignObject x="8" y="8" width="184" height="104"><div xmlns="http://www.w3.org/1999/xhtml" '
                f'style="font:12px sans-serif;color:#791f1f">{txt}</div></foreignObject></svg>'), 0
    buf = io.BytesIO()
    q.save(buf, kind="svg", scale=scale, border=2, xmldecl=False, svgns=True, dark="#1d1d1b")
    out = buf.getvalue().decode()
    m = re.search(r'width="(\d+)" height="(\d+)"', out)
    if m and "viewBox" not in out:      # skalierbar machen
        out = out.replace(m.group(0), f'{m.group(0)} viewBox="0 0 {m.group(1)} {m.group(2)}"', 1)
    return out, q.version


def png_bytes(data: str, scale: int = 8) -> bytes:
    q = segno.make(data, error="m")
    buf = io.BytesIO()
    q.save(buf, kind="png", scale=scale, border=3)
    return buf.getvalue()
