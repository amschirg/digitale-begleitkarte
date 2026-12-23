"""API: Gewerke (Produktion + Lieferung + Montage je Gewerk), Außenbedingungen, Generalunternehmer, Objektüberwachung."""
import json
import time
from datetime import datetime, timedelta

import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from app.auth import STORE, User, require
from app.config import settings
from app.core.wetter import REGELN, kurz
from app.gewerke.catalog import BY_KEY, FIRMEN, GEWERKE, menge_fuer
from app.gewerke.produktion import PRODUKTIONEN

router = APIRouter()
P = None          # wird von main.py gesetzt
_err = None

SCHRITTE = ("fertigen", "liefern", "montieren", "pruefen", "komplett")


BTB_SCHEMA = """
CREATE TABLE IF NOT EXISTS bautagebuch(id INTEGER PRIMARY KEY AUTOINCREMENT, nr TEXT, tag TEXT, beginn TEXT, ende TEXT,
  wetter TEXT, wetter_text TEXT, personal TEXT, geraete TEXT, leistungen TEXT, lieferungen TEXT, behinderungen TEXT,
  anordnungen TEXT, besuche TEXT, besonderes TEXT, fotos TEXT, verfasser TEXT, verfasser_org TEXT, verfasser_user TEXT,
  erstellt TEXT, geaendert TEXT, status TEXT, freigabe TEXT);
"""


def init(platform, err):
    global P, _err
    P, _err = platform, err
    # v4: manuelle Bautagebuch-Einträge (zusätzlich zum automatisch erzeugten Tagesbericht)
    P.db.conn.executescript(BTB_SCHEMA)
    P.db.conn.commit()
    P.reset_hooks.append(lambda: P.db.x("DELETE FROM bautagebuch"))


def _darf(user: User, g: str):
    """Nachunternehmer dürfen nur ihr eigenes Gewerk ausführen; GU/Bauleitung/Admin alle."""
    if user.can("gu") or user.can("simulation") or user.can("admin"):
        return
    G = BY_KEY[g]
    if user.can("gewerk") and user.get("org") in (G["werk"], G["montage_firma"]):
        return
    raise HTTPException(403, f"Nur {G['werk']} / {G['montage_firma']} oder der Generalunternehmer dürfen „{G['kurz']}“ ausführen.")


def _ziegel_stand():
    db = P.db
    st = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM elements WHERE section IS NOT NULL GROUP BY status")}
    n = sum(st.values())
    done = db.get("phases_done") or []
    montiert = n - st.get("geplant", 0)
    geprueft = st.get("extern_verifiziert", 0) + st.get("abgenommen", 0)
    stufe = ("geprueft" if n and geprueft == n else "montiert" if n and montiert == n else "in_montage" if montiert else
             "geliefert" if "logistik" in done or "anlieferung" in done else "gefertigt" if "produktion" in done else
             "in_fertigung" if "bedarf" in done else "geplant")
    verst = db.one("SELECT COUNT(*) n FROM events WHERE json_extract(body,'$.\"bk:gewerk\"') IS NULL AND biz_step='installing' "
                   "AND json_extract(body,'$.\"bk:bedingungen\".ok')=0")["n"]
    return {"key": "mauerwerk", "name": "Mauerwerk (Ziegel, Roboter)", "kurz": "Mauerwerk", "ico": "▦",
            "werk": "Ziegelwerk A GmbH", "montage_firma": "Bau Mustermann GmbH (Roboter R1/R2)", "n": n, "stufe": stufe,
            "status": st, "montiert": montiert, "geprueft": geprueft, "verstoesse": verst,
            "wetterpausen": db.one("SELECT COUNT(*) n FROM events WHERE json_extract(body,'$.\"bk:gewerk\"')='mauerwerk' "
                                   "AND json_extract(body,'$.\"bk:typ\"')='wetterpause'")["n"],
            "regel": REGELN["mauerwerk"], "eigene_seite": "#/fertigung"}


def _gewerk_info(G):
    s = P.gewerke.stand(G["key"])
    return {**{k: G[k] for k in ("key", "name", "kurz", "ico", "beschreibung", "werk", "anlage", "spedition",
                                 "montage_firma", "montage", "praefix", "nach", "dauer_h", "toleranz_mm")},
            **s, "regel": REGELN.get(G["key"], {}), "voraussetzungen": P.gewerke.voraussetzungen(G["key"]),
            "qs": [{"name": q[0], "soll": q[1], "min": q[3], "max": q[4]} for q in G["qs"]]}


@router.get("/api/gewerke")
def gewerke_liste(user: User = Depends(require())):
    return {"gewerke": [_ziegel_stand()] + [_gewerk_info(G) for G in GEWERKE], "firmen": FIRMEN,
            "busy": P.busy, "uhr": P.clock.iso()}


