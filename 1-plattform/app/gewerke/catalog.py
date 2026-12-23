"""Gewerke-Katalog: welche Bauteile aus dem IFC zu welchem Gewerk gehören, welche Produkte daraus entstehen,
welche Werks-QS-Werte gemessen werden und wer fertigt, liefert und montiert.

Alle Firmen, Kennwerte und Toleranzen sind fiktive Beispielwerte für den Prototyp.
"""
import hashlib
import re

from app.core import ids

# Reihenfolge = Bauablauf. "nach": Gewerke, die vorher geprüft sein müssen ("mauerwerk" = Schritt 4 Bau abgeschlossen).
GEWERKE = [
    dict(key="beton", name="Rohbau Beton & Bewehrung", kurz="Beton/Bewehrung", ico="▤",
         beschreibung="Bodenplatte in Ortbeton mit Bewehrung – Transportbeton aus dem Mischwerk, Bewehrungsmatten aus dem Biegebetrieb.",
         werk="Betonwerk Lech GmbH", anlage="Mischanlage 2 + Biegebetrieb", spedition="Betonwerk Lech GmbH",
         montage_firma="Bau Mustermann GmbH", montage="Betonierkolonne (Pumpe)", praefix="BT", nach=[], dauer_h=6.0,
         qs=[("Ausbreitmass_mm", 450, 15, 420, 480), ("Frischbetontemperatur_C", 15, 3, 5, 30), ("wz_Wert", 0.52, 0.015, None, 0.55),
             ("Wuerfeldruckfestigkeit_28d_N_mm2", 36, 2.5, 30, None)], toleranz_mm=10, gwp_kg=0.13, dichte=2400),
    dict(key="fertigteile", name="Betonfertigteile", kurz="Fertigteile", ico="▥",
         beschreibung="Elementdecken und Fertigteiltreppen aus dem Fertigteilwerk, Kranmontage mit Aufbeton.",
         werk="Fertigteilwerk Schwaben", anlage="Umlaufanlage 1 / Schalungsroboter", spedition="Spedition Nord",
         montage_firma="Fertigteilwerk Schwaben", montage="Montagetrupp + Mobilkran", praefix="FT", nach=["mauerwerk"], dauer_h=1.5,
         qs=[("Druckfestigkeit_N_mm2", 44, 2.8, 37, None), ("Betondeckung_mm", 31, 1.8, 25, None), ("Massabweichung_mm", 1.5, 1.6, -5, 5)],
         toleranz_mm=8, gwp_kg=0.16, dichte=2450),
    dict(key="stahlbau", name="Stahl- & Metallbau", kurz="Stahl-/Metallbau", ico="╪",
         beschreibung="Stahlträger, Stützen, Bleche, Geländer und Brüstungen – Werkstatt: Zuschnitt, Schweißen, Verzinken; Baustelle: Kranmontage, Schraubverbindungen.",
         werk="Stahlbau Augsburg GmbH", anlage="Säge-Bohr-Anlage + Schweißroboter, Verzinkerei", spedition="Spedition Nord",
         montage_firma="Stahlbau Augsburg GmbH", montage="Stahlbaumonteure + Mobilkran", praefix="ST", nach=["beton"], dauer_h=1.0,
         qs=[("Streckgrenze_N_mm2", 382, 12, 355, None), ("Zinkschichtdicke_um", 92, 9, 70, None), ("Massabweichung_mm", 0.5, 0.8, -3, 3)],
         toleranz_mm=5, gwp_kg=1.13, dichte=7850),
    dict(key="holzbau", name="Zimmerer- & Holzbau", kurz="Holzbau", ico="▦",
         beschreibung="Alle Holzbauteile aus dem IFC: BSP-Dach-, Decken- und Wandelemente, BSH-Träger und -Stützen – Abbund (CNC) beim Zimmerer, Holz aus dem Holzwerk, trockene Montage.",
         werk="Holzbau Allgäu GmbH", anlage="CNC-Abbundanlage", spedition="Spedition Huber",
         montage_firma="Holzbau Allgäu GmbH", montage="Zimmerei-Trupp + Kran", praefix="HB", nach=["fertigteile"], dauer_h=2.0,
         qs=[("Holzfeuchte_Prozent", 11.6, 0.9, 10, 14), ("Delaminierung_Prozent", 1.4, 1.1, None, 4), ("Massabweichung_mm", 0.6, 0.6, -2, 2)],
         toleranz_mm=5, gwp_kg=-1.2, dichte=470),
    dict(key="fenster", name="Fenster, Türen & Verglasung", kurz="Fenster/Verglasung", ico="▢",
         beschreibung="Fenster, Türen, Pfosten-Riegel-Fassaden und Verglasungen – Montage im Fensterwerk aus Profilen und Isolierglas, Einbau nach RAL-Leitfaden.",
         werk="Fensterbau Lechfeld GmbH", anlage="Fensterlinie 1 (Profilbearbeitung, Schweißen, Verglasen)", spedition="Fensterbau Lechfeld GmbH",
         montage_firma="Fensterbau Lechfeld GmbH", montage="Montageteam Fensterbau", praefix="FE", nach=["mauerwerk", "stahlbau"], dauer_h=1.2,
         qs=[("Uw_W_m2K", 0.88, 0.035, None, 0.95), ("Schlagregendichtheit_Pa", 660, 50, 600, None), ("Schallschutz_Rw_dB", 40, 1.4, 38, None)],
         toleranz_mm=3, gwp_kg=2.4, dichte=None),
    dict(key="fassade", name="Dämmung, Fassade & Putz", kurz="Fassade/Putz", ico="▧",
         beschreibung="Leichtputz-System außen auf dem monolithischen Ziegelmauerwerk und Aufdachdämmung auf dem Holzdach.",
         werk="Putz & Dämmung Meier GmbH", anlage="Trockenmörtelwerk / Dämmstoffwerk", spedition="Spedition Huber",
         montage_firma="Putz & Dämmung Meier GmbH", montage="Putzkolonne Meier", praefix="FA", nach=["fenster", "holzbau"], dauer_h=1.5,
         qs=[("Haftzugfestigkeit_N_mm2", 0.15, 0.03, 0.08, None), ("Schichtdicke_mm", 20, 1.4, 17, 25)],
         toleranz_mm=5, gwp_kg=0.25, dichte=1300),
    dict(key="trockenbau", name="Trockenbau & Innenwände", kurz="Trockenbau", ico="▯",
         beschreibung="Nichttragende Innenwände (Metallständer + Gipsplatten), Vorsatzschalen und Unterdecken – alle Wände aus dem IFC, die kein Mauerwerk sind.",
         werk="Baustoffhandel Lech GmbH", anlage="Zuschnitt-Center Gipsplatten + Profile", spedition="Spedition Huber",
         montage_firma="Trockenbau Lechtal GmbH", montage="Trockenbau-Kolonne", praefix="TB", nach=["mauerwerk", "fenster"], dauer_h=1.0,
         qs=[("Plattenfeuchte_Prozent", 0.6, 0.15, None, 1.0), ("Biegezugfestigkeit_N", 640, 25, 550, None), ("Massabweichung_mm", 0.4, 0.5, -2, 2)],
         toleranz_mm=4, gwp_kg=0.35, dichte=850),
    dict(key="tga", name="Technische Gebäudeausrüstung", kurz="TGA", ico="◫",
         beschreibung="Trinkwasser, Abwasser und Lüftung – vorgefertigte Leitungsabschnitte mit Druckprüfung.",
         werk="Haustechnik Wertach GmbH", anlage="Vorfertigung Rohrleitungsbau", spedition="Haustechnik Wertach GmbH",
         montage_firma="Haustechnik Wertach GmbH", montage="Installateur-Team", praefix="TG", nach=["fertigteile"], dauer_h=2.0,
         qs=[("Pruefdruck_bar", 11.3, 0.25, 11.0, None), ("Druckabfall_bar", 0.05, 0.04, None, 0.2)],
         toleranz_mm=10, gwp_kg=3.0, dichte=None),
]
GEWERKE.append(
    dict(key="ausbau", name="Bodenbeläge & Innenausbau", kurz="Innenausbau", ico="◌",
         beschreibung="Alles, was keinem anderen Gewerk zugeordnet ist: Bodenbeläge, Einbauten, Möbel, Sonnenschutz, Kamine, Proxy-Bauteile …",
         werk="Innenausbau Lech GmbH", anlage="Schreinerei / Zuschnitt", spedition="Spedition Huber",
         montage_firma="Innenausbau Lech GmbH", montage="Ausbau-Team", praefix="AU", nach=["trockenbau"], dauer_h=0.8,
         qs=[("Massabweichung_mm", 0.4, 0.6, -2, 2), ("Oberflaeche_Sichtpruefung_Note", 1.3, 0.4, None, 2.5)],
         toleranz_mm=4, gwp_kg=0.8, dichte=700))
