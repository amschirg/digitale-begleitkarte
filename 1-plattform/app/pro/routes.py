"""PRO – REST-Endpunkte und Seiten für Produktion live, Mängel, Abrechnung, Anforderungen."""
import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse

from app.auth import ROLES, STORE, User, current_user, require
from app.config import ROOT, settings
from app.pro.abrechnung import Abrechnung
from app.pro.anforderungen import Anforderungen
from app.pro.firmenabrechnung import FirmenAbrechnung
from app.pro.maengel import KATEGORIEN, SCHWERE, Maengel
from app.pro.produktion import ProduktionLive

router = APIRouter(tags=["PRO"])
P = None


def init(platform):
    global P
    P = platform
    P.prod_live = ProduktionLive(P)
    P.maengel = Maengel(P)
    P.abr = Abrechnung(P)
    P.anf = Anforderungen(P)
    P.fa = FirmenAbrechnung(P)
    P.reset_hooks += [P.prod_live.reset, P.maengel.reset, P.fa.reset]
    P.after_run_hooks.append(lambda: P.fa.autopilot())


def _err(exc):
    if isinstance(exc, PermissionError):
        raise HTTPException(403, str(exc))
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, (ValueError, RuntimeError, LookupError)) or type(exc).__name__.endswith("Error") and exc.__class__.__module__.startswith("app."):
        raise HTTPException(409, str(exc))
    raise exc


def _save_upload(f: UploadFile | None):
    if f is None or not f.filename:
        return None
    up = settings.data_dir / "uploads"
    up.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex}{(Path(f.filename).suffix or '.jpg').lower()[:5]}"
    with (up / name).open("wb") as fh:
        shutil.copyfileobj(f.file, fh)
    return f"/uploads/{name}"


# ------------------------------------------------------------------ Seiten
def _page(request, name):
    user = current_user(request)
    if user.is_guest:
        return RedirectResponse(f"/login?next={request.url.path}")
    return FileResponse(ROOT / "static" / "pro" / name)


@router.get("/pro/produktion")
def page_prod(request: Request):
    return _page(request, "produktion.html")


@router.get("/pro/maengel")
def page_maengel(request: Request):
    return _page(request, "maengel.html")


@router.get("/pro/abrechnung")
def page_abr(request: Request):
    return _page(request, "abrechnung.html")


@router.get("/pro/anforderungen")
def page_anf(request: Request):
    return _page(request, "anforderungen.html")


# ------------------------------------------------------------------ Produktion live
@router.get("/api/pro/produktion")
def prod_state(user: User = Depends(require())):
    if not (user.sees("fertigung") or user.sees("produkt")):
        raise HTTPException(403, "Keine Berechtigung für Produktionsdaten")
    s = P.prod_live.state()
    s["events"] = [e for e in P.db.q("SELECT seq, event_time, summary FROM events WHERE phase='fertigung' ORDER BY seq DESC LIMIT 25")]
    if not user.sees("fertigung"):
        s["kiln"] = []
    return s


@router.post("/api/pro/produktion/{what}")
async def prod_ctl(what: str, request: Request, user: User = Depends(require("fertigung", "simulation"))):
    try:
        if what == "start":
            if not P.db.get("model_info"):
                raise ValueError("Erst ein Modell laden")
            from app.web.actions import actor_of
            P.prod_live.start(actor_of(user) | {"quelle": "produktion-live"})
        elif what == "stop":
            P.prod_live.stop()
        elif what == "speed":
            P.prod_live.speed = max(0.2, min(8.0, float((await request.json()).get("speed", 1))))
        else:
            raise HTTPException(404)
    except Exception as exc:
        _err(exc)
    STORE.audit(user, f"produktion:{what}")
    return {"ok": True}


# ------------------------------------------------------------------ Mängel
@router.get("/api/pro/maengel")
def maengel_list(user: User = Depends(require())):
    rows = P.maengel.liste(user)
    for r in rows:
        r["aktionen"] = [{"status": s, "label": l} for s, l in P.maengel.erlaubte_wechsel(user, r)]
    return {"maengel": rows, "statistik": P.maengel.statistik(), "gewaehrleistung": P.maengel.gewaehrleistung(),
            "kategorien": KATEGORIEN, "schwere": SCHWERE, "darf_melden": user.can("maengel"),
            "firmen": STORE.q("SELECT id, name FROM orgs WHERE type NOT IN ('plattform','eigentuemer') ORDER BY name"),
            "waende": P.db.q("SELECT wall, wall_name, MAX(course)+1 schichten, MIN(storey) geschoss FROM elements WHERE section IS NOT NULL GROUP BY wall ORDER BY wall_name"),
            "bauteile": [{"guid": r["guid"], "name": r["wall_name"], "kind": r["kind"], "gewerk": r["wall"][3:], "geschoss": r["storey"]}
                         for r in P.db.q("SELECT guid, kind, wall, wall_name, storey FROM elements WHERE section IS NULL ORDER BY storey, wall, wall_name")],
            "gewerke": _gewerke_firmen()}