@router.get("/api/gewerke/{g}")
def gewerk_detail(g: str, user: User = Depends(require())):
    if g not in BY_KEY:
        raise HTTPException(404, "Unbekanntes Gewerk")
    G = BY_KEY[g]
    db = P.db
    els = P.gewerke.elemente(g)
    prods = {p["gtin"]: p for p in P.gewerke.produkte(g)}
    gtins = tuple(prods) or ("",)
    ph = ",".join("?" * len(gtins))
    lots = db.q(f"SELECT lot_key, gtin, lot, qty, qs_status, measured qs_values, plant, produced_at FROM lots WHERE gtin IN ({ph}) ORDER BY produced_at", gtins)
    for l in lots:
        try:
            l["qs_values"] = json.loads(l["qs_values"] or "{}")
        except Exception:  # noqa: BLE001
            pass
    units = db.q(f"SELECT sscc, gtin, lot_key, qty, qty_left, status, location, delivery FROM units WHERE gtin IN ({ph})", gtins)
    ls = [d for d in (db.get("deliveries") or []) if d.get("gewerk") == G["name"]]
    ereig = db.q("SELECT seq, event_time, biz_step, summary, json_extract(body,'$.\"bk:bedingungen\"') w FROM events "
                 "WHERE json_extract(body,'$.\"bk:gewerk\"')=? ORDER BY seq DESC LIMIT 60", (g,))
    for e in ereig:
        w = json.loads(e.pop("w")) if e.get("w") else None
        e["wetter"] = kurz(w) if w and w.get("temp") is not None else ""
        e["ok"] = None if not w or "ok" not in w else w["ok"]
    return {**_gewerk_info(G),
            "bauteile": [{"guid": e["guid"], "name": e["wall_name"], "status": e["status"], "gtin": e["gtin"],
                          "produkt": prods.get(e["gtin"], {}).get("name") or P.planned_products.get(e["gtin"], {}).get("name"),
                          "charge": (e["lot_key"] or "/").split("/")[1], "sscc": e["sscc"], "montiert": e["installed_at"],
                          "abweichung": e["deviation"], "pruefung": e["verified"]} for e in els],
            "produkte": list(prods.values()) or [P.planned_products[gt] for gt in {e["gtin"] for e in els} if gt in P.planned_products],
            "chargen": lots, "einheiten": units, "lieferscheine": ls, "ereignisse": ereig}


@router.post("/api/gewerke/{g}/{schritt}")
async def gewerk_schritt(g: str, schritt: str, user: User = Depends(require("gewerk", "gu", "simulation"))):
    if g != "alle" and g not in BY_KEY:
        raise HTTPException(404, "Unbekanntes Gewerk")
    if schritt not in SCHRITTE:
        raise HTTPException(404, "Unbekannter Schritt")
    if g == "alle":
        if not (user.can("gu") or user.can("simulation")):
            raise HTTPException(403, "Nur der Generalunternehmer kann alle Gewerke starten.")
    else:
        _darf(user, g)
    if P.mode() == "live" and schritt in ("montieren", "komplett", "liefern"):
        raise HTTPException(409, "Im Echtbetrieb werden Lieferung und Montage über die Scanner-App gemeldet.")
    from app.web import actions as actmod
    STORE.audit(user, f"gewerk:{g}:{schritt}", "", {})
    try:
        P.action("gewerk", {"gewerk": g, "schritt": schritt}, actor=actmod.actor_of(user) | {"quelle": "dashboard"})
    except Exception as exc:
        _err(exc)
    return {"ok": True}


def _werkstoffbedarf():
    """Bedarf je Werkstoff/Produktion über alle Gewerke (aus den Rezepten der Bauteile)."""
    bed = {}
    for e in P.gewerke.elemente():
        g = e["wall"][3:]
        for w, q in P.gewerke.komponenten_je_bauteil(e):
            d = bed.setdefault(w, {"menge": 0.0, "gewerke": {}})
            d["menge"] += q
            d["gewerke"][g] = d["gewerke"].get(g, 0.0) + q
    out = []
    for w, d in bed.items():
        V = PRODUKTIONEN[w]
        out.append({"key": w, "name": V["name"], "werk": V["werk"], "einheit": V["einheit"], "ico": V["ico"], "menge": round(d["menge"], 2),
                    "gewerke": {BY_KEY[g]["kurz"]: round(x, 2) for g, x in d["gewerke"].items()}})
    return sorted(out, key=lambda x: x["name"])


# ===================================================================== Fertigung: alle Produktionen (Auswahl / Dropdown)
def _gruppe(gtin, kind):
    if (kind or "").startswith("vp_"):
        return "vp:" + kind[3:]
    p = P.planned_products.get(gtin) or {}
    if p.get("gewerk"):
        return "gw:" + p["gewerk"]
    return "ziegel"


def _lots_all():
    rows = P.db.q("SELECT l.*, p.name, p.kind FROM lots l LEFT JOIN products p ON p.gtin=l.gtin ORDER BY l.produced_at")
    for r in rows:
        r["gruppe"] = _gruppe(r["gtin"], r["kind"])
    return rows


