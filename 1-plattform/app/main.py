"""Begleitkarte-Prototyp – Web-Server (FastAPI).

Start:  uvicorn app.main:app --reload    ->  http://localhost:8000   (Dashboard)
                                              http://localhost:8000/scan (Scanner-App fürs Handy)
"""
import json
import shutil
import urllib.parse
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.auth import COOKIE, DEMO_NAMES, GUEST, ORG_TYPES, ROLES, STORE, User, current_user, hash_pw, require
from app.auth import account as account_routes
from app.auth.visibility import strip_event, visible_event
from app.bau.service import BauError
from app.config import ROOT, settings
from app.core import kennung, qr
from app.robots import api as robot_api
from app.sim.platform import STATUS_CODES, Platform
from app.web import actions as actmod
from app.web import card as cardmod
from app.web import labels

app = FastAPI(title="Digitale Begleitkarte PRO – Prototyp", version="3.0")
P = Platform()
robot_api.P = P
app.include_router(robot_api.router)
app.include_router(account_routes.router)
from app.web import firmen as firmen_routes   # noqa: E402
firmen_routes.P = P
app.include_router(firmen_routes.router)
from app.gewerke import routes as gewerke_routes   # noqa: E402  (v4: Gewerke, Außenbedingungen, GU, Objektüberwachung)
from app.pro import routes as pro_routes   # noqa: E402  (PRO-Module: Produktion live, Mängel, Abrechnung, Anforderungen)
pro_routes.init(P)
app.include_router(pro_routes.router)
EXPORT = settings.data_dir / "export"
UPLOADS = settings.data_dir / "uploads"
EXPORT.mkdir(exist_ok=True)
UPLOADS.mkdir(exist_ok=True)


@app.on_event("startup")
def _startup():
    robot_api.start_mqtt()


def _err(exc):
    if isinstance(exc, (BauError, RuntimeError, ValueError)):
        raise HTTPException(409, str(exc))
    if isinstance(exc, PermissionError):
        raise HTTPException(403, str(exc))
    if isinstance(exc, cardmod.Forbidden):
        raise HTTPException(403, str(exc))
    raise exc


# ===================================================================== Anmeldung
@app.post("/api/login")
async def login(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = dict(await request.form())
    from app.auth.account import client_ip, rate_limit
    rate_limit("login", client_ip(request), 30, 600)
    tok, user, grund = STORE.login(body.get("username", "").strip(), body.get("password", ""), request.headers.get("user-agent", ""))
    if not tok:
        STORE.audit(GUEST, "login_fehlgeschlagen", body.get("username", ""), grund)
        raise HTTPException(403 if grund in ("unbestaetigt", "wartet") else 401, {
            "falsch": "Benutzername/E-Mail oder Passwort falsch",
            "gesperrt_zeit": "Zu viele Fehlversuche – das Konto ist für 15 Minuten gesperrt.",
            "unbestaetigt": "Bitte zuerst die E-Mail-Adresse bestätigen (Link in der E-Mail).",
            "wartet": "Dein Konto ist bestätigt und wartet auf die Freigabe durch den Administrator.",
            "deaktiviert": "Dieses Konto ist deaktiviert."}[grund])
    STORE.audit(user, "login", "", request.headers.get("user-agent", "")[:80])
    resp = JSONResponse({"ok": True, "user": user.public(), "token": tok})
    resp.set_cookie(COOKIE, tok, httponly=True, samesite="lax", max_age=12 * 3600)
    return resp


@app.post("/api/logout")
def logout(request: Request, user: User = Depends(current_user)):
    STORE.logout(request.cookies.get(COOKIE))
    STORE.audit(user, "logout")
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"user": user.public(), "mode": P.mode(), "edition": "pro" if (ROOT / "app" / "pro").exists() else "basis",
            "demo_logins": STORE.setting("demo_logins", True),
            "demo_accounts": [{"username": u["username"], "role": ROLES[u["role"]]["label"], "org": u["org"]}
                              for u in STORE.q("SELECT u.username, u.role, o.name org FROM users u LEFT JOIN orgs o ON o.id=u.org_id "
                                               f"WHERE u.active=1 AND u.username IN ({','.join('?' * len(DEMO_NAMES))}) ORDER BY u.id",
                                               DEMO_NAMES)] if STORE.setting("demo_logins", True) else []}


