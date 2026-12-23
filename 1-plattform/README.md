# 1 · Plattform (ehem. v4 PRO)

**Neu:** Die Kennzeichnung ist oben in der Kopfzeile wählbar („Kennung“): **QR-Code dauerhaft · TipToi online · TipToi offline**.
Alles andere ist unverändert. Die Wahl gilt für die ganze Plattform und kann jederzeit gewechselt werden (Daten bleiben).

| Kennung | Am Objekt | Lesen | Ohne Datenbank |
|---|---|---|---|
| QR-Code dauerhaft | QR mit fester GS1-Digital-Link-URL | Smartphone-Kamera (Scanner-App) | nur die Kennung |
| TipToi online | Punktraster (IR-Tinte), Nummer `PC-…` + Zone | IR-Lesestift – in der Scanner-App simuliert (Nummer eingeben) | nur Nummer + Zone |
| TipToi offline | wie online, je Schritt eine Zone mit Kerndaten (max. ca. 1 kB) | IR-Lesestift (simuliert) | Kerndaten aller gedruckten Zonen |

Sichtbar in: Begleitkarte im 3D-Zwilling, Scanner-App (`/scan`, Lesestift-Ansicht), Etiketten (`/etiketten`), öffentliche
Ansicht (Resolver). Raster-Nummern lassen sich auch direkt über `/p/PC-…` öffnen. API: `GET/POST /api/kennzeichnung`.

Start im Abgabe-Ordner: `docker compose up -d --build plattform` → http://localhost:8140 (Login z. B. `admin` / `demo`).

---

# Digitale Begleitkarte PRO – erweiterter Prototyp

Die PRO-Version enthält alles aus dem Basis-Prototyp (`../basis`). Dazu kommen vier Arbeitsbereiche, die in der Seitenleiste an der passenden Stelle erscheinen (Fertigung → Produktion live, Bau/Betrieb → Mängel, Abrechnung, Verträge & Nachweise) und auch einzeln aufrufbar sind:

| Reiter | Adresse | Inhalt |
|---|---|---|
| ▣ **Produktion live** | `/pro/produktion` | Live-Verfolgung der Produktion im Ziegelwerk |
| ⚠ **Mängel** | `/pro/maengel` | Objektüberwachung: Mängel melden, bearbeiten und abnehmen |
| € **Abrechnung** | `/pro/abrechnung` | LV hochladen, Nachträge erfassen, Abschlagsrechnung auf Knopfdruck |
| § **Anforderungen** | `/pro/anforderungen` | Verträge, LEED und Brandschutz hochladen, prüfen und Nachweisdokumente erzeugen |

Start lokal: `./start.sh` → http://localhost:8001 (Basis läuft parallel auf 8000). Mit Docker laufen beide Prototypen gleichzeitig, siehe `../README.md`.

Zusätzliche Bibliotheken: reportlab (PDF), openpyxl (Excel), python-docx (Word), pypdf (PDF lesen).

## 1. Produktion live
- Jede Charge läuft sichtbar durch die Linie: Aufbereitung → Formgebung → Trocknung → Brennen im Tunnelofen → Werks-QS → Palettieren + QR-Etikett.
- Angezeigt werden Auslastung, Warteschlange, Ofentemperaturkurve und die Ereignisse.
- Jeder Stationswechsel wird als EPCIS-Ereignis an die Begleitkarte der Charge gehängt.
- Am Ende entstehen Prüfwerte, Paletten (SSCC) und QR-Codes, genau wie in der Basis-Fertigung.
- Fällt eine Charge in der QS durch, wird sie gesperrt und automatisch eine Ersatzcharge eingeplant.
- Bedienung:
  1. Modell laden.
  2. „1 Fertigung → Bedarf“.
  3. Im Reiter „Produktion live“ auf **Produktion starten** klicken. Mit dem Tempo-Regler lässt sich der Ablauf beschleunigen.
- Starten dürfen Werk und Admin; die Bauleitung sieht nur zu.

## 2. Mängel / Objektüberwachung
- **Melden** geht auf drei Wegen:
  - im Reiter „Mängel“ für eine Wand mit Schicht und Position (die Plattform sucht den Stein), einen Abschnitt oder das ganze Gebäude
  - direkt in der Scanner-App nach dem QR-Scan eines Steins oder einer Wand, mit Handyfoto
- Jeder Mangel hat Kategorie (Riss, Beschädigung, Maßabweichung, Brandschutz …), Schwere, zuständige Firma und Frist (automatisch 3 bzw. 14 Tage).
- **Ablauf:** offen → in Bearbeitung → behoben (mit Foto) → abgenommen oder zurückgewiesen.
  - Bearbeiten darf nur die zuständige Firma.
  - Abnehmen dürfen Melder, Bauleitung, Bauherr, FM und Prüfer.