@router.get("/api/fertigung/produktionen")
def fertigung_produktionen(user: User = Depends(require())):
    """Alle Produktionen für das Auswahlmenü: Ziegelwerk, Werke der Gewerke (Endprodukte) und Werkstoff-Produktionen."""
    db = P.db
    if not db.get("model_info"):
        return {"liste": [], "busy": P.busy}
    done = db.get("phases_done") or []
    lots = _lots_all()
    by = {}
    for l in lots:
        by.setdefault(l["gruppe"], []).append(l)
    bom = db.get("bom") or []
    liste = []
    zl = by.get("ziegel", [])
    liste.append({"id": "ziegel", "typ": "Ziegel", "name": "Ziegelwerk A GmbH – Mauerziegel, Stürze, Mörtel", "werk": "Ziegelwerk A GmbH",
                  "anlage": "Tunnelofen + Palettierung", "produkte": [b["name"] for b in bom] or ["Bedarf noch nicht ermittelt"],
                  "status": "produziert" if "produktion" in done else "Bedarf ermittelt" if "bedarf" in done else "offen",
                  "fertig": "produktion" in done, "chargen": len(zl), "gesperrt": sum(1 for l in zl if l["qs_status"] == "gesperrt"),
                  "menge": f"{sum(l['qty'] for l in zl if l['qs_status'] == 'freigegeben'):,.0f} Stk".replace(",", ".")})
    for G in GEWERKE:
        els = P.gewerke.elemente(G["key"])
        if not els:
            continue
        st = P.gewerke.stand(G["key"])["stufe"]
        ls = by.get("gw:" + G["key"], [])
        werkstoffe = sorted({w for e in els for w, _ in P.gewerke.komponenten_je_bauteil(e)})
        liste.append({"id": "gw:" + G["key"], "typ": "Werk (Endprodukt)", "name": f"{G['werk']} – {G['name']}", "werk": G["werk"], "anlage": G["anlage"],
                      "gewerk": G["key"], "produkte": sorted({(P.planned_products.get(e["gtin"]) or {}).get("name", e["gtin"]) for e in els}),
                      "zulieferer": [f"{PRODUKTIONEN[w]['name']} ({PRODUKTIONEN[w]['werk']})" for w in werkstoffe],
                      "status": "offen" if st in ("geplant",) else "produziert", "fertig": st not in ("geplant", "in_fertigung"),
                      "chargen": len(ls), "gesperrt": sum(1 for l in ls if l["qs_status"] == "gesperrt"),
                      "menge": f"{sum(l['qty'] for l in ls if l['qs_status'] == 'freigegeben')} / {len(els)} Bauteile"})
    bed = {b["key"]: b for b in _werkstoffbedarf()}
    lager = db.get("vp_lager") or {}
    for w, V in PRODUKTIONEN.items():
        if w not in bed:
            continue
        ls = by.get("vp:" + w, [])
        prod = round(sum(l["qty"] for l in ls if l["qs_status"] == "freigegeben"), 2)
        offen = P.gewerke.vp_bedarf_offen(w)
        liste.append({"id": "vp:" + w, "typ": "Werkstoff", "name": f"{V['werk']} – {V['name']}", "werk": V["werk"], "anlage": V["anlage"],
                      "produkte": [V["name"]], "abnehmer": list(bed[w]["gewerke"]), "einheit": V["einheit"],
                      "status": "produziert" if offen <= 0 else "teilweise" if prod else "offen", "fertig": offen <= 0,
                      "chargen": len(ls), "gesperrt": sum(1 for l in ls if l["qs_status"] == "gesperrt"),
                      "menge": f"{prod:g} / {bed[w]['menge']:g} {V['einheit']}", "lager": (lager.get(w) or {}).get("rest", 0), "offen": offen})
    return {"liste": liste, "busy": P.busy}


@router.get("/api/fertigung/chargen")
def fertigung_chargen(auswahl: str = "alle", user: User = Depends(require())):
    if not user.sees("produkt"):
        return []
    rows = [r for r in _lots_all() if auswahl == "alle" or r["gruppe"] == auswahl]
    if not user.sees("qs"):
        for r in rows:
            r["measured"] = "{}"
    return rows


@router.get("/api/fertigung/produkte")
def fertigung_produkte(auswahl: str = "alle", user: User = Depends(require())):
    """Alle Produkte (Produktpässe): Ziegel, Endprodukte der Gewerke und Werkstoffe (Vorprodukte)."""
    if not user.sees("produkt"):
        return []
    db = P.db
    lots = _lots_all()
    bom = {b["gtin"]: b for b in db.get("bom") or []}
    cnt = {}
    for e in db.q("SELECT gtin, COUNT(*) n FROM elements GROUP BY gtin"):
        cnt[e["gtin"]] = e["n"]
    out = {}
    for gtin, p in P.planned_products.items():
        out[gtin] = {"gtin": gtin, "name": p["name"], "kind": p["kind"], "gruppe": _gruppe(gtin, p["kind"]),
                     "werk": BY_KEY[p["gewerk"]]["werk"] if p.get("gewerk") else "Ziegelwerk A GmbH",
                     "bedarf": f"{bom[gtin]['bestellmenge']} Stk" if gtin in bom else f"{cnt.get(gtin, 0)} Stk", "angelegt": False}
    for r in db.q("SELECT gtin, kind, name FROM products"):
        o = out.setdefault(r["gtin"], {"gtin": r["gtin"], "name": r["name"], "kind": r["kind"], "gruppe": _gruppe(r["gtin"], r["kind"]),
                                       "werk": "", "bedarf": "–"})
        o["angelegt"] = True
        if r["kind"].startswith("vp_"):
            V = PRODUKTIONEN[r["kind"][3:]]
            o["werk"] = V["werk"]
            o["bedarf"] = V["einheit"]
    for o in out.values():
        ls = [l for l in lots if l["gtin"] == o["gtin"]]
        o["chargen"] = len(ls)
        o["gesperrt"] = sum(1 for l in ls if l["qs_status"] == "gesperrt")
    res = [o for o in out.values() if auswahl == "alle" or o["gruppe"] == auswahl]
    return sorted(res, key=lambda o: (o["gruppe"] != "ziegel", o["gruppe"], o["name"]))


