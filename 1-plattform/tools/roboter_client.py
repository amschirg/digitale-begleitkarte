#!/usr/bin/env python3
"""Vorlage für die Anbindung eines ECHTEN Roboters an die Begleitkarte-Plattform (nur Python-Standardbibliothek).

Ohne Hardware verhält sich das Skript wie ein Roboter (Ist-Pose = Soll-Pose + Messrauschen).
Für den echten Roboter die beiden markierten Funktionen ersetzen (z. B. ROS-2-Action / MoveIt / Roboter-SDK).

Benutzung
  1. Admin-Seite (/admin) -> Roboter R1 auf „echt“ stellen, Token kopieren
  2. Dashboard / Scanner-App: Abschnitt an R1 vergeben
  3. python tools/roboter_client.py --url http://localhost:8000 --id R1 --token <TOKEN>
"""
import argparse
import json
import random
import time
import urllib.error
import urllib.request


class Plattform:
    def __init__(self, url, rid, token):
        self.url, self.rid, self.token = url.rstrip("/"), rid, token

    def _req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.url}/api/robot/{self.rid}/{path}", data=data, method=method,
                                     headers={"X-Robot-Token": self.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{e.code}: {json.loads(e.read() or b'{}').get('detail', e.reason)}")

    def auftrag(self):
        return self._req("GET", "auftrag")

    def verlegt(self, guid, ist, sscc=None, sensor=None, ok=True):
        return self._req("POST", "verlegt", {"guid": guid, "istPose": ist, "sscc": sscc, "sensor": sensor, "ok": ok})

    def heartbeat(self, status, pose=None):
        return self._req("POST", "heartbeat", {"status": status, "pose": pose})

    def stoerung(self, grund, guid=None):
        return self._req("POST", "stoerung", {"grund": grund, "guid": guid})


# ======================================================================= HIER DEN ECHTEN ROBOTER EINBINDEN
def palette_scannen(element, paletten):
    """Echter Roboter: Kamera liest den QR-Code der Palette (SSCC). Hier: erste passende bereitgestellte Palette."""
    for p in paletten:
        if p["gtin"] == element["gtin"] and p["qty_left"] > 0:
            p["qty_left"] -= 1
            return p["sscc"]
    return None          # Plattform wählt dann selbst bzw. meldet fehlendes Material


def stein_setzen(element):
    """Echter Roboter: Bahn planen, greifen, setzen, Ist-Pose messen (Kamera / Totalstation).
    Rückgabe: (ist_pose_dict, sensorwerte_dict, ok_bool)"""
    soll = element["sollPose"]
    time.sleep(0.15)                                  # Fahrzeit simulieren
    ist = {"x": soll["x"] + random.gauss(0, 0.0008), "y": soll["y"] + random.gauss(0, 0.0008),
           "z": soll["z"] + random.gauss(0, 0.0005), "rz": soll["rz"] + random.gauss(0, 0.1)}
    sensor = {"Anpresskraft_N": round(random.gauss(180, 6), 1), "Vakuum_kPa": round(random.gauss(-62, 1.5), 1)}
    return ist, sensor, True
# =======================================================================


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--id", default="R1")
    ap.add_argument("--token", required=True)
    ap.add_argument("--einmal", action="store_true", help="nur den aktuellen Auftrag abarbeiten und beenden")
    a = ap.parse_args()
    pf = Plattform(a.url, a.id, a.token)
    print(f"[{a.id}] verbunden mit {a.url}")
    while True:
        try:
            pf.heartbeat("bereit")
            job = pf.auftrag().get("auftrag")
            if not job or not job["elemente"]:
                if a.einmal:
                    print(f"[{a.id}] kein offener Auftrag – Ende")
                    return
                time.sleep(3)
                continue
            print(f"[{a.id}] Auftrag {job['paketId']}: {job['offen']} Elemente in Abschnitt {job['abschnitt']}")
            if job.get("uebergabepaket"):
                print(f"[{a.id}] Übergabepaket {job['uebergabepaket']['paketId']} übernommen (Ist-Höhen, Startpose)")
            paletten = job["bereitgestelltePaletten"]
            for i, el in enumerate(job["elemente"]):
                sscc = palette_scannen(el, paletten)
                ist, sensor, ok = stein_setzen(el)
                try:
                    r = pf.verlegt(el["guid"], ist, sscc, sensor, ok)
                except RuntimeError as exc:
                    print(f"[{a.id}] abgelehnt: {exc}")
                    if "Material" in str(exc):
                        pf.stoerung(str(exc), el["guid"])
                        time.sleep(5)
                        break
                    continue
                if i % 10 == 0:
                    pf.heartbeat("verlegt", ist)
                    print(f"[{a.id}] {i + 1}/{len(job['elemente'])} · Abw. {r['abweichung_mm']} mm")
            if a.einmal:
                return
        except (RuntimeError, OSError) as exc:
            print(f"[{a.id}] Verbindung/Fehler: {exc} – neuer Versuch in 5 s")
            time.sleep(5)


if __name__ == "__main__":
    main()
