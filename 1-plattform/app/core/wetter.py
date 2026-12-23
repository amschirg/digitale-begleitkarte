"""Außenbedingungen auf der Baustelle (Temperatur, Luftfeuchte, Wind, Niederschlag).

Quellen (Einstellung „wetter_quelle“, Standard „auto“):
  * simuliert – reproduzierbarer Wetterverlauf zur Simulationszeit (Klimamittel Augsburg + Tagesgang + Zufall je Tag)
  * echt      – aktuelle Werte vom Standort über Open-Meteo (kostenlos, ohne Schlüssel); bei fehlender Verbindung
                automatisch simuliert („offline“)
  * auto      – Simulation → simuliert, Echtbetrieb → echt
  * Sensor    – Roboter/Baustellensensoren können Messwerte melden (POST /api/robot/{id}/wetter); eine Messung,
                die jünger als 30 Minuten ist, hat im Echtbetrieb Vorrang.

Zu jedem Arbeitsschritt auf der Baustelle (Phase bau/betrieb) wird der Zustand in das EPCIS-Ereignis geschrieben
(bk:bedingungen) und gegen die Ausführungsbedingungen des Gewerks geprüft.
"""
import hashlib
import json
import math
import threading
import time
import urllib.request
from datetime import datetime

# Ausführungsbedingungen je Gewerk (vereinfachte Richtwerte für den Prototyp; maßgeblich sind Norm und Herstellerangaben)
REGELN = {
    "mauerwerk": dict(temp_min=5.0, wind_max=15.0, regen_max=2.0,
                      quelle="Dünnbettmörtel: Verarbeitung ab +5 °C (Herstellerangabe / DIN EN 1996-2); Roboter bis 15 m/s"),
    "beton": dict(temp_min=5.0, regen_max=4.0,
                  quelle="Betonieren ab +5 °C Luft-/Frischbetontemperatur, darunter Winterbaumaßnahmen (DIN EN 13670 / DIN 1045-3)"),
    "fertigteile": dict(wind_max=13.8, temp_min=-5.0,
                        quelle="Kranmontage bis Windstärke 6 (≈ 13,8 m/s), Verguss/Aufbeton ab +5 °C"),
    "holzbau": dict(regen_max=0.2, wind_max=10.0,
                    quelle="Brettsperrholz nur bei trockener Witterung montieren (Feuchteschutz), großflächige Elemente bis 10 m/s"),
    "fenster": dict(temp_min=5.0, regen_max=0.5,
                    quelle="Abdichtungsbänder/Dichtstoffe nach RAL-Montageleitfaden ab +5 °C, trockener Untergrund"),
    "fassade": dict(temp_min=5.0, temp_max=30.0, regen_max=0.0, rh_max=90.0,
                    quelle="Putz- und Klebearbeiten zwischen +5 und +30 °C, kein Niederschlag (DIN 18550 / Herstellerangaben)"),
    "stahlbau": dict(wind_max=13.8, temp_min=-10.0,
                     quelle="Kranmontage bis Windstärke 6 (≈ 13,8 m/s); Schweißen auf der Baustelle ab −10 °C mit Vorwärmen (EN 1090-2)"),
    "glas": dict(wind_max=10.0, regen_max=0.5, temp_min=5.0,
                 quelle="Großflächige Scheiben mit Glassauger bis 10 m/s; Dichtstoffe/Verklotzung ab +5 °C, trocken (Herstellerangaben, DIN 18008)"),
    "ausbau": dict(temp_min=0.0, quelle="Innenarbeiten im geschlossenen Gebäude – Außenwert nur als Frostgrenze"),
    "trockenbau": dict(temp_min=0.0, rh_max=95.0,
                       quelle="Gipsplatten: Verarbeitung ab +10 °C Raumtemperatur, Gebäude geschlossen (DIN 18181) – Außenwert hier nur als Frost-/Feuchtegrenze"),
    "tga": dict(temp_min=0.0, quelle="Druckprüfung wassergefüllter Leitungen nur frostfrei"),
}
LAT, LON, ORT = 48.3705, 10.8978, "Augsburg"