@router.post("/api/fertigung/start")
async def fertigung_start(request: Request, user: User = Depends(require("fertigung", "simulation", "gewerk", "gu"))):
    b = await request.json()
    sel = b.get("auswahl", "alle")
    if user.can("gewerk") and not (user.can("gu") or user.can("simulation") or user.can("fertigung")):
        if not sel.startswith("gw:"):
            raise HTTPException(403, "Nachunternehmer starten nur die Fertigung ihres eigenen Gewerks.")
        _darf(user, sel[3:])
    from app.web import actions as actmod
    STORE.audit(user, f"fertigung:{sel}", "", {})
    try:
        P.action("fertigung", {"auswahl": sel}, actor=actmod.actor_of(user) | {"quelle": "dashboard"})
    except Exception as exc:
        _err(exc)
    return {"ok": True}


@router.get("/api/produktionen")
def produktionen(user: User = Depends(require())):
    """Alle Produktionen (Werke) je Werkstoff mit Chargen, Zulieferungen und belieferten Gewerken – plus Ziegelwerk."""
    db = P.db
    bed = {b["key"]: b for b in _werkstoffbedarf()}
    zl = db.get("zulieferungen") or []
    komp = db.get("gw_komponenten") or {}
    out = []
    for w, V in PRODUKTIONEN.items():
        lots = db.q("SELECT l.lot_key, l.lot, l.qty, l.produced_at, l.qs_status, l.measured FROM lots l JOIN products p ON p.gtin=l.gtin "
                    "WHERE p.kind=? ORDER BY l.produced_at", (f"vp_{w}",))
        for l in lots:
            l["measured"] = json.loads(l["measured"] or "{}") if user.sees("qs") else {}
            l["verwendet"] = [lk.split("/")[1] for lk, ks in komp.items() if any(k["lot_key"] == l["lot_key"] for k in ks)]
        b = bed.get(w)
        out.append({"key": w, **{k: V[k] for k in ("name", "werk", "anlage", "einheit", "ico", "spedition")},
                    "qs": [{"name": q[0], "soll": q[1], "min": q[3], "max": q[4]} for q in V["qs"]],
                    "bedarf": b["menge"] if b else 0, "gewerke": b["gewerke"] if b else {},
                    "produziert": round(sum(l["qty"] for l in lots if l["qs_status"] == "freigegeben"), 2),
                    "gesperrt": sum(1 for l in lots if l["qs_status"] == "gesperrt"), "chargen": lots,
                    "zulieferungen": [z for z in zl if z["werkstoff"] == w]})
    zg = db.one("SELECT COUNT(*) n, COALESCE(SUM(l.qty),0) q FROM lots l JOIN products p ON p.gtin=l.gtin WHERE p.kind IN ('ziegel','ausgleich','sturz')")
    return {"produktionen": out, "ziegelwerk": {"werk": "Ziegelwerk A GmbH", "chargen": zg["n"], "stueck": zg["q"]},
            "zulieferungen": len(zl)}


@router.get("/api/bedarf/gewerke")
def bedarf_gewerke(user: User = Depends(require())):
    """Bedarf aller Gewerke aus dem IFC: je Produkt Stückzahl und Menge (m², m³, m, Stk) – Grundlage für Bestellung und Fertigung."""
    out = []
    for G in GEWERKE:
        els = P.gewerke.elemente(G["key"])
        if not els:
            continue
        pos = {}
        for e in els:
            m, ein = menge_fuer(e["kind"], json.loads(e["dims"]), json.loads(e["extra"] or "{}").get("vol"))
            p = pos.setdefault(e["gtin"], {"gtin": e["gtin"], "kind": e["kind"], "einheit": ein, "stueck": 0, "menge": 0.0,
                                           "name": (P.planned_products.get(e["gtin"]) or {}).get("name", e["gtin"])})
            p["stueck"] += 1
            p["menge"] += m
        for p in pos.values():
            p["menge"] = round(p["menge"], 2)
        out.append({"key": G["key"], "name": G["name"], "ico": G["ico"], "werk": G["werk"], "montage_firma": G["montage_firma"],
                    "stufe": P.gewerke.stand(G["key"])["stufe"], "bauteile": len(els), "positionen": sorted(pos.values(), key=lambda x: x["name"])})
    info = P.db.get("model_info") or {}
    sk = info.get("skipped") or []
    return {"gewerke": out, "werkstoffe": _werkstoffbedarf(), "nicht_zerlegt": len(sk), "schalen": info.get("schalen"), "waende": info.get("walls")}


