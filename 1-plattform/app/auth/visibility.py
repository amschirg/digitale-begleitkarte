"""Wer sieht was: Filter für Ereignisse und Kopfdaten der Begleitkarte nach Rolle und Firma."""
import copy

from app.auth import User

LOGISTIK_STEPS = {"packing", "shipping", "transporting", "arriving", "receiving", "storing", "picking", "decommissioning",
                  "unloading", "loading"}


def event_scope(phase: str, step: str, body: dict | None = None) -> str:
    body = body or {}
    typ = body.get("bk:typ")
    if step == "creating_class_instance":
        return "produkt_basis"
    if phase == "fertigung":
        if typ == "produktion" or step == "commissioning":
            return "fertigung"
        if step == "inspecting":
            return "qs"
        return "logistik"
    if phase == "planung":
        return "bau_asbuilt"
    if phase == "bau":
        if step in LOGISTIK_STEPS:
            return "logistik"
        if typ in ("arbeitspaket", "uebergabepaket", "roboter"):
            return "bau"
        if typ == "mangel":
            return "bau_asbuilt"
            return "bau"
        return "bau_asbuilt"
    if phase == "betrieb":
        if step in ("disassembling", "destroying") or typ == "rueckbauplan" or (step == "commissioning"):
            return "rueckbau"
        return "betrieb"
    return "admin"


def visible_event(user: User, phase, step, body=None) -> bool:
    return user.sees(event_scope(phase, step, body))


def strip_event(user: User, body: dict) -> dict:
    """Interna entfernen, die die Rolle nicht sehen soll."""
    b = copy.deepcopy(body)
    if "bk:gemessen" in b:                      # Werks-QS-Ereignis
        if not user.sees("qs"):
            b.pop("sensorElementList", None)
            b.pop("bk:gemessen", None)
    elif not user.sees("bau"):                  # Roboter-Sensorwerte
        b.pop("sensorElementList", None)
    if not user.sees("bau"):
        b.pop("bk:paket", None)
    if not user.sees("fertigung"):
        for k in ("bk:brenntemperatur_C", "bk:anlage"):
            b.pop(k, None)
    if not user.sees("logistik"):
        for k in ("bk:lieferschein", "bk:paletteSSCC", "bk:lagerplatz", "bk:qr_inhalt"):
            b.pop(k, None)
    return b


# Kopfdaten der Karte -> benötigter Scope
HEAD_SCOPE = {
    "Status": "produkt_basis", "Produkt": "produkt_basis", "GTIN": "produkt_basis", "Masse": "produkt_basis",
    "GWP (A1–A3)": "produkt_basis", "IFC-GlobalId": "bau_asbuilt", "Charge": "produkt", "QS-Status": "produkt",
    "Palette (SSCC)": "logistik", "SSCC": "logistik", "Menge": "logistik", "Ort": "logistik", "Lieferschein": "logistik",
    "Spedition": "logistik", "Verlegt von": "bau_asbuilt", "Verlegt am": "bau_asbuilt", "Abweichung": "bau_asbuilt",
    "Zuschnitt": "bau_asbuilt", "Abschnitt": "bau_asbuilt", "Ist-Pose": "bau_asbuilt", "Verwertung": "rueckbau",
    "Produziert": "produkt", "Werk / Anlage": "fertigung", "Prüfwerte": "qs",
    "Geschoss": "produkt_basis", "Elemente": "produkt_basis", "Wände": "produkt_basis", "Produkte": "produkt_basis",
    "GWP Mauerwerk (A1–A3)": "produkt_basis", "Zuschnitte": "bau_asbuilt", "Abschnitte": "bau_asbuilt", "Chargen": "produkt",
    "Offene Issues": "bau_asbuilt", "Roboter": "bau_asbuilt", "Fortschritt": "bau_asbuilt", "Leistungserklärung": "produkt_basis",
}


def filter_head(user: User, head: dict) -> dict:
    # Deklarierte Leistungsmerkmale (Produktpass) sind öffentlich; unbekannte Felder brauchen „produkt“
    return {k: v for k, v in head.items() if user.sees(HEAD_SCOPE.get(k, "produkt_basis" if k[0].isupper() else "produkt"))}
