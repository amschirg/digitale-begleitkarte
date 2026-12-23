"""Version 1: alles in PostgreSQL (JSONB-Dokumente, Ereignis-Log mit Hash-Kette, Graph per rekursivem CTE, LISTEN/NOTIFY)."""
import json
import threading
import time

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app import config
from app.stores.base import Store, LEBENSZYKLUS_RELS, KONTEXT_RELS

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k text PRIMARY KEY, v jsonb);
CREATE TABLE IF NOT EXISTS bauteile (
  id text PRIMARY KEY, guid text, aktiv boolean DEFAULT true, kategorie text, phase text, daten jsonb NOT NULL);
CREATE INDEX IF NOT EXISTS bauteile_guid ON bauteile (guid);
CREATE INDEX IF NOT EXISTS bauteile_daten ON bauteile USING gin (daten jsonb_path_ops);
CREATE TABLE IF NOT EXISTS ereignisse (
  seq bigserial PRIMARY KEY, schritt_idx int, schritt text, bauteil_id text, zeit timestamptz, typ text,
  daten jsonb, prev_hash text, hash text);
CREATE INDEX IF NOT EXISTS ereignisse_bauteil ON ereignisse (bauteil_id, seq);
CREATE TABLE IF NOT EXISTS knoten (id text PRIMARY KEY, typ text, name text, schritt_idx int);
CREATE TABLE IF NOT EXISTS beziehungen (von text, rel text, nach text, schritt_idx int, PRIMARY KEY (von, rel, nach));
CREATE INDEX IF NOT EXISTS beziehungen_nach ON beziehungen (nach);
CREATE TABLE IF NOT EXISTS kennungen (code text PRIMARY KEY, bauteil_id text, version int, gueltig boolean, schritt_idx int);
CREATE INDEX IF NOT EXISTS kennungen_bauteil ON kennungen (bauteil_id);
"""

GRAPH_SQL = """WITH RECURSIVE g(von, rel, nach, tiefe) AS (
  SELECT von, rel, nach, 1 FROM beziehungen
   WHERE (von = %(id)s OR nach = %(id)s) AND rel = ANY(%(rels)s)
  UNION
  SELECT b.von, b.rel, b.nach, g.tiefe + 1 FROM beziehungen b
    JOIN g ON b.von IN (g.von, g.nach) OR b.nach IN (g.von, g.nach)
   WHERE b.rel = ANY(%(rels)s) AND g.tiefe < %(tiefe)s)