# ===================================================================== Außenbedingungen
@router.get("/api/wetter")
def wetter(user: User = Depends(require())):
    W = P.wetter
    now = P.clock.now()
    akt = W.aktuell()
    pruef = {g: W.pruefen(g, akt) for g in REGELN}
    out = {"aktuell": akt, "kurz": kurz(akt), "quelle_einstellung": STORE.setting("wetter_quelle", "auto"),
           "quelle": W.quelle(), "standort": W.standort(), "regeln": REGELN, "pruefung": pruef,
           "sensor": {k: v for k, v in (W.sensor or {}).items()} or None, "uhr": P.clock.iso()}
    start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=24)
    out["verlauf"] = W.verlauf(start, 48)
    if W.quelle() == "echt":
        try:
            out["vorhersage"] = W.vorhersage()
        except Exception as exc:  # noqa: BLE001
            out["vorhersage_fehler"] = str(exc)[:120]
    return out


@router.post("/api/wetter/einstellungen")
async def wetter_einstellungen(request: Request, user: User = Depends(require("admin", "objektueberwachung"))):
    b = await request.json()
    if "quelle" in b:
        if b["quelle"] not in ("auto", "simuliert", "echt"):
            raise HTTPException(400, "quelle: auto | simuliert | echt")
        STORE.set_setting("wetter_quelle", b["quelle"])
    if "lat" in b and "lon" in b:
        P.db.set("wetter_standort", {"lat": float(b["lat"]), "lon": float(b["lon"]), "ort": str(b.get("ort") or "Baustelle")[:60]})
    P.wetter._cache.clear()
    STORE.audit(user, "wetter_einstellungen", "", b)
    return {"ok": True}


@router.get("/api/wetter/protokoll")
def wetter_protokoll(user: User = Depends(require())):
    """Witterung je Arbeitstag + Gewerk (Bautagebuch-Grundlage) aus den EPCIS-Ereignissen."""
    rows = P.db.q("SELECT substr(event_time,1,10) tag, COALESCE(json_extract(body,'$.\"bk:gewerk\"'), "
                  "json_extract(body,'$.\"bk:bedingungen\".gewerk'), 'baustelle') gewerk, "
                  "MIN(json_extract(body,'$.\"bk:bedingungen\".temp')) tmin, MAX(json_extract(body,'$.\"bk:bedingungen\".temp')) tmax, "
                  "MAX(json_extract(body,'$.\"bk:bedingungen\".wind')) wind, MAX(json_extract(body,'$.\"bk:bedingungen\".regen')) regen, "
                  "COUNT(*) n, SUM(json_extract(body,'$.\"bk:bedingungen\".ok')=0) verstoesse, "
                  "SUM(json_extract(body,'$.\"bk:typ\"')='wetterpause') pausen "
                  "FROM events WHERE json_extract(body,'$.\"bk:bedingungen\".temp') IS NOT NULL GROUP BY tag, gewerk ORDER BY tag, gewerk")
    return {"tage": rows}


# ===================================================================== Generalunternehmer
@router.get("/api/gu/bauzeitenplan")
def bauzeitenplan(user: User = Depends(require("gu", "objektueberwachung", "abnahme", "admin"))):
    ist = P.gewerke.bauzeitenplan()
    # Soll: einfacher Rahmenterminplan ab Baubeginn (Arbeitstage à 10 h)
    start = datetime.fromisoformat((P.db.get("baubeginn") or "2027-04-12T07:00:00"))
    soll, t = {}, {}
    def tage(h):
        return max(1, round(h / 10))
    t["mauerwerk"] = (start + timedelta(days=1), start + timedelta(days=4))
    t["beton"] = (start, start + timedelta(days=1))
    for G in GEWERKE:
        if G["key"] == "beton":
            continue
        dep = [t[d][1] for d in G["nach"] if d in t] or [t["mauerwerk"][1]]
        a = max(dep)
        t[G["key"]] = (a, a + timedelta(days=tage(G["dauer_h"])))
    for k, (a, b) in t.items():
        soll[k] = {"a": a.isoformat(timespec="minutes"), "b": b.isoformat(timespec="minutes")}
    for r in ist:
        r["soll"] = soll.get(r["key"])
    return {"zeilen": ist, "uhr": P.clock.iso()}


@router.get("/api/gu/koordination")
def koordination(user: User = Depends(require())):
    """Behinderungen: fehlende Vorleistungen, Wetterpausen, offene Mängel je Gewerk."""
    out = []
    for G in GEWERKE:
        s = P.gewerke.stand(G["key"])
        out.append({"key": G["key"], "kurz": G["kurz"], "ico": G["ico"], "firma": G["montage_firma"], "stufe": s.get("stufe"),
                    "fehlt": P.gewerke.voraussetzungen(G["key"]), "wetterpausen": s.get("wetterpausen", 0),
                    "verstoesse": s.get("verstoesse", 0)})
    pausen = P.db.q("SELECT event_time, summary, json_extract(body,'$.\"bk:gewerk\"') gewerk FROM events "
                    "WHERE json_extract(body,'$.\"bk:typ\"')='wetterpause' ORDER BY seq DESC LIMIT 40")
    return {"gewerke": out, "wetterpausen": pausen}


