"""Lebenszyklus-Simulation mit Fokus auf die Informationsweitergabe.

Schritte: Produktion → Logistik → Einbau/Übergabe (Ende Bauphase) → Betrieb → Rückbau → Wiederverwendung/Kreislauf.
Jeder Schritt erzeugt je Bauteil:
  * Lesevorgang der Kennzeichnung (gelingt mit variantenabhängiger Wahrscheinlichkeit),
  * Informationsübergabe: welche Daten braucht der nächste Akteur, welche kommen an (Datenbank / Code offline / manuell),
  * Ereignisse (EPCIS-artig, Hash-Kette in der DB), Graph-Beziehungen, ggf. neue Kennungen.
Die Schritt-Funktionen sind reine Generatoren (liefern Blöcke) – dieselbe Logik läuft live gegen die DB und als
schneller Varianten-Vergleich im Speicher.
"""
import copy
import json
import math
import zlib
import random
from datetime import datetime, timedelta

from app import kennzeichnung as kz
from app import prozess as pz
from app.kategorien import KAT, ZIEGEL_VOL, BRUCH

SCHRITTE = [
    ("produktion", "Produktion"),
    ("logistik", "Logistik & Lieferung"),
    ("einbau", "Einbau & Übergabe"),
    ("betrieb", "Betrieb"),
    ("rueckbau", "Rückbau"),
    ("wiederverwendung", "Wiederverwendung"),
]
IDX = {k: i + 1 for i, (k, _) in enumerate(SCHRITTE)}
TITEL = dict(SCHRITTE)

PARAM_DEFAULT = dict(lese_faktor=1.0, alterung_faktor=1.0, nachweis_min=60, ablauf="meilensteine", tempo_s=0.25, seed=7, tempo="normal", start="2027-02-01", betrieb_jahre=30, netz_baustelle=0.92,
                     db_beim_rueckbau=True, rueckbau_kategorien=None, zustand_min=55,
                     aussenanlagen_ausschliessen=True)
TEMPO = {"sofort": 0.0, "schnell": 0.05, "normal": 0.25, "langsam": 0.8}

GEWERK = {"Ortbeton": "Rohbau Beton", "Mauerwerk": "Rohbau Mauerwerk", "Betonfertigteil": "Fertigteilmontage",
          "Holzbau": "Zimmerer", "Dämmung": "Dachdecker", "Fenster/Türen": "Fensterbau", "TGA": "Installateur",
          "Putz/Fassade": "Stuckateur", "Stahlbau": "Stahlbau", "Glasbau": "Glasbau", "Bodenbelag": "Bodenleger",
          "Möbel/Einbauten": "Schreiner", "Sonstiges": "Ausbau"}
REIHENFOLGE = list(GEWERK)
EINBAU_H = {"Ortbeton": 24, "Mauerwerk": 16, "Betonfertigteil": 2, "Holzbau": 3, "Dämmung": 8, "Fenster/Türen": 3, "TGA": 4,
            "Putz/Fassade": 3, "Stahlbau": 3, "Glasbau": 3, "Bodenbelag": 8, "Möbel/Einbauten": 6, "Sonstiges": 4}
VERBINDUNG = {"Mauerwerk": ("vermörtelt", False), "Betonfertigteil": ("verschraubt + Vergussfuge", True),
              "Ortbeton": ("monolithisch", False), "Holzbau": ("verschraubt", True), "Stahlbau": ("verschraubt", True),
              "Glasbau": ("geklemmt", True), "Fenster/Türen": ("verschraubt, geschäumt", True), "Dämmung": ("verklebt", False),
              "Putz/Fassade": ("vollflächig verbunden", False), "Bodenbelag": ("schwimmend verlegt", True),
              "Möbel/Einbauten": ("verschraubt", True), "TGA": ("gesteckt/gepresst", True), "Sonstiges": ("verschraubt", True)}
INHALT = {"Dämmung": "Flammschutzmittel (TCPP)", "Putz/Fassade": "Biozide im Anstrich", "Fenster/Türen": "PVC",
          "Holzbau": "Holzschutzmittel geprüft: keine", "TGA": "PE-Xa", "Stahlbau": "Zinkbeschichtung"}

# Informationsbedarf des jeweils empfangenden Akteurs
BEDARF = {
    "produktion": ["stamm.id", "stamm.material", "stamm.abmessungen_m", "stamm.masse_kg", "plan.bedarf_termin"],
    "logistik": ["stamm.id", "stamm.masse_kg", "stamm.abmessungen_m", "produktion.werk", "produktion.charge", "produktion.pruefung"],
    "einbau": ["stamm.id", "stamm.kategorie", "produktion.charge", "produktion.pruefung", "produktion.leistungserklaerung",
               "logistik.lieferschein", "logistik.lagerplatz", "plan.position"],
    "betrieb": ["stamm.id", "stamm.material", "produktion.werk", "produktion.leistungserklaerung", "einbau.datum",
                "einbau.gewerk", "betrieb.letzte_wartung", "betrieb.zustand"],
    "rueckbau": ["stamm.material", "stamm.masse_kg", "produktion.werk", "produktion.charge", "produktion.leistungserklaerung", "produktion.prozess",
                 "produktion.inhaltsstoffe", "produktion.co2_kg", "einbau.datum", "einbau.verbindung", "betrieb.zustand",
                 "betrieb.schaeden", "betrieb.wartungen"],
    "wiederverwendung": ["stamm.id", "stamm.material", "produktion.leistungserklaerung", "produktion.pruefung", "produktion.prozess",
                         "betrieb.zustand", "betrieb.schaeden", "rueckbau.zustand_bewertung", "rueckbau.demontage"],
}
# was ein dynamisches Etikett offline selbst trägt
DYN_FELDER = {"stamm.id", "stamm.name", "stamm.kategorie", "stamm.material", "stamm.masse_kg", "produktion.werk",
              "produktion.charge", "produktion.datum", "produktion.co2_kg", "produktion.prozess_kurz", "einbau.datum", "einbau.gewerk",
              "betrieb.zustand", "betrieb.letzte_wartung", "rueckbau.verwertung"}
# exemplarbezogene Daten: ohne gelesene Kennung nicht sicher dem physischen Bauteil zuzuordnen (Verwechslungsgefahr)
EXEMPLAR = {"produktion.charge", "produktion.pruefung", "produktion.prozess", "logistik.lieferschein", "betrieb.schaeden", "betrieb.wartungen",
            "rueckbau.zustand_bewertung"}
STAMM = ("id", "name", "kategorie", "material", "masse_kg", "abmessungen_m")

DAUER_S = {"QR-Scan": 4, "QR-Scan + Neudruck": 45, "Lesestift": 3, "Lesestift + Nachdruck": 30, "manuell über Modell": 240, "Sichtprüfung/Probe": 900}

