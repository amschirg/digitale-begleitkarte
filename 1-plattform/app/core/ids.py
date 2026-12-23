"""Identifikatoren nach GS1 (Platzhalter-Firmenpräfix) und GS1-Digital-Link-URIs.

Der QR-Code einer Palette / Charge enthält nur diese feste URL. Alle Daten
liegen dahinter in der Begleitkarte (EPCIS-Repository) und wachsen mit jedem Schritt.
"""
import os

from app.config import settings

COMPANY_PREFIX = "4012345"   # Beispiel-Präfix, kein echtes GS1-Präfix
_BASIS = {"v": None}


def basis() -> str:
    """Feste Adresse, die in jedem QR-Code steht. Einmal festgelegt (Verwaltung → Einstellungen oder QR_BASE_URL)
    ändert sie sich nie mehr – auch wenn der Server später unter einer anderen Adresse läuft. Der QR-Code enthält
    nur diese Adresse + die dauerhafte ID; alle Daten werden beim Scannen live aus der Begleitkarte geladen."""
    if _BASIS["v"] is None:
        try:
            from app.auth import STORE
            v = STORE.setting("qr_basis")
        except Exception:  # noqa: BLE001
            v = None
        _BASIS["v"] = (v or os.environ.get("QR_BASE_URL") or settings.base_url).rstrip("/")
    return _BASIS["v"]


def basis_info() -> dict:
    from app.auth import STORE
    fest = STORE.setting("qr_basis")
    return {"basis": basis(), "festgelegt": bool(fest) or bool(os.environ.get("QR_BASE_URL")),
            "quelle": "Einstellung" if fest else ("QR_BASE_URL" if os.environ.get("QR_BASE_URL") else "BASE_URL (noch nicht festgelegt)"),
            "server": settings.base_url}


def basis_festlegen(v: str):
    from app.auth import STORE
    STORE.set_setting("qr_basis", v.rstrip("/") if v else None)
    _BASIS["v"] = None


def check_digit(body: str) -> str:
    total = 0
    for i, d in enumerate(reversed(body)):
        total += int(d) * (3 if i % 2 == 0 else 1)
    return str((10 - total % 10) % 10)


def gtin(item_ref: int) -> str:
    body = "0" + COMPANY_PREFIX + f"{item_ref:05d}"       # 13 Stellen
    return body + check_digit(body)                       # GTIN-14


def sscc(serial: int, ext: int = 3) -> str:
    body = f"{ext}{COMPANY_PREFIX}{serial:09d}"           # 17 Stellen
    return body + check_digit(body)                       # SSCC-18


def dl_lot(g: str, lot: str) -> str:
    return f"{basis()}/01/{g}/10/{lot}"


def dl_sscc(s: str) -> str:
    return f"{basis()}/00/{s}"


def dl_element(guid: str) -> str:
    return f"{basis()}/bauteil/{guid}"


def dl_gtin(g: str) -> str:
    return f"{basis()}/01/{g}"


def dl_wall(guid: str) -> str:
    return f"{basis()}/wand/{guid}"


def dl_building() -> str:
    return f"{basis()}/gebaeude"


def dl_section(n: int) -> str:
    return f"{basis()}/abschnitt/{n}"