- Jeder Statuswechsel steht als Ereignis in der Begleitkarte des Bauteils. Überfällige Mängel sind rot markiert, „Im Modell zeigen“ springt zum Stein im 3D-Zwilling.
- **Gewährleistung:**
  - Ab der Abnahme laufen neue Mängel automatisch als Gewährleistungsmängel.
  - Die Frist kommt aus dem hochgeladenen Vertrag, Standard sind 5 Jahre.
- Sichtbarkeit: Firmen sehen nur Mängel, für die sie zuständig sind oder die sie selbst gemeldet haben.

## 3. Abrechnung: LV, Nachträge, Rechnung
1. **LV hochladen:** GAEB DA XML (.x83/.x84/.x86), CSV oder XLSX. Beispiele liegen in `beispiele/LV_Mauerarbeiten_Demo.*`.
2. Jede Position bekommt automatisch eine **Regel**, wie die Menge aus dem Digitalen Zwilling ermittelt wird. Die Regel lässt sich je Position ändern.

   | Regel | Erkannt aus | Mengenermittlung |
   |---|---|---|
   | Wandfläche m² | Wanddicke im Text („36,5 cm“, „d = 365 mm“) | Fläche der verbauten Wände dieser Dicke |
   | Volumen m³ | wie oben | Mauerwerksvolumen |
   | Stück | z. B. Stürze | Anzahl im Modell |
   | Pauschal nach Fortschritt | Pauschalpositionen | Anteil am Gesamtfortschritt |
   | manuell % | – | Prozentwert von Hand |

3. **Leistungsstand** wählen:
   - „nur geprüfte/abgenommene Elemente“: Scan oder Prüfer hat sie bestätigt; das ist die sichere Abrechnungsbasis.
   - „alle verlegten“: zählt auch die nur gemeldeten Elemente.
4. **Nachträge:**
   - Die Bauleitung bietet einen Nachtrag an.
   - Der **Bauherr** beauftragt oder lehnt ab.
   - Abgerechnet wird erst nach der Beauftragung.
5. **Rechnung erstellen:** Die Plattform erzeugt eine kumulierte Abschlagsrechnung als PDF und als Excel mit Formeln.
   - Bisherige Abschläge werden abgezogen.
   - 5 % Sicherheitseinbehalt und 19 % MwSt werden ausgewiesen.
   - Gibt es seit der letzten Rechnung keinen Leistungszuwachs, wird keine neue erstellt.
   - Der Bauherr prüft die Rechnung und gibt sie frei.

## 4. Verträge, Anforderungen, LEED, Brandschutz
- **Hochladen:** Vertrag, LEED-Anforderungen oder Brandschutzkonzept als PDF, DOCX oder TXT (Beispiel: `beispiele/Bauvertrag_Anforderungen_Beispiel.*`).
- **Automatisch erkannt** werden (mit Fundstelle):
  - LEED v4.1 MR-Credits (EPD, Ökobilanz, Rohstoffherkunft, Inhaltsstoffe, Abfallmanagement)
  - Feuerwiderstand (F 30/60/90, REI 30/60/90, auch nur für Innenwände) und Baustoffklasse A1
  - EPD-Pflicht, Recyclinganteil, Verwertungsquote, Lagetoleranz, Druckfestigkeit
  - Fertigstellungsfrist, Gewährleistung (wird ins Mängelmanagement übernommen), IFC-Bestandsdokumentation, QNG/DGNB
- **Laufende Prüfung** gegen Zwilling und Begleitkarten, mit dem Ergebnis erfüllt / teilweise / nicht erfüllt / offen und dem Nachweis. Beispiele:
  - REI 90 je Wand aus der Leistungserklärung
  - GWP aus EPD × verbauter Menge
  - Transportentfernung
  - Lageabweichungen der Roboter
  - Abnahmedatum gegen die Frist
- **Dokumente erzeugen (Word):**
  - LEED-Nachweis MR
  - Brandschutz-Übereinstimmungsnachweis je Wand
  - Sammlung der Leistungserklärungen mit Chargen und Prüfwerten
  - Prüfbericht Vertrag
  - Alle Dokumente sind ausdrücklich als Entwurf zur fachlichen Prüfung gekennzeichnet.

## Neue Rolle und Rechte
- **Bauherr / Auftraggeber** (Demo: `bauherr` / `demo`, Firma „Hausverwaltung Lech“) darf:
  - Mängel melden und abnehmen
  - Nachträge beauftragen
  - Rechnungen prüfen und freigeben
  - Dokumente und Anforderungen sehen
- Neue Rechte: `maengel`, `abrechnung`, `abrechnung_pruefen`, `dokumente`. Sie lassen sich unter /admin in der Rollen-Matrix ansehen.
- Reiter, für die eine Rolle keine Rechte hat, werden ausgeblendet. Die Spedition sieht zum Beispiel weder Abrechnung noch Anforderungen.

