"""Schnittstelle für ECHTE Roboter (REST, optional MQTT).

Ablauf aus Sicht des Roboters
  1. GET  /api/robot/{id}/auftrag      -> offene Elemente des zugewiesenen Abschnitts mit Soll-Pose (Projekt-KS, m)
  2. für jedes Element: Palette scannen, Stein greifen, setzen, Ist-Pose messen
     POST /api/robot/{id}/verlegt      {guid, istPose:{x,y,z,rz}, sscc, sensor:{...}, ok}
  3. POST /api/robot/{id}/heartbeat    {status, pose, batterie}     (alle paar Sekunden)
  4. POST /api/robot/{id}/stoerung     {guid, grund}                 (Stopp, Mensch muss eingreifen)
Authentifizierung: Header  X-Robot-Token: <Token aus der Admin-Seite>

Per MQTT (wenn MQTT_URL gesetzt): der Roboter publiziert dieselben JSON-Nachrichten auf
  begleitkarte/roboter/{id}/verlegt | heartbeat | stoerung   (mit Feld "token")
und erhält Aufträge auf begleitkarte/roboter/{id}/auftrag.
"""
import json
import time

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app.auth import STORE
from app.bau.service import BauError

router = APIRouter(prefix="/api/robot", tags=["Roboter-API"])
P = None          # wird von main.py gesetzt


class Pose(BaseModel):
    x: float
    y: float
    z: float
    rz: float | None = None


class Verlegt(BaseModel):
    guid: str
    istPose: Pose | None = None
    sscc: str | None = None
    sensor: dict | None = None
    ok: bool = True


class Heartbeat(BaseModel):
    status: str = "bereit"
    pose: dict | None = None
    batterie: float | None = None


class Stoerung(BaseModel):
    guid: str | None = None
    grund: str = "Störung"


def _auth(rid, token):
    r = STORE.robot_by_token(rid, token)
    if not r:
        raise HTTPException(401, "Roboter-ID oder Token ungültig")
    if r["mode"] != "real":
        raise HTTPException(409, f"{rid} ist auf „Simulation“ gestellt. In der Admin-Seite auf „echt“ umstellen.")
    STORE.x("UPDATE robots SET last_seen=? WHERE id=?", (time.time(), rid))
    return r


def _actor(r):
    return {"name": r["name"], "org": r.get("org") or "", "rolle": "Roboter", "quelle": "roboter-api", "roboter": r["id"]}


def handle_verlegt(rid, data: dict, r):
    P.events.set_actor(_actor(r))
    try:
        res = P.bau.record_installation(rid, data["guid"], ist=data.get("istPose"), sscc=data.get("sscc"),
                                        sensor=data.get("sensor"), ok=data.get("ok", True))
    except BauError as exc:
        raise HTTPException(409, str(exc))
    finally:
        P.events.set_actor(None)
    return res


@router.get("/{rid}/auftrag")
def auftrag(rid: str, x_robot_token: str = Header(None)):
    _auth(rid, x_robot_token)
    return P.bau.auftrag(rid)


@router.post("/{rid}/verlegt")
def verlegt(rid: str, body: Verlegt, x_robot_token: str = Header(None)):
    r = _auth(rid, x_robot_token)
    d = body.model_dump()
    if d.get("istPose"):
        d["istPose"] = {k: v for k, v in d["istPose"].items() if v is not None}
    return handle_verlegt(rid, d, r)


@router.post("/{rid}/heartbeat")
def heartbeat(rid: str, body: Heartbeat, x_robot_token: str = Header(None)):
    _auth(rid, x_robot_token)
    STORE.x("UPDATE robots SET status=?, info=? WHERE id=?", (body.status, json.dumps(body.model_dump()), rid))
    P.set_robot(rid, status=f"{body.status} (echt)")
    return {"ok": True, "auftrag_offen": (P.bau.auftrag(rid).get("auftrag") or {}).get("offen", 0)}


@router.post("/{rid}/stoerung")
def stoerung(rid: str, body: Stoerung, x_robot_token: str = Header(None)):
    r = _auth(rid, x_robot_token)
    iss = P.issue("roboter", f"{rid}: {body.grund}", [body.guid] if body.guid else [])
    P.events.capture("ObjectEvent", "inspecting", phase="bau", disposition="non_conformant",
                     summary=f"{rid} meldet Störung: {body.grund}", subjects=[f"robot:{rid}"] + ([f"el:{body.guid}"] if body.guid else []),
                     read_point=f"urn:baustelle:demo-haus:{rid.lower()}", extra={"issue": iss, "typ": "roboter"}, actor=_actor(r))
    P.set_robot(rid, status=f"Störung: {body.grund}")
    return {"ok": True, "issue": iss}


# ---------------------------------------------------------------------------- MQTT-Brücke (optional)
def start_mqtt():
    from app.config import settings
    if not settings.mqtt_url:
        return
    try:
        import paho.mqtt.client as mqtt
        from urllib.parse import urlparse
        u = urlparse(settings.mqtt_url)
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="begleitkarte-roboter-bridge")

        def on_message(client, userdata, msg):
            try:
                _, _, rid, kind = msg.topic.split("/")
                data = json.loads(msg.payload)
                r = STORE.robot_by_token(rid, data.get("token"))
                if not r or r["mode"] != "real":
                    return
                STORE.x("UPDATE robots SET last_seen=? WHERE id=?", (time.time(), rid))
                if kind == "verlegt":
                    handle_verlegt(rid, data, r)
                elif kind == "heartbeat":
                    STORE.x("UPDATE robots SET status=?, info=? WHERE id=?", (data.get("status", "bereit"), json.dumps(data), rid))
                elif kind == "stoerung":
                    stoerung(rid, Stoerung(**{k: data[k] for k in ("guid", "grund") if k in data}), data.get("token"))
            except Exception as exc:          # Fehler einzelner Nachrichten dürfen die Brücke nicht stoppen
                print(f"[mqtt] Nachricht {msg.topic} verworfen: {exc}")

        c.on_message = on_message
        c.connect(u.hostname or "localhost", u.port or 1883, 30)
        for t in ("verlegt", "heartbeat", "stoerung"):
            c.subscribe(f"begleitkarte/roboter/+/{t}")
        c.loop_start()
        print("[mqtt] Roboter-Brücke aktiv")
    except Exception as exc:
        print(f"[mqtt] Roboter-Brücke nicht gestartet: {exc}")
