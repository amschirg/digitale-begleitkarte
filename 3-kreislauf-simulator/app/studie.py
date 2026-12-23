"""Studien-Modus: viele Läufe (Seeds × Varianten × Szenarien) im Speicher → Mittelwert, Streuung, Sensitivität, CSV.

Jeder Lauf ist eine komplette Lebenszyklus-Simulation (Produktion bis Wiederverwendung) ohne Datenbank und ohne Live-Anzeige.
"""
import copy
import csv
import io
import math
import statistics
import threading
import time

from app import sim

VARIANTEN = {"fest": "QR-Code dauerhaft", "punktcode": "tiptoi digital (online)", "punktoffline": "tiptoi mit Infos vor Ort (offline)"}

# Szenario: Schlüssel → (Titel, Gruppe, Parameter-Änderung gegenüber der Basis)
SZENARIEN = {
    "basis": ("Basis (30 Jahre, DB beim Rückbau vorhanden)", "Basis", {}),
    "ohne_db": ("Datenbank beim Rückbau nicht mehr vorhanden", "Szenario", {"db_beim_rueckbau": False}),
    "betrieb50": ("50 Jahre Betrieb", "Szenario", {"betrieb_jahre": 50}),
    "netz80": ("Netz/DB-Zugriff auf der Baustelle 80 %", "Szenario", {"netz_baustelle": 0.80}),
    "lesen-20": ("Lesewahrscheinlichkeit −20 %", "Sensitivität", {"lese_faktor": 0.8}),
    "lesen+20": ("Lesewahrscheinlichkeit +20 % (max. 99,9 %)", "Sensitivität", {"lese_faktor": 1.2}),
    "alterung_schnell": ("Alterung doppelt so schnell", "Sensitivität", {"alterung_faktor": 0.5}),
    "alterung_langsam": ("Alterung halb so schnell", "Sensitivität", {"alterung_faktor": 2.0}),
    "schwelle50": ("Nachweis-Schwelle Wiederverwendung 50 %", "Sensitivität", {"nachweis_min": 50}),
    "schwelle70": ("Nachweis-Schwelle Wiederverwendung 70 %", "Sensitivität", {"nachweis_min": 70}),
    "ohne_db_schwelle35": ("DB weg + Nachweis-Schwelle 35 % (Daten vor Ort genügen)", "Szenario", {"db_beim_rueckbau": False, "nachweis_min": 35}),
}

# Kennzahlen: Schlüssel → (Titel, Einheit, höher ist besser?)
KENNZAHLEN = {
    "ident_produktion": ("Kennung gelesen – Produktion", "%", True),
    "ident_logistik": ("Kennung gelesen – Logistik", "%", True),
    "ident_einbau": ("Kennung gelesen – Einbau", "%", True),
    "ident_betrieb": ("Kennung gelesen – Betrieb", "%", True),
    "ident_rueckbau": ("Kennung gelesen – Rückbau", "%", True),
    "voll_einbau": ("Daten angekommen – Einbau", "%", True),
    "voll_betrieb": ("Daten angekommen – Betrieb", "%", True),
    "voll_rueckbau": ("Daten angekommen – Rückbau", "%", True),
    "voll_wiederverwendung": ("Daten angekommen – Wiederverwendung", "%", True),
    "gebaeudepass": ("Gebäudepass bei Übergabe", "%", True),
    "gleichteile_bestaetigt": ("Gleichteile: Lage per Kennung bestätigt", "%", True),
    "gleichteile_vertauscht": ("Gleichteile vertauscht", "Stk", False),
    "prozess_abweichungen": ("Prozessabweichungen in der Produktion", "Stk", False),
    "austausch": ("Austausch im Betrieb", "Stk", False),
    "wiederverwendung": ("Wiederverwendung (Masse)", "%", True),
    "zweites_leben": ("Bauteile im 2. Leben", "Stk", True),
    "co2_eingespart": ("CO₂ eingespart durch Wiederverwendung", "t", True),
    "aufwand_h": ("Aufwand Identifikation gesamt", "h", False),
    "kennungen": ("Erzeugte Kennungen / Etiketten", "Stk", False),
    "raster_zonen": ("tiptoi vor Ort: gedruckte Zonen je Bauteil", "Stk", True),
    "raster_bytes": ("tiptoi vor Ort: belegte Rasterkapazität je Bauteil", "B", False),
}
HAUPT = ["ident_rueckbau", "voll_rueckbau", "gebaeudepass", "wiederverwendung", "aufwand_h", "kennungen"]


