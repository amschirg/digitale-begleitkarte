"""Kreislauf-Begleitkarte (v6) – FastAPI-App. Variante und Datenbank kommen aus den Umgebungsvariablen."""
import asyncio
import copy
import json
import shutil
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, UploadFile, File
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import config, ifc_io, pruefung, sim
from app import kennzeichnung as kz
from app.kategorien import KAT
from app.runner import Live, Runner

STATIC = Path(__file__).resolve().parent.parent / "static"
IFC = config.DATA_DIR / "modell.ifc"
MESH = config.DATA_DIR / "geometrie.json"

from app.stores.memory import MemoryStore as _S

app = FastAPI(title="Kreislauf-Begleitkarte")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
STORE = None
RUN = None
LIVE = Live()


@app.on_event("startup")
def _start():
    global STORE, RUN
    STORE = _S()
    RUN = Runner(STORE, config.VARIANTE)
    STORE.listen(LIVE)
    if STORE.kv_get("stand", -1) < 0 or not IFC.exists():
        _modell_laden(ifc_io.build_demo(), "Demo-Haus (automatisch)")


def _no_cache(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ====================================================================== Seiten
@app.get("/", response_class=HTMLResponse)
def index():
    return _no_cache(HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8")))


@app.get("/scan", response_class=HTMLResponse)
def scan_seite():
    return _no_cache(HTMLResponse((STATIC / "scan.html").read_text(encoding="utf-8")))


def _akte_seite():
    return _no_cache(HTMLResponse((STATIC / "akte.html").read_text(encoding="utf-8")))


@app.get("/01/{gtin}/21/{serial}", response_class=HTMLResponse)
def resolver_fest(gtin: str, serial: str):
    return _akte_seite()


@app.get("/d/{bid}/{version}", response_class=HTMLResponse)
def resolver_dyn(bid: str, version: str):
    return _akte_seite()


@app.get("/p/{code}", response_class=HTMLResponse)
def resolver_pc(code: str):
    return _akte_seite()


# ====================================================================== Info / Modell
@app.get("/api/info")
def info():
    stand = STORE.kv_get("stand", -1)
    return dict(variante=config.VARIANTE, db=config.DB, app=config.APP_NAME, base_url=config.BASE_URL,
                varianten=config.VARIANTEN, dbs=config.DBS, v=config.VARIANTEN[config.VARIANTE], d=config.DBS[config.DB],
                systeme=STORE.systeme, schritte=[dict(k=k, titel=t) for k, t in sim.SCHRITTE], stand=stand,
                modell=STORE.kv_get("modell"), param=RUN.param(), sim=RUN.status,
                kpi={k: STORE.kv_get(f"kpi:{k}") for k, _ in sim.SCHRITTE},
                kategorien=_kategorien(), pruefung=(STORE.kv_get("modell") or {}).get("pruefung"))


def _kategorien():
    basis = Runner.snap_get(0) or []
    out = {}
    for b in basis:
        k = KAT[b["kategorie"]]
        o = out.setdefault(b["kategorie"], dict(kategorie=b["kategorie"], anzahl=0, masse_kg=0, potenzial=k["potenzial"],
                                                verbindung=sim.VERBINDUNG[b["kategorie"]][0], loesbar=sim.VERBINDUNG[b["kategorie"]][1],
                                                verdeckt=k["verdeckt"]))
        o["anzahl"] += 1
        o["masse_kg"] += round(b["masse_kg"])
    return sorted(out.values(), key=lambda o: sim.REIHENFOLGE.index(o["kategorie"]) if o["kategorie"] in sim.REIHENFOLGE else 99)


def _modell_laden(f, quelle):
    if RUN.status["laeuft"]:
        RUN.abbrechen()   # neues Modell beendet eine laufende/angehaltene Simulation
    t0 = time.time()
    f.write(str(IFC))
    bauteile, meshes = ifc_io.extrahieren(f)
    if not bauteile:
        raise HTTPException(400, "Keine Bauteile mit Geometrie in der IFC-Datei gefunden.")
    p = RUN.param()
    # Modellprüfung: Außenanlagen (Straße, Parkplätze, Gelände) auf Wunsch ausschließen
    aussen = []
    if p.get("aussenanlagen_ausschliessen", True):
        sg = pruefung.site_guids(f)
        aussen = [b for b in bauteile if pruefung.ist_aussenanlage(b, sg)]
        if aussen and len(aussen) < len(bauteile):
            raus = {b["guid"] for b in aussen}
            bauteile = [b for b in bauteile if b["guid"] not in raus]
            meshes = {g: m for g, m in meshes.items() if g not in raus}
        else:
            aussen = []
    sim.planen(bauteile, p["start"])
    for b in bauteile:
        b.update(phase="geplant", status="geplant (aus IFC)", aktiv=True, zustand=100, lebenszyklus=1, daten={}, info={})
    MESH.write_text(json.dumps(meshes))
    for old in config.DATA_DIR.glob("stand_*.json"):
        old.unlink()
    STORE.reset()
    STORE.bauteile_setzen(bauteile)
    Runner.snap_set(0, bauteile)
    meta = dict(ifc_io.modell_info(f, quelle), bauteile=len(bauteile), dauer_s=round(time.time() - t0, 2),
                geladen=time.strftime("%Y-%m-%d %H:%M"))
    bericht = pruefung.pruefen(f, bauteile, aussen)
    meta["pruefung"] = dict(hoch=bericht["hoch"], mittel=bericht["mittel"], info=bericht["info"], ausgeschlossen=len(aussen))
    STORE.kv_set("modell", meta)
    STORE.kv_set("param", p)
    STORE.kv_set("stand", 0)
    STORE.kv_set("vergleich", None)
    STORE.kv_set("pruefung", bericht)
    STORE.kv_set("ausgeschlossen", [dict(guid=b["guid"], name=b.get("name")) for b in aussen])
    STORE.publish(dict(typ="modell", modell=meta))
    return meta


@app.get("/api/modell/pruefung")
def modell_pruefung():
    return STORE.kv_get("pruefung")


@app.post("/api/modell/zuordnung")
async def modell_zuordnung(req: Request):
    """Bauteile einer IFC-Klasse mit einem Material von Hand einer Kategorie zuordnen; die Simulation beginnt danach neu."""
    body = await req.json()
    kl, mat, kat = body.get("klasse"), body.get("material") or "unbekannt", body.get("kategorie")
    if kat not in KAT:
        raise HTTPException(400, f"Unbekannte Kategorie: {kat}")
    basis = Runner.snap_get(0)
    if not basis:
        raise HTTPException(409, "Kein Modell geladen")
    if RUN.status["laeuft"]:
        RUN.abbrechen()
    n = 0
    for b in basis:
        if b.get("ifc_klasse") == kl and (b.get("material") or "unbekannt") == mat:
            b["kategorie"], b["zuordnung"] = kat, "manuell"
            n += 1
    if not n:
        raise HTTPException(404, "Keine passenden Bauteile gefunden")
    p = RUN.param()
    sim.planen(basis, p["start"])
    for b in basis:
        b.update(phase="geplant", status="geplant (aus IFC)", aktiv=True, zustand=100, lebenszyklus=1, daten={}, info={})
    meta, aus = STORE.kv_get("modell") or {}, STORE.kv_get("ausgeschlossen") or []
    alt = STORE.kv_get("pruefung") or {}
    for old in config.DATA_DIR.glob("stand_*.json"):
        old.unlink()
    STORE.reset()
    STORE.bauteile_setzen(basis)
    Runner.snap_set(0, basis)
    bericht = pruefung.pruefen(None, basis, aus)
    bericht["schema"] = alt.get("schema")
    meta["pruefung"] = dict(hoch=bericht["hoch"], mittel=bericht["mittel"], info=bericht["info"], ausgeschlossen=len(aus))
    STORE.kv_set("modell", meta)
    STORE.kv_set("param", p)
    STORE.kv_set("stand", 0)
    STORE.kv_set("vergleich", None)
    STORE.kv_set("pruefung", bericht)
    STORE.kv_set("ausgeschlossen", aus)
    STORE.publish(dict(typ="modell", modell=meta))
    return dict(geaendert=n, kategorie=kat, pruefung=meta["pruefung"])


@app.post("/api/modell/demo")
def modell_demo():
    return _modell_laden(ifc_io.build_demo(), "Demo-Haus")


@app.post("/api/modell/upload")
async def modell_upload(datei: UploadFile = File(...)):
    if not datei.filename.lower().endswith(".ifc"):
        raise HTTPException(400, "Bitte eine .ifc-Datei hochladen.")
    tmp = config.DATA_DIR / "upload.ifc"
    with tmp.open("wb") as fh:
        shutil.copyfileobj(datei.file, fh)
    import ifcopenshell
    try:
        f = ifcopenshell.open(str(tmp))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"IFC konnte nicht gelesen werden: {e}")
    return await asyncio.to_thread(_modell_laden, f, datei.filename)


@app.get("/api/modell/geometrie")
def geometrie():
    if not MESH.exists():
        raise HTTPException(404, "Kein Modell")
    return FileResponse(MESH, media_type="application/json", headers={"Cache-Control": "no-store"})


@app.get("/api/bedarf")
def bedarf():
    return sim.bedarf(Runner.snap_get(0) or [])


# ====================================================================== Parameter / Simulation
@app.get("/api/param")
def param_get():
    return RUN.param()


@app.post("/api/param")
async def param_set(req: Request):
    body = await req.json()
    p = RUN.param()
    for k in sim.PARAM_DEFAULT:
        if k in body:
            p[k] = body[k]
    p["betrieb_jahre"] = max(1, min(80, int(p["betrieb_jahre"])))
    STORE.kv_set("param", p)
    if set(body) - {"tempo", "tempo_s", "ablauf"}:
        STORE.kv_set("vergleich", None)
    return p


@app.post("/api/sim/{schritt}")
def sim_start(schritt: str):
    if schritt == "gesamt":
        schritte = [k for k, _ in sim.SCHRITTE]
    elif schritt in sim.IDX:
        schritte = [schritt]
    else:
        raise HTTPException(404, "Unbekannter Schritt")
    try:
        RUN.starten(schritte)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return RUN.status


@app.post("/api/neustart")
def neustart():
    """Simulation auf Anfang setzen: Modell bleibt, alle simulierten Schritte, Ereignisse und Kennungen werden gelöscht."""
    _zuruecksetzen()
    return dict(ok=True)


def _zuruecksetzen(typ="neustart"):
    RUN.abbrechen()
    basis = Runner.snap_get(0)
    if not basis:
        raise HTTPException(409, "Kein Modell geladen")
    STORE.ereignisse_loeschen_ab(1)
    STORE.graph_loeschen_ab(1)
    STORE.kennungen_loeschen_ab(1)
    STORE.bauteile_setzen(basis)
    for k, _ in sim.SCHRITTE:
        STORE.kv_set(f"kpi:{k}", None)
    for f in config.DATA_DIR.glob("stand_*.json"):
        if f.name != "stand_0.json":
            f.unlink()
    STORE.kv_set("stand", 0)
    RUN.status.update(laeuft=False, schritt=None, bloecke=0, text="", simzeit=None, fehler=None, wartet=False, naechster=None,
                      angehalten=False, letzte_pause=None)
    from app.stores.base import live_status
    STORE.publish(dict(typ=typ, variante=config.VARIANTE, bauteile=[live_status(b) for b in basis]))


@app.get("/api/variante")
def variante_lesen():
    return dict(variante=config.VARIANTE, varianten=config.VARIANTEN)


@app.post("/api/variante")
async def variante_setzen(req: Request):
    """Kennzeichnung umschalten (QR-Code / TipToi online / TipToi offline). Modell und Einstellungen bleiben,
    die Simulation beginnt mit der neuen Kennzeichnung von vorn."""
    body = await req.json()
    v = (body.get("variante") or "").strip().lower()
    if v not in config.VARIANTEN:
        raise HTTPException(400, f"Unbekannte Variante: {v}")
    if v != config.VARIANTE:
        RUN.abbrechen()
        config.set_variante(v)
        RUN.variante = v
        _zuruecksetzen("variante")
    return dict(ok=True, variante=config.VARIANTE, v=config.VARIANTEN[config.VARIANTE])


@app.post("/api/sim-stopp")
def sim_stopp():
    """Anhalten – die Simulation bleibt genau an dieser Stelle stehen und kann fortgesetzt werden."""
    RUN.anhalten()
    return RUN.status


@app.post("/api/sim-fortsetzen")
def sim_fortsetzen():
    RUN.fortsetzen()
    return RUN.status


@app.post("/api/sim-abbrechen")
def sim_abbrechen():
    RUN.abbrechen()
    return RUN.status


@app.post("/api/sim-weiter")
def sim_weiter():
    """Nach der Pause den nächsten Schritt ausführen."""
    RUN.weiter.set()
    return RUN.status


@app.get("/api/bericht/{schritt}")
def bericht(schritt: str):
    """Was hat dieser Schritt verändert? Vergleich Stand vorher/nachher."""
    if schritt not in sim.IDX:
        raise HTTPException(404)
    idx = sim.IDX[schritt]
    vor, nach = Runner.snap_get(idx - 1), Runner.snap_get(idx)
    if not nach:
        raise HTTPException(409, "Schritt noch nicht simuliert")
    alt = {b["id"]: b for b in vor or []}
    neu = [b for b in nach if b["id"] not in alt]
    geaendert, phasen = [], {}
    for b in nach:
        a = alt.get(b["id"])
        if a and a.get("phase") != b.get("phase"):
            geaendert.append(b)
            key = f"{a.get('phase')} → {b.get('phase')}"
            phasen[key] = phasen.get(key, 0) + 1
    evs = STORE.ereignisse(schritt=schritt)
    typen = {}
    for e in evs:
        typen[e["typ"]] = typen.get(e["typ"], 0) + 1
    kenn = [k for b in nach for k in STORE.kennungen_von(b["id"]) if k.get("schritt_idx") == idx and k.get("gueltig")]
    gruppen = {}
    if schritt == "produktion":
        for b in nach:
            w = (b.get("daten") or {}).get("produktion", {}).get("werk", "?")
            g = gruppen.setdefault(w, dict(anzahl=0, masse_kg=0, ids=[]))
            g["anzahl"] += 1; g["masse_kg"] += b["masse_kg"]; g["ids"].append(b["id"])
    prozess = None
    if schritt == "produktion":
        mit = [b for b in nach if (b.get("daten") or {}).get("produktion", {}).get("prozess")]
        prozess = dict(gesamt=len(mit), abweichend=[dict(id=b["id"], kurz=b["daten"]["produktion"]["prozess"]["kurz"]) for b in mit
                                                     if not b["daten"]["produktion"]["prozess"]["ok"]])
    kurz = lambda b: dict(id=b["id"], name=b.get("name"), kategorie=b.get("kategorie"), phase=b.get("phase"), status=b.get("status"))
    return dict(schritt=schritt, titel=sim.TITEL[schritt], idx=idx, kpi=STORE.kv_get(f"kpi:{schritt}"),
                prozess=prozess, neu=[kurz(b) for b in neu], geaendert=[kurz(b) for b in geaendert][:400], phasenwechsel=phasen, ereignisse=len(evs),
                ereignistypen=typen, neue_kennungen=len(kenn), werke={w: dict(g, masse_kg=round(g["masse_kg"])) for w, g in gruppen.items()},
                naechster=sim.SCHRITTE[idx][0] if idx < len(sim.SCHRITTE) else None,
                naechster_titel=sim.SCHRITTE[idx][1] if idx < len(sim.SCHRITTE) else None)


@app.get("/api/rollen")
def rollen_matrix():
    from app import rollen
    return rollen.matrix()


@app.get("/api/scanansicht")
def scanansicht(bauteil_id: str, rolle: str, stand: int | None = None, online: int = 1):
    """Was sieht Rolle X, wenn sie das Bauteil im Stand nach Schritt n scannt?"""
    from app import rollen
    if rolle not in rollen.ROLLEN:
        raise HTTPException(404, "Rolle unbekannt")
    aktuell = STORE.kv_get("stand", 0)
    stand = aktuell if stand is None else max(0, min(int(stand), aktuell))
    snap = {b["id"]: b for b in Runner.snap_get(stand) or []}
    b = snap.get(bauteil_id)
    if not b:
        raise HTTPException(404, "Bauteil gibt es in diesem Stand nicht")
    return rollen.ansicht(b, rolle, stand, bool(online), config.VARIANTE, STORE.ereignisse(bauteil_id=bauteil_id))


@app.get("/api/sim-status")
def sim_status():
    return dict(RUN.status, stand=STORE.kv_get("stand", -1))


@app.get("/api/vergleich")
def vergleich():
    v = STORE.kv_get("vergleich")
    if not v:
        v = sim.vergleich(Runner.snap_get(0) or [], RUN.param())
        STORE.kv_set("vergleich", v)
    return v


# ====================================================================== Zwilling / Bauteile
@app.get("/api/live")
def live_alle():
    return STORE.live_alle()


@app.get("/api/bauteile")
def bauteile():
    return [dict(id=b["id"], guid=b.get("guid"), name=b.get("name"), kategorie=b.get("kategorie"), phase=b.get("phase"),
                 status=b.get("status"), aktiv=b.get("aktiv", True), lebenszyklus=b.get("lebenszyklus", 1),
                 kennung=(b.get("kennung") or {}).get("code"), nachfolger=b.get("nachfolger"), vorgaenger=b.get("vorgaenger"))
            for b in STORE.bauteile()]


@app.get("/api/guid/{guid}")
def nach_guid(guid: str):
    kand = [b for b in STORE.bauteile() if b.get("guid") == guid and b.get("lebenszyklus", 1) == 1]
    if not kand:
        raise HTTPException(404, "Kein Bauteil zu dieser GUID")
    aktiv = [b for b in kand if b.get("aktiv", True)]
    return dict(id=(aktiv or kand)[-1]["id"], alle=[b["id"] for b in kand])


PO_LABEL = {"id": "Bauteil", "name": "Bezeichnung", "kategorie": "Kategorie", "material": "Material", "masse_kg": "Masse kg", "werk": "Werk",
            "charge": "Charge", "pd": "Produziert", "co2": "CO₂ kg", "pk": "Prozess", "pr": "Prüfung", "dop": "Leistungserklärung",
            "ls": "Lieferschein", "eb": "Eingebaut", "gew": "Gewerk", "vb": "Verbindung", "pos": "Position (GUID)", "zst": "Zustand %",
            "lw": "Letzte Wartung", "sch": "Schäden", "vw": "Verwertung"}


def _pc_breite(k):
    """Punktraster offline: je Zone mind. 8 Zellen breit, damit der Lesestift (10×10-Fenster) eine ganze 6×6-Kachel sieht."""
    if k.get("variante") == "punktoffline":
        return max(24, 8 * len(k.get("zonen") or [1]))
    return 24


def _kennbild(b):
    k = b.get("kennung") or {}
    if not k:
        return None
    if k.get("variante") == "punktcode":
        return dict(art="punktcode", svg=kz.pc_svg(k["nr"], k["zonen"]), zonen=k["zonen"])
    if k.get("variante") == "punktoffline":
        zonen = k.get("zonen") or ["Werk"]
        return dict(art="punktcode", svg=kz.pc_svg(k["nr"], zonen, breite=_pc_breite(k)), zonen=zonen, offline=True, bytes=k.get("bytes", 0),
                    kapazitaet=k.get("kapazitaet"), voll=k.get("voll", 0))
    svg, ver, n = kz.qr_svg(k["url"])
    return dict(art="qr", svg=svg, qr_version=ver, bytes=n, url=k["url"])


@app.get("/api/bauteil/{bid}")
def bauteil(bid: str):
    b = STORE.bauteil(bid)
    if not b:
        raise HTTPException(404, "Bauteil unbekannt")
    out = dict(bauteil=b, ereignisse=STORE.ereignisse(bauteil_id=bid), kennungen=STORE.kennungen_von(bid),
               graph=STORE.graph(bid), bild=_kennbild(b))
    if b.get("vorgaenger"):
        out["vorgaenger_ereignisse"] = STORE.ereignisse(bauteil_id=b["vorgaenger"])
    return out


@app.get("/api/ereignisse")
def ereignisse(limit: int = 200, schritt: str | None = None):
    return STORE.ereignisse(schritt=schritt, limit=limit)


# ====================================================================== Kennzeichnung / Scan
@app.get("/api/aufloesen")
def aufloesen(code: str, offline: str | None = None):
    """Kennung → Bauteil. code: GS1-Pfad (01/…/21/…) oder Punktcode (PC-…, online wie offline)."""
    code = code.strip().strip("/")
    if "://" in code:
        code = code.split("://", 1)[1].split("/", 1)[1]
    code = code.split("#")[0]
    if code.startswith("d/"):
        code = code[2:]
    if code.startswith("p/"):
        code = code[2:]
    k = STORE.kennung(code)
    if not k:
        raise HTTPException(404, f"Kennung {code} unbekannt")
    b = STORE.bauteil(k["bauteil_id"])
    aktuell = (b.get("kennung") or {}).get("code") if b else None
    hinweis = None
    if not k.get("gueltig", True):
        if b and b.get("nachfolger"):
            hinweis = f"Etikett nicht mehr gültig – Bauteil lebt weiter als {b['nachfolger']} (neue Kennung siehe dort)"
        elif aktuell and aktuell != code:
            hinweis = f"Veraltetes Etikett (Version {k.get('version')}). Aktuell: {aktuell}"
        else:
            hinweis = "Kennung ungültig (Bauteil ausgebaut/ersetzt)"
    return dict(kennung=k, hinweis=hinweis, bauteil=b, ereignisse=STORE.ereignisse(bauteil_id=k["bauteil_id"]))


@app.post("/api/punktcode/lesen")
async def punktcode_lesen(req: Request):
    body = await req.json()
    b = STORE.bauteil(body["bauteil_id"])
    if not b or (b.get("kennung") or {}).get("variante") not in ("punktcode", "punktoffline"):
        raise HTTPException(400, "Bauteil hat keinen Punktcode (erst Produktion simulieren).")
    k = b["kennung"]
    pts, rot = kz.pc_lesestift(k["nr"], max(1, len(k["zonen"])), float(body.get("x", 4)), float(body.get("y", 6)), breite=_pc_breite(k),
                               rauschen=float(body.get("rauschen", 0.05)), verlust=float(body.get("verlust", 0.05)))
    t = time.perf_counter()
    r = kz.pc_dekodieren(pts)
    r["ms"] = round((time.perf_counter() - t) * 1000, 1)
    r["kamera"] = [[round(x, 3), round(y, 3)] for x, y in pts]
    r["drehung_echt"] = rot
    if r["ok"]:
        code = kz.pc_code(r["nr"])
        kk = STORE.kennung(code)
        r["code"] = code
        r["bauteil_id"] = kk["bauteil_id"] if kk else None
        r["zone_name"] = k["zonen"][r["zone"] - 1] if 0 < r["zone"] <= len(k["zonen"]) else "?"
        bb = STORE.bauteil(r["bauteil_id"]) if r["bauteil_id"] else None
        r["zone_info"] = _zone_info(bb, r["zone"]) if bb else None
        if k.get("variante") == "punktoffline":
            zg = k.get("zonen_gedruckt") or []
            z = zg[r["zone"] - 1] if 0 < r["zone"] <= len(zg) else None
            if z:   # Offline-Inhalt dieser Zone: steht im Raster selbst, ohne Datenbank lesbar
                r["zone_info"] = {"Gedruckt": z["zeit"][:10], "Größe": f"{z['bytes']} Byte",
                                  **{PO_LABEL.get(kk, kk): (vv if vv is not None else "–") for kk, vv in z["daten"].items()}}
                r["offline"] = True
    return r


def _zone_info(b, zone):
    d = b.get("daten") or {}
    if zone == 1:
        return {"Bauteil": b["name"], "Kategorie": b["kategorie"], "Phase": b.get("phase"), "Zustand": f"{b.get('zustand', 100)} %"}
    if zone == 2:
        return {"Verbindung": d.get("einbau", {}).get("verbindung", "–"), "Einbau": (d.get("einbau", {}).get("datum") or "–")[:10],
                "Gewerk": d.get("einbau", {}).get("gewerk", "–"), "Wartungen": d.get("betrieb", {}).get("wartungen", "–")}
    return {"Charge": d.get("produktion", {}).get("charge", "–"), "Prüfung": d.get("produktion", {}).get("pruefung", "–"),
            "Leistungserklärung": d.get("produktion", {}).get("leistungserklaerung", "–"), "Inhaltsstoffe": d.get("produktion", {}).get("inhaltsstoffe", "–")}


@app.post("/api/uebergabe")
async def uebergabe(req: Request):
    """Was kommt beim nächsten Akteur an? (Kennung gelesen, mit/ohne Datenbank)"""
    body = await req.json()
    b = STORE.bauteil(body["bauteil_id"])
    if not b:
        raise HTTPException(404, "Bauteil unbekannt")
    schritt = body.get("schritt", "rueckbau")
    online = bool(body.get("online", True))
    wahr = sim.felder_vorhanden(b)
    if online:
        da, quelle = wahr, "Datenbank"
    elif config.VARIANTE == "punktoffline":
        da, quelle = wahr & set((b.get("kennung") or {}).get("felder", [])), "Punktraster (offline)"
    else:
        da, quelle = {"stamm.id", "stamm.kategorie"}, "nur Kennung (DB offline)"
    bed = [f for f in sim.BEDARF.get(schritt, []) if f in wahr]
    rows = []
    for f in bed:
        bereich, feld = f.split(".", 1)
        wert = b.get(feld) if bereich == "stamm" else (b.get("plan") or {}).get(feld) if bereich == "plan" else (b.get("daten") or {}).get(bereich, {}).get(feld)
        rows.append(dict(feld=f, vorhanden=f in da, wert=wert if f in da else None))
    voll = round(100 * sum(r["vorhanden"] for r in rows) / len(rows)) if rows else 100
    return dict(schritt=schritt, titel=sim.TITEL.get(schritt), quelle=quelle, online=online, felder=rows, vollstaendig=voll)


@app.get("/api/kennung-version")
def kennung_version(code: str):
    """Eine (auch ältere) Etikett-Version mit QR-Bild und dem Inhalt, der damals im Code stand."""
    k = STORE.kennung(code)
    if not k:
        raise HTTPException(404, "Kennung unbekannt")
    out = dict(kennung=k)
    if k.get("url"):
        out["svg"] = kz.qr_svg(k["url"])[0]
    b = STORE.bauteil(k["bauteil_id"])
    aktuell = (b or {}).get("kennung", {}).get("code")
    out["aktuell"] = aktuell
    return out


@app.get("/api/kennbild/{bid}")
def kennbild(bid: str):
    b = STORE.bauteil(bid)
    if not b:
        raise HTTPException(404)
    return _kennbild(b) or {}


# ====================================================================== Datenbank
@app.get("/api/db/statistik")
def db_statistik():
    return dict(systeme=STORE.statistik(), kette=STORE.kette_pruefen())


@app.get("/api/db/benchmark")
def db_benchmark():
    alle = STORE.bauteile()
    if not alle:
        return []
    mit_graph = next((b for b in alle if b.get("nachfolger")), alle[0])
    code = (mit_graph.get("kennung") or {}).get("code") or "-"
    return dict(bauteil=mit_graph["id"], code=code, abfragen=STORE.benchmark(mit_graph["id"], code))


# ====================================================================== Export
def _download(data, name):
    return Response(json.dumps(data, ensure_ascii=False, indent=1, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/export/zwilling.json")
def export_zwilling():
    return _download(dict(app=config.APP_NAME, variante=config.VARIANTE, datenbank=config.DB, exportiert=time.strftime("%Y-%m-%dT%H:%M:%S"),
                          modell=STORE.kv_get("modell"), param=RUN.param(), stand=STORE.kv_get("stand"),
                          kennzahlen={k: STORE.kv_get(f"kpi:{k}") for k, _ in sim.SCHRITTE},
                          bauteile=STORE.bauteile(), kennungen=[k for b in STORE.bauteile() for k in STORE.kennungen_von(b["id"])]),
                     f"zwilling_{config.APP_NAME}.json")


@app.get("/api/export/live.json")
def export_live():
    return _download(dict(zeit=time.strftime("%Y-%m-%dT%H:%M:%S"), stand=STORE.kv_get("stand"), sim=RUN.status,
                          bauteile=STORE.live_alle()), f"livestand_{config.APP_NAME}.json")


@app.get("/api/export/ereignisse.json")
def export_ereignisse():
    return _download(STORE.ereignisse(), f"ereignisse_{config.APP_NAME}.json")


@app.get("/api/export/epcis.json")
def export_epcis():
    bts = {b["id"]: b for b in STORE.bauteile()}
    evs = []
    for e in STORE.ereignisse():
        b = bts.get(e["bauteil_id"], {})
        k = b.get("kennung") or {}
        epc = k.get("url") or f"{config.BASE_URL}/p/{k.get('code', e['bauteil_id'])}"
        d = e["daten"] or {}
        evs.append({"type": "ObjectEvent", "eventTime": e["zeit"] + "+01:00", "eventTimeZoneOffset": "+01:00",
                    "action": "ADD" if d.get("bizStep") == "commissioning" else "OBSERVE", "epcList": [epc],
                    "bizStep": d.get("bizStep"), "disposition": d.get("disposition"),
                    "readPoint": {"id": f"urn:bk:ort:{(d.get('ort') or '').replace(' ', '_')}"},
                    "bk:ereignis": e["typ"], "bk:text": d.get("text"), "bk:akteur": d.get("akteur"),
                    "bk:lesung": d.get("lesung"), "bk:hash": e.get("hash"), "bk:prevHash": e.get("prev_hash")})
    doc = {"@context": ["https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld", {"bk": f"{config.BASE_URL}/ns#"}],
           "type": "EPCISDocument", "schemaVersion": "2.0", "creationDate": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "epcisBody": {"eventList": evs}}
    return _download(doc, f"epcis_{config.APP_NAME}.json")


@app.get("/api/export/bauteil/{bid}.json")
def export_bauteil(bid: str):
    return _download(bauteil(bid), f"{bid}.json")


@app.get("/api/export/bedarf.json")
def export_bedarf():
    return _download(sim.bedarf(Runner.snap_get(0) or []), "produktionsbedarf.json")


@app.get("/api/export/modell.ifc")
def export_ifc(modus: str = "bautenstand", stand: int | None = None):
    """IFC immer aus dem aktuellen Stand (oder einem gewählten Simulationsstand).
    modus=bautenstand: nur Bauteile, die zu diesem Zeitpunkt im Gebäude sind; modus=alle: alle Bauteile mit Status-Psets."""
    if not IFC.exists():
        raise HTTPException(404, "Kein Modell")
    aktuell = STORE.kv_get("stand", 0)
    if stand is None or stand >= aktuell:
        alle, stand = STORE.bauteile(), aktuell     # live – auch mitten in einem laufenden Schritt
    else:
        alle = Runner.snap_get(max(0, stand)) or []
    nach_guid = {}
    for b in alle:   # je GUID das aktuelle Exemplar aus Lebenszyklus 1 (Ersatzteile überschreiben Vorgänger)
        if b.get("lebenszyklus", 1) == 1 and b.get("guid"):
            if b["guid"] not in nach_guid or b.get("aktiv", True):
                nach_guid[b["guid"]] = b
    titel = "Planung" if stand == 0 else f"nach {sim.SCHRITTE[stand - 1][1]}"
    if stand == aktuell and RUN.status.get("laeuft") and not RUN.status.get("wartet") and RUN.status.get("schritt"):
        titel = f"während {sim.TITEL[RUN.status['schritt']]}"
    kopf = dict(Simulationsstand=titel, Simulationszeit=RUN.status.get("simzeit") or "", Modus=modus, Variante=config.VARIANTEN[config.VARIANTE]["titel"],
                Exportiert=time.strftime("%Y-%m-%dT%H:%M:%S"))
    out = config.DATA_DIR / f"export_{config.APP_NAME}.ifc"
    ifc_io.export(IFC, out, nach_guid, STORE.ereignis_anzahl(), nur_vorhanden=(modus == "bautenstand"), kopf=kopf)
    name = f"zwilling_{config.APP_NAME}_stand{stand}_{modus}.ifc"
    return FileResponse(out, media_type="application/x-step", filename=name, headers={"Cache-Control": "no-store"})


@app.get("/api/terminplan")
def terminplan():
    """Mitlaufender Terminplan: Soll aus der Planung, Ist aus den Ereignissen – je Gewerk, dazu Produktion (Werke) und Anlieferung."""
    alle = [b for b in STORE.bauteile() if b.get("lebenszyklus", 1) == 1 and b.get("plan")]
    zeilen = {}

    def zeile(key, gruppe, name):
        return zeilen.setdefault(key, dict(gruppe=gruppe, name=name, soll_von=None, soll_bis=None, ist_von=None, ist_bis=None, gesamt=0, fertig=0))

    def mm(z, a, b, von, bis):
        if von:
            z[a] = min(filter(None, [z[a], von]))
        if bis:
            z[b] = max(filter(None, [z[b], bis]))

    from datetime import datetime, timedelta
    for b in alle:
        if b.get("vorgaenger"):
            continue
        p = b["plan"]; d = b.get("daten") or {}
        h = sim.EINBAU_H.get(b["kategorie"], 4)
        soll_bis = sim.fmt(sim.arbeitszeit(datetime.fromisoformat(p["soll_einbau"]), h))
        z = zeile("g:" + p["gewerk"], "Einbau (Gewerke)", p["gewerk"])
        z["gesamt"] += 1
        mm(z, "soll_von", "soll_bis", p["soll_einbau"], soll_bis)
        e = d.get("einbau") or {}
        if e.get("datum"):
            z["fertig"] += 1
            mm(z, "ist_von", "ist_bis", e["datum"], sim.fmt(sim.arbeitszeit(datetime.fromisoformat(e["datum"]), h)))
        w = p.get("werk")
        zw = zeile("w:" + w, "Produktion (Werke)", w)
        zw["gesamt"] += 1
        mm(zw, "soll_von", "soll_bis", sim.fmt(datetime.fromisoformat(p["bedarf_termin"]) - timedelta(days=4)), p["bedarf_termin"])
        pr = d.get("produktion") or {}
        if pr.get("datum"):
            zw["fertig"] += 1
            mm(zw, "ist_von", "ist_bis", sim.fmt(datetime.fromisoformat(pr["datum"]) - timedelta(hours=pr.get("dauer_h", 4))), pr["datum"])
        zl = zeile("l:" + w, "Anlieferung", w)
        zl["gesamt"] += 1
        mm(zl, "soll_von", "soll_bis", p["bedarf_termin"], p["bedarf_termin"])
        lo = d.get("logistik") or {}
        if lo.get("ankunft"):
            zl["fertig"] += 1
            mm(zl, "ist_von", "ist_bis", lo["abfahrt"], lo["ankunft"])
    reihen = sorted(zeilen.values(), key=lambda z: (["Produktion (Werke)", "Anlieferung", "Einbau (Gewerke)"].index(z["gruppe"]), z["soll_von"] or ""))
    for z in reihen:
        z["status"] = "fertig" if z["fertig"] == z["gesamt"] else "läuft" if z["fertig"] else "offen"
    simzeit = RUN.status.get("simzeit") if RUN.status.get("schritt") in ("produktion", "logistik", "einbau") else None
    return dict(zeilen=reihen, simzeit=simzeit, stand=STORE.kv_get("stand", 0), laeuft=RUN.status.get("laeuft"))


# ====================================================================== Studien-Modus
from app.studie import Studie, SZENARIEN as _SZ, KENNZAHLEN as _KZ, VARIANTEN as _VAR
STUDIE = Studie()


@app.get("/api/studie/optionen")
def studie_optionen():
    return dict(szenarien=[dict(k=k, titel=t, gruppe=g) for k, (t, g, _) in _SZ.items()],
                kennzahlen=[dict(k=k, titel=t, einheit=e) for k, (t, e, _) in _KZ.items()], varianten=_VAR)


@app.post("/api/studie")
async def studie_start(req: Request):
    body = await req.json()
    basis = Runner.snap_get(0)
    if not basis:
        raise HTTPException(409, "Kein Modell geladen")
    try:
        STUDIE.starten(basis, RUN.param(), body.get("seeds", 10), body.get("szenarien") or list(_SZ))
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return STUDIE.status


@app.post("/api/studie/abbrechen")
def studie_abbrechen():
    STUDIE.abbruch = True
    return STUDIE.status


@app.get("/api/studie")
def studie_status():
    return dict(status=STUDIE.status, ergebnis=STUDIE.ergebnis)


def _csv(text, name):
    return Response("\ufeff" + text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/export/studie_laeufe.csv")
def studie_csv_laeufe():
    return _csv(STUDIE.csv_laeufe(), "studie_alle_laeufe.csv")


@app.get("/api/export/studie_zusammenfassung.csv")
def studie_csv_zus():
    return _csv(STUDIE.csv_zusammenfassung(), "studie_zusammenfassung.csv")


@app.get("/api/export/studie.json")
def studie_json():
    return _download(dict(ergebnis=STUDIE.ergebnis, laeufe=STUDIE.laeufe), "studie.json")


# ====================================================================== Live (SSE)
@app.get("/api/stream")
async def stream(req: Request):
    item = LIVE.add()

    async def gen():
        try:
            yield "retry: 2000\n\n"
            while True:
                if await req.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(item[1].get(), timeout=15)
                    yield f"data: {json.dumps(msg, ensure_ascii=False, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            LIVE.remove(item)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