@app.post("/api/me/password")
async def change_password(request: Request, user: User = Depends(require())):
    b = await request.json()
    fehler = account_routes.pw_policy(b.get("neu", ""), user.get("email"), user.get("name"))
    if fehler:
        raise HTTPException(400, fehler)
    if not STORE.change_password(user["id"], b.get("alt", ""), b["neu"]):
        raise HTTPException(403, "Bisheriges Passwort falsch")
    STORE.audit(user, "passwort_geaendert")
    return {"ok": True}


@app.get("/login")
def login_page():
    return FileResponse(ROOT / "static" / "login.html")


# ===================================================================== Administration
@app.get("/api/admin/overview")
def admin_overview(user: User = Depends(require("admin"))):
    users = STORE.q("SELECT u.id, u.username, u.name, u.email, u.email_verified, u.provider, u.status, u.last_login, u.role, u.active, "
                    "u.created, u.org_id, o.name org FROM users u LEFT JOIN orgs o ON o.id=u.org_id "
                    "WHERE coalesce(u.status,'aktiv') NOT IN ('wartet','geloescht') ORDER BY o.name, u.username")
    return {"orgs": STORE.q("SELECT * FROM orgs ORDER BY name"), "users": users, "robots": STORE.robots(),
            "roles": {k: {"label": v["label"], "scopes": v["scopes"], "perms": v["perms"], "org_types": v["org_types"]} for k, v in ROLES.items() if k != "gast"},
            "org_types": ORG_TYPES, "mode": P.mode(), "demo_logins": STORE.setting("demo_logins", True),
            "auth": account_routes.auth_config()}


@app.post("/api/admin/org")
async def admin_org(request: Request, user: User = Depends(require("admin"))):
    b = await request.json()
    if b.get("id"):
        STORE.x("UPDATE orgs SET name=?, type=? WHERE id=?", (b["name"], b["type"], b["id"]))
    else:
        STORE.x("INSERT INTO orgs(name,type) VALUES(?,?)", (b["name"], b["type"]))
    STORE.audit(user, "admin:firma", b["name"], b)
    return {"ok": True}


@app.post("/api/admin/user")
async def admin_user(request: Request, user: User = Depends(require("admin"))):
    b = await request.json()
    if b.get("role") not in ROLES or b["role"] == "gast":
        raise HTTPException(400, "Unbekannte Rolle")
    if b.get("id"):
        admins = STORE.active_admins()
        if b["id"] in admins and len(admins) == 1 and (b["role"] != "admin" or not int(b.get("active", 1))):
            raise HTTPException(409, "Das ist der letzte aktive Administrator – erst einen weiteren Administrator anlegen.")
        STORE.x("UPDATE users SET name=?, org_id=?, role=?, active=? WHERE id=?",
                (b["name"], b["org_id"], b["role"], int(b.get("active", 1)), b["id"]))
        if "email" in b:
            em = (b.get("email") or "").strip().lower() or None
            if em and STORE.one("SELECT 1 FROM users WHERE lower(email)=? AND id!=?", (em, b["id"])):
                raise HTTPException(409, "Diese E-Mail-Adresse gehört schon zu einem anderen Konto")
            STORE.x("UPDATE users SET email=? WHERE id=?", (em, b["id"]))
        if b.get("password"):
            STORE.x("UPDATE users SET pw=? WHERE id=?", (hash_pw(b["password"]), b["id"]))
            STORE.x("DELETE FROM sessions WHERE user_id=?", (b["id"],))
    else:
        if not b.get("username") or not b.get("password"):
            raise HTTPException(400, "Benutzername und Passwort angeben")
        try:
            STORE.x("INSERT INTO users(username,name,org_id,role,pw,active,created,email) VALUES(?,?,?,?,?,1,datetime('now'),?)",
                    (b["username"], b["name"], b["org_id"], b["role"], hash_pw(b["password"]), (b.get("email") or "").strip().lower() or None))
        except Exception:
            raise HTTPException(409, "Benutzername existiert bereits")
    STORE.audit(user, "admin:benutzer", b.get("username") or str(b.get("id")), {k: v for k, v in b.items() if k != "password"})
    return {"ok": True}


