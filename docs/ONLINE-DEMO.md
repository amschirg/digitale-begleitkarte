# Prototyp online stellen und per Link teilen

Ziel: Dein Prof bekommt **einen Link** auf die Startseite und kann Version 1 und 3 direkt im Browser ausprobieren –
ohne Installation. Version 2 (Datenbank-Vergleich) braucht vier Datenbank-Server und bleibt lokal (Docker);
für sie liegen Screenshots in der README.

## 1. Repository auf GitHub anlegen (ca. 5 min)
1. Auf github.com anmelden → „New repository“ → Name z. B. `digitale-begleitkarte` → **Private** → „Create repository“.
2. Inhalt hochladen – entweder
   * im Browser: „uploading an existing file“ → den **Inhalt** des Ordners `Prototyp\neu` hineinziehen, oder
   * mit GitHub Desktop: „Add local repository“ → Ordner `Prototyp\neu` → „Publish repository“.
3. Prof als Leser einladen: Settings → Collaborators → „Add people“ → GitHub-Name oder E-Mail.

## 2. Version 1 und 3 online stellen mit Render (kostenlos, ca. 15 min)
1. Auf render.com mit dem GitHub-Konto anmelden.
2. „New“ → „Blueprint“ → das Repository wählen → Render liest `render.yaml` und legt drei Dienste an:
   `begleitkarte-1-plattform`, `begleitkarte-3-kreislauf-simulator`, `begleitkarte-startseite`.
3. Warten, bis alle drei „Live“ sind (der erste Build dauert ca. 5–10 min).
4. Bei `begleitkarte-1-plattform` unter „Environment“ `BASE_URL` auf dessen eigene Adresse setzen
   (z. B. `https://begleitkarte-1-plattform.onrender.com`) – sonst zeigen die QR-Codes auf localhost.
5. In `0-startseite/config.js` unter `online` die beiden Adressen eintragen und hochladen (committen):

   ```js
   online: {
     plattform: "https://begleitkarte-1-plattform.onrender.com",
     datenbanken: "",
     simulator: "https://begleitkarte-3-kreislauf-simulator.onrender.com",
   },
   ```
6. Den Link von `begleitkarte-startseite` (z. B. `https://begleitkarte-startseite.onrender.com`) an den Prof schicken.

Hinweise: Kostenlose Render-Dienste schlafen nach ca. 15 min ohne Nutzung ein; der erste Aufruf dauert dann bis zu einer
Minute. Daten (Modell, Simulation) gehen beim Einschlafen verloren – für eine Demo ist das in Ordnung.

## Alternative: Startseite über GitHub Pages
Statt bei Render kann die Startseite auch über GitHub Pages laufen: Settings → Pages → Source „GitHub Actions“. Der
Workflow `.github/workflows/startseite-pages.yml` veröffentlicht dann bei jeder Änderung in `0-startseite` automatisch.
(GitHub Pages funktioniert dafür nur bei öffentlichen Repositories oder mit einem bezahlten bzw. Education-Konto.)

## Was der Prof sieht
* Startseite: Kennzeichnung (QR-Code / TipToi online / TipToi offline) wählen → „Öffnen“ startet die Version gleich
  mit dieser Einstellung.
* Version 1: Login `admin` / `demo` (oder eine andere Rolle, Passwort `demo`).
* Version 3: sofort nutzbar, Studie unter „Studie (Auswertung)“.
