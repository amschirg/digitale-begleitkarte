import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class Settings:
    # URL, unter der der Resolver erreichbar ist. Für Handy-Scans im WLAN die LAN-IP eintragen,
    # z. B. BASE_URL=http://192.168.0.23:8000
    base_url = (os.environ.get("BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "http://localhost:8001").rstrip("/")  # Render setzt RENDER_EXTERNAL_URL automatisch
    data_dir = Path(os.environ.get("DATA_DIR", ROOT / "data"))
    # Optional: MQTT-Broker, z. B. mqtt://localhost:1883 (dann werden alle Events dort publiziert)
    mqtt_url = os.environ.get("MQTT_URL", "")
    tz_offset = "+01:00"


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
