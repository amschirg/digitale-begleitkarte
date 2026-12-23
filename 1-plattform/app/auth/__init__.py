"""Anmeldung, Firmen, Rollen und Rechte.

Eigene Datenbank (auth.sqlite), damit Benutzer beim Neuladen eines Modells erhalten bleiben.

Rolle = was jemand SEHEN darf (Scopes) + was jemand TUN darf (Rechte).
Firmen (Organisationen) grenzen zusätzlich ab, z. B. sieht eine Spedition nur ihre eigenen Lieferungen.
"""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime

from fastapi import Depends, HTTPException, Request

from app.config import settings

# ---------------------------------------------------------------------------- Rollen
# Scopes (Sichtbarkeit):
#   produkt_basis  öffentlicher Produktpass (Produkt, GTIN, Leistungserklärung, CO2, Status)
#   produkt        voller Produktpass inkl. Charge
#   fertigung      Produktionsdetails (Werk, Ofen, Brenntemperatur)
#   qs             Prüfwerte der Werks-QS
#   logistik       Paletten, Lieferscheine, Transport, Lagerplätze
#   bau_asbuilt    Verbau-Ergebnis (wann, wer, Ist-Pose, Abweichung, Prüfstatus)
#   bau            zusätzlich Roboter-Interna (Sensorwerte, Arbeitspakete, Übergabepakete)
#   betrieb        Betrieb (Begehungen, Schäden, Umbau)
#   rueckbau       Rückbau und Wiederverwendung
#   admin          Benutzerverwaltung, Audit-Log
ALL_SCOPES = ["produkt_basis", "produkt", "fertigung", "qs", "logistik", "bau_asbuilt", "bau", "betrieb", "rueckbau", "admin"]
ALL_PERMS = ["dashboard", "modell", "simulation", "fertigung", "transport", "warenannahme", "lager", "bereitstellen",
             "bau_steuern", "roboter", "pruefen", "abnahme", "betrieb", "rueckbau", "export", "admin",
             "maengel", "abrechnung", "abrechnung_pruefen", "dokumente", "gewerk", "objektueberwachung", "gu"]

ROLES = {
    "admin": dict(label="Administrator", org_types=["*"], scopes=ALL_SCOPES, perms=ALL_PERMS),
    "werk": dict(label="Ziegelwerk – Produktion & QS", org_types=["hersteller"],
                 scopes=["produkt_basis", "produkt", "fertigung", "qs", "logistik"],
                 perms=["dashboard", "fertigung", "export", "maengel"]),
    "spedition": dict(label="Spedition / Fahrer", org_types=["spedition"],
                      scopes=["produkt_basis", "logistik"], perms=["transport"]),
    "bauleitung": dict(label="Bauleitung", org_types=["bauunternehmen"],
                       scopes=["produkt_basis", "produkt", "qs", "logistik", "bau_asbuilt", "bau", "betrieb"],
                       perms=["dashboard", "modell", "simulation", "warenannahme", "lager", "bereitstellen",
                              "bau_steuern", "pruefen", "abnahme", "export", "maengel", "abrechnung", "dokumente",
                              "gewerk", "gu", "objektueberwachung"]),
    "polier": dict(label="Polier / Lager Baustelle", org_types=["bauunternehmen"],
                   scopes=["produkt_basis", "produkt", "logistik", "bau_asbuilt"],
                   perms=["warenannahme", "lager", "bereitstellen", "maengel"]),
    "roboter": dict(label="Roboter-Operator", org_types=["roboterbetreiber", "bauunternehmen"],
                    scopes=["produkt_basis", "produkt", "logistik", "bau_asbuilt", "bau"],
                    perms=["dashboard", "roboter", "bereitstellen", "bau_steuern"]),
    "pruefer": dict(label="Vermesser / Prüfer", org_types=["vermessung", "bauunternehmen"],
                    scopes=["produkt_basis", "produkt", "bau_asbuilt", "bau"], perms=["pruefen", "maengel"]),
    "fm": dict(label="Hausverwaltung / FM", org_types=["eigentuemer"],
               scopes=["produkt_basis", "produkt", "qs", "bau_asbuilt", "betrieb", "rueckbau"],
               perms=["dashboard", "betrieb", "export", "maengel", "dokumente"]),
    "bauherr": dict(label="Bauherr / Auftraggeber", org_types=["eigentuemer"],
                    scopes=["produkt_basis", "produkt", "qs", "bau_asbuilt", "betrieb", "rueckbau"],
                    perms=["dashboard", "abnahme", "export", "maengel", "abrechnung_pruefen", "dokumente"]),
    "rueckbau": dict(label="Rückbauunternehmen", org_types=["rueckbau"],
                     scopes=["produkt_basis", "produkt", "bau_asbuilt", "betrieb", "rueckbau"],
                     perms=["dashboard", "rueckbau"]),
    "gewerk": dict(label="Nachunternehmer / Gewerk", org_types=["nachunternehmer", "hersteller"],
                   scopes=["produkt_basis", "produkt", "fertigung", "qs", "logistik", "bau_asbuilt"],
                   perms=["dashboard", "gewerk", "maengel", "dokumente"]),
    "objektueberwachung": dict(label="Objektüberwachung (Bauüberwachung)", org_types=["objektueberwachung"],
                               scopes=["produkt_basis", "produkt", "qs", "logistik", "bau_asbuilt", "bau", "betrieb"],
                               perms=["dashboard", "objektueberwachung", "pruefen", "maengel", "abrechnung_pruefen",
                                      "dokumente", "export"]),
    "gast": dict(label="Öffentlich (ohne Anmeldung)", org_types=["*"], scopes=["produkt_basis"], perms=[]),
}

