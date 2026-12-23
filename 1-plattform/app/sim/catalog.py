"""Produktkatalog des (fiktiven) Ziegelwerks.

Welche Produkte gebraucht werden, ergibt sich aus dem Verlegeplan des Zwillings.
Kennwerte orientieren sich an typischen Angaben einer Leistungserklärung nach EN 771-1;
alle Zahlen sind Beispielwerte für den Prototyp.
"""
import hashlib

from app.core import ids

DENSITY = 750.0            # kg/m³ Brutto (Hochlochziegel, gefüllt), Beispiel
GWP_PER_KG = 0.17          # kg CO2e je kg Ziegel (A1–A3), Beispielwert aus EPD-Größenordnung
PALLET_VOL = 1.35          # m³ Ziegel je Palette


def _ref(key: str) -> int:
    return int(hashlib.md5(key.encode()).hexdigest()[:6], 16) % 90000 + 10000


def product_for(kind: str, thickness: float, height: float, length: float = 0.248) -> dict:
    t_cm = round(thickness * 100, 1)
    t_txt = f"{t_cm:g}".replace(".", ",")
    if kind == "sturz":
        L = max(1.0, round((length + 0.124) / 0.25) * 0.25)
        key = f"sturz-{t_cm}-{L:.2f}"
        name = f"Ziegel-Flachsturz {t_txt} x {L:.2f} m".replace(".", ",")
        dims = (L, thickness, 0.249)
        per_unit = 10
        mass = L * thickness * 0.249 * 1400
        declared = {"Tragfähigkeit": "nach Zulassung", "Brandverhalten": "A1"}
    else:
        h = 0.249 if kind == "ziegel" else round(height, 3)
        key = f"{kind}-{t_cm}-{h}"
        name = (f"Planziegel {t_txt} (248 x {t_cm * 10:.0f} x 249 mm)" if kind == "ziegel"
                else f"Ausgleichsziegel {t_txt} / h = {h * 1000:.0f} mm")
        dims = (0.248, thickness, h)
        vol = 0.248 * thickness * h
        per_unit = max(8, int(PALLET_VOL / vol))
        mass = vol * DENSITY
        declared = {"Druckfestigkeit": "Klasse 10 (10 N/mm²)", "Rohdichte": f"{DENSITY:.0f} kg/m³",
                    "Wärmeleitfähigkeit λ": "0,08 W/(mK)" if thickness > 0.3 else "0,16 W/(mK)",
                    "Brandverhalten": "A1", "Frostwiderstand": "F0 (innen/verputzt)",
                    "Maßtoleranz Höhe": "± 1,0 mm (Planziegel)", "Norm": "EN 771-1",
                    "Feuerwiderstand": "REI 90 (Wand ≥ 17,5 cm, beidseitig verputzt)" if thickness >= 0.17 else "REI 30",
                    "Baustoffklasse": "A1 (nichtbrennbar)", "Sekundärrohstoffanteil": "3 %",
                    "EPD": "EPD-Ziegel-2025 (Beispiel, EN 15804+A2)", "Werk-Entfernung": "85 km"}
    return dict(key=key, gtin=ids.gtin(_ref(key)), kind=kind, name=name, dims=dims, per_unit=per_unit,
                mass_kg=round(mass, 2), gwp_kg=round(mass * GWP_PER_KG, 3), declared=declared,
                ifc_type=name)


MORTAR = dict(key="moertel-db", gtin=ids.gtin(_ref("moertel-db")), kind="moertel",
              name="Dünnbettmörtel 25 kg", dims=(0.4, 0.3, 0.1), per_unit=42, mass_kg=25.0, gwp_kg=4.5,
              declared={"Mörtelart": "Dünnbettmörtel (T) nach EN 998-2", "Druckfestigkeit": "M10"},
              ifc_type="Dünnbettmörtel")
MORTAR_KG_PER_M2 = 7.0      # Verbrauch je m² Wandfläche (Beispiel, gilt ca. für 36,5 cm)
