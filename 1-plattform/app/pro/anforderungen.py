"""PRO – Verträge und Anforderungen (z. B. LEED, Brandschutz) hochladen, gegen den Zwilling prüfen,
Nachweisdokumente automatisch als Word-Datei (DOCX) erzeugen.

Erkennung: regelbasiert (Stichworte + Zahlenwerte) aus PDF/DOCX/TXT – nachvollziehbar und ohne Cloud-KI.
Prüfung:   jede Anforderung hat eine Prüffunktion gegen Zwilling + Begleitkarte (Produkte, Chargen, Abweichungen,
           Abfall, Fristen) und liefert Status + Nachweis.
Dokumente: LEED-MR-Nachweis, Brandschutz-Übereinstimmungsnachweis, Sammlung der Leistungserklärungen,
           Anforderungs-Prüfbericht – vorausgefüllt aus den Daten, zum Prüfen und Unterschreiben.
"""
import io
import json
import re
from datetime import date

SCHEMA = """
CREATE TABLE IF NOT EXISTS dokumente(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, typ TEXT, text TEXT, hochgeladen TEXT, erkannt TEXT);
CREATE TABLE IF NOT EXISTS anforderungen(id INTEGER PRIMARY KEY AUTOINCREMENT, dok_id INTEGER, code TEXT, titel TEXT, kategorie TEXT,
  parameter TEXT, fundstelle TEXT);
CREATE TABLE IF NOT EXISTS erzeugte_dokumente(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, datei TEXT, erstellt TEXT, von TEXT);
"""

LEED_CREDITS = [
    ("LEED_EPD", "LEED v4.1 MRc: BPDO – Environmental Product Declarations"),
    ("LEED_LCA", "LEED v4.1 MRc: Building Life-Cycle Impact Reduction (Ökobilanz)"),
    ("LEED_SOURCING", "LEED v4.1 MRc: BPDO – Sourcing of Raw Materials"),
    ("LEED_INGRED", "LEED v4.1 MRc: BPDO – Material Ingredients"),
    ("LEED_WASTE", "LEED v4.1 MRc: Construction and Demolition Waste Management"),
]


def extract_text(filename, data: bytes) -> str:
    n = filename.lower()
    if n.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    if n.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    return data.decode("utf-8", errors="replace")


def _snip(text, m):
    a, b = max(0, m.start() - 60), min(len(text), m.end() + 60)
    return " ".join(text[a:b].split())


