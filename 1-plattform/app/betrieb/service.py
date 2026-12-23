"""SYSTEM 3 – BETRIEB & RÜCKBAU

Betrieb : Begehungen, Schadensmeldung mit Rückverfolgung über die Charge, Umbau (Öffnung herstellen).
Rückbau : Optionen aus den Zwillingsdaten bewerten (Wiederverwendung / Recycling / Deponie, CO2),
          Rückbau in umgekehrter Verlegereihenfolge ausführen, wiederverwendbare Steine erhalten
          eine neue Begleitkarte (Re-Use-Charge) -> nächster Lebenszyklus.
"""
import json
import math
import time

import numpy as np

from app.core import ids

PHASE = "betrieb"

OPTIONS = {
    "A": dict(name="Konventioneller Abbruch", beschreibung="Bagger, Mischabbruch, Sortierung im Recyclingwerk",
              reuse_share=0.0, recycle_share=0.82, dauer_tage=2, kosten_eur_je_t=28, zwilling_noetig=False),
    "B": dict(name="Selektiver Rückbau (manuell)", beschreibung="Steine einzeln lösen, Dünnbettfuge aufstemmen",
              reuse_share=0.35, recycle_share=0.95, dauer_tage=9, kosten_eur_je_t=95, zwilling_noetig=False),
    "C": dict(name="Robotischer Rückbau mit Zwilling", beschreibung="umgekehrte Verlegereihenfolge, bekannte Posen, "
                                                                   "Fuge sägen, Steine nach Charge sortieren",
              reuse_share=0.85, recycle_share=0.98, dauer_tage=5, kosten_eur_je_t=70, zwilling_noetig=True),
}