# ===================================================================== Objektüberwachung
def _btb_auto():
    db = P.db
    tage = {}
    for e in db.q("SELECT event_time, biz_step, phase, summary, body FROM events WHERE phase IN ('bau','betrieb') ORDER BY seq"):
        tag = e["event_time"][:10]
        b = json.loads(e["body"])
        d = tage.setdefault(tag, {"tag": tag, "wetter": [], "leistungen": {}, "lieferungen": [], "pruefungen": [], "besonderes": [],
                                  "firmen": {}, "von": e["event_time"][11:16], "bis": None})
        d["bis"] = e["event_time"][11:16]
        ak = b.get("bk:akteur") or {}
        w = b.get("bk:bedingungen") or {}
        if w.get("temp") is not None:
            d["wetter"].append(w)
        gew = b.get("bk:gewerk") or ("mauerwerk" if e["biz_step"] in ("installing", "replacing") else None)
        if e["biz_step"] == "installing" and gew:
            d["leistungen"][gew] = d["leistungen"].get(gew, 0) + 1
            firma = (BY_KEY.get(gew) or {}).get("montage_firma") or ("Bau Mustermann GmbH" if gew == "mauerwerk" else ak.get("org"))
            if firma:
                d["firmen"].setdefault(firma, set()).add(gew)
        elif e["biz_step"] == "receiving":
            d["lieferungen"].append(e["summary"])
        elif e["biz_step"] in ("inspecting", "accepting"):
            d["pruefungen"].append(e["summary"])
        if b.get("bk:typ") == "wetterpause" or w.get("ok") is False or e["biz_step"] in ("replacing", "repairing"):
            d["besonderes"].append(e["summary"])
    out = []
    for d in tage.values():
        ws = d.pop("wetter")
        if ws:
            d["witterung"] = {"tmin": min(w["temp"] for w in ws), "tmax": max(w["temp"] for w in ws),
                              "wind": max(w["wind"] for w in ws), "regen": max(w.get("regen") or 0 for w in ws),
                              "quelle": ws[-1].get("quelle")}
        d["lieferungen"] = d["lieferungen"][:12]
        d["pruefungen"] = d["pruefungen"][:12]
        d["besonderes"] = d["besonderes"][:12]
        d["firmen"] = {f: sorted(g) for f, g in d["firmen"].items()}
        out.append(d)
    return out


def _btb_row(r):
    r = dict(r)
    for k in ("wetter", "personal", "fotos", "freigabe"):
        r[k] = json.loads(r[k]) if r.get(k) else ([] if k in ("personal", "fotos") else None)
    return r


@router.get("/api/ou/bautagebuch")
def bautagebuch(user: User = Depends(require("objektueberwachung", "gu", "abnahme", "admin"))):
    """Bautagebuch je Arbeitstag: Witterung, ausgeführte Leistungen je Gewerk, Lieferungen, Prüfungen, Besonderheiten
    (automatisch aus den Begleitkarten) + manuell angelegte Einträge."""
    tage = {d["tag"]: d for d in _btb_auto()}
    eintraege = [_btb_row(r) for r in P.db.q("SELECT * FROM bautagebuch ORDER BY tag, id")]
    for e in eintraege:
        tage.setdefault(e["tag"], {"tag": e["tag"], "leistungen": {}, "lieferungen": [], "pruefungen": [], "besonderes": [], "firmen": {}})
    for d in tage.values():
        d["eintraege"] = [{"id": e["id"], "nr": e["nr"], "status": e["status"], "verfasser": e["verfasser"],
                           "kurz": (e["leistungen"] or e["besonderes"] or "")[:90]} for e in eintraege if e["tag"] == d["tag"]]
    return {"tage": sorted(tage.values(), key=lambda d: d["tag"]), "baustelle": "Demo-Haus", "ou": "Ingenieurbüro Objektüberwachung Lech",
            "heute": P.clock.now().date().isoformat(), "darf_anlegen": _btb_darf(user),
            "darf_freigeben": user.can("objektueberwachung") or user.can("admin")}


def _btb_darf(user):
    return any(user.can(p) for p in ("objektueberwachung", "gu", "gewerk", "admin"))


