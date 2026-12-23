"""Plattform: verbindet Event-Store (Begleitkarte), Zwilling und die drei Fachsysteme.

Im Prototyp laufen alle drei Systeme in einem Prozess (Idealfall „eine durchgehende Plattform“).
Für die getrennten Systemarchitekturen kommunizieren Fertigung, Bau und Betrieb ausschließlich
über den Event-Store und den Resolver – siehe README, Abschnitt „Aufteilung in drei Systeme“.
"""
import json
import random
import threading
import time
import traceback
import uuid

from app.bau.service import Bau
from app.betrieb.service import Betrieb
from app.config import settings
from app.core import bus, ids
from app.core.db import DB
from app.core.epcis import Clock, EventStore
from app.fertigung.service import Fertigung
from app.core.wetter import Wetter
from app.gewerke.catalog import BY_KEY as GW_BY_KEY, GEWERKE
from app.gewerke.service import Gewerke
from app.twin.ifc_model import TwinModel

PHASES = [
    ("modell", "0 Modell", "IFC laden oder Demo-Haus erzeugen, Wände in Ziegel zerlegen (Verlegeplan)"),
    ("bedarf", "1 Bedarf", "Stückliste aus dem Zwilling, Produktpässe je Produkt anlegen"),
    ("produktion", "2 Produktion", "Chargen brennen, Werks-QS, palettieren, QR-Etikett drucken"),
    ("versand", "3 Versand", "Lieferungen bilden, digitaler Lieferschein"),
    ("anlieferung", "4 Anlieferung", "Transport, Warenannahme per QR-Scan, Reklamation + Nachlieferung"),
    ("logistik", "5 Baustellenlogistik", "Lagerzonen zuweisen, Bereitstellung am Roboter"),
    ("bau", "6 Bau", "Roboter verlegen, Sensorprüfung, Scan, Freigabe, Übergabe R1 → R2"),
    ("abnahme", "7 Abnahme", "Förmliche Abnahme, Zwilling als IFC an den Betrieb"),
    ("betrieb", "8 Betrieb", "Begehung, Schaden mit Rückverfolgung, Umbau"),
    ("rueckbau", "9 Rückbau", "Optionen bewerten und Rückbau ausführen, Re-Use-Begleitkarte"),
]

STATUS_CODES = ["geplant", "sensorisch_bestaetigt", "abweichend", "extern_verifiziert", "abgenommen",
                "in_pruefung", "beschaedigt", "ausgebaut", "rueckgebaut"]


