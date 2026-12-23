"""Firmenprofile der Projektbeteiligten.

Jede Firma hat ein Profil (Adresse, Ansprechpartner, Leistungen, Zertifikate, Logo) und eine Projektbilanz:
wie viele Einträge sie zu den Begleitkarten beigetragen hat, welche Roboter sie betreibt, welche Lieferungen sie fährt usw.
Lesen dürfen alle angemeldeten Personen (Kontaktdaten der Beteiligten), Mitgliederlisten mit E-Mail nur der Admin und die Firma selbst.
Bearbeiten dürfen der Administrator und Mitglieder der Firma mit Dashboard-Zugang.
"""
import json
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from app.auth import ORG_TYPES, ROLES, STORE, User, require
from app.config import settings

router = APIRouter(tags=["Firmen"])
P = None

FIELDS = ["kurzname", "strasse", "plz", "ort", "telefon", "email", "website", "ansprechpartner", "beschreibung",
          "leistungen", "zertifikate", "ustid"]
DEMO = {
    "Ziegelwerk A GmbH": dict(kurzname="Ziegelwerk A", strasse="Tonweg 12", plz="86899", ort="Landsberg (fiktiv)", telefon="+49 8191 555-100",
                              email="info@ziegelwerk-a.example", website="https://ziegelwerk-a.example", ansprechpartner="Werks-QS",
                              beschreibung="Hersteller von Planziegeln und Ziegelstürzen. Werkseigene Produktionskontrolle mit Labor, Tunnelofen 1 + 2.",
                              leistungen="Planziegel 17,5–36,5 cm\nZiegel-Flachstürze\nDünnbettmörtel\nPalettierung mit GS1-Etikett (SSCC + QR)",
                              zertifikate="ISO 9001\nCE nach EN 771-1 (Leistungserklärung)\nEPD nach EN 15804", ustid="DE000000001"),
    "Spedition Huber": dict(kurzname="Huber", strasse="Logistikring 3", plz="86153", ort="Augsburg (fiktiv)", telefon="+49 821 555-200",
                            email="dispo@huber.example", ansprechpartner="Disposition", beschreibung="Baustofflogistik mit Kran-LKW.",
                            leistungen="Baustellenbelieferung\nKranentladung", zertifikate="ADR-Schulung"),
    "Spedition Nord": dict(kurzname="Nord", strasse="Hafenstraße 8", plz="86368", ort="Gersthofen (fiktiv)", telefon="+49 821 555-210",
                           email="kontakt@spedition-nord.example", ansprechpartner="Disposition", leistungen="Teil- und Komplettladungen"),
    "Bau Mustermann GmbH": dict(kurzname="Mustermann", strasse="Am Bauhof 1", plz="86159", ort="Augsburg (fiktiv)", telefon="+49 821 555-300",
                                email="bauleitung@mustermann.example", website="https://mustermann.example", ansprechpartner="Bauleitung",
                                beschreibung="Generalunternehmer für Wohn- und Gewerbebau. Pilotprojekt robotische Mauerwerkserstellung mit Digitalem Zwilling.",
                                leistungen="Rohbau / Mauerwerk\nBauleitung\nBaustellenlogistik", zertifikate="ISO 9001\nSCC**", ustid="DE000000002"),
    "RoboBau Systems": dict(kurzname="RoboBau", strasse="Technologiepark 5", plz="86159", ort="Augsburg (fiktiv)", telefon="+49 821 555-400",
                            email="service@robobau.example", ansprechpartner="Roboter-Operator", beschreibung="Betrieb von Ziegelverlegerobotern auf der Baustelle.",
                            leistungen="Robotische Verlegung\nSensorprüfung je Stein\nÜbergabepakete zwischen Robotern", zertifikate="CE (Maschinenrichtlinie)"),
    "Vermessung Schmid": dict(kurzname="Schmid", strasse="Messweg 2", plz="86150", ort="Augsburg (fiktiv)", telefon="+49 821 555-500",
                              email="buero@vermessung-schmid.example", ansprechpartner="Vermessung", leistungen="Laserscan\nSoll-Ist-Vergleich\nBCF-Prüfberichte"),
    "Hausverwaltung Lech": dict(kurzname="HV Lech", strasse="Lechufer 20", plz="86161", ort="Augsburg (fiktiv)", telefon="+49 821 555-600",
                                email="verwaltung@hv-lech.example", ansprechpartner="Objektbetreuung", beschreibung="Eigentümervertretung und Facility Management.",
                                leistungen="Objektbetreuung\nInstandhaltung\nGewährleistungsverfolgung"),
    "Rückbau Kreislauf GmbH": dict(kurzname="Kreislauf", strasse="Recyclinghof 4", plz="86368", ort="Gersthofen (fiktiv)", telefon="+49 821 555-700",
                                   email="info@kreislauf.example", ansprechpartner="Rückbauleitung", beschreibung="Selektiver Rückbau und Wiederverwendung von Bauteilen.",
                                   leistungen="Selektiver Rückbau\nRe-Use von Mauersteinen\nRecycling", zertifikate="Entsorgungsfachbetrieb"),
}


def migrate():
    cols = {r["name"] for r in STORE.q("PRAGMA table_info(orgs)")}
    for c in FIELDS + ["logo", "geaendert"]:
        if c not in cols:
            STORE.x(f"ALTER TABLE orgs ADD COLUMN {c} TEXT")
    if not STORE.setting("firmen_demo"):
        for name, d in DEMO.items():
            o = STORE.one("SELECT * FROM orgs WHERE name=?", (name,))
            if o and not o.get("ort"):
                STORE.x(f"UPDATE orgs SET {', '.join(k + '=?' for k in d)} WHERE id=?", (*d.values(), o["id"]))
        STORE.set_setting("firmen_demo", True)