def _gewerke_firmen():
    """Gewerk → Montagefirma (Vorschlag für die zuständige Firma eines Mangels)."""
    try:
        from app.gewerke.catalog import GEWERKE
        out = {g["key"]: {"name": g["kurz"], "firma": g["montage_firma"]} for g in GEWERKE}
    except Exception:
        out = {}
    out.setdefault("mauerwerk", {"name": "Mauerwerk", "firma": "Bau Mustermann GmbH"})
    return out


@router.get("/api/pro/maengel/{mid}")
def maengel_get(mid: int, user: User = Depends(require())):
    r = P.maengel.get(mid)
    if not r or not P.maengel.can_see(user, r):
        raise HTTPException(404, "Mangel unbekannt")
    r["aktionen"] = [{"status": s, "label": l} for s, l in P.maengel.erlaubte_wechsel(user, r)]
    return r


@router.post("/api/pro/maengel")
async def maengel_create(kind: str = Form(...), key: str = Form(...), titel: str = Form(...), kategorie: str = Form("Sonstiges"),
                         schwere: str = Form("mittel"), beschreibung: str = Form(""), org_id: str = Form(""), frist: str = Form(""),
                         schicht: str = Form(""), position: str = Form(""), foto: UploadFile | None = File(None),
                         element: str = Form(""), pos: str = Form(""), ort_text: str = Form(""), geschoss: str = Form(""),
                         fotos: list[UploadFile] | None = File(None),
                         user: User = Depends(require("maengel"))):
    try:
        bilder = [u for u in [_save_upload(foto)] + [_save_upload(f) for f in (fotos or [])] if u]
        xyz = [float(x) for x in pos.split(",")] if pos.strip() else None
        if element:
            kind, key = "el", element
        elif kind == "wall" and schicht:
            from app.web.actions import _nearest_brick
            element = _nearest_brick(P, key, int(schicht) - 1, float(position or 0), any_built=True)["guid"]
            kind, key = "el", element
        return P.maengel.melden(user, kind, key, titel, kategorie, schwere, beschreibung, int(org_id) if org_id else None,
                                frist or None, bilder, pos=xyz, ort_text=ort_text, geschoss=geschoss or None)
    except Exception as exc:
        _err(exc)


@router.post("/api/pro/maengel/{mid}/status")
async def maengel_status(mid: int, status: str = Form(...), kommentar: str = Form(""), foto: UploadFile | None = File(None),
                         user: User = Depends(require())):
    try:
        return P.maengel.status(user, mid, status, kommentar, _save_upload(foto))
    except Exception as exc:
        _err(exc)


# ------------------------------------------------------------------ Abrechnung
@router.get("/api/pro/abrechnung")
def abr_state(basis: str = "geprueft", user: User = Depends(require("abrechnung", "abrechnung_pruefen"))):
    v = P.abr.vorschau(basis)
    return {**v, "meta": P.db.get("lv_meta"), "rechnungen": P.abr.rechnungen(),
            "darf_erstellen": user.can("abrechnung"), "darf_pruefen": user.can("abrechnung_pruefen")}


@router.post("/api/pro/lv/upload")
async def lv_upload(file: UploadFile = File(...), user: User = Depends(require("abrechnung"))):
    try:
        n = P.abr.import_lv(file.filename, await file.read())
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "lv:upload", file.filename, {"positionen": n})
    return {"ok": True, "positionen": n}


@router.post("/api/pro/lv/{pid}/regel")
async def lv_regel(pid: int, request: Request, user: User = Depends(require("abrechnung"))):
    b = await request.json()
    try:
        P.abr.set_regel(pid, b.get("art"), b.get("dicke_m"), b.get("kind"), b.get("manuell_prozent"))
    except Exception as exc:
        _err(exc)
    return {"ok": True}


