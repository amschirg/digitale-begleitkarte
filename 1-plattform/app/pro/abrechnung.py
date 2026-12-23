"""PRO – Leistungsverzeichnis (LV), Nachträge und Abschlagsrechnung aus dem Zwilling.

Import:   GAEB DA XML (X83/X84/X86), CSV oder Excel (Spalten OZ, Kurztext, Menge, Einheit, EP)
Zuordnung: jede Position wird automatisch einer Mengenregel zugeordnet (z. B. „Mauerwerk 36,5 cm, m²“ →
           Wandfläche aller Steine mit 36,5 cm Dicke; „Sturz, Stk“ → Anzahl Stürze); sonst manuell in %.
Rechnung: Menge ist = Leistungsstand aus dem Zwilling (nur geprüfte Leistung oder alles verlegte),
          kumuliert, abzüglich bisheriger Abschläge, Sicherheitseinbehalt, MwSt → PDF + Excel.
Nachträge: werden erfasst (angeboten), vom Bauherrn beauftragt/abgelehnt; nur beauftragte werden abgerechnet.
"""
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS lv_pos(id INTEGER PRIMARY KEY AUTOINCREMENT, oz TEXT, kurztext TEXT, langtext TEXT, menge REAL,
  einheit TEXT, ep REAL, regel TEXT, quelle TEXT, nt_status TEXT, nt_begruendung TEXT, manuell_prozent REAL DEFAULT 0, sort INTEGER);
CREATE TABLE IF NOT EXISTS rechnungen(nr INTEGER PRIMARY KEY, datum TEXT, basis TEXT, positionen TEXT, kumuliert REAL,
  vorher REAL, netto REAL, einbehalt REAL, mwst REAL, brutto REAL, status TEXT, dateien TEXT);
