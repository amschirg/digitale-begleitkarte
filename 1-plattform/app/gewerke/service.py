"""Gewerke: Planung aus dem IFC, Werksfertigung mit QS, Lieferung, Montage (mit Außenbedingungen) und Prüfung.

Jedes Bauteil eines Gewerks (Fenster, Elementdecke, BSP-Element, Putzfeld, Leitung …) ist ein Element im Zwilling mit
eigener Begleitkarte: Produkt (GTIN) → Charge (Werks-QS) → Transporteinheit (SSCC) → Lieferschein → Montage → Prüfung.
Die Montage wartet in der Simulation, bis die Ausführungsbedingungen des Gewerks erfüllt sind (z. B. Putz erst ab +5 °C,
Holzbau nur trocken, Kranmontage nur bis Windstärke 6) – jede Unterbrechung steht in der Begleitkarte.
"""
import json
from datetime import timedelta

import ifcopenshell.util.element as uel
import numpy as np

from app.core import ids
from app.gewerke.catalog import BY_KEY, FIRMEN, GEWERKE, _ref, gewerk_fuer, menge_fuer, produkt_fuer
from app.gewerke.produktion import FIRMEN_PRODUKTION, PRODUKTIONEN, rezept

STUFEN = ["geplant", "gefertigt", "geliefert", "montiert", "geprueft"]
MAX_JE_GEWERK = 600


def _matname(el):
    """Material-Text eines Bauteils inkl. Schichten/Bestandteile (auch über den Typ)."""
    txt = ""
    try:
        mat = uel.get_material(el, should_skip_usage=True)
    except Exception:  # noqa: BLE001
        mat = None
    if mat is not None:
        txt += f" {getattr(mat, 'Name', '') or ''} {getattr(mat, 'Category', '') or ''}"
        for sub in ("MaterialLayers", "MaterialConstituents", "Materials", "MaterialProfiles"):
            for m in getattr(mat, sub, None) or []:
                mm = getattr(m, "Material", m)
                txt += f" {getattr(mm, 'Name', '') or ''} {getattr(mm, 'Category', '') or ''}"
    t = uel.get_type(el)
    if t is not None:
        txt += f" {t.Name or ''}"
    return txt


def _volumen(v, f):
    """Volumen des geschlossenen Dreiecksnetzes (Divergenzsatz); None, wenn unplausibel."""
    try:
        F = np.array(f, int).reshape(-1, 3)
        a, b, c = v[F[:, 0]], v[F[:, 1]], v[F[:, 2]]
        vol = abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0)
        box = float(np.prod(np.maximum(v.max(0) - v.min(0), 1e-3)))
        return round(vol, 5) if 0 < vol <= box * 1.05 else None
    except Exception:  # noqa: BLE001
        return None