@router.post("/api/pro/nachtrag")
async def nachtrag(request: Request, user: User = Depends(require("abrechnung"))):
    b = await request.json()
    try:
        pid = P.abr.nachtrag(b["kurztext"], float(b["menge"]), b["einheit"], float(b["ep"]), b.get("begruendung", ""), b.get("oz"))
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "nachtrag:angeboten", str(pid), b)
    return {"ok": True, "id": pid}


@router.post("/api/pro/nachtrag/{pid}/status")
async def nachtrag_status(pid: int, request: Request, user: User = Depends(require("abrechnung_pruefen", "admin"))):
    b = await request.json()
    try:
        P.abr.nachtrag_status(pid, b["status"])
    except Exception as exc:
        _err(exc)
    STORE.audit(user, f"nachtrag:{b['status']}", str(pid))
    return {"ok": True}


@router.post("/api/pro/rechnung")
async def rechnung(request: Request, user: User = Depends(require("abrechnung"))):
    b = await request.json()
    try:
        r = P.abr.erstellen(b.get("basis", "geprueft"), user)
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "rechnung:erstellt", str(r["nr"]), {"netto": r["netto"]})
    return r


@router.post("/api/pro/rechnung/{nr}/freigeben")
def rechnung_frei(nr: int, user: User = Depends(require("abrechnung_pruefen", "admin"))):
    P.abr.freigeben(nr)
    STORE.audit(user, "rechnung:freigegeben", str(nr))
    return {"ok": True}


@router.get("/api/pro/datei/{art}/{name}")
def datei(art: str, name: str, user: User = Depends(require("abrechnung", "abrechnung_pruefen", "dokumente"))):
    base = {"rechnung": P.abr.dir, "dokument": P.anf.dir}.get(art)
    if base is None:
        raise HTTPException(404)
    if art == "rechnung" and not (user.can("abrechnung") or user.can("abrechnung_pruefen")):
        raise HTTPException(403)
    f = base / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, filename=f.name)


# ------------------------------------------------------------------ Anforderungen
@router.get("/api/pro/anforderungen")
def anf_state(user: User = Depends(require("dokumente", "abrechnung"))):
    return {**P.anf.pruefen(), "dokumente": P.anf.dokumente(), "erzeugt": P.anf.erzeugte(), "darf": user.can("dokumente")}


@router.post("/api/pro/anforderungen/upload")
async def anf_upload(file: UploadFile = File(...), typ: str = Form("vertrag"), user: User = Depends(require("dokumente"))):
    try:
        r = P.anf.upload(file.filename, await file.read(), typ)
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "dokument:upload", file.filename, {"erkannt": [x["code"] for x in r["erkannt"]]})
    return r


@router.post("/api/pro/anforderungen/manuell")
async def anf_manuell(request: Request, user: User = Depends(require("dokumente"))):
    b = await request.json()
    P.anf.manuell(b.get("code") or "MANUELL", b["titel"], b.get("kategorie", "Vertrag"), b.get("parameter") or {})
    return {"ok": True}


@router.delete("/api/pro/anforderungen/{aid}")
def anf_del(aid: int, user: User = Depends(require("dokumente"))):
    P.anf.loeschen(aid)
    return {"ok": True}


@router.post("/api/pro/dokument/{art}")
def dok_erzeugen(art: str, user: User = Depends(require("dokumente"))):
    try:
        f = P.anf.erzeugen(art, user)
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "dokument:erzeugt", f)
    return {"ok": True, "datei": f}


# ------------------------------------------------------------------ v4: Abrechnung je Firma (Rechnungen + Nachträge)
def _rolle(user, v):
    r = set()
    if user.can("admin"):
        r |= {"an", "ag"}
    if user.get("org") == v["an"]:
        r.add("an")
    if user.get("org") == v["ag"] and (user.can("abrechnung") or user.can("abrechnung_pruefen") or user.can("gu")):
        r.add("ag")
    return r


@router.get("/api/fa/vertraege")
def fa_vertraege(basis: str = "geprueft", user: User = Depends(require())):
    alle = P.fa.uebersicht(basis)
    sicht = [dict(v, rolle=sorted(_rolle(user, v))) for v in alle if _rolle(user, v)]
    return {"vertraege": sicht, "auto": P.fa.auto_einstellung(), "darf_auto": user.can("admin") or user.can("gu"),
            "org": user.get("org"), "admin": user.can("admin"),
            "summe": {"vertrag": round(sum(v["vertragssumme"] for v in sicht), 2), "abgerechnet": round(sum(v["abgerechnet"] for v in sicht), 2)}}


