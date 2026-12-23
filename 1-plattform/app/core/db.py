"""SQLite-Datenhaltung des Prototyps.

Tabellen
--------
products   Produkt-Stammdaten je GTIN (Ziegel, Sturz, Mörtel ...)
lots       Chargen (GTIN + Chargennummer) inkl. Prüfwerte aus der Werks-QS
units      Logistikeinheiten / Paletten (SSCC)
elements   Einzelbauteile im Zwilling (Stein-ID = IFC-GlobalId)
events     EPCIS-2.0-Ereignisse, append-only, mit Hash-Kette
subjects   Index: welches Ereignis betrifft welches Objekt (Begleitkarte)
issues     BCF-artige Issues
handovers  Übergabepakete Roboter -> Roboter
kv         Systemzustand (Simulationsuhr, Phase, Einstellungen)
"""
import json
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
  gtin TEXT PRIMARY KEY, kind TEXT, name TEXT, dims TEXT, per_unit INTEGER,
  mass_kg REAL, gwp_kg REAL, declared TEXT, ifc_type TEXT);
CREATE TABLE IF NOT EXISTS lots(
  lot_key TEXT PRIMARY KEY, gtin TEXT, lot TEXT, qty INTEGER, produced_at TEXT,
  qs_status TEXT, measured TEXT, plant TEXT, kiln TEXT);
CREATE TABLE IF NOT EXISTS units(
  sscc TEXT PRIMARY KEY, gtin TEXT, lot_key TEXT, qty INTEGER, qty_left INTEGER,
  status TEXT, location TEXT, zone TEXT, slot INTEGER, delivery TEXT);
CREATE TABLE IF NOT EXISTS elements(
  idx INTEGER PRIMARY KEY, guid TEXT UNIQUE, kind TEXT, gtin TEXT, wall TEXT, wall_name TEXT,
  storey TEXT, section INTEGER, course INTEGER, seq INTEGER, dims TEXT, matrix TEXT, cut INTEGER,
  status TEXT, lot_key TEXT, sscc TEXT, mortar_lot TEXT, robot TEXT, installed_at TEXT,
  pose TEXT, deviation REAL, verified TEXT, disposition TEXT, extra TEXT);
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT, event_time TEXT, etype TEXT,
  biz_step TEXT, phase TEXT, summary TEXT, body TEXT, prev_hash TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS subjects(seq INTEGER, subject TEXT);
CREATE INDEX IF NOT EXISTS ix_subject ON subjects(subject);
CREATE TABLE IF NOT EXISTS issues(
  guid TEXT PRIMARY KEY, title TEXT, kind TEXT, elements TEXT, status TEXT,
  created TEXT, closed TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS handovers(
  id TEXT PRIMARY KEY, created TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""


class DB:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ------------------------------------------------------------ helpers
    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def x(self, sql, args=()):
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    def xmany(self, sql, rows):
        with self.lock:
            self.conn.executemany(sql, rows)
            self.conn.commit()

    def reset(self):
        with self.lock:
            for t in ["products", "lots", "units", "elements", "events", "subjects", "issues", "handovers", "kv"]:
                self.conn.execute(f"DELETE FROM {t}")
            self.conn.execute("DELETE FROM sqlite_sequence WHERE name='events'")
            self.conn.commit()

    # ------------------------------------------------------------ Zwischenstände (Zurücksetzen einzelner Schritte)
    def snapshot(self, path):
        """Kompletten Datenbankstand in eine Datei sichern (SQLite-Backup, konsistent auch während des Betriebs)."""
        with self.lock:
            dst = sqlite3.connect(str(path))
            self.conn.backup(dst)
            dst.close()

    def restore(self, path, keep_tables=(), keep_kv=()):
        """Datenbankstand aus einer Sicherung zurückholen. keep_* bleiben unverändert (z. B. hochgeladenes LV, Verträge)."""
        with self.lock:
            existing = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            kept = {t: self.conn.execute(f"SELECT * FROM {t}").fetchall() for t in keep_tables if t in existing}
            ddl = {r[0]: r[1] for r in self.conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'") if r[0] in kept}
            kv = {k: self.conn.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone() for k in keep_kv}
            src = sqlite3.connect(str(path))
            src.backup(self.conn)
            src.close()
            self.conn.row_factory = sqlite3.Row
            for t, rows in kept.items():
                if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone():
                    self.conn.execute(ddl[t])        # Sicherung älter als die Tabelle → Tabelle neu anlegen
                self.conn.execute(f"DELETE FROM {t}")
                if rows:
                    self.conn.executemany(f"INSERT INTO {t} VALUES({','.join('?' * len(rows[0]))})", [tuple(r) for r in rows])
            for k, r in kv.items():
                self.conn.execute("DELETE FROM kv WHERE k=?", (k,))
                if r:
                    self.conn.execute("INSERT INTO kv VALUES(?,?)", (k, r[0]))
            self.conn.commit()

    # ------------------------------------------------------------ key/value
    def get(self, k, default=None):
        r = self.one("SELECT v FROM kv WHERE k=?", (k,))
        return json.loads(r["v"]) if r else default

    def set(self, k, v):
        self.x("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))
