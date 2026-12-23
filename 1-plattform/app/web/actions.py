"""Aktionen nach dem Scannen: was darf wer mit welchem Objekt in welchem Zustand tun?

Jede Aktion erzeugt ein EPCIS-Ereignis mit der handelnden Person (Name, Firma, Rolle, Quelle „scanner-app“)
und einen Eintrag im Audit-Log. Die Liste der Aktionen hängt ab von
  - der Rolle (Rechte),
  - dem Objekttyp (Palette, Charge, Bauteil, Wand, Abschnitt, Gebäude),
  - dem aktuellen Status des Objekts.
"""
import json

import numpy as np

from app.auth import ROLES, STORE, User
from app.bau.service import BauError

ZONES = ["A", "B", "C", "D", "E", "F", "G", "H"]
ROBOTS = ["R1", "R2"]
VERWERTUNG = ["Wiederverwendung", "Recycling (Ziegelsplitt)", "Deponie"]


def A(id, label, perm, style="", fields=None, confirm=None, hint=None):
    return {"id": id, "label": label, "perm": perm, "style": style, "fields": fields or [], "confirm": confirm, "hint": hint}


def F(name, label, type="text", options=None, required=False, value=None):
    return {"name": name, "label": label, "type": type, "options": options, "required": required, "value": value}


def _robots():
    return [r["id"] for r in STORE.robots()] or ROBOTS


