"""Produktionen (Werke) je Werkstoff – getrennt von den Gewerken.

Ein Gewerk montiert auf der Baustelle; die Werkstoffe seiner Bauteile entstehen in verschiedenen Produktionen:
  Fenster (Gewerk Fenster) = Profile aus dem Profilwerk + Isolierglas aus dem Isolierglaswerk, zusammengebaut im Fensterwerk
  Elementdecke (Gewerk Fertigteile) = Beton + Betonstahl aus dem Biegebetrieb, gefertigt im Fertigteilwerk
  Trockenbauwand = Gipsplatten aus dem Gipsplattenwerk + Ständerprofile aus dem Stahlwerk …
Jede Produktion fertigt Chargen mit eigener Werks-QS, liefert per Zulieferschein an das Werk/den Betrieb des Gewerks
(oder direkt auf die Baustelle) und rechnet mit ihm ab. Die Begleitkarte des Bauteils kennt alle Vorprodukt-Chargen.
Alle Firmen und Kennwerte sind fiktive Beispielwerte.
"""
# Werkstoff -> Produktion
PRODUKTIONEN = {
    "beton": dict(name="Transportbeton / Frischbeton", werk="Betonwerk Lech GmbH", anlage="Mischanlage 2", einheit="m³",
                  ico="▤", praefix="TB", ep=128.0, spedition="Betonwerk Lech GmbH",
                  qs=[("Ausbreitmass_mm", 450, 15, 420, 480), ("Wuerfeldruckfestigkeit_28d_N_mm2", 38, 2.5, 30, None)]),
    "bewehrung": dict(name="Betonstahl B500 (Matten, Bügel)", werk="Biegebetrieb Schwaben GmbH", anlage="Biege- und Schweißanlage",
                      einheit="kg", ico="⌗", praefix="BS", ep=1.35, spedition="Spedition Nord",
                      qs=[("Streckgrenze_N_mm2", 560, 15, 500, None), ("Bruchdehnung_Prozent", 7.5, 0.6, 5.0, None)]),
    "baustahl": dict(name="Walzstahl S355 / S235 (Profile, Bleche, Kaltprofile)", werk="Stahlwerk Lechfeld GmbH",
                     anlage="Elektrolichtbogenofen + Walzstraße", einheit="kg", ico="╪", praefix="SW", ep=1.05, spedition="Spedition Nord",
                     qs=[("Streckgrenze_N_mm2", 382, 12, 355, None), ("Kerbschlagarbeit_J", 62, 6, 27, None)]),
    "holz": dict(name="Brettsperrholz / Brettschichtholz / Holzwerkstoffe", werk="Holzwerk Allgäu GmbH",
                 anlage="Sägewerk + Keilzinken- und BSP-Presse", einheit="m³", ico="▦", praefix="HW", ep=620.0, spedition="Spedition Huber",
                 qs=[("Holzfeuchte_Prozent", 11.6, 0.9, 10, 14), ("Delaminierung_Prozent", 1.4, 1.1, None, 4)]),
    "glas": dict(name="Isolierglas / Verbundsicherheitsglas", werk="Isolierglaswerk Donau GmbH", anlage="Floatglas-Zuschnitt + Isolierglaslinie",
                 einheit="m²", ico="◇", praefix="IG", ep=95.0, spedition="Spedition Huber",
                 qs=[("Ug_W_m2K", 0.62, 0.03, None, 0.7), ("Gasfuellgrad_Prozent", 93, 1.5, 90, None)]),
    "profil": dict(name="Fenster- und Fassadenprofile (PVC / Aluminium)", werk="Profilwerk Bayern GmbH", anlage="Extrusionslinie 3",
                   einheit="m", ico="▭", praefix="PW", ep=14.0, spedition="Spedition Huber",
                   qs=[("Wanddicke_mm", 2.9, 0.08, 2.7, None), ("Masshaltigkeit_mm", 0.1, 0.15, -0.5, 0.5)]),
    "daemmstoff": dict(name="Dämmstoffe (PIR, Mineralwolle)", werk="Dämmstoffwerk Süd GmbH", anlage="Schäumanlage", einheit="m²",
                       ico="▧", praefix="DS", ep=21.0, spedition="Spedition Huber",
                       qs=[("Waermeleitfaehigkeit_W_mK", 0.0225, 0.0004, None, 0.023), ("Druckfestigkeit_kPa", 160, 8, 150, None)]),
    "moertel": dict(name="Trockenmörtel / Leichtputz", werk="Putz & Dämmung Meier GmbH", anlage="Trockenmörtelwerk", einheit="kg",
                    ico="▒", praefix="TM", ep=0.32, spedition="Spedition Huber",
                    qs=[("Druckfestigkeit_N_mm2", 3.4, 0.3, 2.5, None), ("Trockenrohdichte_kg_m3", 1280, 30, None, 1300)]),
    "gips": dict(name="Gipsplatten", werk="Gipsplattenwerk Franken GmbH", anlage="Bandanlage", einheit="m²", ico="▯", praefix="GP",
                 ep=3.20, spedition="Spedition Huber", qs=[("Biegezugfestigkeit_N", 640, 25, 550, None), ("Plattenfeuchte_Prozent", 0.6, 0.15, None, 1.0)]),
    "kunststoffrohr": dict(name="Kunststoffrohre (PE-Xa, PP)", werk="Rohrwerk Wertach GmbH", anlage="Rohrextrusion", einheit="m", ico="◫",
                           praefix="RW", ep=4.80, spedition="Haustechnik Wertach GmbH",
                           qs=[("Wanddicke_mm", 2.85, 0.05, 2.8, None), ("Innendruck_bar", 23, 1.0, 20, None)]),
}