## Hinweise (Prototyp)
- Rechnungen und Nachweise sind Beispiele und nicht rechtsverbindlich.
- Die Anforderungserkennung arbeitet mit Mustern (reguläre Ausdrücke). Ungewöhnlich formulierte Vertragsklauseln lassen sich manuell ergänzen.
- Der Zustand von „Produktion live“ liegt im Arbeitsspeicher. Nach einem Neustart ist die erzeugte Fertigung erhalten, die Live-Ansicht beginnt aber leer.

---

## Basis-Funktionen (wie im Basis-Prototyp)

Der Prototyp bildet den gesamten Lebenszyklus eines Mauerwerksbaus digital ab. Ein QR-Code begleitet jedes Bauteil vom Werk bis zum Rückbau, und jeder Schritt hängt Daten an seine Begleitkarte an. Ein Roboter meldet jeden verlegten Stein an den Digitalen Zwilling, und der Zwilling wird als IFC-Datei mit allen Daten exportiert.

```
Werk ──► Lieferung ──► Baustellenlogistik ──► Roboter 1 ──► Scan ──► Übergabe ──► Roboter 2 ──► Abnahme ──► Betrieb ──► Rückbau
  │           │                │                  │           │          │              │            │          │          │
  └───────────┴────────────────┴──── EPCIS-Ereignisse (append-only, Hash-Kette) = Digitale Begleitkarte ────────┴──────────┘
                                                  │
                                    Digitaler Zwilling (IFC + Status je Stein)
```

## Starten

**Variante A – Python (empfohlen zum Entwickeln)**
```bash
./start.sh            # macOS / Linux
start.bat             # Windows
```
Beim ersten Start legt das Skript eine virtuelle Umgebung an und installiert die Pakete (u. a. IfcOpenShell, etwa 1–2 Minuten). Danach öffnest du **http://localhost:8000**.

**Variante B – Docker**
```bash
docker compose up --build                 # nur der Prototyp
docker compose --profile mqtt up --build  # zusätzlich ein MQTT-Broker (Mosquitto)
```

Voraussetzung ist Python ab 3.10 bzw. Docker. three.js ist im Ordner `static/vendor` enthalten, der Prototyp braucht daher kein Internet.

### Anmelden
Beim ersten Start werden Demo-Firmen und Demo-Personen angelegt, das Passwort ist jeweils `demo`:

| Benutzer | Rolle | Firma |
|---|---|---|
| `admin` | Administrator | Plattform |
| `werk` | Ziegelwerk – Produktion & QS | Ziegelwerk A GmbH |
| `fahrer`, `fahrer2` | Spedition / Fahrer | Spedition Huber bzw. Nord |
| `bauleitung` | Bauleitung | Bau Mustermann GmbH |
| `polier` | Polier / Lager Baustelle | Bau Mustermann GmbH |
| `operator` | Roboter-Operator | RoboBau Systems |
| `pruefer` | Vermesser / Prüfer | Vermessung Schmid |
| `fm` | Hausverwaltung / FM | Hausverwaltung Lech |
| `rueckbau` | Rückbauunternehmen | Rückbau Kreislauf GmbH |

Personen, Passwörter und Freigaben verwaltest du unter **Verwaltung** (nur Administrator). Dort lassen sich die Demo-Zugänge auf der Anmeldeseite auch ausblenden. Benutzer liegen in `data/auth.sqlite` und bleiben erhalten, wenn ein Modell neu geladen wird.

### Scanner-App auf dem Handy
Die Scanner-App läuft unter **/scan** im Handy-Browser, eine Installation ist nicht nötig. Über „Zum Startbildschirm“ lässt sie sich wie eine App ablegen.

Browser geben die Kamera nur über **HTTPS** frei, deshalb:
```bash
./start.sh --https        # erzeugt ein selbstsigniertes Zertifikat, startet auf https://<LAN-IP>:8443
```
1. Am Handy (gleiches WLAN) `https://<LAN-IP>:8443/scan` öffnen und die Zertifikatswarnung einmal bestätigen.
2. Danach das Modell neu laden, damit die QR-Codes die LAN-Adresse enthalten.
3. QR-Codes zum Testen: Dashboard → **Etiketten** (druckbar: Paletten, Wände, Bauabschnitte, Gebäude).

Ohne HTTPS funktioniert der Weg über die normale Kamera-App des Handys: Sie öffnet den Link im QR-Code. Wer angemeldet ist, landet damit direkt im Objekt mit den Aktionen seiner Rolle, alle anderen sehen den öffentlichen Produktpass.

## Bedienung

Nach der Anmeldung öffnet sich die App. Die Hauptnavigation steht **oben**: Projekt · 1 Fertigung · 2 Lieferung · 3 Logistik · 4 Bau · 5 Abnahme · 6 Betrieb · 7 Rückbau (PRO: · Kaufmännisch) · Verwaltung.