def ein_lauf(basis, variante, param):
    ctx = sim.Ctx(variante, param, copy.deepcopy(basis))
    kpis, etiketten = {}, 0
    for s, _ in sim.SCHRITTE:
        ne = 0
        for bl in sim.FUNKTIONEN[s](ctx):
            ne += len(bl["ereignisse"])
            etiketten += sum(1 for k in bl["kennungen"] if k.get("gueltig"))
        kpis[s] = sim.kpi(s, list(ctx.bt.values()), ne)
    alle = list(ctx.bt.values())
    e = kpis["einbau"]
    gt = e.get("gleichteile") or 0
    r = {f"ident_{s}": kpis[s].get("identifiziert_pct") for s in ("produktion", "logistik", "einbau", "betrieb", "rueckbau")}
    r.update({f"voll_{s}": kpis[s].get("vollstaendig_pct") for s in ("einbau", "betrieb", "rueckbau", "wiederverwendung")})
    r.update(gebaeudepass=e.get("gebaeudepass_pct"),
             gleichteile_bestaetigt=round(100 * (e.get("lage_bestaetigt") or 0) / gt, 1) if gt else None,
             gleichteile_vertauscht=e.get("vertauscht") or 0,
             prozess_abweichungen=sum(1 for b in alle if not ((b.get("daten") or {}).get("produktion", {}).get("prozess") or {}).get("ok", True)),
             austausch=kpis["betrieb"].get("austausch"),
             wiederverwendung=kpis["rueckbau"].get("wiederverwendung_pct"),
             zweites_leben=kpis["wiederverwendung"].get("zweites_leben"),
             co2_eingespart=kpis["wiederverwendung"].get("co2_eingespart_t"),
             aufwand_h=round(sum(k.get("aufwand_h") or 0 for k in kpis.values()), 2),
             kennungen=etiketten)
    ks = [b["kennung"] for b in alle if (b.get("kennung") or {}).get("variante") == "punktoffline"]
    r["raster_zonen"] = round(sum(len(k.get("zonen_gedruckt", [])) for k in ks) / len(ks), 2) if ks else None
    r["raster_bytes"] = round(sum(k.get("bytes", 0) for k in ks) / len(ks)) if ks else None
    return r


def _stat(werte):
    w = [x for x in werte if x is not None and not (isinstance(x, float) and math.isnan(x))]
    if not w:
        return None
    m = statistics.fmean(w)
    sd = statistics.stdev(w) if len(w) > 1 else 0.0
    # 95-%-Konfidenzintervall des Mittelwerts (t-Verteilung, Näherung)
    t = {1: 0, 2: 12.71, 3: 4.30, 4: 3.18, 5: 2.78, 6: 2.57, 8: 2.36, 10: 2.26, 15: 2.14, 20: 2.09, 30: 2.05}
    tn = t.get(len(w)) or min((v for k, v in t.items() if k >= len(w)), default=1.96)
    ki = tn * sd / math.sqrt(len(w)) if len(w) > 1 else 0.0
    return dict(n=len(w), mittel=round(m, 2), sd=round(sd, 2), min=round(min(w), 2), max=round(max(w), 2), ki95=round(ki, 2))


