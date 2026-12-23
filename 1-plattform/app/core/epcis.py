"""EPCIS-2.0-Ereignisse: Erzeugen, Erfassen (append-only + Hash-Kette), Abfragen.

Jeder Prozessschritt (Produktion, Prüfung, Versand, Annahme, Verbau, Prüfung,
Betrieb, Rückbau) erzeugt genau ein solches Ereignis. Die Begleitkarte eines
Objekts ist die Menge aller Ereignisse, die es betreffen – sie wächst nur.
"""
import hashlib
import json
import threading
import uuid
from datetime import datetime, timedelta

from app.config import settings
from app.core import bus

CONTEXT = ["https://ref.gs1.org/standards/epcis/epcis-context.jsonld",
           {"bk": "https://example.org/begleitkarte#"}]
GENESIS = "0" * 64
SIM_ACTOR = {"name": "Simulation", "org": "Prototyp", "rolle": "simulation", "quelle": "simulation"}


class Clock:
    """Simulationsuhr – Zeitstempel der Ereignisse laufen in Simulationszeit."""

    def __init__(self, db):
        self.db = db

    def now(self) -> datetime:
        v = self.db.get("clock")
        return datetime.fromisoformat(v) if v else datetime(2027, 3, 1, 6, 0, 0)

    def set(self, dt: datetime):
        self.db.set("clock", dt.isoformat())

    def advance(self, **kw) -> datetime:
        dt = self.now() + timedelta(**kw)
        self.set(dt)
        return dt

    def iso(self) -> str:
        return self.now().strftime("%Y-%m-%dT%H:%M:%S") + settings.tz_offset


class EventStore:
    def __init__(self, db, clock: Clock):
        self.db, self.clock = db, clock
        self._tl = threading.local()      # Akteur je Thread (Person, Roboter oder Simulation)

    def set_actor(self, actor):
        self._tl.actor = actor

    def get_actor(self):
        return getattr(self._tl, "actor", None)

    # -------------------------------------------------------------- capture
    def capture(self, etype: str, biz_step: str, *, phase: str, summary: str, subjects: list[str],
                action: str = "OBSERVE", disposition: str | None = None, read_point: str | None = None,
                biz_location: str | None = None, epc_list=None, quantity_list=None, parent_id=None,
                child_quantity_list=None, sensor=None, extra: dict | None = None, actor: dict | None = None,
                input_quantity_list=None, output_quantity_list=None) -> dict:
        ev = {"@context": CONTEXT, "type": etype, "eventID": f"urn:uuid:{uuid.uuid4()}",
              "eventTime": self.clock.iso(), "eventTimeZoneOffset": settings.tz_offset,
              "action": action, "bizStep": biz_step}
        if disposition:
            ev["disposition"] = disposition
        if parent_id:
            ev["parentID"] = parent_id
        if epc_list:
            ev["epcList" if etype == "ObjectEvent" else "childEPCs"] = epc_list
        if quantity_list:
            ev["quantityList"] = quantity_list
        if child_quantity_list:
            ev["childQuantityList"] = child_quantity_list
        if input_quantity_list:
            ev["inputQuantityList"] = input_quantity_list
        if output_quantity_list:
            ev["outputQuantityList"] = output_quantity_list
        if read_point:
            ev["readPoint"] = {"id": read_point}
        if biz_location:
            ev["bizLocation"] = {"id": biz_location}
        if sensor:
            ev["sensorElementList"] = [{"sensorMetadata": {"time": ev["eventTime"]}, "sensorReport": sensor}]
        for k, v in (extra or {}).items():
            if v is not None:
                ev[f"bk:{k}"] = v
        ev["bk:akteur"] = actor or self.get_actor() or SIM_ACTOR
        # Außenbedingungen auf der Baustelle (Temperatur, Feuchte, Wind, Niederschlag) + Prüfung gegen die Gewerk-Regeln
        cond = getattr(self, "conditions", None)
        if cond and phase in ("bau", "betrieb") and "bk:bedingungen" not in ev:
            gew = ev.get("bk:gewerk") or ("mauerwerk" if biz_step in ("installing", "replacing") else None)
            try:
                ev["bk:bedingungen"] = cond(gew)
            except Exception as exc:  # noqa: BLE001 – Wetter darf den Bauablauf nie blockieren
                ev["bk:bedingungen"] = {"fehler": str(exc)[:80]}
        with self.db.lock:
            last = self.db.one("SELECT hash FROM events ORDER BY seq DESC LIMIT 1")
            prev = last["hash"] if last else GENESIS
            body = json.dumps(ev, ensure_ascii=False, sort_keys=True)
            h = hashlib.sha256((prev + body).encode()).hexdigest()
            cur = self.db.conn.execute(
                "INSERT INTO events(event_id,event_time,etype,biz_step,phase,summary,body,prev_hash,hash) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (ev["eventID"], ev["eventTime"], etype, biz_step, phase, summary, body, prev, h))
            seq = cur.lastrowid
            self.db.conn.executemany("INSERT INTO subjects(seq,subject) VALUES(?,?)", [(seq, s) for s in set(subjects)])
            self.db.conn.commit()
        bus.publish(f"begleitkarte/events/{phase}/{biz_step}", {"seq": seq, "summary": summary, "event": ev})
        return {"seq": seq, **ev}

    # -------------------------------------------------------------- queries
    def since(self, seq: int, limit: int = 200):
        rows = self.db.q("SELECT seq,event_time,etype,biz_step,phase,summary FROM events WHERE seq>? "
                         "ORDER BY seq LIMIT ?", (seq, limit))
        return rows

    def for_subjects(self, subjects: list[str]):
        if not subjects:
            return []
        ph = ",".join("?" * len(subjects))
        rows = self.db.q(f"SELECT DISTINCT e.seq,e.event_time,e.biz_step,e.phase,e.summary,e.body,e.hash "
                         f"FROM events e JOIN subjects s ON s.seq=e.seq WHERE s.subject IN ({ph}) ORDER BY e.seq",
                         tuple(subjects))
        for r in rows:
            r["body"] = json.loads(r["body"])
        return rows

    def count(self):
        return self.db.one("SELECT COUNT(*) n FROM events")["n"]

    def verify_chain(self) -> dict:
        prev = GENESIS
        n = 0
        for r in self.db.q("SELECT seq,body,prev_hash,hash FROM events ORDER BY seq"):
            n += 1
            if r["prev_hash"] != prev or hashlib.sha256((prev + r["body"]).encode()).hexdigest() != r["hash"]:
                return {"ok": False, "broken_at": r["seq"], "checked": n}
            prev = r["hash"]
        return {"ok": True, "checked": n, "head": prev[:16]}

    def export_document(self) -> dict:
        evs = [json.loads(r["body"]) for r in self.db.q("SELECT body FROM events ORDER BY seq")]
        for e in evs:
            e.pop("@context", None)
        return {"@context": CONTEXT, "type": "EPCISDocument", "schemaVersion": "2.0",
                "creationDate": self.clock.iso(), "epcisBody": {"eventList": evs}}
