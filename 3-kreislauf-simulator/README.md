# 3 · Kreislauf-Simulator

Reine Simulation der Informationsweitergabe Produktion → Logistik → Einbau/Übergabe → Betrieb → Rückbau → Wiederverwendung.
**Eine App** – die Kennzeichnung wird in der App gewählt (links unten in der Seitenleiste oder auf dem Dashboard):

| Kennzeichnung | intern | kurz |
|---|---|---|
| QR-Code dauerhaft | `fest` | QR mit dauerhafter Adresse (GS1 Digital Link), alle Daten in der Datenbank |
| TipToi online | `punktcode` | Punktraster + Lesestift, Raster trägt nur Nummer + Zone, Daten in der Datenbank |
| TipToi offline | `punktoffline` | wie online, aber je Schritt eine neue Zone mit Kerndaten – ohne Datenbank lesbar |

Beim Umschalten bleiben Modell und Einstellungen erhalten; die Simulation beginnt mit der neuen Kennzeichnung von vorn.
Die Studie (Auswertung) und der Varianten-Vergleich rechnen wie bisher immer alle drei Kennzeichnungen.

Keine Datenbank-Server nötig: alle Daten liegen im Arbeitsspeicher (vor einem Neustart der App exportieren).

## Starten

**Mit Docker** (im Abgabe-Ordner darüber):

    docker compose up -d --build simulator   # → http://localhost:8170

**Ohne Docker** (Python 3.10–3.12 nötig): Windows `start_ohne_docker.bat` doppelklicken, macOS/Linux `./start_ohne_docker.sh` → http://localhost:8000

**Online-Demo:** siehe `docs/ONLINE-DEMO.md` im Hauptordner.

<!-- Ordner als Repository hochladen → auf GitHub „Code“ → „Codespaces“ → „Create codespace“.
Die Umgebung (`.devcontainer/`) installiert alles und startet die App; der Browser öffnet sie automatisch (Port 8000).
GitHub Pages allein reicht nicht, weil die App ein Python-Backend (FastAPI, IfcOpenShell) braucht. -->

Seiten der App: Dashboard · Simulation (Schritte einzeln oder gesamt, live im 3D-Zwilling) · Digitaler Zwilling (jedes Bauteil anklickbar) ·
Kennzeichnung & Scan · **Vor- & Nachteile** (allgemein + datenbanktechnisch, Vergleich aller drei) · Varianten-Vergleich · Modell & Bedarf (IFC-Upload) · Daten & Export (IFC, JSON, EPCIS 2.0).
Oben rechts: Gesamt simulieren, Neustart (Simulation auf Anfang, Modell bleibt), Stopp, Hell/Dunkel.

Hinweis: Alle Daten liegen nur im Arbeitsspeicher – nach einem Neustart startet die App wieder mit dem Demo-Haus. Vorher exportieren.

Die Bauphase läuft nach Terminplan (Produktion, Anlieferung und Einbau zeitlich verschränkt). Zwei Abläufe (oben umschaltbar): „Halt bei Meilensteinen“ – hält, wenn ein Werk startet/fertig ist, eine Anlieferung beginnt/endet, ein Gewerk ein- oder aussteigt oder ein Schritt abgeschlossen ist (mit Schritt-Bericht); „Durchlauf“ – läuft ohne Halt.
Unter Kennzeichnung & Scan zeigt die Scan-Ansicht, was jede Rolle (Hersteller, Logistik, Bauleitung, Monteur, Bauherr, Facility Management, Rückbau, Prüfstelle, Gast) in welcher Phase beim Scannen sieht – online und offline.

Terminplan: läuft mit der Simulation mit (Soll aus der Planung, Ist aus der Simulation) – wann welches Gewerk ein- und aussteigt, dazu Produktion je Werk und Anlieferung.
IFC-Export: wird bei jedem Download aus dem aktuellen Stand erzeugt – „Bautenstand“ enthält nur, was zu diesem Zeitpunkt eingebaut ist; ältere Stände wählbar.
Tempo: Regler oben, wirkt sofort – auch während ein Schritt läuft.

Studien-Modus (Menü „Studie (Auswertung)“): rechnet automatisch viele komplette Läufe – Seeds × alle drei Varianten × Szenarien/Sensitivitäten (DB weg, 50 Jahre, Netz 80 %, Lesewahrscheinlichkeit ±20 %, Alterung ×2/×0,5, Nachweis-Schwelle 50/70 %, DB weg + Schwelle 35 %). Ergebnis: Mittelwert, Standardabweichung, Spannweite, 95-%-KI, Robustheit der Rangfolge, Diagramm, Methodik-Text; Export als CSV (Zusammenfassung / alle Läufe) und JSON.

Modellprüfung (Seite „Modell & Bedarf“): Nach jedem Laden eines IFC-Modells wird es automatisch geprüft. Gemeldet werden – in den Stufen
„schwerwiegend“, „prüfen“ und „Hinweis“ – doppelte GlobalIds, Bauteile ohne Geschoss, Bauteile ohne passende Kategorie („Sonstiges“, mit
Zuordnung von Hand je IFC-Klasse und Material), Bauteile ohne Material, Platzhalter-Material („Default Wall“), Proxy-Elemente, Einzelbauteile über 24 t,
mehrschichtige Wände mit Mauerwerk und Außenanlagen. Außenanlagen (Straße, Parkplätze, Gelände, Elemente direkt im IfcSite) werden standardmäßig
ausgeschlossen (Schalter unter dem Upload, gilt beim nächsten Laden). Meldet die Prüfung etwas Schwerwiegendes, fragt die App vor dem Start von
Simulation, Varianten-Vergleich oder Studie nach.

Änderungen am 22.12.2026: Modellprüfung (`app/pruefung.py`, `/api/modell/pruefung`, `/api/modell/zuordnung`); Kategorien: Wände mit Mauerwerk im
Schichtaufbau zählen als Mauerwerk (vorher Ortbeton, wenn auch Beton im Aufbau stand), Aluminium zählt als Stahl-/Metallbau; Fehler behoben:
Einzelbauteile über 24 t führten bei der Lieferung zum Absturz (leerer Lkw). Das Demo-Haus liefert unverändert dieselben Ergebnisse.

Änderungen am 22.12.2026 (2): Kennzeichnung in einer App umschaltbar (`POST /api/variante`), eine Docker-App auf Port 8070,
Start ohne Docker (`start_ohne_docker.bat/.sh`) und GitHub Codespaces (`.devcontainer/`).