# ---------------------------------------------------------------- Punktraster offline (tiptoi-Prinzip, wächst je Schritt)
# Je Schritt wird eine neue Zone mit Kerndaten in das Raster gedruckt (IR-Tinte, Handdrucker bzw. Druckkopf am Greifer).
# Was einmal gedruckt ist, bleibt (nur anhängen). Kapazität des Rasters je Bauteil begrenzt (Annahme, s. Oberfläche).
PO_KAPAZITAET_B = 1024          # Annahme: ca. 1 kB auf ca. 10 × 10 cm Oberfläche (bei rauen Oberflächen eher weniger)
PO_ZONEN_KOPF_B = 4             # je Zone: Zonen-Nr., Länge, CRC-16
PO_SCHRITT = {
    "produktion": ["stamm.id", "stamm.name", "stamm.kategorie", "stamm.material", "stamm.masse_kg", "produktion.werk",
                   "produktion.charge", "produktion.datum", "produktion.co2_kg", "produktion.prozess_kurz", "produktion.pruefung",
                   "produktion.leistungserklaerung"],
    "logistik": ["logistik.lieferschein"],
    "einbau": ["einbau.datum", "einbau.gewerk", "einbau.verbindung", "plan.position"],
    "betrieb": ["betrieb.zustand", "betrieb.letzte_wartung", "betrieb.schaeden"],
    "rueckbau": ["rueckbau.verwertung"],
}
# Kurzschlüssel im Raster (wie beim früheren Etikett-Inhalt, ergänzt um Prüfung, DoP, Lieferschein, Verbindung, Schäden)
PO_KEY = {"stamm.id": "id", "stamm.name": "name", "stamm.kategorie": "kategorie", "stamm.material": "material", "stamm.masse_kg": "masse_kg",
          "produktion.werk": "werk", "produktion.charge": "charge", "produktion.datum": "pd", "produktion.co2_kg": "co2",
          "produktion.prozess_kurz": "pk", "produktion.pruefung": "pr", "produktion.leistungserklaerung": "dop",
          "logistik.lieferschein": "ls", "einbau.datum": "eb", "einbau.gewerk": "gew", "einbau.verbindung": "vb", "plan.position": "pos",
          "betrieb.zustand": "zst", "betrieb.letzte_wartung": "lw", "betrieb.schaeden": "sch", "rueckbau.verwertung": "vw"}


# ====================================================================== Hilfen
def fmt(t):
    return t.strftime("%Y-%m-%dT%H:%M:%S")


def arbeitszeit(t, stunden):
    """Arbeitsstunden (Mo–Fr, 7–16 Uhr) addieren."""
    rest = stunden
    while rest > 1e-9:
        if t.weekday() >= 5:
            t = (t + timedelta(days=7 - t.weekday())).replace(hour=7, minute=0, second=0)
            continue
        if t.hour < 7:
            t = t.replace(hour=7, minute=0, second=0)
        ende = t.replace(hour=16, minute=0, second=0)
        if t >= ende:
            t = (t + timedelta(days=1)).replace(hour=7, minute=0, second=0)
            continue
        frei = (ende - t).total_seconds() / 3600
        nimm = min(frei, rest)
        t += timedelta(hours=nimm)
        rest -= nimm
    return t


def alter_jahre(b, zeit):
    p = (b.get("daten") or {}).get("produktion", {}).get("datum")
    if not p:
        return 0.0
    return max(0.0, (zeit - datetime.fromisoformat(p)).days / 365.25)


def felder_vorhanden(b):
    """Alle Felder, die in der Bauteilakte (Wahrheit) existieren."""
    s = {f"stamm.{k}" for k in STAMM if b.get(k) not in (None, "")}
    for k, v in (b.get("plan") or {}).items():
        s.add(f"plan.{k}")
    for bereich, d in (b.get("daten") or {}).items():
        for k, v in d.items():
            if v not in (None, "", []):
                s.add(f"{bereich}.{k}")
    return s


def feldwert(b, f):
    bereich, feld = f.split(".", 1)
    if bereich == "stamm":
        return b.get(feld)
    if bereich == "plan":
        return (b.get("plan") or {}).get(feld)
    return ((b.get("daten") or {}).get(bereich) or {}).get(feld)


def po_drucken(b, schritt, zeit):
    """Punktraster offline: neue Zone mit den Kerndaten dieses Schritts anhängen. False, wenn das Raster voll ist."""
    k = b.get("kennung") or {}
    if k.get("variante") != "punktoffline":
        return False
    wahr = felder_vorhanden(b)
    felder = [f for f in PO_SCHRITT.get(schritt, []) if f in wahr]
    if not felder:
        return False
    d = {PO_KEY[f]: feldwert(b, f) for f in felder}
    nbytes = len(zlib.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":"), default=str).encode(), 9)) + PO_ZONEN_KOPF_B
    if k.get("bytes", 0) + nbytes > k.get("kapazitaet", PO_KAPAZITAET_B):
        k["voll"] = k.get("voll", 0) + 1
        return False
    k.setdefault("zonen_gedruckt", []).append(dict(nr=len(k.get("zonen_gedruckt", [])) + 1, schritt=schritt, zeit=fmt(zeit), bytes=nbytes,
                                                   felder=felder, daten=d))
    k.setdefault("offline", {}).update(d)
    k["felder"] = sorted(set(k.get("felder", [])) | set(felder))
    k["bytes"] = k.get("bytes", 0) + nbytes
    k["zonen"] = [TITEL[z["schritt"]] for z in k["zonen_gedruckt"]]
    return True


def po_nachdruck(ctx, b, schritt, zeit, info):
    """Nach erfolgreichem Lesen: Zone nachdrucken und Methode/Dauer im Lesevorgang anpassen."""
    if ctx.v == "punktoffline" and info.get("gelesen") and po_drucken(b, schritt, zeit):
        info["methode"] = "Lesestift + Nachdruck"
        info["dauer_s"] = DAUER_S["Lesestift + Nachdruck"]
        return True
    return False


# ====================================================================== Kennzeichnung je Variante
def p_lesen(variante, kontext, b, zeit, lese_faktor=1.0, alterung_faktor=1.0):
    """Wahrscheinlichkeit, dass die Kennzeichnung im jeweiligen Kontext gelesen werden kann (Annahmen, s. Oberfläche)."""
    verdeckt = KAT[b["kategorie"]]["verdeckt"]
    a = alter_jahre(b, zeit)
    if variante == "dynamisch":
        a = max(0.0, (zeit - datetime.fromisoformat(b["kennung"]["gedruckt"])).days / 365.25) if b.get("kennung", {}).get("gedruckt") else a
    if variante in ("punktcode", "punktoffline"):
        basis = {"werk": .985, "transport": .975, "baustelle": .97, "betrieb": .96, "rueckbau": .95}[kontext]
        p = min(0.999, basis * lese_faktor) * math.exp(-a / (300 * alterung_faktor))
        if kontext == "betrieb" and verdeckt:
            p = 0.0
        return p
    basis = {"werk": .995, "transport": .98 if variante == "fest" else .99, "baustelle": .96 if variante == "fest" else .98,
             "betrieb": .93, "rueckbau": .80}[kontext]
    p = min(0.999, basis * lese_faktor) * math.exp(-a / (60 * alterung_faktor))
    if verdeckt and kontext == "betrieb":
        p = 0.0
    if verdeckt and kontext == "rueckbau":
        p *= 0.5     # Etikett unter Putz/Dämmung: beim Freilegen meist beschädigt
    return p


def methode_name(variante, neudruck=False):
    if variante in ("punktcode", "punktoffline"):
        return "Lesestift + Nachdruck" if neudruck else "Lesestift"
    return "QR-Scan + Neudruck" if neudruck else "QR-Scan"


def kennung_initial(b, variante, zeit):
    if variante == "fest":
        url = kz.url_fest(b)
        return dict(variante="fest", code=url.split("/", 3)[3], url=url, version=1, gedruckt=fmt(zeit), traeger="QR-Etikett lasergraviert (Alu)")
    if variante == "punktcode":
        return dict(variante="punktcode", code=kz.pc_code(b["nr"]), nr=b["nr"], zonen=KAT[b["kategorie"]]["zonen"],
                    version=1, gedruckt=fmt(zeit), traeger="Punktraster aufgedruckt (IR-Tinte, kaum sichtbar)")
    if variante == "punktoffline":
        return dict(variante="punktoffline", code=kz.pc_code(b["nr"]), nr=b["nr"], zonen=[], zonen_gedruckt=[], offline={}, felder=[],
                    bytes=0, kapazitaet=PO_KAPAZITAET_B, version=1, gedruckt=fmt(zeit),
                    traeger="Punktraster, wächst je Schritt (IR-Tinte, Kerndaten am Bauteil)")
    return neues_etikett(b, zeit, "produktion", None)