@router.get("/api/ou/bautagebuch/vorschlag")
def bautagebuch_vorschlag(tag: str = "", user: User = Depends(require())):
    """Vorbelegung für einen neuen Eintrag: Witterung, Firmen, Leistungen, Lieferungen, Prüfungen und Besonderheiten des Tages."""
    heute = P.clock.now().date().isoformat()
    tag = tag or heute
    d = next((x for x in _btb_auto() if x["tag"] == tag), None) or {"leistungen": {}, "lieferungen": [], "pruefungen": [], "besonderes": [], "firmen": {}}
    w = d.get("witterung")
    if not w or tag == heute:
        try:
            a = P.wetter.aktuell(P.clock.now() if tag == heute else datetime.fromisoformat(tag + "T12:00"))
            w = w or {"tmin": a["temp"], "tmax": a["temp"], "wind": a["wind"], "regen": a.get("regen") or 0, "quelle": a.get("quelle")}
            w = w | {"rh": a.get("rh")}
        except Exception:
            pass
    gname = lambda k: (BY_KEY.get(k) or {}).get("kurz") or ("Mauerwerk" if k == "mauerwerk" else k)
    personal = [{"firma": f, "gewerk": ", ".join(gname(g) for g in gs), "anzahl": 4 if "mauerwerk" in gs else 3} for f, gs in d["firmen"].items()]
    leist = "\n".join(f"{gname(k)}: {v} Bauteile montiert" for k, v in d["leistungen"].items())
    wt = ""
    if w:
        wt = (f"{w['tmin']:.0f} … {w['tmax']:.0f} °C, Wind bis {w['wind']:.0f} m/s, "
              + (f"Niederschlag bis {w['regen']:.1f} mm/h".replace(".", ",") if w.get("regen") else "trocken"))
    return {"tag": tag, "beginn": "07:00", "ende": "16:30", "wetter": w, "wetter_text": wt,
            "personal": personal, "leistungen": leist, "lieferungen": "\n".join(d["lieferungen"]),
            "pruefungen": d["pruefungen"], "besonderes": "\n".join(d["besonderes"]),
            "geraete": "Mauerroboter R1/R2, Mobilkran, Teleskoplader" if d["leistungen"] else "",
            "firmen_alle": sorted({g["montage_firma"] for g in GEWERKE} | {o["name"] for o in STORE.q("SELECT name FROM orgs WHERE type NOT IN ('plattform','eigentuemer')")})}


def _save_upload(f):
    if f is None or not getattr(f, "filename", None):
        return None
    up = settings.data_dir / "uploads"
    up.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex}{(Path(f.filename).suffix or '.jpg').lower()[:5]}"
    with (up / name).open("wb") as fh:
        shutil.copyfileobj(f.file, fh)
    return f"/uploads/{name}"


BTB_TEXT = ("beginn", "ende", "wetter_text", "geraete", "leistungen", "lieferungen", "behinderungen", "anordnungen", "besuche", "besonderes")


async def _btb_form(request: Request):
    form = await request.form()
    vals = {k: (form.get(k) or "").strip() for k in BTB_TEXT}
    try:
        personal = [p for p in json.loads(form.get("personal") or "[]") if (p.get("firma") or "").strip()]
    except ValueError:
        raise HTTPException(400, "Personal: ungültiges Format")
    w = form.get("wetter")
    fotos = [u for u in (_save_upload(f) for f in form.getlist("fotos")) if u]
    return form, vals, personal, (json.loads(w) if w else None), fotos


@router.post("/api/ou/bautagebuch")
async def bautagebuch_anlegen(request: Request, user: User = Depends(require())):
    if not _btb_darf(user):
        raise HTTPException(403, "Keine Berechtigung für das Bautagebuch")
    form, vals, personal, wetter, fotos = await _btb_form(request)
    tag = (form.get("tag") or P.clock.now().date().isoformat())[:10]
    n = P.db.one("SELECT COUNT(*) n FROM bautagebuch")["n"] + 1
    nr = f"BTB-{n:04d}"
    cur = P.db.x("INSERT INTO bautagebuch(nr,tag,beginn,ende,wetter,wetter_text,personal,geraete,leistungen,lieferungen,behinderungen,"
                 "anordnungen,besuche,besonderes,fotos,verfasser,verfasser_org,verfasser_user,erstellt,status) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (nr, tag, vals["beginn"], vals["ende"], json.dumps(wetter) if wetter else None, vals["wetter_text"],
                  json.dumps(personal, ensure_ascii=False), vals["geraete"], vals["leistungen"], vals["lieferungen"],
                  vals["behinderungen"], vals["anordnungen"], vals["besuche"], vals["besonderes"], json.dumps(fotos),
                  user.get("name"), user.get("org"), user.get("username"), P.clock.iso(), "entwurf"))
    kr = sum(int(p.get("anzahl") or 0) for p in personal)
    P.events.capture("ObjectEvent", "other", phase="bau", subjects=["building"], read_point="urn:ou:bautagebuch",
                     summary=f"Bautagebuch {nr} ({tag}) angelegt – {kr} Arbeitskräfte, {len(personal)} Firmen"
                             f"{' · Behinderung: ' + vals['behinderungen'][:80] if vals['behinderungen'] else ''}",
                     extra={"typ": "bautagebuch", "bautagebuch": nr, "tag": tag, "foto": fotos[0] if fotos else None})
    STORE.audit(user, "bautagebuch:anlegen", nr, {"tag": tag})
    return bautagebuch_eintrag(cur.lastrowid, user)


@router.get("/api/ou/bautagebuch/{bid}")
def bautagebuch_eintrag(bid: int, user: User = Depends(require())):
    r = P.db.one("SELECT * FROM bautagebuch WHERE id=?", (bid,))
    if not r:
        raise HTTPException(404, "Eintrag unbekannt")
    r = _btb_row(r)
    r["darf_bearbeiten"] = r["status"] == "entwurf" and (r["verfasser_user"] == user.get("username") or user.can("admin") or user.can("objektueberwachung"))
    r["darf_freigeben"] = r["status"] == "entwurf" and (user.can("objektueberwachung") or user.can("admin"))
    return r


