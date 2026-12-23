"""SYSTEM 1 – FERTIGUNG (Ziegelwerk)

Bedarf aus dem Zwilling -> Produktion je Charge -> Werks-QS -> Palettieren + QR-Etikett -> Versand.
Jeder Schritt hängt ein EPCIS-Ereignis an die Begleitkarte von Produkt, Charge und Palette an.
Schnittstelle nach außen: nur der Event-Store (Begleitkarte) und der Lieferschein.
"""
import json
import math
import random

from app.core import ids
from app.sim import catalog

PHASE = "fertigung"
LOT_MAX = 420                 # Steine je Brennofen-Charge
TRUCK_PALLETS = 14


class Fertigung:
    def __init__(self, P):
        self.P = P            # Plattform (db, events, clock, rng)

    # ---------------------------------------------------------------- 1 Bedarf
    def bedarf(self):
        db, ev = self.P.db, self.P.events
        rows = db.q("SELECT gtin, kind, COUNT(*) n, SUM(cut) cuts FROM elements WHERE section IS NOT NULL GROUP BY gtin")
        products = self.P.planned_products
        bom = []
        wall_area = 0.0
        for r in rows:
            p = products[r["gtin"]]
            need = math.ceil(r["n"] * (1.03 if p["kind"] != "sturz" else 1.0))
            bom.append(dict(gtin=p["gtin"], name=p["name"], kind=p["kind"], einbauteile=r["n"], zuschnitte=r["cuts"],
                            bestellmenge=need))
        for e in db.q("SELECT dims FROM elements WHERE kind!='sturz' AND section IS NOT NULL"):
            l, t, h = json.loads(e["dims"])
            wall_area += l * h
        mortar_bags = math.ceil(wall_area * catalog.MORTAR_KG_PER_M2 / 25)
        bom.append(dict(gtin=catalog.MORTAR["gtin"], name=catalog.MORTAR["name"], kind="moertel",
                        einbauteile=0, zuschnitte=0, bestellmenge=mortar_bags))
        products[catalog.MORTAR["gtin"]] = catalog.MORTAR
        for b in bom:
            p = products[b["gtin"]]
            db.x("INSERT OR REPLACE INTO products VALUES(?,?,?,?,?,?,?,?,?)",
                 (p["gtin"], p["kind"], p["name"], json.dumps(p["dims"]), p["per_unit"], p["mass_kg"], p["gwp_kg"],
                  json.dumps(p["declared"], ensure_ascii=False), p["ifc_type"]))
            ev.capture("ObjectEvent", "creating_class_instance", phase=PHASE,
                       summary=f"Begleitkarte (Produktpass) angelegt: {p['name']} – Bedarf {b['bestellmenge']} Stk.",
                       subjects=[f"gtin:{p['gtin']}"], action="ADD",
                       quantity_list=[{"epcClass": ids.dl_gtin(p["gtin"]), "quantity": b["bestellmenge"]}],
                       read_point="urn:werk:ziegelwerk-a:erp", extra={"produkt": p["name"], "leistungserklaerung": p["declared"],
                                                                     "gwp_kg_je_stk": p["gwp_kg"], "masse_kg": p["mass_kg"]})
        self.P.clock.advance(hours=4)
        db.set("bom", bom)
        return bom

    # ---------------------------------------------------------------- 2 Produktion + QS + Palettieren
    def produzieren(self, progress=None):
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        bom = db.get("bom") or self.bedarf()
        lot_no = db.get("lot_counter", 1000)
        pal_no = db.get("sscc_counter", 1)
        total = sum(math.ceil(b["bestellmenge"] / LOT_MAX) for b in bom)
        done = 0
        for b in bom:
            p = self.P.planned_products[b["gtin"]]
            remaining = b["bestellmenge"]
            while remaining > 0:
                qty = min(LOT_MAX, remaining)
                lot_no += 1
                ok, lot_no, pal_no = self._produce_lot(p, qty, lot_no, pal_no)
                if ok:
                    remaining -= qty
                done += 1
                if progress:
                    progress(done / max(total, 1), f"Charge {lot_no} – {p['name']}")
        db.set("lot_counter", lot_no)
        db.set("sscc_counter", pal_no)

    def _produce_lot(self, p, qty, lot_no, pal_no, force_ok=False):
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        lot = f"C{lot_no}"
        key = f"{p['gtin']}/{lot}"
        kiln = rng.choice(["Tunnelofen 1", "Tunnelofen 2"])
        temp = round(rng.gauss(1010, 12)) if p["kind"] != "moertel" else None
        clock.advance(hours=6)
        produced = clock.iso()
        db.x("INSERT INTO lots VALUES(?,?,?,?,?,?,?,?,?)", (key, p["gtin"], lot, qty, produced, "in_pruefung", "{}",
                                                          "Ziegelwerk A", kiln))
        extra = {"werk": "Ziegelwerk A", "anlage": kiln if p["kind"] != "moertel" else "Mischanlage"}
        if temp:
            extra["brenntemperatur_C"] = temp
        ev.capture("ObjectEvent", "commissioning", phase=PHASE, action="ADD",
                   summary=f"Charge {lot} produziert ({qty} Stk. {p['name']})",
                   subjects=[f"lot:{key}", f"gtin:{p['gtin']}"],
                   quantity_list=[{"epcClass": ids.dl_lot(p["gtin"], lot), "quantity": qty}],
                   read_point="urn:werk:ziegelwerk-a:produktion", biz_location="urn:werk:ziegelwerk-a", extra=extra)
        # ---- Werks-QS (WPK) nach EN 771-1
        clock.advance(hours=2)
        if p["kind"] == "moertel":
            measured = {"Druckfestigkeit_N_mm2": round(rng.gauss(12.5, 0.8), 1)}
            ok = True
        else:
            fb = round(rng.gauss(12.8, 1.0), 1)
            dh = round(rng.gauss(0.0, 0.35), 2)
            rho = round(rng.gauss(750, 12))
            if not force_ok and rng.random() < 0.08:
                fb = round(rng.uniform(8.6, 9.6), 1)      # Ausreißer: Druckfestigkeit unter Klasse 10
            measured = {"Druckfestigkeit_N_mm2": fb, "Hoehenabweichung_mm": dh, "Rohdichte_kg_m3": rho}
            ok = fb >= 10.0 and abs(dh) <= 1.0
        sensor = [{"type": f"bk:{k}", "value": v} for k, v in measured.items()]
        db.x("UPDATE lots SET qs_status=?, measured=? WHERE lot_key=?",
             ("freigegeben" if ok else "gesperrt", json.dumps(measured), key))
        ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="conformant" if ok else "non_conformant",
                   summary=f"Werks-QS Charge {lot}: {'freigegeben' if ok else 'GESPERRT – Druckfestigkeit < Klasse 10'}",
                   subjects=[f"lot:{key}"], quantity_list=[{"epcClass": ids.dl_lot(p["gtin"], lot), "quantity": qty}],
                   read_point="urn:werk:ziegelwerk-a:labor", sensor=sensor,
                   extra={"pruefnorm": "EN 771-1 / WPK", "deklariert": p["declared"], "gemessen": measured})
        if not ok:
            return False, lot_no, pal_no
        # ---- Palettieren + QR-Etikett
        left = qty
        while left > 0:
            n = min(p["per_unit"], left)
            s = ids.sscc(pal_no)
            pal_no += 1
            left -= n
            db.x("INSERT INTO units VALUES(?,?,?,?,?,?,?,?,?,?)", (s, p["gtin"], key, n, n, "im_werk", "Werk", None, None, None))
            ev.capture("AggregationEvent", "packing", phase=PHASE, action="ADD",
                       summary=f"Palette {s[-6:]} gepackt ({n} Stk.), QR-Etikett gedruckt",
                       subjects=[f"sscc:{s}", f"lot:{key}"], parent_id=ids.dl_sscc(s),
                       child_quantity_list=[{"epcClass": ids.dl_lot(p["gtin"], lot), "quantity": n}],
                       read_point="urn:werk:ziegelwerk-a:verpackung",
                       extra={"qr_inhalt": ids.dl_sscc(s), "etikett": "GS1 Digital Link, QR"})
        return True, lot_no, pal_no

    def nachproduzieren(self, gtin, qty):
        p = self.P.planned_products[gtin]
        lot_no = self.P.db.get("lot_counter", 1000) + 1
        pal_no = self.P.db.get("sscc_counter", 1)
        _, lot_no, pal_no = self._produce_lot(p, qty, lot_no, pal_no, force_ok=True)
        self.P.db.set("lot_counter", lot_no)
        self.P.db.set("sscc_counter", pal_no)

    # ---------------------------------------------------------------- 3 Versand
    def versand(self):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        pallets = db.q("SELECT u.*, p.kind FROM units u JOIN products p ON p.gtin=u.gtin "
                       "WHERE u.status='im_werk' ORDER BY p.kind='moertel' DESC, u.rowid")
        if not pallets:
            return []
        n_del = db.get("delivery_counter", 0)
        deliveries = []
        for i in range(0, len(pallets), TRUCK_PALLETS):
            chunk = pallets[i:i + TRUCK_PALLETS]
            n_del += 1
            ls = f"LS-{2027}-{n_del:04d}"
            clock.advance(hours=1)
            positions = {}
            for u in chunk:
                positions.setdefault((u["gtin"], u["lot_key"]), []).append(u["sscc"])
            lieferschein = {"nummer": ls, "format": "an GS1 DESADV / DIN SPEC 91454 angelehnt",
                            "lieferant": "Ziegelwerk A", "empfaenger": "Baustelle Demo-Haus",
                            "versanddatum": clock.iso(),
                            "positionen": [{"gtin": g, "charge": lk.split('/')[1], "paletten": ss,
                                            "menge": sum(x["qty"] for x in chunk if x["sscc"] in ss)}
                                           for (g, lk), ss in positions.items()]}
            carriers = self.P.carriers()
            carrier = carriers[(n_del - 1) % len(carriers)] if carriers else {"id": None, "name": "Spedition"}
            lieferschein["spedition"] = carrier["name"]
            lieferschein["spedition_org_id"] = carrier["id"]
            for u in chunk:
                db.x("UPDATE units SET status='verladen', location='LKW', delivery=? WHERE sscc=?", (ls, u["sscc"]))
            ev.capture("ObjectEvent", "shipping", phase=PHASE, disposition="in_transit",
                       summary=f"Lieferung {ls} verladen ({len(chunk)} Paletten), digitaler Lieferschein erzeugt",
                       subjects=[f"sscc:{u['sscc']}" for u in chunk] + [f"lot:{u['lot_key']}" for u in chunk] + [f"delivery:{ls}"],
                       epc_list=[ids.dl_sscc(u["sscc"]) for u in chunk], read_point="urn:werk:ziegelwerk-a:versand",
                       extra={"lieferschein": lieferschein})
            deliveries.append(lieferschein)
        db.set("delivery_counter", n_del)
        carriers_map = db.get("carriers") or {}
        for d in deliveries:
            carriers_map[d["nummer"]] = {"org_id": d["spedition_org_id"], "name": d["spedition"]}
        db.set("carriers", carriers_map)
        db.set("deliveries", (db.get("deliveries") or []) + deliveries)
        return deliveries

    # ---------------------------------------------------------------- Rückruf
    def sperren(self, lot_key, grund="Rückruf durch Hersteller"):
        """Charge nachträglich sperren (z. B. Prüfergebnis nachgereicht). Begleitkarte zeigt sofort, wo sie steckt."""
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (lot_key,))
        if not lot:
            raise ValueError("Charge unbekannt")
        if lot["qs_status"] == "gesperrt":
            raise ValueError("Charge ist bereits gesperrt")
        clock.advance(hours=1)
        db.x("UPDATE lots SET qs_status='gesperrt' WHERE lot_key=?", (lot_key,))
        verbaut = db.q("SELECT guid FROM elements WHERE lot_key=? AND status NOT IN ('geplant','rueckgebaut')", (lot_key,))
        unterwegs = db.q("SELECT sscc, status FROM units WHERE lot_key=? AND status NOT IN ('leer','reklamiert')", (lot_key,))
        db.x("UPDATE units SET status='gesperrt' WHERE lot_key=? AND status IN ('im_werk','gelagert','angenommen','bereitgestellt')", (lot_key,))
        iss = self.P.issue("rueckruf", f"Rückruf Charge {lot['lot']}: {len(verbaut)} verbaute Steine prüfen", [v["guid"] for v in verbaut])
        ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="non_conformant",
                   summary=f"Charge {lot['lot']} gesperrt ({grund}) – {len(unterwegs)} Paletten und {len(verbaut)} verbaute Steine betroffen",
                   subjects=[f"lot:{lot_key}"] + [f"sscc:{u['sscc']}" for u in unterwegs],
                   read_point="urn:werk:ziegelwerk-a:labor", extra={"grund": grund, "issue": iss, "verbaut": len(verbaut),
                                                                   "gemessen": json.loads(lot["measured"] or "{}")})
        return {"verbaut": len(verbaut), "paletten": len(unterwegs)}
