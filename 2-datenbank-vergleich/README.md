# 2 · Datenbank-Vergleich (ehem. v6)

Oberfläche und Funktionen wie v6 – jetzt als **eine** App, in der oben rechts gewählt wird:

* **Kennzeichnung:** QR-Code dauerhaft · TipToi online · TipToi offline (ersetzt den früheren wechselnden QR-Code)
* **Datenbank:** PostgreSQL (alles relational) · MongoDB + Neo4j + Redis (polyglot)

Beim Umschalten bleibt das Modell, die Simulation beginnt mit der neuen Auswahl von vorn. Die Auswahl bleibt über
Neustarts erhalten; die Daten liegen dauerhaft in der jeweiligen Datenbank (Docker-Volumes).

TipToi offline: Bei jedem Schritt wird eine Zone mit den Kerndaten dazugedruckt (Werk, Lieferung, Einbau, Wartung,
Rückbau; Kapazität ca. 1 kB, Annahme). Unter „Kennzeichnung & Scan“ zeigt der Lesestift den Inhalt der Zone direkt aus dem
Raster, der Übergabe-Test „ohne Datenbank“ zeigt, welche Daten offline ankommen.

Start im Prototyp-Ordner: `docker compose up -d --build datenbanken` → http://localhost:8160
(die Datenbank-Server starten automatisch mit). Neo4j-Browser http://localhost:7475 (neo4j / begleitkarte),
PostgreSQL localhost:5434, MongoDB localhost:27019.