def catalogue(P, kind, key):
    db = P.db
    acts = []
    if kind == "sscc":
        u = db.one("SELECT * FROM units WHERE sscc=?", (key,))
        if not u:
            return []
        st = u["status"]
        if st == "verladen":
            acts.append(A("transport_start", f"Abholung bestätigen (Lieferung {u['delivery']})", "transport", "primary",
                          hint="Gilt für alle Paletten dieser Lieferung"))
        if st in ("verladen", "unterwegs"):
            acts.append(A("transport_arrive", "Zustellung an der Baustelle bestätigen", "transport"))
        if st in ("verladen", "unterwegs", "angeliefert"):
            acts.append(A("annehmen", "Warenannahme: in Ordnung", "warenannahme", "primary"))
            acts.append(A("reklamieren", "Reklamieren", "warenannahme", "danger", [
                F("grund", "Grund", "select", ["Bruch / Beschädigung", "Falsche Menge", "Falsches Produkt", "Nässe", "Charge gesperrt"], True),
                F("bemerkung", "Bemerkung"), F("foto", "Foto", "photo")]))
        if st == "angenommen":
            zones = P.db.get("zones") or {}
            sug = zones.get(u["gtin"])
            acts.append(A("einlagern", "Einlagern", "lager", "primary",
                          [F("zone", "Lagerzone", "select", ZONES, True, sug or "A")], hint=f"Vorschlag: Zone {sug}" if sug else None))
        if st in ("gelagert", "angenommen"):
            acts.append(A("bereitstellen", "Am Roboter bereitstellen", "bereitstellen", "primary" if st == "gelagert" else "",
                          [F("roboter", "Roboter", "select", _robots(), True)]))
    elif kind == "lot":
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (key,))
        if lot and lot["qs_status"] == "freigegeben":
            acts.append(A("charge_sperren", "Charge sperren (Rückruf)", "fertigung", "danger",
                          [F("grund", "Grund", "text", required=True, value="Prüfergebnis nachträglich nicht bestanden")],
                          confirm="Alle Paletten dieser Charge werden gesperrt und die Baustelle informiert."))
    elif kind == "el":
        e = db.one("SELECT * FROM elements WHERE guid=?", (key,))
        if not e:
            return []
        st = e["status"]
        sec = (db.get("sections") or {}).get(str(e["section"]), {})
        if st == "geplant" and sec.get("state") in ("zugewiesen", "in_arbeit"):
            acts.append(A("verbau_melden", "Verbau manuell melden", "bau_steuern", "",
                          [F("abweichung", "gemessene Abweichung (mm)", "number", value=1.0)],
                          hint=f"Abschnitt ist an {sec.get('robot')} vergeben"))
        if st == "abweichend":
            acts.append(A("nacharbeit", "Nacharbeit erledigt", "bau_steuern", "primary",
                          [F("abweichung", "neue Abweichung (mm)", "number", value=0.5)]))
        if st in ("sensorisch_bestaetigt", "extern_verifiziert"):
            acts.append(A("abweichung_melden", "Abweichung melden (BCF)", "pruefen", "danger",
                          [F("mm", "Abweichung (mm)", "number", True, 7.0), F("bemerkung", "Bemerkung"), F("foto", "Foto", "photo")]))
        if st == "abgenommen":
            acts.append(A("schaden", "Schaden melden", "betrieb", "danger", [
                F("art", "Art", "select", ["Riss", "Abplatzung", "Feuchtefleck", "Sonstiges"], True),
                F("bemerkung", "Beschreibung"), F("foto", "Foto", "photo")]))
        if st in ("beschaedigt", "in_pruefung"):
            acts.append(A("instandgesetzt", "Schaden behoben", "betrieb", "primary", [F("massnahme", "Maßnahme", value="Riss verpresst und überputzt")]))
        if st in ("abgenommen", "beschaedigt", "in_pruefung"):
            acts.append(A("ausbauen", "Ausbauen (Rückbau)", "rueckbau", "", [F("verwertung", "Verwertung", "select", VERWERTUNG, True)]))
    elif kind == "wall":
        rows = db.q("SELECT status FROM elements WHERE wall=?", (key,))
        if any(r["status"] == "abgenommen" for r in rows):
            acts.append(A("schaden_wand", "Schaden an dieser Wand melden", "betrieb", "danger", [
                F("schicht", "Schicht (von unten)", "number", True, 3), F("position", "Position ab linkem Wandende (m)", "number", True, 1.0),
                F("art", "Art", "select", ["Riss", "Abplatzung", "Feuchtefleck", "Sonstiges"], True),
                F("bemerkung", "Beschreibung"), F("foto", "Foto", "photo")]))
            acts.append(A("begehung", "Begehung erfassen", "betrieb", "", [
                F("befund", "Befund", "select", ["ohne Befund", "Haarrisse beobachten", "Schaden – Instandsetzung nötig"], True),
                F("foto", "Foto", "photo")]))
            acts.append(A("wand_rueckbau", "Wand zurückbauen", "rueckbau", "danger", [
                F("verwertung", "Verwertung", "select", ["Wiederverwendung wo möglich", "Recycling (Ziegelsplitt)"], True)],
                confirm="Alle Steine dieser Wand werden in umgekehrter Verlegereihenfolge ausgebaut."))
    elif kind == "section":
        sec = int(key) - 1
        st = (db.get("sections") or {}).get(str(sec), {}).get("state", "offen")
        if st in ("offen", "zugewiesen"):
            acts.append(A("zuweisen", "Abschnitt an Roboter vergeben", "bau_steuern", "primary", [F("roboter", "Roboter", "select", _robots(), True)]))
        if st in ("fertig_gemeldet", "nacharbeit"):
            acts.append(A("pruefen_scan", "Prüfen per Scan (Soll-Ist)", "pruefen", "primary"))
            acts.append(A("pruefen_ok", "Sichtprüfung: alles in Ordnung", "pruefen", ""))
        if st == "nacharbeit":
            acts.append(A("nacharbeit_alle", "Nacharbeit für alle Abweichungen erledigt", "bau_steuern", ""))
        if st == "geprueft":
            acts.append(A("freigeben", "Abschnitt freigeben (Übergabe an nächsten Roboter)", "bau_steuern", "primary"))
    elif kind == "building":
        n_open = db.one("SELECT COUNT(*) n FROM elements WHERE status NOT IN ('extern_verifiziert','abgenommen')")["n"]
        n_acc = db.one("SELECT COUNT(*) n FROM elements WHERE status='abgenommen'")["n"]
        if n_open == 0 and not n_acc:
            acts.append(A("abnahme", "Förmliche Abnahme erklären", "abnahme", "primary", confirm="Der Zwilling wird an den Betrieb übergeben."))
        if n_acc:
            acts.append(A("begehung", "Begehung erfassen", "betrieb", "", [
                F("befund", "Befund", "select", ["ohne Befund", "Haarrisse beobachten", "Schaden – Instandsetzung nötig"], True),
                F("foto", "Foto", "photo")]))
    return acts