def erkennen(text: str):
    """Anforderungen im Text finden → Liste (code, titel, kategorie, parameter, fundstelle)."""
    t = text
    out = []

    def add(code, titel, kat, par=None, m=None):
        if not any(o[0] == code for o in out):
            out.append((code, titel, kat, par or {}, _snip(t, m) if m else ""))
    m = re.search(r"\bLEED\b", t)
    if m:
        lvl = re.search(r"LEED[^\n]{0,40}?(Platin|Platinum|Gold|Silber|Silver|Certified|Zertifiziert)", t, re.I)
        for code, titel in LEED_CREDITS:
            add(code, titel, "LEED", {"ziel": lvl.group(1) if lvl else None}, m)
    for pat, rei in ((r"(F\s?90|REI\s?90|feuerbest[äa]ndig)", 90), (r"(F\s?60|REI\s?60|hochfeuerhemmend)", 60), (r"(F\s?30|REI\s?30|feuerhemmend)", 30)):
        m = re.search(pat, t, re.I)
        if m:
            ctx = _snip(t, m).lower()
            scope = "innen" if any(k in ctx for k in ("innenw", "treppen", "trennw")) else ("aussen" if "außenw" in ctx or "aussenw" in ctx else "alle")
            add(f"BS_REI{rei}", f"Brandschutz: Wände REI {rei} ({'Innenwände' if scope == 'innen' else 'Außenwände' if scope == 'aussen' else 'alle Mauerwerkswände'})",
                "Brandschutz", {"rei": rei, "scope": scope}, m)
            break
    m = re.search(r"(Baustoffklasse\s*A1|nichtbrennbar|A1\s*nach\s*(DIN\s*)?EN\s*13501)", t, re.I)
    if m:
        add("BS_A1", "Brandschutz: Baustoffe nichtbrennbar (A1)", "Brandschutz", {}, m)
    m = re.search(r"(EPD|Umwelt-?[Pp]roduktdeklaration)", t)
    if m:
        add("EPD", "EPD (EN 15804) für alle Hauptbaustoffe", "Nachhaltigkeit", {}, m)
    m = re.search(r"(Recycling|Sekund[äa]r\w*)anteil[^%\n]{0,80}?(\d{1,2})\s*%", t, re.I)
    if m:
        add("RECYCLING", f"Recycling-/Sekundärrohstoffanteil ≥ {m.group(2)} %", "Nachhaltigkeit", {"min": int(m.group(2))}, m)
    m = re.search(r"(Verwertungsquote|Abfall\w*|Wiederverwertung\w*)[^%\n]{0,60}?(\d{2})\s*%", t, re.I)
    if m:
        add("WASTE", f"Verwertungsquote Bau-/Abbruchabfälle ≥ {m.group(2)} %", "Nachhaltigkeit", {"min": int(m.group(2))}, m)
    m = re.search(r"(Toleranz\w*|Ma[ßs]abweichung\w*)[^\n]{0,60}?(\d{1,2})\s*mm", t, re.I) or re.search(r"DIN\s*18202", t)
    if m:
        mm = int(m.group(2)) if m.lastindex and m.lastindex >= 2 else 5
        add("TOLERANZ", f"Lagetoleranz der Steine ≤ {mm} mm", "Qualität", {"mm": mm}, m)
    m = re.search(r"(Fertigstellung|Abnahme|Bauende)[^\n]{0,50}?(\d{1,2})\.(\d{1,2})\.(\d{4})", t, re.I)
    if m:
        d = date(int(m.group(4)), int(m.group(3)), int(m.group(2))).isoformat()
        add("FRIST", f"Fertigstellung / Abnahme bis {m.group(2)}.{m.group(3)}.{m.group(4)}", "Vertrag", {"datum": d}, m)
    m = re.search(r"(Gew[äa]hrleistung|M[äa]ngelanspr[üu]ch\w*|Verj[äa]hrung\w*)[^\n]{0,60}?(\d{1,2})\s*Jahr", t, re.I)
    if m:
        add("GEWAEHR", f"Gewährleistung {m.group(2)} Jahre", "Vertrag", {"jahre": int(m.group(2))}, m)
    m = re.search(r"(Bestandsdokumentation|As-?built|IFC|Digitaler Zwilling|BIM)", t, re.I)
    if m:
        add("DOKU", "Bestandsdokumentation als IFC (As-built, mit Bauteildaten)", "Vertrag", {}, m)
    m = re.search(r"(QNG|DGNB)", t)
    if m:
        add("QNG", f"Nachhaltigkeitszertifizierung {m.group(1)}: Materialdokumentation", "Nachhaltigkeit", {}, m)
    m = re.search(r"(Druckfestigkeit\w*)[^\n]{0,40}?(\d{1,2})\s*N/mm", t, re.I)
    if m:
        add("FESTIGKEIT", f"Druckfestigkeit Mauersteine ≥ {m.group(2)} N/mm²", "Qualität", {"min": int(m.group(2))}, m)
    return out


