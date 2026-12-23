"""Konten: Registrierung, E-Mail-Bestätigung, Passwort vergessen, Einladungen, Google-Login, Freigabe durch den Admin.

Ablauf Selbstregistrierung (Rollen und Rechte vergibt immer der Administrator):
  1. Person registriert sich mit Name, E-Mail, Passwort, Firma und gewünschter Rolle  (oder „Mit Google anmelden“)
  2. Bestätigungslink per E-Mail (48 h gültig)               – entfällt bei Google, die Adresse ist dort schon bestätigt
  3. Konto wartet auf Freigabe; Admins bekommen eine Mail
  4. Admin weist Firma + Rolle zu und schaltet frei (oder lehnt ab) → Person bekommt eine Mail
Einladung: Admin legt Person mit E-Mail an → Link „Passwort festlegen“ (7 Tage gültig) → Konto ist sofort aktiv.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from app.auth import COOKIE, GUEST, ORG_TYPES, ROLES, STORE, SESSION_TTL, User, current_user, hash_pw, require
from app.auth import mail
from app.config import ROOT, settings

router = APIRouter(tags=["Konten"])

TTL = {"verify": 48 * 3600, "reset": 3600, "invite": 7 * 24 * 3600}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
HAEUFIG = {"passwort", "password", "123456789", "1234567890", "qwertzuiop", "qwertyuiop", "passwort123", "password123",
           "hallo12345", "baustelle1", "ziegel1234", "admin12345", "willkommen1", "letmein123", "iloveyou12"}
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"


# ---------------------------------------------------------------------------- Hilfen
def auth_config():
    return {"registrierung": STORE.setting("registrierung", True), "google": google_configured(),
            "smtp": mail.smtp_configured(), "base_url": settings.base_url}


def google_configured():
    return bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET"))


def pw_policy(pw: str, email: str | None = None, name: str | None = None) -> str | None:
    """Gibt eine Fehlermeldung zurück oder None. Länge vor Komplexität (NIST SP 800-63B)."""
    if len(pw) < 10:
        return "Das Passwort muss mindestens 10 Zeichen lang sein."
    if len(pw) > 200:
        return "Das Passwort ist zu lang."
    low = pw.lower()
    if low in HAEUFIG or len(set(pw)) < 4:
        return "Dieses Passwort ist zu leicht zu erraten."
    for part in [(email or "").split("@")[0], *(name or "").split()]:
        if len(part) >= 4 and part.lower() in low:
            return "Das Passwort darf weder Name noch E-Mail-Adresse enthalten."
    if len(pw) < 16 and sum(bool(re.search(r, pw)) for r in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w]")) < 3:
        return "Bitte mindestens drei von vier Zeichenarten verwenden (klein, GROSS, Ziffer, Sonderzeichen) – oder 16+ Zeichen."
    return None


_hits = defaultdict(deque)


def client_ip(request: Request) -> str:
    return (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "?"))


def rate_limit(bucket: str, key: str, n: int, window: int):
    q = _hits[(bucket, key)]
    now = time.time()
    while q and q[0] < now - window:
        q.popleft()
    if len(q) >= n:
        raise HTTPException(429, "Zu viele Anfragen – bitte in einigen Minuten erneut versuchen.")
    q.append(now)


def _make_token(uid, art):
    tok = secrets.token_urlsafe(32)
    STORE.x("DELETE FROM tokens WHERE user_id=? AND art=?", (uid, art))      # immer nur der neueste Link gilt
    STORE.x("INSERT INTO tokens VALUES(?,?,?,?,0)", (hashlib.sha256(tok.encode()).hexdigest(), uid, art, time.time() + TTL[art]))
    return tok


def _check_token(tok, arten, consume=False):
    h = hashlib.sha256((tok or "").encode()).hexdigest()
    r = STORE.one("SELECT * FROM tokens WHERE hash=?", (h,))
    if not r or r["used"] or r["expires"] < time.time() or r["art"] not in arten:
        return None
    if consume:
        STORE.x("UPDATE tokens SET used=1 WHERE hash=?", (h,))
    return r


def _link(path, tok):
    return f"{settings.base_url}{path}?token={urllib.parse.quote(tok)}"


def _app_name():
    return "Digitale Begleitkarte" + (" PRO" if (ROOT / "app" / "pro").exists() else "")


def _admins_mails():
    return [r["email"] for r in STORE.q("SELECT email FROM users WHERE role='admin' AND active=1 AND email IS NOT NULL")]


def _notify_admins(u):
    w = json.loads(u.get("wunsch") or "{}")
    for to in _admins_mails():
        mail.send(STORE, to, f"Neue Registrierung wartet auf Freigabe: {u['name']}",
                  f"{u['name']} <{u['email']}> möchte Zugang zur {_app_name()}.\n"
                  f"Firma: {w.get('firma') or '–'}\nGewünschte Rolle: {ROLES.get(w.get('rolle'), {}).get('label', '–')}\n"
                  f"Nachricht: {w.get('nachricht') or '–'}\n\nFreigeben: {settings.base_url}/#/verwaltung/registrierungen\n")


def _login_response(user, request, redirect=None):
    tok, user = STORE.new_session(user["id"], request.headers.get("user-agent", ""))
    STORE.audit(user, "login", "", user.get("provider") or "")
    resp = RedirectResponse(redirect, 303) if redirect else JSONResponse({"ok": True, "user": user.public()})
    resp.set_cookie(COOKIE, tok, httponly=True, samesite="lax", max_age=SESSION_TTL,
                    secure=settings.base_url.startswith("https"))
    return resp


def _safe_next(n):
    return n if n and n.startswith("/") and not n.startswith("//") else "/"


# ---------------------------------------------------------------------------- Seiten
@router.get("/registrieren")
def page_register():
    return FileResponse(ROOT / "static" / "register.html")


@router.get("/passwort-vergessen")
def page_forgot():
    return FileResponse(ROOT / "static" / "register.html")


@router.get("/passwort-neu")
def page_reset():
    return FileResponse(ROOT / "static" / "register.html")


@router.get("/api/auth/config")
def api_config():
    c = auth_config()
    c["rollen"] = [{"key": k, "label": v["label"]} for k, v in ROLES.items() if k not in ("admin", "gast")]
    return c


# ---------------------------------------------------------------------------- Registrierung
@router.post("/api/register")
async def register(request: Request):
    b = await request.json()
    rate_limit("register", client_ip(request), 5, 3600)
    if not STORE.setting("registrierung", True):
        raise HTTPException(403, "Die Selbstregistrierung ist deaktiviert. Bitte den Administrator um eine Einladung bitten.")
    if b.get("website"):                     # Honeypot-Feld (für Menschen unsichtbar)
        return {"ok": True}
    name, email, pw = (b.get("name") or "").strip(), (b.get("email") or "").strip().lower(), b.get("password") or ""
    if len(name) < 2:
        raise HTTPException(400, "Bitte den Namen angeben.")
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Bitte eine gültige E-Mail-Adresse angeben.")
    if not b.get("datenschutz"):
        raise HTTPException(400, "Bitte der Datenschutzerklärung zustimmen.")
    fehler = pw_policy(pw, email, name)
    if fehler:
        raise HTTPException(400, fehler)
    vorhanden = STORE.one("SELECT * FROM users WHERE lower(email)=?", (email,))
    if vorhanden:
        # Keine Auskunft, ob die Adresse existiert – die Person bekommt stattdessen eine Hinweis-Mail.
        mail.send(STORE, email, f"{_app_name()}: Registrierung mit deiner Adresse",
                  "Jemand (vermutlich du) wollte sich mit dieser Adresse registrieren. Es gibt bereits ein Konto.\n"
                  f"Anmelden: {settings.base_url}/login\nPasswort vergessen: {settings.base_url}/passwort-vergessen\n")
        return {"ok": True}
    wunsch = {"firma": (b.get("firma") or "").strip()[:120], "rolle": b.get("rolle") if b.get("rolle") in ROLES else None,
              "nachricht": (b.get("nachricht") or "").strip()[:500], "telefon": (b.get("telefon") or "").strip()[:40]}
    cur = STORE.x("INSERT INTO users(username,name,email,email_verified,org_id,role,pw,active,created,status,provider,wunsch) "
                  "VALUES(?,?,?,0,NULL,'gast',?,0,?,'wartet','passwort',?)",
                  (email, name, email, hash_pw(pw), datetime.now().isoformat(timespec="seconds"), json.dumps(wunsch, ensure_ascii=False)))
    tok = _make_token(cur.lastrowid, "verify")
    mail.send(STORE, email, f"{_app_name()}: Bitte E-Mail-Adresse bestätigen",
              f"Hallo {name},\n\nbitte bestätige deine E-Mail-Adresse (Link 48 Stunden gültig):\n{_link('/verify', tok)}\n\n"
              "Danach prüft der Administrator deine Anfrage und weist dir Firma und Rolle zu.\n")
    STORE.audit(GUEST, "registrierung", email, wunsch)
    return {"ok": True}


@router.get("/verify")
def verify(token: str):
    r = _check_token(token, ("verify",), consume=True)
    if not r:
        return RedirectResponse("/login?msg=link_ungueltig", 303)
    STORE.x("UPDATE users SET email_verified=1 WHERE id=?", (r["user_id"],))
    u = STORE.one("SELECT * FROM users WHERE id=?", (r["user_id"],))
    STORE.audit(GUEST, "email_bestaetigt", u["email"])
    if u["status"] == "wartet":
        _notify_admins(u)
        return RedirectResponse("/login?msg=bestaetigt", 303)
    return RedirectResponse("/login?msg=email_ok", 303)


@router.post("/api/verify/resend")
async def resend(request: Request):
    b = await request.json()
    rate_limit("resend", client_ip(request), 5, 3600)
    u = STORE.one("SELECT * FROM users WHERE lower(email)=lower(?) AND email_verified=0", ((b.get("email") or "").strip(),))
    if u:
        mail.send(STORE, u["email"], f"{_app_name()}: Bitte E-Mail-Adresse bestätigen",
                  f"Hallo {u['name']},\n\nhier der neue Bestätigungslink (48 Stunden gültig):\n{_link('/verify', _make_token(u['id'], 'verify'))}\n")
    return {"ok": True}


# ---------------------------------------------------------------------------- Passwort vergessen / neu setzen
@router.post("/api/password/forgot")
async def forgot(request: Request):
    b = await request.json()
    rate_limit("forgot", client_ip(request), 5, 3600)
    u = STORE.find_login(b.get("email"))
    if u and u.get("email") and u["status"] not in ("geloescht",):
        mail.send(STORE, u["email"], f"{_app_name()}: Passwort zurücksetzen",
                  f"Hallo {u['name']},\n\nüber diesen Link setzt du ein neues Passwort (1 Stunde gültig):\n"
                  f"{_link('/passwort-neu', _make_token(u['id'], 'reset'))}\n\n"
                  "Wenn du das nicht angefordert hast, ignoriere diese Mail – dein Passwort bleibt unverändert.\n")
    return {"ok": True}      # immer gleiche Antwort (keine Auskunft, ob ein Konto existiert)


@router.get("/api/password/token")
def token_info(token: str):
    r = _check_token(token, ("reset", "invite"))
    if not r:
        raise HTTPException(410, "Der Link ist abgelaufen oder wurde schon benutzt.")
    u = STORE.one("SELECT name, email FROM users WHERE id=?", (r["user_id"],))
    return {"art": r["art"], "name": u["name"], "email": u["email"]}


@router.post("/api/password/reset")
async def reset(request: Request):
    b = await request.json()
    r = _check_token(b.get("token"), ("reset", "invite"))
    if not r:
        raise HTTPException(410, "Der Link ist abgelaufen oder wurde schon benutzt.")
    u = STORE.one("SELECT * FROM users WHERE id=?", (r["user_id"],))
    fehler = pw_policy(b.get("password") or "", u["email"], u["name"])
    if fehler:
        raise HTTPException(400, fehler)
    _check_token(b.get("token"), ("reset", "invite"), consume=True)
    STORE.x("UPDATE users SET pw=?, email_verified=1, failed=0, locked_until=0 WHERE id=?", (hash_pw(b["password"]), u["id"]))
    STORE.x("DELETE FROM sessions WHERE user_id=?", (u["id"],))       # überall abmelden
    if r["art"] == "invite" and u["status"] == "wartet":
        STORE.x("UPDATE users SET status='aktiv', active=1 WHERE id=?", (u["id"],))
    STORE.audit(GUEST, "passwort_gesetzt" if r["art"] == "invite" else "passwort_zurueckgesetzt", u["email"])
    u = STORE.one("SELECT * FROM users WHERE id=?", (u["id"],))
    if u["active"] and u["status"] == "aktiv":
        return _login_response(u, request)
    return {"ok": True, "wartet": True}


# ---------------------------------------------------------------------------- Google (OpenID Connect)
_oauth = {}      # state -> (nonce, next, expires)


@router.get("/auth/google")
def google_start(request: Request, next: str = "/"):
    if not google_configured():
        raise HTTPException(404, "Google-Anmeldung ist nicht eingerichtet (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    for k in [k for k, v in _oauth.items() if v[2] < time.time()]:
        _oauth.pop(k, None)
    _oauth[state] = (nonce, _safe_next(next), time.time() + 600)
    q = {"client_id": os.environ["GOOGLE_CLIENT_ID"], "redirect_uri": f"{settings.base_url}/auth/google/callback",
         "response_type": "code", "scope": "openid email profile", "state": state, "nonce": nonce, "prompt": "select_account"}
    resp = RedirectResponse(f"{GOOGLE_AUTH}?{urllib.parse.urlencode(q)}", 303)
    resp.set_cookie("bk_oauth", state, httponly=True, samesite="lax", max_age=600)   # bindet den Rückruf an diesen Browser
    return resp


def _google_exchange(code):
    data = urllib.parse.urlencode({"code": code, "client_id": os.environ["GOOGLE_CLIENT_ID"],
                                   "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
                                   "redirect_uri": f"{settings.base_url}/auth/google/callback",
                                   "grant_type": "authorization_code"}).encode()
    with urllib.request.urlopen(urllib.request.Request(GOOGLE_TOKEN, data=data), timeout=15) as r:
        return json.loads(r.read())


def _jwt_payload(tok):
    part = tok.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


@router.get("/auth/google/callback")
def google_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    entry = _oauth.pop(state, None)
    if error or not entry or request.cookies.get("bk_oauth") != state or entry[2] < time.time():
        return RedirectResponse("/login?msg=google_fehler", 303)
    nonce, nxt, _ = entry
    try:
        # Das ID-Token kommt direkt per TLS vom Google-Token-Endpunkt → Signaturprüfung nach OIDC Core 3.1.3.7 nicht zwingend.
        claims = _jwt_payload(_google_exchange(code)["id_token"])
    except Exception as exc:  # noqa: BLE001
        print(f"[google] Tokentausch fehlgeschlagen: {exc}")
        return RedirectResponse("/login?msg=google_fehler", 303)
    ok = (claims.get("iss") in ("accounts.google.com", "https://accounts.google.com")
          and claims.get("aud") == os.environ["GOOGLE_CLIENT_ID"] and claims.get("exp", 0) > time.time()
          and claims.get("nonce") == nonce and claims.get("email_verified") in (True, "true"))
    erlaubt = [d.strip().lower() for d in os.environ.get("GOOGLE_ALLOWED_DOMAINS", "").split(",") if d.strip()]
    email = (claims.get("email") or "").lower()
    if not ok or (erlaubt and email.split("@")[-1] not in erlaubt):
        return RedirectResponse("/login?msg=google_abgelehnt", 303)
    u = STORE.one("SELECT * FROM users WHERE google_sub=?", (claims["sub"],)) or \
        STORE.one("SELECT * FROM users WHERE lower(email)=?", (email,))
    if u:
        STORE.x("UPDATE users SET google_sub=?, email_verified=1 WHERE id=?", (claims["sub"], u["id"]))
        u = STORE.one("SELECT * FROM users WHERE id=?", (u["id"],))
    else:
        if not STORE.setting("registrierung", True):
            return RedirectResponse("/login?msg=registrierung_aus", 303)
        name = claims.get("name") or email.split("@")[0]
        cur = STORE.x("INSERT INTO users(username,name,email,email_verified,org_id,role,pw,active,created,status,provider,google_sub,wunsch) "
                      "VALUES(?,?,?,1,NULL,'gast',NULL,0,?,'wartet','google',?,?)",
                      (email, name, email, datetime.now().isoformat(timespec="seconds"), claims["sub"],
                       json.dumps({"firma": claims.get("hd") or "", "rolle": None, "nachricht": "über Google registriert"})))
        u = STORE.one("SELECT * FROM users WHERE id=?", (cur.lastrowid,))
        STORE.audit(GUEST, "registrierung_google", email)
        _notify_admins(u)
        return RedirectResponse("/login?msg=bestaetigt", 303)
    if u["status"] == "wartet":
        return RedirectResponse("/login?msg=wartet", 303)
    if not u["active"] or u["status"] != "aktiv":
        return RedirectResponse("/login?msg=deaktiviert", 303)
    resp = _login_response(u, request, redirect=nxt)
    resp.delete_cookie("bk_oauth")
    return resp


# ---------------------------------------------------------------------------- eigenes Konto
@router.post("/api/me/profile")
async def profile(request: Request, user: User = Depends(require())):
    b = await request.json()
    name = (b.get("name") or "").strip()
    if len(name) < 2:
        raise HTTPException(400, "Bitte einen Namen angeben.")
    STORE.x("UPDATE users SET name=? WHERE id=?", (name[:80], user["id"]))
    return {"ok": True}


@router.get("/api/me/sessions")
def my_sessions(request: Request, user: User = Depends(require())):
    cur = request.cookies.get(COOKIE)
    return [{"seit": datetime.fromtimestamp(s["created"]).isoformat(timespec="minutes"),
             "zuletzt": datetime.fromtimestamp(s["last"]).isoformat(timespec="minutes"), "geraet": s["agent"][:90],
             "aktuell": s["token"] == cur} for s in STORE.q("SELECT * FROM sessions WHERE user_id=? ORDER BY last DESC", (user["id"],))]


@router.post("/api/me/logout-all")
def logout_all(request: Request, user: User = Depends(require())):
    STORE.x("DELETE FROM sessions WHERE user_id=? AND token!=?", (user["id"], request.cookies.get(COOKIE) or ""))
    STORE.audit(user, "andere_sitzungen_beendet")
    return {"ok": True}


@router.post("/api/me/delete")
async def delete_me(request: Request, user: User = Depends(require())):
    b = await request.json()
    r = STORE.one("SELECT pw FROM users WHERE id=?", (user["id"],))
    from app.auth import check_pw
    if r["pw"] and not check_pw(b.get("password") or "", r["pw"]):
        raise HTTPException(403, "Passwort falsch")
    if user["role"] == "admin" and STORE.active_admins() == [user["id"]]:
        raise HTTPException(409, "Du bist der letzte Administrator – erst einen weiteren Administrator anlegen.")
    _anonymise(user["id"])
    STORE.audit(user, "konto_geloescht")
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp


def _anonymise(uid):
    """Konto löschen. Die Begleitkarten-Ereignisse bleiben als Nachweis (wer hat wann verbaut) erhalten;
    das Konto selbst wird anonymisiert und kann sich nicht mehr anmelden."""
    STORE.x("UPDATE users SET username=?, name='gelöschte Person', email=NULL, pw=NULL, google_sub=NULL, wunsch=NULL, "
            "active=0, status='geloescht' WHERE id=?", (f"geloescht-{uid}", uid))
    STORE.x("DELETE FROM sessions WHERE user_id=?", (uid,))
    STORE.x("DELETE FROM tokens WHERE user_id=?", (uid,))


# ---------------------------------------------------------------------------- Administration
@router.get("/api/admin/registrations")
def registrations(user: User = Depends(require("admin"))):
    rows = STORE.q("SELECT id, name, email, email_verified, provider, created, wunsch FROM users WHERE status='wartet' ORDER BY id DESC")
    for r in rows:
        r["wunsch"] = json.loads(r["wunsch"] or "{}")
        r["rolle_label"] = ROLES.get(r["wunsch"].get("rolle"), {}).get("label")
    return rows


@router.post("/api/admin/registrations/{uid}/approve")
async def approve(uid: int, request: Request, user: User = Depends(require("admin"))):
    b = await request.json()
    u = STORE.one("SELECT * FROM users WHERE id=? AND status='wartet'", (uid,))
    if not u:
        raise HTTPException(404, "Anfrage nicht gefunden")
    if b.get("role") not in ROLES or b["role"] == "gast":
        raise HTTPException(400, "Bitte eine Rolle wählen")
    org_id = b.get("org_id")
    if b.get("neue_firma"):
        nf = b["neue_firma"]
        if nf.get("type") not in ORG_TYPES:
            raise HTTPException(400, "Unbekannte Firmenart")
        STORE.x("INSERT OR IGNORE INTO orgs(name,type) VALUES(?,?)", (nf["name"].strip(), nf["type"]))
        org_id = STORE.one("SELECT id FROM orgs WHERE name=?", (nf["name"].strip(),))["id"]
    if not org_id:
        raise HTTPException(400, "Bitte eine Firma wählen oder anlegen")
    STORE.x("UPDATE users SET role=?, org_id=?, status='aktiv', active=1, email_verified=1 WHERE id=?", (b["role"], int(org_id), uid))
    org = STORE.one("SELECT name FROM orgs WHERE id=?", (int(org_id),))["name"]
    mail.send(STORE, u["email"], f"{_app_name()}: Dein Zugang ist freigeschaltet",
              f"Hallo {u['name']},\n\ndein Konto wurde freigeschaltet.\nFirma: {org}\nRolle: {ROLES[b['role']]['label']}\n\n"
              f"Anmelden: {settings.base_url}/login  (Benutzername = deine E-Mail-Adresse)\n")
    STORE.audit(user, "admin:freigabe", u["email"], {"rolle": b["role"], "firma": org})
    return {"ok": True}


@router.post("/api/admin/registrations/{uid}/reject")
async def reject(uid: int, request: Request, user: User = Depends(require("admin"))):
    b = await request.json()
    u = STORE.one("SELECT * FROM users WHERE id=? AND status='wartet'", (uid,))
    if not u:
        raise HTTPException(404, "Anfrage nicht gefunden")
    if u["email"] and u["email_verified"]:
        mail.send(STORE, u["email"], f"{_app_name()}: Deine Registrierung",
                  f"Hallo {u['name']},\n\ndeine Registrierung wurde leider nicht freigegeben."
                  f"{chr(10) + 'Begründung: ' + b['grund'] if b.get('grund') else ''}\n")
    STORE.x("DELETE FROM tokens WHERE user_id=?", (uid,))
    STORE.x("DELETE FROM users WHERE id=?", (uid,))
    STORE.audit(user, "admin:abgelehnt", u["email"], b.get("grund") or "")
    return {"ok": True}


@router.post("/api/admin/invite")
async def invite(request: Request, user: User = Depends(require("admin"))):
    b = await request.json()
    email, name = (b.get("email") or "").strip().lower(), (b.get("name") or "").strip()
    if not EMAIL_RE.match(email) or len(name) < 2:
        raise HTTPException(400, "Name und gültige E-Mail angeben")
    if b.get("role") not in ROLES or b["role"] == "gast" or not b.get("org_id"):
        raise HTTPException(400, "Firma und Rolle wählen")
    if STORE.one("SELECT 1 FROM users WHERE lower(email)=? OR username=?", (email, email)):
        raise HTTPException(409, "Für diese E-Mail gibt es schon ein Konto")
    cur = STORE.x("INSERT INTO users(username,name,email,email_verified,org_id,role,pw,active,created,status,provider) "
                  "VALUES(?,?,?,0,?,?,NULL,0,?,'wartet','passwort')",
                  (email, name, email, int(b["org_id"]), b["role"], datetime.now().isoformat(timespec="seconds")))
    link = _link("/passwort-neu", _make_token(cur.lastrowid, "invite"))
    org = STORE.one("SELECT name FROM orgs WHERE id=?", (int(b["org_id"]),))["name"]
    mail.send(STORE, email, f"Einladung: {_app_name()}",
              f"Hallo {name},\n\n{user['name']} hat dich zur {_app_name()} eingeladen.\nFirma: {org}\n"
              f"Rolle: {ROLES[b['role']]['label']}\n\nÜber diesen Link legst du dein Passwort fest (7 Tage gültig):\n{link}\n")
    STORE.audit(user, "admin:einladung", email, {"rolle": b["role"], "firma": org})
    # Den Link zusätzlich zurückgeben, damit der Admin ihn ohne SMTP auch direkt weitergeben kann
    return {"ok": True, "link": None if mail.smtp_configured() else link}


@router.post("/api/admin/users/{uid}/reset-link")
def admin_reset_link(uid: int, user: User = Depends(require("admin"))):
    u = STORE.one("SELECT * FROM users WHERE id=?", (uid,))
    if not u or not u.get("email"):
        raise HTTPException(400, "Die Person hat keine E-Mail-Adresse hinterlegt")
    link = _link("/passwort-neu", _make_token(uid, "reset"))
    mail.send(STORE, u["email"], f"{_app_name()}: Passwort neu festlegen",
              f"Hallo {u['name']},\n\nder Administrator hat dir einen Link zum Festlegen eines neuen Passworts geschickt (1 Stunde gültig):\n{link}\n")
    STORE.audit(user, "admin:reset_link", u["email"])
    return {"ok": True, "link": None if mail.smtp_configured() else link}


@router.post("/api/admin/users/{uid}/delete")
def admin_delete(uid: int, user: User = Depends(require("admin"))):
    if uid == user["id"]:
        raise HTTPException(409, "Das eigene Konto bitte unter „Mein Konto“ löschen.")
    if uid in STORE.active_admins() and len(STORE.active_admins()) == 1:
        raise HTTPException(409, "Das ist der letzte aktive Administrator.")
    _anonymise(uid)
    STORE.audit(user, "admin:konto_geloescht", str(uid))
    return {"ok": True}


@router.get("/api/admin/outbox")
def outbox(user: User = Depends(require("admin"))):
    return STORE.q("SELECT * FROM outbox ORDER BY id DESC LIMIT 100")


@router.post("/api/admin/auth-settings")
async def auth_settings(request: Request, user: User = Depends(require("admin"))):
    b = await request.json()
    if "registrierung" in b:
        STORE.set_setting("registrierung", bool(b["registrierung"]))
    STORE.audit(user, "einstellung:konten", "", b)
    return auth_config()