class Platform:
    def __init__(self):
        self.db = DB(settings.data_dir / "begleitkarte.sqlite")
        self.clock = Clock(self.db)
        self.events = EventStore(self.db, self.clock)
        self.twin = TwinModel(settings.data_dir)
        self.rng = random.Random(self.db.get("seed", 42))
        self.fertigung = Fertigung(self)
        self.bau = Bau(self)
        self.betrieb = Betrieb(self)
        self.wetter = Wetter(self)
        self.gewerke = Gewerke(self)
        # Jedes Ereignis auf der Baustelle bekommt die Außenbedingungen (und die Prüfung gegen die Regeln des Gewerks)
        self.events.conditions = lambda gewerk: self.wetter.bedingungen(gewerk)
        self.planned_products = {k: v for k, v in (self.db.get("products_plan") or {}).items()}
        for v in self.planned_products.values():
            v["dims"] = tuple(v["dims"])
        self.busy = None
        self.progress = {"p": None, "msg": ""}
        self.error = None
        self._stop = False
        self._thread = None
        self.speed = 0.02
        self._robot_threads = {}
        self.reset_hooks = []
        self.after_run_hooks = []      # z. B. PRO-Autopilot der Firmenabrechnung nach jedem Schritt
        self.twin.load_saved()

    # ------------------------------------------------------------ Hilfen für die Services
    def set_robot(self, robot, **kw):
        r = self.db.get("robots") or {}
        r.setdefault(robot, {}).update(kw)
        self.db.set("robots", r)

    def issue(self, kind, title, elements):
        g = str(uuid.uuid4())
        self.db.x("INSERT INTO issues VALUES(?,?,?,?,?,?,?,?)",
                  (g, title, kind, json.dumps(elements), "offen", self.clock.iso(), None, ""))
        return g

    def close_issue(self, g):
        self.db.x("UPDATE issues SET status='geschlossen', closed=? WHERE guid=?", (self.clock.iso(), g))

    def mode(self):
        from app.auth import STORE
        return STORE.setting("mode", "simulation")

    def robot_mode(self, robot):
        from app.auth import STORE
        r = STORE.one("SELECT mode FROM robots WHERE id=?", (robot,))
        return r["mode"] if r else "sim"

    def carriers(self):
        from app.auth import STORE
        return STORE.q("SELECT id, name FROM orgs WHERE type='spedition' ORDER BY id")

    def start_robot_sim(self, sec, robot):
        """Simulierten Roboter im Hintergrund einen zugewiesenen Abschnitt bauen lassen (auch im Echtbetrieb)."""
        def work():
            self.events.set_actor({"name": f"{robot} (simuliert)", "org": "RoboBau Systems", "rolle": "roboter", "quelle": "simulation"})
            try:
                self.bau.simulate_section(sec, robot, None, self.speed, self.stopped)
            except Exception as exc:
                traceback.print_exc()
                self.error = f"{robot}: {exc}"
        t = threading.Thread(target=work, daemon=True)
        t.start()
        self._robot_threads[robot] = t

    def mark(self, phase):
        done = self.db.get("phases_done") or []
        if phase not in done:
            done.append(phase)
        self.db.set("phases_done", done)
        try:
            self.snap_dir.mkdir(exist_ok=True)
            self.db.snapshot(self.snap_dir / f"nach_{phase}.sqlite")      # Zwischenstand für „Schritt zurücksetzen“
        except Exception as exc:  # noqa: BLE001
            print(f"[snapshot] {phase}: {exc}")

    # ------------------------------------------------------------ Zurücksetzen
    # Daten, die beim Zurücksetzen eines Prozessschritts erhalten bleiben (Stammdaten statt Prozessdaten)
    KEEP_TABLES = ("lv_pos", "dokumente", "anforderungen", "erzeugte_dokumente", "bautagebuch", "benachrichtigungen", "benachrichtigung_gelesen", "tp_stoerungen")
    KEEP_KV = ("lv_meta", "vertrag", "tp_soll", "tp_meta", "tp_versionen", "tp_param", "fa_auto", "wetter_standort")

    @property
    def snap_dir(self):
        return settings.data_dir / "snapshots"

    def resettable(self):
        """Welche Schritte sich zurücksetzen lassen: Schritt X ist erledigt und für den Stand davor gibt es eine Sicherung."""
        done = self.db.get("phases_done") or []
        keys = [k for k, _, _ in PHASES]
        out = {}
        for i, k in enumerate(keys[1:], start=1):
            out[k] = k in done
        return out

    def _rebuild_to(self, target):
        """Kein gespeicherter Zwischenstand (z. B. Schritte liefen vor dem Update): Demo-Haus neu erzeugen und die
        Schritte bis `target` in der Simulation wiederholen. Dabei entstehen die Zwischenstände für künftige Rücksetzungen."""
        info = self.db.get("model_info") or {}
        if info.get("source") != "demo":
            raise RuntimeError("Für diesen Stand gibt es noch keinen gespeicherten Zwischenstand. Bitte das IFC einmal neu "
                               "hochladen und die Schritte erneut ausführen – danach funktioniert das Zurücksetzen.")
        keys = [k for k, _, _ in PHASES]
        replay = [k for k in keys[1:keys.index(target) + 1] if k not in ("betrieb", "rueckbau")]
        keep = {k: self.db.get(k) for k in self.KEEP_KV}

        def work(pr):
            old_speed, self.speed = self.speed, 0
            try:
                pr(0.02, "Zurücksetzen: Modell neu aufbauen")
                self.load_model()
                for k, v in keep.items():
                    if v is not None:
                        self.db.set(k, v)
                try:
                    self.db.x("DELETE FROM rechnungen")
                except Exception:  # noqa: BLE001 – nur in PRO vorhanden
                    pass
                steps = self._steps()
                for n, k in enumerate(replay, 1):
                    pr(n / (len(replay) + 1), f"Zurücksetzen: {k} wiederholen")
                    steps[k](pr)
            finally:
                self.speed = old_speed
        self.run("Zurücksetzen", work, {"name": "Zurücksetzen", "org": None, "rolle": "simulation", "quelle": "zuruecksetzen"})
        return "neuaufbau:" + target

    def reset_to(self, phase):
        """Schritt `phase` und alle folgenden zurücksetzen. phase='alles' = zurück auf das frisch geladene Modell."""
        if self.busy or any(t.is_alive() for t in self._robot_threads.values()) or getattr(getattr(self, "prod_live", None), "running", False):
            raise RuntimeError("Gerade läuft ein Vorgang oder ein Roboter baut – bitte zuerst „Stopp“ drücken und warten.")
        keys = [k for k, _, _ in PHASES]
        if phase == "alles":
            phase = "bedarf"
        if phase not in keys[1:]:
            raise ValueError("Unbekannter Schritt")
        i = keys.index(phase)
        prev = next((p for p in reversed(keys[:i]) if (self.snap_dir / f"nach_{p}.sqlite").exists()), None)
        if not prev:
            return self._rebuild_to(keys[i - 1])
        self.db.restore(self.snap_dir / f"nach_{prev}.sqlite", self.KEEP_TABLES, self.KEEP_KV)
        for k in keys[keys.index(prev) + 1:]:
            (self.snap_dir / f"nach_{k}.sqlite").unlink(missing_ok=True)
        self.bau._cache, self.bau._mortar = {}, {}
        self.rng = random.Random(self.db.get("seed", 42) + len(self.db.q("SELECT 1 FROM events")))
        self.error, self._stop = None, False
        if getattr(self, "prod_live", None):          # PRO: Live-Produktion auf den gesicherten Stand dieses Zeitpunkts
            self.prod_live.reset()
            self.prod_live.load()
        return prev

    # ------------------------------------------------------------ Modell
    def load_model(self, upload_path=None, name=None):
        self.db.reset()
        if self.snap_dir.exists():
            for f in self.snap_dir.glob("nach_*.sqlite"):
                f.unlink(missing_ok=True)
        self.bau._cache, self.bau._mortar = {}, {}
        for h in self.reset_hooks:
            h()
        self.db.set("seed", 42)
        self.rng = random.Random(42)
        if upload_path:
            self.twin.load_upload(upload_path, name)
        else:
            self.twin.build_demo()
        elements, products, specs = self.twin.plan_elements()
        if not elements:
            raise RuntimeError("Keine geeigneten Mauerwerkswände gefunden. " + json.dumps(self.twin.info.get("skipped", [])[:5], ensure_ascii=False))
        self.twin.add_parts(elements, products)
        self.twin.compute_context({s.guid for s in specs}, {e["guid"] for e in elements})
        rows = []
        for i, e in enumerate(elements):
            rows.append((i, e["guid"], e["kind"], e["gtin"], e["wall"], e["wall_name"], e["storey"], e["section"],
                         e["course"], e["seq"], json.dumps([round(d, 4) for d in e["dims"]]),
                         json.dumps([round(float(v), 5) for v in e["matrix"].flatten()]), e["cut"], "geplant",
                         None, None, None, None, None, None, None, None, None, None))
        self.db.xmany("INSERT INTO elements VALUES(" + ",".join("?" * 24) + ")", rows)
        self.gewerke.firmen()
        gw_rows, gw_products = self.gewerke.plan(len(rows))
        if gw_rows:
            self.db.xmany("INSERT INTO elements VALUES(" + ",".join("?" * 24) + ")", gw_rows)
        products = {**products, **gw_products}
        self.twin.info["gewerke"] = {g: sum(1 for r in gw_rows if r[4] == f"gw:{g}") for g in GW_BY_KEY}
        self.planned_products = products
        self.db.set("products_plan", products)
        self.db.set("model_info", {**self.twin.info, "elements": len(elements), "bauteile_gewerke": len(gw_rows), "products": len(products)})
        self.db.set("robots", {"R1": {"status": "bereit"}, "R2": {"status": "bereit"}})
        self.clock.set(self.clock.now().replace(year=2027, month=4, day=12, hour=6, minute=0, second=0))
        self.events.capture("ObjectEvent", "other", phase="planung",
                            summary=f"Zwilling angelegt aus {self.twin.info['source']}: {len(elements)} Mauerwerkselemente in "
                                    f"{self.twin.info['walls']} Wänden (Verlegeplan) + {len(gw_rows)} Bauteile weiterer Gewerke",
                            subjects=["building"], read_point="urn:plattform:zwilling",
                            extra={"typ": "verlegeplan", "modell": self.twin.info})
        self.mark("modell")

    # ------------------------------------------------------------ Hintergrund-Ausführung
    def run(self, name, fn, actor=None):
        if self.busy:
            raise RuntimeError(f"Läuft bereits: {self.busy}")
        self.busy, self.error, self._stop = name, None, False
        self.progress = {"p": 0, "msg": name}

        def prog(p, msg):
            self.progress = {"p": p if p is not None else self.progress.get("p"), "msg": msg}

        def work():
            self.events.set_actor(actor)
            try:
                fn(prog)
                for h in self.after_run_hooks:
                    try:
                        h()
                    except Exception:  # noqa: BLE001 – Nebenaufgabe darf den Schritt nicht scheitern lassen
                        traceback.print_exc()
            except Exception as exc:
                traceback.print_exc()
                self.error = str(exc)
            finally:
                self.busy = None
                self.progress = {"p": None, "msg": ""}
        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def stopped(self):
        return self._stop

    # ------------------------------------------------------------ Aktionen
    def _steps(self, params=None):
        params = params or {}
        d = lambda: self.speed
        return {
            "bedarf": lambda pr: (self.fertigung.bedarf(), self.mark("bedarf")),
            "produktion": lambda pr: (self.fertigung.produzieren(pr), self.mark("produktion")),
            "versand": lambda pr: (self.fertigung.versand(), self.mark("versand")),
            "anlieferung": lambda pr: (self.bau.anlieferung(pr), self.mark("anlieferung")),
            "logistik": lambda pr: (self.bau.lagern(), self.mark("logistik")),
            "bau": lambda pr: (self.bau.bauen(pr, d(), self.stopped), None if self._stop else self.mark("bau")),
            "abnahme": lambda pr: (self.bau.abnahme(), self.mark("abnahme")),
            "jahr": lambda pr: (self.betrieb.jahr(), self.mark("betrieb")),
            "schaden": lambda pr: (self.db.set("last_trace", self.betrieb.schaden(params.get("guid"))), self.mark("betrieb")),
            "umbau": lambda pr: (self.betrieb.umbau(params.get("guid")), self.mark("betrieb")),
            "optionen": lambda pr: self.betrieb.optionen(),
            "rueckbau": lambda pr: (self.betrieb.rueckbau(params.get("option", "C"), pr, d() / 2, self.stopped),
                                    self.mark("rueckbau")),
        }

    def _gewerke_alle(self, pr):
        """Alle Gewerke in der Reihenfolge ihrer Abhängigkeiten durchlaufen (soweit die Voraussetzungen erfüllt sind)."""
        offen = [g["key"] for g in GEWERKE]
        for _ in range(len(offen) + 1):
            weiter = False
            for g in list(offen):
                if self._stop:
                    return
                st = self.gewerke.stand(g)
                if not st["n"] or st["stufe"] == "geprueft":
                    offen.remove(g)
                    continue
                if self.gewerke.voraussetzungen(g):
                    continue
                pr(None, f"Gewerk {GW_BY_KEY[g]['kurz']}")
                self.gewerke.komplett(g, pr, self.stopped)
                offen.remove(g)
                weiter = True
            if not offen or not weiter:
                break
        # Gewerke, deren Montage noch blockiert ist: wenigstens schon fertigen und anliefern (Just-in-time-Vorlauf)
        for g in offen:
            if self._stop:
                return
            st = self.gewerke.stand(g)
            try:
                if st["stufe"] in ("geplant", "in_fertigung"):
                    self.gewerke.fertigen(g, pr)
                    st = self.gewerke.stand(g)
                if st["stufe"] == "gefertigt":
                    self.gewerke.liefern(g, pr)
            except RuntimeError:
                pass

    def action(self, name, params=None, actor=None):
        params = params or {}
        if self.mode() == "live" and name in ("anlieferung", "logistik", "bau", "auto"):
            raise RuntimeError("Im Echtbetrieb laufen Anlieferung, Logistik und Bau über die Scanner-App und die Roboter. "
                               "Für die Simulation den Modus auf „Simulation“ stellen.")
        A = self._steps(params)
        if name == "auto":
            def auto(pr):
                for step in ["bedarf", "produktion", "versand", "anlieferung", "logistik", "gw:beton", "bau", "gw:alle", "abnahme"]:
                    if self._stop:
                        return
                    pr(None, f"Automatik: {step}")
                    if step == "gw:beton":
                        self.gewerke.komplett("beton", pr, self.stopped)
                    elif step == "gw:alle":
                        self._gewerke_alle(pr)
                    elif step == "abnahme" and "abnahme" in (self.db.get("phases_done") or []):
                        continue
                    else:
                        A[step](pr)
                    for h in self.after_run_hooks:      # z. B. Abschlagsrechnungen nach jedem Schritt (PRO-Autopilot)
                        try:
                            h()
                        except Exception:  # noqa: BLE001
                            traceback.print_exc()
            return self.run("Automatik Fertigung → Abnahme", auto, actor)
        if name == "gewerk":
            g, schritt = params.get("gewerk"), params.get("schritt", "komplett")
            if g == "alle":
                return self.run("Alle Gewerke", lambda pr: self._gewerke_alle(pr), actor)
            if g not in GW_BY_KEY or schritt not in ("fertigen", "liefern", "montieren", "pruefen", "komplett"):
                raise KeyError(f"{g}/{schritt}")
            fn = {"fertigen": lambda pr: self.gewerke.fertigen(g, pr), "liefern": lambda pr: self.gewerke.liefern(g, pr),
                  "montieren": lambda pr: self.gewerke.montieren(g, pr, self.stopped), "pruefen": lambda pr: self.gewerke.pruefen(g),
                  "komplett": lambda pr: self.gewerke.komplett(g, pr, self.stopped)}[schritt]
            return self.run(f"{GW_BY_KEY[g]['kurz']}: {schritt}", fn, actor)
        if name == "fertigung":
            # Produktion: alles gleichzeitig (ein Auftrag für alle Werke) oder einzeln je Werk / Werkstoff
            sel = params.get("auswahl", "alle")
            done = lambda: self.db.get("phases_done") or []  # noqa: E731

            def ziegel(pr):
                if "bedarf" not in done():
                    A["bedarf"](pr)
                if "produktion" not in done():
                    A["produktion"](pr)

            def alle(pr):
                ziegel(pr)
                for G in GEWERKE:
                    if self._stop:
                        return
                    if self.gewerke.stand(G["key"])["stufe"] in ("geplant", "in_fertigung"):
                        self.gewerke.fertigen(G["key"], pr)

            if sel == "alle":
                return self.run("Produktion: alle Werke gleichzeitig", alle, actor)
            if sel == "ziegel":
                return self.run("Produktion: Ziegelwerk", ziegel, actor)
            if sel.startswith("gw:") and sel[3:] in GW_BY_KEY:
                g = sel[3:]
                return self.run(f"Produktion: {GW_BY_KEY[g]['werk']}", lambda pr: self.gewerke.fertigen(g, pr), actor)
            if sel.startswith("vp:"):
                from app.gewerke.produktion import PRODUKTIONEN
                w = sel[3:]
                if w not in PRODUKTIONEN:
                    raise KeyError(sel)
                return self.run(f"Produktion: {PRODUKTIONEN[w]['werk']}", lambda pr: self.gewerke.vorproduzieren(w, pr), actor)
            raise KeyError(sel)
        if name not in A:
            raise KeyError(name)
        self.run(name, A[name], actor)

    # ------------------------------------------------------------ Zustand
    def state(self):
        db = self.db
        counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM elements GROUP BY status")}
        units = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM units GROUP BY status")}
        return {
            "phases": [{"key": k, "label": l, "desc": ds} for k, l, ds in PHASES],
            "done": db.get("phases_done") or [],
            "busy": self.busy, "progress": self.progress, "error": self.error,
            "clock": self.clock.iso(), "speed": self.speed,
            "model": db.get("model_info"), "elements": counts, "units": units,
            "lots": db.one("SELECT COUNT(*) n, SUM(qs_status='gesperrt') gesperrt FROM lots"),
            "events": self.events.count(),
            "issues": db.one("SELECT COUNT(*) n, SUM(status='offen') offen FROM issues"),
            "robots": db.get("robots") or {},
            "sections": self.bau.sections() if counts else [],
            "mode": self.mode(),
            "resettable": self.resettable(),
            "base_url": settings.base_url,
            "mqtt": bool(settings.mqtt_url),
        }