@router.post("/api/ou/bautagebuch/{bid}")
async def bautagebuch_bearbeiten(bid: int, request: Request, user: User = Depends(require())):
    r = bautagebuch_eintrag(bid, user)
    if not r["darf_bearbeiten"]:
        raise HTTPException(403, "Nur Entwürfe können vom Verfasser bzw. der Objektüberwachung geändert werden")
    form, vals, personal, wetter, fotos = await _btb_form(request)
    P.db.x(f"UPDATE bautagebuch SET {', '.join(k + '=?' for k in BTB_TEXT)}, personal=?, wetter=?, fotos=?, geaendert=? WHERE id=?",
           (*vals.values(), json.dumps(personal, ensure_ascii=False), json.dumps(wetter) if wetter else json.dumps(r["wetter"]),
            json.dumps(r["fotos"] + fotos), P.clock.iso(), bid))
    STORE.audit(user, "bautagebuch:aendern", r["nr"], {})
    return bautagebuch_eintrag(bid, user)


@router.post("/api/ou/bautagebuch/{bid}/freigeben")
def bautagebuch_freigeben(bid: int, user: User = Depends(require())):
    r = bautagebuch_eintrag(bid, user)
    if not r["darf_freigeben"]:
        raise HTTPException(403, "Freigabe nur durch die Objektüberwachung")
    f = {"wer": user.get("name"), "org": user.get("org"), "t": P.clock.iso()}
    P.db.x("UPDATE bautagebuch SET status='freigegeben', freigabe=? WHERE id=?", (json.dumps(f, ensure_ascii=False), bid))
    P.events.capture("ObjectEvent", "other", phase="bau", subjects=["building"], read_point="urn:ou:bautagebuch",
                     summary=f"Bautagebuch {r['nr']} ({r['tag']}) durch {f['wer']} freigegeben (unterzeichnet)",
                     extra={"typ": "bautagebuch", "bautagebuch": r["nr"], "tag": r["tag"]})
    STORE.audit(user, "bautagebuch:freigeben", r["nr"], {})
    return bautagebuch_eintrag(bid, user)


@router.get("/api/ou/teilabnahmen")
def teilabnahmen(user: User = Depends(require())):
    rows = P.db.q("SELECT event_time, summary, json_extract(body,'$.\"bk:gewerk\"') gewerk, body FROM events "
                  "WHERE biz_step='inspecting' AND (json_extract(body,'$.\"bk:typ\"')='teilabnahme' OR phase='bau') ORDER BY seq")
    out = []
    for r in rows:
        b = json.loads(r.pop("body"))
        r["akteur"] = (b.get("bk:akteur") or {}).get("name")
        r["typ"] = b.get("bk:typ") or "pruefung"
        r["ergebnis"] = b.get("bk:ergebnis") or b.get("disposition")
        out.append(r)
    return {"pruefungen": out[-200:]}


@router.post("/api/ou/teilabnahme/{g}")
async def ou_teilabnahme(g: str, user: User = Depends(require("objektueberwachung", "gu", "pruefen"))):
    if g not in BY_KEY:
        raise HTTPException(404, "Unbekanntes Gewerk")
    from app.web import actions as actmod
    STORE.audit(user, f"teilabnahme:{g}", "", {})
    try:
        P.run(f"Teilabnahme {BY_KEY[g]['kurz']}", lambda pr: P.gewerke.pruefen(g, actmod.actor_of(user) | {"quelle": "dashboard"}),
              actmod.actor_of(user) | {"quelle": "dashboard"})
    except Exception as exc:
        _err(exc)
    return {"ok": True}


# ===================================================================== Sensor-Meldung (Roboter / Baustellen-Wetterstation)
@router.post("/api/robot/{rid}/wetter")
async def sensor_wetter(rid: str, request: Request):
    b = await request.json()
    tok = request.headers.get("x-robot-token") or b.get("token")
    if not STORE.robot_by_token(rid, tok):
        raise HTTPException(401, "Roboter-Token ungültig")
    try:
        w = {"temp": float(b["temp"]), "rh": float(b.get("rh", 70)), "wind": float(b.get("wind", 0)),
             "regen": float(b.get("regen", 0)), "quelle": f"Sensor {rid}", "zeit": datetime.now().isoformat(timespec="minutes"),
             "ort": P.wetter.standort()["ort"], "t": time.time()}
    except (KeyError, ValueError):
        raise HTTPException(400, "temp (°C) erforderlich; optional rh (%), wind (m/s), regen (mm/h)")
    P.wetter.sensor = w
    return {"ok": True, "gilt_bis": "30 min (nur Echtbetrieb)"}


# ------------------------------------------------------------------ v4: dauerhafter QR-Code (feste Adresse + feste ID)
@router.get("/api/qr/basis")
def qr_basis(user: User = Depends(require())):
    from app.core import ids
    return ids.basis_info() | {"darf": user.can("admin")}


@router.post("/api/qr/basis")
async def qr_basis_setzen(request: Request, user: User = Depends(require("admin"))):
    from app.core import ids
    b = await request.json()
    v = (b.get("basis") or "").strip().rstrip("/")
    if v and not v.startswith(("http://", "https://")):
        raise HTTPException(400, "Adresse muss mit http:// oder https:// beginnen")
    ids.basis_festlegen(v or None)
    STORE.audit(user, "qr:basis", v or "(zurückgesetzt)", {})
    return ids.basis_info()