BY_KEY = {g["key"]: g for g in GEWERKE}
FIRMEN = {"Betonwerk Lech GmbH": "hersteller", "Fertigteilwerk Schwaben": "hersteller", "Holzbau Allgäu GmbH": "nachunternehmer",
          "Fensterbau Lechfeld GmbH": "nachunternehmer", "Putz & Dämmung Meier GmbH": "nachunternehmer",
          "Haustechnik Wertach GmbH": "nachunternehmer", "Trockenbau Lechtal GmbH": "nachunternehmer",
          "Baustoffhandel Lech GmbH": "hersteller", "Stahlbau Augsburg GmbH": "nachunternehmer",
"Innenausbau Lech GmbH": "nachunternehmer", "Ingenieurbüro Objektüberwachung Lech": "objektueberwachung"}

WOOD = ("holz", "wood", "timber", "clt", "brettsperr", "bsp", "brettschicht")
TGA_CLASSES = ("IfcPipeSegment", "IfcDuctSegment", "IfcFlowSegment", "IfcCableCarrierSegment", "IfcCableSegment",
               "IfcFlowTerminal", "IfcSanitaryTerminal", "IfcAirTerminal", "IfcPipeFitting", "IfcDuctFitting", "IfcFlowFitting")


def _txt(el, mat_name):
    return " ".join(str(x or "") for x in (el.Name, getattr(el, "ObjectType", None), getattr(el, "PredefinedType", None), mat_name)).lower()