ORG_TYPES = {"hersteller": "Hersteller", "spedition": "Spedition", "bauunternehmen": "Bauunternehmen / GU",
             "roboterbetreiber": "Roboterbetreiber", "vermessung": "Vermessung / Prüfung",
             "eigentuemer": "Eigentümer / Hausverwaltung", "rueckbau": "Rückbauunternehmen", "plattform": "Plattformbetreiber",
             "nachunternehmer": "Nachunternehmer / Gewerk", "objektueberwachung": "Objektüberwachung / Bauüberwachung"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs(id INTEGER PRIMARY KEY, name TEXT UNIQUE, type TEXT);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, name TEXT, org_id INTEGER,
  role TEXT, pw TEXT, active INTEGER DEFAULT 1, created TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, created REAL, last REAL, agent TEXT);
CREATE TABLE IF NOT EXISTS robots(id TEXT PRIMARY KEY, name TEXT, org_id INTEGER, mode TEXT, token TEXT,
  last_seen REAL, status TEXT, info TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, t TEXT, user TEXT, org TEXT, role TEXT,
  action TEXT, object TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY, user_id INTEGER, art TEXT, expires REAL, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, t TEXT, an TEXT, betreff TEXT, text TEXT, status TEXT);
"""
# Spalten, die nach v2 dazugekommen sind (bestehende Datenbanken werden beim Start ergänzt)
USER_COLUMNS = {"email": "TEXT", "email_verified": "INTEGER DEFAULT 0", "status": "TEXT DEFAULT 'aktiv'",
                "provider": "TEXT DEFAULT 'passwort'", "google_sub": "TEXT", "wunsch": "TEXT", "last_login": "TEXT",
                "failed": "INTEGER DEFAULT 0", "locked_until": "REAL DEFAULT 0"}
DEMO_NAMES = ("admin", "werk", "fahrer", "fahrer2", "bauleitung", "polier", "operator", "pruefer", "fm", "rueckbau", "bauherr", "nu", "ou")
LOCK_AFTER, LOCK_SECONDS = 5, 15 * 60

SESSION_TTL = 12 * 3600


def hash_pw(pw: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return salt.hex() + "$" + h.hex()


def check_pw(pw: str, stored: str) -> bool:
    try:
        s, h = stored.split("$")
        return hmac.compare_digest(hash_pw(pw, bytes.fromhex(s)).split("$")[1], h)
    except Exception:
        return False


class User(dict):
    """Angemeldete Person (oder Gast)."""

    @property
    def scopes(self) -> set:
        s = set(ROLES[self["role"]]["scopes"])
        if "bau" in s:
            s.add("bau_asbuilt")
        if "produkt" in s:
            s.add("produkt_basis")
        return s

    @property
    def perms(self) -> set:
        return set(ROLES[self["role"]]["perms"])

    def can(self, perm) -> bool:
        return perm in self.perms

    def sees(self, scope) -> bool:
        return scope in self.scopes

    @property
    def is_guest(self):
        return self["role"] == "gast"

    def public(self):
        return {"username": self.get("username"), "name": self.get("name"), "email": self.get("email"),
                "provider": self.get("provider"), "has_pw": self.get("has_pw"), "role": self["role"],
                "role_label": ROLES[self["role"]]["label"], "org": self.get("org"), "org_id": self.get("org_id"),
                "org_type": self.get("org_type"), "scopes": sorted(self.scopes), "perms": sorted(self.perms)}


GUEST = User(username=None, name="Gast", role="gast", org=None, org_id=None, org_type=None)


class AuthStore:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.c = sqlite3.connect(str(path), check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.executescript(SCHEMA)
        cols = {r[1] for r in self.c.execute("PRAGMA table_info(users)")}
        for col, typ in USER_COLUMNS.items():
            if col not in cols:
                self.c.execute(f"ALTER TABLE users ADD COLUMN {col} {typ}")
        self.c.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(lower(email)) WHERE email IS NOT NULL")
        self.c.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_google ON users(google_sub) WHERE google_sub IS NOT NULL")
        self.c.commit()
        if not self.q("SELECT 1 FROM users LIMIT 1"):
            self.seed()

    def q(self, sql, a=()):
        with self.lock:
            return [dict(r) for r in self.c.execute(sql, a).fetchall()]

    def one(self, sql, a=()):
        r = self.q(sql, a)
        return r[0] if r else None

    def x(self, sql, a=()):
        with self.lock:
            cur = self.c.execute(sql, a)
            self.c.commit()
            return cur

    def setting(self, k, default=None):
        r = self.one("SELECT v FROM settings WHERE k=?", (k,))
        return json.loads(r["v"]) if r else default

    def set_setting(self, k, v):
        self.x("INSERT INTO settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))

    # ------------------------------------------------------------------ Demo-Daten
    def seed(self):
        """Erststart. DEMO_USERS=0 -> nur ein Administrator (Passwort aus ADMIN_PASSWORD oder zufällig, steht im Log)."""
        if os.environ.get("DEMO_USERS", "1") == "0":
            self.x("INSERT OR IGNORE INTO orgs(name,type) VALUES(?,?)", ("Plattformbetreiber", "plattform"))
            oid = self.one("SELECT id FROM orgs WHERE name='Plattformbetreiber'")["id"]
            pw = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(10)
            self.x("INSERT INTO users(username,name,org_id,role,pw,active,created) VALUES(?,?,?,?,?,1,?)",
                   ("admin", "Administrator", oid, "admin", hash_pw(pw), datetime.now().isoformat(timespec="seconds")))
            if not os.environ.get("ADMIN_PASSWORD"):
                print(f"\n[auth] Erster Start ohne Demo-Konten. Admin-Zugang:  admin / {pw}   (bitte sofort ändern)\n")
            for rid, name in (("R1", "Ziegelroboter 1"), ("R2", "Ziegelroboter 2")):
                self.x("INSERT OR IGNORE INTO robots VALUES(?,?,?,?,?,?,?,?)", (rid, name, oid, "sim", secrets.token_urlsafe(18), None, "bereit", "{}"))
            self.set_setting("mode", "simulation")
            self.set_setting("demo_logins", False)
            return
        orgs = [("Plattform (THA Demo)", "plattform"), ("Ziegelwerk A GmbH", "hersteller"), ("Spedition Huber", "spedition"),
                ("Spedition Nord", "spedition"), ("Bau Mustermann GmbH", "bauunternehmen"), ("RoboBau Systems", "roboterbetreiber"),
                ("Vermessung Schmid", "vermessung"), ("Hausverwaltung Lech", "eigentuemer"), ("Rückbau Kreislauf GmbH", "rueckbau"),
                ("Holzbau Allgäu GmbH", "nachunternehmer"), ("Ingenieurbüro Objektüberwachung Lech", "objektueberwachung")]
        for n, t in orgs:
            self.x("INSERT OR IGNORE INTO orgs(name,type) VALUES(?,?)", (n, t))
        oid = {r["name"]: r["id"] for r in self.q("SELECT * FROM orgs")}
        users = [("admin", "Administratorin", "Plattform (THA Demo)", "admin"),
                 ("werk", "Werk – Qualitätssicherung", "Ziegelwerk A GmbH", "werk"),
                 ("fahrer", "Fahrer Spedition Huber", "Spedition Huber", "spedition"),
                 ("fahrer2", "Fahrer Spedition Nord", "Spedition Nord", "spedition"),
                 ("bauleitung", "Bauleiterin", "Bau Mustermann GmbH", "bauleitung"),
                 ("polier", "Polier / Lager", "Bau Mustermann GmbH", "polier"),
                 ("operator", "Roboter-Operator", "RoboBau Systems", "roboter"),
                 ("pruefer", "Vermesser", "Vermessung Schmid", "pruefer"),
                 ("fm", "Hausverwaltung", "Hausverwaltung Lech", "fm"),
                 ("bauherr", "Bauherrin", "Hausverwaltung Lech", "bauherr"),
                 ("rueckbau", "Rückbau-Leitung", "Rückbau Kreislauf GmbH", "rueckbau"),
                 ("nu", "Projektleiter Holzbau", "Holzbau Allgäu GmbH", "gewerk"),
                 ("ou", "Objektüberwachung", "Ingenieurbüro Objektüberwachung Lech", "objektueberwachung")]
        for u, n, o, r in users:
            self.x("INSERT OR IGNORE INTO users(username,name,org_id,role,pw,active,created) VALUES(?,?,?,?,?,1,?)",
                   (u, n, oid[o], r, hash_pw((os.environ.get("ADMIN_PASSWORD") or "demo") if u == "admin" else "demo"),
                    datetime.now().isoformat(timespec="seconds")))
        for rid, name in (("R1", "Ziegelroboter 1"), ("R2", "Ziegelroboter 2")):
            self.x("INSERT OR IGNORE INTO robots VALUES(?,?,?,?,?,?,?,?)",
                   (rid, name, oid["RoboBau Systems"], "sim", secrets.token_urlsafe(18), None, "bereit", "{}"))
        self.set_setting("mode", "simulation")
        self.set_setting("demo_logins", True)

    # ------------------------------------------------------------------ Sessions
    def user_by_id(self, uid):
        r = self.one("SELECT u.*, o.name org, o.type org_type FROM users u LEFT JOIN orgs o ON o.id=u.org_id WHERE u.id=?", (uid,))
        if not r:
            return None
        r["has_pw"] = bool(r.pop("pw", None))
        return User(r)

    def find_login(self, ident):
        ident = (ident or "").strip()
        return self.one("SELECT * FROM users WHERE username=? OR (email IS NOT NULL AND lower(email)=lower(?))", (ident, ident))

    def login(self, ident, pw, agent=""):
        """Anmeldung mit Benutzername ODER E-Mail. Rückgabe (token, user, grund)."""
        r = self.find_login(ident)
        if not r:
            check_pw(pw, hash_pw("x"))            # gleiche Laufzeit, damit man unbekannte Konten nicht erkennt
            return None, None, "falsch"
        if (r.get("locked_until") or 0) > time.time():
            return None, None, "gesperrt_zeit"
        if not r["pw"] or not check_pw(pw, r["pw"]):
            n = (r.get("failed") or 0) + 1
            self.x("UPDATE users SET failed=?, locked_until=? WHERE id=?",
                   (0 if n >= LOCK_AFTER else n, time.time() + LOCK_SECONDS if n >= LOCK_AFTER else 0, r["id"]))
            return None, None, "falsch"
        self.x("UPDATE users SET failed=0, locked_until=0 WHERE id=?", (r["id"],))
        if r.get("status") == "wartet":
            return None, None, "unbestaetigt" if r.get("email") and not r.get("email_verified") else "wartet"
        if not r["active"] or r.get("status") not in (None, "aktiv"):
            return None, None, "deaktiviert"
        return self.new_session(r["id"], agent) + ("ok",)

    def new_session(self, uid, agent=""):
        tok = secrets.token_urlsafe(32)
        now = time.time()
        self.x("INSERT INTO sessions VALUES(?,?,?,?,?)", (tok, uid, now, now, (agent or "")[:200]))
        self.x("UPDATE users SET last_login=? WHERE id=?", (datetime.now().isoformat(timespec="seconds"), uid))
        return tok, self.user_by_id(uid)

    def session_user(self, tok):
        if not tok:
            return None
        s = self.one("SELECT * FROM sessions WHERE token=?", (tok,))
        if not s or time.time() - s["last"] > SESSION_TTL:
            return None
        self.x("UPDATE sessions SET last=? WHERE token=?", (time.time(), tok))
        u = self.user_by_id(s["user_id"])
        return u if u and u.get("active") and u.get("status") in (None, "aktiv") else None

    def change_password(self, uid, old, new):
        r = self.one("SELECT pw FROM users WHERE id=?", (uid,))
        if not r or (r["pw"] and not check_pw(old, r["pw"])):    # Google-Konten ohne Passwort dürfen eins setzen
            return False
        self.x("UPDATE users SET pw=? WHERE id=?", (hash_pw(new), uid))
        return True

    def active_admins(self):
        return [r["id"] for r in self.q("SELECT id FROM users WHERE role='admin' AND active=1")]

    def logout(self, tok):
        self.x("DELETE FROM sessions WHERE token=?", (tok,))

    # ------------------------------------------------------------------ Audit
    def audit(self, user, action, obj="", detail=""):
        self.x("INSERT INTO audit(t,user,org,role,action,object,detail) VALUES(?,?,?,?,?,?,?)",
               (datetime.now().isoformat(timespec="seconds"), user.get("username") or "gast", user.get("org") or "",
                user["role"], action, obj, detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)))

    # ------------------------------------------------------------------ Roboter
    def robot_by_token(self, rid, tok):
        r = self.one("SELECT * FROM robots WHERE id=?", (rid,))
        return r if r and tok and hmac.compare_digest(r["token"], tok) else None

    def robots(self):
        out = []
        for r in self.q("SELECT r.*, o.name org FROM robots r LEFT JOIN orgs o ON o.id=r.org_id ORDER BY r.id"):
            r["online"] = bool(r["last_seen"] and time.time() - r["last_seen"] < 15)
            r["info"] = json.loads(r["info"] or "{}")
            out.append(r)
        return out


STORE = AuthStore(settings.data_dir / "auth.sqlite")
COOKIE = "bk_session"


# ---------------------------------------------------------------------------- FastAPI-Abhängigkeiten
def current_user(request: Request) -> User:
    tok = request.cookies.get(COOKIE) or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    return STORE.session_user(tok) or GUEST


def require(*perms):
    def dep(user: User = Depends(current_user)) -> User:
        if user.is_guest:
            raise HTTPException(401, "Bitte anmelden.")
        if perms and not any(user.can(p) for p in perms):
            raise HTTPException(403, f"Keine Berechtigung ({', '.join(perms)}) für Rolle „{ROLES[user['role']]['label']}“.")
        return user
    return dep


def mode() -> str:
    return STORE.setting("mode", "simulation")