@app.post("/api/admin/robot")
async def admin_robot(request: Request, user: User = Depends(require("admin", "roboter"))):
    b = await request.json()
    import secrets
    if b.get("new"):
        STORE.x("INSERT INTO robots VALUES(?,?,?,?,?,?,?,?)", (b["id"], b.get("name") or b["id"], b.get("org_id"), "sim",
                                                             secrets.token_urlsafe(18), None, "bereit", "{}"))
    if "mode" in b:
        STORE.x("UPDATE robots SET mode=? WHERE id=?", (b["mode"], b["id"]))
    if b.get("new_token"):
        STORE.x("UPDATE robots SET token=? WHERE id=?", (secrets.token_urlsafe(18), b["id"]))
    STORE.audit(user, "admin:roboter", b["id"], b)
    return {"ok": True, "robots": STORE.robots()}


@app.post("/api/admin/settings")
async def admin_settings(request: Request, user: User = Depends(require("admin", "simulation"))):
    b = await request.json()
    if "mode" in b:
        if b["mode"] not in ("simulation", "live"):
            raise HTTPException(400)
        STORE.set_setting("mode", b["mode"])
    if "demo_logins" in b and user.can("admin"):
        STORE.set_setting("demo_logins", bool(b["demo_logins"]))
    STORE.audit(user, "einstellung", "", b)
    return {"ok": True, "mode": P.mode()}


