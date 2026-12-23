"""PRO v4 – Abrechnung je Firma: jede Firma rechnet ihre Leistung gegenüber ihrem Auftraggeber selbst ab.

Verträge entstehen automatisch aus dem Projekt (IFC + Gewerke-Katalog):
  Ziegelwerk → GU (Lieferung)            Mengen = gelieferte Stück laut Lieferscheinen/Begleitkarten
  RoboBau → GU (robotisches Verlegen)    Mengen = verlegte bzw. geprüfte Steine aus dem Zwilling
  Speditionen → GU (Transporte)          Mengen = Fahrten / Ladeeinheiten nach Aufmaß aus den Lieferungen
  Betonwerk → GU (Lieferung Transportbeton)
  Nachunternehmer → GU (liefern + montieren) Mengen (Stk/m²/m³/m) aus den IFC-Bauteilen mit Status montiert/geprüft
  Vermessung → GU (Prüfung je Bauabschnitt), Objektüberwachung → Bauherr (Honorar nach Leistungsstand)
Der Generalunternehmer rechnet wie bisher über das LV gegenüber dem Bauherrn ab (Kaufmännisch → Abschlagsrechnungen).

Automatisch:
  * Rechnung (Abschlag, bei 100 % Schlussrechnung) mit PDF, Excel und E-Rechnung (UBL-XML, an XRechnung angelehnt)
  * Nachtragsvorschläge aus den Begleitkarten: wetterbedingter Stillstand (Wetterpausen, Behinderungsanzeige § 6 VOB/B)
    und Mehrmengen > 110 % der Vertragsmenge (§ 2 Abs. 3 VOB/B)
  * optional „Autopilot“: nach jedem Prozessschritt Nachträge anbieten und fällige Rechnungen einreichen
Der Auftraggeber beauftragt/lehnt Nachträge ab und prüft, gibt frei oder weist Rechnungen zurück, bucht Zahlungen.
"""
import json
import math
import re
from xml.sax.saxutils import escape as xesc

from app.gewerke.catalog import BY_KEY as GW, GEWERKE

GU, BAUHERR = "Bau Mustermann GmbH", "Hausverwaltung Lech"
MWST = 0.19
DONE = {"verlegt": ("sensorisch_bestaetigt", "extern_verifiziert", "abgenommen", "in_pruefung", "beschaedigt"),
        "geprueft": ("extern_verifiziert", "abgenommen", "in_pruefung", "beschaedigt")}
GELIEFERT = ("auf_baustelle", "gelagert", "bereitgestellt", "verbaut", "leer", "in_pruefung")
# Einheitspreise (netto, Beispielwerte für den Prototyp) und Mengeneinheit je Bauteilart
EP = {"ziegel": (2.95, "Stk"), "ausgleich": (2.40, "Stk"), "sturz": (42.0, "Stk"), "moertel": (13.50, "Sack"),
      "ortbeton": (235.0, "m³"), "elementdecke": (72.0, "m²"), "treppe": (1950.0, "Stk"), "bsp": (158.0, "m²"),
      "fenster": (820.0, "Stk"), "tuer": (480.0, "Stk"), "daemmung": (64.0, "m²"), "putz": (52.0, "m²"),
      "lueftung": (88.0, "m"), "abwasser": (69.0, "m"), "trinkwasser": (58.0, "m"),
      "trockenbauwand": (58.0, "m²"), "unterdecke": (45.0, "m²"), "ft_stab": (980.0, "m³"),
      "stahlprofil": (4.20, "kg"), "stahlblech": (3.60, "kg"), "gelaender": (260.0, "m"), "bsh": (1250.0, "m³"), "bsp_element": (138.0, "m²"),
      "pfostenriegel": (690.0, "m²"), "isolierglas": (260.0, "m²"), "glasbruestung": (540.0, "m"), "ausbauteil": (350.0, "Stk"), "bodenbelag": (85.0, "m²")}
STILLSTAND = {"stahlbau": 190.0, "glas": 150.0, "ausbau": 60.0, "trockenbau": 70.0, "mauerwerk": 140.0, "fertigteile": 210.0, "holzbau": 165.0, "fenster": 85.0, "fassade": 95.0, "tga": 75.0, "beton": 120.0}
NT_STATUS = ("angeboten", "beauftragt", "abgelehnt")
RE_STATUS = ("eingereicht", "freigegeben", "bezahlt", "zurückgewiesen")

