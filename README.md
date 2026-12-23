# Digitale Begleitkarte – Prototypen

Amelie Schirge · Modul Digitale Zwillinge · Technische Hochschule Augsburg · WS 2026/27

Drei Prototypen zur Digitalen Begleitkarte. In **jeder** Version ist die Kennzeichnung wählbar: **QR-Code dauerhaft ·
TipToi online · TipToi offline**; in Version 2 zusätzlich die Datenbank. Lokal laufen die drei Versionen getrennt
(Docker); für die Online-Demo gibt es eine **Startseite**, auf der alles auf einer Seite eingestellt wird.

![Startseite](docs/screens/0-startseite.png)

| | Version | Zweck | Wählbar | lokal |
|---|---|---|---|---|
| 0 | **Startseite** (Online-Demo) | alle Einstellungen auf einer Seite, startet die Versionen | Kennzeichnung, Datenbank | lokal optional: http://localhost:8100 |
| 1 | **Plattform** (ehem. v4 PRO) | Betrieb: Rollen und Login, Scanner-App, Gewerke, Terminplan, Mängel, Abrechnung, Nachweise | Kennzeichnung | http://localhost:8140 |
| 2 | **Datenbank-Vergleich** (ehem. v6) | Lebenszyklus mit echten Datenbanken, Messung der Abfragen | Kennzeichnung + Datenbank | http://localhost:8160 |
| 3 | **Kreislauf-Simulator** | Varianten-Vergleich und Studie für die Auswertung (ohne Datenbank) | Kennzeichnung | http://localhost:8170 |

## Starten (Docker Desktop)

    docker compose up -d --build

Der erste Start dauert einige Minuten. In Docker Desktop erscheint das Projekt
**begleitkarte-abgabe**; jede Version lässt sich dort einzeln starten und stoppen, alle können gleichzeitig laufen.
Einzeln: `docker compose up -d --build plattform` (bzw. `datenbanken`, `simulator`).
Die Startseite lokal dazu: `docker compose --profile startseite up -d --build` → http://localhost:8100.

Liefen vorher schon die Container `abgabe-…`: einmal `docker compose down --remove-orphans`, dann neu starten.

## Die drei Kennzeichnungen

| | am Bauteil | Lesen | ohne Datenbank |
|---|---|---|---|
| QR-Code dauerhaft | QR mit fester GS1-Digital-Link-Adresse | Smartphone | nur die Kennung |
| TipToi online | unsichtbares Punktraster (IR-Tinte): Nummer + Zone | IR-Lesestift (simuliert) | nur Nummer + Zone |
| TipToi offline | wie online, je Schritt eine Zone mit Kerndaten (ca. 1 kB) | IR-Lesestift (simuliert) | Kerndaten aller Zonen |

## Ansichten

| 1 · Plattform | 2 · Datenbank-Vergleich | 3 · Kreislauf-Simulator |
|---|---|---|
| ![](docs/screens/1-plattform.png) | ![](docs/screens/2-datenbank-vergleich.png) | ![](docs/screens/3-kreislauf-simulator.png) |

## Online-Demo zum Teilen
Anleitung: [docs/ONLINE-DEMO.md](docs/ONLINE-DEMO.md) – Repository auf GitHub, Version 1 und 3 plus Startseite über
Render (`render.yaml`), Link an den Prof schicken.

## Aufbau

```
0-startseite/            statische Startseite (HTML), Adressen in config.js
1-plattform/             FastAPI + SQLite, Kennzeichnung: app/core/kennung.py
2-datenbank-vergleich/   FastAPI, Oberfläche wie v6, PostgreSQL bzw. MongoDB + Neo4j + Redis (app/stores/), Auswahl oben rechts
3-kreislauf-simulator/   FastAPI, Simulation im Arbeitsspeicher, Studien-Modus (app/studie.py)
docker-compose.yml       alles zusammen, inkl. Datenbank-Server für Version 2
render.yaml              Online-Demo (Version 1, 3 und Startseite)
```

Hinweise: Alle Firmen, Kennwerte und Ergebnisse sind Beispielwerte bzw. Simulationsannahmen. Erstellt mit Unterstützung
von Claude (Anthropic).