def neues_etikett(b, zeit, schritt, alt):
    version = (alt or {}).get("version", 0) + 1
    vh = kz.kurzhash((alt or {}).get("code", "")) if alt else "00000000"
    d = kz.payload_dynamisch(b, version, schritt, vh)
    url = kz.url_dynamisch(b, version, d)
    return dict(variante="dynamisch", code=f"{b['id']}/v{version}", url=url, version=version, gedruckt=fmt(zeit),
                schritt=schritt, bytes=len(url.encode()), traeger="QR-Etikett gedruckt", vorgaenger=(alt or {}).get("code"))


# ====================================================================== Kontext / Ausgabe
class Ctx:
    def __init__(self, variante, param, bauteile):
        self.v = variante
        self.p = dict(PARAM_DEFAULT, **(param or {}))
        self.bt = {b["id"]: b for b in bauteile}

    def rng(self, schritt):
        return random.Random(f"{self.p['seed']}|{schritt}|{self.v}")


def block(zeit, bauteile=(), ereignisse=(), kennungen=(), knoten=(), kanten=(), text=""):
    return dict(zeit=fmt(zeit), bauteile=list(bauteile), ereignisse=list(ereignisse), kennungen=list(kennungen),
                knoten=list(knoten), kanten=list(kanten), text=text)


def ereignis(schritt, b, zeit, typ, text, akteur, ort, biz, lesung=None, werte=None, disposition=None):
    return dict(schritt_idx=IDX[schritt], schritt=schritt, bauteil_id=b["id"], zeit=fmt(zeit), typ=typ,
                daten=dict(text=text, akteur=akteur, ort=ort, bizStep=biz, disposition=disposition, lesung=lesung, werte=werte or {}))


def lesen(ctx, schritt, b, zeit, rng, kontext, db_online, neudruck=False):
    """Kennzeichnung lesen + Informationsübergabe bewerten. Schreibt b['info'][schritt]."""
    v = ctx.v
    p = p_lesen(v, kontext, b, zeit, float(ctx.p.get("lese_faktor", 1.0)), float(ctx.p.get("alterung_faktor", 1.0)))
    ok = rng.random() < p
    wahr = felder_vorhanden(b)
    bedarf = [f for f in BEDARF[schritt] if f in wahr]
    if ok and db_online:
        quelle, da = "Datenbank", wahr
    elif ok and v == "dynamisch":
        quelle, da = "Code (offline)", (wahr & DYN_FELDER) | {"plan.position"}
    elif ok and v == "punktoffline":
        quelle, da = "Punktraster (offline)", wahr & set((b.get("kennung") or {}).get("felder", []))
    elif ok:
        quelle, da = "nur Kennung (DB offline)", {"stamm.id", "stamm.kategorie"}
    elif db_online and b.get("vertauscht_mit"):
        # typgleiches Teil beim Einbau nicht per Kennung bestätigt und vertauscht → exemplarbezogene Daten gehören zum Zwilling
        quelle, da = "Modell (vertauscht!)", wahr - EXEMPLAR
    elif db_online and b.get("lage_bestaetigt", not b.get("gleichteile")):
        # Einbauort eindeutig (Unikat oder beim Einbau per Kennung bestätigt) → Position im Modell führt sicher zum Datensatz
        quelle, da = "Modell (Lage eindeutig)", wahr
    elif db_online:
        quelle, da = "Modell (manuell)", wahr - EXEMPLAR
    else:
        quelle, da = "keine", {"stamm.kategorie", "stamm.material", "stamm.abmessungen_m"}
    methode = methode_name(v, neudruck) if ok else ("manuell über Modell" if db_online else "Sichtprüfung/Probe")
    fehlend = [f for f in bedarf if f not in da]
    voll = round(100 * (len(bedarf) - len(fehlend)) / len(bedarf)) if bedarf else 100
    info = dict(gelesen=ok, p=round(p, 3), methode=methode, quelle=quelle, vollstaendig=voll, fehlend=fehlend,
                dauer_s=DAUER_S[methode], kennung=b.get("kennung", {}).get("code"), zeit=fmt(zeit))
    if ok and b.get("vertauscht_mit"):
        info["korrigiert"] = f"Vertauschung mit {b['vertauscht_mit']} erkannt und korrigiert"
        b["vertauscht_mit"] = None
        b["lage_bestaetigt"] = True
    b.setdefault("info", {})[schritt] = info
    return info


def kenn_neu(b, schritt_idx):
    """Kennungs-Eintrag für die DB inkl. Inhalt der Etikett-Version (damit ältere Versionen einsehbar bleiben)."""
    k = b["kennung"]
    e = dict(code=k["code"], bauteil_id=b["id"], version=k.get("version", 1), gueltig=True, schritt_idx=schritt_idx,
             url=k.get("url"), gedruckt=k.get("gedruckt"), schritt=k.get("schritt"), traeger=k.get("traeger"), bytes=k.get("bytes"))
    if k.get("variante") == "dynamisch" and "#" in (k.get("url") or ""):
        e["inhalt"] = kz.dekodieren(k["url"].split("#", 1)[1])
    return e


def lesung_kurz(i):
    return {k: i[k] for k in ("gelesen", "methode", "quelle", "vollstaendig", "dauer_s", "kennung", "korrigiert") if k in i}


# ====================================================================== Plan / Bedarf aus IFC
def planen(bauteile, start="2027-02-01"):
    """Soll-Einbaureihenfolge und -termine → daraus Produktionsbedarf mit Termin."""
    t = datetime.fromisoformat(start) + timedelta(days=28)   # Baubeginn 4 Wochen nach Produktionsstart
    t = t.replace(hour=7)
    order = sorted(bauteile, key=lambda b: (REIHENFOLGE.index(b["kategorie"]) if b["kategorie"] in REIHENFOLGE else 99, b["z_min"], b["id"]))
    for i, b in enumerate(order):
        k = KAT[b["kategorie"]]
        b["plan"] = dict(reihenfolge=i + 1, gewerk=GEWERK.get(b["kategorie"], "Ausbau"), soll_einbau=fmt(t),
                         bedarf_termin=fmt(t - timedelta(days=3 + math.ceil(k["km"] / 400))), werk=k["werk"], position=b["guid"])
        t = arbeitszeit(t, EINBAU_H.get(b["kategorie"], 4))
    # Gleichteile: typgleiche Bauteile (gleiche Kategorie, gleiches Material, gleiche Abmessungen) sind optisch nicht unterscheidbar
    gruppen = {}
    for b in bauteile:
        key = (b["kategorie"], b["material"], tuple(sorted(round(x, 2) for x in b["abmessungen_m"])))
        gruppen.setdefault(key, []).append(b["id"])
    for b in bauteile:
        key = (b["kategorie"], b["material"], tuple(sorted(round(x, 2) for x in b["abmessungen_m"])))
        b["gleichteile"] = [x for x in gruppen[key] if x != b["id"]]
        x, y, z = b["schwerpunkt"]
        b["lage"] = f"{b.get('geschoss') or 'EG'} · x {x:.2f} m · y {y:.2f} m · z {z:.2f} m"
        b["lage_bestaetigt"] = not b["gleichteile"]
        b["vertauscht_mit"] = None
    return bauteile


