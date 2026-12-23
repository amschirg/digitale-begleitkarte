"""PRO – Live-Verfolgung der Produktion im Ziegelwerk.

Die Chargen laufen in Echtzeit (beschleunigt) durch die Produktionslinie:
Aufbereitung → Formgebung → Trocknung → Brennen → Werks-QS → Palettieren + QR.
Jeder Stationswechsel wird als Ereignis an die Begleitkarte der Charge gehängt; der Tunnelofen
liefert eine laufende Temperaturkurve. Am Ende entstehen Charge, Prüfwerte und Paletten
genau wie in der Basis-Fertigung (gleiche Funktion).
"""
import math
import threading
import time

from app.core import ids

STAGES = [("aufbereitung", "Aufbereitung", 6), ("formgebung", "Formgebung (Strangpresse)", 8),
          ("trocknung", "Trocknung (Kammertrockner)", 14), ("brennen", "Brennen (Tunnelofen)", 18),
          ("qs", "Werks-QS (Labor)", 5), ("palettieren", "Palettieren + QR-Etikett", 5)]
LOT_MAX = 420


class ProduktionLive:
    def __init__(self, P):
        self.P = P
        self.lock = threading.RLock()
        self.thread = None
        self.reset()
        self.load()

    def reset(self):
        with self.lock:
            self.running = False
            self.queue, self.active, self.done = [], [], []
            self.kiln = []          # (t, °C)
            self.t = 0
            self.speed = 1.0
            self.stats = {"steine": 0, "chargen": 0, "gesperrt": 0, "paletten": 0}

    # ------------------------------------------------------------ Speichern / Laden
    # Der Live-Zustand (Ofenkurve, fertige Chargen, Kennzahlen) wird in der Datenbank gesichert, damit er einen Neustart
    # (z. B. docker compose up --build) und das Zurücksetzen einzelner Schritte übersteht.
    def save(self):
        with self.lock:
            snap = {"kiln": self.kiln[-240:], "done": self.done[-60:], "stats": self.stats, "t": self.t}
        self.P.db.set("prod_live", snap)

    def load(self):
        snap = self.P.db.get("prod_live")
        with self.lock:
            if snap:
                self.kiln = [tuple(x) for x in snap.get("kiln", [])]
                self.done = snap.get("done", [])
                self.stats = snap.get("stats", self.stats)
                self.t = snap.get("t", 0)
            elif self.P.db.get("model_info"):
                # Produktion lief ohne Live-Ansicht (Knopf „Produktion“ / Automatik): Chargen aus den Daten zeigen
                lots = self.P.db.q("SELECT lot, gtin, qty, qs_status FROM lots ORDER BY lot")
                prod = {g: p["name"] for g, p in (getattr(self.P, "planned_products", None) or {}).items()}
                self.done = [{"lot": l["lot"], "gtin": l["gtin"], "qty": l["qty"], "produkt": prod.get(l["gtin"], l["gtin"]),
                              "ergebnis": "freigegeben" if l["qs_status"] == "freigegeben" else "gesperrt"} for l in lots][-60:]
                self.stats = {"steine": sum(l["qty"] for l in lots if l["qs_status"] == "freigegeben"), "chargen": len(lots),
                              "gesperrt": sum(1 for l in lots if l["qs_status"] != "freigegeben"),
                              "paletten": self.P.db.one("SELECT COUNT(*) n FROM units")["n"]}

    def state(self):
        if not self.running and not self.done and not self.queue:
            self.load()
        with self.lock:
            return {"running": self.running, "t": self.t, "stages": [{"key": k, "label": l, "dauer": d} for k, l, d in STAGES],
                    "queue": self.queue[:30], "queue_n": len(self.queue), "active": self.active, "done": self.done[-30:],
                    "kiln": self.kiln[-240:], "stats": self.stats, "speed": self.speed,
                    "auslastung": round(100 * len(self.active) / len(STAGES))}

    def start(self, actor=None):
        db = self.P.db
        bom = db.get("bom")
        if not bom:
            bom = self.P.fertigung.bedarf()
        with self.lock:
            if self.running:
                raise RuntimeError("Produktion läuft bereits")
            if not self.queue and not self.active:
                if "produktion" in (db.get("phases_done") or []) or db.one("SELECT 1 FROM lots LIMIT 1"):
                    raise RuntimeError("Die Fertigung für dieses Modell ist bereits abgeschlossen. "
                                       "Zum erneuten Live-Durchlauf das Modell neu laden.")
                lot_no = db.get("lot_counter", 1000)
                for b in bom:
                    p = self.P.planned_products[b["gtin"]]
                    rest = b["bestellmenge"]
                    while rest > 0:
                        q = min(LOT_MAX, rest)
                        rest -= q
                        lot_no += 1
                        self.queue.append({"lot_no": lot_no, "lot": f"C{lot_no}", "gtin": p["gtin"], "produkt": p["name"],
                                           "kind": p["kind"], "qty": q})
                db.set("lot_counter", lot_no)
            self.running = True
        self.actor = actor
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        self.save()

    def _event(self, job, stage_label, extra=None):
        key = f"{job['gtin']}/{job['lot']}"
        self.P.events.capture("ObjectEvent", "other", phase="fertigung",
                              summary=f"Charge {job['lot']}: {stage_label} ({job['qty']} Stk. {job['produkt'].split('(')[0].strip()})",
                              subjects=[f"lot:{key}", f"gtin:{job['gtin']}"],
                              quantity_list=[{"epcClass": ids.dl_lot(job["gtin"], job["lot"]), "quantity": job["qty"]}],
                              read_point=f"urn:werk:ziegelwerk-a:{job['stage']}",
                              extra={"typ": "produktion", "station": stage_label, **(extra or {})}, actor=self.actor)

    def _run(self):
        self.P.events.set_actor(getattr(self, "actor", None))
        F = self.P.fertigung
        while self.running:
            time.sleep(0.25 / max(self.speed, 0.1))
            with self.lock:
                self.t += 1
                # Ofentemperatur (Leerlauf ~ 940 °C, mit Charge Rampe auf ~1010 °C)
                firing = [j for j in self.active if j["stage"] == "brennen"]
                target = 1010 if firing else 940
                last = self.kiln[-1][1] if self.kiln else 930
                temp = last + (target - last) * 0.08 + self.P.rng.gauss(0, 1.6)
                self.kiln.append((self.t, round(temp, 1)))
                if len(self.kiln) > 600:
                    del self.kiln[:-600]
                # Fortschritt
                occupied = {j["stage"] for j in self.active}
                finished = []
                for j in sorted(self.active, key=lambda x: -[s[0] for s in STAGES].index(x["stage"])):
                    idx = [s[0] for s in STAGES].index(j["stage"])
                    j["progress"] = min(1.0, j["progress"] + 1 / STAGES[idx][2])
                    if j["stage"] == "brennen":
                        j["max_temp"] = max(j.get("max_temp", 0), temp)
                    if j["progress"] >= 1.0:
                        if idx == len(STAGES) - 1:
                            finished.append(j)
                        elif STAGES[idx + 1][0] not in occupied:
                            occupied.discard(j["stage"])
                            j["stage"], j["progress"] = STAGES[idx + 1][0], 0.0
                            occupied.add(j["stage"])
                            j["pending_event"] = STAGES[idx + 1][1]
                if self.queue and "aufbereitung" not in occupied:
                    j = self.queue.pop(0)
                    j.update(stage="aufbereitung", progress=0.0, pending_event=STAGES[0][1])
                    self.active.append(j)
                for j in finished:
                    self.active.remove(j)
                pending = [(j, j.pop("pending_event")) for j in self.active if "pending_event" in j]
            for j, label in pending:
                extra = {"ofentemperatur_C": round(j.get("max_temp", 0), 1)} if j["stage"] == "qs" else None
                self._event(j, label, extra)
            for j in finished:
                p = self.P.planned_products[j["gtin"]]
                pal_no = self.P.db.get("sscc_counter", 1)
                ok, _, pal_no = F._produce_lot(p, j["qty"], j["lot_no"], pal_no)
                self.P.db.set("sscc_counter", pal_no)
                with self.lock:
                    j["ergebnis"] = "freigegeben" if ok else "gesperrt"
                    self.done.append(j)
                    self.stats["chargen"] += 1
                    if ok:
                        self.stats["steine"] += j["qty"]
                        self.stats["paletten"] = self.P.db.one("SELECT COUNT(*) n FROM units")["n"]
                    else:
                        self.stats["gesperrt"] += 1
                        lot_no = self.P.db.get("lot_counter", 1000) + 1
                        self.P.db.set("lot_counter", lot_no)
                        self.queue.append({**{k: j[k] for k in ("gtin", "produkt", "kind", "qty")}, "lot_no": lot_no,
                                           "lot": f"C{lot_no}", "ersatz_fuer": j["lot"]})
            if self.t % 8 == 0 or finished:
                self.save()
            with self.lock:
                if self.running and not self.queue and not self.active:   # nur bei regulärem Ende (nicht nach Stopp/Zurücksetzen)
                    self.running = False
                    self.save()
                    self.P.mark("produktion")