"""
DONE = {"verlegt": ("sensorisch_bestaetigt", "extern_verifiziert", "abgenommen", "in_pruefung", "beschaedigt"),
        "geprueft": ("extern_verifiziert", "abgenommen", "in_pruefung", "beschaedigt")}
MWST, EINBEHALT = 0.19, 0.05
NT_STATUS = ["angeboten", "beauftragt", "abgelehnt"]


def _num(x):
    if x is None or x == "":
        return 0.0
    if isinstance(x, (int, float)):
        return float(x)
    x = str(x).strip().replace("€", "").replace(" ", "")
    if "," in x and "." in x:
        x = x.replace(".", "").replace(",", ".")
    elif "," in x:
        x = x.replace(",", ".")
    try:
        return float(x)
    except ValueError:
        return 0.0


def regel_erkennen(kurztext, einheit, langtext=""):
    t = f"{kurztext} {langtext}".lower()
    e = (einheit or "").lower().replace("²", "2").replace("³", "3")
    m = re.search(r"(\d{2,3}(?:[,.]\d)?)\s*cm", t) or re.search(r"d\s*=\s*(\d{3})\s*mm", t)
    dicke = None
    if m:
        v = float(m.group(1).replace(",", "."))
        dicke = v / 1000 if v > 100 else v / 100
    if any(k in t for k in ("mauerwerk", "ziegel", "planziegel", "wand")) and "sturz" not in t:
        if e in ("m2", "qm"):
            return {"art": "wandflaeche", "dicke_m": dicke}
        if e in ("m3", "cbm"):
            return {"art": "wandvolumen", "dicke_m": dicke}
        if e in ("st", "stk", "stück"):
            return {"art": "stueck", "kind": "ziegel", "dicke_m": dicke}
    if "sturz" in t and e in ("st", "stk", "stück"):
        return {"art": "stueck", "kind": "sturz", "dicke_m": dicke}
    if any(k in t for k in ("baustelleneinrichtung", "baustelle einrichten")) or e in ("psch", "pausch", "pauschal"):
        return {"art": "pauschal_fortschritt"}
    return {"art": "manuell"}


def regel_text(r):
    a = r.get("art")
    d = f" {r['dicke_m'] * 100:.1f} cm".replace(".", ",") if r.get("dicke_m") else ""
    return {"wandflaeche": f"Wandfläche Mauerwerk{d} (m²) aus Zwilling", "wandvolumen": f"Mauerwerksvolumen{d} (m³) aus Zwilling",
            "stueck": f"Anzahl {'Stürze' if r.get('kind') == 'sturz' else 'Steine'}{d} aus Zwilling",
            "pauschal_fortschritt": "Pauschal nach Gesamtfortschritt", "manuell": "manuell (Leistungsstand in %)"}.get(a, a)


class Abrechnung:
    def __init__(self, P):
        self.P = P
        P.db.conn.executescript(SCHEMA)
        P.db.conn.commit()
        self.dir = P.twin.data_dir / "rechnungen"
        self.dir.mkdir(exist_ok=True)

    # ------------------------------------------------------------------ Import
    def import_lv(self, filename, data: bytes):
        name = filename.lower()
        if name.endswith((".x83", ".x84", ".x86", ".x81", ".xml")):
            pos = self._gaeb(data)
        elif name.endswith((".xlsx", ".xlsm")):
            pos = self._xlsx(data)
        elif name.endswith((".csv", ".txt")):
            pos = self._csv(data)
        else:
            raise ValueError("Format nicht unterstützt (GAEB-XML .x83/.x84/.x86, .csv, .xlsx)")
        if not pos:
            raise ValueError("Keine Positionen gefunden")
        db = self.P.db
        db.x("DELETE FROM lv_pos WHERE quelle='LV'")
        for i, p in enumerate(pos):
            r = regel_erkennen(p["kurztext"], p["einheit"], p.get("langtext", ""))
            db.x("INSERT INTO lv_pos(oz,kurztext,langtext,menge,einheit,ep,regel,quelle,manuell_prozent,sort) VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (p["oz"], p["kurztext"], p.get("langtext", ""), p["menge"], p["einheit"], p["ep"], json.dumps(r), "LV", 0, i))
        db.set("lv_meta", {"datei": filename, "positionen": len(pos)})
        return len(pos)

    def _gaeb(self, data):
        root = ET.fromstring(data)
        strip = lambda t: t.split("}", 1)[-1]
        out = []

        def text_of(el):
            return " ".join(" ".join(x.itertext()).split() for x in el.iter() if strip(x.tag) in ("TextOutlTxt", "OutlineText")).strip() or \
                   " ".join(" ".join(el.itertext()).split())[:120]

        def walk(el, prefix):
            for ch in el:
                tag = strip(ch.tag)
                if tag == "BoQCtgy":
                    walk(ch, prefix + [ch.get("RNoPart", "")])
                elif tag == "Item":
                    oz = ".".join([p for p in prefix + [ch.get("RNoPart", "")] if p])
                    q = next((x.text for x in ch.iter() if strip(x.tag) == "Qty"), "0")
                    qu = next((x.text for x in ch.iter() if strip(x.tag) == "QU"), "")
                    up = next((x.text for x in ch.iter() if strip(x.tag) == "UP"), "0")
                    desc = next((x for x in ch.iter() if strip(x.tag) == "Description"), None)
                    kurz, lang = "", ""
                    if desc is not None:
                        ot = next((x for x in desc.iter() if strip(x.tag) == "OutlineText"), None)
                        dt = next((x for x in desc.iter() if strip(x.tag) == "DetailTxt"), None)
                        kurz = " ".join(" ".join(ot.itertext()).split()) if ot is not None else ""
                        lang = " ".join(" ".join(dt.itertext()).split()) if dt is not None else ""
                    out.append({"oz": oz, "kurztext": kurz or lang[:80], "langtext": lang, "menge": _num(q), "einheit": qu or "", "ep": _num(up)})
                else:
                    walk(ch, prefix)
        walk(root, [])
        return out

    def _rows_to_pos(self, rows):
        if not rows:
            return []
        head = [str(h or "").strip().lower() for h in rows[0]]

        def col(*names):
            for n in names:
                for i, h in enumerate(head):
                    if h.startswith(n):
                        return i
            return None
        ci = {k: col(*v) for k, v in {"oz": ("oz", "pos", "ordnungszahl"), "kurztext": ("kurztext", "text", "bezeichnung", "leistung"),
                                       "menge": ("menge", "lv-menge", "qty"), "einheit": ("einheit", "me", "unit"),
                                       "ep": ("ep", "einheitspreis", "preis")}.items()}
        if ci["kurztext"] is None or ci["menge"] is None:
            raise ValueError("Spalten „Kurztext“ und „Menge“ nicht gefunden")
        out = []
        for r in rows[1:]:
            if not r or all(c in (None, "") for c in r):
                continue
            g = lambda k: r[ci[k]] if ci[k] is not None and ci[k] < len(r) else ""
            if not str(g("kurztext")).strip():
                continue
            out.append({"oz": str(g("oz")).strip(), "kurztext": str(g("kurztext")).strip(), "menge": _num(g("menge")),
                        "einheit": str(g("einheit")).strip(), "ep": _num(g("ep"))})
        return out

    def _csv(self, data):
        txt = data.decode("utf-8-sig", errors="replace")
        dialect = csv.Sniffer().sniff(txt.split("\n")[0], delimiters=";,\t")
        return self._rows_to_pos(list(csv.reader(io.StringIO(txt), dialect)))

    def _xlsx(self, data):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        return self._rows_to_pos([list(r) for r in wb.active.iter_rows(values_only=True)])

    # ------------------------------------------------------------------ Mengen aus dem Zwilling
    def _mengen(self, regel, basis):
        db = self.P.db
        a = regel.get("art")
        rows = db.q("SELECT kind, dims, status FROM elements")
        if a == "pauschal_fortschritt":
            done = sum(1 for r in rows if r["status"] in DONE[basis])
            return len(rows), done, "Anteil"
        if a not in ("wandflaeche", "wandvolumen", "stueck"):
            return None, None, None
        soll = ist = 0.0
        for r in rows:
            l, t, h = json.loads(r["dims"])
            if regel.get("dicke_m") and abs(t - regel["dicke_m"]) > 0.006:
                continue
            if a == "stueck":
                if r["kind"] != ("sturz" if regel.get("kind") == "sturz" else "ziegel") and not (regel.get("kind") != "sturz" and r["kind"] == "ausgleich"):
                    continue
                v = 1
            elif r["kind"] == "sturz":
                continue
            else:
                v = (l + 0.002) * (h + 0.001) * (t if a == "wandvolumen" else 1)
            soll += v
            if r["status"] in DONE[basis]:
                ist += v
        return soll, ist, None

    def positionen(self, basis="geprueft"):
        out = []
        for p in self.P.db.q("SELECT * FROM lv_pos ORDER BY quelle, sort, id"):
            r = json.loads(p["regel"] or "{}")
            soll, ist, mode = self._mengen(r, basis)
            if mode == "Anteil":
                anteil = ist / soll if soll else 0
                menge_ist = round(p["menge"] * anteil, 3)
                modell = None
            elif soll is None:
                menge_ist = round(p["menge"] * (p["manuell_prozent"] or 0) / 100, 3)
                modell = None
            else:
                menge_ist = round(ist, 3)
                modell = round(soll, 3)
            abrechnen = p["quelle"] == "LV" or p["nt_status"] == "beauftragt"
            out.append({**p, "regel": r, "regel_text": regel_text(r), "menge_modell": modell, "menge_ist": menge_ist,
                        "betrag": round(menge_ist * p["ep"], 2) if abrechnen else 0.0, "abrechnen": abrechnen,
                        "lv_betrag": round(p["menge"] * p["ep"], 2)})
        return out

    def set_regel(self, pid, art=None, dicke_m=None, kind=None, manuell_prozent=None):
        p = self.P.db.one("SELECT * FROM lv_pos WHERE id=?", (pid,))
        if not p:
            raise ValueError("Position unbekannt")
        r = json.loads(p["regel"] or "{}")
        if art:
            r = {"art": art}
            if dicke_m:
                r["dicke_m"] = float(dicke_m)
            if kind:
                r["kind"] = kind
        self.P.db.x("UPDATE lv_pos SET regel=?, manuell_prozent=COALESCE(?, manuell_prozent) WHERE id=?",
                    (json.dumps(r), manuell_prozent, pid))

    # ------------------------------------------------------------------ Nachträge
    def nachtrag(self, kurztext, menge, einheit, ep, begruendung="", oz=None):
        n = self.P.db.one("SELECT COUNT(*) n FROM lv_pos WHERE quelle='NT'")["n"] + 1
        r = regel_erkennen(kurztext, einheit)
        cur = self.P.db.x("INSERT INTO lv_pos(oz,kurztext,langtext,menge,einheit,ep,regel,quelle,nt_status,nt_begruendung,manuell_prozent,sort) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (oz or f"NT-{n:02d}", kurztext, "", float(menge), einheit, float(ep),
                                                               json.dumps(r), "NT", "angeboten", begruendung, 0, 1000 + n))
        return cur.lastrowid

    def nachtrag_status(self, pid, status):
        if status not in NT_STATUS:
            raise ValueError("Status unbekannt")
        self.P.db.x("UPDATE lv_pos SET nt_status=? WHERE id=? AND quelle='NT'", (status, pid))

    # ------------------------------------------------------------------ Rechnung
    def rechnungen(self):
        rows = self.P.db.q("SELECT nr, datum, basis, kumuliert, vorher, netto, einbehalt, mwst, brutto, status, dateien FROM rechnungen ORDER BY nr")
        for r in rows:
            r["dateien"] = json.loads(r["dateien"] or "{}")
        return rows

    def vorschau(self, basis="geprueft"):
        pos = self.positionen(basis)
        kum = round(sum(p["betrag"] for p in pos), 2)
        vorher = round(sum(r["kumuliert"] for r in self.P.db.q("SELECT kumuliert FROM rechnungen ORDER BY nr DESC LIMIT 1")), 2)
        netto = round(kum - vorher, 2)
        einb = round(netto * EINBEHALT, 2)
        mwst = round((netto - einb) * MWST, 2)
        return {"positionen": pos, "kumuliert": kum, "vorher": vorher, "netto": netto, "einbehalt": einb, "mwst": mwst,
                "brutto": round(netto - einb + mwst, 2), "basis": basis, "lv_summe": round(sum(p["lv_betrag"] for p in pos if p["quelle"] == "LV"), 2),
                "nt_offen": round(sum(p["lv_betrag"] for p in pos if p["quelle"] == "NT" and p["nt_status"] == "angeboten"), 2)}

    def erstellen(self, basis="geprueft", user=None):
        v = self.vorschau(basis)
        if not v["positionen"]:
            raise ValueError("Erst ein LV hochladen")
        if v["netto"] <= 0:
            raise ValueError("Seit der letzten Abschlagsrechnung ist kein abrechenbarer Leistungszuwachs vorhanden")
        nr = (self.P.db.one("SELECT MAX(nr) n FROM rechnungen")["n"] or 0) + 1
        datum = self.P.clock.now().date().isoformat()
        files = {"pdf": self._pdf(nr, datum, v, user), "xlsx": self._xlsx_out(nr, datum, v)}
        self.P.db.x("INSERT INTO rechnungen VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (nr, datum, basis, json.dumps([{k: p[k] for k in ("oz", "kurztext", "menge", "einheit", "ep", "menge_ist", "betrag")} for p in v["positionen"]]),
                     v["kumuliert"], v["vorher"], v["netto"], v["einbehalt"], v["mwst"], v["brutto"], "erstellt", json.dumps(files)))
        return {"nr": nr, **{k: v[k] for k in ("kumuliert", "vorher", "netto", "einbehalt", "mwst", "brutto")}, "dateien": files}

    def freigeben(self, nr):
        self.P.db.x("UPDATE rechnungen SET status='geprüft / freigegeben' WHERE nr=?", (nr,))

    def _pdf(self, nr, datum, v, user):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        f = f"Abschlagsrechnung_{nr:02d}.pdf"
        doc = SimpleDocTemplate(str(self.dir / f), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm)
        st = getSampleStyleSheet()
        eur = lambda x: f"{x:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
        num = lambda x: f"{x:,.3f}".replace(",", "X").replace(".", ",").replace("X", ".")
        info = self.P.db.get("model_info") or {}
        el = [Paragraph(f"<b>{nr}. Abschlagsrechnung</b>", st["Title"]),
              Paragraph(f"Bauvorhaben: {info.get('source', '')} · Datum: {datum} · Leistungsstand: "
                        f"{'nur geprüfte Leistung (Scan/Prüfer)' if v['basis'] == 'geprueft' else 'alle verlegten Elemente'} "
                        f"laut Digitalem Zwilling", st["Normal"]),
              Paragraph(f"Auftragnehmer: Bau Mustermann GmbH · Auftraggeber: Bauherr (Beispiel) · erstellt von {user.get('name') if user else '-'}", st["Normal"]),
              Spacer(1, 6 * mm)]
        data = [["OZ", "Kurztext", "LV-Menge", "Einh.", "EP", "Menge ist", "Betrag kum."]]
        for p in v["positionen"]:
            txt = p["kurztext"][:60] + (" (Nachtrag – " + (p["nt_status"] or "") + ")" if p["quelle"] == "NT" else "")
            data.append([p["oz"], Paragraph(txt, st["BodyText"]), num(p["menge"]), p["einheit"], eur(p["ep"]), num(p["menge_ist"]),
                         eur(p["betrag"]) if p["abrechnen"] else "nicht beauftragt"])
        t = Table(data, colWidths=[16 * mm, 62 * mm, 20 * mm, 12 * mm, 20 * mm, 20 * mm, 25 * mm], repeatRows=1)
        t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF2F4")),
                               ("ALIGN", (2, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#B9C4C9"))]))
        el += [t, Spacer(1, 6 * mm)]
        sums = [["Leistung kumuliert (netto)", eur(v["kumuliert"])], ["abzüglich bisherige Abschlagsrechnungen", "- " + eur(v["vorher"])],
                ["Abschlag netto", eur(v["netto"])], [f"Sicherheitseinbehalt {int(EINBEHALT * 100)} %", "- " + eur(v["einbehalt"])],
                [f"zzgl. MwSt {int(MWST * 100)} %", eur(v["mwst"])], ["Zahlbetrag", eur(v["brutto"])]]
        s = Table(sums, colWidths=[100 * mm, 40 * mm], hAlign="RIGHT")
        s.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                               ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        el += [s, Spacer(1, 8 * mm), Paragraph("Mengen ermittelt aus dem Digitalen Zwilling (IFC + Begleitkarte). "
                                               "Prototyp – Beispielrechnung, keine rechtsverbindliche Rechnung.", st["Italic"])]
        doc.build(el)
        return f

    def _xlsx_out(self, nr, datum, v):
        import openpyxl
        from openpyxl.styles import Font
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"AR {nr}"
        ws.append([f"{nr}. Abschlagsrechnung", datum, f"Basis: {v['basis']}"])
        ws.append([])
        ws.append(["OZ", "Kurztext", "Quelle", "NT-Status", "LV-Menge", "Einheit", "EP", "Menge ist", "Betrag kum.", "Zuordnung"])
        for c in ws[3]:
            c.font = Font(bold=True)
        for p in v["positionen"]:
            ws.append([p["oz"], p["kurztext"], p["quelle"], p["nt_status"] or "", p["menge"], p["einheit"], p["ep"], p["menge_ist"],
                       f"=H{ws.max_row + 1}*G{ws.max_row + 1}" if p["abrechnen"] else 0, p["regel_text"]])
        last = ws.max_row
        ws.append([])
        ws.append(["", "Leistung kumuliert", "", "", "", "", "", "", f"=SUM(I4:I{last})"])
        k = ws.max_row
        ws.append(["", "bisherige Abschläge", "", "", "", "", "", "", v["vorher"]])
        ws.append(["", "Abschlag netto", "", "", "", "", "", "", f"=I{k}-I{k + 1}"])
        ws.append(["", f"Einbehalt {int(EINBEHALT * 100)} %", "", "", "", "", "", "", f"=-I{k + 2}*{EINBEHALT}"])
        ws.append(["", f"MwSt {int(MWST * 100)} %", "", "", "", "", "", "", f"=(I{k + 2}+I{k + 3})*{MWST}"])
        ws.append(["", "Zahlbetrag", "", "", "", "", "", "", f"=I{k + 2}+I{k + 3}+I{k + 4}"])
        ws.cell(row=ws.max_row, column=2).font = Font(bold=True)
        for col, w in zip("ABCDEFGHIJ", (9, 52, 7, 11, 10, 7, 10, 11, 13, 38)):
            ws.column_dimensions[col].width = w
        f = f"Abschlagsrechnung_{nr:02d}.xlsx"
        wb.save(self.dir / f)
        return f
