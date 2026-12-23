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
        self.stop = False      # Abbruch (Neustart, neues Modell)
        self.halt = False      # Anhalten – genau an dieser Stelle fortsetzbar
        self.weiter = threading.Event()
        self.status = dict(laeuft=False, schritt=None, bloecke=0, text="", simzeit=None, fehler=None, wartet=False, naechster=None,
                           angehalten=False, letzte_pause=None)

    @staticmethod
    def snap_get(idx):
        f = config.DATA_DIR / f"stand_{idx}.json"
        return json.loads(f.read_text()) if f.exists() else None

    @staticmethod
    def snap_set(idx, bauteile):
        (config.DATA_DIR / f"stand_{idx}.json").write_text(json.dumps(bauteile, ensure_ascii=False, default=str))

    def param(self):
        return dict(sim.PARAM_DEFAULT, **(self.store.kv_get("param", {}) or {}))

    def pause_s(self):
        """Wartezeit je Simulationsblock in Sekunden (0 = sofort)."""
        p = self.param()
        if p.get("tempo_s") is not None:
            return max(0.0, min(3.0, float(p["tempo_s"])))
        return sim.TEMPO.get(p.get("tempo"), 0.25)

    def stand(self):
        return self.store.kv_get("stand", -1)

    def starten(self, schritte):
        if self.status["laeuft"]:
            raise RuntimeError("Es läuft bereits eine Simulation.")
        if self.status["laeuft"] and self.status.get("angehalten"):
            raise RuntimeError("Die Simulation ist angehalten – »Weiter« läuft genau dort weiter, »Neustart« beginnt von vorn.")
        if self.stand() < 0:
            raise RuntimeError("Zuerst ein Modell laden (Demo-Haus oder IFC-Upload).")
        erster = sim.IDX[schritte[0]]
        if self.stand() < erster - 1:
            fehlt = sim.SCHRITTE[self.stand()][1] if self.stand() < len(sim.SCHRITTE) else "?"
            raise RuntimeError(f"Vorher fehlt noch: {fehlt}. Tipp: »Gesamt simulieren« oder die Schritte der Reihe nach.")
        self.stop = False
        self.halt = False
        self.weiter.clear()
        self.status.update(laeuft=True, fehler=None, bloecke=0, schritt=schritte[0], wartet=False, naechster=None, angehalten=False, letzte_pause=None)
        threading.Thread(target=self._lauf, args=(schritte,), daemon=True).start()

    def anhalten(self):
        if self.status["laeuft"]:
            self.halt = True

    def fortsetzen(self):
        self.halt = False

    def abbrechen(self, timeout=15):
        """Laufende oder angehaltene Simulation beenden (für Neustart / neues Modell)."""
        if not self.status["laeuft"]:
            return
        self.stop = True
        self.halt = False
        self.weiter.set()
        for _ in range(int(timeout / 0.1)):
            if not self.status["laeuft"]:
                break
            time.sleep(0.1)

    def _halt_pruefen(self):
        """Angehalten? Dann hier warten, bis »Fortsetzen« (halt=False) oder Abbruch (stop) kommt – der Stand bleibt exakt erhalten."""
        if not self.halt or self.stop:
            return
        self.status.update(angehalten=True)
        self.store.publish(dict(typ="angehalten", simzeit=self.status.get("simzeit"), schritt=self.status.get("schritt")))
        while self.halt and not self.stop:
            time.sleep(0.2)
        self.status.update(angehalten=False)
        if not self.stop:
            self.store.publish(dict(typ="fortgesetzt", wartet=self.status.get("wartet"), letzte_pause=self.status.get("letzte_pause")))

    BAUPHASE = ("produktion", "logistik", "einbau")

    def _lauf(self, schritte):
        """Läuft entlang des Terminplans: Produktion, Anlieferung und Einbau werden zeitlich verschränkt abgespielt
        (wie in der Realität – das erste Gewerk baut schon ein, während Werke noch produzieren)."""
        try:
            gruppen, akt = [], []
            for s in schritte:
                if s in self.BAUPHASE and akt and akt[-1] in self.BAUPHASE:
                    akt.append(s)
                else:
                    if akt:
                        gruppen.append(akt)
                    akt = [s]
            if akt:
                gruppen.append(akt)
            for gi, g in enumerate(gruppen):
                if self.stop:
                    break
                if g[0] == "rueckbau" and gi > 0:
                    # vor dem Rückbau immer anhalten (in beiden Abläufen) – Bauteilarten für den Rückbau festlegen
                    vorher = gruppen[gi - 1][-1]
                    self._warten(dict(zeit=self.status.get("simzeit"), meilensteine=[], schritte_fertig=[vorher], schritt=vorher,
                                      naechster="rueckbau", titel_naechster=sim.TITEL["rueckbau"], vor_rueckbau=True))
                    if self.stop:
                        break
                self._gruppe(g, letzte_gruppe=(g is gruppen[-1]),
                             naechste=gruppen[gi + 1][0] if gi + 1 < len(gruppen) else None)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.status["fehler"] = str(e)
            self.store.publish(dict(typ="fehler", text=str(e)))
        finally:
            self.status.update(laeuft=False, wartet=False, naechster=None, angehalten=False, letzte_pause=None)
            self.halt = False
            self.store.publish(dict(typ="ende", stand=self.stand()))

    @staticmethod
    def _gruppe_key(s, bl):
        """Zu welcher Terminplan-Zeile gehört der Block? (für Meilensteine: beginnt / fertig)"""
        if s == "einbau" and any(e["typ"].startswith("Übergabe") for e in bl["ereignisse"]):
            return None
        if not bl["bauteile"] or not bl["ereignisse"]:
            return None
        b = bl["bauteile"][0]
        d = b.get("daten") or {}
        if s == "produktion":
            return ("Werk", d.get("produktion", {}).get("werk"))
        if s == "logistik":
            return ("Anlieferung", d.get("produktion", {}).get("werk"))
        if s == "einbau":
            return ("Gewerk", (b.get("plan") or {}).get("gewerk"))
        if s == "rueckbau":
            return ("Rückbau", b.get("kategorie"))
        return None

    @staticmethod
    def _ms_text(key, art):
        typ, name = key
        if typ == "Werk":
            return f"{name}: Produktion {'beginnt' if art == 'start' else 'abgeschlossen'}"
        if typ == "Anlieferung":
            return f"Anlieferung {name} {'beginnt' if art == 'start' else 'abgeschlossen'}"
        if typ == "Gewerk":
            return f"{name} {'steigt ein' if art == 'start' else 'steigt aus (fertig)'}"
        return f"Rückbau {name} {'beginnt' if art == 'start' else 'abgeschlossen'}"

    def _warten(self, nachricht):
        self.weiter.clear()
        self.status.update(wartet=True, naechster=nachricht.get("naechster"), text="Pause – " + "; ".join(nachricht.get("meilensteine") or [nachricht.get("titel", "")]))
        self.status["letzte_pause"] = nachricht
        self.store.publish(dict(typ="pause", **nachricht))
        while not self.weiter.wait(0.5):
            if self.stop:
                break
            self._halt_pruefen()
        self.status.update(wartet=False, naechster=None, letzte_pause=None)

    def _gruppe(self, schritte, letzte_gruppe=True, naechste=None):
        idx0 = sim.IDX[schritte[0]]
        p = self.param()
        basis = self.snap_get(idx0 - 1)
        # alles ab dem ersten Schritt zurücksetzen
        self.store.ereignisse_loeschen_ab(idx0)
        self.store.graph_loeschen_ab(idx0)
        self.store.kennungen_loeschen_ab(idx0)
        self.store.bauteile_setzen(basis)
        for k in range(idx0, len(sim.SCHRITTE) + 1):
            self.store.kv_set(f"kpi:{sim.SCHRITTE[k - 1][0]}", None)
        self.store.kv_set("stand", idx0 - 1)
        titel = " + ".join(sim.TITEL[s] for s in schritte) if len(schritte) > 1 else sim.TITEL[schritte[0]]
        if len(schritte) > 1:
            titel = "Bauphase nach Terminplan (Produktion, Anlieferung, Einbau)"
        self.status.update(schritt=schritte[0], text=f"{titel} startet …")
        self.store.publish(dict(typ="schritt", schritt=schritte[0], titel=titel, stand=idx0 - 1, bauteile=[live_status(b) for b in basis]))
        # 1) alle Blöcke im Speicher erzeugen (schnell), Zustände je Block festhalten
        ctx = sim.Ctx(self.variante, p, copy.deepcopy(basis))
        bloecke, ende_stand, n_ev = [], {}, {}
        for s in schritte:
            n_ev[s] = 0
            for bl in sim.FUNKTIONEN[s](ctx):
                bl = dict(bl, bauteile=copy.deepcopy(bl["bauteile"]), schritt=s)
                bl["gruppe"] = self._gruppe_key(s, bl)
                n_ev[s] += len(bl["ereignisse"])
                bloecke.append(bl)
            ende_stand[s] = copy.deepcopy(list(ctx.bt.values()))
        # 2) entlang der Zeit sortieren (Terminplan) – stabil, damit die Reihenfolge innerhalb eines Zeitpunkts bleibt
        if len(schritte) > 1:
            bloecke.sort(key=lambda b: b["zeit"])
        erste, letzte, schritt_ende = {}, {}, {}
        for i, bl in enumerate(bloecke):
            if bl["gruppe"] and bl["gruppe"][1]:
                erste.setdefault(bl["gruppe"], i)
                letzte[bl["gruppe"]] = i
            schritt_ende[bl["schritt"]] = i
        start_bei = {}
        for k, i in erste.items():
            start_bei.setdefault(i, []).append(k)
        ende_bei = {}
        for k, i in letzte.items():
            ende_bei.setdefault(i, []).append(k)
        fertig_bei = {}
        for s, i in schritt_ende.items():
            fertig_bei.setdefault(i, []).append(s)
        # 3) abspielen – mit Tempo, Live-Stand, Meilensteinen
        puffer = dict(bauteile={}, ereignisse=[], kennungen=[], knoten=[], kanten=[])
        t_flush = time.time()
        for i, bl in enumerate(bloecke):
            self._halt_pruefen()
            if self.stop:
                break
            for b in bl["bauteile"]:
                puffer["bauteile"][b["id"]] = b
            for k in ("ereignisse", "kennungen", "knoten", "kanten"):
                puffer[k] += bl[k]
            self.status["bloecke"] += 1
            self.status["schritt"] = bl["schritt"]
            ms = [self._ms_text(k, "start") for k in start_bei.get(i, [])] + [self._ms_text(k, "ende") for k in ende_bei.get(i, [])]
            fertig = fertig_bei.get(i, [])
            pause = self.pause_s()
            if pause > 0 or ms or fertig or len(puffer["bauteile"]) >= 150 or time.time() - t_flush > 1.0 or i == len(bloecke) - 1:
                self._flush(bl["schritt"], puffer, bl, meilensteine=ms)
                t_flush = time.time()
            for s in fertig:   # Schritt komplett → Stand, Kennzahlen, Bericht
                idx = sim.IDX[s]
                self.snap_set(idx, ende_stand[s])
                k = sim.kpi(s, ende_stand[s], n_ev[s])
                self.store.kv_set(f"kpi:{s}", k)
                self.store.kv_set("stand", idx)
                self.store.publish(dict(typ="fertig", schritt=s, titel=sim.TITEL[s], kpi=k, stand=idx))
            ist_ende = (i == len(bloecke) - 1)
            vor_rb = ist_ende and naechste == "rueckbau"     # dort hält _lauf ohnehin an
            if (ms or fertig) and self.param().get("ablauf", "meilensteine") == "meilensteine" and not (ist_ende and letzte_gruppe) and not vor_rb:
                nxt_s = None
                if ist_ende:
                    nxt_s = sim.SCHRITTE[sim.IDX[schritte[-1]]][0] if sim.IDX[schritte[-1]] < len(sim.SCHRITTE) else None
                self._warten(dict(zeit=bl["zeit"], meilensteine=ms, schritte_fertig=fertig, naechster=nxt_s,
                                  titel_naechster=sim.TITEL.get(nxt_s) if nxt_s else None,
                                  schritt=fertig[-1] if fertig else bl["schritt"]))
            elif pause:
                time.sleep(pause)
        if self.stop:
            self.store.publish(dict(typ="abbruch", schritt=schritte[0]))

    def _flush(self, s, puffer, bl, meilensteine=None):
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
        self.store.publish(dict(typ="fortschritt", schritt=s, simzeit=bl["zeit"], text=bl["text"], meilensteine=meilensteine or [],
                                bauteile=[live_status(b) for b in bts],
                                ereignisse=[dict(zeit=e["zeit"], typ=e["typ"], bauteil_id=e["bauteil_id"], text=e["daten"]["text"][:140])
                                            for e in evs[-6:]]))
        for k in puffer:
            puffer[k] = {} if k == "bauteile" else []
        return n
