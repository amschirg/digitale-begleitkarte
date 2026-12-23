"""Konfiguration – EINE App, Kennzeichnung im Programm umschaltbar.

VARIANTE  fest | punktcode | punktoffline   (Kennzeichnung beim Start; danach oben links in der App wählbar)
DB        postgres | polyglot              (1 = alles in PostgreSQL, 2 = MongoDB + Neo4j + Redis)
"""
import os
from pathlib import Path

VARIANTE = os.getenv("VARIANTE", "fest").strip().lower()
DB = os.getenv("DB", "postgres").strip().lower()
assert VARIANTE in ("fest", "punktcode", "punktoffline"), VARIANTE
assert DB in ("postgres", "polyglot"), DB

APP_NAMES = {"fest": "qr_fest", "punktcode": "punkt_online", "punktoffline": "punkt_offline"}
APP_NAME = APP_NAMES[VARIANTE]                                  # Teil der Export-Dateinamen


def set_variante(v):
    """Kennzeichnung zur Laufzeit umschalten (die Simulation wird dabei auf Anfang gesetzt)."""
    global VARIANTE, APP_NAME
    v = (v or "").strip().lower()
    if v not in APP_NAMES:
        raise ValueError(v)
    VARIANTE, APP_NAME = v, APP_NAMES[v]
BASE_URL = (os.getenv("BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:8000").rstrip("/")  # Render setzt RENDER_EXTERNAL_URL automatisch
DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://begleitkarte:begleitkarte@localhost:5432/postgres")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
NEO4J_URL = os.getenv("NEO4J_URL", "")                          # leer = Graph-Fallback in MongoDB
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "begleitkarte")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

VARIANTEN = {
    "fest": dict(titel="QR-Code dauerhaft", kurz="QR-Code",
                 text="Ein QR-Code pro Bauteil, einmal im Werk angebracht und nie wieder geändert. Er enthält nur eine "
                      "dauerhafte Adresse (GS1 Digital Link). Alle neuen Informationen landen in der Datenbank und sind "
                      "über denselben Code abrufbar."),
    "punktcode": dict(titel="TipToi online (Punktraster, Daten in der DB)", kurz="TipToi online",
                      text="Ein feines, kaum sichtbares Punktraster wird im Werk auf die Oberfläche gedruckt (IR-Tinte) – wie bei "
                           "tiptoi-Büchern. Ein Lesestift erkennt an jeder Stelle Bauteil UND Bereich (Zone); die Daten liegen in der Datenbank."),
    "punktoffline": dict(titel="TipToi offline (Punktraster mit Infos vor Ort)", kurz="TipToi offline",
                         text="Wie das Punktraster online, aber bei jedem Schritt wird eine neue Zone mit den Kerndaten dieses Schritts "
                              "dazugedruckt (Werk: Charge, Prüfung, DoP · Lieferung · Einbau: Datum, Gewerk, Verbindung, Position · Wartung: Zustand). "
                              "Der Lesestift liest diese Kerndaten auch ohne Datenbank; Details bleiben in der Datenbank. Kapazität ca. 1 kB je Bauteil (Annahme).")
}
DBS = {
    "postgres": dict(titel="PostgreSQL", kurz="PostgreSQL",
                     text="Alles in einer relationalen Datenbank: Bauteile als JSONB, Ereignisse mit Hash-Kette, "
                          "Kreislauf-Beziehungen per rekursivem SQL, Live-Updates per LISTEN/NOTIFY."),
    "memory": dict(titel="Simulation", kurz="Simulation",
                   text="Reine Simulations-App: alle Daten liegen nur im Arbeitsspeicher – keine Datenbank-Installation nötig."),
    "polyglot": dict(titel="MongoDB + Neo4j + Redis", kurz="Polyglot",
                     text="Jede Datenart im passenden System: Dokumente/Ereignisse in MongoDB, Kreislauf-Graph in Neo4j, "
                          "Live-Zustand und Scan-Auflösung in Redis (Pub/Sub)."),
}
