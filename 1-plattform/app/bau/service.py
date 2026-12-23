"""SYSTEM 2 – BAUPHASE (Baustelle)

Jeder Schritt gibt es als Einzelaktion – ausgelöst von einer Person (Scanner-App), einem echten
Roboter (Roboter-API) oder der Simulation:

  Lieferung   transport_start / transport_arrive (Spedition), receive_one (Warenannahme)
  Logistik    store_one (Einlagern), stage_one (am Roboter bereitstellen)
  Bauablauf   assign (Abschnitt an Roboter) -> record_installation (je Stein) -> verify (Scan/Prüfer)
              -> rework (Nacharbeit) -> release (Freigabe + Übergabepaket an den nächsten Roboter)
  Abnahme     abnahme

Die Batch-Methoden (anlieferung, lagern, bauen) spielen dieselben Einzelaktionen automatisch ab.
"""
import json
import math
import time

import numpy as np

from app.core import bus, ids
from app.sim import catalog

PHASE = "bau"
TOL_MM = 5.0
STATES = ["offen", "zugewiesen", "in_arbeit", "fertig_gemeldet", "nacharbeit", "geprueft", "freigegeben"]


class BauError(Exception):
    pass


class Bau:
    def __init__(self, P):
        self.P = P
        self._cache = {}      # Roboter -> {gtin: Palette}
        self._mortar = {}     # Roboter -> [Palette, Zähler]

    # ================================================================ Hilfen
    def _unit(self, sscc):
        u = self.P.db.one("SELECT * FROM units WHERE sscc=?", (sscc,))
        if not u:
            raise BauError(f"Palette {sscc} unbekannt")
        return u

    def sections(self):
        st = self.P.db.get("sections") or {}
        rows = self.P.db.q("SELECT section, COUNT(*) n, SUM(status='geplant') offen, "
                           "SUM(status IN ('sensorisch_bestaetigt','extern_verifiziert','abgenommen')) fertig, "
                           "SUM(status='abweichend') abw, GROUP_CONCAT(DISTINCT storey) storeys FROM elements WHERE section IS NOT NULL GROUP BY section ORDER BY section")
        out = []
        for r in rows:
            s = st.get(str(r["section"]), {})
            out.append({"section": r["section"], "nr": r["section"] + 1, "n": r["n"], "offen": r["offen"], "fertig": r["fertig"],
                        "abweichend": r["abw"], "geschoss": r["storeys"], "state": s.get("state", "offen"),
                        "robot": s.get("robot"), "paket": s.get("paket")})
        return out

    def _set_section(self, sec, **kw):
        st = self.P.db.get("sections") or {}
        st.setdefault(str(sec), {"state": "offen"}).update(kw)
        self.P.db.set("sections", st)

    def _section_state(self, sec):
        return (self.P.db.get("sections") or {}).get(str(sec), {}).get("state", "offen")

    # ================================================================ Lieferung
    def transport_start(self, ls, actor=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        units = db.q("SELECT * FROM units WHERE delivery=? AND status='verladen'", (ls,))
        if not units:
            raise BauError(f"Lieferung {ls}: keine verladenen Paletten")
        clock.advance(hours=3)
        db.x("UPDATE units SET status='unterwegs', location='LKW unterwegs' WHERE delivery=? AND status='verladen'", (ls,))
        ev.capture("ObjectEvent", "transporting", phase=PHASE, disposition="in_transit",
                   summary=f"Lieferung {ls} abgeholt, unterwegs zur Baustelle ({len(units)} Paletten)",
                   subjects=[f"sscc:{u['sscc']}" for u in units] + [f"delivery:{ls}"],
                   epc_list=[ids.dl_sscc(u["sscc"]) for u in units], read_point="urn:spedition:fahrer-app",
                   extra={"lieferschein": ls}, actor=actor)

    def transport_arrive(self, ls, actor=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        units = db.q("SELECT * FROM units WHERE delivery=? AND status IN ('verladen','unterwegs')", (ls,))
        if not units:
            raise BauError(f"Lieferung {ls}: nichts unterwegs")
        clock.advance(hours=2)
        db.x("UPDATE units SET status='angeliefert', location='Zufahrt Baustelle' WHERE delivery=? AND status IN ('verladen','unterwegs')", (ls,))
        ev.capture("ObjectEvent", "arriving", phase=PHASE, summary=f"Lieferung {ls} an der Baustelle abgeladen",
                   subjects=[f"delivery:{ls}"] + [f"sscc:{u['sscc']}" for u in units],
                   epc_list=[ids.dl_sscc(u["sscc"]) for u in units], biz_location="urn:baustelle:demo-haus:zufahrt",
                   extra={"lieferschein": ls}, actor=actor)

    def receive_one(self, sscc, ok=True, actor=None, grund=None, foto=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        u = self._unit(sscc)
        if u["status"] not in ("verladen", "unterwegs", "angeliefert"):
            raise BauError(f"Palette ist im Status „{u['status']}“ – Warenannahme nicht möglich")
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (u["lot_key"],))
        if ok and lot["qs_status"] != "freigegeben":
            raise BauError(f"Charge {lot['lot']} ist {lot['qs_status']} – Palette darf nicht angenommen werden. Bitte reklamieren.")
        clock.advance(minutes=4)
        if ok:
            db.x("UPDATE units SET status='angenommen', location='Warenannahme' WHERE sscc=?", (sscc,))
            ev.capture("ObjectEvent", "receiving", phase=PHASE, disposition="conformant",
                       summary=f"Palette {sscc[-6:]} angenommen (QR gescannt, Lieferschein ok)",
                       subjects=[f"sscc:{sscc}", f"lot:{u['lot_key']}"], epc_list=[ids.dl_sscc(sscc)],
                       read_point="urn:baustelle:demo-haus:warenannahme",
                       extra={"pruefung": {"lieferschein_abgleich": "ok", "sichtpruefung": "ok", "charge_qs": lot["qs_status"]},
                              "foto": foto}, actor=actor)
        else:
            db.x("UPDATE units SET status='reklamiert', location='Rücktransport' WHERE sscc=?", (sscc,))
            ev.capture("ObjectEvent", "receiving", phase=PHASE, disposition="damaged",
                       summary=f"Palette {sscc[-6:]} reklamiert ({grund or 'beschädigt'}) – Nachlieferung angefordert",
                       subjects=[f"sscc:{sscc}", f"lot:{u['lot_key']}"], epc_list=[ids.dl_sscc(sscc)],
                       read_point="urn:baustelle:demo-haus:warenannahme",
                       extra={"pruefung": {"lieferschein_abgleich": "ok", "befund": grund or "Bruch > 10 %"}, "foto": foto},
                       actor=actor)
            self.P.fertigung.nachproduzieren(u["gtin"], u["qty"])
            self.P.fertigung.versand()

    def anlieferung(self, progress=None):
        """Simulation: alle verladenen Lieferungen zustellen und annehmen (4 % Bruch)."""
        db, rng = self.P.db, self.P.rng
        for _ in range(5):
            dels = sorted({u["delivery"] for u in db.q("SELECT delivery FROM units WHERE status IN ('verladen','unterwegs','angeliefert')")})
            if not dels:
                break
            for ls in dels:
                if db.one("SELECT 1 FROM units WHERE delivery=? AND status='verladen'", (ls,)):
                    self.transport_start(ls)
                if db.one("SELECT 1 FROM units WHERE delivery=? AND status IN ('verladen','unterwegs')", (ls,)):
                    self.transport_arrive(ls)
                units = db.q("SELECT sscc FROM units WHERE delivery=? AND status='angeliefert'", (ls,))
                for i, u in enumerate(units):
                    self.receive_one(u["sscc"], ok=rng.random() >= 0.04, grund="Bruch > 10 % (Sichtprüfung)")
                    if progress:
                        progress(None, f"Warenannahme {ls}: Palette {i + 1}/{len(units)}")

    # ================================================================ Baustellenlogistik
    def store_one(self, sscc, actor=None, zone=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        u = self._unit(sscc)
        if u["status"] != "angenommen":
            raise BauError(f"Palette ist „{u['status']}“ – nur angenommene Paletten können eingelagert werden")
        zones = db.get("zones") or {}
        if not zone:
            zone = zones.get(u["gtin"]) or chr(ord("A") + len(set(zones.values())))
        zones.setdefault(u["gtin"], zone)
        db.set("zones", zones)
        slot = db.one("SELECT COUNT(*) n FROM units WHERE zone=?", (zone,))["n"]
        db.x("UPDATE units SET status='gelagert', location=?, zone=?, slot=? WHERE sscc=?", (f"Lagerzone {zone}", zone, slot, sscc))
        clock.advance(minutes=3)
        ev.capture("ObjectEvent", "storing", phase=PHASE,
                   summary=f"Palette {sscc[-6:]} in Lagerzone {zone}, Platz {slot + 1} abgestellt",
                   subjects=[f"sscc:{sscc}"], epc_list=[ids.dl_sscc(sscc)],
                   biz_location=f"urn:baustelle:demo-haus:lagerzone-{zone}", extra={"lagerplatz": f"{zone}-{slot + 1}"}, actor=actor)

    def lagern(self):
        for u in self.P.db.q("SELECT u.sscc FROM units u JOIN products p ON p.gtin=u.gtin WHERE u.status='angenommen' ORDER BY p.kind, u.gtin, u.rowid"):
            self.store_one(u["sscc"])

    def stage_one(self, sscc, robot, actor=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        u = self._unit(sscc)
        if u["status"] not in ("gelagert", "angenommen"):
            raise BauError(f"Palette ist „{u['status']}“ – Bereitstellung nicht möglich")
        lot = db.one("SELECT qs_status, lot FROM lots WHERE lot_key=?", (u["lot_key"],))
        if lot["qs_status"] != "freigegeben":
            raise BauError(f"Charge {lot['lot']} ist gesperrt – nicht bereitstellen")
        clock.advance(minutes=6)
        db.x("UPDATE units SET status='bereitgestellt', location=? WHERE sscc=?", (f"Arbeitsbereich {robot}", sscc))
        ev.capture("ObjectEvent", "picking", phase=PHASE,
                   summary=f"Palette {sscc[-6:]} an {robot} bereitgestellt",
                   subjects=[f"sscc:{sscc}", f"robot:{robot}"], epc_list=[ids.dl_sscc(sscc)],
                   biz_location=f"urn:baustelle:demo-haus:arbeitsbereich-{robot}", actor=actor)
        return db.one("SELECT * FROM units WHERE sscc=?", (sscc,))

    def _auto_stage(self, gtin, robot):
        db = self.P.db
        u = db.one("SELECT u.* FROM units u JOIN lots l ON l.lot_key=u.lot_key WHERE u.gtin=? AND u.status IN ('gelagert','angenommen') "
                   "AND l.qs_status='freigegeben' ORDER BY l.produced_at, u.rowid LIMIT 1", (gtin,))
        if u is None:
            if self.P.mode() != "simulation" and self.P.robot_mode(robot) == "real":
                name = self.P.planned_products.get(gtin, {}).get("name", gtin)
                raise BauError(f"Kein Material „{name}“ am Lager – bitte Nachlieferung anfordern")
            self.P.fertigung.nachproduzieren(gtin, self.P.planned_products[gtin]["per_unit"])
            self.P.fertigung.versand()
            self.anlieferung()
            self.lagern()
            return self._auto_stage(gtin, robot)
        return self.stage_one(u["sscc"], robot)

    def _take(self, gtin, robot, sscc=None, actor=None):
        db, ev = self.P.db, self.P.events
        cache = self._cache.setdefault(robot, {})
        if sscc:
            u = self._unit(sscc)
            if u["gtin"] != gtin:
                exp = self.P.planned_products.get(gtin, {}).get("name", gtin)
                got = self.P.planned_products.get(u["gtin"], {}).get("name", u["gtin"])
                raise BauError(f"Falsches Material: Palette enthält „{got}“, erwartet „{exp}“")
            if u["qty_left"] <= 0:
                raise BauError("Palette ist leer")
            if u["status"] != "bereitgestellt":
                u = self.stage_one(sscc, robot, actor)
        else:
            u = cache.get(gtin)
            if u is None or u["qty_left"] <= 0:
                u = db.one("SELECT * FROM units WHERE gtin=? AND status='bereitgestellt' AND qty_left>0 ORDER BY location=? DESC",
                           (gtin, f"Arbeitsbereich {robot}")) or self._auto_stage(gtin, robot)
        u["qty_left"] -= 1
        db.x("UPDATE units SET qty_left=? WHERE sscc=?", (u["qty_left"], u["sscc"]))
        if u["qty_left"] == 0:
            db.x("UPDATE units SET status='leer', location='Leergut' WHERE sscc=?", (u["sscc"],))
            ev.capture("ObjectEvent", "decommissioning", phase=PHASE, action="DELETE",
                       summary=f"Palette {u['sscc'][-6:]} leer – SSCC deaktiviert, Palette zurück ans Werk",
                       subjects=[f"sscc:{u['sscc']}"], epc_list=[ids.dl_sscc(u["sscc"])],
                       read_point=f"urn:baustelle:demo-haus:{robot.lower()}", actor=actor)
        cache[gtin] = u
        return u

    # ================================================================ Bauablauf
    def assign(self, sec, robot, actor=None):
        db, ev = self.P.db, self.P.events
        state = self._section_state(sec)
        if state not in ("offen", "zugewiesen"):
            raise BauError(f"Abschnitt {sec + 1} ist bereits „{state}“")
        prev = [s for s in self.sections() if s["section"] < sec]
        if prev and prev[-1]["state"] != "freigegeben":
            raise BauError(f"Abschnitt {prev[-1]['nr']} ist noch nicht freigegeben – erst prüfen und freigeben")
        busy = [s for s in self.sections() if s["robot"] == robot and s["state"] in ("zugewiesen", "in_arbeit")]
        if busy and busy[0]["section"] != sec:
            raise BauError(f"{robot} arbeitet noch an Abschnitt {busy[0]['nr']}")
        n = db.one("SELECT COUNT(*) n FROM elements WHERE section=? AND status='geplant'", (sec,))["n"]
        pkg_id = f"AP-{sec + 1:03d}"
        handover = db.one("SELECT body FROM handovers WHERE id LIKE ?", (f"UP-%-{sec + 1:02d}",))
        if handover:
            h = json.loads(handover["body"])
            h["an"] = robot
            db.x("UPDATE handovers SET body=? WHERE id=?", (json.dumps(h, ensure_ascii=False), h["paketId"]))
        self._set_section(sec, state="zugewiesen", robot=robot, paket=pkg_id)
        ev.capture("ObjectEvent", "other", phase=PHASE,
                   summary=f"Arbeitspaket {pkg_id} an {robot}: Abschnitt {sec + 1}, {n} Elemente"
                           f"{' (inkl. Übergabepaket)' if handover else ''}",
                   subjects=[f"robot:{robot}", f"section:{sec}"], read_point="urn:plattform:zwilling",
                   extra={"typ": "arbeitspaket", "paket": {"paketId": pkg_id, "roboter": robot, "abschnitt": sec + 1, "anzahl": n,
                                                           "format": "JSON (REST /api/robot/{id}/auftrag oder MQTT)"}},
                   actor=actor)
        self.P.set_robot(robot, status="Arbeitspaket erhalten", section=sec, paket=pkg_id, element=None, placed=0, total=n)
        bus.publish(f"begleitkarte/roboter/{robot}/auftrag", self.auftrag(robot))
        return pkg_id

    def auftrag(self, robot):
        """Arbeitspaket für einen (echten) Roboter: alle noch offenen Elemente seines Abschnitts mit Soll-Pose."""
        db = self.P.db
        sec = next((s["section"] for s in self.sections() if s["robot"] == robot and s["state"] in ("zugewiesen", "in_arbeit")), None)
        if sec is None:
            return {"roboter": robot, "auftrag": None, "hinweis": "Kein Abschnitt zugewiesen"}
        els = db.q("SELECT guid, seq, kind, gtin, wall_name, course, dims, matrix, cut FROM elements "
                   "WHERE section=? AND status='geplant' ORDER BY seq", (sec,))
        items = []
        for e in els:
            M = np.array(json.loads(e["matrix"])).reshape(4, 4)
            l, t, h = json.loads(e["dims"])
            c = M @ np.array([l / 2, t / 2, h / 2, 1.0])
            items.append({"guid": e["guid"], "seq": e["seq"], "art": e["kind"], "gtin": e["gtin"],
                          "produkt": self.P.planned_products.get(e["gtin"], {}).get("name"), "wand": e["wall_name"],
                          "schicht": e["course"] + 1, "zuschnitt": bool(e["cut"]), "abmessungen_m": [l, t, h],
                          "sollPose": {"x": round(c[0], 4), "y": round(c[1], 4), "z": round(c[2], 4),
                                       "rz": round(math.degrees(math.atan2(M[1, 0], M[0, 0])), 2)}})
        staged = db.q("SELECT sscc, gtin, qty_left FROM units WHERE status='bereitgestellt' AND location=?", (f"Arbeitsbereich {robot}",))
        h = db.one("SELECT body FROM handovers WHERE id LIKE ?", (f"UP-%-{sec + 1:02d}",))
        return {"roboter": robot, "auftrag": {"paketId": f"AP-{sec + 1:03d}", "abschnitt": sec + 1,
                                              "koordinatensystem": "Projektkoordinaten in m (IFC), rz in Grad",
                                              "toleranz_mm": TOL_MM, "offen": len(items), "elemente": items,
                                              "bereitgestelltePaletten": staged,
                                              "uebergabepaket": json.loads(h["body"]) if h else None}}

    def record_installation(self, robot, guid, ist=None, sscc=None, sensor=None, ok=True, actor=None, simulate=False):
        """Ein verlegtes Element melden (vom echten Roboter, der Simulation oder manuell)."""
        db, ev, clock, rng = self.P.db, self.P.events, self.P.clock, self.P.rng
        e = db.one("SELECT * FROM elements WHERE guid=?", (guid,))
        if not e:
            raise BauError(f"Element {guid} unbekannt")
        if e["status"] != "geplant":
            raise BauError(f"Element {guid} ist bereits „{e['status']}“")
        s = self._section_state(e["section"])
        sec_robot = (db.get("sections") or {}).get(str(e["section"]), {}).get("robot")
        if s not in ("zugewiesen", "in_arbeit") or (sec_robot and sec_robot != robot and not robot.startswith("Kran")):
            raise BauError(f"Abschnitt {e['section'] + 1} ist nicht an {robot} vergeben (Status „{s}“)")
        is_lintel = e["kind"] == "sturz"
        W = getattr(self.P, "wetter", None)
        if W and ist is None and not is_lintel and self.P.mode() != "live":
            # v4: Simulation – der Roboter verarbeitet Dünnbettmörtel nur innerhalb der Ausführungsbedingungen
            w, n = W.bedingungen("mauerwerk"), 0
            while not w["ok"] and n < 240:
                if n == 0:
                    ev.capture("ObjectEvent", "other", phase=PHASE,
                               summary=f"Mauerwerk: {robot} pausiert vor Stein {e['seq'] + 1} – {'; '.join(w['verstoesse'])}",
                               subjects=[f"el:{guid}", f"robot:{robot}"], read_point=f"urn:baustelle:demo-haus:{robot.lower()}",
                               extra={"gewerk": "mauerwerk", "typ": "wetterpause"}, actor=actor)
                clock.advance(hours=1)
                n += 1
                w = W.bedingungen("mauerwerk")
            if n:
                ev.capture("ObjectEvent", "other", phase=PHASE,
                           summary=f"Mauerwerk: Bedingungen nach {n} h wieder erfüllt – {robot} verlegt weiter",
                           subjects=[f"robot:{robot}"], read_point=f"urn:baustelle:demo-haus:{robot.lower()}",
                           extra={"gewerk": "mauerwerk", "typ": "wetter_ok"}, actor=actor)
        u = self._take(e["gtin"], robot, sscc, actor)
        mortar = None
        if not is_lintel:
            mp = self._mortar.setdefault(robot, [None, 0])
            if mp[0] is None or mp[1] % 60 == 0:
                mp[0] = self._take(catalog.MORTAR["gtin"], robot, None, actor)
            mp[1] += 1
            mortar = mp[0]
        M = np.array(json.loads(e["matrix"])).reshape(4, 4)
        l, t, h = json.loads(e["dims"])
        centre = M @ np.array([l / 2, t / 2, h / 2, 1.0])
        plan_rz = math.degrees(math.atan2(M[1, 0], M[0, 0]))
        if ist:          # echte Messung vom Roboter
            dev = ((ist["x"] - centre[0]) * 1000, (ist["y"] - centre[1]) * 1000, (ist["z"] - centre[2]) * 1000)
            rz = ist.get("rz", plan_rz)
            source = "roboter"
        else:            # Simulation
            dev = rng.gauss(0, 0.9), rng.gauss(0, 0.9), rng.gauss(0, 0.6)
            if rng.random() < 0.02 and not is_lintel:
                k = rng.randrange(3)
                dev = tuple((rng.uniform(6, 11) * rng.choice([-1, 1]) if j == k else d) for j, d in enumerate(dev))
            rz = plan_rz + rng.gauss(0, 0.1)
            source = "simulation"
            if not is_lintel and rng.random() < 0.012:
                ok = False
        dev_mm = math.sqrt(sum(d * d for d in dev))
        pose = {"x": round(centre[0] + dev[0] / 1000, 4), "y": round(centre[1] + dev[1] / 1000, 4),
                "z": round(centre[2] + dev[2] / 1000, 4), "rz": round(rz, 2), "dz_mm": round(dev[2], 2)}
        clock.advance(seconds=150 if is_lintel else 40)
        exec_by = "Kran + Polier" if is_lintel and source == "simulation" else robot
        g, lot = u["lot_key"].split("/")
        sensor = sensor or ({"Anpresskraft_N": round(rng.gauss(180, 8), 1), "Vakuum_kPa": round(rng.gauss(-62, 2), 1)}
                            if not is_lintel else None)
        subjects = [f"el:{guid}", f"sscc:{u['sscc']}", f"lot:{u['lot_key']}", f"robot:{robot}"]
        if mortar:
            subjects.append(f"lot:{mortar['lot_key']}")
        ev.capture("ObjectEvent", "installing", phase=PHASE,
                   summary=f"{'Sturz' if is_lintel else 'Stein'} {e['seq'] + 1} verlegt von {exec_by} "
                           f"({e['wall_name']}, Schicht {e['course'] + 1}), Abw. {dev_mm:.1f} mm",
                   subjects=subjects, quantity_list=[{"epcClass": ids.dl_lot(g, lot), "quantity": 1}],
                   read_point=f"urn:baustelle:demo-haus:{robot.lower()}", biz_location=f"urn:baustelle:demo-haus:wand:{e['wall']}",
                   sensor=[{"type": f"bk:{k}", "value": v} for k, v in sensor.items()] if sensor else None,
                   extra={"bauteil": ids.dl_element(guid), "ifcGlobalId": guid, "paletteSSCC": u["sscc"],
                          "moertelCharge": mortar["lot_key"].split("/")[1] if mortar else None, "istPose": pose,
                          "abweichung_mm": round(dev_mm, 2), "ausfuehrung": exec_by, "quelle": source, "status": "gemeldet"},
                   actor=actor)
        status = "sensorisch_bestaetigt" if ok else "abweichend"
        db.x("UPDATE elements SET status=?, lot_key=?, sscc=?, mortar_lot=?, robot=?, installed_at=?, pose=?, deviation=? WHERE idx=?",
             (status, u["lot_key"], u["sscc"], mortar["lot_key"] if mortar else None, exec_by, clock.iso(), json.dumps(pose),
              round(dev_mm, 2), e["idx"]))
        if not ok:
            iss = self.P.issue("roboter", f"{robot}: Ablage von Stein {e['seq'] + 1} nicht bestätigt", [guid])
            ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="non_conformant",
                       summary=f"{robot} stoppt: Sensorprüfung Stein {e['seq'] + 1} fehlgeschlagen – Issue an Bauleitung",
                       subjects=[f"el:{guid}"], read_point=f"urn:baustelle:demo-haus:{robot.lower()}",
                       extra={"issue": iss, "pruefung": "Greifer / Kraft / Kamera"}, actor=actor)
            self.P.set_robot(robot, status="gestoppt – Mensch prüft", element=e["idx"])
        sec_left = db.one("SELECT COUNT(*) n FROM elements WHERE section=? AND status='geplant'", (e["section"],))["n"]
        total = db.one("SELECT COUNT(*) n FROM elements WHERE section=?", (e["section"],))["n"]
        if ok:
            self.P.set_robot(robot, status="verlegt", element=e["idx"], section=e["section"], placed=total - sec_left, total=total)
        self._set_section(e["section"], state="in_arbeit")
        bus.publish(f"begleitkarte/telemetrie/{robot}", {"element": guid, "pose": pose, "zeit": clock.iso()})
        if sec_left == 0:
            self._set_section(e["section"], state="fertig_gemeldet")
            ev.capture("ObjectEvent", "other", phase=PHASE,
                       summary=f"{robot}: Abschnitt {e['section'] + 1} fertig gemeldet – wartet auf Prüfung",
                       subjects=[f"section:{e['section']}", f"robot:{robot}"], read_point=f"urn:baustelle:demo-haus:{robot.lower()}",
                       extra={"typ": "roboter"}, actor=actor)
            self.P.set_robot(robot, status="Abschnitt fertig – wartet", element=None)
        return {"status": status, "abweichung_mm": round(dev_mm, 2), "abschnitt_offen": sec_left}

    def repair(self, guid, actor=None, note="nachgerichtet"):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        e = db.one("SELECT * FROM elements WHERE guid=?", (guid,))
        if not e or e["status"] != "abweichend":
            raise BauError("Element ist nicht als abweichend markiert")
        clock.advance(minutes=12)
        dev = abs(self.P.rng.gauss(0, 0.8))
        ev.capture("ObjectEvent", "repairing", phase=PHASE, summary=f"Stein {e['seq'] + 1} {note} – Roboter läuft weiter",
                   subjects=[f"el:{guid}"], read_point="urn:baustelle:demo-haus:polier-app",
                   extra={"abweichung_mm": round(dev, 2)}, actor=actor)
        db.x("UPDATE elements SET status='sensorisch_bestaetigt', deviation=? WHERE guid=?", (round(dev, 2), guid))
        for i in db.q("SELECT guid, elements FROM issues WHERE status='offen'"):
            if guid in json.loads(i["elements"]):
                self.P.close_issue(i["guid"])

    def simulate_section(self, sec, robot, progress=None, delay=0.0, stop=None):
        els = self.P.db.q("SELECT guid, seq FROM elements WHERE section=? AND status='geplant' ORDER BY seq", (sec,))
        for n, e in enumerate(els):
            if stop and stop():
                return
            if self.P.db.one("SELECT status FROM elements WHERE guid=?", (e["guid"],))["status"] != "geplant":
                continue
            r = self.record_installation(robot, e["guid"], simulate=True)
            if r["status"] == "abweichend":
                time.sleep(delay * 8)
                self.repair(e["guid"], note="vom Polier nachgerichtet")
            if progress:
                progress((n + 1) / len(els), f"{robot} verlegt Abschnitt {sec + 1}: {n + 1}/{len(els)}")
            if delay:
                time.sleep(delay)

    def verify(self, sec, actor=None, method="scan", abweichungen=None):
        """Abschnitt prüfen. method='scan': Soll-Ist aus den gemeldeten Posen (simulierter Scan);
        method='manuell': Prüfer meldet Abweichungen [{guid, mm}] oder alles in Ordnung."""
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        state = self._section_state(sec)
        if state not in ("fertig_gemeldet", "nacharbeit"):
            raise BauError(f"Abschnitt {sec + 1} ist „{state}“ – Prüfung erst nach Fertigmeldung")
        clock.advance(hours=1)
        els = db.q("SELECT * FROM elements WHERE section=? AND status IN ('sensorisch_bestaetigt','abweichend')", (sec,))
        if method == "scan":
            bad = [(e, e["deviation"] or 0) for e in els if (e["deviation"] or 0) > TOL_MM]
        else:
            m = {a["guid"]: float(a.get("mm", TOL_MM + 1)) for a in (abweichungen or [])}
            bad = [(e, m[e["guid"]]) for e in els if e["guid"] in m]
        devs = [e["deviation"] or 0 for e in els] or [0]
        ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="conformant" if not bad else "non_conformant",
                   summary=(f"Scan Abschnitt {sec + 1} (Punktwolke E57): max. {max(devs):.1f} mm, {len(bad)} Stein(e) > {TOL_MM:.0f} mm"
                            if method == "scan" else f"Prüfung Abschnitt {sec + 1} durch Prüfer: {len(bad)} Abweichung(en)"),
                   subjects=[f"section:{sec}"] + [f"el:{e['guid']}" for e in els],
                   read_point="urn:baustelle:demo-haus:laserscanner" if method == "scan" else "urn:baustelle:demo-haus:pruefer-app",
                   extra={"methode": method, "toleranz_mm": TOL_MM, "max_mm": round(max(devs), 2),
                          "ausserhalb": [e["guid"] for e, _ in bad]}, actor=actor)
        for e, mm in bad:
            db.x("UPDATE elements SET status='abweichend', deviation=?, verified=? WHERE idx=?", (mm, f"Prüfung: {mm:.1f} mm", e["idx"]))
            self.P.issue("bcf", f"Lageabweichung {mm:.1f} mm > {TOL_MM:.0f} mm (Abschnitt {sec + 1})", [e["guid"]])
        bad_ids = {e["guid"] for e, _ in bad}
        ok_ids = [e["idx"] for e in els if e["guid"] not in bad_ids and e["status"] == "sensorisch_bestaetigt"]
        db.conn.executemany("UPDATE elements SET status='extern_verifiziert', verified=COALESCE(verified,'') || ' geprüft ok' WHERE idx=?",
                            [(i,) for i in ok_ids])
        db.conn.commit()
        self._check_section_done(sec, actor)
        return [e["guid"] for e, _ in bad]

    def rework(self, guid, actor=None, new_dev=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        e = db.one("SELECT * FROM elements WHERE guid=?", (guid,))
        if not e or e["status"] != "abweichend":
            raise BauError("Element hat keine offene Abweichung")
        clock.advance(minutes=15)
        nd = abs(self.P.rng.gauss(0, 0.8)) if new_dev is None else float(new_dev)
        ev.capture("ObjectEvent", "replacing", phase=PHASE,
                   summary=f"Nacharbeit: Stein {e['seq'] + 1} neu gesetzt ({e['deviation']:.1f} → {nd:.1f} mm), Issue geschlossen",
                   subjects=[f"el:{guid}"], read_point=f"urn:baustelle:demo-haus:{(e['robot'] or 'r1').lower().split()[0]}",
                   extra={"abweichung_vorher_mm": e["deviation"], "abweichung_mm": round(nd, 2)}, actor=actor)
        pose = json.loads(e["pose"] or "{}")
        pose["dz_mm"] = round(self.P.rng.gauss(0, 0.5), 2)
        db.x("UPDATE elements SET status='extern_verifiziert', deviation=?, pose=?, verified=COALESCE(verified,'') || ' nachgearbeitet' "
             "WHERE guid=?", (round(nd, 2), json.dumps(pose), guid))
        for i in db.q("SELECT guid, elements FROM issues WHERE status='offen'"):
            if guid in json.loads(i["elements"]):
                self.P.close_issue(i["guid"])
        self._check_section_done(e["section"], actor)

    def _check_section_done(self, sec, actor):
        left = self.P.db.one("SELECT COUNT(*) n FROM elements WHERE section=? AND status NOT IN ('extern_verifiziert','abgenommen')", (sec,))["n"]
        self._set_section(sec, state="geprueft" if left == 0 else "nacharbeit")

    def release(self, sec, actor=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        state = self._section_state(sec)
        if state != "geprueft":
            raise BauError(f"Abschnitt {sec + 1} ist „{state}“ – Freigabe erst nach erfolgreicher Prüfung")
        self._set_section(sec, state="freigegeben")
        ev.capture("ObjectEvent", "inspecting", phase=PHASE, disposition="conformant",
                   summary=f"Abschnitt {sec + 1} freigegeben (Status „extern verifiziert“)",
                   subjects=[f"section:{sec}"], read_point="urn:baustelle:demo-haus:bauleitung", extra={"freigabe": True}, actor=actor)
        nxt = next((s["section"] for s in self.sections() if s["section"] > sec), None)
        robot = (db.get("sections") or {}).get(str(sec), {}).get("robot")
        if robot:
            self.P.set_robot(robot, status="wartet", element=None)
        if nxt is not None:
            return self._handover(sec, nxt, robot, actor)

    def _handover(self, sec, nxt, r_from, actor):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        last_course = db.one("SELECT MAX(course) c FROM elements WHERE section=?", (sec,))["c"]
        walls = {}
        for e in db.q("SELECT wall_name, matrix, dims, pose FROM elements WHERE section=? AND course=?", (sec, last_course)):
            M = np.array(json.loads(e["matrix"])).reshape(4, 4)
            top = float(M[2, 3] + json.loads(e["dims"])[2] + 0.001)
            dz = json.loads(e["pose"]).get("dz_mm", 0) if e["pose"] else 0
            w = walls.setdefault(e["wall_name"], {"soll_mm": round(top * 1000, 1), "dz": []})
            w["dz"].append(dz)
        first = db.one("SELECT guid, matrix FROM elements WHERE section=? ORDER BY seq LIMIT 1", (nxt,))
        M = np.array(json.loads(first["matrix"])).reshape(4, 4)
        staged = db.q("SELECT sscc, gtin, qty_left FROM units WHERE status='bereitgestellt' AND qty_left>0")
        pkg = {"paketId": f"UP-{sec + 1:02d}-{nxt + 1:02d}", "von": r_from, "an": "(nächster Roboter)", "abschnittFertig": sec + 1,
               "naechsterAbschnitt": nxt + 1, "status": "extern_verifiziert",
               "letzteLage": {"schicht": last_course + 1,
                              "waende": {k: {"sollHoehe_mm": v["soll_mm"], "istHoehe_mm": round(v["soll_mm"] + sum(v["dz"]) / len(v["dz"]), 1)}
                                         for k, v in walls.items()}},
               "startElement": first["guid"],
               "startPose": {"x": round(M[0, 3], 3), "y": round(M[1, 3], 3), "z": round(M[2, 3], 3), "ks": "Projektkoordinaten (IfcMapConversion)"},
               "referenzmarker": ["AprilTag 11", "AprilTag 12", "AprilTag 13"],
               "offeneIssues": [r["guid"] for r in db.q("SELECT guid FROM issues WHERE status='offen'")],
               "material": [{"sscc": s["sscc"], "gtin": s["gtin"], "rest": s["qty_left"]} for s in staged]}
        db.x("INSERT OR REPLACE INTO handovers VALUES(?,?,?)", (pkg["paketId"], clock.iso(), json.dumps(pkg, ensure_ascii=False)))
        clock.advance(minutes=20)
        ev.capture("ObjectEvent", "other", phase=PHASE,
                   summary=f"Übergabepaket {pkg['paketId']} von {r_from} für Abschnitt {nxt + 1} (Ist-Höhen, Startpose, Restmaterial)",
                   subjects=[f"robot:{r_from}", f"section:{nxt}", f"handover:{pkg['paketId']}"],
                   read_point="urn:plattform:koordinationsdienst", extra={"typ": "uebergabepaket", "paket": pkg}, actor=actor)
        return pkg

    def bauen(self, progress=None, delay=0.0, stop=None):
        """Simulation: alle Abschnitte abwechselnd mit R1/R2 bauen, scannen, nacharbeiten, freigeben."""
        for i, s in enumerate(self.sections()):
            if stop and stop():
                return
            sec = s["section"]
            robot = s["robot"] or ("R1" if i % 2 == 0 else "R2")
            if s["state"] == "offen":
                self.assign(sec, robot)
            if self._section_state(sec) in ("zugewiesen", "in_arbeit"):
                self.simulate_section(sec, robot, progress, delay, stop)
                if stop and stop():
                    return
            if self._section_state(sec) in ("fertig_gemeldet", "nacharbeit"):
                for g in self.verify(sec, method="scan"):
                    if delay:
                        time.sleep(delay * 6)
                    self.rework(g)
            if self._section_state(sec) == "geprueft":
                self.release(sec)
        for r in ("R1", "R2"):
            self.P.set_robot(r, status="fertig", element=None)

    # ================================================================ Abnahme
    def abnahme(self, actor=None):
        db, ev, clock = self.P.db, self.P.events, self.P.clock
        open_n = db.one("SELECT COUNT(*) n FROM elements WHERE status NOT IN ('extern_verifiziert','abgenommen')")["n"]
        if open_n:
            raise BauError(f"Abnahme nicht möglich: {open_n} Elemente sind noch nicht verifiziert.")
        clock.advance(days=2)
        guids = [r["guid"] for r in db.q("SELECT guid FROM elements")]
        db.x("UPDATE elements SET status='abgenommen'")
        ev.capture("ObjectEvent", "accepting", phase=PHASE,
                   summary=f"Förmliche Abnahme: {len(guids)} Elemente an Bauherr übergeben, Zwilling als AIM (IFC) an FM",
                   subjects=["building"] + [f"el:{g}" for g in guids], read_point="urn:baustelle:demo-haus:bauleitung",
                   extra={"uebergabe": ["IFC mit Pset BK_Begleitkarte", "EPCIS-Dokument", "Materialpass (JSON)"]}, actor=actor)
        db.set("phase_bau_done", True)