def bedarf(bauteile):
    """Produktionsbedarf je Werk / Kategorie (inkl. Ziegel- und Mörtelmengen für Mauerwerk)."""
    gruppen = {}
    for b in bauteile:
        if b.get("lebenszyklus", 1) != 1 or b.get("ersetzt"):
            continue
        k = KAT[b["kategorie"]]
        g = gruppen.setdefault((k["werk"], b["kategorie"]), dict(werk=k["werk"], kategorie=b["kategorie"], anzahl=0, volumen_m3=0.0,
                                                                  masse_kg=0.0, co2_kg=0.0, materialien=set(), termin_frueh=None,
                                                                  termin_spaet=None, positionen=[]))
        g["anzahl"] += 1
        g["volumen_m3"] += b["volumen_m3"]
        g["masse_kg"] += b["masse_kg"]
        g["co2_kg"] += b["masse_kg"] * k["co2"]
        g["materialien"].add(b["material"])
        tm = (b.get("plan") or {}).get("bedarf_termin")
        if tm:
            g["termin_frueh"] = min(filter(None, [g["termin_frueh"], tm]))
            g["termin_spaet"] = max(filter(None, [g["termin_spaet"], tm]))
        pos = dict(id=b["id"], name=b["name"], volumen_m3=b["volumen_m3"], masse_kg=b["masse_kg"], termin=tm)
        if b["kategorie"] == "Mauerwerk":
            pos["ziegel_stk"] = math.ceil(b["volumen_m3"] / ZIEGEL_VOL * (1 + BRUCH))
            pos["duennbettmoertel_kg"] = round(b["volumen_m3"] / 0.365 * 1.6, 1)
        g["positionen"].append(pos)
    out = []
    for g in gruppen.values():
        g["materialien"] = sorted(g["materialien"])
        for k in ("volumen_m3", "masse_kg", "co2_kg"):
            g[k] = round(g[k], 2)
        if g["kategorie"] == "Mauerwerk":
            g["ziegel_stk"] = sum(p["ziegel_stk"] for p in g["positionen"])
            g["duennbettmoertel_kg"] = round(sum(p["duennbettmoertel_kg"] for p in g["positionen"]), 1)
        out.append(g)
    return sorted(out, key=lambda g: (g["termin_frueh"] or "", g["werk"]))


# ====================================================================== 1 Produktion
def s_produktion(ctx):
    rng = ctx.rng("produktion")
    werke = {}
    for b in ctx.bt.values():
        werke.setdefault(KAT[b["kategorie"]]["werk"], []).append(b)
    knoten = [dict(id=f"WERK:{w}", typ="Werk", name=w, schritt_idx=1) for w in werke]
    knoten.append(dict(id="PROJEKT:1", typ="Projekt", name="Demo-Haus (Projekt 1)", schritt_idx=1))
    yield block(datetime.fromisoformat(ctx.p["start"]), knoten=knoten, text="Werke angelegt")
    auftraege = []
    for w, liste in werke.items():
        liste.sort(key=lambda b: b["plan"]["bedarf_termin"])
        for i, b in enumerate(liste):
            k = KAT[b["kategorie"]]
            dauer = round(2 + b["volumen_m3"] * 3 + rng.uniform(0, 2), 1)
            fertig = datetime.fromisoformat(b["plan"]["bedarf_termin"]) - timedelta(days=1 + rng.randint(0, 2))
            fertig = fertig.replace(hour=14)
            auftraege.append((fertig, b, dauer, w, i))
    auftraege.sort(key=lambda x: x[0])
    for fertig, b, dauer, w, i in auftraege:
        k = KAT[b["kategorie"]]
        charge = f"{w[:3].upper()}-{fertig:%y%m%d}-{rng.randint(1, 9)}"
        pruef = {"Mauerwerk": "Druckfestigkeit 10 N/mm² ok", "Betonfertigteil": "C30/37 Würfel 39,2 N/mm² ok",
                 "Ortbeton": "Lieferschein-Konformität ok", "Stahlbau": "Schweißnaht-VT + Schichtdicke 120 µm ok",
                 "Holzbau": "Holzfeuchte 11 % ok", "Fenster/Türen": "Uw 0,9 W/m²K, Dichtheit ok"}.get(b["kategorie"], "Werkprüfung ok")
        pr = pz.erzeugen(b, rng)
        pruef = {"Betonfertigteil": "Würfeldruckprüfung", "Ortbeton": "Würfeldruckprüfung", "Stahlbau": "Schweißnaht-VT + Schichtdickenmessung",
                 "Holzbau": "Holzfeuchtemessung", "Mauerwerk": "Druckfestigkeit 10 N/mm² ok, Brandprotokoll"}.get(b["kategorie"], pruef)
        pruef = f"{pruef}: {pr['kurz']}" if pr["ok"] else f"auffällig – {pr['hinweis'] or pr['kurz']}"
        b["daten"] = dict(produktion=dict(werk=w, auftrag=f"FA-{b['nr']:04d}", charge=charge, datum=fmt(fertig), dauer_h=dauer,
                                          pruefung=pruef, prozess=pr, prozess_kurz=pr["kurz"], leistungserklaerung=f"DoP-{w[:3].upper()}-{b['kategorie'][:3].upper()}-2027",
                                          co2_kg=round(b["masse_kg"] * k["co2"] * pr.get("energie_faktor", 1.0), 1), inhaltsstoffe=INHALT.get(b["kategorie"], "keine deklarationspflichtigen"),
                                          kennzeichnung=None))
        # Kennzeichnung erst nach der Werkprüfung → das erste (wechselnde) Etikett enthält schon Werk, Charge, Prozesswert
        b["kennung"] = kennung_initial(b, ctx.v, fertig)
        b["daten"]["produktion"]["kennzeichnung"] = b["kennung"]["traeger"]
        po_drucken(b, "produktion", fertig)   # Punktraster offline: Grundraster mit Kerndaten im Werk
        info = lesen(ctx, "produktion", b, fertig, rng, "werk", True)
        b.update(phase="produziert", status=f"im Werk: {w}", zustand=100, aktiv=True)
        evs = [ereignis("produktion", b, fertig - timedelta(hours=dauer), "Produktionsauftrag",
                        f"Auftrag FA-{b['nr']:04d} aus IFC-Bedarf ({b['volumen_m3']} m³, Termin {b['plan']['bedarf_termin'][:10]})",
                        w, w, "commissioning", lesung_kurz(info), dict(dauer_h=dauer)),
               ereignis("produktion", b, fertig - timedelta(hours=1), "Prozessdaten erfasst" if pr["ok"] else "Prozessabweichung",
                        f"{pr['titel']}: {pr['kurz']}" + (f" – {pr['hinweis']}" if pr.get("hinweis") else ""), w, w, "inspecting", None,
                        {k2: v2 for k2, v2 in pr["werte"].items()}, "active" if pr["ok"] else "damaged"),
               ereignis("produktion", b, fertig, "Kennzeichnung angebracht",
                        f"{b['kennung']['traeger']}: {b['kennung']['code']}", w, w, "commissioning", lesung_kurz(info),
                        dict(charge=charge, co2_kg=b["daten"]["produktion"]["co2_kg"]), "active")]
        kenn = [kenn_neu(b, 1)]
        yield block(fertig, [b], evs, kenn, kanten=[dict(von=b["id"], rel="HERGESTELLT_IN", nach=f"WERK:{w}", schritt_idx=1),
                                                    dict(von=b["id"], rel="VERBAUT_IN", nach="PROJEKT:1", schritt_idx=1)],
                    text=f"{b['name']} produziert")


