"""Modellprüfung: Auffälligkeiten im IFC-Modell erkennen, bevor die Simulation startet.

Die Prüfung ändert nichts am Modell, außer dass Außenanlagen (Straße, Parkplätze, Gelände) auf Wunsch ausgeschlossen werden.
Ergebnis ist ein Bericht mit Warnungen in drei Stufen:
  hoch   – verfälscht die Ergebnisse deutlich (z. B. viele Bauteile ohne passende Kategorie)
  mittel – sollte geprüft werden (z. B. Platzhalter-Material, Einzelbauteile über 24 t)
  info   – Hinweis ohne direkte Folge
"""
import collections
import re

from app.kategorien import KAT

AUSSEN_NAME = ("street", "straße", "strasse", "parking", "parkplatz", "stellplatz", "topograph", "gelände", "gelaende",
               "toposolid", "landscape", "außenanlage", "aussenanlage", "zufahrt", "gehweg", "sidewalk")
AUSSEN_MATERIAL = ("asphalt", "parking stripe", "pflaster", "rasen", "grass")
# ganze Wörter, damit z. B. "Treppengeländer" nicht als Gelände zählt
_AUSSEN_RE = re.compile(r"(?<![a-zäöüß])(" + "|".join(re.escape(k) for k in AUSSEN_NAME) + r")")
LKW_MAX_KG = 24000
UNBEKANNT = ("", "unbekannt", None)


def _txt(x):
    return (x or "").lower()


def ist_aussenanlage(b, site_guids=frozenset()):
    """Bauteil gehört zur Außenanlage: direkt im IfcSite, Name oder Material deuten darauf hin."""
    if b.get("guid") in site_guids:
        return True
    n, m = _txt(b.get("name")), _txt(b.get("material"))
    return bool(_AUSSEN_RE.search(n)) or any(k in m for k in AUSSEN_MATERIAL)


def site_guids(f):
    """GlobalIds aller Elemente, die direkt dem Grundstück (IfcSite) zugeordnet sind, nicht einem Geschoss."""
    out = set()
    try:
        for rel in f.by_type("IfcRelContainedInSpatialStructure"):
            if rel.RelatingStructure.is_a("IfcSite"):
                out.update(e.GlobalId for e in rel.RelatedElements)
    except Exception:  # noqa: BLE001
        pass
    return frozenset(out)


def _bsp(liste, n=5):
    return [b.get("name") or b.get("guid") for b in liste[:n]]