@app.get("/api/admin/audit")
def admin_audit(limit: int = 300, user: User = Depends(require("admin"))):
    return STORE.q("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))


@app.get("/api/robots")
def robots(user: User = Depends(require("dashboard", "roboter"))):
    rs = STORE.robots()
    if not user.can("admin") and not user.can("roboter"):
        for r in rs:
            r.pop("token", None)
    return rs


# ===================================================================== Modell / Zwilling
@app.post("/api/model/demo")
def model_demo(user: User = Depends(require("modell"))):
    STORE.audit(user, "modell:demo")
    try:
        P.run("Demo-Haus erzeugen + Verlegeplan", lambda pr: P.load_model())
    except RuntimeError as exc:
        _err(exc)
    return {"ok": True}


@app.post("/api/model/upload")
async def model_upload(file: UploadFile = File(...), user: User = Depends(require("modell"))):
    if not file.filename.lower().endswith(".ifc"):
        raise HTTPException(400, "Bitte eine .ifc-Datei hochladen.")
    dest = settings.data_dir / "upload.ifc"
    with dest.open("wb") as fh:
        shutil.copyfileobj(file.file, fh)
    name = file.filename
    STORE.audit(user, "modell:upload", name)
    try:
        P.run(f"IFC laden: {name}", lambda pr: P.load_model(dest, name))
    except RuntimeError as exc:
        _err(exc)
    return {"ok": True}


@app.get("/api/model")
def model(user: User = Depends(require("dashboard"))):
    rows = P.db.q("SELECT idx, guid, kind, gtin, wall, wall_name, section, course, dims, matrix, cut FROM elements WHERE section IS NOT NULL ORDER BY idx")
    bt = P.db.q("SELECT guid, kind, wall, wall_name FROM elements WHERE section IS NULL ORDER BY idx")
    return {
        "info": P.db.get("model_info"),
        "elements": [{"i": r["idx"], "g": r["guid"], "k": r["kind"], "w": r["wall_name"], "wg": r["wall"], "s": r["section"],
                      "c": r["course"], "d": json.loads(r["dims"]), "m": json.loads(r["matrix"]), "cut": r["cut"]} for r in rows],
        "bauteile": [{"g": r["guid"], "k": r["kind"], "gw": r["wall"][3:], "n": r["wall_name"]} for r in bt],
        "context": P.twin.context_meshes,
        "products": {g: {"name": p["name"], "kind": p["kind"], "dims": list(p["dims"]), "per_unit": p["per_unit"]}
                     for g, p in P.planned_products.items()},
        "status_codes": STATUS_CODES,
    }


@app.get("/api/status")
def status(user: User = Depends(require())):
    code = {s: i for i, s in enumerate(STATUS_CODES)}
    st = "".join(str(code.get(r["status"], 0)) for r in P.db.q("SELECT status FROM elements WHERE section IS NOT NULL ORDER BY idx"))
    bt = "".join(str(code.get(r["status"], 0)) for r in P.db.q("SELECT status FROM elements WHERE section IS NULL ORDER BY idx"))
    s = P.state()
    if not user.sees("logistik"):
        s["units"] = {}
    s["robots_cfg"] = [{k: r[k] for k in ("id", "name", "mode", "online", "status")} for r in STORE.robots()]
    return {"s": st, "bt": bt, **s, "user": user.public()}


@app.get("/api/pallets")
def pallets(user: User = Depends(require("dashboard", "lager", "warenannahme"))):
    if not user.sees("logistik"):
        return []
    return P.db.q("SELECT sscc, gtin, lot_key, qty, qty_left, status, location, zone, slot, delivery FROM units ORDER BY rowid")


@app.get("/api/deliveries")
def deliveries(user: User = Depends(require())):
    if not user.sees("logistik"):
        return []
    carriers = P.db.get("carriers") or {}
    out = []
    for d in P.db.q("SELECT delivery, COUNT(*) n, GROUP_CONCAT(status) st FROM units WHERE delivery IS NOT NULL GROUP BY delivery ORDER BY delivery"):
        c = carriers.get(d["delivery"], {})
        if user["role"] == "spedition" and c.get("org_id") != user.get("org_id"):
            continue
        st = {}
        for x in d["st"].split(","):
            st[x] = st.get(x, 0) + 1
        out.append({"lieferschein": d["delivery"], "spedition": c.get("name"), "paletten": d["n"], "status": st})
    return out


@app.get("/api/events")
def events(since: int = 0, limit: int = 300, user: User = Depends(require())):
    rows = P.db.q("SELECT seq, event_time, etype, biz_step, phase, summary, body FROM events WHERE seq>? ORDER BY seq LIMIT ?", (since, limit))
    out = []
    for r in rows:
        body = json.loads(r.pop("body"))
        if visible_event(user, r["phase"], r["biz_step"], body):
            r["akteur"] = (body.get("bk:akteur") or {}).get("name")
            out.append(r)
        else:
            out.append({"seq": r["seq"], "hidden": True})
    return out


@app.get("/api/event/{seq}")
def event(seq: int, user: User = Depends(require())):
    r = P.db.one("SELECT * FROM events WHERE seq=?", (seq,))
    if not r:
        raise HTTPException(404)
    body = json.loads(r["body"])
    if not visible_event(user, r["phase"], r["biz_step"], body):
        raise HTTPException(403, "Keine Berechtigung für dieses Ereignis")
    r["body"] = strip_event(user, body)
    r["subjects"] = [x["subject"] for x in P.db.q("SELECT subject FROM subjects WHERE seq=?", (seq,))][:50]
    return r


@app.get("/api/issues")
def issues(user: User = Depends(require())):
    if not (user.sees("bau_asbuilt") or user.sees("betrieb")):
        return []
    return P.db.q("SELECT * FROM issues ORDER BY created DESC")


@app.get("/api/handovers")
def handovers(user: User = Depends(require())):
    if not user.sees("bau"):
        return []
    return [json.loads(r["body"]) | {"erstellt": r["created"]} for r in P.db.q("SELECT * FROM handovers ORDER BY created")]


@app.get("/api/sections")
def sections(user: User = Depends(require())):
    return P.bau.sections()


@app.get("/api/bom")
def bom(user: User = Depends(require())):
    return P.db.get("bom") or [] if user.sees("produkt") else []


@app.get("/api/lots")
def lots(user: User = Depends(require())):
    if not user.sees("produkt"):
        return []
    rows = P.db.q("SELECT l.*, p.name FROM lots l LEFT JOIN products p ON p.gtin=l.gtin "
                  "WHERE p.kind IN ('ziegel','ausgleich','sturz','moertel') ORDER BY l.produced_at")
    if not user.sees("qs"):
        for r in rows:
            r["measured"] = "(keine Berechtigung)"
    return rows


@app.get("/api/elements-by-lot")
def elements_by_lot(lot: str, user: User = Depends(require())):
    return [r["guid"] for r in P.db.q("SELECT guid FROM elements WHERE lot_key=?", (lot,))]


@app.get("/api/verify-chain")
def verify_chain(user: User = Depends(require())):
    return P.events.verify_chain()


@app.get("/api/trace")
def trace(user: User = Depends(require())):
    return P.db.get("last_trace") or {}


@app.get("/api/rueckbau/optionen")
def rueckbau_optionen(user: User = Depends(require())):
    if not user.sees("rueckbau"):
        raise HTTPException(403, "Keine Berechtigung für Rückbau-Daten")
    try:
        return P.betrieb.optionen()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc))