STEEL = ("steel", "stahl", "s235", "s275", "s355", "metal", "metall", "iron", "eisen", "aluminium", "aluminum", "alu ", "zink", "zinc")
GLASS = ("glass", "glas", "glazing", "verglasung", "isolierglas")
CONCRETE = ("beton", "concrete", "stahlbeton", "stb", "c20", "c25", "c30", "c35", "precast", "fertigteil")
GYPSUM = ("gips", "gypsum", "plasterboard", "drywall", "gkb", "gkf", "stud")
INSUL = ("insul", "dämm", "daemm", "mineral wool", "mineralwolle", "rockwool", "glaswolle", "glass wool")


def werkstoff(t: str) -> str | None:
    """Hauptwerkstoff aus Name/Typ/Material (englische Revit- und deutsche ArchiCAD-Bezeichnungen)."""
    if any(k in t for k in GLASS) and not any(k in t for k in ("glass fibre", "glasfaser", "glaswolle", "glass wool")):
        return "glas"
    if any(k in t for k in WOOD):
        return "holz"
    if any(k in t for k in CONCRETE):          # vor Stahl: „Stahlbeton“
        return "beton"
    if any(k in t for k in STEEL) and not any(k in t for k in ("metal stud", "stud layer")):
        return "stahl"

    if any(k in t for k in GYPSUM):
        return "gips"
    if any(k in t for k in INSUL) or re.search(r"\b(eps|xps|pir|pur)\b", t):
        return "daemmung"
    return None


SKIP_CLASSES = ("IfcOpeningElement", "IfcSpace", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcAnnotation", "IfcGrid",
                "IfcVirtualElement", "IfcBuildingElementPart", "IfcProject", "IfcDistributionPort")