SCHEMA = """
CREATE TABLE IF NOT EXISTS fa_nachtraege(id INTEGER PRIMARY KEY AUTOINCREMENT, vertrag TEXT, nr TEXT, text TEXT, menge REAL,
  einheit TEXT, ep REAL, begruendung TEXT, art TEXT, bezug TEXT, status TEXT, datum TEXT, kommentar TEXT, von TEXT);
CREATE TABLE IF NOT EXISTS fa_rechnungen(id INTEGER PRIMARY KEY AUTOINCREMENT, vertrag TEXT, nr TEXT, art TEXT, datum TEXT,
  positionen TEXT, kumuliert REAL, vorher REAL, netto REAL, einbehalt REAL, mwst REAL, brutto REAL, status TEXT,
  kommentar TEXT, dateien TEXT, von TEXT);
"""


def _menge(kind, dims, vol=None):
    from app.gewerke.catalog import menge_fuer
    return menge_fuer(kind, dims, vol)[0]


def _kurz(name):
    return re.sub(r"[^A-Z]", "", "".join(w[0] for w in name.split() if w[:1].isupper()))[:3] or "FA"


class FirmenAbrechnung:
    def __init__(self, P):
        self.P = P
        P.db.conn.executescript(SCHEMA)
        P.db.conn.commit()
        self.dir = P.twin.data_dir / "rechnungen" / "firmen"
        self.dir.mkdir(parents=True, exist_ok=True)

    def reset(self):
        self.P.db.x("DELETE FROM fa_nachtraege")
        self.P.db.x("DELETE FROM fa_rechnungen")

    # ================================================================== Verträge aus dem Projekt
    def _els(self):
        return self.P.db.q("SELECT idx, kind, gtin, wall, dims, status, extra FROM elements")

    def _name(self, gtin):
        p = self.P.planned_products.get(gtin) or self.P.db.one("SELECT name FROM products WHERE gtin=?", (gtin,)) or {}
        return p.get("name", gtin)

    def vertraege(self):
        """Alle Verträge (ohne Mengen) – stabil, solange das Modell gleich bleibt."""
        if not self.P.db.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='fa_rechnungen'"):
            with self.P.db.lock:                      # nach dem Zurückholen eines älteren Zwischenstands
                self.P.db.conn.executescript(SCHEMA)
        if not self.P.db.get("model_info"):
            return []
        els = self._els()
        kinds = {e["kind"] for e in els}
        v = []
        if kinds & {"ziegel", "ausgleich", "sturz"}:
            v.append(dict(key="ziegelwerk", an="Ziegelwerk A GmbH", ag=GU, titel="Lieferung Mauerziegel, Stürze und Mörtel",
                          art="lieferung", gewerk="mauerwerk", einbehalt=0.05))
            v.append(dict(key="robobau", an="RoboBau Systems", ag=GU, titel="Robotisches Verlegen Mauerwerk (R1/R2)",
                          art="roboter", gewerk="mauerwerk", einbehalt=0.05))
            v.append(dict(key="vermessung", an="Vermessung Schmid", ag=GU, titel="Bauteilprüfung je Bauabschnitt (Scan + Protokoll)",
                          art="vermessung", gewerk=None, einbehalt=0.0))
        carriers = sorted({c.get("name") for c in (self.P.db.get("carriers") or {}).values() if (c.get("name") or "").startswith("Spedition")})
        for c in carriers or ["Spedition Huber", "Spedition Nord"]:
            v.append(dict(key="sped-" + c.split()[-1].lower(), an=c, ag=GU, titel="Transporte Werk → Baustelle (nach Aufmaß)",
                          art="spedition", gewerk=None, einbehalt=0.0))
        for G in GEWERKE:
            if not any(e["wall"] == f"gw:{G['key']}" for e in els):
                continue
            if G["montage_firma"] == GU:
                v.append(dict(key=f"gw-{G['key']}", an=G["werk"], ag=GU, titel=f"Lieferung {G['name']}", art="gw_lieferung",
                              gewerk=G["key"], einbehalt=0.05))
            else:
                v.append(dict(key=f"gw-{G['key']}", an=G["montage_firma"], ag=GU, titel=f"{G['name']} – liefern und montieren",
                              art="gw_montage", gewerk=G["key"], einbehalt=0.05))
        # Vorproduktion: Werkstoff-Produktionen liefern an die Werke/Betriebe der Gewerke
        from app.gewerke.produktion import PRODUKTIONEN
        paare = {}
        for e in els:
            if not (e["wall"] or "").startswith("gw:"):
                continue
            G = GW[e["wall"][3:]]
            for w, _ in self.P.gewerke.komponenten_je_bauteil(e):
                if PRODUKTIONEN[w]["werk"] != G["werk"]:
                    paare.setdefault((w, G["werk"]), set()).add(G["key"])
        for (w, an), gs in sorted(paare.items()):
            V = PRODUKTIONEN[w]
            slug = re.sub(r"[^a-z]", "", an.lower())[:12]
            v.append(dict(key=f"vp-{w}-{slug}", an=V["werk"], ag=an, titel=f"Lieferung {V['name']}", art="vorprodukt",
                          gewerk=None, werkstoff=w, gewerke=sorted(gs), einbehalt=0.0))
        v.append(dict(key="ou", an="Ingenieurbüro Objektüberwachung Lech", ag=BAUHERR, titel="Objektüberwachung (Leistungsphase 8)",
                      art="ou", gewerk=None, einbehalt=0.0))
        return v

    def vertrag(self, key):
        v = next((x for x in self.vertraege() if x["key"] == key), None)
        if not v:
            raise LookupError("Vertrag unbekannt")
        return v

    # ================================================================== Mengen aus Zwilling + Begleitkarten
    def positionen(self, v, basis="geprueft"):
        db, els = self.P.db, self._els()
        done = DONE[basis]
        pos = []

        def add(oz, text, einheit, ep, vm, ist, quelle):
            pos.append({"oz": oz, "text": text, "einheit": einheit, "ep": ep, "vm": None if vm is None else round(vm, 3),
                        "ist": round(ist, 3), "quelle": quelle})
        art = v["art"]
        if art == "lieferung":
            n = 0
            for gtin in sorted({e["gtin"] for e in els if e["kind"] in ("ziegel", "ausgleich", "sturz")}):
                kind = next(e["kind"] for e in els if e["gtin"] == gtin)
                vm = sum(1 for e in els if e["gtin"] == gtin)
                ist = db.one(f"SELECT COALESCE(SUM(qty),0) n FROM units WHERE gtin=? AND status IN ({','.join('?' * len(GELIEFERT))})",
                             (gtin, *GELIEFERT))["n"]
                n += 1
                add(f"01.{n:02d}", f"Liefern {self._name(gtin)}", EP[kind][1], EP[kind][0], vm, ist, "Lieferscheine / Warenannahme")
            m = next((g for g, p in self.P.planned_products.items() if p.get("kind") == "moertel"), None)
            if m:
                prod = db.one("SELECT COALESCE(SUM(qty),0) n FROM units WHERE gtin=?", (m,))["n"]
                ist = db.one(f"SELECT COALESCE(SUM(qty),0) n FROM units WHERE gtin=? AND status IN ({','.join('?' * len(GELIEFERT))})",
                             (m, *GELIEFERT))["n"]
                vm = prod or math.ceil(sum(1 for e in els if e["kind"] in ("ziegel", "ausgleich")) / 25)
                add(f"01.{n + 1:02d}", f"Liefern {self._name(m)}", "Sack", EP["moertel"][0], vm, ist, "Lieferscheine / Warenannahme")
        elif art == "roboter":
            st = [e for e in els if e["kind"] in ("ziegel", "ausgleich")]
            sz = [e for e in els if e["kind"] == "sturz"]
            add("01.01", "Planziegel robotisch versetzen inkl. Dünnbettmörtel auftragen", "Stk", 0.95, len(st),
                sum(1 for e in st if e["status"] in done), "Zwilling: verlegt/geprüft je Stein")
            add("01.02", "Stürze versetzen (Kran + Polier, Roboter assistiert)", "Stk", 28.0, len(sz),
                sum(1 for e in sz if e["status"] in done), "Zwilling: verlegt/geprüft je Sturz")
            tot = len(st) + len(sz)
            add("01.03", "Roboter an-/abtransportieren, einrichten, kalibrieren", "psch", 2400.0, 1,
                (sum(1 for e in st + sz if e["status"] in done) / tot) if tot else 0, "anteilig nach Leistungsstand")
        elif art == "vermessung":
            secs = self.P.bau.sections()
            add("01.01", "Prüfung je Bauabschnitt: Laserscan, Soll-Ist-Vergleich, Prüfprotokoll (BCF)", "Stk", 680.0, len(secs),
                sum(1 for s in secs if s.get("state") == "freigegeben"), "Abschnitte freigegeben")
        elif art == "spedition":
            carriers = self.P.db.get("carriers") or {}
            ls = [d for d, c in carriers.items() if c.get("name") == v["an"]]
            le = 0
            if ls:
                le = db.one(f"SELECT COUNT(*) n FROM units WHERE delivery IN ({','.join('?' * len(ls))}) AND status!='unterwegs'", tuple(ls))["n"]
            add("01.01", "Lkw-Fahrt Werk → Baustelle inkl. Be-/Entladen, digitaler Lieferschein", "Stk", 345.0, None, len(ls),
                "Lieferungen laut Begleitkarte")
            add("01.02", "Ladeeinheiten (Paletten/Elemente) handhaben, Ladungssicherung", "Stk", 4.50, None, le, "SSCC je Lieferung")
        elif art in ("gw_lieferung", "gw_montage"):
            g = v["gewerk"]
            mine = [e for e in els if e["wall"] == f"gw:{g}"]
            n = 0
            for gtin in sorted({e["gtin"] for e in mine}):
                es = [e for e in mine if e["gtin"] == gtin]
                kind = es[0]["kind"]
                ep, ein = EP.get(kind, (100.0, "Stk"))
                if kind == "tuer" and "Haustür" in self._name(gtin):
                    ep = 2600.0
                if art == "gw_lieferung":
                    ep *= 0.85
                vol = lambda e: json.loads(e["extra"] or "{}").get("vol")  # noqa: E731
                vm = sum(_menge(kind, json.loads(e["dims"]), vol(e)) for e in es)
                if art == "gw_lieferung":
                    ok = db.one(f"SELECT COUNT(*) n FROM units WHERE gtin=? AND status IN ({','.join('?' * len(GELIEFERT))})", (gtin, *GELIEFERT))["n"]
                    ist = vm if ok else 0
                    quelle = "Lieferschein / Warenannahme"
                else:
                    ist = sum(_menge(kind, json.loads(e["dims"]), vol(e)) for e in es if e["status"] in done)
                    quelle = "IFC-Bauteile " + ("geprüft/teilabgenommen" if basis == "geprueft" else "montiert")
                n += 1
                add(f"01.{n:02d}", ("Liefern " if art == "gw_lieferung" else "Liefern und montieren ") + self._name(gtin),
                    ein, round(ep, 2), vm, ist, quelle)
        elif art == "vorprodukt":
            from app.gewerke.produktion import PRODUKTIONEN
            V = PRODUKTIONEN[v["werkstoff"]]
            vm = sum(q for e in els if (e["wall"] or "")[3:] in v["gewerke"]
                     for w, q in self.P.gewerke.komponenten_je_bauteil(e) if w == v["werkstoff"])
            ist = sum(z["menge"] for z in (db.get("zulieferungen") or []) if z["werkstoff"] == v["werkstoff"] and z["an"] == v["ag"])
            add("01.01", f"Liefern {V['name']} frei Werk {v['ag']} (Zulieferscheine LZ-{V['praefix']})", V["einheit"], V["ep"], vm, ist,
                "Zulieferscheine / Wareneingang Werk")
        elif art == "ou":
            tot = len(els)
            fort = sum(1 for e in els if e["status"] in done) / tot if tot else 0
            fort = fort * 0.95 + (0.05 if "abnahme" in (db.get("phases_done") or []) else 0)
            add("01.01", "Objektüberwachung – Bauüberwachung und Dokumentation (HOAI § 34, LPH 8)", "psch", 18400.0, 1, fort,
                "Leistungsstand aller Bauteile + Abnahme")
            add("01.02", "Bautagebuch, Teilabnahmen, Witterungsprotokoll (automatisch aus den Begleitkarten)", "psch", 2100.0, 1, fort,
                "Leistungsstand")
        for p in pos:
            cap = p["vm"] * 1.10 if p["vm"] is not None else None
            p["abrechenbar"] = round(min(p["ist"], cap), 3) if cap is not None else p["ist"]
            p["mehr"] = round(p["ist"] - cap, 3) if cap is not None and p["ist"] > cap else 0
            p["betrag"] = round(p["abrechenbar"] * p["ep"], 2)
            p["vertragssumme"] = round((p["vm"] if p["vm"] is not None else p["ist"]) * p["ep"], 2)
            p["prozent"] = round(100 * p["ist"] / p["vm"], 1) if p["vm"] else (100.0 if p["ist"] else 0.0)
        return pos

    # ================================================================== Nachträge (automatische Vorschläge + manuell)
    def _wetterstunden(self, gewerk):
        rows = self.P.db.q("SELECT summary FROM events WHERE json_extract(body,'$.\"bk:typ\"')='wetter_ok' "
                           "AND json_extract(body,'$.\"bk:gewerk\"')=?", (gewerk,))
        return sum(int(m.group(1)) for r in rows for m in [re.search(r"nach (\d+) h", r["summary"])] if m)

    def vorschlaege(self, v, pos=None):
        pos = pos if pos is not None else self.positionen(v)
        nts = self.nachtraege(v["key"])
        out = []
        if v["art"] in ("roboter", "gw_montage") and v["gewerk"]:
            h = self._wetterstunden(v["gewerk"])
            schon = sum(n["menge"] for n in nts if n["art"] == "wetter")
            if h - schon > 0:
                rate = STILLSTAND.get(v["gewerk"], 90.0)
                out.append({"key": "wetter", "art": "wetter", "bezug": v["gewerk"], "einheit": "h", "menge": h - schon, "ep": rate,
                            "text": f"Wetterbedingter Stillstand – Vorhaltung Kolonne/Gerät ({h - schon} h)",
                            "begruendung": f"Laut Begleitkarten wurde die Arbeit {h - schon} h wegen Unterschreitung der Ausführungsbedingungen "
                                           "unterbrochen (Ereignisse „Wetterpause“, Messwerte in bk:bedingungen). Behinderungsanzeige nach § 6 Abs. 1 VOB/B; "
                                           "der Auftraggeber prüft, ob die Witterung außergewöhnlich war (§ 6 Abs. 2 Nr. 2 VOB/B)."})
        for p in pos:
            if p["mehr"] > 0:
                schon = sum(n["menge"] for n in nts if n["art"] == "mehrmenge" and n["bezug"] == p["oz"])
                d = round(p["mehr"] - schon, 3)
                if d > 0:
                    out.append({"key": f"mehr:{p['oz']}", "art": "mehrmenge", "bezug": p["oz"], "einheit": p["einheit"], "menge": d, "ep": p["ep"],
                                "text": f"Mehrmenge zu Pos. {p['oz']}: {p['text'][:70]}",
                                "begruendung": f"Ist-Menge {p['ist']:g} {p['einheit']} übersteigt 110 % der Vertragsmenge {p['vm']:g} "
                                               f"(Nachweis über Begleitkarten). Vergütung nach § 2 Abs. 3 VOB/B."})
        return out

    def nachtraege(self, vkey=None):
        return self.P.db.q("SELECT * FROM fa_nachtraege WHERE (? IS NULL OR vertrag=?) ORDER BY id", (vkey, vkey))

    def nachtrag(self, vkey, text, menge, einheit, ep, begruendung="", art="manuell", bezug=None, von=None):
        v = self.vertrag(vkey)
        n = self.P.db.one("SELECT COUNT(*) n FROM fa_nachtraege WHERE vertrag=?", (vkey,))["n"] + 1
        nr = f"NT-{_kurz(v['an'])}-{n:02d}"
        cur = self.P.db.x("INSERT INTO fa_nachtraege(vertrag,nr,text,menge,einheit,ep,begruendung,art,bezug,status,datum,von) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (vkey, nr, text, float(menge), einheit, float(ep), begruendung, art, bezug,
                                                            "angeboten", self.P.clock.iso(), von))
        return {"id": cur.lastrowid, "nr": nr}

    def vorschlag_anbieten(self, vkey, key, von=None):
        v = self.vertrag(vkey)
        s = next((x for x in self.vorschlaege(v) if x["key"] == key), None)
        if not s:
            raise LookupError("Vorschlag nicht mehr aktuell")
        return self.nachtrag(vkey, s["text"], s["menge"], s["einheit"], s["ep"], s["begruendung"], s["art"], s["bezug"], von)

    def nachtrag_status(self, nid, status, kommentar=""):
        if status not in NT_STATUS:
            raise ValueError("Status unbekannt")
        self.P.db.x("UPDATE fa_nachtraege SET status=?, kommentar=? WHERE id=?", (status, kommentar, nid))

    # ================================================================== Rechnungen
    def rechnungen(self, vkey=None):
        rows = self.P.db.q("SELECT * FROM fa_rechnungen WHERE (? IS NULL OR vertrag=?) ORDER BY id", (vkey, vkey))
        for r in rows:
            r["dateien"] = json.loads(r["dateien"] or "{}")
            r["positionen"] = json.loads(r["positionen"] or "[]")
        return rows

    def vorschau(self, v, basis="geprueft"):
        pos = self.positionen(v, basis)
        nts = [n for n in self.nachtraege(v["key"]) if n["status"] == "beauftragt"]
        zeilen = [{**p, "nt": False} for p in pos] + [
            {"oz": n["nr"], "text": n["text"], "einheit": n["einheit"], "ep": n["ep"], "vm": n["menge"], "ist": n["menge"],
             "abrechenbar": n["menge"], "betrag": round(n["menge"] * n["ep"], 2), "quelle": "Nachtrag beauftragt", "nt": True} for n in nts]
        kum = round(sum(z["betrag"] for z in zeilen), 2)
        bisher = [r for r in self.rechnungen(v["key"]) if r["status"] != "zurückgewiesen"]
        vorher = round(bisher[-1]["kumuliert"], 2) if bisher else 0.0
        netto = round(kum - vorher, 2)
        einb = round(netto * v["einbehalt"], 2)
        mwst = round((netto - einb) * MWST, 2)
        voll = bool(pos) and all((p["vm"] is None and p["ist"] > 0) or (p["vm"] is not None and p["ist"] >= p["vm"] - 1e-6) for p in pos)
        schluss = any(r["art"] == "Schlussrechnung" for r in bisher)
        return {"zeilen": zeilen, "kumuliert": kum, "vorher": vorher, "netto": netto, "einbehalt": einb, "mwst": mwst,
                "brutto": round(netto - einb + mwst, 2), "vertragssumme": round(sum(p["vertragssumme"] for p in pos), 2),
                "leistung_prozent": round(100 * sum(p["betrag"] for p in pos) / max(1e-9, sum(p["vertragssumme"] for p in pos)), 1) if pos else 0,
                "fertig": voll, "schluss_gestellt": schluss, "basis": basis}

    def erstellen(self, vkey, basis="geprueft", von=None, art=None):
        v = self.vertrag(vkey)
        r = self.vorschau(v, basis)
        if r["netto"] <= 0.005:
            raise ValueError("Seit der letzten Rechnung gibt es keinen abrechenbaren Leistungszuwachs.")
        offen = any(n["status"] == "angeboten" for n in self.nachtraege(vkey))
        art = art or ("Nachtragsrechnung" if r["schluss_gestellt"] else
                      "Schlussrechnung" if r["fertig"] and not offen and v["art"] != "spedition" else "Abschlagsrechnung")
        n = self.P.db.one("SELECT COUNT(*) n FROM fa_rechnungen WHERE vertrag=?", (vkey,))["n"] + 1
        nr = f"RE-{_kurz(v['an'])}-2027-{n:03d}"
        datum = self.P.clock.now().date().isoformat()
        base = f"{nr}"
        files = {"pdf": self._pdf(base, nr, art, n, datum, v, r, von), "xlsx": self._xlsx(base, nr, art, datum, v, r),
                 "xml": self._ubl(base, nr, datum, v, r)}
        self.P.db.x("INSERT INTO fa_rechnungen(vertrag,nr,art,datum,positionen,kumuliert,vorher,netto,einbehalt,mwst,brutto,status,dateien,von) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (vkey, nr, art, datum, json.dumps([{k: z[k] for k in ("oz", "text", "einheit", "ep", "abrechenbar", "betrag")} for z in r["zeilen"]]),
                     r["kumuliert"], r["vorher"], r["netto"], r["einbehalt"], r["mwst"], r["brutto"], "eingereicht", json.dumps(files), von))
        return {"nr": nr, "art": art, "netto": r["netto"], "brutto": r["brutto"], "dateien": files}

    def rechnung_status(self, rid, status, kommentar=""):
        if status not in RE_STATUS:
            raise ValueError("Status unbekannt")
        self.P.db.x("UPDATE fa_rechnungen SET status=?, kommentar=? WHERE id=?", (status, kommentar, rid))

    # ================================================================== Übersicht + Autopilot
    def uebersicht(self, basis="geprueft"):
        out = []
        for v in self.vertraege():
            r = self.vorschau(v, basis)
            res = self.rechnungen(v["key"])
            nts = self.nachtraege(v["key"])
            out.append({**v, "vertragssumme": r["vertragssumme"], "leistung_prozent": r["leistung_prozent"], "kumuliert": r["kumuliert"],
                        "abgerechnet": res[-1]["kumuliert"] if res else 0.0, "faellig_netto": r["netto"], "fertig": r["fertig"],
                        "schluss": r["schluss_gestellt"], "rechnungen": len(res),
                        "re_offen": sum(1 for x in res if x["status"] == "eingereicht"),
                        "nt_offen": sum(1 for x in nts if x["status"] == "angeboten"),
                        "nt_beauftragt": round(sum(x["menge"] * x["ep"] for x in nts if x["status"] == "beauftragt"), 2),
                        "vorschlaege": len(self.vorschlaege(v)),
                        "bezahlt": round(sum(x["brutto"] for x in res if x["status"] == "bezahlt"), 2)})
        return out

    def auto_einstellung(self):
        return self.P.db.get("fa_auto") or {"rechnungen": False, "nachtraege": False}

    def autopilot(self, force=False, nur_firma=None, von="Autopilot"):
        """Nachträge anbieten und fällige Rechnungen einreichen (nach jedem Prozessschritt, wenn eingeschaltet)."""
        cfg = self.auto_einstellung()
        if not force and not (cfg.get("rechnungen") or cfg.get("nachtraege")):
            return {"nachtraege": 0, "rechnungen": 0}
        nn = nr = 0
        for v in self.vertraege():
            if nur_firma and v["an"] != nur_firma:
                continue
            if force or cfg.get("nachtraege"):
                for s in self.vorschlaege(v):
                    self.vorschlag_anbieten(v["key"], s["key"], von)
                    nn += 1
            if force or cfg.get("rechnungen"):
                try:
                    self.erstellen(v["key"], von=von)
                    nr += 1
                except ValueError:
                    pass
        return {"nachtraege": nn, "rechnungen": nr}

    # ================================================================== Dateien
    @staticmethod
    def _eur(x):
        return f"{x:,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")

    def _pdf(self, base, nr, art, n, datum, v, r, von):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        f = f"{base}.pdf"
        doc = SimpleDocTemplate(str(self.dir / f), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm)
        st = getSampleStyleSheet()
        eur, num = self._eur, (lambda x: f"{x:,.3f}".replace(",", "X").replace(".", ",").replace("X", ".") if x is not None else "n. Aufmaß")
        el = [Paragraph(f"<b>{v['an']}</b>", st["Heading3"]),
              Paragraph(f"An: {v['ag']} · Bauvorhaben Demo-Haus", st["Normal"]), Spacer(1, 4 * mm),
              Paragraph(f"<b>{f'{n}. Abschlagsrechnung' if art == 'Abschlagsrechnung' else art} Nr. {nr}</b>", st["Title"]),
              Paragraph(f"Vertrag: {v['titel']} · Datum: {datum} · Mengen aus dem Digitalen Zwilling und den Begleitkarten"
                        f"{' (nur geprüfte Leistung)' if r['basis'] == 'geprueft' else ''} · erstellt von {von or '-'}", st["Normal"]),
              Spacer(1, 5 * mm)]
        data = [["Pos.", "Leistung", "Vertr.-Menge", "Einh.", "EP", "Menge kum.", "Betrag kum."]]
        for z in r["zeilen"]:
            data.append([z["oz"], Paragraph(z["text"][:95] + (" <i>(Nachtrag)</i>" if z["nt"] else ""), st["BodyText"]), num(z["vm"]), z["einheit"],
                         eur(z["ep"]), num(z["abrechenbar"]), eur(z["betrag"])])
        t = Table(data, colWidths=[18 * mm, 64 * mm, 20 * mm, 11 * mm, 19 * mm, 20 * mm, 24 * mm], repeatRows=1)
        t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCF3F0")),
                               ("ALIGN", (2, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#B9C4C9"))]))
        el += [t, Spacer(1, 5 * mm)]
        sums = [["Leistung kumuliert (netto)", eur(r["kumuliert"])], ["abzüglich bisherige Rechnungen", "- " + eur(r["vorher"])],
                ["Rechnungsbetrag netto", eur(r["netto"])]]
        if v["einbehalt"]:
            sums.append([f"Sicherheitseinbehalt {int(v['einbehalt'] * 100)} %", "- " + eur(r["einbehalt"])])
        sums += [[f"zzgl. USt {int(MWST * 100)} %", eur(r["mwst"])], ["Zahlbetrag", eur(r["brutto"])]]
        s = Table(sums, colWidths=[100 * mm, 40 * mm], hAlign="RIGHT")
        s.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                               ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        el += [s, Spacer(1, 6 * mm), Paragraph("Zahlbar innerhalb von 21 Tagen (§ 16 VOB/B). Prototyp – Beispielrechnung, keine rechtsverbindliche Rechnung. "
                                               "Elektronische Fassung als UBL-XML (an XRechnung angelehnt) liegt bei.", st["Italic"])]
        doc.build(el)
        return f

    def _xlsx(self, base, nr, art, datum, v, r):
        import openpyxl
        from openpyxl.styles import Font
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = nr[:30]
        ws.append([f"{art} {nr}", datum, v["an"], "an " + v["ag"]])
        ws.append([v["titel"]])
        ws.append(["Pos.", "Leistung", "Vertragsmenge", "Einheit", "EP", "Menge kum.", "Betrag kum.", "Mengenquelle"])
        for c in ws[3]:
            c.font = Font(bold=True)
        for z in r["zeilen"]:
            row = ws.max_row + 1
            ws.append([z["oz"], z["text"], z["vm"], z["einheit"], z["ep"], z["abrechenbar"], f"=E{row}*F{row}", z["quelle"]])
        last = ws.max_row
        ws.append([])
        ws.append(["", "Leistung kumuliert", "", "", "", "", f"=SUM(G4:G{last})"])
        k = ws.max_row
        ws.append(["", "bisherige Rechnungen", "", "", "", "", r["vorher"]])
        ws.append(["", "netto", "", "", "", "", f"=G{k}-G{k + 1}"])
        ws.append(["", f"Einbehalt {int(v['einbehalt'] * 100)} %", "", "", "", "", f"=-G{k + 2}*{v['einbehalt']}"])
        ws.append(["", f"USt {int(MWST * 100)} %", "", "", "", "", f"=(G{k + 2}+G{k + 3})*{MWST}"])
        ws.append(["", "Zahlbetrag", "", "", "", "", f"=G{k + 2}+G{k + 3}+G{k + 4}"])
        ws.cell(row=ws.max_row, column=2).font = Font(bold=True)
        for col, w in zip("ABCDEFGH", (11, 60, 13, 7, 10, 12, 14, 34)):
            ws.column_dimensions[col].width = w
        f = f"{base}.xlsx"
        wb.save(self.dir / f)
        return f

    def _ubl(self, base, nr, datum, v, r):
        """E-Rechnung als UBL 2.1 (an XRechnung 3.0 angelehnt, vereinfacht – nicht validiert)."""
        lines = "".join(f"""
  <cac:InvoiceLine><cbc:ID>{xesc(z['oz'])}</cbc:ID><cbc:InvoicedQuantity unitCode="{'C62' if z['einheit'] in ('Stk', 'Sack') else 'H87' if z['einheit'] == 'psch' else 'MTK' if z['einheit'] == 'm²' else 'MTQ' if z['einheit'] == 'm³' else 'MTR' if z['einheit'] == 'm' else 'HUR'}">{z['abrechenbar']:.3f}</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="EUR">{z['betrag']:.2f}</cbc:LineExtensionAmount>
    <cac:Item><cbc:Name>{xesc(z['text'][:120])}</cbc:Name><cac:ClassifiedTaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>19</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item>
    <cac:Price><cbc:PriceAmount currencyID="EUR">{z['ep']:.2f}</cbc:PriceAmount></cac:Price></cac:InvoiceLine>""" for z in r["zeilen"])
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2" xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:CustomizationID>urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0</cbc:CustomizationID>
  <cbc:ID>{xesc(nr)}</cbc:ID><cbc:IssueDate>{datum}</cbc:IssueDate><cbc:InvoiceTypeCode>875</cbc:InvoiceTypeCode>
  <cbc:Note>{xesc(v['titel'])} – Mengen aus Digitalem Zwilling/Begleitkarte. Kumuliert {r['kumuliert']:.2f}, bisher berechnet {r['vorher']:.2f}, Sicherheitseinbehalt {r['einbehalt']:.2f}</cbc:Note>
  <cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode><cbc:BuyerReference>Demo-Haus</cbc:BuyerReference>
  <cac:AccountingSupplierParty><cac:Party><cac:PartyLegalEntity><cbc:RegistrationName>{xesc(v['an'])}</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty><cac:Party><cac:PartyLegalEntity><cbc:RegistrationName>{xesc(v['ag'])}</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingCustomerParty>
  <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">{r['mwst']:.2f}</cbc:TaxAmount></cac:TaxTotal>
  <cac:LegalMonetaryTotal><cbc:LineExtensionAmount currencyID="EUR">{r['netto']:.2f}</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="EUR">{r['netto'] - r['einbehalt']:.2f}</cbc:TaxExclusiveAmount><cbc:TaxInclusiveAmount currencyID="EUR">{r['brutto']:.2f}</cbc:TaxInclusiveAmount>
    <cbc:PayableAmount currencyID="EUR">{r['brutto']:.2f}</cbc:PayableAmount></cac:LegalMonetaryTotal>{lines}
</Invoice>
"""
        f = f"{base}.xml"
        (self.dir / f).write_text(xml, encoding="utf-8")
        return f
