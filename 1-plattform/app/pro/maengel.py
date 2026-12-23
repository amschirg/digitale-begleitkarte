"""PRO – Mängelmanagement / Objektüberwachung.

Mangel melden (am Bauteil, an der Wand, am Abschnitt oder am Gebäude, mit Foto, Frist und verantwortlicher Firma)
→ verantwortliche Firma bearbeitet → meldet „behoben“ → Melder/Bauleitung/Bauherr nimmt ab oder weist zurück.
Gilt in der Bauphase (vor Abnahme) und in der Gewährleistungsphase (nach Abnahme, Frist aus dem Vertrag, Standard 5 Jahre).
Jeder Statuswechsel hängt ein Ereignis an die Begleitkarte des betroffenen Bauteils.
"""
import json
from datetime import datetime, timedelta

from app.auth import ROLES, STORE

SCHEMA = """
CREATE TABLE IF NOT EXISTS maengel(id INTEGER PRIMARY KEY AUTOINCREMENT, nr TEXT, titel TEXT, beschreibung TEXT,
  kategorie TEXT, schwere TEXT, phase TEXT, objekt_kind TEXT, objekt_key TEXT, element TEXT, wall TEXT, wall_name TEXT,
  org_id INTEGER, org_name TEXT, frist TEXT, status TEXT, fotos TEXT, erstellt TEXT, erstellt_von TEXT, erstellt_org INTEGER,
  verlauf TEXT);
"""
KATEGORIEN = ["Maßabweichung", "Beschädigung", "Riss", "Fehlende Leistung", "Verschmutzung", "Brandschutz", "Feuchte", "Sonstiges"]
SCHWERE = ["gering", "mittel", "schwer (Sicherheit)"]
STATUS = ["offen", "in_bearbeitung", "behoben", "abgenommen", "abgelehnt"]
REVIEW_ROLES = ("admin", "bauleitung", "bauherr", "fm", "pruefer")