SELECT DISTINCT von, rel, nach FROM g"""


class PostgresStore(Store):
    name = "postgres"
    systeme = ["PostgreSQL"]

    def __init__(self):
        self.dbname = f"bk_{config.APP_NAME}".lower()
        self.lock = threading.RLock()
        self.conn = self._verbinden()
        with self.lock:
            self.conn.execute(SCHEMA)
        self.version = self.conn.execute("SHOW server_version").fetchone()["server_version"]

    def _url(self, db):
        base = config.POSTGRES_URL.rsplit("/", 1)[0]
        return f"{base}/{db}"

    def _verbinden(self):
        letzter = None
        for _ in range(60):
            try:
                with psycopg.connect(config.POSTGRES_URL, autocommit=True) as c:
                    if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (self.dbname,)).fetchone():
                        c.execute(f'CREATE DATABASE "{self.dbname}"')
                return psycopg.connect(self._url(self.dbname), autocommit=True, row_factory=dict_row)
            except psycopg.OperationalError as e:
                letzter = e
                time.sleep(2)
        raise RuntimeError(f"PostgreSQL nicht erreichbar: {letzter}")

    def q(self, sql, args=None):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def x(self, sql, args=None):
        with self.lock:
            self.conn.execute(sql, args)

    def many(self, sql, rows):
        if not rows:
            return
        with self.lock, self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.executemany(sql, rows)

    # ---------------------------------------------------------------- kv
    def reset(self):
        self.x("TRUNCATE kv, bauteile, ereignisse, knoten, beziehungen, kennungen RESTART IDENTITY")

    def kv_get(self, k, default=None):
        r = self.q("SELECT v FROM kv WHERE k=%s", (k,))
        return r[0]["v"] if r else default

    def kv_set(self, k, v):
        self.x("INSERT INTO kv (k, v) VALUES (%s, %s) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v", (k, Jsonb(v)))

    # ---------------------------------------------------------------- Bauteile
    def bauteile_setzen(self, liste):
        self.x("TRUNCATE bauteile")
        self.bauteile_upsert(liste)

    def bauteile_upsert(self, liste):
        self.many("""INSERT INTO bauteile (id, guid, aktiv, kategorie, phase, daten) VALUES (%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (id) DO UPDATE SET guid=EXCLUDED.guid, aktiv=EXCLUDED.aktiv, kategorie=EXCLUDED.kategorie,
                     phase=EXCLUDED.phase, daten=EXCLUDED.daten""",
                  [(b["id"], b.get("guid"), b.get("aktiv", True), b.get("kategorie"), b.get("phase"), Jsonb(b)) for b in liste])

    def bauteil(self, bid):
        r = self.q("SELECT daten FROM bauteile WHERE id=%s", (bid,))
        return r[0]["daten"] if r else None

    def bauteile(self, nur_aktiv=False):
        sql = "SELECT daten FROM bauteile" + (" WHERE aktiv" if nur_aktiv else "") + " ORDER BY id"
        return [r["daten"] for r in self.q(sql)]

    # ---------------------------------------------------------------- Ereignisse
    def _ereignisse_schreiben(self, liste):
        self.many("""INSERT INTO ereignisse (schritt_idx, schritt, bauteil_id, zeit, typ, daten, prev_hash, hash)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                  [(e["schritt_idx"], e["schritt"], e["bauteil_id"], e["zeit"], e["typ"], Jsonb(e["daten"]), e["prev_hash"], e["hash"])
                   for e in liste])

    def letzter_hash(self):
        r = self.q("SELECT hash FROM ereignisse ORDER BY seq DESC LIMIT 1")
        return r[0]["hash"] if r else None

    @staticmethod
    def _e(r):
        r = dict(r)
        z = r["zeit"]
        r["zeit"] = z.strftime("%Y-%m-%dT%H:%M:%S") if hasattr(z, "strftime") else z
        return r

    def ereignisse(self, bauteil_id=None, schritt=None, limit=None):
        sql, a = "SELECT * FROM ereignisse WHERE true", []
        if bauteil_id:
            sql += " AND bauteil_id=%s"; a.append(bauteil_id)
        if schritt:
            sql += " AND schritt=%s"; a.append(schritt)
        if limit:
            sql = f"SELECT * FROM ({sql} ORDER BY seq DESC LIMIT {int(limit)}) t"
        return [self._e(r) for r in self.q(sql + " ORDER BY seq", a)]

    def ereignis_anzahl(self):
        return {r["bauteil_id"]: r["n"] for r in self.q("SELECT bauteil_id, count(*) n FROM ereignisse GROUP BY bauteil_id")}

    def ereignisse_loeschen_ab(self, s):
        self.x("DELETE FROM ereignisse WHERE schritt_idx >= %s", (s,))

    # ---------------------------------------------------------------- Graph
    def knoten_setzen(self, liste):
        self.many("INSERT INTO knoten (id, typ, name, schritt_idx) VALUES (%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING",
                  [(k["id"], k["typ"], k.get("name"), k.get("schritt_idx", 0)) for k in liste])

    def kanten_setzen(self, liste):
        self.many("INSERT INTO beziehungen (von, rel, nach, schritt_idx) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                  [(k["von"], k["rel"], k["nach"], k.get("schritt_idx", 0)) for k in liste])

    def graph_loeschen_ab(self, s):
        self.x("DELETE FROM beziehungen WHERE schritt_idx >= %s", (s,))
        self.x("DELETE FROM knoten WHERE schritt_idx >= %s", (s,))

    def graph(self, bid, tiefe=4):
        kanten = self.q(GRAPH_SQL, dict(id=bid, rels=list(LEBENSZYKLUS_RELS), tiefe=tiefe))
        ids = {bid} | {k["von"] for k in kanten} | {k["nach"] for k in kanten}
        kanten += self.q("SELECT von, rel, nach FROM beziehungen WHERE von = ANY(%s) AND rel = ANY(%s)", (list(ids), list(KONTEXT_RELS)))
        ids |= {k["nach"] for k in kanten}
        knoten = {r["id"]: dict(r) for r in self.q("SELECT id, typ, name FROM knoten WHERE id = ANY(%s)", (list(ids),))}
        for r in self.q("SELECT id, daten->>'name' AS name FROM bauteile WHERE id = ANY(%s)", (list(ids),)):
            knoten[r["id"]] = dict(id=r["id"], typ="Bauteil", name=r["name"])
        return dict(knoten=list(knoten.values()), kanten=[dict(k) for k in kanten])

    # ---------------------------------------------------------------- Kennungen
    def kennungen_setzen(self, liste):
        self.many("""INSERT INTO kennungen (code, bauteil_id, version, gueltig, schritt_idx) VALUES (%s,%s,%s,%s,%s)
                     ON CONFLICT (code) DO UPDATE SET gueltig=EXCLUDED.gueltig, version=EXCLUDED.version""",
                  [(k["code"], k["bauteil_id"], k.get("version", 1), k.get("gueltig", True), k.get("schritt_idx", 0)) for k in liste])

    def kennung(self, code):
        r = self.q("SELECT * FROM kennungen WHERE code=%s", (code,))
        return dict(r[0]) if r else None

    def kennungen_von(self, bid):
        return [dict(r) for r in self.q("SELECT * FROM kennungen WHERE bauteil_id=%s ORDER BY version", (bid,))]

    def kennungen_loeschen_ab(self, s):
        self.x("DELETE FROM kennungen WHERE schritt_idx >= %s", (s,))

    # ---------------------------------------------------------------- Live
    def live_setzen(self, status_liste):
        pass   # Live-Zustand steckt in bauteile (phase/daten) – kein Zweitsystem nötig

    def live_alle(self):
        from app.stores.base import live_status
        return [live_status(b) for b in self.bauteile()]

    def publish(self, msg):
        # NOTIFY-Nutzlast max. 8000 Byte → große Nachrichten in Teile packen
        def enc(m):
            return json.dumps(m, default=str, ensure_ascii=False)
        bts = msg.get("bauteile") or []
        if len(enc(msg).encode()) <= 7500 or not bts:
            teile = [msg]
        else:
            teile, akt = [], dict(msg, bauteile=[])
            for b in bts:
                akt["bauteile"].append(b)
                if len(enc(akt).encode()) > 7500 and len(akt["bauteile"]) > 1:
                    akt["bauteile"].pop()
                    teile.append(akt)
                    akt = dict(msg, bauteile=[b], ereignisse=[])
            teile.append(akt)
        for t in teile:
            self.x("SELECT pg_notify('bk_live', %s)", (enc(t),))

    def listen(self, callback):
        def run():
            while True:
                try:
                    c = psycopg.connect(self._url(self.dbname), autocommit=True)
                    c.execute("LISTEN bk_live")
                    for n in c.notifies():
                        try:
                            callback(json.loads(n.payload))
                        except Exception:  # noqa: BLE001
                            pass
                except Exception:  # noqa: BLE001
                    time.sleep(2)
        threading.Thread(target=run, daemon=True, name="pg-listen").start()

    # ---------------------------------------------------------------- Statistik / Vergleich
    def statistik(self):
        tabellen = {}
        for t in ("bauteile", "ereignisse", "knoten", "beziehungen", "kennungen", "kv"):
            r = self.q(f"SELECT count(*) n, pg_total_relation_size('{t}') b FROM {t}")[0]
            tabellen[t] = dict(eintraege=r["n"], bytes=r["b"])
        groesse = self.q("SELECT pg_database_size(current_database()) b")[0]["b"]
        return [dict(system="PostgreSQL", version=self.version, ok=True, datenbank=self.dbname, bytes=groesse,
                     rolle="Bauteilakten (JSONB), Ereignisse, Graph, Kennungen, Live (NOTIFY)", objekte=tabellen)]

    def benchmark_abfragen(self, bid, code):
        rels = list(LEBENSZYKLUS_RELS)
        return [
            ("Bauteilakte laden", "PostgreSQL", "SELECT daten FROM bauteile WHERE id = $1", lambda: self.bauteil(bid)),
            ("Lebenslauf (alle Ereignisse eines Bauteils)", "PostgreSQL",
             "SELECT * FROM ereignisse WHERE bauteil_id = $1 ORDER BY seq", lambda: self.ereignisse(bauteil_id=bid)),
            ("Wiederverwendbare Bauteile (JSON-Abfrage)", "PostgreSQL",
             "SELECT id FROM bauteile WHERE daten @> '{\"daten\":{\"rueckbau\":{\"verwertung\":\"Wiederverwendung\"}}}'",
             lambda: self.q("""SELECT id FROM bauteile WHERE daten @> '{"daten":{"rueckbau":{"verwertung":"Wiederverwendung"}}}'""")),
            ("Kreislauf-Herkunft (Graph, 4 Ebenen)", "PostgreSQL", GRAPH_SQL.replace("%(id)s", "$1").replace("%(rels)s", "$2").replace("%(tiefe)s", "4"),
             lambda: self.q(GRAPH_SQL, dict(id=bid, rels=rels, tiefe=4))),
            ("Scan auflösen (Kennung → Bauteil)", "PostgreSQL", "SELECT * FROM kennungen WHERE code = $1", lambda: self.kennung(code)),
            ("Live-Status aller Bauteile", "PostgreSQL", "SELECT id, phase, daten->>'zustand' FROM bauteile",
             lambda: self.q("SELECT id, phase, daten->>'zustand' z FROM bauteile")),
            ("Hash-Kette prüfen (Manipulationsschutz)", "PostgreSQL", "SELECT * FROM ereignisse ORDER BY seq  -- + SHA-256 je Zeile",
             lambda: self.kette_pruefen()),
        ]
