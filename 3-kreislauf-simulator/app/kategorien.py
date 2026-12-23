"""Bauteilkategorien: Zuordnung aus IFC-Klasse + Material, Kennwerte für Produktion, Betrieb, Rückbau.

Alle Kennwerte sind Annahmen für den Prototyp (Größenordnung aus ÖKOBAUDAT/Herstellerangaben, gerundet).
"""

MASONRY = ("masonry", "mauerwerk", "brick", "ziegel", "klinker", "kalksand", "porenbeton", "block")

# werk, dichte kg/m³, co2 kg CO2e/kg (A1-A3), wiederverwendungspotenzial, nach Einbau verdeckt,
# wartung (intervall a, maßnahme, lebensdauer a, alterung %/a), recycling-produkt, entfernung km, produktionstage,
# punktcode-zonen
KAT = {
    "Mauerwerk": dict(werk="Ziegelwerk", dichte=750, co2=0.20, potenzial="niedrig", verdeckt=True,
                      wartung=(20, "Bauwerksprüfung", 120, 0.25), recycling="RC-Ziegelsplitt", km=60, tage=4,
                      zonen=["Allgemein", "Mörtelfuge/Verband", "Öffnungen/Stürze"]),
    "Betonfertigteil": dict(werk="Fertigteilwerk", dichte=2450, co2=0.14, potenzial="hoch", verdeckt=False,
                            wartung=(10, "Bauwerksprüfung", 100, 0.35), recycling="RC-Gesteinskörnung", km=85, tage=6,
                            zonen=["Allgemein", "Anschluss/Fuge", "Bewehrung/Einbauteile"]),
    "Ortbeton": dict(werk="Transportbetonwerk", dichte=2400, co2=0.13, potenzial="niedrig", verdeckt=True,
                     wartung=(20, "Bauwerksprüfung", 100, 0.3), recycling="RC-Gesteinskörnung", km=15, tage=1,
                     zonen=["Allgemein", "Bewehrung", "Abdichtung"]),
    "Holzbau": dict(werk="Holzbauwerk", dichte=470, co2=0.25, potenzial="hoch", verdeckt=False,
                    wartung=(5, "Holzschutz/Feuchte prüfen", 80, 0.6), recycling="Altholz → Spanplatte", km=140, tage=5,
                    zonen=["Allgemein", "Verbindungsmittel", "Feuchtemessung"]),
    "Stahlbau": dict(werk="Stahlbaubetrieb", dichte=7850, co2=1.10, potenzial="hoch", verdeckt=False,
                     wartung=(5, "Korrosionsschutz prüfen", 80, 0.55), recycling="Stahlschrott → Elektrostahl", km=110, tage=5,
                     zonen=["Allgemein", "Schraubverbindung", "Beschichtung"]),
    "Glasbau": dict(werk="Glasveredler", dichte=2500, co2=1.20, potenzial="mittel", verdeckt=False,
                    wartung=(5, "Reinigung/Halterungen prüfen", 50, 0.8), recycling="Glasrecycling", km=180, tage=7,
                    zonen=["Allgemein", "Halterung", "Glasaufbau"]),
    "Fenster/Türen": dict(werk="Fensterbauer", dichte=900, co2=1.00, potenzial="mittel", verdeckt=False,
                          wartung=(2, "Beschläge/Dichtungen warten", 35, 1.1), recycling="Glas + PVC-Recycling", km=95, tage=10,
                          zonen=["Allgemein", "Beschlag/Wartung", "Verglasung"]),
    "Dämmung": dict(werk="Dämmstoffwerk", dichte=32, co2=3.40, potenzial="niedrig", verdeckt=True,
                    wartung=(10, "Dachinspektion", 40, 0.8), recycling="thermische Verwertung", km=220, tage=3,
                    zonen=["Allgemein", "Stoß/Fuge", "Befestigung"]),
    "Putz/Fassade": dict(werk="Putzhersteller", dichte=1300, co2=0.20, potenzial="keine", verdeckt=False,
                         wartung=(15, "Anstrich erneuern", 40, 1.0), recycling="Bauschutt (Deponie)", km=70, tage=2,
                         zonen=["Allgemein", "Untergrund", "Anstrich"]),
    "Bodenbelag": dict(werk="Parkettwerk", dichte=700, co2=0.30, potenzial="mittel", verdeckt=False,
                       wartung=(10, "Abschleifen/Versiegeln", 40, 1.2), recycling="Altholz → Spanplatte", km=160, tage=4,
                       zonen=["Allgemein", "Verlegung", "Oberfläche"]),
    "Möbel/Einbauten": dict(werk="Küchenbauer", dichte=650, co2=0.50, potenzial="mittel", verdeckt=False,
                            wartung=(5, "Sichtprüfung", 20, 2.5), recycling="Altholz → Spanplatte", km=120, tage=12,
                            zonen=["Allgemein", "Geräte", "Anschlüsse"]),
    "TGA": dict(werk="TGA-Großhandel", dichte=950, co2=2.00, potenzial="mittel", verdeckt=True,
                wartung=(1, "Wartung/Spülung", 30, 1.5), recycling="Kunststoff-/Metallrecycling", km=40, tage=3,
                zonen=["Allgemein", "Anschluss", "Prüfprotokoll"]),
    "Sonstiges": dict(werk="Lieferant", dichte=1000, co2=0.50, potenzial="mittel", verdeckt=False,
                      wartung=(10, "Sichtprüfung", 50, 0.8), recycling="Mischabfall", km=80, tage=3,
                      zonen=["Allgemein", "Anschluss", "Oberfläche"]),
}