def gewerk_fuer(el, mat_name: str = "") -> str | None:
    """Ordnet JEDES IFC-Bauteil einem Gewerk zu – zuerst nach Bauteilklasse (Fenster, TGA), dann nach Werkstoff
    (Stahl, Glas, Holz, Beton, Gips, Dämmung), dann nach Klasse; was übrig bleibt, landet bei „Ausbau & Sonstiges“."""
    cls, t = el.is_a(), _txt(el, mat_name)
    if cls in SKIP_CLASSES:
        return None
    if cls in ("IfcWindow", "IfcDoor"):
        return "fenster"
    if cls in TGA_CLASSES or cls.startswith(("IfcFlow", "IfcDistribution", "IfcEnergyConversion")) or cls.endswith(("Segment", "Terminal", "Fitting")):
        return "tga"
    if cls == "IfcCurtainWall":
        return "fenster"                       # Verglasung/Pfosten-Riegel: Werkstoff Glas kommt aus dem Isolierglaswerk
    if cls in ("IfcFurniture", "IfcFurnishingElement", "IfcSystemFurnitureElement", "IfcShadingDevice", "IfcChimney"):
        return "ausbau"
    w = werkstoff(t)
    if cls == "IfcCovering":
        if w == "daemmung" or "insulation" in t or "cladding" in t or "roofing" in t:
            return "fassade"
        if "ceiling" in t or w == "gips":
            return "trockenbau"
        return "ausbau" if ("flooring" in t or "boden" in t) else "fassade"
    if cls == "IfcRailing":
        return "holzbau" if w == "holz" else "stahlbau"     # auch Glasbrüstungen: Metallbau
    if w == "glas":
        return "fenster"
    if w == "stahl":
        return "stahlbau"
    if w == "holz" or cls == "IfcRoof":
        return "holzbau"
    if cls in ("IfcFooting", "IfcPile") or (cls == "IfcSlab" and ("baseslab" in t or "bodenplatte" in t or "fundament" in t)):
        return "beton"
    if cls in ("IfcWall", "IfcWallStandardCase", "IfcWallElementedCase"):
        # Mauerwerkswände sind bereits zerlegt (Ziegel) und kommen hier nicht an
        return "beton" if w == "beton" else "trockenbau"
    if cls in ("IfcSlab", "IfcStair", "IfcStairFlight", "IfcColumn", "IfcRamp", "IfcRampFlight", "IfcBeam"):
        return "fertigteile"
    if cls in ("IfcMember", "IfcPlate"):
        return "stahlbau"
    if w == "daemmung":
        return "fassade"
    if w == "gips":
        return "trockenbau"
    if w == "beton":
        return "fertigteile"
    return "ausbau"


def _ref(key: str) -> int:
    return int(hashlib.md5(key.encode()).hexdigest()[:6], 16) % 90000 + 10000


def _m(x):
    return f"{x:.2f}".replace(".", ",")


