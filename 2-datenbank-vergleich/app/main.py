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

from app import config, ifc_io, sim
from app import kennzeichnung as kz
from app.kategorien import KAT
from app.runner import Live, Runner

STATIC = Path(__file__).resolve().parent.parent / "static"
IFC = config.DATA_DIR / "modell.ifc"
MESH = config.DATA_DIR / "geometrie.json"

AUSWAHL = config.DATA_DIR / "auswahl.json"      # zuletzt gewählte Kennzeichnung + Datenbank (bleibt über Neustarts)
STORES = {}


def _store_fuer(db):
    """Je Datenbankart eine Verbindung – wird beim ersten Umschalten aufgebaut."""
    if db not in STORES:
        if db == "postgres":
            from app.stores.postgres import PostgresStore
            STORES[db] = PostgresStore()
        else:
            from app.stores.polyglot import PolyglotStore
            STORES[db] = PolyglotStore()
        STORES[db].listen(LIVE)
    return STORES[db]


def _auswahl_speichern():
    AUSWAHL.write_text(json.dumps(dict(variante=config.VARIANTE, db=config.DB)))

app = FastAPI(title="Kreislauf-Begleitkarte")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
STORE = None
RUN = None
LIVE = Live()


@app.on_event("startup")
def _start():
    global STORE, RUN
    try:
        a = json.loads(AUSWAHL.read_text())
        config.set_variante(a.get("variante", config.VARIANTE))
        config.set_db(a.get("db", config.DB))
    except Exception:  # noqa: BLE001
        pass
    STORE = _store_fuer(config.DB)
    RUN = Runner(STORE, config.VARIANTE)
    if STORE.kv_get("stand", -1) < 0 or not IFC.exists() or not Runner.snap_get(0):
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
                kategorien=_kategorien())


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
        raise HTTPException(409, "Simulation läuft – bitte erst stoppen.")
    t0 = time.time()
    f.write(str(IFC))
    bauteile, meshes = ifc_io.extrahieren(f)
    if not bauteile:
        raise HTTPException(400, "Keine Bauteile mit Geometrie in der IFC-Datei gefunden.")
    p = RUN.param()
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
    STORE.kv_set("modell", meta)
    STORE.kv_set("param", p)
    STORE.kv_set("stand", 0)
    STORE.kv_set("vergleich", None)
    STORE.publish(dict(typ="modell", modell=meta))
    return meta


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


def _anhalten_und_warten():
    RUN.stop = True
    for _ in range(300):
        if not RUN.status["laeuft"]:
            return
        time.sleep(0.05)


def _auf_anfang(store):
    """Simulation auf Anfang: Modell (Stand 0) bleibt, alles Simulierte wird gelöscht."""
    basis = Runner.snap_get(0)
    if not basis:
        raise HTTPException(409, "Kein Modell geladen")
    store.ereignisse_loeschen_ab(1)
    store.graph_loeschen_ab(1)
    store.kennungen_loeschen_ab(1)
    store.bauteile_setzen(basis)
    for k, _ in sim.SCHRITTE:
        store.kv_set(f"kpi:{k}", None)
    for f in config.DATA_DIR.glob("stand_*.json"):
        if f.name != "stand_0.json":
            f.unlink()
    store.kv_set("stand", 0)
    store.kv_set("vergleich", None)
    RUN.status.update(laeuft=False, schritt=None, bloecke=0, text="", simzeit=None, fehler=None)


@app.post("/api/auswahl")
async def auswahl(req: Request):
    """Kennzeichnung (QR-Code / TipToi online / TipToi offline) und Datenbank (PostgreSQL / MongoDB + Neo4j + Redis)
    umschalten. Modell und Einstellungen bleiben, die Simulation beginnt mit der neuen Auswahl von vorn."""
    global STORE
    body = await req.json()
    v = body.get("variante") or config.VARIANTE
    d = body.get("db") or config.DB
    if v not in config.VARIANTEN or d not in config.DBS:
        raise HTTPException(400, "Unbekannte Auswahl")
    if v == config.VARIANTE and d == config.DB:
        return info()
    _anhalten_und_warten()
    alt = STORE
    if d != config.DB:
        try:
            neu = _store_fuer(d)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, f"Datenbank nicht erreichbar: {e}")
        neu.reset()
        for k in ("modell", "param"):
            neu.kv_set(k, alt.kv_get(k))
        STORE = neu
        RUN.store = neu
    config.set_variante(v)
    config.set_db(d)
    RUN.variante = v
    _auf_anfang(STORE)
    _auswahl_speichern()
    STORE.publish(dict(typ="auswahl", variante=v, db=d))
    return info()


@app.post("/api/sim-stopp")
def sim_stopp():
    RUN.stop = True
    return RUN.status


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


def _kennbild(b):
    k = b.get("kennung") or {}
    if not k:
        return None
    if k.get("variante") == "punktcode":
        return dict(art="punktcode", svg=kz.pc_svg(k["nr"], k["zonen"]), zonen=k["zonen"])
    if k.get("variante") == "punktoffline":
        zonen = k.get("zonen") or ["Werk"]
        return dict(art="punktoffline", svg=kz.pc_svg(k["nr"], zonen), zonen=zonen, zonen_gedruckt=k.get("zonen_gedruckt", []),
                    bytes=k.get("bytes", 0), kapazitaet=k.get("kapazitaet", sim.PO_KAPAZITAET_B), voll=k.get("voll", 0))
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
    """Kennung → Bauteil. code: GS1-Pfad (01/…/21/…), dynamischer Code (BT-0001/v3) oder Punktcode (PC-…)."""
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
    k = dict(b["kennung"])
    k["zonen"] = k.get("zonen") or ["Werk"]
    pts, rot = kz.pc_lesestift(k["nr"], len(k["zonen"]), float(body.get("x", 4)), float(body.get("y", 6)),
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
        if k.get("variante") == "punktoffline":      # TipToi offline: Inhalt der Zone steht im Raster selbst
            zg = k.get("zonen_gedruckt") or []
            if 0 < r["zone"] <= len(zg):
                r["zone_info"] = {"(gedruckt)": f"{zg[r['zone'] - 1]['zeit'][:10]} · {sim.TITEL[zg[r['zone'] - 1]['schritt']]}",
                                  **{kk: str(vv) for kk, vv in zg[r["zone"] - 1]["daten"].items()}}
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
def export_ifc():
    if not IFC.exists():
        raise HTTPException(404, "Kein Modell")
    out = config.DATA_DIR / f"export_{config.APP_NAME}.ifc"
    alle = STORE.bauteile()
    nach_guid = {}
    for b in alle:   # je GUID das aktuelle Exemplar aus Lebenszyklus 1 (Ersatzteile überschreiben Vorgänger)
        if b.get("lebenszyklus", 1) == 1 and b.get("guid"):
            if b["guid"] not in nach_guid or b.get("aktiv", True):
                nach_guid[b["guid"]] = b
    n = ifc_io.export(IFC, out, nach_guid, STORE.ereignis_anzahl())
    return FileResponse(out, media_type="application/x-step", filename=f"zwilling_{config.APP_NAME}.ifc",
                        headers={"X-Bauteile": str(n)})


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