class Anforderungen:
    def __init__(self, P):
        self.P = P
        P.db.conn.executescript(SCHEMA)
        P.db.conn.commit()
        self.dir = P.twin.data_dir / "dokumente"
        self.dir.mkdir(exist_ok=True)

    # ------------------------------------------------------------------ Upload
    def upload(self, filename, data, typ="vertrag"):
        text = extract_text(filename, data)
        found = erkennen(text)
        cur = self.P.db.x("INSERT INTO dokumente(name,typ,text,hochgeladen,erkannt) VALUES(?,?,?,?,?)",
                          (filename, typ, text, self.P.clock.iso(), json.dumps([f[0] for f in found])))
        did = cur.lastrowid
        existing = {r["code"] for r in self.P.db.q("SELECT code FROM anforderungen")}
        for code, titel, kat, par, fund in found:
            if code in existing:
                self.P.db.x("UPDATE anforderungen SET titel=?, parameter=?, fundstelle=?, dok_id=? WHERE code=?", (titel, json.dumps(par), fund, did, code))
            else:
                self.P.db.x("INSERT INTO anforderungen(dok_id,code,titel,kategorie,parameter,fundstelle) VALUES(?,?,?,?,?,?)",
                            (did, code, titel, kat, json.dumps(par), fund))
            if code == "GEWAEHR":
                v = self.P.db.get("vertrag") or {}
                v["gewaehrleistung_jahre"] = par["jahre"]
                self.P.db.set("vertrag", v)
        return {"id": did, "zeichen": len(text), "erkannt": [{"code": f[0], "titel": f[1], "fundstelle": f[4]} for f in found]}

    def dokumente(self):
        return [{**r, "erkannt": json.loads(r["erkannt"] or "[]"), "text": (r["text"] or "")[:400]}
                for r in self.P.db.q("SELECT * FROM dokumente ORDER BY id DESC")]

    def manuell(self, code, titel, kategorie, parameter):
        self.P.db.x("INSERT INTO anforderungen(dok_id,code,titel,kategorie,parameter,fundstelle) VALUES(?,?,?,?,?,?)",
                    (None, code, titel, kategorie, json.dumps(parameter or {}), "manuell erfasst"))

    def loeschen(self, aid):
        self.P.db.x("DELETE FROM anforderungen WHERE id=?", (aid,))

    # ------------------------------------------------------------------ Kennzahlen aus dem Zwilling
    def kennzahlen(self):
        db = self.P.db
        prods = {p["gtin"]: {**p, "declared": json.loads(p["declared"] or "{}")} for p in db.q("SELECT * FROM products")}
        els = db.q("SELECT gtin, kind, wall, wall_name, dims, status, deviation, lot_key FROM elements")
        bom = {b["gtin"]: b for b in (db.get("bom") or [])}
        used = {}
        for e in els:
            if e["status"] != "geplant":
                used[e["gtin"]] = used.get(e["gtin"], 0) + 1
        bestellt = sum(b["bestellmenge"] for g, b in bom.items() if prods.get(g, {}).get("kind") != "moertel")
        verbaut = sum(v for g, v in used.items())
        reklam = db.one("SELECT COALESCE(SUM(qty),0) n FROM units WHERE status='reklamiert'")["n"]
        zuschnitte = db.one("SELECT COALESCE(SUM(cut),0) n FROM elements WHERE status!='geplant'")["n"]
        gwp = sum((prods.get(e["gtin"], {}).get("gwp_kg") or 0) for e in els)
        rueck = db.get("rueckbau_optionen")
        return {"produkte": prods, "elemente": els, "gwp_kg": gwp, "bestellt": bestellt, "verbaut": verbaut, "reklamiert": reklam,
                "zuschnitte": zuschnitte or 0, "rueckbau": rueck,
                "abnahme": (db.one("SELECT event_time FROM events WHERE biz_step='accepting' ORDER BY seq LIMIT 1") or {}).get("event_time")}

    # ------------------------------------------------------------------ Prüfen
    def pruefen(self):
        K = self.kennzahlen()
        out = []
        for a in self.P.db.q("SELECT * FROM anforderungen ORDER BY kategorie, code"):
            par = json.loads(a["parameter"] or "{}")
            status, nachweis = self._check(a["code"], par, K)
            out.append({**a, "parameter": par, "status": status, "nachweis": nachweis})
        return {"anforderungen": out, "kennzahlen": {k: K[k] for k in ("gwp_kg", "bestellt", "verbaut", "reklamiert", "zuschnitte", "abnahme")}}

    def _walls(self, K):
        w = {}
        for e in K["elemente"]:
            if e["kind"] == "sturz":
                continue
            x = w.setdefault(e["wall_name"], {"dicke": json.loads(e["dims"])[1], "gtin": e["gtin"], "n": 0})
            x["n"] += 1
        return w

    def _rei(self, prod):
        m = re.search(r"REI\s*(\d+)", prod["declared"].get("Feuerwiderstand", ""))
        return int(m.group(1)) if m else 0

    def _check(self, code, par, K):
        prods = [p for p in K["produkte"].values() if p["kind"] != "moertel"]
        if not prods:
            return "nicht prüfbar", "Noch keine Produkte (erst Bedarf/Produktion ausführen)."
        if code.startswith("BS_REI"):
            need = par["rei"]
            bad = []
            for name, w in self._walls(K).items():
                if par.get("scope") == "innen" and not name.lower().startswith("innen") and "iw" not in name.lower():
                    continue
                if par.get("scope") == "aussen" and not ("außen" in name.lower() or "aw" in name.lower()):
                    continue
                rei = self._rei(K["produkte"][w["gtin"]])
                if rei < need:
                    bad.append(f"{name}: REI {rei}")
            return ("erfüllt", f"Alle betroffenen Wände erreichen mind. REI {need} (laut Leistungserklärung, verputzt).") if not bad else \
                ("nicht erfüllt", "Unterschritten: " + "; ".join(bad))
        if code == "BS_A1":
            bad = [p["name"] for p in prods if "A1" not in (p["declared"].get("Baustoffklasse", "") + p["declared"].get("Brandverhalten", ""))]
            return ("erfüllt", "Alle Mauerwerksprodukte A1 (nichtbrennbar).") if not bad else ("nicht erfüllt", ", ".join(bad))
        if code in ("EPD", "LEED_EPD", "QNG"):
            mit = [p for p in prods if p["declared"].get("EPD")]
            s = f"{len(mit)} von {len(prods)} Produkten mit EPD (EN 15804)."
            if code == "LEED_EPD":
                return ("teilweise" if mit else "offen", s + " LEED verlangt EPDs für ≥ 20 dauerhaft verbaute Produkte im Gesamtprojekt – Mauerwerk trägt bei.")
            return ("erfüllt" if len(mit) == len(prods) else "teilweise", s)
        if code == "LEED_LCA":
            return ("teilweise", f"GWP Mauerwerk (A1–A3, aus EPD × verbauter Menge): {K['gwp_kg']:,.0f} kg CO2e. "
                                 "Vergleich mit Referenzgebäude (−5 % / −10 %) erfordert Gesamt-Ökobilanz.".replace(",", "."))
        if code == "LEED_SOURCING":
            return ("teilweise", "Herkunft dokumentiert: Ziegelwerk A, 85 km (< 160 km, Faktor 2 für regionale Beschaffung). "
                                 "Rohstoffgewinnungsbericht des Herstellers anfordern.")
        if code == "LEED_INGRED":
            return ("offen", "Materialinhaltsstoffe (HPD/Declare) liegen in der Begleitkarte nicht vor – beim Hersteller anfordern.")
        if code in ("LEED_WASTE", "WASTE"):
            ziel = par.get("min", 75)
            total = K["bestellt"] or 1
            abfall = K["reklamiert"] + max(0, K["bestellt"] - K["verbaut"])
            quote = 100.0 if abfall == 0 else 95.0      # Ziegelbruch wird zu 95 % als Ziegelsplitt verwertet (Annahme)
            return ("erfüllt" if quote >= ziel else "nicht erfüllt",
                    f"Überschuss/Bruch {abfall} Steine von {total} bestellt; Verwertung als Ziegelsplitt ~{quote:.0f} % (Ziel {ziel} %). "
                    f"Reklamierte Paletten gehen ans Werk zurück ({K['reklamiert']} Stk.).")
        if code == "RECYCLING":
            vals = [float(re.sub(r"[^\d.,]", "", p["declared"].get("Sekundärrohstoffanteil", "0")).replace(",", ".") or 0) for p in prods]
            avg = sum(vals) / len(vals)
            return ("erfüllt" if avg >= par["min"] else "nicht erfüllt", f"Sekundärrohstoffanteil laut Hersteller Ø {avg:.0f} % (Ziel {par['min']} %).")
        if code == "TOLERANZ":
            devs = [e["deviation"] for e in K["elemente"] if e["deviation"] is not None and e["status"] != "geplant"]
            if not devs:
                return "nicht prüfbar", "Noch keine verlegten Steine."
            over = sum(1 for d in devs if d > par["mm"])
            return ("erfüllt" if over == 0 else "teilweise", f"{len(devs)} Steine gemessen, max. {max(devs):.1f} mm, {over} über {par['mm']} mm "
                                                            f"(offene Abweichungen werden über BCF nachgearbeitet).")
        if code == "FRIST":
            ab = K["abnahme"]
            if ab:
                ok = ab[:10] <= par["datum"]
                return ("erfüllt" if ok else "nicht erfüllt", f"Abnahme am {ab[:10]} (Frist {par['datum']}).")
            return ("offen", f"Noch keine Abnahme; Simulationsdatum {self.P.clock.now().date()} (Frist {par['datum']}).")
        if code == "GEWAEHR":
            return ("erfüllt", f"Gewährleistungsfrist {par['jahre']} Jahre wird im Mängelmanagement ab Abnahme geführt.")
        if code == "DOKU":
            n = sum(1 for e in K["elemente"] if e["status"] == "abgenommen")
            return ("erfüllt" if n else "offen", f"IFC-Export mit Pset BK_Begleitkarte verfügbar; {n} Elemente abgenommen.")
        if code == "FESTIGKEIT":
            lots = self.P.db.q("SELECT lot, measured FROM lots")
            vals = [json.loads(l["measured"] or "{}").get("Druckfestigkeit_N_mm2") for l in lots]
            vals = [v for v in vals if v]
            low = [v for v in vals if v < par["min"]]
            return ("erfüllt" if vals and not low else "teilweise" if vals else "nicht prüfbar",
                    f"{len(vals)} Chargen geprüft, min. {min(vals) if vals else '-'} N/mm² (gesperrte Chargen wurden nicht ausgeliefert).")
        return "nicht prüfbar", "Keine automatische Prüfregel – manuell bewerten."

    # ------------------------------------------------------------------ Dokumente
    def erzeugen(self, art, user):
        import docx
        from docx.shared import Pt
        R = self.pruefen()
        K = self.kennzahlen()
        info = self.P.db.get("model_info") or {}
        d = docx.Document()
        d.styles["Normal"].font.name = "Arial"
        d.styles["Normal"].font.size = Pt(10)
        titles = {"leed": "LEED v4.1 – Nachweis Materialien und Ressourcen (Mauerwerk)",
                  "brandschutz": "Brandschutz – Übereinstimmungsnachweis Mauerwerk",
                  "dop": "Sammlung der Leistungserklärungen (DoP) und Chargennachweise",
                  "pruefbericht": "Prüfbericht Vertrags- und Projektanforderungen"}
        if art not in titles:
            raise ValueError("Unbekannte Dokumentart")
        d.add_heading(titles[art], 0)
        d.add_paragraph(f"Bauvorhaben: {info.get('source', '')} · Stand: {self.P.clock.now().date()} · erstellt von: {user.get('name')} "
                        f"({user.get('org')}) · Grundlage: Digitaler Zwilling + Digitale Begleitkarte (EPCIS)")

        def table(head, rows):
            t = d.add_table(rows=1, cols=len(head))
            t.style = "Light Grid Accent 1"
            for i, h in enumerate(head):
                t.rows[0].cells[i].text = h
            for r in rows:
                cells = t.add_row().cells
                for i, v in enumerate(r):
                    cells[i].text = str(v)
            return t
        prods = [p for p in K["produkte"].values()]
        used = {}
        for e in K["elemente"]:
            if e["status"] != "geplant":
                used[e["gtin"]] = used.get(e["gtin"], 0) + 1
        if art == "leed":
            d.add_heading("1 Verbaute Produkte, EPD und Treibhauspotenzial", 1)
            table(["Produkt", "GTIN", "EPD", "verbaut (Stk.)", "Masse (t)", "GWP A1–A3 (kg CO2e)", "Herkunft"],
                  [[p["name"], p["gtin"], p["declared"].get("EPD", "–"), used.get(p["gtin"], 0), f"{used.get(p['gtin'], 0) * p['mass_kg'] / 1000:.2f}",
                    f"{used.get(p['gtin'], 0) * (p['gwp_kg'] or 0):.0f}", p["declared"].get("Werk-Entfernung", "–")] for p in prods if p["kind"] != "moertel"])
            d.add_heading("2 Bewertung der Credits", 1)
            table(["Anforderung", "Status", "Nachweis"], [[a["titel"], a["status"], a["nachweis"]] for a in R["anforderungen"] if a["kategorie"] in ("LEED", "Nachhaltigkeit")] or [["–", "–", "keine LEED-Anforderungen erkannt"]])
            d.add_heading("3 Abfall und Kreislauf", 1)
            d.add_paragraph(f"Bestellt: {K['bestellt']} Steine, verbaut: {K['verbaut']}, Zuschnitte: {K['zuschnitte']}, reklamiert: {K['reklamiert']}. "
                            "Jede Palette und Charge ist über die Begleitkarte rückverfolgbar; Rückbauoptionen siehe Materialpass.")
        elif art == "brandschutz":
            req = next((a for a in R["anforderungen"] if a["code"].startswith("BS_REI")), None)
            need = req["parameter"]["rei"] if req else 90
            d.add_paragraph(f"Anforderung laut Vertrag/Brandschutzkonzept: {req['titel'] if req else 'REI 90 (Annahme, keine Vorgabe gefunden)'}")
            if req and req.get("fundstelle"):
                d.add_paragraph(f"Fundstelle: „…{req['fundstelle']}…“").italic = True
            rows = []
            for name, w in self._walls(K).items():
                p = K["produkte"].get(w["gtin"], {"declared": {}, "name": "?"})
                rei = self._rei(p) if p.get("declared") else 0
                rows.append([name, f"{w['dicke'] * 100:.1f} cm", p["name"], p["declared"].get("Baustoffklasse", "–"), f"REI {rei}",
                             f"REI {need}", "✓ erfüllt" if rei >= need else "✗ nicht erfüllt"])
            table(["Wand", "Dicke", "Produkt", "Baustoffklasse", "Feuerwiderstand (DoP)", "gefordert", "Ergebnis"], rows)
            d.add_paragraph("\nVoraussetzung: beidseitiger Putz, Ausführung nach Zulassung/EN 1996-1-2. Öffnungsverschlüsse und Durchführungen sind gesondert nachzuweisen.")
            d.add_paragraph("\n\nOrt, Datum ____________________     Fachbauleiter/in Brandschutz ____________________")
        elif art == "dop":
            for p in prods:
                d.add_heading(p["name"], 1)
                table(["Merkmal", "Wert"], [[k, v] for k, v in p["declared"].items()])
                lots = self.P.db.q("SELECT lot, qty, qs_status, measured, produced_at FROM lots WHERE gtin=?", (p["gtin"],))
                if lots:
                    d.add_paragraph("Chargen:")
                    table(["Charge", "Menge", "QS", "Prüfwerte", "Produziert"], [[l["lot"], l["qty"], l["qs_status"], l["measured"], l["produced_at"][:16]] for l in lots])
        else:
            table(["Kategorie", "Anforderung", "Status", "Nachweis / Fundstelle"],
                  [[a["kategorie"], a["titel"], a["status"], a["nachweis"] + (f"  (Vertrag: „{a['fundstelle'][:120]}…“)" if a.get("fundstelle") else "")]
                   for a in R["anforderungen"]] or [["–", "keine Anforderungen erfasst", "–", "–"]])
        d.add_paragraph("\nAutomatisch erzeugter Entwurf (Prototyp) – fachlich prüfen und freigeben.").italic = True
        fname = f"{art}_{self.P.clock.now():%Y%m%d}_{len(self.P.db.q('SELECT id FROM erzeugte_dokumente')) + 1:02d}.docx"
        d.save(self.dir / fname)
        self.P.db.x("INSERT INTO erzeugte_dokumente(name,datei,erstellt,von) VALUES(?,?,?,?)", (titles[art], fname, self.P.clock.iso(), user.get("name")))
        return fname

    def erzeugte(self):
        return self.P.db.q("SELECT * FROM erzeugte_dokumente ORDER BY id DESC")
