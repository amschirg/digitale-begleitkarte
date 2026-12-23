"""Führt Simulationsschritte gegen die Datenbank aus und verteilt den Live-Stand (über die DB: NOTIFY bzw. Redis Pub/Sub)."""
import asyncio
import copy
import json
import threading
import time
import traceback

from app import config, sim
from app.stores.base import live_status


class Live:
    """Verteilt Nachrichten aus dem DB-Listener an alle offenen Browser (Server-Sent Events)."""

    def __init__(self):
        self.subs = set()
        self.lock = threading.Lock()

    def add(self):
        q = asyncio.Queue(maxsize=500)
        item = (asyncio.get_running_loop(), q)
        with self.lock:
            self.subs.add(item)
        return item

    def remove(self, item):
        with self.lock:
            self.subs.discard(item)

    def __call__(self, msg):
        with self.lock:
            subs = list(self.subs)
        for loop, q in subs:
            def put(q=q, msg=msg):
                if not q.full():
                    q.put_nowait(msg)
            try:
                loop.call_soon_threadsafe(put)
            except RuntimeError:
                pass


class Runner:
    def __init__(self, store, variante):
        self.store = store
        self.variante = variante
        self.lock = threading.Lock()
        self.stop = False
        self.status = dict(laeuft=False, schritt=None, bloecke=0, text="", simzeit=None, fehler=None)

    @staticmethod
    def snap_get(idx):
        f = config.DATA_DIR / f"stand_{idx}.json"
        return json.loads(f.read_text()) if f.exists() else None

    @staticmethod
    def snap_set(idx, bauteile):
        (config.DATA_DIR / f"stand_{idx}.json").write_text(json.dumps(bauteile, ensure_ascii=False, default=str))

    def param(self):
        return dict(sim.PARAM_DEFAULT, **(self.store.kv_get("param", {}) or {}))

    def stand(self):
        return self.store.kv_get("stand", -1)

    def starten(self, schritte):
        if self.status["laeuft"]:
            raise RuntimeError("Es läuft bereits eine Simulation.")
        if self.stand() < 0:
            raise RuntimeError("Zuerst ein Modell laden (Demo-Haus oder IFC-Upload).")
        erster = sim.IDX[schritte[0]]
        if self.stand() < erster - 1:
            fehlt = sim.SCHRITTE[self.stand()][1] if self.stand() < len(sim.SCHRITTE) else "?"
            raise RuntimeError(f"Vorher fehlt noch: {fehlt}. Tipp: »Gesamt simulieren« oder die Schritte der Reihe nach.")
        self.stop = False
        self.status.update(laeuft=True, fehler=None, bloecke=0, schritt=schritte[0])
        threading.Thread(target=self._lauf, args=(schritte,), daemon=True).start()

    def _lauf(self, schritte):
        try:
            for s in schritte:
                if self.stop:
                    break
                self._schritt(s)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.status["fehler"] = str(e)
            self.store.publish(dict(typ="fehler", text=str(e)))
        finally:
            self.status["laeuft"] = False
            self.store.publish(dict(typ="ende", stand=self.stand()))

    def _schritt(self, s):
        idx = sim.IDX[s]
        p = self.param()
        pause = sim.TEMPO.get(p.get("tempo"), 0.25)
        basis = self.snap_get(idx - 1)
        # alles ab diesem Schritt zurücksetzen
        self.store.ereignisse_loeschen_ab(idx)
        self.store.graph_loeschen_ab(idx)
        self.store.kennungen_loeschen_ab(idx)
        self.store.bauteile_setzen(basis)
        for k in range(idx, len(sim.SCHRITTE) + 1):
            self.store.kv_set(f"kpi:{sim.SCHRITTE[k - 1][0]}", None)
        self.store.kv_set("stand", idx - 1)
        self.status.update(schritt=s, text=f"{sim.TITEL[s]} startet …")
        self.store.publish(dict(typ="schritt", schritt=s, titel=sim.TITEL[s], stand=idx - 1,
                                bauteile=[live_status(b) for b in basis]))
        ctx = sim.Ctx(self.variante, p, copy.deepcopy(basis))
        puffer = dict(bauteile={}, ereignisse=[], kennungen=[], knoten=[], kanten=[])
        n_ev, letzte = 0, None
        t_flush = time.time()
        for bl in sim.FUNKTIONEN[s](ctx):
            if self.stop:
                break
            for b in bl["bauteile"]:
                puffer["bauteile"][b["id"]] = b
            for k in ("ereignisse", "kennungen", "knoten", "kanten"):
                puffer[k] += bl[k]
            letzte = bl
            self.status["bloecke"] += 1
            if pause > 0 or len(puffer["bauteile"]) >= 150 or time.time() - t_flush > 1.0:
                n_ev += self._flush(s, puffer, bl)
                t_flush = time.time()
                if pause:
                    time.sleep(pause)
        if letzte:
            n_ev += self._flush(s, puffer, letzte)
        if self.stop:
            self.store.publish(dict(typ="abbruch", schritt=s))
            return
        alle = list(ctx.bt.values())
        self.snap_set(idx, alle)
        k = sim.kpi(s, alle, n_ev)
        self.store.kv_set(f"kpi:{s}", k)
        self.store.kv_set("stand", idx)
        self.store.publish(dict(typ="fertig", schritt=s, titel=sim.TITEL[s], kpi=k, stand=idx))

    def _flush(self, s, puffer, bl):
        bts = list(puffer["bauteile"].values())
        if not (bts or puffer["ereignisse"] or puffer["knoten"]):
            return 0
        self.store.knoten_setzen(puffer["knoten"])
        self.store.bauteile_upsert(bts)
        self.store.kanten_setzen(puffer["kanten"])
        evs = self.store.ereignisse_anhaengen(puffer["ereignisse"])
        self.store.kennungen_setzen(puffer["kennungen"])
        n = len(evs)
        self.status.update(text=bl["text"], simzeit=bl["zeit"])
        self.store.publish(dict(typ="fortschritt", schritt=s, simzeit=bl["zeit"], text=bl["text"],
                                bauteile=[live_status(b) for b in bts],
                                ereignisse=[dict(zeit=e["zeit"], typ=e["typ"], bauteil_id=e["bauteil_id"], text=e["daten"]["text"][:140])
                                            for e in evs[-6:]]))
        for k in puffer:
            puffer[k] = {} if k == "bauteile" else []
        return n