def _pro_actions(P, user, kind, key):
    """PRO: Mangel melden + Statuswechsel offener Mängel am Objekt."""
    M = getattr(P, "maengel", None)
    if M is None or kind not in ("el", "wall", "section", "building"):
        return []
    orgs = STORE.q("SELECT id, name FROM orgs WHERE type NOT IN ('plattform','eigentuemer') ORDER BY name")
    acts = [A("mangel_melden", "Mangel melden", "maengel", "danger", [
        F("titel", "Kurzbeschreibung", required=True), F("kategorie", "Kategorie", "select", __import__("app.pro.maengel", fromlist=["x"]).KATEGORIEN, True),
        F("schwere", "Schwere", "select", ["gering", "mittel", "schwer (Sicherheit)"], True, "mittel"),
        F("org", "zuständige Firma", "select", [o["name"] for o in orgs], True, "Bau Mustermann GmbH"),
        F("frist", "Frist (JJJJ-MM-TT, leer = automatisch)"), F("beschreibung", "Details"), F("foto", "Foto", "photo")])]
    rel = M.liste(user, element=key) if kind == "el" else M.liste(user, wall=key) if kind == "wall" else []
    for r in rel:
        for st, label in M.erlaubte_wechsel(user, r):
            fields = [F("kommentar", "Kommentar")] + ([F("foto", "Foto", "photo")] if st == "behoben" else [])
            acts.append(A(f"mangel:{r['id']}:{st}", f"{r['nr']} {r['titel'][:30]}: {label}", "maengel",
                          "primary" if st in ("behoben", "abgenommen") else "", fields, hint=f"Status: {r['status']} · Frist {r['frist']}"))
    return acts


def available(P, user: User, kind, key):
    out = []
    for a in catalogue(P, kind, key) + _pro_actions(P, user, kind, key):
        a = dict(a)
        a["allowed"] = user.can(a["perm"])
        if user["role"] == "spedition" and a["perm"] == "transport" and kind == "sscc":
            u = P.db.one("SELECT delivery FROM units WHERE sscc=?", (key,))
            c = (P.db.get("carriers") or {}).get(u["delivery"] or "", {})
            a["allowed"] = c.get("org_id") == user.get("org_id")
        if a["allowed"]:
            out.append(a)
    return out


def actor_of(user: User):
    return {"name": user.get("name"), "org": user.get("org"), "rolle": ROLES[user["role"]]["label"], "quelle": "scanner-app"}


def execute(P, user: User, kind, key, action, params, foto=None):
    allowed = {a["id"]: a for a in available(P, user, kind, key)}
    if action not in allowed:
        raise PermissionError("Diese Aktion ist für Ihre Rolle oder im aktuellen Zustand nicht möglich.")
    p = params or {}
    P.events.set_actor(actor_of(user))
    try:
        msg = _run(P, kind, key, action, p, foto, user)
    finally:
        P.events.set_actor(None)
    STORE.audit(user, f"aktion:{action}", f"{kind}:{key}", {**p, "foto": bool(foto)})
    return msg


def _nearest_brick(P, wall, course, pos, any_built=False):
    cond = "status!='geplant'" if any_built else "status='abgenommen'"
    rows = P.db.q(f"SELECT * FROM elements WHERE wall=? AND course=? AND kind!='sturz' AND {cond}", (wall, course))
    if not rows:
        raise BauError("In dieser Schicht ist kein " + ("verbauter" if any_built else "abgenommener") + " Stein")
    allw = P.db.q("SELECT matrix FROM elements WHERE wall=?", (wall,))
    mats = [np.array(json.loads(r["matrix"])).reshape(4, 4) for r in allw]
    xa = mats[0][:3, 0]
    origin = min(mats, key=lambda m: float(np.dot(m[:3, 3], xa)))[:3, 3]

    def dist(r):
        M = np.array(json.loads(r["matrix"])).reshape(4, 4)
        l = json.loads(r["dims"])[0]
        return abs(float(np.dot(M[:3, 3] - origin, xa)) + l / 2 - pos)
    return min(rows, key=dist)