# ====================================================================== 2 Logistik
def s_logistik(ctx):
    rng = ctx.rng("logistik")
    touren = {}
    for b in sorted(ctx.bt.values(), key=lambda b: b["plan"]["bedarf_termin"]):
        w = b["daten"]["produktion"]["werk"]
        tag = b["plan"]["bedarf_termin"][:10]
        liste = touren.setdefault((w, tag), [[]])
        if liste[-1] and sum(x["masse_kg"] for x in liste[-1]) + b["masse_kg"] > 24000:
            liste.append([])
        liste[-1].append(b)
    nr = 0
    for (w, tag), lkws in sorted(touren.items(), key=lambda x: x[0][1]):
        for ladung in lkws:
            nr += 1
            k = KAT[ladung[0]["kategorie"]]
            ab = datetime.fromisoformat(tag).replace(hour=6) - timedelta(hours=math.ceil(k["km"] / 60))
            an = ab + timedelta(hours=k["km"] / 60 + rng.uniform(0.2, 1.2))
            lid = f"LS-{nr:04d}"
            sscc = f"3{kz.FIRMA}{nr:09d}"
            masse = sum(x["masse_kg"] for x in ladung)
            knoten = [dict(id=f"LIEFERUNG:{lid}", typ="Lieferung", name=f"{lid} {w}", schritt_idx=2)]
            evs, kenn, kanten = [], [], []
            for b in ladung:
                i1 = lesen(ctx, "logistik", b, ab, rng, "transport", True)
                if ctx.v == "dynamisch" and i1["gelesen"]:
                    alt = b["kennung"]
                    b["kennung"] = neues_etikett(b, ab, "logistik", alt)
                    kenn += [dict(code=alt["code"], bauteil_id=b["id"], version=alt["version"], gueltig=False, schritt_idx=2),
                             kenn_neu(b, 2)]
                lager = f"Lagerfläche {'ABC'[REIHENFOLGE.index(b['kategorie']) % 3]}-{rng.randint(1, 9)}"
                b["daten"]["logistik"] = dict(lieferung=lid, lieferschein=lid, sscc=sscc, abfahrt=fmt(ab), ankunft=fmt(an),
                                              km=k["km"], co2_transport_kg=round(masse / 1000 * k["km"] * 0.11 * b["masse_kg"] / max(masse, 1), 2),
                                              lagerplatz=lager)
                po_nachdruck(ctx, b, "logistik", ab, i1)
                i2 = lesen(ctx, "logistik", b, an, rng, "baustelle", rng.random() < ctx.p["netz_baustelle"])
                b.update(phase="geliefert", status=f"auf Baustelle, {lager}")
                evs += [ereignis("logistik", b, ab, "Verladen", f"Lieferung {lid} (SSCC {sscc}) ab {w}", w, w, "shipping",
                                 lesung_kurz(i1), dict(masse_ladung_kg=round(masse)), "in_transit"),
                        ereignis("logistik", b, an, "Wareneingang", f"Torkontrolle Baustelle – {i2['methode']} ({i2['quelle']}), {lager}",
                                 "Bauleitung", "Baustelle Demo-Haus", "receiving", lesung_kurz(i2), dict(lagerplatz=lager), "in_progress")]
                kanten.append(dict(von=b["id"], rel="GELIEFERT_MIT", nach=f"LIEFERUNG:{lid}", schritt_idx=2))
            yield block(an, ladung, evs, kenn, knoten, kanten, text=f"{lid}: {len(ladung)} Bauteile von {w}")


# ====================================================================== 3 Einbau + Übergabe
def s_einbau(ctx):
    rng = ctx.rng("einbau")
    t_ende = None
    for b in sorted(ctx.bt.values(), key=lambda b: b["plan"]["reihenfolge"]):
        t = datetime.fromisoformat(b["plan"]["soll_einbau"]) + timedelta(hours=rng.choice([0, 0, 0, 2, 8]))
        online = rng.random() < ctx.p["netz_baustelle"]
        info = lesen(ctx, "einbau", b, t, rng, "baustelle", online)
        kenn = []
        verdeckt = KAT[b["kategorie"]]["verdeckt"]
        if ctx.v == "dynamisch" and info["gelesen"] and not verdeckt:
            alt = b["kennung"]
            b["daten"].setdefault("einbau", {})
            b["daten"]["einbau"].update(datum=fmt(t), gewerk=b["plan"]["gewerk"])
            b["kennung"] = neues_etikett(b, t, "einbau", alt)
            kenn = [dict(code=alt["code"], bauteil_id=b["id"], version=alt["version"], gueltig=False, schritt_idx=3),
                    kenn_neu(b, 3)]
            info["methode"] = "QR-Scan + Neudruck"
        n_gleich = len(b.get("gleichteile") or [])
        if info["gelesen"] or not n_gleich:
            b["lage_bestaetigt"] = True
            lage_txt = "eindeutig per Kennung" if n_gleich else "eindeutig (Unikat)"
        else:
            b["lage_bestaetigt"] = False
            if rng.random() < n_gleich / (n_gleich + 1):
                b["vertauscht_mit"] = rng.choice(b["gleichteile"])
                lage_txt = f"nicht bestätigt – vertauscht mit {b['vertauscht_mit']} ({n_gleich} typgleiche Teile)"
            else:
                lage_txt = f"nicht bestätigt – zufällig richtig ({n_gleich} typgleiche Teile)"
        abw = round(abs(rng.gauss(0, 4)), 1)
        verb, _ = VERBINDUNG[b["kategorie"]]
        b["daten"]["einbau"] = dict(datum=fmt(t), gewerk=b["plan"]["gewerk"], reihenfolge=b["plan"]["reihenfolge"],
                                    position=b["guid"], abweichung_mm=abw, verbindung=verb, verdeckt=verdeckt,
                                    abnahme="ok" if abw < 10 else "Mangel – nachgearbeitet", lage=b.get("lage"),
                                    zuordnung=lage_txt, gleichteile=n_gleich)
        po_nachdruck(ctx, b, "einbau", t, info)   # Druckkopf am Greifer / Monteur druckt vor dem Verdecken
        b.update(phase="eingebaut", status=f"eingebaut ({b['plan']['gewerk']})")
        ev = ereignis("einbau", b, t, "Einbau", f"{b['plan']['gewerk']}: eingebaut, Abweichung {abw} mm – Zuordnung {lage_txt} – {info['methode']} ({info['quelle']})",
                      b["plan"]["gewerk"], "Baustelle Demo-Haus", "installing", lesung_kurz(info), dict(abweichung_mm=abw), "in_progress")
        t_ende = max(t_ende or t, t)
        yield block(t, [b], [ev], kenn, text=f"{b['name']} eingebaut")
    # Ende Bauphase: Übergabe / Gebäudepass
    t_ueb = arbeitszeit(t_ende + timedelta(days=14), 1)
    evs, alle = [], []
    for b in ctx.bt.values():
        vorher = [b["info"].get(s, {}).get("vollstaendig", 0) for s in ("produktion", "logistik", "einbau")]
        bestaetigt = sum(1 for s in ("produktion", "logistik", "einbau") if b["info"].get(s, {}).get("gelesen"))
        b["daten"]["einbau"]["uebergabe"] = fmt(t_ueb)
        b["daten"]["einbau"]["gebaeudepass_vollstaendig"] = round(sum(vorher) / 3)
        b["daten"]["einbau"]["identitaet_bestaetigt"] = f"{bestaetigt}/3 Schritte per Kennung"
        b.update(phase="in_betrieb", status="übergeben, in Nutzung")
        evs.append(ereignis("einbau", b, t_ueb, "Übergabe (Ende Bauphase)",
                            f"Gebäudepass: {b['daten']['einbau']['gebaeudepass_vollstaendig']} % der Daten, Identität {bestaetigt}/3 per Kennung bestätigt",
                            "Bauherr", "Demo-Haus", "accepting", None, dict(vollstaendig=b["daten"]["einbau"]["gebaeudepass_vollstaendig"]), "active"))
        alle.append(b)
    yield block(t_ueb, alle, evs, text="Übergabe an Betreiber – Gebäudepass erstellt")


def uebergabe(ctx):
    ts = [b["daten"]["einbau"]["uebergabe"] for b in ctx.bt.values() if (b.get("daten") or {}).get("einbau", {}).get("uebergabe")]
    return datetime.fromisoformat(max(ts))