# ===================================================================== Prozessschritte (Dashboard)
ACTION_PERM = {"bedarf": "fertigung", "produktion": "fertigung", "versand": "fertigung", "anlieferung": "simulation",
               "logistik": "simulation", "bau": "simulation", "auto": "simulation", "abnahme": "abnahme", "jahr": "betrieb",
               "schaden": "betrieb", "umbau": "betrieb", "optionen": "rueckbau", "rueckbau": "rueckbau"}


@app.post("/api/action/{name}")
async def action(name: str, request: Request, user: User = Depends(require())):
    perm = ACTION_PERM.get(name)
    if perm is None:
        raise HTTPException(404, f"Unbekannte Aktion {name}")
    if not user.can(perm) and not user.can("simulation"):
        raise HTTPException(403, f"Keine Berechtigung für „{name}“")
    try:
        params = await request.json()
    except Exception:
        params = {}
    STORE.audit(user, f"dashboard:{name}", "", params)
    try:
        P.action(name, params, actor=actmod.actor_of(user) | {"quelle": "dashboard"})
    except Exception as exc:
        _err(exc)
    return {"ok": True}


@app.post("/api/reset")
async def reset_step(request: Request, user: User = Depends(require("simulation", "modell"))):
    """Einen Prozessschritt (und alle folgenden) zurücksetzen oder den Gesamtprozess (schritt='alles')."""
    b = await request.json()
    try:
        prev = P.reset_to(b.get("schritt", ""))
    except Exception as exc:
        _err(exc)
    STORE.audit(user, "zuruecksetzen", b.get("schritt", ""), {"stand": prev})
    return {"ok": True, "stand": prev}


@app.post("/api/section/{nr}/{what}")
async def section_action(nr: int, what: str, request: Request, user: User = Depends(require())):
    """Bauablauf-Steuerung aus dem Dashboard (gleiche Logik wie die Scanner-App)."""
    try:
        params = await request.json()
    except Exception:
        params = {}
    try:
        return {"ok": True, "message": actmod.execute(P, user, "section", str(nr), what, params)}
    except Exception as exc:
        _err(exc)


@app.post("/api/stop")
def stop(user: User = Depends(require("simulation", "roboter"))):
    P.stop()
    return {"ok": True}


@app.post("/api/speed")
async def speed(request: Request, user: User = Depends(require("simulation", "roboter"))):
    body = await request.json()
    P.speed = max(0.0, min(0.5, float(body.get("delay", 0.02))))
    return {"delay": P.speed}