class Gewerke:
    def __init__(self, P):
        self.P = P

    # ------------------------------------------------------------ Firmen sicherstellen
    def firmen(self):
        from app.auth import STORE
        for n, t in {**FIRMEN_PRODUKTION, **FIRMEN}.items():
            STORE.x("INSERT OR IGNORE INTO orgs(name,type) VALUES(?,?)", (n, t))
        return {r["name"]: r for r in STORE.q("SELECT id, name, type FROM orgs")}

    # ------------------------------------------------------------ Planung aus dem IFC
    def plan(self, start_idx: int):
        """Bauteile der Gewerke aus dem IFC lesen und als Elemente (mit Produkt) anlegen. Rückgabe: (rows, products)."""
        f = self.P.twin.f
        meshes = {c["guid"]: c for c in self.P.twin.context_meshes}
        rows, products, count = [], {}, {}
        for el in f.by_type("IfcProduct"):
            c = meshes.get(el.GlobalId)
            if c is None:
                continue
            mname = _matname(el)
            g = gewerk_fuer(el, mname)
            if not g or count.get(g, 0) >= MAX_JE_GEWERK:
                continue
            v = np.array(c["v"], float).reshape(-1, 3)
            lo, hi = v.min(0), v.max(0)
            dims = [float(x) for x in np.maximum(hi - lo, 0.01)]
            vol = _volumen(v, c["f"])
            p = produkt_fuer(g, el, dims, mname, vol)
            products[p["gtin"]] = p
            count[g] = count.get(g, 0) + 1
            M = np.eye(4); M[:3, 3] = lo
            container = uel.get_container(el)
            rows.append((start_idx + len(rows), el.GlobalId, p["kind"], p["gtin"], f"gw:{g}", el.Name or el.is_a(),
                         getattr(container, "Name", None) or "EG", None, 0, 100000 + len(rows),
                         json.dumps([round(d, 4) for d in dims]), json.dumps([round(float(x), 5) for x in M.flatten()]), 0,
                         "geplant", None, None, None, None, None, None, None, None, None, json.dumps({"gewerk": g, "vol": vol})))
        return rows, products

    # ------------------------------------------------------------ Abfragen
    def elemente(self, g=None):
        sql = "SELECT * FROM elements WHERE wall LIKE 'gw:%'" + (" AND wall=?" if g else "") + " ORDER BY idx"
        return self.P.db.q(sql, (f"gw:{g}",) if g else ())

    def produkte(self, g):
        return [p for p in self.P.planned_products.values() if p.get("gewerk") == g]

    def stand(self, g):
        """Fortschritt eines Gewerks."""
        db = self.P.db
        els = self.elemente(g)
        n = len(els)
        if not n:
            return {"key": g, "n": 0, "stufe": "keine Bauteile"}
        gtins = {e["gtin"] for e in els}
        ph = ",".join("?" * len(gtins))
        lots = db.q(f"SELECT * FROM lots WHERE gtin IN ({ph})", tuple(gtins))
        units = db.q(f"SELECT * FROM units WHERE gtin IN ({ph})", tuple(gtins))
        bedarf = {gt: sum(1 for e in els if e["gtin"] == gt) for gt in gtins}
        frei = {gt: sum(l["qty"] for l in lots if l["gtin"] == gt and l["qs_status"] == "freigegeben") for gt in gtins}
        gefertigt = all(frei[gt] >= bedarf[gt] for gt in gtins)
        geliefert = gefertigt and units and all(u["status"] in ("auf_baustelle", "verbaut") for u in units if u["status"] != "gesperrt")
        st = {}
        for e in els:
            st[e["status"]] = st.get(e["status"], 0) + 1
        montiert = n - st.get("geplant", 0)
        geprueft = st.get("extern_verifiziert", 0) + st.get("abgenommen", 0)
        stufe = ("geprueft" if geprueft == n else "montiert" if montiert == n else "in_montage" if montiert else
                 "geliefert" if geliefert else "gefertigt" if gefertigt else "in_fertigung" if lots else "geplant")
        verst = db.one("SELECT COUNT(*) n FROM events WHERE json_extract(body,'$.\"bk:gewerk\"')=? "
                       "AND json_extract(body,'$.\"bk:bedingungen\".ok')=0", (g,))["n"]
        warte = db.one("SELECT COUNT(*) n FROM events WHERE json_extract(body,'$.\"bk:gewerk\"')=? AND json_extract(body,'$.\"bk:typ\"')='wetterpause'", (g,))["n"]
        return {"key": g, "n": n, "stufe": stufe, "status": st, "montiert": montiert, "geprueft": geprueft,
                "chargen": len(lots), "gesperrt": sum(1 for l in lots if l["qs_status"] == "gesperrt"),
                "einheiten": len(units), "gefertigt": gefertigt, "geliefert": bool(geliefert),
                "verstoesse": verst, "wetterpausen": warte, "produkte": len(gtins)}

    def voraussetzungen(self, g):
        """Welche Vorgänger fehlen noch für die Montage? (leere Liste = frei)"""
        fehlt = []
        for v in BY_KEY[g]["nach"]:
            if v == "mauerwerk":
                if "bau" not in (self.P.db.get("phases_done") or []):
                    fehlt.append("Mauerwerk (Schritt 4 Bau) fertig")
            elif self.stand(v).get("stufe") not in ("geprueft", "keine Bauteile"):
                fehlt.append(f"{BY_KEY[v]['kurz']} geprüft")
        return fehlt

    # ------------------------------------------------------------ 1 Bedarf + Fertigung mit Werks-QS
    # ------------------------------------------------------------ 0 Vorproduktion je Werkstoff + Zulieferung
    def komponenten_je_bauteil(self, e):
        m, _ = menge_fuer(e["kind"], json.loads(e["dims"]), json.loads(e["extra"] or "{}").get("vol"))
        return rezept(e["kind"], m, json.loads(e["dims"]), json.loads(e["extra"] or "{}").get("vol"))

    def _vorproduktion(self, g, auftraege, pr):
        """Werkstoffe für alle Aufträge dieses Fertigungslaufs in ihren Produktionen herstellen, prüfen und an das Werk
        des Gewerks zuliefern. Rückgabe: {werkstoff: {"lot_key", "lot", "gtin", "menge"}}."""
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        G = BY_KEY[g]
        firmen = self.firmen()
        bedarf = {}
        for gtin, need, items in auftraege:
            for e in items[:need] or items:
                for w, q in self.komponenten_je_bauteil(e):
                    bedarf[w] = bedarf.get(w, 0.0) + q
        out = {}
        lager = db.get("vp_lager") or {}
        for j, (w, menge) in enumerate(sorted(bedarf.items())):
            V = PRODUKTIONEN[w]
            menge = round(menge, 3)
            if menge <= 0:
                continue
            org = firmen.get(V["werk"], {})
            actor = {"name": f"Werks-QS {V['werk']}", "org": V["werk"], "org_id": org.get("id"), "rolle": "werk", "quelle": "simulation"}
            gtin = ids.gtin(_ref(f"vorprodukt-{w}"))
            vorrat = lager.get(w)
            if vorrat and vorrat["rest"] >= menge - 1e-6:
                # bereits vorproduziert (Produktion einzeln gestartet) -> aus dem Lager der Produktion nehmen
                vorrat["rest"] = round(vorrat["rest"] - menge, 3)
                key, lot = vorrat["lot_key"], vorrat["lot"]
                if vorrat["rest"] <= 1e-6:
                    lager.pop(w)
                db.set("vp_lager", lager)
            else:
                key, lot = self._vp_charge(w, menge, g, actor, pr, 0.05 + 0.4 * j / max(1, len(bedarf)))
            self._zuliefern(w, key, lot, menge, g, actor)
            out[w] = {"lot_key": key, "lot": lot, "gtin": gtin, "menge": menge, "werk": V["werk"], "einheit": V["einheit"]}
        return out

    def _vp_charge(self, w, menge, g, actor, pr, frac=0.5):
        """Eine Vorprodukt-Charge in der Produktion des Werkstoffs fertigen (mit Werks-QS, Ersatzcharge bei Fehler)."""
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        V = PRODUKTIONEN[w]
        G = BY_KEY.get(g, {"kurz": "Lager"}) if g else {"kurz": "Lager"}
        if True:
            gtin = ids.gtin(_ref(f"vorprodukt-{w}"))
            if not db.one("SELECT 1 FROM products WHERE gtin=?", (gtin,)):
                db.x("INSERT OR REPLACE INTO products VALUES(?,?,?,?,?,?,?,?,?)",
                     (gtin, f"vp_{w}", V["name"], json.dumps([1, 1, 1]), 1, None, None,
                      json.dumps({"Werkstoff": V["name"], "Hersteller": V["werk"], "Anlage": V["anlage"], "Einheit": V["einheit"]},
                                 ensure_ascii=False), "Vorprodukt"))
            n = db.get(f"lot_counter_vp_{w}", 1000)
            while True:
                pr(frac, f"Vorproduktion {V['werk']}: {V['name'][:30]}")
                n += 1
                lot = f"{V['praefix']}{n}"
                key = f"{gtin}/{lot}"
                clock.advance(hours=1)
                gemessen, ok = {}, True
                for name, mu, sd, lo, hi in V["qs"]:
                    val = round(rng.gauss(mu, sd), 4 if mu < 0.1 else 3 if mu < 1 else 1)
                    gemessen[name] = val
                    if (lo is not None and val < lo) or (hi is not None and val > hi):
                        ok = False
                db.x("INSERT INTO lots VALUES(?,?,?,?,?,?,?,?,?)", (key, gtin, lot, round(menge, 3), clock.iso(), "freigegeben" if ok else "gesperrt",
                                                                     json.dumps(gemessen), V["werk"], V["anlage"]))
                ev.capture("ObjectEvent", "commissioning", phase="fertigung", action="ADD",
                           summary=f"Produktion {V['werk']}: Charge {lot} – {menge:g} {V['einheit']} {V['name']} (für {G['kurz']})",
                           subjects=[f"lot:{key}", f"gtin:{gtin}"], quantity_list=[{"epcClass": ids.dl_lot(gtin, lot), "quantity": menge, "uom": V["einheit"]}],
                           read_point=f"urn:werk:{w}:{V['anlage']}", extra={"gewerk": g, "produktion": w, "werk": V["werk"]}, actor=actor)
                ev.capture("ObjectEvent", "inspecting", phase="fertigung", disposition="conformant" if ok else "non_conformant",
                           summary=f"Werks-QS {V['werk']} {lot}: {'freigegeben' if ok else 'GESPERRT – wird neu produziert'}",
                           subjects=[f"lot:{key}", f"gtin:{gtin}"], read_point=f"urn:werk:{w}:labor",
                           extra={"gewerk": g, "produktion": w, "gemessen": gemessen}, actor=actor)
                if ok:
                    break
            db.set(f"lot_counter_vp_{w}", n)
            return key, lot

    def _zuliefern(self, w, key, lot, menge, g, actor):
        """Zulieferung an das Werk/den Betrieb des Gewerks (entfällt, wenn derselbe Betrieb)."""
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        V, G = PRODUKTIONEN[w], BY_KEY[g]
        gtin = ids.gtin(_ref(f"vorprodukt-{w}"))
        if True:
            if V["werk"] != G["werk"]:
                zl = db.get("zulieferungen") or []
                nr = f"LZ-{V['praefix']}-2027-{sum(1 for z in zl if z['werkstoff'] == w) + 1:03d}"
                clock.advance(hours=3)
                ev.capture("ObjectEvent", "shipping", phase="fertigung", disposition="in_transit",
                           summary=f"Zulieferung {nr}: {menge:g} {V['einheit']} {V['name'][:40]} – {V['werk']} → {G['werk']} ({V['spedition']})",
                           subjects=[f"lot:{key}"], quantity_list=[{"epcClass": ids.dl_lot(gtin, lot), "quantity": menge, "uom": V["einheit"]}],
                           read_point=f"urn:werk:{w}:versand", extra={"gewerk": g, "produktion": w, "zulieferschein": nr, "spedition": V["spedition"],
                                                                       "von": V["werk"], "an": G["werk"]}, actor=actor)
                clock.advance(hours=4)
                ev.capture("ObjectEvent", "receiving", phase="fertigung", disposition="in_progress",
                           summary=f"Wareneingang {G['werk']}: {nr} ({V['name'][:40]}) geprüft und eingelagert",
                           subjects=[f"lot:{key}"], read_point=f"urn:werk:{g}:wareneingang",
                           extra={"gewerk": g, "produktion": w, "zulieferschein": nr},
                           actor={"name": f"Wareneingang {G['werk']}", "org": G["werk"], "rolle": "werk", "quelle": "simulation"})
                zl.append({"nr": nr, "werkstoff": w, "produktion": V["name"], "von": V["werk"], "an": G["werk"], "gewerk": g,
                           "menge": menge, "einheit": V["einheit"], "lot_key": key, "lot": lot, "spedition": V["spedition"], "datum": clock.iso()})
                db.set("zulieferungen", zl)

    def vp_bedarf_offen(self, w):
        """Noch nicht produzierter Bedarf eines Werkstoffs (Gewerke, deren Produkte noch fehlen)."""
        db = self.P.db
        offen = 0.0
        for G in GEWERKE:
            for e in self.elemente(G["key"]):
                if e["lot_key"] or db.one("SELECT 1 FROM lots WHERE gtin=? AND qs_status='freigegeben'", (e["gtin"],)):
                    continue
                offen += sum(q for ww, q in self.komponenten_je_bauteil(e) if ww == w)
        lager = (db.get("vp_lager") or {}).get(w)
        return round(max(0.0, offen - (lager["rest"] if lager else 0)), 3)

    def vorproduzieren(self, w, pr=lambda *a: None):
        """Produktion eines Werkstoffs einzeln starten: offenen Bedarf aller Gewerke vorproduzieren und im Werk lagern."""
        V = PRODUKTIONEN[w]
        menge = self.vp_bedarf_offen(w)
        if menge <= 0:
            raise RuntimeError(f"{V['werk']}: kein offener Bedarf an {V['name']} – alles produziert.")
        firmen = self.firmen()
        org = firmen.get(V["werk"], {})
        actor = {"name": f"Werks-QS {V['werk']}", "org": V["werk"], "org_id": org.get("id"), "rolle": "werk", "quelle": "simulation"}
        key, lot = self._vp_charge(w, menge, None, actor, pr)
        lager = self.P.db.get("vp_lager") or {}
        alt = lager.get(w)
        if alt:   # vorhandener Rest bleibt verfügbar, neue Charge wird Hauptvorrat
            menge = round(menge + alt["rest"], 3)
        lager[w] = {"lot_key": key, "lot": lot, "rest": menge}
        self.P.db.set("vp_lager", lager)
        return menge

    def fertigen(self, g, pr=lambda *a: None):
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        G = BY_KEY[g]
        firmen = self.firmen()
        werk_org = firmen.get(G["werk"], {})
        els = self.elemente(g)
        if not els:
            raise RuntimeError(f"Im Modell gibt es keine Bauteile für {G['name']}.")
        prods = {}
        for e in els:
            prods.setdefault(e["gtin"], []).append(e)
        actor = {"name": f"Werk-QS {G['werk']}", "org": G["werk"], "org_id": werk_org.get("id"), "rolle": "werk", "quelle": "simulation"}
        lot_no = db.get(f"lot_counter_{g}", 100)
        sscc_no = db.get("sscc_counter_gw", 500000)
        made = 0
        auftraege = []
        for gtin, items in prods.items():
            have = sum(l["qty"] for l in db.q("SELECT qty FROM lots WHERE gtin=? AND qs_status='freigegeben'", (gtin,)))
            if len(items) - have > 0:
                auftraege.append((gtin, int(len(items) - have), items))
        vp = self._vorproduktion(g, auftraege, pr) if auftraege else {}
        komp_kv = db.get("gw_komponenten") or {}
        for i, (gtin, need, items) in enumerate(auftraege):
            p = self.P.planned_products[gtin]
            if not db.one("SELECT 1 FROM products WHERE gtin=?", (gtin,)):
                db.x("INSERT OR REPLACE INTO products VALUES(?,?,?,?,?,?,?,?,?)",
                     (gtin, p["kind"], p["name"], json.dumps(p["dims"]), p["per_unit"], p["mass_kg"], p["gwp_kg"],
                      json.dumps(p["declared"], ensure_ascii=False), p["ifc_type"]))
                ev.capture("ObjectEvent", "creating_class_instance", phase="fertigung", action="ADD",
                           summary=f"Produktpass angelegt: {p['name']} ({G['werk']})", subjects=[f"gtin:{gtin}"],
                           epc_list=[ids.dl_gtin(gtin)], read_point=f"urn:werk:{g}", extra={"gewerk": g, "produkt": p["declared"]}, actor=actor)
            while need > 0:
                pr((i + 0.5) / len(prods), f"{G['kurz']}: fertige {p['name'][:40]}")
                lot_no += 1
                lot = f"{G['praefix']}{lot_no}"
                key = f"{gtin}/{lot}"
                clock.advance(hours=2)
                gemessen, ok = {}, True
                for name, mu, sd, lo, hi in G["qs"]:
                    val = round(rng.gauss(mu, sd), 3 if mu < 1 else 1)
                    gemessen[name] = val
                    if (lo is not None and val < lo) or (hi is not None and val > hi):
                        ok = False
                db.x("INSERT INTO lots VALUES(?,?,?,?,?,?,?,?,?)", (key, gtin, lot, need, clock.iso(), "freigegeben" if ok else "gesperrt",
                                                                     json.dumps(gemessen), G["werk"], G["anlage"]))
                # Werkstoffe dieses Produkts (Anteil an den Vorprodukt-Chargen)
                anteil = {}
                for e in items[:need]:
                    for w, q in self.komponenten_je_bauteil(e):
                        anteil[w] = anteil.get(w, 0.0) + q
                komp = [{"werkstoff": w, "produktion": PRODUKTIONEN[w]["name"], "werk": vp[w]["werk"], "lot": vp[w]["lot"],
                         "lot_key": vp[w]["lot_key"], "menge": round(q, 3), "einheit": PRODUKTIONEN[w]["einheit"]}
                        for w, q in anteil.items() if w in vp]
                if komp:
                    ev.capture("TransformationEvent", "assembling", phase="fertigung",
                               summary=f"{G['werk']}: {need} × {p['name'][:40]} aus " + ", ".join(f"{k['produktion'].split(' (')[0].split(' /')[0]} {k['lot']}" for k in komp),
                               subjects=[f"lot:{key}", f"gtin:{gtin}"] + [f"lot:{k['lot_key']}" for k in komp],
                               input_quantity_list=[{"epcClass": ids.dl_lot(k["lot_key"].split("/")[0], k["lot"]), "quantity": k["menge"], "uom": k["einheit"]} for k in komp],
                               output_quantity_list=[{"epcClass": ids.dl_lot(gtin, lot), "quantity": need}],
                               read_point=f"urn:werk:{g}:{G['anlage']}", extra={"gewerk": g, "komponenten": komp}, actor=actor)
                    komp_kv[key] = komp
                ev.capture("ObjectEvent", "commissioning", phase="fertigung", action="ADD",
                           summary=f"{G['kurz']}: Charge {lot} gefertigt – {need} × {p['name'][:50]}",
                           subjects=[f"lot:{key}", f"gtin:{gtin}"], quantity_list=[{"epcClass": ids.dl_lot(gtin, lot), "quantity": need}],
                           read_point=f"urn:werk:{g}:{G['anlage']}", extra={"gewerk": g, "werk": G["werk"], "anlage": G["anlage"]}, actor=actor)
                clock.advance(minutes=30)
                ev.capture("ObjectEvent", "inspecting", phase="fertigung", disposition="conformant" if ok else "non_conformant",
                           summary=f"Werks-QS {lot}: {'freigegeben' if ok else 'GESPERRT – wird neu gefertigt'} "
                                   f"({', '.join(f'{k.split(chr(95))[0]} {v}' for k, v in list(gemessen.items())[:3])})",
                           subjects=[f"lot:{key}", f"gtin:{gtin}"], read_point=f"urn:werk:{g}:labor",
                           extra={"gewerk": g, "gemessen": gemessen, "grenzwerte": {n: [lo, hi] for n, _, _, lo, hi in G["qs"]}}, actor=actor)
                if not ok:
                    continue                     # Ersatzcharge
                n_units = max(1, -(-need // p["per_unit"]))
                left = need
                for _ in range(n_units):
                    sscc_no += 1
                    s = ids.sscc(sscc_no, ext=4)
                    q = min(p["per_unit"], left)
                    left -= q
                    db.x("INSERT INTO units VALUES(?,?,?,?,?,?,?,?,?,?)", (s, gtin, key, q, q, "gefertigt", f"Werk {G['werk']}", None, None, None))
                    ev.capture("AggregationEvent", "packing", phase="fertigung", action="ADD", parent_id=ids.dl_sscc(s),
                               summary=f"{G['kurz']}: Transporteinheit {s[-6:]} verpackt + QR-Etikett ({q} Stk., Charge {lot})",
                               subjects=[f"sscc:{s}", f"lot:{key}"], child_quantity_list=[{"epcClass": ids.dl_lot(gtin, lot), "quantity": q}],
                               read_point=f"urn:werk:{g}:versand", extra={"gewerk": g}, actor=actor)
                made += need
                need = 0
        db.set(f"lot_counter_{g}", lot_no)
        db.set("sscc_counter_gw", sscc_no)
        db.set("gw_komponenten", komp_kv)
        return made

    # ------------------------------------------------------------ 2 Lieferung (Just-in-time)
    def liefern(self, g, pr=lambda *a: None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        G = BY_KEY[g]
        firmen = self.firmen()
        gtins = {e["gtin"] for e in self.elemente(g)}
        ph = ",".join("?" * len(gtins)) or "''"
        units = db.q(f"SELECT * FROM units WHERE status='gefertigt' AND gtin IN ({ph})", tuple(gtins))
        if not units:
            raise RuntimeError(f"{G['kurz']}: nichts zu liefern – erst fertigen.")
        n = db.get("delivery_counter_gw", 0) + 1
        db.set("delivery_counter_gw", n)
        ls = f"LS-{G['praefix']}-{2027}-{n:03d}"
        sped = firmen.get(G["spedition"], {})
        clock.advance(hours=1)
        lieferschein = {"nummer": ls, "format": "an GS1 DESADV / DIN SPEC 91454 angelehnt", "lieferant": G["werk"],
                        "empfaenger": "Baustelle Demo-Haus", "spedition": G["spedition"], "gewerk": G["name"],
                        "positionen": [{"sscc": u["sscc"], "gtin": u["gtin"], "charge": u["lot_key"].split("/")[1], "menge": u["qty"]} for u in units]}
        sub = [f"sscc:{u['sscc']}" for u in units] + [f"lot:{u['lot_key']}" for u in units] + [f"delivery:{ls}"]
        drv = {"name": f"Fahrer {G['spedition']}", "org": G["spedition"], "org_id": sped.get("id"), "rolle": "spedition", "quelle": "simulation"}
        for u in units:
            db.x("UPDATE units SET status='unterwegs', location='LKW', delivery=? WHERE sscc=?", (ls, u["sscc"]))
        ev.capture("ObjectEvent", "shipping", phase="fertigung", disposition="in_transit",
                   summary=f"{G['kurz']}: Lieferung {ls} verladen ({len(units)} Einheiten), digitaler Lieferschein",
                   subjects=sub, epc_list=[ids.dl_sscc(u["sscc"]) for u in units], read_point=f"urn:werk:{g}:versand",
                   extra={"gewerk": g, "lieferschein": lieferschein}, actor=drv)
        clock.advance(hours=1, minutes=30)
        ev.capture("ObjectEvent", "arriving", phase="bau", summary=f"{G['kurz']}: Lieferung {ls} an der Baustelle angekommen (Just-in-time)",
                   subjects=sub, read_point="urn:baustelle:zufahrt", extra={"gewerk": g}, actor=drv)
        pol = {"name": "Polier / Lager", "org": "Bau Mustermann GmbH", "org_id": firmen.get("Bau Mustermann GmbH", {}).get("id"),
               "rolle": "polier", "quelle": "simulation"}
        clock.advance(minutes=20)
        for u in units:
            db.x("UPDATE units SET status='auf_baustelle', location=? WHERE sscc=?", (f"Montagefläche {G['kurz']}", u["sscc"]))
        ev.capture("ObjectEvent", "receiving", phase="bau", disposition="conformant",
                   summary=f"{G['kurz']}: Warenannahme {ls} – Lieferschein abgeglichen, Sichtprüfung ok",
                   subjects=sub, read_point="urn:baustelle:warenannahme", extra={"gewerk": g}, actor=pol)
        carriers = db.get("carriers") or {}
        carriers[ls] = {"org_id": sped.get("id"), "name": G["spedition"]}
        db.set("carriers", carriers)
        db.set("deliveries", (db.get("deliveries") or []) + [lieferschein])
        return lieferschein

    # ------------------------------------------------------------ 3 Montage mit Außenbedingungen
    def montieren(self, g, pr=lambda *a: None, stopped=lambda: False):
        db, ev, clock, rng, W = self.P.db, self.P.events, self.P.clock, self.P.rng, self.P.wetter
        G = BY_KEY[g]
        fehlt = self.voraussetzungen(g)
        if fehlt:
            raise RuntimeError(f"{G['kurz']} kann noch nicht montiert werden – es fehlt: {', '.join(fehlt)}.")
        firmen = self.firmen()
        crew = {"name": G["montage"], "org": G["montage_firma"], "org_id": firmen.get(G["montage_firma"], {}).get("id"),
                "rolle": "gewerk", "quelle": "simulation"}
        els = [e for e in self.elemente(g) if e["status"] == "geplant"]
        if not els:
            raise RuntimeError(f"{G['kurz']}: alle Bauteile sind bereits montiert.")
        for k, e in enumerate(els):
            if stopped():
                return
            u = db.one("SELECT * FROM units WHERE gtin=? AND status='auf_baustelle' AND qty_left>0 ORDER BY rowid", (e["gtin"],))
            if not u:
                raise RuntimeError(f"{G['kurz']}: kein Material auf der Baustelle für {e['wall_name']} – erst liefern.")
            # Arbeitszeit 7–17 Uhr, Wochenende frei
            now = clock.now()
            if now.hour < 7 or now.hour >= 17 or now.weekday() >= 5:
                nxt = now.replace(hour=7, minute=0) + (timedelta(days=1) if now.hour >= 17 else timedelta())
                while nxt.weekday() >= 5:
                    nxt += timedelta(days=1)
                clock.set(nxt)
            # auf geeignete Bedingungen warten (max. 10 Tage)
            pausen = 0
            w = W.bedingungen(g)
            while not w["ok"] and pausen < 240:
                if pausen == 0:
                    ev.capture("ObjectEvent", "other", phase="bau",
                               summary=f"{G['kurz']}: Montage {e['wall_name']} wetterbedingt unterbrochen – {'; '.join(w['verstoesse'])}",
                               subjects=[f"el:{e['guid']}", "building"], read_point="urn:baustelle:montage",
                               extra={"gewerk": g, "typ": "wetterpause", "bedingungen": w}, actor=crew)
                clock.advance(hours=1)
                pausen += 1
                w = W.bedingungen(g)
            if pausen:
                ev.capture("ObjectEvent", "other", phase="bau",
                           summary=f"{G['kurz']}: Bedingungen wieder erfüllt nach {pausen} h – Montage fortgesetzt",
                           subjects=[f"el:{e['guid']}"], read_point="urn:baustelle:montage", extra={"gewerk": g, "typ": "wetter_ok"}, actor=crew)
            pr(k / len(els), f"{G['kurz']}: montiere {e['wall_name']}")
            dev = abs(rng.gauss(G["toleranz_mm"] * 0.25, G["toleranz_mm"] * 0.18))
            db.x("UPDATE elements SET status='sensorisch_bestaetigt', lot_key=?, sscc=?, robot=?, installed_at=?, deviation=? WHERE idx=?",
                 (u["lot_key"], u["sscc"], G["montage"], clock.iso(), round(dev, 1), e["idx"]))
            left = u["qty_left"] - 1
            db.x("UPDATE units SET qty_left=?, status=? WHERE sscc=?", (left, "verbaut" if left <= 0 else "auf_baustelle", u["sscc"]))
            ev.capture("ObjectEvent", "installing", phase="bau",
                       summary=f"{G['kurz']}: {e['wall_name']} montiert ({G['montage']}), Abweichung {dev:.1f} mm",
                       subjects=[f"el:{e['guid']}", f"sscc:{u['sscc']}", f"lot:{u['lot_key']}", "building"],
                       epc_list=[ids.dl_element(e["guid"])], read_point="urn:baustelle:montage",
                       extra={"gewerk": g, "ausfuehrung": G["montage"], "abweichung_mm": round(dev, 1), "toleranz_mm": G["toleranz_mm"]}, actor=crew)
            clock.advance(hours=G["dauer_h"])

    # ------------------------------------------------------------ 4 Prüfung (Objektüberwachung / Bauleitung)
    def pruefen(self, g, actor=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        G = BY_KEY[g]
        els = [e for e in self.elemente(g) if e["status"] in ("sensorisch_bestaetigt", "abweichend")]
        if not els:
            raise RuntimeError(f"{G['kurz']}: keine montierten, ungeprüften Bauteile.")
        firmen = self.firmen()
        ou = actor or {"name": "Objektüberwachung", "org": "Ingenieurbüro Objektüberwachung Lech",
                       "org_id": firmen.get("Ingenieurbüro Objektüberwachung Lech", {}).get("id"), "rolle": "objektueberwachung", "quelle": "simulation"}
        clock.advance(hours=1)
        nach = []
        for e in els:
            if (e["deviation"] or 0) > G["toleranz_mm"]:
                nach.append(e)
                ev.capture("ObjectEvent", "replacing", phase="bau",
                           summary=f"{G['kurz']}: {e['wall_name']} nachgerichtet ({e['deviation']:.1f} > {G['toleranz_mm']} mm)",
                           subjects=[f"el:{e['guid']}"], read_point="urn:baustelle:montage", extra={"gewerk": g}, actor=ou)
        db.conn.executemany("UPDATE elements SET status='extern_verifiziert', verified=? WHERE idx=?",
                            [(f"Teilabnahme {G['kurz']} {clock.iso()[:10]}", e["idx"]) for e in els])
        db.conn.commit()
        ev.capture("ObjectEvent", "inspecting", phase="bau", disposition="conformant",
                   summary=f"Teilabnahme {G['name']}: {len(els)} Bauteile geprüft" + (f", {len(nach)} nachgerichtet" if nach else "") + " – ohne Mängel",
                   subjects=[f"el:{e['guid']}" for e in els] + ["building"], read_point="urn:baustelle:objektueberwachung",
                   extra={"gewerk": g, "typ": "teilabnahme", "pruefer": ou["org"]}, actor=ou)
        return len(els)

    # ------------------------------------------------------------ Gesamte Kette eines Gewerks
    def komplett(self, g, pr=lambda *a: None, stopped=lambda: False):
        s = self.stand(g)
        if not s["n"]:
            return
        if not s["gefertigt"]:
            self.fertigen(g, pr)
        if self.P.db.one("SELECT 1 FROM units u JOIN elements e ON e.gtin=u.gtin AND e.wall=? WHERE u.status='gefertigt' LIMIT 1", (f"gw:{g}",)):
            self.liefern(g, pr)
        if any(e["status"] == "geplant" for e in self.elemente(g)):
            self.montieren(g, pr, stopped)
        if any(e["status"] in ("sensorisch_bestaetigt", "abweichend") for e in self.elemente(g)):
            self.pruefen(g)

    def bauzeitenplan(self):
        """Ist-Termine je Gewerk aus den Ereignissen (für das GU-Bauzeitenplan-Diagramm)."""
        db = self.P.db
        out = []
        q = lambda where, a=(): db.one(f"SELECT MIN(event_time) a, MAX(event_time) b, COUNT(*) n FROM events WHERE {where}", a)
        brick = "json_extract(body,'$.\"bk:gewerk\"') IS NULL"
        out.append({"key": "ziegel_fertigung", "name": "Fertigung Ziegel (Werk)", "gruppe": "Fertigung", **q(f"phase='fertigung' AND {brick}")})
        for G in GEWERKE:
            out.append({"key": f"{G['key']}_fertigung", "name": f"Fertigung {G['kurz']}", "gruppe": "Fertigung",
                        **q("phase='fertigung' AND json_extract(body,'$.\"bk:gewerk\"')=?", (G["key"],))})
        out.append({"key": "logistik", "name": "Lieferung + Logistik Ziegel", "gruppe": "Logistik",
                    **q(f"biz_step IN ('shipping','transporting','arriving','receiving','storing','picking') AND {brick}")})
        out.append({"key": "mauerwerk", "name": "Mauerwerk (Roboter)", "gruppe": "Montage", **q(f"biz_step='installing' AND {brick}")})
        for G in GEWERKE:
            out.append({"key": G["key"], "name": f"Montage {G['kurz']}", "gruppe": "Montage",
                        **q("phase='bau' AND json_extract(body,'$.\"bk:gewerk\"')=?", (G["key"],))})
        out.append({"key": "abnahme", "name": "Abnahme", "gruppe": "Abnahme", **q("biz_step='accepting'")})
        return out