Jeder Bereich hat ein **Dropdown**: Fährt man mit der Maus darüber, erscheinen alle Unterfunktionen mit einer kurzen Beschreibung. So kommst du auf drei Wegen zu einer Unterfunktion:
- **Dropdown** in der Navigation.
- **Bereichsübersicht:** Ein Klick auf den Bereichsnamen öffnet eine Übersicht, in der jede Unterfunktion eine eigene Kachel mit „Öffnen“ und „⧉ Eigenes Fenster“ hat.
- **Reiterleiste** unter der Überschrift jeder Unterseite, für den schnellen Wechsel innerhalb eines Bereichs.

Weitere Hinweise:
- **Eigenes Fenster:** Jede Unterseite lässt sich mit „⧉ Eigenes Fenster“ ohne Navigation in einem eigenen Browserfenster öffnen, zum Beispiel Bauablauf auf dem zweiten Bildschirm und Live-3D auf dem ersten. Adresse: `/?fenster=1#/bau/ablauf`.
- **Schrittstatus:** Erledigte Schritte bekommen in der Navigation einen grünen Haken, der nächste Schritt ist farbig umrandet.
- **Farben:** Akzentfarbe RAL 190 40 45 (Petrol, ≈ #00706a) mit kühlen Grautönen.
- **Firmenprofile:** Projekt → Projektbeteiligte bzw. Benutzermenü → „Mein Firmenprofil“.
  - Inhalt: Adresse, Ansprechpartner, Leistungen, Zertifikate, Logo, Personen und der Beitrag der Firma zu den Begleitkarten (Anzahl Ereignisse nach Tätigkeit, Roboter, Lieferungen, Chargen, zuständige Mängel).
  - Bearbeiten dürfen der Admin und Mitglieder der Firma mit Dashboard-Zugang.
  - E-Mail-Adressen der Mitarbeitenden sehen nur der Admin und die Firma selbst.

| Bereich | Unterseiten |
|---|---|
| **Projekt** | Cockpit · Meine Aufgaben · Modell / IFC · 3D-Zwilling · Begleitkarten-Protokoll · Exporte & Etiketten · Projektbeteiligte (Firmenprofile) |
| **1 Fertigung** | Bedarf & Stückliste · Produktion (PRO: live) · Chargen & Werks-QS · Produktpässe |
| **2 Lieferung** | Versand & Lieferscheine · Transport · Warenannahme |
| **3 Baustellenlogistik** | Paletten · Lagerzonen · Bereitstellung am Roboter |
| **4 Bau** | Bauablauf & Abschnitte · Live-Ansicht 3D · Roboter · Prüfung & Abweichungen · Übergaben R1 → R2 (PRO: + Mängel) |
| **5 Abnahme** | Checkliste · Protokoll & Übergabe |
| **6 Betrieb** | Gebäudezustand · Meldungen & Rückverfolgung (PRO: + Gewährleistung) |
| **7 Rückbau** | Rückbau-Varianten · Materialbilanz & Re-Use |
| **Kaufmännisch** (PRO) | Leistungsverzeichnis · Nachträge · Abschlagsrechnungen · Verträge & Dokumente · Anforderungen · LEED/Brandschutz/DoP |
| **Verwaltung** (nur Admin) | Personen · Registrierungen · Firmen · Rollen & Rechte · Roboter & Tokens · Einstellungen · Postausgang · Audit-Log |
| **Mein Konto** (Benutzermenü oben rechts) | Profil, Passwort, angemeldete Geräte, Konto löschen · Mein Firmenprofil |

So bedienst du die App:
- **Sichtbarkeit:** Jede Person sieht nur die Bereiche und Unterseiten, für die ihre Rolle Rechte hat. Der Fahrer sieht zum Beispiel nur Aufgaben und Lieferung; der Bauherr sieht Abrechnung und Nachweise, aber keine Roboter-Interna.
- **Begleitkarte öffnen:** Ein Klick auf eine Charge, Palette, einen Abschnitt oder ein Bauteil öffnet rechts die **Begleitkarte**. Sie zeigt Angaben, Lebenslauf und genau die Aktionen, die deine Rolle in diesem Zustand ausführen darf (dieselbe Logik wie die Scanner-App). „Im 3D-Modell zeigen“ springt zum Stein im Zwilling.
- **Suchfeld:** Das Suchfeld oben öffnet jeden Code direkt, zum Beispiel eine SSCC, eine GS1-Digital-Link-URL oder eine Bauteil-ID.
- **Kopfzeile:** Dort stehen Simulationszeit, Betriebsmodus (Klick zum Umschalten, wenn die Rolle es darf) und der laufende Vorgang mit Stopp-Knopf.
- **3D-Dashboard:** Das bisherige 3D-Dashboard gibt es weiterhin unter **/zwilling** (eigenes Fenster), eingebettet unter „3D-Zwilling“ bzw. „Live-Ansicht 3D“.

## Konten, Registrierung und Anmeldung

**Anmelden** geht mit E-Mail-Adresse oder Benutzername plus Passwort, oder mit **„Mit Google anmelden“**, sobald Google eingerichtet ist.

**Selbstregistrierung** (`/registrieren`):
1. Die Person gibt Name, E-Mail, Passwort, Firma, gewünschte Rolle und eine optionale Nachricht an.
2. Sie bestätigt ihre E-Mail-Adresse über einen Link. Der Link ist 48 h gültig und kann erneut angefordert werden.
3. Das Konto **wartet auf Freigabe**. Die Admins bekommen eine Mail, und in der Seitenleiste erscheint ein Zähler bei „Registrierungen“.
4. Der Administrator wählt eine Firma (oder legt sie an), vergibt die Rolle und schaltet frei bzw. lehnt mit Begründung ab. Die Person bekommt eine Mail.
   - Vor der Freigabe sieht die Person **nichts**. Rollen vergibt immer der Admin.

**Mit Google:**
- Neue Google-Konten durchlaufen ebenfalls die Freigabe; die E-Mail-Bestätigung entfällt, weil Google die Adresse schon bestätigt hat.
- Gibt es schon ein Konto mit derselben E-Mail, wird es verknüpft.
- Mit `GOOGLE_ALLOWED_DOMAINS` lassen sich nur bestimmte Firmen-Domains zulassen.

**Einladung:** Unter Verwaltung → Personen lädt der Admin eine Person mit E-Mail, Firma und Rolle ein. Sie bekommt einen Link (7 Tage gültig), legt ihr Passwort selbst fest und ist sofort aktiv.

**Passwort vergessen** (`/passwort-vergessen`):
- Die Person bekommt einen Link (1 h gültig, nur einmal nutzbar).
- Nach dem Zurücksetzen werden alle anderen Sitzungen abgemeldet.
- Der Admin kann den Link auch selbst auslösen (Verwaltung → Personen → „Passwort-Link“).

**Sicherheit:**
- **Passwortregel:** mindestens 10 Zeichen und drei von vier Zeichenarten, alternativ 16+ Zeichen; keine häufigen Passwörter; weder Name noch E-Mail im Passwort.
- **Hashing:** Passwörter werden mit scrypt gehasht.
- **Sperre:** Nach 5 Fehlversuchen ist das Konto 15 Minuten gesperrt; Login, Registrierung und Reset sind zusätzlich pro IP begrenzt.
- **Keine Auskunft über Konten:** Registrierung und „Passwort vergessen“ verraten nicht, ob eine Adresse schon existiert.
- **Formular-Schutz:** Die Registrierung hat ein Honeypot-Feld gegen Bots.
- **Konto löschen:** Jede Person kann ihr Konto selbst löschen (Mein Konto). Es wird anonymisiert, ihre Einträge auf den Begleitkarten bleiben als Bau-Nachweis erhalten.

**E-Mail-Versand:**
- Ohne Mailserver landen alle Mails im **Postausgang** (Verwaltung → Postausgang) und im Server-Log. Für Demos reicht das: Die Links lassen sich dort anklicken bzw. weitergeben.
- Für echten Versand `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` und `SMTP_FROM` setzen. Bei Gmail ist dafür ein App-Passwort nötig.

**Google einrichten:**
1. In der Google Cloud Console unter APIs & Dienste → Anmeldedaten eine OAuth-Client-ID vom Typ *Webanwendung* anlegen.
2. Als Weiterleitungs-URI `<BASE_URL>/auth/google/callback` eintragen.
3. `GOOGLE_CLIENT_ID` und `GOOGLE_CLIENT_SECRET` setzen.

Google erlaubt als Adresse nur `localhost` oder eine echte Domain mit HTTPS, keine nackte IP-Adresse.

## Administration (nur für den Administrator)

Der Bereich **Verwaltung** (früher `/admin`) ist ausschließlich für Konten mit der Rolle *Administrator* erreichbar. Alle anderen Rollen bekommen dort „403 – keine Berechtigung“, auch über die API.

Dort lässt sich Folgendes verwalten:
- Personen anlegen, sperren, Rolle und Firma ändern, Passwörter zurücksetzen
- Firmen anlegen
- Roboter anlegen und auf echt/sim stellen, Tokens verwalten
- Betriebsmodus (Simulation/Echtbetrieb) und Demo-Zugänge auf der Anmeldeseite
- Rollen-Matrix (Sichtbarkeit und Rechte) und Audit-Log einsehen

Schutzmechanismen:
- Der letzte aktive Administrator kann weder gesperrt noch herabgestuft werden.
- Jede Person ändert ihr eigenes Passwort in der Scanner-App unter **Konto** (mindestens 8 Zeichen).

**Echtbetrieb ohne Demo-Konten:**
```bash
DEMO_USERS=0 ADMIN_PASSWORD='Sicheres-Passwort' ./start.sh
```
- Mit diesem Aufruf wird nur das Konto `admin` angelegt. Lässt du `ADMIN_PASSWORD` weg, wird ein Zufallspasswort erzeugt und einmalig im Log ausgegeben.
- Die Variablen wirken nur beim **ersten Start mit leerem Datenordner**. Wenn schon eine `data/auth.sqlite` existiert, bleiben die vorhandenen Konten unverändert.

## Rollen und Rechte

Jede Rolle hat zwei Seiten: **Sichtbarkeit** (welche Ereignisse und Angaben der Begleitkarte sie sieht) und **Rechte** (welche Aktionen sie auslösen darf). Die **Firma** grenzt zusätzlich ab, zum Beispiel sieht Spedition Nord die Paletten von Spedition Huber nicht. Die vollständige Matrix steht unter /admin.

| Rolle | sieht | darf (Scanner-App / Dashboard) |
|---|---|---|
| Öffentlich (ohne Anmeldung) | Produktpass: Produkt, GTIN, Leistungserklärung, CO₂, Status | – |
| Ziegelwerk | Produktion, Werks-QS-Messwerte, eigene Paletten | Bedarf, Produktion, Versand, **Charge sperren (Rückruf)** |
| Spedition | nur Paletten der eigenen Lieferungen | Abholung / Zustellung bestätigen |
| Polier / Lager | Paletten, Lieferscheine, Verbau-Ergebnis | Warenannahme, **Reklamation mit Foto**, Einlagern, am Roboter bereitstellen |
| Roboter-Operator | zusätzlich Roboter-Interna (Sensorwerte, Arbeits-/Übergabepakete) | Abschnitte vergeben, Material bereitstellen |
| Vermesser / Prüfer | Verbau-Ergebnis und Roboterdaten | Abschnitt per Scan prüfen, Abweichung melden (BCF) |
| Bauleitung | alles außer Produktionsdetails | Modell, Simulation, Bauablauf, Freigabe, Abnahme, Export |
| Hausverwaltung / FM | As-built (wer, wann, Lage, Prüfung), QS, Betrieb, Rückbau | Schaden melden (am Stein oder an der Wand per Schicht/Position), Begehung, Instandsetzung |
| Rückbauunternehmen | As-built, Betrieb, Rückbau | Steine bzw. ganze Wände ausbauen mit Verwertung |

Ausgeblendete Ereignisse erscheinen als Zähler („ausgeblendet (keine Berechtigung)“). Interna wie Sensorwerte oder Prüfmesswerte werden aus den Ereignissen entfernt, wenn die Rolle sie nicht sehen darf. Das gilt auch für den EPCIS-Export.

**Was nach einem Scan gemeldet wird:** Das reine Ansehen erzeugt **kein** EPCIS-Ereignis, es wird nur im Audit-Log festgehalten (wer hat wann was gescannt). Erst eine bestätigte Aktion schreibt ein Ereignis in die Begleitkarte. Es enthält die handelnde Person, Firma und Rolle, die Quelle (`scanner-app`, `dashboard`, `roboter-api`, `simulation`) und gegebenenfalls ein Foto.

## Simulation und Echtbetrieb

Der Modus wird im Dashboard (Kopfzeile) oder unter /admin umgestellt.

| | Simulation | Echtbetrieb |
|---|---|---|
| Fertigung | Knöpfe im Dashboard (ERP simuliert) | gleich (ERP-Anbindung wäre der nächste Schritt) |
| Lieferung, Annahme, Lager | Knöpfe 4–5 im Dashboard | Scanner-App: Fahrer, Polier |
| Bau | Knopf 6 baut alle Abschnitte automatisch | Bauablauf je Abschnitt: vergeben → Roboter baut → prüfen → freigeben |
| Roboter | simuliert | pro Roboter wählbar: **sim** oder **echt** – beide gleichzeitig möglich |

### Echten Roboter anbinden
1. Unter /admin den Roboter auf **echt** stellen und sein **Token** kopieren.
2. Im Dashboard (Bauablauf) oder in der Scanner-App (QR des Bauabschnitts) den Abschnitt an diesen Roboter vergeben.
3. Auf dem Roboter-Rechner starten:
   ```bash
   python tools/roboter_client.py --url http://<server>:8000 --id R1 --token <TOKEN>
   ```
   Das Skript braucht nur die Python-Standardbibliothek. Ohne Hardware verhält es sich wie ein Roboter. Für den echten Roboter ersetzt du die zwei markierten Funktionen `palette_scannen()` und `stein_setzen()`, z. B. durch eine ROS-2-Action bzw. MoveIt.

Roboter-API (Header `X-Robot-Token`):

| Methode | Pfad | Inhalt |
|---|---|---|
| GET | `/api/robot/{id}/auftrag` | offene Elemente des Abschnitts mit Soll-Pose (Projekt-KS, m), bereitgestellte Paletten, Übergabepaket |
| POST | `/api/robot/{id}/verlegt` | `{guid, istPose:{x,y,z,rz}, sscc, sensor, ok}` → Abweichung wird aus der echten Pose berechnet |
| POST | `/api/robot/{id}/heartbeat` | `{status, pose, batterie}` → online-Anzeige |
| POST | `/api/robot/{id}/stoerung` | `{guid, grund}` → Issue an die Bauleitung |

Mit `MQTT_URL` gibt es dieselben Nachrichten zusätzlich per MQTT: `begleitkarte/roboter/{id}/verlegt|heartbeat|stoerung` (Feld `token`) und Aufträge auf `…/auftrag`.

Die Plattform prüft jede Meldung. Abgelehnt wird zum Beispiel:
- ein Element, das nicht zum vergebenen Abschnitt gehört
- ein Element, das bereits verlegt ist
- eine gescannte Palette mit **falschem Material**
- eine Palette aus einer gesperrten Charge

## Was in jedem Schritt passiert

| Schritt | System | Ereignis (EPCIS bizStep) | Daten |
|---|---|---|---|
| Modell / Verlegeplan | Zwilling | `other` (Verlegeplan) | IFC → Steine (`IfcBuildingElementPart`), Stürze (`IfcBeam`), Abschnitte, Reihenfolge |
| 1 Bedarf | Fertigung | `creating_class_instance` | Produktpass je GTIN, Leistungserklärung (EN 771-1), GWP |
| 2 Produktion | Fertigung | `commissioning`, `inspecting`, `packing` | Charge, Brennofen/-temperatur, QS-Messwerte (gesperrt/freigegeben), Palette (SSCC) + QR |
| 3 Versand | Fertigung | `shipping` | digitaler Lieferschein (angelehnt an DESADV / DIN SPEC 91454) |
| 4 Anlieferung | Bau | `transporting`, `arriving`, `receiving` | QR-Scan, Abgleich Lieferschein, Reklamation → Nachproduktion |
| 5 Logistik | Bau | `storing`, `picking` | Lagerzone/Platz, Bereitstellung am Roboter |
| 6 Bau | Bau | `installing`, `inspecting`, `repairing`, `replacing`, `decommissioning` | Stein-ID ↔ Palette ↔ Charge ↔ Mörtel-Charge, Ist-Pose, Abweichung, Sensorwerte, Scan, BCF-Issues |
| Übergabe R1 → R2 | Zwilling | `other` (Übergabepaket) | Ist-Höhe der letzten Lage je Wand, Startpose, Referenzmarker, offene Issues, Restmaterial |
| 7 Abnahme | Bau | `accepting` | Status „abgenommen“, Zwilling als IFC an den Betrieb |
| Betrieb | Betrieb | `inspecting`, `repairing`, `removing` | Begehung, Riss mit Chargen-Rückverfolgung, Umbau |
| Rückbau | Betrieb | `disassembling` / `destroying`, `commissioning` | Verwertung je Stein, Re-Use-Charge mit Verweis auf die Vorgeschichte |

**Statusmodell je Stein:**
geplant → verlegt (Sensor ok) → Scan verifiziert → abgenommen → (in Prüfung / beschädigt) → ausgebaut / rückgebaut. Abweichungen erzeugen ein Issue und Nacharbeit.

## Architektur und Code

```
app/
  core/        Event-Store (EPCIS 2.0, Hash-Kette), IDs (GTIN, SSCC, GS1 Digital Link), QR, MQTT-Bus, SQLite
  twin/        IFC erzeugen/laden, Wände zerlegen (layout.py), Steine ins IFC schreiben, Export mit Psets
  fertigung/   SYSTEM 1 – Bedarf, Produktion, Werks-QS, Palettieren, Versand
  bau/         SYSTEM 2 – Anlieferung, Warenannahme, Logistik, Roboter, Scan, Übergabe, Abnahme
  betrieb/     SYSTEM 3 – Betrieb (Begehung, Schaden, Umbau) und Rückbau (Optionen, Ausführung, Re-Use)
  auth/        Anmeldung, Firmen, Rollen (Sichtbarkeit + Rechte), Audit-Log, Sichtbarkeitsfilter
  robots/      Roboter-API (REST + MQTT-Brücke)
  sim/         Plattform (verbindet alles), Produktkatalog
  web/         Begleitkarte (rollengefiltert), Aktionen nach dem Scan, Aufgabenlisten, Etiketten, Resolver-Seite
  main.py      FastAPI: REST-API, GS1-Resolver, Exporte, Frontend
static/        Dashboard (three.js-Zwilling), Scanner-App (scan.html), Admin, Anmeldung
tools/         roboter_client.py (Vorlage für echte Roboter), make_cert.py (HTTPS für die Handy-Kamera)
```

### Aufteilung in drei Systeme
Im Prototyp laufen alle Systeme in einem Prozess, also der Idealfall einer durchgehenden Plattform. Die drei Fachsysteme rufen sich aber nie direkt auf, sondern schreiben und lesen nur über den Event-Store. Für drei getrennte Systemarchitekturen braucht es deshalb nur wenige Änderungen:

| | System 1 Fertigung | System 2 Bauphase | System 3 Betrieb & Rückbau |
|---|---|---|---|
| Betreiber | Ziegelwerk | GU / Bauleitung | Eigentümer / FM |
| Eigene Daten | ERP/MES, Labor | Zwilling (Bau), Roboter, Scans | CAFM, Zwilling (AIM) |
| Schreibt Ereignisse | Produkt, Charge, Palette | Lieferung, Verbau, Prüfung | Betrieb, Umbau, Rückbau |
| Übergabe an nächstes System | Begleitkarte (QR / URL) + Lieferschein | IFC + EPCIS-Dokument + Materialpass | Re-Use-Begleitkarte |

So geht die Aufteilung:
1. `core/epcis.py` als eigenen Dienst betreiben (EPCIS-Capture- und Query-API, z. B. openEPCIS)
2. In jedem System statt `P.events.capture(...)` einen HTTP-POST an die Capture-API senden
3. Der Resolver (`/01/...`, `/00/...`) bleibt zentral, damit QR-Codes über Systemgrenzen hinweg funktionieren

### Schnittstellen und Formate
- **IDs:** GTIN-14, Charge (AI 10), SSCC-18 (Palette), Stein-ID = IFC-GlobalId. Der QR-Code enthält eine GS1-Digital-Link-URL. Das Firmenpräfix 4012345 ist ein Platzhalter.
- **Ereignisse:** GS1 EPCIS 2.0 als JSON-LD. Eigene Felder haben das Präfix `bk:`. Jedes Ereignis ist per SHA-256 mit dem vorherigen verkettet; „Kette prüfen“ erkennt Manipulation.
- **Zwilling:** IFC 4 bzw. IFC2X3 über IfcOpenShell. Steine sind `IfcBuildingElementPart` (aggregiert an `IfcWall`), Stürze `IfcBeam`. Die Daten stehen im Pset `BK_Begleitkarte`, die Produktdaten im Pset `BK_Produkt` am Typ.
- **Roboter-Telemetrie:** MQTT-Topic `begleitkarte/telemetrie/<Roboter>`. Ereignisse laufen auf `begleitkarte/events/<System>/<bizStep>`. MQTT ist aktiv, sobald `MQTT_URL` gesetzt ist.
- **Resolver:** `GET /01/{gtin}/10/{charge}`, `/00/{sscc}`, `/bauteil/{guid}`. Liefert HTML für Menschen und mit `?format=json` bzw. `Accept: application/ld+json` JSON für Maschinen.

### Wichtige API-Endpunkte
| Endpunkt | Zweck |
|---|---|
| `POST /api/model/demo`, `POST /api/model/upload` | Modell anlegen |
| `POST /api/action/{bedarf, produktion, versand, anlieferung, logistik, bau, abnahme, jahr, schaden, umbau, rueckbau, auto}` | Prozessschritte |
| `GET /api/card?kind=el|sscc|lot|gtin&key=…` | Begleitkarte als JSON |
| `GET /api/qr?kind=…&key=…&mode=url|compact` | QR-Code als SVG |
| `GET /api/export/ifc`, `/api/export/epcis`, `/api/export/materialpass` | Exporte |
| `GET /api/verify-chain` | Hash-Kette prüfen |
| `/docs` | automatische API-Dokumentation (Swagger) |

## Sicherheit (Prototyp-Stand)
- Passwörter werden mit scrypt gehasht. Sessions laufen über ein httpOnly-Cookie und sind 12 h gültig. Roboter melden sich mit einem eigenen Token an.
- Vor einem echten Einsatz:
  - Demo-Zugänge löschen bzw. ausblenden
  - ein echtes Zertifikat verwenden
  - das Upload-Verzeichnis begrenzen
  - die MQTT-Verbindung mit TLS und Benutzerdaten absichern

## Vereinfachungen (bewusst)
- Nur gerade Wände. Gekrümmte oder schräge Wände werden über die Bounding-Box angenähert. Ecken und Wandanschlüsse werden nicht verzahnt.
- Planziegel mit 1 mm Dünnbettfuge, Läuferverband, Raster 25 cm. Teilstücke gelten als Zuschnitt.
- Prüfwerte, Ausfallraten, Toleranzen, Kosten, CO₂-Faktoren und Rückbauquoten sind Beispiel- bzw. Annahmewerte (siehe `sim/catalog.py`, `betrieb/service.py`).
- Simulationszeit statt Echtzeit. Die Simulation ist reproduzierbar (Seed 42).
- Ein Prozess und eine SQLite-Datenbank (`data/`). Zum Zurücksetzen den Ordner `data/` löschen oder das Modell neu laden.