class Betrieb:
    def __init__(self, P):
        self.P = P

    # ================================================================ Betrieb
    def jahr(self):
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        clock.advance(days=365)
        year = clock.now().year
        ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="conformant",
                   summary=f"Jährliche Gebäudebegehung {year}: keine Auffälligkeiten an der Gebäudehülle",
                   subjects=["building"], read_point="urn:fm:hausverwaltung")
        return {"jahr": year}

    def schaden(self, guid=None, beschreibung=None, foto=None, sim=True):
        """Riss an einem Stein melden -> über die Charge alle Steine derselben Charge finden."""
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        if guid is None:
            cand = db.q("SELECT guid FROM elements WHERE kind='ziegel' AND status='abgenommen'")
            if not cand:
                raise RuntimeError("Keine abgenommenen Steine vorhanden.")
            guid = rng.choice(cand)["guid"]
        e = db.one("SELECT * FROM elements WHERE guid=?", (guid,))
        clock.advance(days=rng.randint(10, 120) if sim else 0, minutes=5)
        iss = self.P.issue("fm", f"{beschreibung or 'Riss'} gemeldet: {e['wall_name']}, Schicht {e['course'] + 1}", [guid])
        db.x("UPDATE elements SET status='beschaedigt' WHERE guid=?", (guid,))
        ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="damaged",
                   summary=f"Schaden gemeldet: {beschreibung or 'Riss'} ({e['wall_name']}, Schicht {e['course'] + 1}) – Begleitkarte wird ausgewertet",
                   subjects=[f"el:{guid}", f"wall:{e['wall']}"], read_point="urn:fm:scanner-app", extra={"issue": iss, "foto": foto})
        if not sim:      # Echtbetrieb: Rückverfolgung anzeigen, Bewertung macht der Sachverständige
            same = db.q("SELECT guid FROM elements WHERE lot_key=? AND guid!=? AND status='abgenommen'", (e["lot_key"], guid))
            lot = db.one("SELECT * FROM lots WHERE lot_key=?", (e["lot_key"],))
            db.xmany("UPDATE elements SET status='in_pruefung' WHERE guid=?", [(x["guid"],) for x in same])
            return {"element": guid, "issue": iss, "charge": lot["lot"] if lot else None, "gleiche_charge": [x["guid"] for x in same]}
        same = db.q("SELECT guid FROM elements WHERE lot_key=? AND guid!=? AND status='abgenommen'", (e["lot_key"], guid))
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (e["lot_key"],))
        db.xmany("UPDATE elements SET status='in_pruefung' WHERE guid=?", [(s["guid"],) for s in same])
        clock.advance(days=3)
        ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="conformant",
                   summary=f"Rückverfolgung: Charge {lot['lot']} (QS {json.loads(lot['measured']).get('Druckfestigkeit_N_mm2')} N/mm², "
                           f"verlegt bei {json.loads(e['pose'] or '{}') and 'bekannter Pose'}) – {len(same)} weitere Steine geprüft, "
                           f"Ursache: Setzung, kein Materialfehler",
                   subjects=[f"lot:{e['lot_key']}", f"el:{guid}"] + [f"el:{s['guid']}" for s in same],
                   read_point="urn:fm:sachverstaendiger",
                   extra={"charge": lot["lot"], "betroffen": len(same), "ergebnis": "Materialfehler ausgeschlossen"})
        db.xmany("UPDATE elements SET status='abgenommen' WHERE guid=?", [(s["guid"],) for s in same])
        clock.advance(days=7)
        ev.capture("ObjectEvent", "repairing", phase=PHASE,
                   summary="Riss saniert (verpresst und überputzt)", subjects=[f"el:{guid}"],
                   read_point="urn:fm:handwerker", extra={"issue": iss})
        db.x("UPDATE elements SET status='abgenommen', verified=COALESCE(verified,'') || ' | Riss saniert' WHERE guid=?", (guid,))
        self.P.close_issue(iss)
        return {"element": guid, "charge": lot["lot"], "gleiche_charge": [s["guid"] for s in same]}

    def umbau(self, guid=None, breite=1.0, hoehe=2.0):
        """Neue Türöffnung um einen gewählten Stein herum herstellen; Steine werden ausgebaut und eingelagert."""
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        if guid is None:
            cand = db.q("SELECT guid FROM elements WHERE wall_name LIKE 'Innenwand%' AND course=1 AND status='abgenommen'")
            if not cand:
                cand = db.q("SELECT guid FROM elements WHERE course=1 AND status='abgenommen' AND kind='ziegel'")
            guid = cand[len(cand) // 3]["guid"]
        e = db.one("SELECT * FROM elements WHERE guid=?", (guid,))
        Me = np.array(json.loads(e["matrix"])).reshape(4, 4)
        le = json.loads(e["dims"])[0]
        sel = []
        for r in db.q("SELECT * FROM elements WHERE wall=? AND status='abgenommen'", (e["wall"],)):
            M = np.array(json.loads(r["matrix"])).reshape(4, 4)
            l = json.loads(r["dims"])[0]
            dx = float(np.dot(M[:3, 3] - Me[:3, 3], Me[:3, 0])) + l / 2 - le / 2
            if abs(dx) < breite / 2 + l / 2 - 0.05 and r["course"] < round(hoehe / 0.25):
                sel.append(r)
        clock.advance(days=rng.randint(200, 800))
        ev.capture("ObjectEvent", "other", phase=PHASE,
                   summary=f"Umbau geplant: neue Öffnung {breite:.2f} x {hoehe:.2f} m in {e['wall_name']} "
                           f"– Zwilling zeigt {len(sel)} betroffene Steine",
                   subjects=["building", f"wall:{e['wall']}"], read_point="urn:fm:planung",
                   extra={"typ": "umbau", "betroffen": [r["guid"] for r in sel]})
        for r in sel:
            clock.advance(minutes=10)
            reusable = not r["cut"] and r["kind"] == "ziegel"
            disp = "Wiederverwendung (eingelagert)" if reusable else "Recycling"
            db.x("UPDATE elements SET status='ausgebaut', disposition=? WHERE idx=?", (disp, r["idx"]))
            ev.capture("ObjectEvent", "removing", phase=PHASE, disposition="available" if reusable else "inactive",
                       summary=f"Umbau: Stein {r['seq'] + 1} ausgebaut → {disp}", subjects=[f"el:{r['guid']}"],
                       read_point="urn:fm:handwerker", extra={"verwertung": disp})
        return {"wand": e["wall_name"], "ausgebaut": len(sel)}

    # ================================================================ Rückbau
    def optionen(self):
        db = self.P.db
        els = db.q("SELECT e.*, p.mass_kg, p.gwp_kg, p.name pname, l.qs_status, l.measured FROM elements e "
                   "JOIN products p ON p.gtin=e.gtin LEFT JOIN lots l ON l.lot_key=e.lot_key "
                   "WHERE e.status IN ('abgenommen','in_pruefung','beschaedigt')")
        if not els:
            raise RuntimeError("Kein Bestand im Gebäude (erst bauen / abnehmen).")
        geeignet = [e for e in els if e["kind"] == "ziegel" and not e["cut"] and e["status"] == "abgenommen"
                    and e["qs_status"] == "freigegeben" and "Riss" not in (e["verified"] or "")]
        mass_t = sum(e["mass_kg"] for e in els) / 1000
        gwp_reuse_each = sum(e["gwp_kg"] for e in geeignet) / max(len(geeignet), 1)
        bestand = {}
        for e in els:
            b = bestand.setdefault(e["pname"], {"anzahl": 0, "masse_t": 0.0, "zuschnitte": 0})
            b["anzahl"] += 1; b["masse_t"] += e["mass_kg"] / 1000; b["zuschnitte"] += e["cut"]
        res = {"bestand": [{"produkt": k, "anzahl": v["anzahl"], "masse_t": round(v["masse_t"], 2),
                            "zuschnitte": v["zuschnitte"]} for k, v in bestand.items()],
               "gesamt": {"elemente": len(els), "masse_t": round(mass_t, 2), "wiederverwendbar_geeignet": len(geeignet),
                          "chargen": len({e["lot_key"] for e in els})},
               "optionen": []}
        for key, o in OPTIONS.items():
            n_reuse = int(len(geeignet) * o["reuse_share"])
            rest = len(els) - n_reuse
            n_rec = int(rest * o["recycle_share"])
            n_dep = rest - n_rec
            co2 = n_reuse * gwp_reuse_each
            res["optionen"].append(dict(key=key, **o, wiederverwendung=n_reuse, recycling=n_rec, deponie=n_dep,
                                        co2_eingespart_kg=round(co2), kosten_eur=round(mass_t * o["kosten_eur_je_t"]),
                                        wiederverwendungsquote=round(100 * n_reuse / len(els), 1)))
        self.P.db.set("rueckbau_optionen", res)
        return res

    def rueckbau(self, option="C", progress=None, delay=0.0, stop=None):
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        res = self.optionen()
        o = next(x for x in res["optionen"] if x["key"] == option)
        els = db.q("SELECT e.*, l.qs_status FROM elements e LEFT JOIN lots l ON l.lot_key=e.lot_key "
                   "WHERE e.status IN ('abgenommen','in_pruefung','beschaedigt') ORDER BY e.seq DESC")
        geeignet = [e for e in els if e["kind"] == "ziegel" and not e["cut"] and e["status"] == "abgenommen"
                    and e["qs_status"] == "freigegeben" and "Riss" not in (e["verified"] or "")]
        reuse_ids = {e["guid"] for e in rng.sample(geeignet, o["wiederverwendung"])} if o["wiederverwendung"] else set()
        clock.advance(days=365 * 40)
        ev.capture("ObjectEvent", "other", phase=PHASE,
                   summary=f"Rückbau beschlossen: Option {option} – {o['name']} "
                           f"(Wiederverwendung {o['wiederverwendung']}, Recycling {o['recycling']}, Deponie {o['deponie']})",
                   subjects=["building"], read_point="urn:fm:eigentuemer", extra={"typ": "rueckbauplan", "option": o})
        rest = [e for e in els if e["guid"] not in reuse_ids]
        rec_ids = {e["guid"] for e in rest[:o["recycling"]]}
        robot = "R1" if option == "C" else ("Bagger" if option == "A" else "Rückbau-Team")
        reuse_list = []
        for n, e in enumerate(els):
            if stop and stop():
                return
            if e["guid"] in reuse_ids:
                verw, disp = "Wiederverwendung", "available"
                reuse_list.append(e)
            elif e["guid"] in rec_ids:
                verw, disp = "Recycling (Ziegelsplitt)", "inactive"
            else:
                verw, disp = "Deponie", "destroyed"
            clock.advance(seconds=55 if option == "C" else 20)
            db.x("UPDATE elements SET status='rueckgebaut', disposition=? WHERE idx=?", (verw, e["idx"]))
            ev.capture("ObjectEvent", "disassembling" if option != "A" else "destroying", phase=PHASE, disposition=disp,
                       summary=f"Rückbau {robot}: Element {e['seq'] + 1} → {verw}",
                       subjects=[f"el:{e['guid']}"], read_point=f"urn:rueckbau:{robot.lower()}",
                       extra={"verwertung": verw, "reihenfolge": "umgekehrte Verlegereihenfolge" if option == "C" else "-"})
            if robot == "R1":
                self.P.set_robot("R1", status="Rückbau", element=e["idx"])
            if progress:
                progress((n + 1) / len(els), f"Rückbau Option {option}: {n + 1}/{len(els)}")
            if delay:
                time.sleep(delay)
        if reuse_list:
            # Neue Begleitkarte: Re-Use-Charge (zweiter Lebenszyklus)
            by_gtin = {}
            for e in reuse_list:
                by_gtin.setdefault(e["gtin"], []).append(e)
            for g, items in by_gtin.items():
                lot = f"RU{clock.now():%Y%m}"
                key = f"{g}/{lot}"
                db.x("INSERT OR REPLACE INTO lots VALUES(?,?,?,?,?,?,?,?,?)",
                     (key, g, lot, len(items), clock.iso(), "freigegeben", json.dumps({"Herkunft": "Rückbau Demo-Haus"}),
                      "Rückbau Demo-Haus", "-"))
                ev.capture("TransformationEvent", "commissioning", phase=PHASE,
                           summary=f"Re-Use-Charge {lot}: {len(items)} geprüfte Steine erhalten neue Begleitkarte "
                                   f"(Vorgeschichte verknüpft)",
                           subjects=[f"lot:{key}"] + [f"el:{e['guid']}" for e in items],
                           extra={"herkunft_bauteile": [ids.dl_element(e["guid"]) for e in items[:20]] + ["..."],
                                  "outputCharge": ids.dl_lot(g, lot), "pruefung": "Sichtprüfung + Stichprobe Druckfestigkeit"})
        self.P.set_robot("R1", status="fertig", element=None)
        db.set("rueckbau_done", option)

    # ================================================================ Einzelaktionen (Scanner-App)
    def begehung(self, befund="ohne Befund", foto=None, wall=None):
        subjects = ["building"] + ([f"wall:{wall}"] if wall else [])
        self.P.clock.advance(minutes=30)
        self.P.events.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="conformant" if befund == "ohne Befund" else "damaged",
                              summary=f"Begehung: {befund}", subjects=subjects, read_point="urn:fm:scanner-app",
                              extra={"befund": befund, "foto": foto})

    def instandgesetzt(self, guid, massnahme="saniert"):
        db = self.P.db
        e = db.one("SELECT * FROM elements WHERE guid=?", (guid,))
        if not e or e["status"] not in ("beschaedigt", "in_pruefung"):
            raise RuntimeError("Element ist nicht als beschädigt markiert")
        self.P.clock.advance(minutes=30)
        self.P.events.capture("ObjectEvent", "repairing", phase=PHASE, summary=f"Schaden behoben: {massnahme}",
                              subjects=[f"el:{guid}"], read_point="urn:fm:scanner-app", extra={"massnahme": massnahme})
        db.x("UPDATE elements SET status='abgenommen', verified=COALESCE(verified,'') || ' | instandgesetzt' WHERE guid=?", (guid,))
        db.x("UPDATE elements SET status='abgenommen' WHERE lot_key=? AND status='in_pruefung'", (e["lot_key"],))
        for i in db.q("SELECT guid, elements FROM issues WHERE status='offen'"):
            if guid in json.loads(i["elements"]):
                self.P.close_issue(i["guid"])

    def ausbauen(self, guid, verwertung="Wiederverwendung"):
        db = self.P.db
        e = db.one("SELECT * FROM elements WHERE guid=?", (guid,))
        if not e or e["status"] in ("geplant", "rueckgebaut", "ausgebaut"):
            raise RuntimeError("Element ist nicht verbaut")
        if verwertung == "Wiederverwendung" and (e["cut"] or e["kind"] != "ziegel"):
            raise RuntimeError("Zuschnitte und Stürze sind nicht zur Wiederverwendung freigegeben")
        self.P.clock.advance(minutes=2)
        disp = {"Wiederverwendung": "available", "Recycling (Ziegelsplitt)": "inactive", "Deponie": "destroyed"}.get(verwertung, "inactive")
        db.x("UPDATE elements SET status='rueckgebaut', disposition=? WHERE guid=?", (verwertung, guid))
        self.P.events.capture("ObjectEvent", "disassembling", phase=PHASE, disposition=disp,
                              summary=f"Rückbau: Element {e['seq'] + 1} ({e['wall_name']}) → {verwertung}",
                              subjects=[f"el:{guid}", f"wall:{e['wall']}"], read_point="urn:rueckbau:scanner-app",
                              extra={"verwertung": verwertung})