def pruefen(f, bauteile, ausgeschlossen=None):
    """Bericht über das geladene Modell. f = ifcopenshell-Datei (darf None sein), bauteile = übernommene Bauteile."""
    ausgeschlossen = ausgeschlossen or []
    w = []
    n = len(bauteile) or 1

    def warn(stufe, code, titel, liste, hinweis, **extra):
        if liste:
            w.append(dict(stufe=stufe, code=code, titel=titel, anzahl=len(liste), beispiele=_bsp(liste), hinweis=hinweis, **extra))

    # 1 doppelte GlobalIds
    g = collections.Counter(b.get("guid") for b in bauteile)
    warn("hoch", "guid", "Doppelte GlobalIds", [b for b in bauteile if g[b.get("guid")] > 1],
         "Bauteile mit gleicher GlobalId lassen sich nicht eindeutig einer Begleitkarte zuordnen.")
    # 2 ohne Geschoss
    warn("mittel", "geschoss", "Bauteile ohne Geschoss", [b for b in bauteile if not b.get("geschoss") or b.get("geschoss") == "–"],
         "Ohne Geschoss ist die Einbaureihenfolge im Terminplan ungenau.")
    # 3 Kategorien
    sonst = [b for b in bauteile if b.get("kategorie") == "Sonstiges"]
    if sonst:
        gruppen = collections.Counter((b.get("ifc_klasse"), b.get("material") or "unbekannt") for b in sonst)
        stufe = "hoch" if len(sonst) / n > 0.2 else "mittel"
        warn(stufe, "sonstiges", f"Keine passende Kategorie ({round(100 * len(sonst) / n)} % der Bauteile in „Sonstiges“)", sonst,
             "Diese Bauteile erhalten pauschale Kennwerte (Werk, Dichte, Wiederverwendung). Unten kann man sie einer Kategorie zuordnen.",
             gruppen=[dict(klasse=k, material=m, anzahl=a) for (k, m), a in gruppen.most_common()])
    # 4 Material fehlt / Platzhalter
    warn("mittel", "material", "Bauteile ohne Material", [b for b in bauteile if b.get("material") in UNBEKANNT],
         "Ohne Material wird die Kategorie nur aus der IFC-Klasse abgeleitet.")
    warn("mittel", "default", "Platzhalter-Material (z. B. „Default Wall“)", [b for b in bauteile if "default" in _txt(b.get("material"))],
         "Platzhalter aus dem Autorenprogramm – Material im Modell nachtragen.")
    # 5 mehrschichtige Wände mit Mauerwerk und Beton
    mehr = [b for b in bauteile if b.get("kategorie") == "Mauerwerk" and "/" in (b.get("material") or "")
            and any(k in _txt(b.get("material")) for k in ("concrete", "beton", "gypsum", "gips"))]
    warn("info", "schichten", "Mehrschichtige Wände als Mauerwerk eingestuft", mehr,
         "Schichtaufbau mit Mauerwerk und weiteren Schichten (Beton, Gips) – angenommen wird die tragende Mauerwerksschicht.")
    # 6 Proxy-Elemente
    warn("mittel", "proxy", "IfcBuildingElementProxy", [b for b in bauteile if b.get("ifc_klasse") == "IfcBuildingElementProxy"],
         "Klasse im Modell nicht festgelegt – Kategorie nur über das Material.")
    # 7 Einzelbauteile über 24 t
    warn("mittel", "lkw", "Einzelbauteile über 24 t", sorted([b for b in bauteile if (b.get("masse_kg") or 0) > LKW_MAX_KG],
                                                            key=lambda b: -b["masse_kg"]),
         "Werden je als eigene Fuhre geliefert. Große Ortbetondecken bestimmen die Masse und damit die Wiederverwendungsquote.")
    # 8 Außenanlagen
    if ausgeschlossen:
        w.append(dict(stufe="info", code="aussen", titel="Außenanlagen ausgeschlossen", anzahl=len(ausgeschlossen),
                      beispiele=_bsp(ausgeschlossen), hinweis="Straße, Parkplätze, Gelände gehören nicht zum Gebäude und werden nicht simuliert."))
    aussen_drin = [b for b in bauteile if ist_aussenanlage(b)]
    warn("hoch", "aussen_drin", "Außenanlagen im Modell", aussen_drin,
         "Straße, Parkplätze oder Gelände verfälschen Masse und Wiederverwendung. Option „Außenanlagen ausschließen“ einschalten.")
    # 9 kein Mauerwerk
    if bauteile and not any(b.get("kategorie") == "Mauerwerk" for b in bauteile):
        w.append(dict(stufe="info", code="mauerwerk", titel="Kein Mauerwerk erkannt", anzahl=0, beispiele=[],
                      hinweis="Für Aussagen zum Ziegel enthält das Modell keine Mauerwerksbauteile."))

    rang = {"hoch": 0, "mittel": 1, "info": 2}
    w.sort(key=lambda x: rang[x["stufe"]])
    kat = collections.Counter(b.get("kategorie") for b in bauteile)
    return dict(
        bauteile=len(bauteile), ausgeschlossen=len(ausgeschlossen),
        hoch=sum(1 for x in w if x["stufe"] == "hoch"), mittel=sum(1 for x in w if x["stufe"] == "mittel"),
        info=sum(1 for x in w if x["stufe"] == "info"), warnungen=w,
        kategorien=[dict(kategorie=k, anzahl=a) for k, a in kat.most_common()],
        kategorien_alle=list(KAT.keys()),
        schema=getattr(f, "schema", None) if f is not None else None,
    )