class Studie:
    def __init__(self):
        self.lock = threading.Lock()
        self.status = dict(laeuft=False, fertig=0, gesamt=0, start=None, dauer_s=None, fehler=None)
        self.laeufe = []
        self.ergebnis = None
        self.abbruch = False

    def starten(self, basis, param, seeds, szenarien):
        if self.status["laeuft"]:
            raise RuntimeError("Die Studie läuft bereits.")
        szenarien = [s for s in szenarien if s in SZENARIEN] or ["basis"]
        if "basis" not in szenarien:
            szenarien = ["basis"] + szenarien
        seeds = max(1, min(int(seeds), 100))
        self.abbruch = False
        self.laeufe = []
        self.ergebnis = None
        self.status = dict(laeuft=True, fertig=0, gesamt=seeds * len(szenarien) * len(VARIANTEN), start=time.time(), dauer_s=None,
                           fehler=None, seeds=seeds, szenarien=szenarien)
        threading.Thread(target=self._lauf, args=(basis, dict(param), seeds, szenarien), daemon=True).start()

    def _lauf(self, basis, param, seeds, szenarien):
        try:
            basis_param = {k: param[k] for k in ("start", "betrieb_jahre", "netz_baustelle", "db_beim_rueckbau", "zustand_min",
                                                 "rueckbau_kategorien", "lese_faktor", "alterung_faktor", "nachweis_min") if k in param}
            basis_param.update(db_beim_rueckbau=True, lese_faktor=1.0, alterung_faktor=1.0, nachweis_min=60)
            for sz in szenarien:
                for i in range(seeds):
                    for v in VARIANTEN:
                        if self.abbruch:
                            raise RuntimeError("abgebrochen")
                        p = dict(sim.PARAM_DEFAULT)
                        p.update(basis_param)
                        p.update(SZENARIEN[sz][2])
                        p["seed"] = 1000 + i
                        r = ein_lauf(basis, v, p)
                        self.laeufe.append(dict(szenario=sz, seed=1000 + i, variante=v, **r))
                        self.status["fertig"] += 1
            self.ergebnis = self._auswerten(basis_param, seeds, szenarien, len(basis))
        except Exception as e:  # noqa: BLE001
            self.status["fehler"] = str(e)
        finally:
            self.status.update(laeuft=False, dauer_s=round(time.time() - self.status["start"], 1))

    def _auswerten(self, basis_param, seeds, szenarien, n_bauteile):
        zus = {}
        for sz in szenarien:
            for v in VARIANTEN:
                rows = [r for r in self.laeufe if r["szenario"] == sz and r["variante"] == v]
                zus[f"{sz}|{v}"] = {k: _stat([r.get(k) for r in rows]) for k in KENNZAHLEN}
        # Robustheit: Rangfolge der Varianten je Kennzahl in jedem Szenario gleich wie in der Basis?
        # Unterschiede unter der Toleranz (0,5 Prozentpunkte bzw. 2 % relativ) gelten als gleichauf ("=").
        kurz = {"fest": "QR fest", "punktcode": "tiptoi digital", "punktoffline": "tiptoi vor Ort"}

        def rangfolge(werte, k):
            if any(x is None for x in werte.values()):
                return None
            hb = KENNZAHLEN[k][2]
            reihe = sorted(werte, key=lambda v: -werte[v] if hb else werte[v])
            tol = 0.5 if KENNZAHLEN[k][1] == "%" else max(0.5, 0.02 * max(abs(x) for x in werte.values()))
            txt, ref = kurz[reihe[0]], werte[reihe[0]]
            for v in reihe[1:]:
                gleich = abs(werte[v] - ref) <= tol
                txt += (" = " if gleich else " > ") + kurz[v]
                if not gleich:
                    ref = werte[v]
            return "alle gleichauf" if " > " not in txt else txt

        def rang(sz, k):
            return rangfolge({v: (zus[f"{sz}|{v}"][k] or {}).get("mittel") for v in VARIANTEN}, k)

        robust = {}
        for k in HAUPT:
            rb = rang("basis", k)
            robust[k] = dict(basis=rb, szenarien={sz: rang(sz, k) for sz in szenarien}, gleich=[sz for sz in szenarien if rang(sz, k) == rb])
        # Streuung zwischen Läufen: In wie viel % der Einzelläufe ist die im Mittel beste Variante auch einzeln (mit-)beste?
        seed_rang = {}
        for k in HAUPT:
            seed_rang[k] = {}
            hb = KENNZAHLEN[k][2]
            for sz in szenarien:
                mittel = {v: (zus[f"{sz}|{v}"][k] or {}).get("mittel") for v in VARIANTEN}
                if None in mittel.values():
                    continue
                beste = max(mittel, key=mittel.get) if hb else min(mittel, key=mittel.get)
                tol = 0.5 if KENNZAHLEN[k][1] == "%" else max(0.5, 0.02 * max(abs(x) for x in mittel.values()))
                if max(mittel.values()) - min(mittel.values()) <= tol:
                    seed_rang[k][sz] = dict(beste="alle gleichauf", anteil=None)
                    continue
                ok = 0
                for i in range(seeds):
                    w = {r["variante"]: r.get(k) for r in self.laeufe if r["szenario"] == sz and r["seed"] == 1000 + i}
                    if None in w.values():
                        continue
                    top = max(w.values()) if hb else min(w.values())
                    if abs(w[beste] - top) <= tol:
                        ok += 1
                seed_rang[k][sz] = dict(beste=kurz[beste], anteil=round(100 * ok / seeds))
        return dict(zusammenfassung=zus, robustheit=robust, seed_rangfolge=seed_rang, basis_param=basis_param,
                    seeds=seeds, szenarien={s: SZENARIEN[s][0] for s in szenarien}, n_laeufe=len(self.laeufe), n_bauteile=n_bauteile,
                    kennzahlen={k: dict(titel=t, einheit=e, hoeher_besser=b) for k, (t, e, b) in KENNZAHLEN.items()},
                    varianten=VARIANTEN, methodik=self.methodik(basis_param, seeds, szenarien, n_bauteile))

    @staticmethod
    def methodik(bp, seeds, szenarien, n_bauteile):
        sz_txt = "; ".join(f"{SZENARIEN[s][0]}" for s in szenarien if s != "basis")
        return (f"Für jede der drei Kennzeichnungsvarianten (QR-Code dauerhaft, tiptoi-Punktraster digital, tiptoi-Punktraster mit Informationen vor Ort) wurde der "
                f"vollständige Lebenszyklus eines Gebäudemodells mit {n_bauteile} Bauteilen – Produktion, Logistik, Einbau und Übergabe, "
                f"{bp.get('betrieb_jahre', 30)} Jahre Betrieb, Rückbau und Wiederverwendung – stochastisch simuliert. Je Variante und Szenario "
                f"wurden {seeds} Läufe mit unterschiedlichen Zufallsstartwerten (Seeds 1000–{999 + seeds}) durchgeführt; innerhalb eines Seeds "
                f"verwenden alle Varianten dieselben Zufallszahlen (gemeinsame Zufallszahlen), sodass Unterschiede auf die Kennzeichnung "
                f"zurückgehen. Basisannahmen: Netz-/Datenbankzugriff auf der Baustelle {bp.get('netz_baustelle', 0.92):.0%}, Datenbank beim "
                f"Rückbau verfügbar, Wiederverwendung nur bei lösbarer Verbindung, Zustand ≥ {bp.get('zustand_min', 55)} % und mindestens 60 % "
                f"der benötigten Nachweise. Untersuchte Szenarien und Sensitivitäten: {sz_txt or 'keine'}. Ausgewertet werden Mittelwert, "
                f"Standardabweichung, Spannweite und 95-%-Konfidenzintervall je Kennzahl sowie die Stabilität der Rangfolge der Varianten. "
                f"Die Eingangswahrscheinlichkeiten (Lesbarkeit, Alterung, Lebensdauern, Prozessabweichungen) sind dokumentierte Annahmen; "
                f"die Ergebnisse zeigen relative Unterschiede und Wirkmechanismen, keine absoluten Prognosen.")

    # ---------------------------------------------------------------- CSV
    def csv_laeufe(self):
        buf = io.StringIO()
        if not self.laeufe:
            return ""
        w = csv.DictWriter(buf, fieldnames=list(self.laeufe[0].keys()), delimiter=";")
        w.writeheader()
        for r in self.laeufe:
            w.writerow({k: (str(v).replace(".", ",") if isinstance(v, float) else v) for k, v in r.items()})
        return buf.getvalue()

    def csv_zusammenfassung(self):
        if not self.ergebnis:
            return ""
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Szenario", "Variante", "Kennzahl", "Einheit", "n", "Mittelwert", "Standardabweichung", "Min", "Max", "95%-KI (±)"])
        for key, kz in self.ergebnis["zusammenfassung"].items():
            sz, v = key.split("|")
            for k, st in kz.items():
                if not st:
                    continue
                f = lambda x: str(x).replace(".", ",")
                w.writerow([SZENARIEN[sz][0], VARIANTEN[v], KENNZAHLEN[k][0], KENNZAHLEN[k][1], st["n"], f(st["mittel"]), f(st["sd"]),
                            f(st["min"]), f(st["max"]), f(st["ki95"])])
        return buf.getvalue()
