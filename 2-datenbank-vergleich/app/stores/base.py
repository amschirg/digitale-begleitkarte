"""Gemeinsame Schnittstelle der Datenhaltung.

Datenarten (wo sie in den beiden Varianten landen):
  Bauteilakten (Dokumente)        PostgreSQL: bauteile.daten JSONB      Polyglot: MongoDB bauteile
  Ereignisse (append-only, Hash)  PostgreSQL: ereignisse                Polyglot: MongoDB ereignisse
  Kreislauf-Beziehungen (Graph)   PostgreSQL: beziehungen + rek. CTE    Polyglot: Neo4j
  Kennungen → Bauteil (Scan)      PostgreSQL: kennungen                 Polyglot: Redis Hash (+ MongoDB Sicherung)
  Live-Zustand / Benachrichtigung PostgreSQL: LISTEN/NOTIFY             Polyglot: Redis Hash + Pub/Sub
"""
import hashlib
import json
import time

LEBENSZYKLUS_RELS = ("ERSETZT_DURCH", "WIEDERVERWENDET_ALS", "RECYCELT_ZU")
KONTEXT_RELS = ("HERGESTELLT_IN", "GELIEFERT_MIT", "VERBAUT_IN")
KNOTEN_TYP = {"ERSETZT_DURCH": "Bauteil", "WIEDERVERWENDET_ALS": "Bauteil", "RECYCELT_ZU": "Material",
              "HERGESTELLT_IN": "Werk", "GELIEFERT_MIT": "Lieferung", "VERBAUT_IN": "Projekt"}


def ereignis_hash(prev, e):
    core = {k: e.get(k) for k in ("schritt", "bauteil_id", "zeit", "typ", "daten")}
    return hashlib.sha256((prev + json.dumps(core, sort_keys=True, ensure_ascii=False, default=str)).encode()).hexdigest()


def live_status(b):
    """Kleiner Live-Datensatz je Bauteil (für 3D-Färbung)."""
    info = b.get("info") or {}
    reihe = [k for k in ("wiederverwendung", "rueckbau", "betrieb", "einbau", "logistik", "produktion") if k in info]
    letzte = info[reihe[0]] if reihe else {}   # JSONB sortiert Schlüssel um → feste Reihenfolge
    return dict(id=b["id"], guid=b.get("guid"), aktiv=b.get("aktiv", True), lz=b.get("lebenszyklus", 1), name=b.get("name"), kategorie=b.get("kategorie"), phase=b.get("phase", "geplant"),
                status=b.get("status", ""), zustand=b.get("zustand", 100),
                gelesen=letzte.get("gelesen"), info=letzte.get("vollstaendig"), verwertung=(b.get("daten") or {}).get("rueckbau", {}).get("verwertung"))


class Store:
    name = "?"
    systeme: list = []

    # ---- muss implementiert werden
    def reset(self): ...
    def kv_get(self, k, default=None): ...
    def kv_set(self, k, v): ...
    def bauteile_setzen(self, liste): ...          # ersetzt alle
    def bauteile_upsert(self, liste): ...
    def bauteil(self, bid): ...
    def bauteile(self, nur_aktiv=False): ...
    def _ereignisse_schreiben(self, liste): ...     # liste mit hash/prev_hash
    def letzter_hash(self): ...
    def ereignisse(self, bauteil_id=None, schritt=None, limit=None): ...
    def ereignis_anzahl(self): ...
    def ereignisse_loeschen_ab(self, schritt_idx): ...
    def knoten_setzen(self, liste): ...            # {id, typ, name, schritt_idx}
    def kanten_setzen(self, liste): ...            # {von, rel, nach, schritt_idx}
    def graph_loeschen_ab(self, schritt_idx): ...
    def graph(self, bid, tiefe=4): ...
    def kennungen_setzen(self, liste): ...         # {code, bauteil_id, version, gueltig, schritt_idx}
    def kennung(self, code): ...
    def kennungen_von(self, bid): ...
    def kennungen_loeschen_ab(self, schritt_idx): ...
    def live_setzen(self, status_liste): ...
    def live_alle(self): ...
    def publish(self, msg): ...
    def listen(self, callback): ...                # startet Hintergrund-Thread
    def statistik(self): ...
    def benchmark_abfragen(self, bid, code): ...   # [(titel, system, abfragetext, callable)]

    # ---- gemeinsam
    def ereignisse_anhaengen(self, liste):
        prev = self.letzter_hash() or "0" * 64
        for e in liste:
            e["prev_hash"] = prev
            e["hash"] = prev = ereignis_hash(prev, e)
        self._ereignisse_schreiben(liste)
        return liste

    def kette_pruefen(self):
        prev, n = "0" * 64, 0
        for e in self.ereignisse():
            if e.get("prev_hash") != prev or ereignis_hash(prev, e) != e.get("hash"):
                return dict(ok=False, geprueft=n, fehler_bei=e.get("seq"))
            prev = e["hash"]; n += 1
        return dict(ok=True, geprueft=n)

    def benchmark(self, bid, code, runs=15):
        out = []
        for titel, system, text, fn in self.benchmark_abfragen(bid, code):
            fn()   # aufwärmen
            t = time.perf_counter()
            for _ in range(runs):
                res = fn()
            ms = (time.perf_counter() - t) * 1000 / runs
            n = len(res) if isinstance(res, (list, dict)) else (1 if res else 0)
            out.append(dict(titel=titel, system=system, abfrage=text, ms=round(ms, 3), treffer=n))
        return out