def produkt_fuer(gewerk: str, el, dims, mat_name: str = "", vol_real: float | None = None) -> dict:
    """Produkt (mit GTIN und Leistungserklärung) für ein Bauteil des Gewerks."""
    g = BY_KEY[gewerk]
    l, b, h = sorted(dims, reverse=True)       # größte, mittlere, kleinste Abmessung
    cls, t = el.is_a(), _txt(el, mat_name)
    vol = dims[0] * dims[1] * dims[2]
    per_unit, mass = 1, None
    if gewerk == "beton" and cls.startswith("IfcWall"):
        kind, name = "ortbeton", f"Ortbetonwand C25/30 XC1, d = {h * 100:.0f} cm, bewehrt"
        dec = {"Betonfestigkeitsklasse": "C25/30", "Expositionsklasse": "XC1", "Konsistenz": "F4",
               "Bewehrung": "B500B, Betondeckung 25 mm", "Norm": "DIN EN 206 / DIN 1045-2", "Brandverhalten": "A1"}
    elif gewerk == "stahlbau" and cls == "IfcRailing" and werkstoff(t) == "glas":
        kind, name = "glasbruestung", f"Ganzglasbrüstung VSG 2 × 10 mm in Bodenprofil, {_m(l)} m"
        dec = {"Glas": "VSG aus TVG 2 × 10 mm", "Norm": "DIN 18008-4 (absturzsichernd)", "Profil": "Aluminium-Bodenprofil"}
        mass = l * 1.0 * 50
    elif gewerk == "stahlbau":
        if cls == "IfcRailing":
            kind, name = "gelaender", f"Geländer Stahl feuerverzinkt, Höhe 1,00 m, {_m(l)} m"
            dec = {"Werkstoff": "S235JR, feuerverzinkt (EN ISO 1461)", "Horizontallast": "0,5 kN/m (DIN EN 1991-1-1)",
                   "Ausführungsklasse": "EXC2 (EN 1090-2)", "Brandverhalten": "A1"}
        elif cls == "IfcPlate":
            kind, name = "stahlblech", f"Stahlblech S235, t = {h * 1000:.0f} mm, {_m(l)} × {_m(b)} m"
            dec = {"Werkstoff": "S235JR (EN 10025-2)", "Ausführungsklasse": "EXC2 (EN 1090-2)", "Korrosionsschutz": "feuerverzinkt"}
        else:
            prof = "HEA" if cls == "IfcColumn" else "IPE"
            kind, name = "stahlprofil", f"{'Stütze' if cls == 'IfcColumn' else 'Träger'} {prof} {max(100, round(b * 1000, -1)):.0f} S355J2, L = {_m(l)} m"
            dec = {"Werkstoff": "S355J2 (EN 10025-2)", "Ausführungsklasse": "EXC2 (EN 1090-2)", "CE-Kennzeichnung": "EN 1090-1",
                   "Korrosionsschutz": "feuerverzinkt + Duplex-Beschichtung", "Brandverhalten": "A1", "Recyclinganteil": "≈ 85 % (Elektrostahl)"}
        mass = (vol_real or vol * 0.12) * g["dichte"]
    elif gewerk == "fenster" and cls not in ("IfcWindow", "IfcDoor"):
        if cls == "IfcCurtainWall":
            kind, name = "pfostenriegel", f"Pfosten-Riegel-Fassade Alu + 3-fach-Isolierglas, {_m(l)} × {_m(b)} m"
            dec = {"Ucw-Wert": "0,8 W/(m²K)", "Ug-Wert": "0,6 W/(m²K)", "Luftdurchlässigkeit": "AE 1200 (EN 12152)",
                   "Schlagregendichtheit": "RE 1200", "Norm": "EN 13830", "Glasaufbau": "ESG 6 / SZR 14 / Float 4 / SZR 14 / VSG 8"}
            mass = l * b * 55
        elif "vsg" in t or "verbund" in t or "laminated" in t:
            kind, name = "isolierglas", f"Verbundsicherheitsglas VSG (Überkopfverglasung), {_m(l)} × {_m(b)} m"
            dec = {"Glas": "VSG aus 2 × TVG 8 mm, PVB-Folie 1,52 mm", "Norm": "DIN 18008-2 (Überkopfverglasung)", "Brandverhalten": "A1"}
            mass = l * b * 40
        else:
            kind, name = "isolierglas", f"Isolierglas-Element 3-fach, {_m(l)} × {_m(b)} m"
            dec = {"Ug-Wert": "0,6 W/(m²K)", "g-Wert": "0,50", "Norm": "EN 1279", "Gasfüllung": "Argon ≥ 90 %"}
            mass = l * b * 30
    elif gewerk == "holzbau" and not (cls in ("IfcSlab", "IfcRoof") and ("roof" in t or cls == "IfcRoof" or "dach" in t)):
        if cls in ("IfcBeam", "IfcColumn", "IfcMember"):
            kind, name = "bsh", f"Brettschichtholz GL24h {h * 100:.0f}/{b * 100:.0f} cm, L = {_m(l)} m"
            dec = {"Produkt": "Brettschichtholz nach EN 14080", "Festigkeitsklasse": "GL24h", "Holzfeuchte": "12 ± 2 %",
                   "Brandverhalten": "D-s2,d0", "Herkunft": "PEFC-zertifiziert"}
        else:
            bez = "Wandelement" if cls.startswith("IfcWall") else "Deckenelement" if cls == "IfcSlab" else "Holzbauteil"
            kind, name = "bsp_element", f"Brettsperrholz-{bez}, {h * 1000:.0f} mm, {_m(l)} × {_m(b)} m"
            dec = {"Produkt": "Brettsperrholz (CLT) nach EN 16351", "Festigkeitsklasse Lamellen": "C24", "Holzfeuchte": "12 ± 2 %",
                   "Brandverhalten": "D-s2,d0", "Herkunft": "PEFC-zertifiziert"}
        mass = (vol_real or vol) * g["dichte"]
    elif gewerk == "ausbau" and cls == "IfcCovering":
        kind, name = "bodenbelag", f"{(el.Name or 'Bodenbelag')[:40]}, {_m(l)} × {_m(b)} m"
        dec = {"Produkt": "Bodenbelag", "Emissionen": "EMICODE EC1 (Herstellerangabe zu ergänzen)", "Brandverhalten": "Cfl-s1"}
        mass = l * b * 10
    elif gewerk == "ausbau":
        nm = (el.Name or cls.replace("Ifc", "")).split(":")[0][:40]
        kind, name = "ausbauteil", f"{nm} ({cls.replace('Ifc', '')}), {_m(l)} × {_m(b)} × {_m(h)} m"
        dec = {"IFC-Klasse": cls, "Hinweis": "Produktangaben vom Hersteller zu ergänzen (Leistungserklärung/EPD)"}
        mass = (vol_real or vol * 0.3) * g["dichte"]
    elif gewerk == "trockenbau":
        if cls == "IfcCovering":
            kind, name = "unterdecke", f"Unterdecke Gipskarton 12,5 mm auf CD-Profilen, {_m(l)} × {_m(b)} m"
        else:
            kind, name = "trockenbauwand", f"Metallständerwand CW {max(50, round(h * 1000 - 25, -1)):.0f} + 2 × GKB 12,5, d = {_m(h * 100).rstrip('0').rstrip(',')} cm, {_m(l)} × {_m(b)} m"
        dec = {"Bauart": "Metallständerwand nach DIN 18183-1", "Beplankung": "Gipsplatten Typ A (EN 520)",
               "Brandverhalten": "A2-s1,d0", "Schallschutz": "Rw ≈ 45 dB", "Rückbau": "sortenrein (Gips-Recycling)"}
        mass = l * b * 25
    elif gewerk == "beton":
        kind, name = "ortbeton", f"Bodenplatte Ortbeton C25/30 XC2, d = {h * 100:.0f} cm, Bewehrung Q335A oben/unten"
        dec = {"Betonfestigkeitsklasse": "C25/30", "Expositionsklasse": "XC2", "Konsistenz": "F3", "Größtkorn": "16 mm",
               "Bewehrung": "Q335A (B500A), Betondeckung 30 mm", "Norm": "DIN EN 206 / DIN 1045-2", "Brandverhalten": "A1"}
    elif gewerk == "fertigteile":
        if cls in ("IfcStair", "IfcStairFlight"):
            kind, name = "treppe", f"Fertigteil-Blockstufe C30/37, {_m(l)} × {_m(b)} m"
        elif cls in ("IfcBeam", "IfcColumn"):
            kind, name = "ft_stab", f"Fertigteil-{'Stütze' if cls == 'IfcColumn' else 'Träger'} C35/45, {b * 100:.0f}/{h * 100:.0f} cm, L = {_m(l)} m"
        else:
            kind, name = "elementdecke", f"Elementdecke 6 cm + Aufbeton 14 cm, {_m(l)} × {_m(b)} m"
        dec = {"Betonfestigkeitsklasse": "C30/37", "Expositionsklasse": "XC1", "Feuerwiderstand": "REI 90",
               "Norm": "DIN EN 13747 / DIN EN 14843", "Bewehrung": "Gitterträger KT 811 + Q-Matte", "Brandverhalten": "A1"}
    elif gewerk == "holzbau":
        kind, name = "bsp", f"Brettsperrholz-Dachelement 5s, {h * 1000:.0f} mm, {_m(l)} × {_m(b)} m"
        dec = {"Produkt": "Brettsperrholz (CLT) nach EN 16351", "Festigkeitsklasse Lamellen": "C24", "Holzfeuchte": "12 ± 2 %",
               "Emissionsklasse": "E1", "Brandverhalten": "D-s2,d0", "Feuerwiderstand": "REI 60 (Abbrand 0,65 mm/min)",
               "Herkunft": "PEFC-zertifiziert, Allgäu", "Biogener Kohlenstoff": "≈ −1,2 kg CO₂e/kg (Speicher)"}
        mass = vol * g["dichte"]
    elif gewerk == "fenster":
        if cls == "IfcDoor":
            aussen = "haus" in t or "außen" in t or "aussen" in t
            kind = "tuer"
            name = f"{'Haustür Aluminium, wärmegedämmt' if aussen else 'Innentür Röhrenspan, Zarge'} {_m(b)} × {_m(l)} m"
            dec = {"Ud-Wert": "1,1 W/(m²K)" if aussen else "–", "Einbruchschutz": "RC2" if aussen else "–",
                   "Schallschutz": "Rw 32 dB" if aussen else "Rw 27 dB", "Norm": "EN 14351-1" if aussen else "EN 14351-2"}
            mass = 55 if aussen else 25
        else:
            kind, name = "fenster", f"Kunststofffenster 3-fach, {_m(l)} × {_m(b if b > h else h)} m, Uw 0,9"
            dec = {"Uw-Wert": "0,9 W/(m²K)", "g-Wert": "0,52", "Luftdurchlässigkeit": "Klasse 4", "Schlagregendichtheit": "9A",
                   "Schallschutz": "Rw 40 dB", "Einbruchschutz": "RC1N", "Norm": "EN 14351-1", "Montage": "RAL-Leitfaden, 3-Ebenen-Abdichtung"}
            mass = 35 * l * max(b, h)
    elif gewerk == "fassade":
        if "insul" in t or "dämm" in t or "daemm" in t or "roofing" in t:
            kind, name = "daemmung", f"Aufdachdämmung PIR 160 mm WLS 023, {_m(l)} × {_m(b)} m"
            dec = {"Wärmeleitfähigkeit λ": "0,023 W/(mK)", "Druckfestigkeit": "150 kPa", "Brandverhalten": "B-s2,d0",
                   "Norm": "EN 13165", "Rückbau": "sortenrein trennbar (mechanisch befestigt)"}
            mass = vol * 32
        else:
            kind, name = "putz", "Leichtputz-System außen 20 mm (Unterputz + Oberputz), je Fassadenfeld"
            dec = {"Putzart": "Leichtputz LW nach EN 998-1", "Wasseraufnahme": "W2", "Druckfestigkeit": "CS II",
                   "Brandverhalten": "A1", "Eignung": "monolithisches Ziegelmauerwerk"}
            mass = l * b * 0.02 * g["dichte"]
    else:  # tga
        if "duct" in cls.lower() or "lüft" in t or "lueft" in t:
            kind, name = "lueftung", f"Lüftungsleitung Wickelfalzrohr DN 125, {_m(l)} m"
            dec = {"Dichtheitsklasse": "C (EN 12237)", "Material": "verzinkter Stahl", "Brandverhalten": "A1"}
            mass = 2.0 * l
        elif "abwasser" in t or "ht" in t.split():
            kind, name = "abwasser", f"Abwasserleitung HT-Rohr DN 100, {_m(l)} m"
            dec = {"Norm": "EN 1451", "Material": "PP", "Brandverhalten": "B2"}
            mass = 0.9 * l
        else:
            kind, name = "trinkwasser", f"Trinkwasserleitung PE-Xa 20 × 2,8 mm, gedämmt, {_m(l)} m"
            dec = {"Norm": "DIN EN ISO 15875", "Betriebsdruck": "10 bar", "Prüfdruck": "11 bar", "Hygiene": "KTW/DVGW W 270"}
            mass = 0.25 * l
    if mass is None:
        mass = vol * (g["dichte"] or 500)
    key = f"{gewerk}-{kind}-" + "-".join(f"{d:.2f}" for d in sorted(dims, reverse=True)) if kind not in ("putz",) else f"{gewerk}-{kind}"
    if kind == "putz":
        per_unit = 40
    dec = {**dec, "Hersteller": g["werk"], "Gewerk": g["name"]}
    return dict(key=key, gtin=ids.gtin(_ref(key)), kind=kind, name=name, dims=tuple(round(d, 3) for d in dims), per_unit=per_unit,
                mass_kg=round(mass, 1), gwp_kg=round(mass * g["gwp_kg"], 1), declared=dec, ifc_type=cls, gewerk=gewerk)


EINHEIT = {"bodenbelag": "m²", "ft_stab": "m³", "stahlprofil": "kg", "stahlblech": "kg", "gelaender": "m", "glasbruestung": "m", "pfostenriegel": "m²", "isolierglas": "m²",
           "bsh": "m³", "bsp_element": "m²", "ortbeton": "m³", "elementdecke": "m²", "bsp": "m²", "daemmung": "m²", "putz": "m²", "trockenbauwand": "m²",
           "unterdecke": "m²", "lueftung": "m", "abwasser": "m", "trinkwasser": "m"}


def menge_fuer(kind: str, dims, vol: float | None = None) -> tuple:
    """Mengenansatz eines Bauteils (für Bedarf und Abrechnung): (Menge, Einheit). vol = echtes Netzvolumen aus dem IFC."""
    a, b, c = sorted(dims, reverse=True)
    e = EINHEIT.get(kind, "Stk")
    if e == "kg":
        return round((vol or a * b * c * 0.12) * 7850, 1), e
    if e == "m³":
        return (vol if vol and kind != "ortbeton" else a * b * c), e
    return (a * b if e == "m²" else a if e == "m" else 1.0), e
