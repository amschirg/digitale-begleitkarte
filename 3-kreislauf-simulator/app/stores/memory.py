"""Simulations-Speicher im Arbeitsspeicher – keine externe Datenbank nötig (reine Simulations-App).

Bildet dieselbe Schnittstelle ab wie eine echte Datenhaltung: Bauteilakten (Dokumente), Ereignis-Log mit Hash-Kette,
Kreislauf-Graph, Kennungs-Auflösung und Live-Verteilung (Publish/Subscribe).
"""
import copy
import json
import threading

from app.stores.base import Store, LEBENSZYKLUS_RELS, KONTEXT_RELS, live_status


class MemoryStore(Store):
    name = "memory"
    systeme = ["Simulation (Arbeitsspeicher)"]

    def __init__(self):
        self.lock = threading.RLock()
        self.callbacks = []
        self.reset()

    def reset(self):
        with self.lock:
            self.kv, self.bt, self.ev, self.kn, self.ka, self.ke = {}, {}, [], {}, {}, {}

    def kv_get(self, k, default=None):
        v = self.kv.get(k, default)
        return copy.deepcopy(v)

    def kv_set(self, k, v):
        self.kv[k] = copy.deepcopy(v)

    def bauteile_setzen(self, liste):
        with self.lock:
            self.bt = {}
        self.bauteile_upsert(liste)

    def bauteile_upsert(self, liste):
        with self.lock:
            for b in liste:
                self.bt[b["id"]] = copy.deepcopy(b)

    def bauteil(self, bid):
        b = self.bt.get(bid)
        return copy.deepcopy(b) if b else None

    def bauteile(self, nur_aktiv=False):
        with self.lock:
            return [copy.deepcopy(b) for k, b in sorted(self.bt.items()) if not nur_aktiv or b.get("aktiv", True)]

    def _ereignisse_schreiben(self, liste):
        with self.lock:
            for e in liste:
                e["seq"] = len(self.ev) + 1
                self.ev.append(copy.deepcopy(e))

    def letzter_hash(self):
        return self.ev[-1]["hash"] if self.ev else None

    def ereignisse(self, bauteil_id=None, schritt=None, limit=None):
        with self.lock:
            r = [e for e in self.ev if (not bauteil_id or e["bauteil_id"] == bauteil_id) and (not schritt or e["schritt"] == schritt)]
        if limit:
            r = r[-int(limit):]
        return copy.deepcopy(r)

    def ereignis_anzahl(self):
        out = {}
        for e in self.ev:
            out[e["bauteil_id"]] = out.get(e["bauteil_id"], 0) + 1
        return out

    def ereignisse_loeschen_ab(self, s):
        with self.lock:
            self.ev = [e for e in self.ev if e["schritt_idx"] < s]
            for i, e in enumerate(self.ev):
                e["seq"] = i + 1

    def knoten_setzen(self, liste):
        with self.lock:
            for k in liste:
                self.kn.setdefault(k["id"], dict(k))

    def kanten_setzen(self, liste):
        with self.lock:
            for k in liste:
                self.ka[(k["von"], k["rel"], k["nach"])] = k.get("schritt_idx", 0)

    def graph_loeschen_ab(self, s):
        with self.lock:
            self.ka = {k: v for k, v in self.ka.items() if v < s}
            self.kn = {k: v for k, v in self.kn.items() if v.get("schritt_idx", 0) < s}

    def graph(self, bid, tiefe=4):
        kanten, seen, front = [], {bid}, {bid}
        for _ in range(tiefe):
            neu = set()
            for (v, r, n) in self.ka:
                if r in LEBENSZYKLUS_RELS and (v in front or n in front):
                    k = dict(von=v, rel=r, nach=n)
                    if k not in kanten:
                        kanten.append(k)
                    neu |= {v, n}
            front = neu - seen
            seen |= neu
            if not front:
                break
        for (v, r, n) in self.ka:
            if r in KONTEXT_RELS and v in seen:
                kanten.append(dict(von=v, rel=r, nach=n))
                seen.add(n)
        knoten = []
        for i in seen:
            if i in self.bt:
                knoten.append(dict(id=i, typ="Bauteil", name=self.bt[i].get("name")))
            elif i in self.kn:
                knoten.append(dict(id=i, typ=self.kn[i]["typ"], name=self.kn[i].get("name")))
        return dict(knoten=knoten, kanten=kanten)

    def kennungen_setzen(self, liste):
        with self.lock:
            for k in liste:   # zusammenführen: Ungültig-Markierung behält Inhalt/Adresse der alten Version
                self.ke[k["code"]] = dict(self.ke.get(k["code"]) or {}, **k)

    def kennung(self, code):
        k = self.ke.get(code)
        return dict(k) if k else None

    def kennungen_von(self, bid):
        return sorted((dict(k) for k in self.ke.values() if k["bauteil_id"] == bid), key=lambda k: k.get("version", 1))

    def kennungen_loeschen_ab(self, s):
        with self.lock:
            self.ke = {c: k for c, k in self.ke.items() if k.get("schritt_idx", 0) < s}

    def live_setzen(self, status_liste):
        pass

    def live_alle(self):
        return [live_status(b) for b in self.bauteile()]

    def publish(self, msg):
        msg = json.loads(json.dumps(msg, default=str))
        for cb in list(self.callbacks):
            try:
                cb(msg)
            except Exception:  # noqa: BLE001
                pass

    def listen(self, callback):
        self.callbacks.append(callback)

    def statistik(self):
        return [dict(system="Simulation (Arbeitsspeicher)", version="–", ok=True, datenbank="keine externe Datenbank",
                     rolle="Bauteilakten, Ereignisse (Hash-Kette), Graph, Kennungen – nur während der Laufzeit",
                     objekte={"Bauteilakten": dict(eintraege=len(self.bt)), "Ereignisse": dict(eintraege=len(self.ev)),
                              "Graph-Knoten": dict(eintraege=len(self.kn) + len(self.bt)), "Graph-Kanten": dict(eintraege=len(self.ka)),
                              "Kennungen": dict(eintraege=len(self.ke))})]

    def benchmark_abfragen(self, bid, code):
        return []