def _rnd(*key):
    """Deterministische Zufallszahl 0..1 aus einem Schlüssel."""
    return int(hashlib.md5("|".join(map(str, key)).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


class Wetter:
    def __init__(self, P):
        self.P = P
        self.lock = threading.Lock()
        self._cache = {}          # (lat, lon) -> (zeit, daten)
        self.sensor = None        # letzte Sensormessung {"temp":.., "t": time.time(), ...}

    # ------------------------------------------------------------ Einstellungen
    def standort(self):
        s = self.P.db.get("wetter_standort") or {}
        return {"lat": float(s.get("lat", LAT)), "lon": float(s.get("lon", LON)), "ort": s.get("ort", ORT)}

    def quelle(self):
        from app.auth import STORE
        q = STORE.setting("wetter_quelle", "auto")
        if q == "auto":
            return "echt" if self.P.mode() == "live" else "simuliert"
        return q

    # ------------------------------------------------------------ Simulation
    def simuliert(self, dt: datetime):
        doy = dt.timetuple().tm_yday
        day = dt.strftime("%Y%m%d")
        mittel = 8.6 - 9.4 * math.cos(2 * math.pi * (doy - 18) / 365)            # Klimamittel Augsburg (vereinfacht)
        abw = (_rnd("t", day) - 0.5) * 7 + (_rnd("t", dt.strftime("%Y%W")) - 0.5) * 5   # Wetterlage des Tages / der Woche
        amp = 3.5 + 3.0 * _rnd("a", day)
        h = dt.hour + dt.minute / 60
        temp = mittel + abw + amp * math.sin(2 * math.pi * (h - 9) / 24) + (_rnd("h", day, dt.hour) - 0.5) * 0.8
        regentag = _rnd("r", day) < 0.36
        regen = 0.0
        if regentag and _rnd("rh", day, dt.hour // 3) < 0.45:
            regen = round(0.2 + 2.6 * _rnd("rm", day, dt.hour) ** 2, 1)
        rh = 78 - 2.2 * (temp - mittel) + (12 if regen else 0) + (_rnd("f", day, dt.hour) - 0.5) * 8
        wind = 1.5 + 4.5 * _rnd("w", day) ** 1.6 + 2.5 * _rnd("wh", day, dt.hour) + (3 if regen else 0)
        return {"temp": round(temp, 1), "rh": round(max(30, min(99, rh))), "wind": round(wind, 1), "regen": regen,
                "quelle": "simuliert", "zeit": dt.isoformat(timespec="minutes"), "ort": self.standort()["ort"]}

    # ------------------------------------------------------------ Echte Daten (Open-Meteo)
    def echt(self):
        s = self.standort()
        key = (round(s["lat"], 3), round(s["lon"], 3))
        with self.lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < 600:
                return dict(hit[1])
        url = (f"https://api.open-meteo.com/v1/forecast?latitude={key[0]}&longitude={key[1]}"
               "&current=temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m&wind_speed_unit=ms&timezone=auto")
        with urllib.request.urlopen(url, timeout=6) as r:
            c = json.loads(r.read())["current"]
        d = {"temp": c["temperature_2m"], "rh": c["relative_humidity_2m"], "wind": c["wind_speed_10m"],
             "regen": c["precipitation"], "quelle": "Open-Meteo", "zeit": c["time"], "ort": s["ort"]}
        with self.lock:
            self._cache[key] = (time.time(), d)
        return dict(d)

    def vorhersage(self):
        """Stundenwerte der nächsten 48 h (nur echte Daten); für die Planung in der Objektüberwachung."""
        s = self.standort()
        url = (f"https://api.open-meteo.com/v1/forecast?latitude={s['lat']}&longitude={s['lon']}"
               "&hourly=temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m&wind_speed_unit=ms"
               "&forecast_days=2&timezone=auto")
        with urllib.request.urlopen(url, timeout=6) as r:
            h = json.loads(r.read())["hourly"]
        return [{"zeit": t, "temp": a, "rh": b, "regen": c, "wind": d}
                for t, a, b, c, d in zip(h["time"], h["temperature_2m"], h["relative_humidity_2m"], h["precipitation"], h["wind_speed_10m"])]

    # ------------------------------------------------------------ Abfrage
    def aktuell(self, dt: datetime | None = None):
        dt = dt or self.P.clock.now()
        if self.quelle() == "echt":
            if self.sensor and time.time() - self.sensor["t"] < 1800:
                return {k: v for k, v in self.sensor.items() if k != "t"}
            try:
                return self.echt()
            except Exception:  # noqa: BLE001 – keine Verbindung: Simulation als Ersatz
                d = self.simuliert(datetime.now())
                d["quelle"] = "simuliert (Open-Meteo nicht erreichbar)"
                return d
        return self.simuliert(dt)

    def verlauf(self, start: datetime, stunden: int):
        from datetime import timedelta
        return [self.simuliert(start + timedelta(hours=i)) for i in range(stunden)]

    @staticmethod
    def pruefen(gewerk: str, w: dict):
        r = REGELN.get(gewerk) or {}
        v = []
        if "temp_min" in r and w["temp"] < r["temp_min"]:
            v.append(f"{w['temp']:.1f} °C < {r['temp_min']:g} °C")
        if "temp_max" in r and w["temp"] > r["temp_max"]:
            v.append(f"{w['temp']:.1f} °C > {r['temp_max']:g} °C")
        if "wind_max" in r and w["wind"] > r["wind_max"]:
            v.append(f"Wind {w['wind']:.1f} m/s > {r['wind_max']:g} m/s")
        if "regen_max" in r and w["regen"] > r["regen_max"]:
            v.append(f"Niederschlag {w['regen']:g} mm/h")
        if "rh_max" in r and w["rh"] > r["rh_max"]:
            v.append(f"Luftfeuchte {w['rh']:.0f} % > {r['rh_max']:g} %")
        return v

    def bedingungen(self, gewerk: str | None = None, dt: datetime | None = None):
        """Zustand + Prüfung für ein EPCIS-Ereignis."""
        w = self.aktuell(dt)
        if gewerk:
            v = self.pruefen(gewerk, w)
            w.update(gewerk=gewerk, ok=not v, verstoesse=v)
        return w


def kurz(w: dict | None) -> str:
    """Kurzform für Karte und Kompakt-QR, z. B. „7,2 °C · 81 % · 3,1 m/s · trocken“."""
    if not w:
        return ""
    s = f"{w['temp']:.1f} °C · {w['rh']:.0f} % rF · {w['wind']:.1f} m/s · " + (f"{w['regen']:g} mm/h" if w.get("regen") else "trocken")
    s = s.replace(".", ",")
    if w.get("ok") is False:
        s += " · ⚠ " + "; ".join(w.get("verstoesse", []))
    return s


def qr_code(w: dict | None) -> str:
    """Sehr kurze Form für den Kompakt-QR: W7C81R0 (Temperatur, rF, Regen in 1/10 mm) + X bei Verstoß."""
    if not w:
        return ""
    return f"W{round(w['temp'])}C{round(w['rh'])}R{round(10 * (w.get('regen') or 0))}{'X' if w.get('ok') is False else ''}"
