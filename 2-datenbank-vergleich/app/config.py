"""Konfiguration – EINE App, Kennzeichnung und Datenbank oben in der App umschaltbar.

VARIANTE  fest | punktcode | punktoffline  (Kennzeichnung beim ersten Start)
DB        postgres | polyglot              (Datenbank beim ersten Start; 1 = alles in PostgreSQL, 2 = MongoDB + Neo4j + Redis)
"""
import os
from pathlib import Path

VARIANTE = os.getenv("VARIANTE", "fest").strip().lower()
DB = os.getenv("DB", "postgres").strip().lower()
assert VARIANTE in ("fest", "punktcode", "punktoffline"), VARIANTE
assert DB in ("postgres", "polyglot"), DB

APP_NAME = os.getenv("APP_NAME", "v6")                         # Name der Datenbank / des Schlüsselraums (für alle Varianten gleich)
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")
DATA_DIR = Path(os.getenv("DATA_DIR", "./data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://begleitkarte:begleitkarte@localhost:5432/postgres")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
NEO4J_URL = os.getenv("NEO4J_URL", "")                          # leer = Graph-Fallback in MongoDB
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "begleitkarte")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

VARIANTEN = {
    "fest": dict(titel="QR-Code dauerhaft", kurz="QR fest",
                 text="Ein QR-Code pro Bauteil, einmal im Werk angebracht und nie wieder geändert. Er enthält nur eine "
                      "dauerhafte Adresse (GS1 Digital Link). Alle neuen Informationen landen in der Datenbank und sind "
                      "über denselben Code abrufbar."),
    "punktcode": dict(titel="TipToi online (Punktraster)", kurz="TipToi online",
                      text="Ein kaum sichtbares Punktraster (wie tiptoi/Anoto) wird im Werk eingeprägt bzw. mit IR-Tinte "
                           "aufgebracht. Ein Lesestift erkennt Bauteil UND Bereich (Zone) – an jeder Stelle der Oberfläche, "
                           "auch wenn ein Teil verschmutzt ist. Der Inhalt kommt aus der Datenbank."),
    "punktoffline": dict(titel="TipToi offline (Punktraster mit Infos vor Ort)", kurz="TipToi offline",
                         text="Wie TipToi online, aber bei jedem Schritt wird eine Zone mit den Kerndaten dieses Schritts "
                              "dazugedruckt (Werk: Charge, Prüfung · Lieferung · Einbau: Datum, Gewerk, Verbindung, Position · "
                              "Wartung: Zustand). Der Lesestift liest diese Kerndaten auch ohne Datenbank. Kapazität ca. 1 kB (Annahme)."),
}
DBS = {
    "postgres": dict(titel="PostgreSQL", kurz="PostgreSQL",
                     text="Alles in einer relationalen Datenbank: Bauteile als JSONB, Ereignisse mit Hash-Kette, "
                          "Kreislauf-Beziehungen per rekursivem SQL, Live-Updates per LISTEN/NOTIFY."),
    "polyglot": dict(titel="MongoDB + Neo4j + Redis", kurz="Polyglot",
                     text="Jede Datenart im passenden System: Dokumente/Ereignisse in MongoDB, Kreislauf-Graph in Neo4j, "
                          "Live-Zustand und Scan-Auflösung in Redis (Pub/Sub)."),
}


def set_variante(v):
    global VARIANTE
    if v not in VARIANTEN:
        raise ValueError(v)
    VARIANTE = v


def set_db(d):
    global DB
    if d not in DBS:
        raise ValueError(d)
    DB = d