# ====================================================================== 4 Betrieb
def s_betrieb(ctx):
    rng = ctx.rng("betrieb")
    t0 = uebergabe(ctx)
    jahre = int(ctx.p["betrieb_jahre"])
    for b in ctx.bt.values():
        b["daten"]["betrieb"] = dict(beginn=fmt(t0), wartungen=0, schaeden=0, zustand=100, massnahmen=[])
    for j in range(1, jahre + 1):
        tj = t0 + timedelta(days=round(365.25 * j))
        geaendert, evs, kenn, knoten, kanten = {}, [], [], [], []
        for b in list(ctx.bt.values()):
            if not b.get("aktiv", True) or b.get("lebenszyklus", 1) != 1:
                continue
            k = KAT[b["kategorie"]]
            iv, massnahme, lebensdauer, alterung = k["wartung"]
            d = b["daten"]["betrieb"]
            d["zustand"] = round(max(0, d["zustand"] - alterung * rng.uniform(0.6, 1.4)), 1)
            if rng.random() < 0.012:
                d["schaeden"] += 1
                d["zustand"] = round(max(0, d["zustand"] - rng.uniform(8, 20)), 1)
                t = tj - timedelta(days=rng.randint(30, 300))
                info = lesen(ctx, "betrieb", b, t, rng, "betrieb", True)
                d["massnahmen"] = (d["massnahmen"] + [f"{t:%Y}: Schaden behoben"])[-6:]
                evs.append(ereignis("betrieb", b, t, "Schaden", f"Schaden gemeldet und repariert – Zustand {d['zustand']} % – {info['methode']}",
                                    "Facility Management", "Demo-Haus", "repairing", lesung_kurz(info), dict(zustand=d["zustand"]), "active"))
                geaendert[b["id"]] = b
            alter = round((tj - datetime.fromisoformat(d["beginn"])).days / 365.25)   # Alter des Exemplars (Ersatzteile jünger)
            if alter > 0 and alter % iv == 0:
                t = tj - timedelta(days=rng.randint(0, 200))
                info = lesen(ctx, "betrieb", b, t, rng, "betrieb", True)
                d["wartungen"] += 1
                d["letzte_wartung"] = fmt(t)
                d["zustand"] = round(min(100, d["zustand"] + (100 - d["zustand"]) * 0.4), 1)
                d["massnahmen"] = (d["massnahmen"] + [f"{t:%Y}: {massnahme}"])[-6:]
                po_nachdruck(ctx, b, "betrieb", t, info)
                if ctx.v == "dynamisch" and info["gelesen"] and not k["verdeckt"]:
                    alt = b["kennung"]
                    b["kennung"] = neues_etikett(b, t, "betrieb", alt)
                    kenn += [dict(code=alt["code"], bauteil_id=b["id"], version=alt["version"], gueltig=False, schritt_idx=4),
                             kenn_neu(b, 4)]
                evs.append(ereignis("betrieb", b, t, "Wartung", f"{massnahme} – Zustand {d['zustand']} % – {info['methode']} ({info['quelle']}, {info['vollstaendig']} %)",
                                    "Facility Management", "Demo-Haus", "inspecting", lesung_kurz(info), dict(zustand=d["zustand"]), "active"))
                geaendert[b["id"]] = b
            b["zustand"] = d["zustand"]
            if alter >= lebensdauer * rng.uniform(0.85, 1.15) and not b.get("ersetzt"):
                # Austausch: altes Bauteil geht direkt in den Kreislauf, neues bekommt eine eigene Kennung
                t = tj - timedelta(days=rng.randint(0, 120))
                wurzel = b.get("wurzel") or b["id"]
                n = 1 + sum(1 for x in ctx.bt if x.startswith(wurzel + "-E") and "-Z" not in x)
                neu = copy.deepcopy({k2: b[k2] for k2 in ("nr", "guid", "ifc_klasse", "name", "typ", "material", "kategorie", "geschoss",
                                                          "volumen_m3", "masse_kg", "abmessungen_m", "z_min", "schwerpunkt", "plan")})
                neu.update(id=f"{wurzel}-E{n}", wurzel=wurzel, nr=(b["nr"] % 100000) + 100000 * n, aktiv=True, phase="in_betrieb", status=f"Ersatz {t:%Y}",
                           zustand=100, lebenszyklus=1, vorgaenger=b["id"], schritt_idx=4, ifc_psets={})
                neu["kennung"] = kennung_initial(neu, ctx.v, t)
                neu["daten"] = dict(produktion=dict(werk=k["werk"], charge=f"ERS-{t:%y%m}", datum=fmt(t), pruefung="Werkprüfung ok",
                                                    leistungserklaerung=f"DoP-ERS-{t:%Y}", co2_kg=round(neu["masse_kg"] * k["co2"], 1),
                                                    inhaltsstoffe=INHALT.get(b["kategorie"], "keine"), kennzeichnung=neu["kennung"]["traeger"]),
                                    einbau=dict(datum=fmt(t), gewerk=b["plan"]["gewerk"], verbindung=VERBINDUNG[b["kategorie"]][0], position=b["guid"]),
                                    betrieb=dict(beginn=fmt(t), wartungen=0, schaeden=0, zustand=100, massnahmen=[]))
                neu["info"] = {}
                po_drucken(neu, "produktion", t)
                b.update(aktiv=False, ersetzt=True, phase="ausgetauscht", status=f"ausgetauscht {t:%Y} (Lebensdauer)", nachfolger=neu["id"])
                b["daten"]["rueckbau"] = dict(jahr=t.year, demontage="Austausch", zustand_bewertung=d["zustand"],
                                              verwertung="Recycling", ziel=k["recycling"], masse_kg=b["masse_kg"])
                ctx.bt[neu["id"]] = neu
                kenn.append(kenn_neu(neu, 4))
                if b.get("kennung", {}).get("code"):
                    kenn.append(dict(code=b["kennung"]["code"], bauteil_id=b["id"], version=b["kennung"].get("version", 1), gueltig=False, schritt_idx=4))
                mid = f"MATERIAL:{k['recycling']}"
                knoten.append(dict(id=mid, typ="Material", name=k["recycling"], schritt_idx=4))
                kanten += [dict(von=b["id"], rel="ERSETZT_DURCH", nach=neu["id"], schritt_idx=4),
                           dict(von=b["id"], rel="RECYCELT_ZU", nach=mid, schritt_idx=4),
                           dict(von=neu["id"], rel="VERBAUT_IN", nach="PROJEKT:1", schritt_idx=4)]
                evs += [ereignis("betrieb", b, t, "Austausch (ausgebaut)", f"Lebensdauer erreicht – ersetzt durch {neu['id']}, Verwertung: {k['recycling']}",
                                 "Facility Management", "Demo-Haus", "removing", None, dict(nachfolger=neu["id"]), "inactive"),
                        ereignis("betrieb", neu, t, "Austausch (eingebaut)", f"Ersatzteil für {b['id']} eingebaut, neue Kennung {neu['kennung']['code']}",
                                 "Facility Management", "Demo-Haus", "installing", None, dict(vorgaenger=b["id"]), "active")]
                geaendert[b["id"]] = b
                geaendert[neu["id"]] = neu
        yield block(tj, geaendert.values(), evs, kenn, knoten, kanten, text=f"Betriebsjahr {j}")


