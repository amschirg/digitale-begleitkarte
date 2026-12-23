"""Nachrichtenbus. Intern als einfache Liste, optional zusätzlich ein echter MQTT-Broker.

Setze MQTT_URL=mqtt://localhost:1883 und installiere paho-mqtt, dann landet jedes
Ereignis und jede Roboter-Telemetrie als MQTT-Nachricht auf dem Broker
(Topics: begleitkarte/events/<phase>/<bizStep>, begleitkarte/telemetrie/<roboter>).
"""
import json
import threading
from urllib.parse import urlparse

from app.config import settings

_client = None
_lock = threading.Lock()
_listeners = []


def _connect():
    global _client
    if not settings.mqtt_url:
        return None
    try:
        import paho.mqtt.client as mqtt
        u = urlparse(settings.mqtt_url)
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="begleitkarte-prototyp")
        c.connect(u.hostname or "localhost", u.port or 1883, 30)
        c.loop_start()
        _client = c
        print(f"[bus] MQTT verbunden: {settings.mqtt_url}")
    except Exception as exc:          # Broker optional – Prototyp läuft auch ohne
        print(f"[bus] MQTT nicht verfügbar ({exc}); nur interner Bus aktiv")
    return _client


def subscribe(fn):
    _listeners.append(fn)


def publish(topic: str, payload: dict):
    for fn in list(_listeners):
        try:
            fn(topic, payload)
        except Exception:
            pass
    if settings.mqtt_url:
        with _lock:
            c = _client or _connect()
        if c:
            c.publish(topic, json.dumps(payload, ensure_ascii=False, default=str), qos=0)