migrate()


def _may_edit(user, org_id):
    return user.can("admin") or (user.get("org_id") == org_id and user.can("dashboard"))


def _stats(org):
    out = {"ereignisse": 0, "taetigkeiten": [], "letzte": None}
    if P is None:
        return out
    rows = P.db.q("""SELECT biz_step, COUNT(*) n, MAX(event_time) t FROM events
                     WHERE json_extract(body, '$."bk:akteur".org') = ? GROUP BY biz_step ORDER BY n DESC""", (org["name"],))
    out["ereignisse"] = sum(r["n"] for r in rows)
    out["taetigkeiten"] = [{"schritt": r["biz_step"], "n": r["n"]} for r in rows[:8]]
    out["letzte"] = max((r["t"] for r in rows), default=None)
    out["roboter"] = [{"id": r["id"], "name": r["name"], "mode": r["mode"], "online": r["online"]} for r in STORE.robots() if r["org_id"] == org["id"]]
    carriers = P.db.get("carriers") or {}
    out["lieferungen"] = sorted(k for k, v in carriers.items() if v.get("org_id") == org["id"])
    if org["type"] == "hersteller":
        out["chargen"] = P.db.one("SELECT COUNT(*) n, SUM(qs_status='gesperrt') g FROM lots")
    if getattr(P, "maengel", None):
        out["maengel"] = P.db.one("SELECT COUNT(*) n, SUM(status IN ('offen','in_bearbeitung')) offen FROM maengel WHERE org_id=?", (org["id"],))
    return out


@router.get("/api/firmen")
def firmen(user: User = Depends(require())):
    n = {r["org_id"]: r["n"] for r in STORE.q("SELECT org_id, COUNT(*) n FROM users WHERE active=1 GROUP BY org_id")}
    return [{"id": o["id"], "name": o["name"], "kurzname": o.get("kurzname"), "type": o["type"], "type_label": ORG_TYPES.get(o["type"], o["type"]),
             "ort": o.get("ort"), "logo": o.get("logo"), "mitglieder": n.get(o["id"], 0), "eigene": o["id"] == user.get("org_id"),
             "leistungen": (o.get("leistungen") or "").split("\n")[:3]}
            for o in STORE.q("SELECT * FROM orgs ORDER BY type='plattform', name")]


@router.get("/api/firmen/{oid}")
def firma(oid: int, user: User = Depends(require())):
    o = STORE.one("SELECT * FROM orgs WHERE id=?", (oid,))
    if not o:
        raise HTTPException(404, "Firma nicht gefunden")
    intern = user.can("admin") or user.get("org_id") == oid
    members = STORE.q("SELECT id, name, email, role, last_login FROM users WHERE org_id=? AND active=1 ORDER BY name", (oid,))
    o["type_label"] = ORG_TYPES.get(o["type"], o["type"])
    o["mitglieder"] = [{"name": m["name"], "rolle": ROLES.get(m["role"], {}).get("label", m["role"]),
                        **({"email": m["email"], "last_login": m["last_login"]} if intern else {})} for m in members]
    o["darf_bearbeiten"] = _may_edit(user, oid)
    o["eigene"] = user.get("org_id") == oid
    o["projekt"] = _stats(o)
    return o


@router.post("/api/firmen/{oid}")
async def firma_update(oid: int, request: Request, user: User = Depends(require())):
    if not _may_edit(user, oid):
        raise HTTPException(403, "Nur der Administrator oder die Firma selbst kann das Profil bearbeiten.")
    b = await request.json()
    vals = {k: (str(b[k]).strip()[:2000] if b[k] is not None else None) for k in FIELDS if k in b}
    if "website" in vals and vals["website"] and not vals["website"].startswith(("http://", "https://")):
        vals["website"] = "https://" + vals["website"]
    if vals:
        STORE.x(f"UPDATE orgs SET {', '.join(k + '=?' for k in vals)}, geaendert=datetime('now') WHERE id=?", (*vals.values(), oid))
    if user.can("admin") and b.get("name"):
        try:
            STORE.x("UPDATE orgs SET name=? WHERE id=?", (b["name"].strip(), oid))
        except Exception:
            raise HTTPException(409, "Diesen Firmennamen gibt es schon")
    if user.can("admin") and b.get("type") in ORG_TYPES:
        STORE.x("UPDATE orgs SET type=? WHERE id=?", (b["type"], oid))
    STORE.audit(user, "firma:profil", str(oid), list(vals))
    return {"ok": True}


@router.post("/api/firmen/{oid}/logo")
async def firma_logo(oid: int, file: UploadFile = File(...), user: User = Depends(require())):
    if not _may_edit(user, oid):
        raise HTTPException(403, "Keine Berechtigung")
    ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(file.content_type)
    if not ext:
        raise HTTPException(400, "Bitte ein PNG-, JPG- oder WebP-Bild hochladen.")
    data = await file.read()
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(400, "Das Logo darf höchstens 2 MB groß sein.")
    up = settings.data_dir / "uploads"
    up.mkdir(exist_ok=True)
    name = f"logo-{oid}-{uuid.uuid4().hex[:8]}{ext}"
    (up / name).write_bytes(data)
    STORE.x("UPDATE orgs SET logo=? WHERE id=?", (f"/uploads/{name}", oid))
    STORE.audit(user, "firma:logo", str(oid))
    return {"ok": True, "logo": f"/uploads/{name}"}