# ====================================================================== 5 Rückbau
def s_rueckbau(ctx):
    rng = ctx.rng("rueckbau")
    t0 = uebergabe(ctx)
    t = (t0 + timedelta(days=round(365.25 * int(ctx.p["betrieb_jahre"])) + 30)).replace(hour=7)
    kats = ctx.p.get("rueckbau_kategorien") or list(KAT)
    db = bool(ctx.p.get("db_beim_rueckbau", True))
    aktive = [b for b in ctx.bt.values() if b.get("aktiv", True) and b.get("lebenszyklus", 1) == 1]
    for b in sorted(aktive, key=lambda b: (-REIHENFOLGE.index(b["kategorie"]) if b["kategorie"] in REIHENFOLGE else 0, -b["z_min"])):
        if b["kategorie"] not in kats:
            b.update(status="verbleibt im Bestand (nicht ausgewählt)")
            b.setdefault("daten", {}).setdefault("rueckbau", {})
            b["daten"]["rueckbau"] = dict(verwertung="verbleibt")
            yield block(t, [b], [], text=f"{b['name']} verbleibt")
            continue
        k = KAT[b["kategorie"]]
        info = lesen(ctx, "rueckbau", b, t, rng, "rueckbau", db)
        verb, loesbar = VERBINDUNG[b["kategorie"]]
        zustand = b.get("zustand", 100)
        bewertung = round(max(0, zustand - rng.uniform(0, 8)), 1)
        gruende = []
        if k["potenzial"] in ("niedrig", "keine"):
            gruende.append(f"Wiederverwendungspotenzial {k['potenzial']}")
        if not loesbar:
            gruende.append(f"Verbindung nicht lösbar ({verb})")
        if bewertung < ctx.p["zustand_min"]:
            gruende.append(f"Zustand {bewertung} % < {ctx.p['zustand_min']} %")
        if info["vollstaendig"] < float(ctx.p.get("nachweis_min", 60)):
            gruende.append(f"Nachweise fehlen ({info['vollstaendig']} % der Daten, nötig {float(ctx.p.get('nachweis_min', 60)):.0f} %)")
        if not gruende:
            verwertung, ziel = "Wiederverwendung", "Bauteilbörse → Projekt 2"
        elif k["potenzial"] == "keine" or "Deponie" in k["recycling"]:
            verwertung, ziel = "Beseitigung", k["recycling"]
        else:
            verwertung, ziel = "Recycling", k["recycling"]
        dauer_h = round(EINBAU_H.get(b["kategorie"], 4) * (0.6 if loesbar else 0.4), 1)
        b["daten"]["rueckbau"] = dict(jahr=t.year, demontage="zerstörungsfrei" if loesbar else "abbrechen/trennen", dauer_h=dauer_h,
                                      zustand_bewertung=bewertung, schadstoffe_geprueft=b["daten"]["produktion"].get("inhaltsstoffe") if info["quelle"] in ("Datenbank", "Modell (manuell)") else "Probe nötig",
                                      verwertung=verwertung, ziel=ziel, gruende=gruende, masse_kg=b["masse_kg"])
        b.update(phase="rueckgebaut", status=f"rückgebaut → {verwertung}", aktiv=False)
        kenn = []
        if verwertung == "Wiederverwendung":
            po_nachdruck(ctx, b, "rueckbau", t, info)
        if ctx.v == "dynamisch" and verwertung == "Wiederverwendung":
            alt = b["kennung"]
            b["kennung"] = neues_etikett(b, t, "rueckbau", alt)
            kenn = [dict(code=alt["code"], bauteil_id=b["id"], version=alt["version"], gueltig=False, schritt_idx=5),
                    kenn_neu(b, 5)]
        ev = ereignis("rueckbau", b, t, "Rückbau", f"{b['daten']['rueckbau']['demontage']} – {verwertung}"
                      f"{' (' + '; '.join(gruende) + ')' if gruende else ''} – {info['methode']}, {info['vollstaendig']} % Daten",
                      "Rückbauunternehmen", "Demo-Haus", "decommissioning", lesung_kurz(info), dict(verwertung=verwertung, zustand=bewertung), "inactive")
        yield block(t, [b], [ev], kenn, text=f"{b['name']}: {verwertung}")
        t = arbeitszeit(t, dauer_h)


# ====================================================================== 6 Wiederverwendung / Kreislauf
def s_wiederverwendung(ctx):
    rng = ctx.rng("wiederverwendung")
    ts = [datetime.fromisoformat(b["info"]["rueckbau"]["zeit"]) for b in ctx.bt.values() if (b.get("info") or {}).get("rueckbau")]
    t = (max(ts) if ts else datetime.fromisoformat(ctx.p["start"])) + timedelta(days=60)
    yield block(t, knoten=[dict(id="PROJEKT:2", typ="Projekt", name="Zweitnutzung: Kita Sonnenhof (Projekt 2)", schritt_idx=6)], text="Projekt 2")
    for b in sorted(list(ctx.bt.values()), key=lambda b: b["id"]):
        rb = (b.get("daten") or {}).get("rueckbau")
        if not rb or rb.get("verwertung") in (None, "verbleibt") or b.get("lebenszyklus", 1) != 1:
            continue
        k = KAT[b["kategorie"]]
        if rb["verwertung"] != "Wiederverwendung" or b.get("ersetzt"):
            mid = f"MATERIAL:{rb['ziel']}"
            b["daten"]["wiederverwendung"] = dict(art=rb["verwertung"], material=rb["ziel"], menge_kg=b["masse_kg"])
            b.update(phase="recycelt" if rb["verwertung"] == "Recycling" else "beseitigt")
            ev = ereignis("wiederverwendung", b, t, rb["verwertung"], f"{b['masse_kg']:.0f} kg → {rb['ziel']}", "Recyclingbetrieb",
                          "Aufbereitungsanlage", "destroying" if rb["verwertung"] == "Beseitigung" else "recycling", None,
                          dict(menge_kg=b["masse_kg"]), "destroyed" if rb["verwertung"] == "Beseitigung" else "recycled")
            yield block(t, [b], [ev], knoten=[dict(id=mid, typ="Material", name=rb["ziel"], schritt_idx=6)],
                        kanten=[dict(von=b["id"], rel="RECYCELT_ZU", nach=mid, schritt_idx=6)], text=f"{b['name']} → {rb['ziel']}")
            t += timedelta(hours=2)
            continue
        info = lesen(ctx, "wiederverwendung", b, t, rng, "werk", True)
        voll = info["vollstaendig"]
        pr_ok = (b["daten"]["produktion"].get("prozess") or {}).get("ok", True)
        if voll >= 85 and pr_ok:
            requal, dauer, bestanden = "Dokumentenabgleich + Sichtprüfung (Prozessdaten liegen vor)", 2, True
        elif voll >= 85:
            requal, dauer, bestanden = "Gezielte Prüfung (Prozessabweichung in der Produktion dokumentiert)", 6, rng.random() < 0.85
        else:
            requal, dauer, bestanden = "Probenahme + Labor (Nachweise unvollständig)", 16, rng.random() < 0.75
        t = arbeitszeit(t, dauer)
        if not bestanden:
            b["daten"]["wiederverwendung"] = dict(art="Recycling (Requalifizierung nicht bestanden)", requalifizierung=requal, material=k["recycling"])
            b.update(phase="recycelt")
            mid = f"MATERIAL:{k['recycling']}"
            ev = ereignis("wiederverwendung", b, t, "Requalifizierung nicht bestanden", f"{requal} – Recycling: {k['recycling']}",
                          "Prüfstelle", "Aufbereitung", "inspecting", lesung_kurz(info), {}, "recycled")
            yield block(t, [b], [ev], knoten=[dict(id=mid, typ="Material", name=k["recycling"], schritt_idx=6)],
                        kanten=[dict(von=b["id"], rel="RECYCELT_ZU", nach=mid, schritt_idx=6)], text=f"{b['name']}: Recycling")
            continue
        neu = copy.deepcopy({x: b[x] for x in ("nr", "guid", "ifc_klasse", "name", "typ", "material", "kategorie", "volumen_m3", "masse_kg",
                                               "abmessungen_m", "z_min", "schwerpunkt")})
        neu.update(id=f"{b['id']}-Z2", lebenszyklus=2, vorgaenger=b["id"], aktiv=True, phase="wiederverwendet",
                   status="eingebaut in Projekt 2", zustand=b["daten"]["rueckbau"]["zustand_bewertung"], schritt_idx=6, ifc_psets={},
                   geschoss="Projekt 2", info={})
        neu["daten"] = dict(produktion=dict(b["daten"]["produktion"], herkunft=f"Wiederverwendung aus {b['id']} (Demo-Haus)"),
                            wiederverwendung=dict(projekt="Kita Sonnenhof (Projekt 2)", requalifizierung=requal, datum=fmt(t),
                                                  vorleben_jahre=int(ctx.p["betrieb_jahre"]), eingesparte_co2_kg=b["daten"]["produktion"]["co2_kg"]))
        kenn = []
        if ctx.v == "dynamisch":
            neu["kennung"] = neues_etikett(neu, t, "wiederverwendung", b["kennung"])
            kenn = [dict(code=b["kennung"]["code"], bauteil_id=b["id"], version=b["kennung"]["version"], gueltig=False, schritt_idx=6),
                    kenn_neu(neu, 6)]
            ktext = f"neues Etikett {neu['kennung']['code']}"
        else:
            # dauerhafte Kennung: derselbe Code zeigt ab jetzt auf das zweite Leben
            neu["kennung"] = dict(b["kennung"], lebenszyklus=2)
            kenn = [dict(code=b["kennung"]["code"], bauteil_id=neu["id"], version=b["kennung"].get("version", 1), gueltig=True, schritt_idx=6)]
            ktext = f"Kennung {b['kennung']['code']} bleibt – zeigt jetzt auf {neu['id']}"
        b["daten"]["wiederverwendung"] = dict(art="Wiederverwendung", neues_bauteil=neu["id"], projekt="Kita Sonnenhof (Projekt 2)",
                                              requalifizierung=requal, datum=fmt(t))
        b.update(phase="wiederverwendet", nachfolger=neu["id"])
        ctx.bt[neu["id"]] = neu
        evs = [ereignis("wiederverwendung", b, t, "Requalifizierung", f"{requal} – bestanden ({voll} % Daten vorhanden)", "Prüfstelle",
                        "Bauteilbörse", "inspecting", lesung_kurz(info), dict(vollstaendig=voll), "active"),
               ereignis("wiederverwendung", neu, t, "Zweites Leben", f"in Projekt 2 eingebaut – {ktext}", "GU Projekt 2", "Kita Sonnenhof",
                        "installing", None, dict(vorgaenger=b["id"]), "active")]
        yield block(t, [b, neu], evs, kenn,
                    kanten=[dict(von=b["id"], rel="WIEDERVERWENDET_ALS", nach=neu["id"], schritt_idx=6),
                            dict(von=neu["id"], rel="VERBAUT_IN", nach="PROJEKT:2", schritt_idx=6),
                            dict(von=neu["id"], rel="HERGESTELLT_IN", nach=f"WERK:{b['daten']['produktion']['werk']}", schritt_idx=6)],
                    text=f"{b['name']} → Projekt 2")