def _run(P, kind, key, action, p, foto, user=None):
    db, bau, bet = P.db, P.bau, P.betrieb
    if action == "mangel_melden":
        org = STORE.one("SELECT id FROM orgs WHERE name=?", (p.get("org"),))
        r = P.maengel.melden(user, kind, key, p.get("titel") or "Mangel", p.get("kategorie", "Sonstiges"), p.get("schwere", "mittel"),
                             p.get("beschreibung", ""), org["id"] if org else None, p.get("frist") or None, foto)
        return f"Mangel {r['nr']} gemeldet – zuständig {r['org_name'] or '–'}, Frist {r['frist']}."
    if action.startswith("mangel:"):
        _, mid, st = action.split(":")
        r = P.maengel.status(user, int(mid), st, p.get("kommentar", ""), foto)
        return f"Mangel {r['nr']}: Status „{r['status']}“."
    if action == "transport_start":
        ls = db.one("SELECT delivery FROM units WHERE sscc=?", (key,))["delivery"]
        bau.transport_start(ls)
        return f"Lieferung {ls} ist unterwegs."
    if action == "transport_arrive":
        ls = db.one("SELECT delivery FROM units WHERE sscc=?", (key,))["delivery"]
        if db.one("SELECT 1 FROM units WHERE delivery=? AND status='verladen'", (ls,)):
            bau.transport_start(ls)
        bau.transport_arrive(ls)
        return f"Lieferung {ls} an der Baustelle abgeladen."
    if action == "annehmen":
        bau.receive_one(key, True, foto=foto)
        return "Palette angenommen."
    if action == "reklamieren":
        bau.receive_one(key, False, grund=f"{p.get('grund')}: {p.get('bemerkung') or ''}".strip(": "), foto=foto)
        return "Palette reklamiert – Nachlieferung ist angefordert."
    if action == "einlagern":
        bau.store_one(key, zone=p.get("zone"))
        return f"Palette in Lagerzone {p.get('zone')} eingelagert."
    if action == "bereitstellen":
        bau.stage_one(key, p.get("roboter", "R1"))
        return f"Palette an {p.get('roboter')} bereitgestellt."
    if action == "charge_sperren":
        r = P.fertigung.sperren(key, p.get("grund") or "Rückruf")
        return f"Charge gesperrt: {r['paletten']} Paletten, {r['verbaut']} verbaute Steine betroffen."
    if action == "verbau_melden":
        e = db.one("SELECT * FROM elements WHERE guid=?", (key,))
        robot = (db.get("sections") or {}).get(str(e["section"]), {}).get("robot", "R1")
        M = np.array(json.loads(e["matrix"])).reshape(4, 4)
        l, t, h = json.loads(e["dims"])
        c = M @ np.array([l / 2, t / 2, h / 2, 1.0])
        mm = float(p.get("abweichung") or 0)
        bau.record_installation(robot, key, ist={"x": c[0] + mm / 1000, "y": c[1], "z": c[2]})
        return "Verbau gemeldet."
    if action == "nacharbeit":
        e = db.one("SELECT * FROM elements WHERE guid=?", (key,))
        sec_state = (db.get("sections") or {}).get(str(e["section"]), {}).get("state")
        if sec_state in ("zugewiesen", "in_arbeit"):
            bau.repair(key)
        else:
            bau.rework(key, new_dev=p.get("abweichung"))
        return "Nacharbeit dokumentiert."
    if action == "abweichung_melden":
        e = db.one("SELECT * FROM elements WHERE guid=?", (key,))
        mm = float(p.get("mm") or 6)
        iss = P.issue("bcf", f"Abweichung {mm:.1f} mm gemeldet ({e['wall_name']}, Schicht {e['course'] + 1})", [key])
        db.x("UPDATE elements SET status='abweichend', deviation=? WHERE guid=?", (mm, key))
        P.events.capture("ObjectEvent", "inspecting", phase="bau", disposition="non_conformant",
                         summary=f"Prüfer meldet Abweichung {mm:.1f} mm an Stein {e['seq'] + 1} – BCF-Issue",
                         subjects=[f"el:{key}", f"section:{e['section']}"], read_point="urn:baustelle:demo-haus:pruefer-app",
                         extra={"bcf_issue": iss, "abweichung_mm": mm, "bemerkung": p.get("bemerkung"), "foto": foto})
        bau._check_section_done(e["section"], None) if (db.get("sections") or {}).get(str(e["section"]), {}).get("state") in ("geprueft", "nacharbeit") else None
        return "Abweichung gemeldet."
    if action == "schaden":
        r = bet.schaden(key, beschreibung=p.get("art") + (f" – {p['bemerkung']}" if p.get("bemerkung") else ""), foto=foto, sim=False)
        return f"Schaden gemeldet. Charge {r['charge']}: {len(r['gleiche_charge'])} weitere Steine zur Prüfung markiert."
    if action == "schaden_wand":
        b = _nearest_brick(P, key, int(p.get("schicht", 1)) - 1, float(p.get("position", 0)))
        r = bet.schaden(b["guid"], beschreibung=p.get("art") + (f" – {p['bemerkung']}" if p.get("bemerkung") else ""), foto=foto, sim=False)
        return f"Schaden an Stein {b['seq'] + 1} gemeldet. Charge {r['charge']}: {len(r['gleiche_charge'])} weitere Steine zur Prüfung markiert."
    if action == "instandgesetzt":
        bet.instandgesetzt(key, p.get("massnahme") or "saniert")
        return "Instandsetzung dokumentiert."
    if action == "ausbauen":
        bet.ausbauen(key, p.get("verwertung", "Recycling (Ziegelsplitt)"))
        return "Ausbau dokumentiert."
    if action == "wand_rueckbau":
        rows = db.q("SELECT guid, cut, kind FROM elements WHERE wall=? AND status IN ('abgenommen','beschaedigt','in_pruefung') ORDER BY seq DESC", (key,))
        reuse = p.get("verwertung", "").startswith("Wiederverwendung")
        n = {"Wiederverwendung": 0, "Recycling (Ziegelsplitt)": 0}
        for r in rows:
            v = "Wiederverwendung" if reuse and not r["cut"] and r["kind"] == "ziegel" else "Recycling (Ziegelsplitt)"
            bet.ausbauen(r["guid"], v)
            n[v] += 1
        return f"Wand zurückgebaut: {n['Wiederverwendung']} Steine zur Wiederverwendung, {n['Recycling (Ziegelsplitt)']} ins Recycling."
    if action == "begehung":
        bet.begehung(p.get("befund", "ohne Befund"), foto, key if kind == "wall" else None)
        return "Begehung erfasst."
    if action == "zuweisen":
        sec = int(key) - 1
        robot = p.get("roboter", "R1")
        bau.assign(sec, robot)
        if P.robot_mode(robot) == "sim":
            P.start_robot_sim(sec, robot)
            return f"Abschnitt {key} an {robot} vergeben – simulierter Roboter startet."
        return f"Abschnitt {key} an {robot} vergeben – wartet auf den echten Roboter."
    if action == "pruefen_scan":
        bad = bau.verify(int(key) - 1, method="scan")
        return f"Scan ausgewertet: {len(bad)} Abweichung(en) > 5 mm." if bad else "Scan ausgewertet: alles in Toleranz."
    if action == "pruefen_ok":
        bau.verify(int(key) - 1, method="manuell", abweichungen=[])
        return "Prüfung dokumentiert."
    if action == "nacharbeit_alle":
        for r in db.q("SELECT guid FROM elements WHERE section=? AND status='abweichend'", (int(key) - 1,)):
            bau.rework(r["guid"])
        return "Nacharbeit dokumentiert."
    if action == "freigeben":
        pkg = bau.release(int(key) - 1)
        return f"Abschnitt {key} freigegeben" + (f" – Übergabepaket {pkg['paketId']} erstellt." if pkg else ".")
    if action == "abnahme":
        bau.abnahme()
        return "Abnahme erklärt."
    raise ValueError(f"Unbekannte Aktion {action}")