class Maengel:
    def __init__(self, P):
        self.P = P
        self._ensure()

    def _ensure(self):
        P = self.P
        P.db.conn.executescript(SCHEMA)
        # v4: Lokalisierung im Modell (Klickpunkt im 3D-Zwilling), Geschoss, Gewerk, Bauteilbezeichnung, Ortsangabe
        cols = {r[1] for r in P.db.conn.execute("PRAGMA table_info(maengel)")}
        for c in ("pos", "geschoss", "gewerk", "bauteil", "ort_text"):
            if c not in cols:
                P.db.conn.execute(f"ALTER TABLE maengel ADD COLUMN {c} TEXT")
        P.db.conn.commit()

    def reset(self):
        self.P.db.x("DELETE FROM maengel")

    # ------------------------------------------------------------------ Hilfen
    def _abnahme_datum(self):
        r = self.P.db.one("SELECT event_time FROM events WHERE biz_step='accepting' ORDER BY seq LIMIT 1")
        return r["event_time"][:10] if r else None

    def gewaehrleistung(self):
        ab = self._abnahme_datum()
        jahre = int((self.P.db.get("vertrag") or {}).get("gewaehrleistung_jahre", 5))
        if not ab:
            return {"abnahme": None, "jahre": jahre, "ende": None, "phase": "bau"}
        ende = (datetime.fromisoformat(ab) + timedelta(days=365 * jahre)).date().isoformat()
        now = self.P.clock.now().date().isoformat()
        return {"abnahme": ab, "jahre": jahre, "ende": ende, "phase": "gewaehrleistung" if now <= ende else "nach_gewaehrleistung"}

    def _row(self, r):
        r["fotos"] = json.loads(r["fotos"] or "[]")
        r["pos"] = json.loads(r["pos"]) if r.get("pos") else None
        r["verlauf"] = json.loads(r["verlauf"] or "[]")
        r["ueberfaellig"] = bool(r["frist"] and r["status"] in ("offen", "in_bearbeitung") and r["frist"] < self.P.clock.now().date().isoformat())
        return r

    def can_see(self, user, r):
        if user["role"] in REVIEW_ROLES or user.can("admin"):
            return True
        return r["org_id"] == user.get("org_id") or r["erstellt_von"] == user.get("username")

    def liste(self, user, element=None, wall=None):
        self._ensure()
        sql, a = "SELECT * FROM maengel", []
        if element:
            sql += " WHERE element=?"; a.append(element)
        elif wall:
            sql += " WHERE wall=?"; a.append(wall)
        return [self._row(r) for r in self.P.db.q(sql + " ORDER BY id DESC", tuple(a)) if self.can_see(user, r)]

    def get(self, mid):
        r = self.P.db.one("SELECT * FROM maengel WHERE id=?", (mid,))
        return self._row(r) if r else None

    # ------------------------------------------------------------------ Melden
    def melden(self, user, kind, key, titel, kategorie, schwere="mittel", beschreibung="", org_id=None, frist=None,
               foto=None, element=None, pos=None, ort_text="", geschoss=None):
        self._ensure()
        db = self.P.db
        wall = wall_name = None
        gewerk = bauteil = None
        if kind == "el":
            element = key
        if element:
            e = db.one("SELECT kind, wall, wall_name, storey, course FROM elements WHERE guid=?", (element,))
            if not e:
                raise ValueError("Bauteil unbekannt")
            wall, wall_name = e["wall"], e["wall_name"]
            geschoss = geschoss or e["storey"]
            if (wall or "").startswith("gw:"):
                gewerk, bauteil = wall[3:], wall_name
            else:
                gewerk = "mauerwerk"
                bauteil = f"{e['kind']} · {wall_name} · Schicht {(e['course'] or 0) + 1}"
        elif kind == "wall":
            e = db.one("SELECT wall_name, storey FROM elements WHERE wall=? LIMIT 1", (key,))
            wall, wall_name = key, e["wall_name"] if e else key
            gewerk, bauteil = "mauerwerk", wall_name
            geschoss = geschoss or (e["storey"] if e else None)
        elif kind == "section":
            gewerk, bauteil = "mauerwerk", f"Bauabschnitt {key}"
        org = STORE.one("SELECT * FROM orgs WHERE id=?", (int(org_id),)) if org_id else None
        if not frist:
            frist = (self.P.clock.now() + timedelta(days=3 if schwere.startswith("schwer") else 14)).date().isoformat()
        g = self.gewaehrleistung()
        n = db.one("SELECT COUNT(*) n FROM maengel")["n"] + 1
        nr = f"M-{n:04d}"
        verlauf = [{"t": self.P.clock.iso(), "wer": user.get("name"), "org": user.get("org"), "status": "offen", "text": "gemeldet"}]
        fotos = foto if isinstance(foto, list) else ([foto] if foto else [])
        foto = fotos[0] if fotos else None
        cur = db.x("INSERT INTO maengel(nr,titel,beschreibung,kategorie,schwere,phase,objekt_kind,objekt_key,element,wall,wall_name,org_id,"
                   "org_name,frist,status,fotos,erstellt,erstellt_von,erstellt_org,verlauf,pos,geschoss,gewerk,bauteil,ort_text) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (nr, titel, beschreibung, kategorie, schwere, g["phase"], kind, key, element, wall, wall_name,
                    org["id"] if org else None, org["name"] if org else None, frist, "offen", json.dumps(fotos),
                    self.P.clock.iso(), user.get("username"), user.get("org_id"), json.dumps(verlauf, ensure_ascii=False),
                    json.dumps([round(float(x), 3) for x in pos]) if pos else None, geschoss, gewerk, bauteil, ort_text or None))
        subjects = [f"el:{element}"] if element else []
        subjects += [f"wall:{wall}"] if wall else []
        subjects += ["building"] if kind == "building" else []
        subjects += [f"section:{int(key) - 1}"] if kind == "section" else []
        self.P.events.capture("ObjectEvent", "inspecting", phase="betrieb" if g["phase"] != "bau" else "bau", disposition="non_conformant",
                              summary=f"Mangel {nr} gemeldet: {titel} ({kategorie}, {schwere})"
                                      f"{' – zuständig ' + org['name'] if org else ''}, Frist {frist}",
                              subjects=subjects or ["building"], read_point="urn:pro:maengel",
                              extra={"typ": "mangel", "mangel": nr, "kategorie": kategorie, "schwere": schwere, "foto": foto,
                                     "ort": {"geschoss": geschoss, "bauteil": bauteil, "angabe": ort_text or None,
                                             "xyz": [round(float(x), 2) for x in pos] if pos else None},
                                     "zustaendig": org["name"] if org else None, "frist": frist,
                                     "gewaehrleistung": g["phase"] == "gewaehrleistung"})
        STORE.audit(user, "mangel:melden", nr, {"titel": titel, "objekt": f"{kind}:{key}"})
        return self.get(cur.lastrowid)

    # ------------------------------------------------------------------ Status
    def erlaubte_wechsel(self, user, r):
        out = []
        resp = r["org_id"] == user.get("org_id") or user.can("admin")
        review = user["role"] in REVIEW_ROLES or r["erstellt_von"] == user.get("username")
        if resp and r["status"] == "offen":
            out.append(("in_bearbeitung", "In Bearbeitung"))
        if resp and r["status"] in ("offen", "in_bearbeitung"):
            out.append(("behoben", "Behoben melden"))
        if review and r["status"] == "behoben":
            out += [("abgenommen", "Mangelbeseitigung abnehmen"), ("offen", "Zurückweisen (nicht behoben)")]
        if review and r["status"] in ("offen", "in_bearbeitung"):
            out.append(("abgelehnt", "Kein Mangel / stornieren"))
        return out

    def status(self, user, mid, neu, kommentar="", foto=None):
        r = self.get(mid)
        if not r:
            raise ValueError("Mangel unbekannt")
        if neu not in [x[0] for x in self.erlaubte_wechsel(user, r)]:
            raise PermissionError("Dieser Statuswechsel ist für deine Rolle/Firma nicht erlaubt.")
        r["verlauf"].append({"t": self.P.clock.iso(), "wer": user.get("name"), "org": user.get("org"), "status": neu, "text": kommentar})
        fotos = r["fotos"] + ([foto] if foto else [])
        self.P.db.x("UPDATE maengel SET status=?, verlauf=?, fotos=? WHERE id=?",
                    (neu, json.dumps(r["verlauf"], ensure_ascii=False), json.dumps(fotos), mid))
        step, disp = {"in_bearbeitung": ("other", None), "behoben": ("repairing", None), "abgenommen": ("inspecting", "conformant"),
                      "offen": ("inspecting", "non_conformant"), "abgelehnt": ("other", None)}[neu]
        subjects = ([f"el:{r['element']}"] if r["element"] else []) + ([f"wall:{r['wall']}"] if r["wall"] else []) or ["building"]
        self.P.events.capture("ObjectEvent", step, phase="betrieb" if r["phase"] != "bau" else "bau", disposition=disp,
                              summary=f"Mangel {r['nr']}: {dict(self.erlaubte_wechsel(user, r)).get(neu, neu)}"
                                      f"{' – ' + kommentar if kommentar else ''}",
                              subjects=subjects, read_point="urn:pro:maengel",
                              extra={"typ": "mangel", "mangel": r["nr"], "status": neu, "foto": foto})
        STORE.audit(user, f"mangel:{neu}", r["nr"], kommentar)
        return self.get(mid)

    def statistik(self):
        rows = self.P.db.q("SELECT status, COUNT(*) n FROM maengel GROUP BY status")
        return {r["status"]: r["n"] for r in rows}