# ===================================================================== Scanner-App
def parse_code(code: str):
    """QR-Inhalt -> (kind, key). Versteht GS1-Digital-Link-URLs beliebiger Hosts, SSCC-Ziffern und Kurzformen."""
    code = code.strip()
    pc = code.rsplit("/", 1)[-1] if "PC-" in code.upper() else ""
    if pc:                                              # TipToi: Nummer vom Lesestift (PC-…) oder /p/PC-…
        r = kennung.aufloesen(pc)
        if not r:
            raise ValueError(f"Unbekannte Raster-Nummer: {pc}")
        return r
    if code.startswith("BK1;"):                       # Kompakt-QR (offline lesbar): BK1;BT=…/WAND=…/00=…/01=…;10=…
        f = dict(x.split("=", 1) for x in code.split(";")[1:] if "=" in x)
        if "BT" in f:
            return "el", f["BT"]
        if "WAND" in f:
            return "wall", f["WAND"]
        if "00" in f:
            return "sscc", f["00"]
        if "ABS" in f:
            return "section", str(int(f["ABS"]) - 1)
        if "01" in f and "10" in f:
            return "lot", f"{f['01']}/{f['10']}"
        if "01" in f:
            return "gtin", f["01"]
        if code.startswith("BK1;GEB"):
            return "building", "gebaeude"
    path = urlparse(code).path if "://" in code else code
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 4 and parts[0] == "01" and parts[2] == "10":
        return "lot", f"{parts[1]}/{parts[3]}"
    if len(parts) >= 2 and parts[0] == "01":
        return "gtin", parts[1]
    if len(parts) >= 2 and parts[0] == "00":
        return "sscc", parts[1]
    if len(parts) >= 2 and parts[0] == "bauteil":
        return "el", parts[1]
    if len(parts) >= 2 and parts[0] == "wand":
        return "wall", parts[1]
    if len(parts) >= 2 and parts[0] == "abschnitt":
        return "section", parts[1]
    if parts and parts[0] == "gebaeude":
        return "building", "gebaeude"
    digits = "".join(ch for ch in code if ch.isdigit())
    if code.startswith("(00)") or (code.isdigit() and len(code) == 20 and code.startswith("00")):
        return "sscc", digits[2:20]
    if code.isdigit() and len(code) == 18:
        return "sscc", code
    if ":" in code:
        k, v = code.split(":", 1)
        if k in ("el", "sscc", "lot", "gtin", "wall", "section", "building"):
            return k, v
    raise ValueError("Code nicht erkannt – kein Begleitkarten-QR")


@app.get("/api/scan/resolve")
def scan_resolve(code: str, user: User = Depends(current_user)):
    try:
        kind, key = parse_code(code)
        c = cardmod.build(P, kind, key, user=user)
    except Exception as exc:
        _err(exc)
    if not c:
        raise HTTPException(404, "Unbekanntes Objekt (anderes Projekt oder Modell neu geladen?)")
    STORE.audit(user, "scan", f"{kind}:{key}")
    c["aktionen"] = actmod.available(P, user, kind, key)
    c["timeline"] = c["timeline"][-80:]
    for t in c["timeline"]:
        t.pop("event", None)
    return c


@app.post("/api/scan/action")
async def scan_action(kind: str = Form(...), key: str = Form(...), action: str = Form(...), params: str = Form("{}"),
                      foto: UploadFile | None = File(None), user: User = Depends(require())):
    foto_url = None
    if foto is not None and foto.filename:
        ext = (Path(foto.filename).suffix or ".jpg").lower()[:5]
        name = f"{uuid.uuid4().hex}{ext}"
        with (UPLOADS / name).open("wb") as fh:
            shutil.copyfileobj(foto.file, fh)
        foto_url = f"/uploads/{name}"
    try:
        msg = actmod.execute(P, user, kind, key, action, json.loads(params or "{}"), foto_url)
    except Exception as exc:
        _err(exc)
    return {"ok": True, "message": msg}


@app.get("/api/tasks")
def tasks(user: User = Depends(require())):
    return actmod.tasks(P, user)


@app.get("/api/my-history")
def my_history(user: User = Depends(require())):
    return STORE.q("SELECT t, action, object, detail FROM audit WHERE user=? ORDER BY id DESC LIMIT 60", (user["username"],))


@app.get("/uploads/{name}")
def uploads(name: str, user: User = Depends(require())):
    p = UPLOADS / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


# ===================================================================== Begleitkarte + QR + Resolver
@app.get("/api/card")
def card(kind: str, key: str, user: User = Depends(current_user)):
    try:
        c = cardmod.build(P, kind, key, user=user)
    except Exception as exc:
        _err(exc)
    if not c:
        raise HTTPException(404, "Objekt nicht gefunden")
    c["aktionen"] = actmod.available(P, user, kind, key)
    return c


@app.get("/api/qr")
def qr_svg(kind: str, key: str, mode: str = "url", scale: int = 4, user: User = Depends(current_user)):
    try:
        c = cardmod.build(P, kind, key, user=user)
    except Exception as exc:
        _err(exc)
    if not c:
        raise HTTPException(404)
    svg, version = kennung.bild(c, kind, key, c["digital_link"], mode, scale)
    return Response(svg, media_type="image/svg+xml", headers={"X-QR-Version": str(version), "X-Kennzeichnung": kennung.aktuell(),
                                                              "Cache-Control": "no-store"})