def _has(txt, keys):
    t = (txt or "").lower()
    return any(k in t for k in keys)


def kategorie(klasse: str, material: str, name: str, ptype: str = "") -> str:
    m, n = (material or "").lower(), (name or "").lower()
    if klasse in ("IfcWindow", "IfcDoor"):
        return "Fenster/Türen"
    if klasse == "IfcFurniture" or klasse == "IfcFurnishingElement":
        return "Möbel/Einbauten"
    if klasse.startswith(("IfcPipe", "IfcDuct", "IfcFlow", "IfcCable", "IfcDistribution", "IfcSanitary", "IfcAirTerminal",
                          "IfcValve", "IfcPump", "IfcBoiler", "IfcLightFixture", "IfcOutlet")):
        return "TGA"
    if klasse == "IfcCovering":
        if _has(m + n, ("dämm", "insul", "pir", "eps", "xps", "mineralwolle")):
            return "Dämmung"
        if _has(m + n, ("parkett", "floor", "boden", "estrich")) or ptype == "FLOORING":
            return "Bodenbelag"
        return "Putz/Fassade"
    # Wände mit Mauerwerk im Schichtaufbau zuerst (z. B. "Brick / Concrete Masonry Units", "Porenbeton")
    if klasse in ("IfcWall", "IfcWallStandardCase") and _has(m, MASONRY):
        return "Mauerwerk"
    if _has(m, ("beton", "concrete")):
        if _has(m + n, ("fertigteil", "precast", "element", "halbfertig")) or klasse == "IfcStair":
            return "Betonfertigteil"
        return "Ortbeton"
    if _has(m, ("glass", "glas", "vsg", "esg")) or _has(n, ("glas",)):
        return "Glasbau"
    if _has(m, ("steel", "stahl", "s235", "s355", "metal", "alumin")):
        return "Stahlbau"
    if _has(m, ("wood", "holz", "clt", "bsp", "bsh", "timber", "brettsperr", "brettschicht")):
        return "Holzbau" if klasse != "IfcCovering" else "Bodenbelag"
    if klasse in ("IfcWall", "IfcWallStandardCase") and (_has(m, MASONRY) or not m):
        return "Mauerwerk"
    if _has(m, ("beton", "concrete", "stb", "c25", "c30")) or klasse in ("IfcSlab", "IfcStair", "IfcFooting", "IfcColumn", "IfcBeam", "IfcWall"):
        if _has(m + n, ("fertigteil", "precast", "element", "halbfertig")) or klasse == "IfcStair":
            return "Betonfertigteil"
        return "Ortbeton"
    return "Sonstiges"


# Planziegel 365 (248 × 365 × 249 mm) – Bedarf für Mauerwerk
ZIEGEL_VOL = 0.248 * 0.365 * 0.249
BRUCH = 0.03
