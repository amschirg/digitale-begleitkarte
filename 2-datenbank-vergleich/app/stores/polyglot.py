"""Version 2: Polyglot Persistence – MongoDB (Dokumente, Ereignisse) + Neo4j (Kreislauf-Graph) + Redis (Live, Scan-Cache)."""
import json
import threading
import time

import pymongo
import redis

from app import config
from app.stores.base import Store, LEBENSZYKLUS_RELS, KONTEXT_RELS, KNOTEN_TYP, live_status

KNOTEN_LABELS = ("Bauteil", "Werk", "Material", "Projekt", "Lieferung")


class PolyglotStore(Store):
    name = "polyglot"
    systeme = ["MongoDB", "Neo4j", "Redis"]

    def __init__(self):
        self.app = config.APP_NAME
        # ---------------- MongoDB
        if config.MONGO_URL.startswith("mongomock://"):
            import mongomock
            self.mc = mongomock.MongoClient()
        else:
            self.mc = pymongo.MongoClient(config.MONGO_URL, serverSelectionTimeoutMS=3000)
            self._warten(lambda: self.mc.admin.command("ping"), "MongoDB")
        self.mock = config.MONGO_URL.startswith("mongomock://")
        self.db = self.mc[f"bk_{self.app}"]
        self.db.bauteile.create_index("guid")
        self.db.ereignisse.create_index([("bauteil_id", 1), ("seq", 1)])
        self.db.ereignisse.create_index("seq")
        # ---------------- Redis
        self.r = redis.Redis.from_url(config.REDIS_URL, decode_responses=True)
        self._warten(self.r.ping, "Redis")
        self.k = lambda s: f"bk:{self.app}:{s}"
        # ---------------- Neo4j (optional – sonst Graph in MongoDB)
        self.neo = None
        self.neo_fehler = "NEO4J_URL nicht gesetzt"
        if config.NEO4J_URL:
            try:
                from neo4j import GraphDatabase
                drv = GraphDatabase.driver(config.NEO4J_URL, auth=(config.NEO4J_USER, config.NEO4J_PASSWORD))
                self._warten(drv.verify_connectivity, "Neo4j", versuche=60)
                self.neo = drv
                for lab in KNOTEN_LABELS:
                    self.cy(f"CREATE INDEX bk_{lab.lower()} IF NOT EXISTS FOR (n:{lab}) ON (n.app, n.id)")
                self.neo_fehler = None
            except Exception as e:  # noqa: BLE001
                self.neo_fehler = str(e)[:200]
        self.systeme = ["MongoDB", "Neo4j" if self.neo else "Neo4j (nicht erreichbar → Graph in MongoDB)", "Redis"]

    @staticmethod
    def _warten(fn, name, versuche=40):
        letzter = None
        for _ in range(versuche):
            try:
                fn()
                return
            except Exception as e:  # noqa: BLE001
                letzter = e
                time.sleep(2)
        raise RuntimeError(f"{name} nicht erreichbar: {letzter}")

    def _bulk(self, coll, ops):
        """bulk_write – bei mongomock (nur Tests) einzeln ausführen."""
        if not self.mock:
            return coll.bulk_write(ops)
        for o in ops:
            if isinstance(o, pymongo.ReplaceOne):
                coll.replace_one(o._filter, o._doc, upsert=o._upsert)
            else:
                coll.update_one(o._filter, o._doc, upsert=o._upsert)

    def cy(self, query, **params):
        with self.neo.session() as s:
            return [r.data() for r in s.run(query, app=self.app, **params)]

    # ---------------------------------------------------------------- kv
    def reset(self):
        for c in ("kv", "bauteile", "ereignisse", "knoten", "beziehungen", "kennungen", "zaehler"):
            self.db[c].delete_many({})
        for key in self.r.scan_iter(self.k("*")):
            self.r.delete(key)
        if self.neo:
            self.cy("MATCH (n {app:$app}) DETACH DELETE n")

    def kv_get(self, k, default=None):
        d = self.db.kv.find_one({"_id": k})
        return d["v"] if d else default

    def kv_set(self, k, v):
        self.db.kv.replace_one({"_id": k}, {"_id": k, "v": v}, upsert=True)

    # ---------------------------------------------------------------- Bauteile (MongoDB)
    def bauteile_setzen(self, liste):
        self.db.bauteile.delete_many({})
        self.r.delete(self.k("live"))
        self.bauteile_upsert(liste)

    def bauteile_upsert(self, liste):
        if not liste:
            return
        self._bulk(self.db.bauteile, [pymongo.ReplaceOne({"_id": b["id"]}, dict(b, _id=b["id"]), upsert=True) for b in liste])
        self.live_setzen([live_status(b) for b in liste])
        neu = [dict(id=b["id"], typ="Bauteil", name=b.get("name"), schritt_idx=b.get("schritt_idx", 0)) for b in liste]
        self.knoten_setzen(neu)

    @staticmethod
    def _ohne_id(d):
        if d:
            d.pop("_id", None)
        return d

    def bauteil(self, bid):
        return self._ohne_id(self.db.bauteile.find_one({"_id": bid}))

    def bauteile(self, nur_aktiv=False):
        q = {"aktiv": True} if nur_aktiv else {}
        return [self._ohne_id(d) for d in self.db.bauteile.find(q).sort("_id", 1)]

    # ---------------------------------------------------------------- Ereignisse (MongoDB)
    def _ereignisse_schreiben(self, liste):
        if not liste:
            return
        z = self.db.zaehler.find_one_and_update({"_id": "seq"}, {"$inc": {"n": len(liste)}}, upsert=True,
                                                return_document=pymongo.ReturnDocument.AFTER)
        start = z["n"] - len(liste) + 1
        docs = []
        for i, e in enumerate(liste):
            e["seq"] = start + i
            docs.append(dict(e, _id=e["seq"]))
        self.db.ereignisse.insert_many(docs)

    def letzter_hash(self):
        d = self.db.ereignisse.find_one(sort=[("seq", -1)])
        return d["hash"] if d else None

    def ereignisse(self, bauteil_id=None, schritt=None, limit=None):
        q = {}
        if bauteil_id:
            q["bauteil_id"] = bauteil_id
        if schritt:
            q["schritt"] = schritt
        cur = self.db.ereignisse.find(q, {"_id": 0}).sort("seq", -1 if limit else 1)
        if limit:
            return list(reversed(list(cur.limit(int(limit)))))
        return list(cur)

    def ereignis_anzahl(self):
        return {d["_id"]: d["n"] for d in self.db.ereignisse.aggregate([{"$group": {"_id": "$bauteil_id", "n": {"$sum": 1}}}])}

    def ereignisse_loeschen_ab(self, s):
        self.db.ereignisse.delete_many({"schritt_idx": {"$gte": s}})
        last = self.db.ereignisse.find_one(sort=[("seq", -1)])
        self.db.zaehler.replace_one({"_id": "seq"}, {"_id": "seq", "n": last["seq"] if last else 0}, upsert=True)

    # ---------------------------------------------------------------- Graph (Neo4j, sonst MongoDB)
    def knoten_setzen(self, liste):
        if not liste:
            return
        if self.neo:
            for lab in KNOTEN_LABELS:
                rows = [dict(id=k["id"], name=k.get("name") or k["id"], s=k.get("schritt_idx", 0)) for k in liste if k["typ"] == lab]
                if rows:
                    self.cy(f"UNWIND $rows AS r MERGE (n:{lab} {{app:$app, id:r.id}}) "
                            "ON CREATE SET n.schritt_idx = r.s SET n.name = r.name", rows=rows)
        else:
            self._bulk(self.db.knoten, [pymongo.UpdateOne({"_id": k["id"]}, {"$set": {"typ": k["typ"], "name": k.get("name")},
                                                         "$setOnInsert": {"schritt_idx": k.get("schritt_idx", 0)}}, upsert=True)
                                       for k in liste])

    def kanten_setzen(self, liste):
        if not liste:
            return
        if self.neo:
            for rel in set(k["rel"] for k in liste):
                ziel = KNOTEN_TYP[rel]
                rows = [dict(von=k["von"], nach=k["nach"], s=k.get("schritt_idx", 0)) for k in liste if k["rel"] == rel]
                self.cy(f"UNWIND $rows AS r MATCH (a:Bauteil {{app:$app, id:r.von}}) MATCH (b:{ziel} {{app:$app, id:r.nach}}) "
                        f"MERGE (a)-[x:{rel}]->(b) SET x.app = $app, x.schritt_idx = r.s", rows=rows)
        else:
            self._bulk(self.db.beziehungen, [pymongo.UpdateOne({"_id": f"{k['von']}|{k['rel']}|{k['nach']}"},
                                                              {"$set": dict(von=k["von"], rel=k["rel"], nach=k["nach"],
                                                                            schritt_idx=k.get("schritt_idx", 0))}, upsert=True)
                                            for k in liste])

    def graph_loeschen_ab(self, s):
        if self.neo:
            self.cy("MATCH ()-[x {app:$app}]->() WHERE x.schritt_idx >= $s DELETE x", s=s)
            self.cy("MATCH (n {app:$app}) WHERE n.schritt_idx >= $s DETACH DELETE n", s=s)
        else:
            self.db.beziehungen.delete_many({"schritt_idx": {"$gte": s}})
            self.db.knoten.delete_many({"schritt_idx": {"$gte": s}})

    CY_GRAPH = ("MATCH (b:Bauteil {app:$app, id:$id})-[rs:ERSETZT_DURCH|WIEDERVERWENDET_ALS|RECYCELT_ZU*1..4]-(x)\n"
                "UNWIND rs AS r RETURN DISTINCT startNode(r).id AS von, type(r) AS rel, endNode(r).id AS nach")

    def graph(self, bid, tiefe=4):
        if self.neo:
            kanten = self.cy(self.CY_GRAPH, id=bid)
            ids = {bid} | {k["von"] for k in kanten} | {k["nach"] for k in kanten}
            kanten += self.cy("MATCH (n:Bauteil {app:$app})-[r:HERGESTELLT_IN|GELIEFERT_MIT|VERBAUT_IN]->(c) WHERE n.id IN $ids "
                              "RETURN n.id AS von, type(r) AS rel, c.id AS nach", ids=list(ids))
            ids |= {k["nach"] for k in kanten}
            knoten = self.cy("MATCH (n {app:$app}) WHERE n.id IN $ids RETURN n.id AS id, labels(n)[0] AS typ, n.name AS name", ids=list(ids))
            return dict(knoten=knoten, kanten=kanten)
        # Fallback: Breitensuche über MongoDB
        kanten, seen, front = [], {bid}, {bid}
        for _ in range(tiefe):
            neu = set()
            for d in self.db.beziehungen.find({"rel": {"$in": list(LEBENSZYKLUS_RELS)},
                                               "$or": [{"von": {"$in": list(front)}}, {"nach": {"$in": list(front)}}]}):
                k = dict(von=d["von"], rel=d["rel"], nach=d["nach"])
                if k not in kanten:
                    kanten.append(k)
                neu |= {d["von"], d["nach"]}
            front = neu - seen
            seen |= neu
            if not front:
                break
        for d in self.db.beziehungen.find({"von": {"$in": list(seen)}, "rel": {"$in": list(KONTEXT_RELS)}}):
            kanten.append(dict(von=d["von"], rel=d["rel"], nach=d["nach"]))
            seen.add(d["nach"])
        knoten = [dict(id=d["_id"], typ=d["typ"], name=d.get("name")) for d in self.db.knoten.find({"_id": {"$in": list(seen)}})]
        return dict(knoten=knoten, kanten=kanten)

    # ---------------------------------------------------------------- Kennungen (Redis + MongoDB-Sicherung)
    def kennungen_setzen(self, liste):
        if not liste:
            return
        pipe = self.r.pipeline()
        for k in liste:
            pipe.hset(self.k("kennung"), k["code"], json.dumps(k))
        pipe.execute()
        self._bulk(self.db.kennungen, [pymongo.ReplaceOne({"_id": k["code"]}, dict(k, _id=k["code"]), upsert=True) for k in liste])

    def kennung(self, code):
        v = self.r.hget(self.k("kennung"), code)
        if v:
            return json.loads(v)
        return self._ohne_id(self.db.kennungen.find_one({"_id": code}))

    def kennungen_von(self, bid):
        return [self._ohne_id(d) for d in self.db.kennungen.find({"bauteil_id": bid}).sort("version", 1)]

    def kennungen_loeschen_ab(self, s):
        for d in self.db.kennungen.find({"schritt_idx": {"$gte": s}}):
            self.r.hdel(self.k("kennung"), d["_id"])
        self.db.kennungen.delete_many({"schritt_idx": {"$gte": s}})

    # ---------------------------------------------------------------- Live (Redis)
    def live_setzen(self, status_liste):
        if status_liste:
            self.r.hset(self.k("live"), mapping={s["id"]: json.dumps(s) for s in status_liste})

    def live_alle(self):
        return sorted((json.loads(v) for v in self.r.hgetall(self.k("live")).values()), key=lambda s: s["id"])

    def publish(self, msg):
        self.r.publish(self.k("kanal"), json.dumps(msg, default=str, ensure_ascii=False))

    def listen(self, callback):
        def run():
            while True:
                try:
                    ps = self.r.pubsub(ignore_subscribe_messages=True)
                    ps.subscribe(self.k("kanal"))
                    for m in ps.listen():
                        try:
                            callback(json.loads(m["data"]))
                        except Exception:  # noqa: BLE001
                            pass
                except Exception:  # noqa: BLE001
                    time.sleep(2)
        threading.Thread(target=run, daemon=True, name="redis-listen").start()

    # ---------------------------------------------------------------- Statistik / Vergleich
    def statistik(self):
        out = []
        try:
            st = self.db.command("dbstats")
            ver = self.mc.server_info().get("version", "?")
            out.append(dict(system="MongoDB", version=ver, ok=True, datenbank=self.db.name, bytes=st.get("storageSize", 0),
                            rolle="Bauteilakten (Dokumente), Ereignisse (Hash-Kette), Kennungen (Sicherung)" + ("" if self.neo else ", Graph (Fallback)"),
                            objekte={c: dict(eintraege=self.db[c].count_documents({})) for c in
                                     ("bauteile", "ereignisse", "kennungen", "kv") + (() if self.neo else ("knoten", "beziehungen"))}))
        except Exception as e:  # noqa: BLE001
            out.append(dict(system="MongoDB", ok=False, fehler=str(e)[:200]))
        if self.neo:
            try:
                n = self.cy("MATCH (n {app:$app}) RETURN labels(n)[0] AS l, count(*) AS c")
                r = self.cy("MATCH ()-[x {app:$app}]->() RETURN type(x) AS t, count(*) AS c")
                ver = self.cy("CALL dbms.components() YIELD versions RETURN versions[0] AS v")[0]["v"]
                obj = {f"Knoten :{x['l']}": dict(eintraege=x["c"]) for x in n}
                obj.update({f"Kante :{x['t']}": dict(eintraege=x["c"]) for x in r})
                out.append(dict(system="Neo4j", version=ver, ok=True, datenbank="neo4j (Eigenschaft app)", rolle="Kreislauf-Graph", objekte=obj))
            except Exception as e:  # noqa: BLE001
                out.append(dict(system="Neo4j", ok=False, fehler=str(e)[:200]))
        else:
            out.append(dict(system="Neo4j", ok=False, fehler=self.neo_fehler, rolle="Kreislauf-Graph (Fallback: MongoDB)"))
        try:
            info = self.r.info()
            out.append(dict(system="Redis", version=info.get("redis_version"), ok=True, datenbank=self.k("*"),
                            bytes=info.get("used_memory"), rolle="Live-Zustand, Scan-Auflösung, Pub/Sub",
                            objekte={"live (Hash)": dict(eintraege=self.r.hlen(self.k("live"))),
                                     "kennung (Hash)": dict(eintraege=self.r.hlen(self.k("kennung")))}))
        except Exception as e:  # noqa: BLE001
            out.append(dict(system="Redis", ok=False, fehler=str(e)[:200]))
        return out

    def benchmark_abfragen(self, bid, code):
        g = ("Neo4j", self.CY_GRAPH.replace("$app", "'" + self.app + "'")) if self.neo else \
            ("MongoDB", "Breitensuche: db.beziehungen.find({rel:{$in:[…]}, $or:[{von:{$in:front}},{nach:{$in:front}}]}) × Tiefe")
        return [
            ("Bauteilakte laden", "MongoDB", "db.bauteile.findOne({_id: id})", lambda: self.bauteil(bid)),
            ("Lebenslauf (alle Ereignisse eines Bauteils)", "MongoDB", "db.ereignisse.find({bauteil_id: id}).sort({seq: 1})",
             lambda: self.ereignisse(bauteil_id=bid)),
            ("Wiederverwendbare Bauteile (JSON-Abfrage)", "MongoDB", "db.bauteile.find({'daten.rueckbau.verwertung': 'Wiederverwendung'}, {_id:1})",
             lambda: list(self.db.bauteile.find({"daten.rueckbau.verwertung": "Wiederverwendung"}, {"_id": 1}))),
            ("Kreislauf-Herkunft (Graph, 4 Ebenen)", g[0], g[1], lambda: self.graph(bid)),
            ("Scan auflösen (Kennung → Bauteil)", "Redis", f"HGET {self.k('kennung')} <code>", lambda: self.kennung(code)),
            ("Live-Status aller Bauteile", "Redis", f"HGETALL {self.k('live')}", lambda: self.live_alle()),
            ("Hash-Kette prüfen (Manipulationsschutz)", "MongoDB", "db.ereignisse.find().sort({seq:1})  // + SHA-256 je Dokument",
             lambda: self.kette_pruefen()),
        ]