@app.get("/api/kennzeichnung")
def kennzeichnung_lesen():
    return kennung.info_allgemein()


@app.post("/api/kennzeichnung")
async def kennzeichnung_setzen(request: Request, user: User = Depends(require("admin", "simulation", "dashboard"))):
    """Art der Kennzeichnung für die ganze Plattform umschalten (QR-Code / TipToi online / TipToi offline)."""
    body = await request.json()
    try:
        kennung.setzen(body.get("variante", ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    STORE.audit(user, "kennzeichnung", kennung.aktuell())
    return kennung.info_allgemein()


@app.get("/p/{nr}")
def res_punktcode(request: Request, nr: str):
    r = kennung.aufloesen(nr)
    if not r:
        raise HTTPException(404, "Unbekannte Raster-Nummer")
    return _resolve(request, r[0], r[1])


def _resolve(request: Request, kind: str, key: str):
    user = current_user(request)
    wants_json = request.query_params.get("format") == "json" or "application/ld+json" in request.headers.get("accept", "")
    if not user.is_guest and not wants_json:
        return RedirectResponse(f"/scan?open={quote(kind)}:{quote(key, safe='')}")
    try:
        c = cardmod.build(P, kind, key, user=user)
    except Exception as exc:
        _err(exc)
    if not c:
        raise HTTPException(404, "Unbekannte ID")
    STORE.audit(user, "resolver", f"{kind}:{key}")
    if wants_json:
        return JSONResponse({"begleitkarte": c["digital_link"], "sicht": c["sicht"], "kopf": c["head"],
                             "ereignisse": [t["event"] for t in c["timeline"]]})
    s1, _ = kennung.bild(c, kind, key, c["digital_link"], "url", 3)
    s2, v2 = qr.svg(c["compact"], 2)
    return HTMLResponse(cardmod.render_html(c, s1, s2, v2, login_url=f"/scan?open={quote(kind)}:{quote(key, safe='')}"))


@app.get("/01/{gtin}/10/{lot}")
def res_lot(request: Request, gtin: str, lot: str):
    return _resolve(request, "lot", f"{gtin}/{lot}")


@app.get("/01/{gtin}")
def res_gtin(request: Request, gtin: str):
    return _resolve(request, "gtin", gtin)


@app.get("/00/{sscc}")
def res_sscc(request: Request, sscc: str):
    return _resolve(request, "sscc", sscc)


@app.get("/bauteil/{guid}")
def res_el(request: Request, guid: str):
    return _resolve(request, "el", guid)


@app.get("/wand/{guid}")
def res_wall(request: Request, guid: str):
    return _resolve(request, "wall", guid)


@app.get("/abschnitt/{nr}")
def res_section(request: Request, nr: str):
    return _resolve(request, "section", nr)


@app.get("/gebaeude")
def res_building(request: Request):
    return _resolve(request, "building", "gebaeude")


# ===================================================================== Etiketten
@app.get("/etiketten")
def etiketten(request: Request, was: str = "alle", gewerk: str | None = None, user: User = Depends(current_user)):
    if user.is_guest or not (user.can("dashboard") or user.can("lager")):
        return RedirectResponse("/login?next=/etiketten")
    return HTMLResponse(labels.render(P, user, was, gewerk))


# ===================================================================== Exporte
@app.get("/api/export/ifc")
def export_ifc(user: User = Depends(require("export"))):
    if P.twin.f is None:
        raise HTTPException(400, "Kein Modell geladen")
    if P.busy:
        raise HTTPException(409, "Bitte warten, bis der laufende Schritt fertig ist.")
    STORE.audit(user, "export:ifc")
    out = P.twin.export(P.db, EXPORT / "zwilling_begleitkarte.ifc")
    return FileResponse(out, filename="zwilling_begleitkarte.ifc", media_type="application/x-step")


@app.get("/api/export/epcis")
def export_epcis(user: User = Depends(require("export"))):
    doc = P.events.export_document()
    evs = []
    for r in P.db.q("SELECT phase, biz_step, body FROM events ORDER BY seq"):
        body = json.loads(r["body"])
        if visible_event(user, r["phase"], r["biz_step"], body):
            body.pop("@context", None)
            evs.append(strip_event(user, body))
    doc["epcisBody"]["eventList"] = evs
    doc["sicht"] = ROLES[user["role"]]["label"]
    STORE.audit(user, "export:epcis")
    out = EXPORT / f"begleitkarten_epcis_{user['role']}.jsonld"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    return FileResponse(out, filename="begleitkarten_epcis.jsonld", media_type="application/ld+json")


@app.get("/api/export/materialpass")
def export_materialpass(user: User = Depends(require("export"))):
    db = P.db
    rows = db.q("SELECT e.wall_name, e.status, e.disposition, e.lot_key, e.cut, p.name, p.mass_kg, p.gwp_kg, p.gtin "
                "FROM elements e LEFT JOIN products p ON p.gtin=e.gtin")
    walls = {}
    for r in rows:
        w = walls.setdefault(r["wall_name"], {"produkte": {}, "masse_kg": 0.0, "gwp_kg": 0.0, "chargen": set()})
        pr = w["produkte"].setdefault(r["name"] or r["gtin"], {"gtin": r["gtin"], "anzahl": 0, "zuschnitte": 0, "status": {}})
        pr["anzahl"] += 1; pr["zuschnitte"] += r["cut"]
        pr["status"][r["status"]] = pr["status"].get(r["status"], 0) + 1
        w["masse_kg"] += r["mass_kg"] or 0; w["gwp_kg"] += r["gwp_kg"] or 0
        if r["lot_key"]:
            w["chargen"].add(r["lot_key"].split("/")[1])
    doc = {"typ": "Materialpass (Prototyp)", "gebaeude": (P.db.get("model_info") or {}).get("source"),
           "stand": P.clock.iso(), "verbindung": "Dünnbettmörtel (EN 998-2) – Trennbarkeit eingeschränkt",
           "waende": {k: {**v, "masse_kg": round(v["masse_kg"], 1), "gwp_kg": round(v["gwp_kg"], 1),
                          "chargen": sorted(v["chargen"])} for k, v in walls.items()},
           "rueckbau_optionen": db.get("rueckbau_optionen")}
    STORE.audit(user, "export:materialpass")
    out = EXPORT / "materialpass.json"
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    return FileResponse(out, filename="materialpass.json", media_type="application/json")


# ===================================================================== Oberflächen
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def _page(request, name, perm=None):
    user = current_user(request)
    if user.is_guest or (perm and not user.can(perm)):
        return RedirectResponse(f"/login?next={quote(request.url.path)}")
    return FileResponse(ROOT / "static" / name)


@app.get("/")
def index(request: Request):
    user = current_user(request)
    if user.is_guest:
        q = request.url.query                          # Einstellungen von der Startseite (?kennung=…) über den Login retten
        return RedirectResponse("/login" + (f"?next={urllib.parse.quote('/?' + q, safe='')}" if q else ""))
    return FileResponse(ROOT / "static" / "app.html")      # App-Shell: Navigation je Schritt mit Unterseiten


@app.get("/zwilling")
def twin_page(request: Request):
    return _page(request, "index.html", "dashboard")        # 3D-Zwilling (eigenständig oder eingebettet)


@app.get("/admin")
def admin_page(request: Request):
    user = current_user(request)
    if not user.can("admin"):
        return RedirectResponse("/login?next=/admin")
    return RedirectResponse("/#/verwaltung/personen")


@app.get("/scan")
def scan_page():
    return FileResponse(ROOT / "static" / "scan.html")


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({"name": "Begleitkarte Scanner", "short_name": "Begleitkarte", "start_url": "/scan", "display": "standalone",
                         "background_color": "#f3f5f6", "theme_color": "#00706a",
                         "icons": [{"src": "/static/icon.svg", "sizes": "any", "type": "image/svg+xml"}]},
                        media_type="application/manifest+json")


gewerke_routes.init(P, _err)
app.include_router(gewerke_routes.router)
from app.sim import vorleistung   # noqa: E402  (v4: Vorleistungen stellvertretend simulieren)
vorleistung.init(P, _err)
app.include_router(vorleistung.router)
from app.gewerke import terminplan   # noqa: E402  (v4: Terminplan mit Logistik + Benachrichtigungen)
terminplan.init(P)
app.include_router(terminplan.router)