@router.get("/api/fa/vertrag/{key}")
def fa_vertrag(key: str, basis: str = "geprueft", user: User = Depends(require())):
    try:
        v = P.fa.vertrag(key)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    rolle = _rolle(user, v)
    if not rolle:
        raise HTTPException(403, "Nur Auftragnehmer, Auftraggeber oder Administrator sehen diesen Vertrag.")
    pos = P.fa.positionen(v, basis)
    return {**v, "rolle": sorted(rolle), "vorschau": P.fa.vorschau(v, basis), "positionen": pos, "vorschlaege": P.fa.vorschlaege(v, pos),
            "nachtraege": P.fa.nachtraege(key), "rechnungen": P.fa.rechnungen(key), "busy": P.busy}


def _need(user, key, r):
    v = P.fa.vertrag(key)
    if r not in _rolle(user, v):
        raise HTTPException(403, "Nur " + (v["an"] if r == "an" else v["ag"]) + " darf das.")
    return v


@router.post("/api/fa/vertrag/{key}/rechnung")
async def fa_rechnung(key: str, request: Request, user: User = Depends(require())):
    b = await request.json()
    _need(user, key, "an")
    try:
        r = P.fa.erstellen(key, b.get("basis", "geprueft"), user.get("name"), b.get("art"))
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "fa:rechnung", r["nr"], {"netto": r["netto"]})
    return r


@router.post("/api/fa/vertrag/{key}/nachtrag")
async def fa_nachtrag(key: str, request: Request, user: User = Depends(require())):
    b = await request.json()
    _need(user, key, "an")
    try:
        if b.get("vorschlag"):
            r = P.fa.vorschlag_anbieten(key, b["vorschlag"], user.get("name"))
        else:
            r = P.fa.nachtrag(key, b["text"], float(str(b["menge"]).replace(",", ".")), b.get("einheit", "Stk"),
                              float(str(b["ep"]).replace(",", ".")), b.get("begruendung", ""), "manuell", None, user.get("name"))
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, f"Angabe fehlt oder ungültig: {exc}")
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "fa:nachtrag", r["nr"])
    return r


@router.post("/api/fa/nachtrag/{nid}/status")
async def fa_nt_status(nid: int, request: Request, user: User = Depends(require())):
    b = await request.json()
    n = P.db.one("SELECT * FROM fa_nachtraege WHERE id=?", (nid,))
    if not n:
        raise HTTPException(404)
    _need(user, n["vertrag"], "ag")
    try:
        P.fa.nachtrag_status(nid, b["status"], b.get("kommentar", ""))
    except Exception as exc:
        _err(exc)
    STORE.audit(user, f"fa:nachtrag:{b['status']}", n["nr"])
    return {"ok": True}


@router.post("/api/fa/rechnung/{rid}/status")
async def fa_re_status(rid: int, request: Request, user: User = Depends(require())):
    b = await request.json()
    r = P.db.one("SELECT * FROM fa_rechnungen WHERE id=?", (rid,))
    if not r:
        raise HTTPException(404)
    _need(user, r["vertrag"], "ag")
    try:
        P.fa.rechnung_status(rid, b["status"], b.get("kommentar", ""))
    except Exception as exc:
        _err(exc)
    STORE.audit(user, f"fa:rechnung:{b['status']}", r["nr"])
    return {"ok": True}


@router.post("/api/fa/auto")
async def fa_auto(request: Request, user: User = Depends(require())):
    b = await request.json()
    if b.get("jetzt"):
        firma = None if (user.can("admin") or user.can("gu")) else user.get("org")
        r = P.fa.autopilot(force=True, nur_firma=firma, von=user.get("name"))
        STORE.audit(user, "fa:alles_abrechnen", firma or "alle", r)
        return r
    if not (user.can("admin") or user.can("gu")):
        raise HTTPException(403, "Nur Administrator oder Generalunternehmer")
    P.db.set("fa_auto", {"rechnungen": bool(b.get("rechnungen")), "nachtraege": bool(b.get("nachtraege"))})
    return {"ok": True}


@router.get("/api/fa/datei/{name}")
def fa_datei(name: str, user: User = Depends(require())):
    r = P.db.one("SELECT vertrag FROM fa_rechnungen WHERE dateien LIKE ?", (f"%{name}%",))
    if not r or "/" in name or ".." in name:
        raise HTTPException(404)
    try:
        _need(user, r["vertrag"], "an")
    except HTTPException:
        _need(user, r["vertrag"], "ag")
    return FileResponse(P.fa.dir / name, filename=name)