FUNKTIONEN = dict(produktion=s_produktion, logistik=s_logistik, einbau=s_einbau, betrieb=s_betrieb, rueckbau=s_rueckbau,
                  wiederverwendung=s_wiederverwendung)


# ====================================================================== Kennzahlen
def kpi(schritt, bauteile, ereignisse_n=0):
    infos = [b["info"][schritt] for b in bauteile if (b.get("info") or {}).get(schritt)]
    n = len(infos)
    out = dict(schritt=schritt, titel=TITEL[schritt], lesungen=n, ereignisse=ereignisse_n,
               identifiziert_pct=round(100 * sum(i["gelesen"] for i in infos) / n, 1) if n else None,
               vollstaendig_pct=round(sum(i["vollstaendig"] for i in infos) / n, 1) if n else None,
               aufwand_h=round(sum(i["dauer_s"] for i in infos) / 3600, 2),
               methoden={}, quellen={})
    for i in infos:
        out["methoden"][i["methode"]] = out["methoden"].get(i["methode"], 0) + 1
        out["quellen"][i["quelle"]] = out["quellen"].get(i["quelle"], 0) + 1
    if schritt == "produktion":
        out.update(masse_t=round(sum(b["masse_kg"] for b in bauteile if b.get("lebenszyklus", 1) == 1 and not b.get("vorgaenger")) / 1000, 2),
                   co2_t=round(sum((b.get("daten") or {}).get("produktion", {}).get("co2_kg", 0) for b in bauteile if not b.get("vorgaenger")) / 1000, 2))
    if schritt == "einbau":
        g = [b["daten"]["einbau"].get("gebaeudepass_vollstaendig") for b in bauteile if (b.get("daten") or {}).get("einbau", {}).get("gebaeudepass_vollstaendig") is not None]
        out["gebaeudepass_pct"] = round(sum(g) / len(g), 1) if g else None
        gl = [b for b in bauteile if b.get("gleichteile") and b.get("lebenszyklus", 1) == 1 and (b.get("daten") or {}).get("einbau", {}).get("zuordnung")]
        out["gleichteile"] = len(gl)
        out["lage_bestaetigt"] = sum(1 for b in gl if b["daten"]["einbau"]["zuordnung"].startswith("eindeutig"))
        out["vertauscht"] = sum(1 for b in gl if "vertauscht" in b["daten"]["einbau"]["zuordnung"])
    if schritt == "betrieb":
        out.update(wartungen=sum((b.get("daten") or {}).get("betrieb", {}).get("wartungen", 0) for b in bauteile),
                   schaeden=sum((b.get("daten") or {}).get("betrieb", {}).get("schaeden", 0) for b in bauteile),
                   austausch=sum(1 for b in bauteile if b.get("ersetzt")))
    if schritt in ("rueckbau", "wiederverwendung"):
        mass = {}
        for b in bauteile:
            v = (b.get("daten") or {}).get("rueckbau", {}).get("verwertung")
            if v and v != "verbleibt" and b.get("lebenszyklus", 1) == 1:
                mass[v] = mass.get(v, 0) + b["masse_kg"]
        ges = sum(mass.values()) or 1
        out["verwertung_kg"] = {k: round(v) for k, v in mass.items()}
        out["wiederverwendung_pct"] = round(100 * mass.get("Wiederverwendung", 0) / ges, 1)
        gruende = {}
        for b in bauteile:
            for g in (b.get("daten") or {}).get("rueckbau", {}).get("gruende", []) or []:
                key = g.split(" (")[0].split(" ")[0] if g.startswith("Zustand") else g.split(" (")[0]
                gruende[key] = gruende.get(key, 0) + 1
        out["hinderungsgruende"] = gruende
    if schritt == "wiederverwendung":
        out["zweites_leben"] = sum(1 for b in bauteile if b.get("lebenszyklus") == 2)
        out["co2_eingespart_t"] = round(sum((b.get("daten") or {}).get("wiederverwendung", {}).get("eingesparte_co2_kg", 0) for b in bauteile) / 1000, 2)
    return out


def vergleich(bauteile_basis, param):
    """Alle drei Varianten (QR fest, Punktraster online, Punktraster offline) komplett im Speicher durchrechnen (ohne DB, ohne Live) – für die Vergleichstabelle."""
    out = {}
    for v in ("fest", "punktcode", "punktoffline"):
        for db in (True, False):
            ctx = Ctx(v, dict(param, db_beim_rueckbau=db), copy.deepcopy(bauteile_basis))
            kpis, etiketten = {}, 0
            for s, _ in SCHRITTE:
                ne = 0
                for bl in FUNKTIONEN[s](ctx):
                    ne += len(bl["ereignisse"])
                    etiketten += sum(1 for k in bl["kennungen"] if k.get("gueltig"))
                kpis[s] = kpi(s, list(ctx.bt.values()), ne)
            eintrag = dict(variante=v, db_beim_rueckbau=db, kpis=kpis, etiketten=etiketten)
            if v == "punktoffline":
                ks = [b["kennung"] for b in ctx.bt.values() if (b.get("kennung") or {}).get("variante") == "punktoffline"]
                eintrag["raster"] = dict(nachdrucke=sum(max(0, len(k.get("zonen_gedruckt", [])) - 1) for k in ks),
                                         zonen_mittel=round(sum(len(k.get("zonen_gedruckt", [])) for k in ks) / max(1, len(ks)), 1),
                                         bytes_mittel=round(sum(k.get("bytes", 0) for k in ks) / max(1, len(ks))),
                                         bytes_max=max([k.get("bytes", 0) for k in ks] or [0]),
                                         raster_voll=sum(1 for k in ks if k.get("voll")), kapazitaet_b=PO_KAPAZITAET_B)
            out[f"{v}|{'db' if db else 'ohne_db'}"] = eintrag
    return out