# Firmen der Produktionen (für Firmenprofile)
FIRMEN_PRODUKTION = {p["werk"]: "hersteller" for p in PRODUKTIONEN.values()}


def rezept(kind: str, menge: float, dims, vol=None) -> list:
    """Werkstoffe (Vorprodukte) für EIN Bauteil: [(werkstoff, menge in der Einheit der Produktion)].
    menge = Mengenansatz des Bauteils (m², m³, m, kg, Stk) aus menge_fuer()."""
    a, b, c = sorted(dims, reverse=True)
    v = vol or a * b * c
    if kind == "ortbeton":
        return [("beton", v), ("bewehrung", v * 95)]
    if kind == "elementdecke":
        return [("beton", menge * 0.20), ("bewehrung", menge * 9)]
    if kind in ("treppe", "ft_stab"):
        return [("beton", v), ("bewehrung", v * 120)]
    if kind in ("stahlprofil", "stahlblech"):
        return [("baustahl", menge)]
    if kind == "gelaender":
        return [("baustahl", menge * 14)]
    if kind == "glasbruestung":
        return [("glas", menge * 1.0), ("profil", menge)]
    if kind in ("bsp", "bsp_element"):
        return [("holz", menge * c)]
    if kind == "bsh":
        return [("holz", menge)]
    if kind == "fenster":
        return [("profil", 2 * (a + b)), ("glas", a * b * 0.75)]
    if kind == "tuer":
        return [("profil", 2 * (a + b)), ("glas", a * b * 0.2)] if a * b > 1.9 and c > 0.06 else [("holz", a * b * 0.04)]
    if kind == "pfostenriegel":
        return [("profil", menge * 2.6), ("glas", menge * 0.9)]
    if kind == "isolierglas":
        return [("glas", menge)]
    if kind == "daemmung":
        return [("daemmstoff", menge)]
    if kind == "putz":
        return [("moertel", menge * 20)]
    if kind == "trockenbauwand":
        return [("gips", menge * 4), ("baustahl", menge * 2.6)]
    if kind == "unterdecke":
        return [("gips", menge), ("baustahl", menge * 1.8)]
    if kind in ("abwasser", "trinkwasser"):
        return [("kunststoffrohr", menge)]
    if kind == "lueftung":
        return [("baustahl", menge * 2.0)]
    if kind == "bodenbelag":
        return [("holz", menge * 0.015)]
    if kind == "ausbauteil":
        return [("holz", v * 0.3)]
    return []


def fmt_menge(x, einheit):
    if einheit in ("kg", "m", "Stk"):
        return f"{x:,.0f}".replace(",", ".")
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