# ---------------------------------------------------------------------------- Aufgaben je Rolle
def tasks(P, user: User):
    db = P.db
    out = []
    role = user["role"]
    if not db.get("model_info"):
        return [{"title": "Noch kein Modell", "sub": "Die Bauleitung legt im Dashboard ein Modell an.", "open": None}]
    carriers = db.get("carriers") or {}
    if role in ("spedition", "admin"):
        for d in db.q("SELECT delivery, status, COUNT(*) n, MIN(sscc) s FROM units WHERE status IN ('verladen','unterwegs') GROUP BY delivery, status"):
            if role == "spedition" and carriers.get(d["delivery"], {}).get("org_id") != user.get("org_id"):
                continue
            out.append({"title": f"Lieferung {d['delivery']} – {'abholen' if d['status'] == 'verladen' else 'zustellen'}",
                        "sub": f"{d['n']} Paletten · {carriers.get(d['delivery'], {}).get('name', '')}", "open": {"kind": "sscc", "key": d["s"]}})
    if role in ("polier", "bauleitung", "admin"):
        for u in db.q("SELECT sscc, delivery, status FROM units WHERE status IN ('unterwegs','angeliefert') ORDER BY status DESC LIMIT 30"):
            out.append({"title": f"Warenannahme Palette …{u['sscc'][-6:]}", "sub": f"Lieferung {u['delivery']} · {u['status']}",
                        "open": {"kind": "sscc", "key": u["sscc"]}})
        for u in db.q("SELECT sscc FROM units WHERE status='angenommen' LIMIT 30"):
            out.append({"title": f"Einlagern Palette …{u['sscc'][-6:]}", "sub": "angenommen, noch nicht gelagert", "open": {"kind": "sscc", "key": u["sscc"]}})
    if role in ("bauleitung", "roboter", "admin"):
        secs = P.bau.sections()
        for s in secs:
            prev = [x for x in secs if x["section"] < s["section"]]
            if s["state"] == "offen" and (not prev or prev[-1]["state"] == "freigegeben"):
                out.append({"title": f"Abschnitt {s['nr']} an Roboter vergeben", "sub": f"{s['n']} Elemente", "open": {"kind": "section", "key": str(s["nr"])}})
            if s["state"] == "geprueft":
                out.append({"title": f"Abschnitt {s['nr']} freigeben", "sub": "Prüfung bestanden", "open": {"kind": "section", "key": str(s["nr"])}})
            if s["state"] in ("zugewiesen", "in_arbeit"):
                out.append({"title": f"{s['robot']} baut Abschnitt {s['nr']}", "sub": f"{s['fertig']}/{s['n']} verlegt", "open": {"kind": "section", "key": str(s["nr"])}})
    if role in ("pruefer", "bauleitung", "admin"):
        for s in P.bau.sections():
            if s["state"] in ("fertig_gemeldet", "nacharbeit"):
                out.append({"title": f"Abschnitt {s['nr']} prüfen", "sub": f"{s['state']} · {s['abweichend']} Abweichungen",
                            "open": {"kind": "section", "key": str(s["nr"])}})
    if role in ("bauleitung", "roboter", "pruefer", "polier", "admin", "fm", "werk"):
        kinds = {"bauleitung": ("roboter", "bcf", "rueckruf"), "roboter": ("roboter",), "pruefer": ("bcf",), "polier": ("roboter",),
                 "admin": ("roboter", "bcf", "fm", "rueckruf"), "fm": ("fm", "rueckruf"), "werk": ("rueckruf",)}[role]
        for i in db.q("SELECT * FROM issues WHERE status='offen' ORDER BY created DESC LIMIT 40"):
            if i["kind"] in kinds:
                els = json.loads(i["elements"])
                out.append({"title": f"Issue: {i['title']}", "sub": f"{i['kind']} · seit {i['created'][:16].replace('T', ' ')}",
                            "open": {"kind": "el", "key": els[0]} if els else None})
    if role in ("werk", "admin"):
        for l in db.q("SELECT l.*, p.name FROM lots l JOIN products p ON p.gtin=l.gtin WHERE qs_status!='freigegeben'"):
            out.append({"title": f"Charge {l['lot']} {l['qs_status']}", "sub": l["name"], "open": {"kind": "lot", "key": l["lot_key"]}})
        n = db.one("SELECT COUNT(*) n FROM units WHERE status='im_werk'")["n"]
        if n:
            out.append({"title": f"{n} Paletten versandbereit", "sub": "Versand im Dashboard auslösen", "open": None})
    if role in ("fm", "admin"):
        for e in db.q("SELECT guid, wall_name, course, status FROM elements WHERE status IN ('beschaedigt','in_pruefung') LIMIT 30"):
            out.append({"title": f"{e['status']}: {e['wall_name']}, Schicht {e['course'] + 1}", "sub": "Instandsetzung / Prüfung",
                        "open": {"kind": "el", "key": e["guid"]}})
    if role in ("rueckbau", "admin"):
        for w in db.q("SELECT wall, wall_name, COUNT(*) n FROM elements WHERE status IN ('abgenommen','beschaedigt') GROUP BY wall"):
            out.append({"title": f"Rückbau {w['wall_name']}", "sub": f"{w['n']} Elemente verbaut", "open": {"kind": "wall", "key": w["wall"]}})
    if not out:
        out.append({"title": "Keine offenen Aufgaben", "sub": "Alles erledigt", "open": None})
    return out
