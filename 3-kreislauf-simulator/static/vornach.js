// Vor- und Nachteile der drei Kennzeichnungs-Varianten (QR dauerhaft, Punktraster online, Punktraster offline) – allgemein und datenbanktechnisch
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const V = {
  fest: {
    titel: 'QR-Code dauerhaft',
    kurz: 'Ein Code fürs ganze Leben – alle Informationen liegen in der Datenbank.',
    pro: [
      'Nur einmal anbringen (im Werk), nie neu drucken – geringster Aufwand',
      'Standardisiert: GS1 Digital Link (GTIN + Seriennummer), weltweit eindeutig',
      'Jedes Smartphone kann lesen, keine Spezialgeräte',
      'Unbegrenzte Datenmenge – der Code enthält nur die Adresse',
      'Gleiche Kennung über mehrere Lebenszyklen: Herkunft bei Wiederverwendung lückenlos nachvollziehbar',
      'Lasergravur auf Alu-Etikett ist robust und günstig',
    ],
    con: [
      'Ohne Datenbank bzw. Resolver liefert der Code nur ID und Produktgruppe',
      'Sichtbares Etikett: kann beschädigt, überstrichen oder entfernt werden',
      'Bei verdeckten Bauteilen (unter Putz, Dämmung) im Betrieb nicht lesbar',
      'Alterung über Jahrzehnte – beim Rückbau oft nur noch ca. 50 % lesbar',
      'Abhängig vom Plattformbetreiber: Domain und Dienst müssen 50+ Jahre bestehen',
    ],
    db: [
      ['Schlüssel', 'Der Code ist der unveränderliche Primärschlüssel → Auflösung per Index in O(1), keine Versionen nötig.'],
      ['Datenmodell', 'Bauteilakte (Stammdaten) + append-only Ereignis-Log; der aktuelle Stand ist eine Projektion der Ereignisse.'],
      ['Kritischer Punkt', 'Die zentrale Datenbank ist „Single Point of Truth“ und zugleich „Single Point of Failure“ – Backups, Langzeitarchiv und offene Exporte (IFC, EPCIS) sind Pflicht.'],
      ['Resolver', 'Ein Dienst muss die URL dauerhaft auf den Datensatz umleiten (auch nach Firmenwechsel/Insolvenz) – organisatorisch die größte Hürde.'],
      ['Rechte', 'Viele Schreibende (Hersteller, Logistik, GU, Betreiber, Rückbau) auf denselben Datensatz → Rollen- und Rechtekonzept je Ereignistyp.'],
      ['Empfehlung', 'Relationale DB (z. B. PostgreSQL) mit JSONB für wechselnde Felder und einer Ereignistabelle mit Hash-Kette; Graph-DB optional für Kreislauf-Analysen.'],
    ],
    schema: 'bauteil(id PK = Code, gtin, serial, stammdaten JSON)\nereignis(seq PK, bauteil_id FK, zeit, typ, daten JSON, prev_hash, hash)\nbeziehung(von FK, rel, nach FK)   -- ersetzt_durch, wiederverwendet_als',
  },
  punktcode: {
    titel: 'TipToi online (Punktraster, Daten in der DB)',
    kurz: 'Ein kaum sichtbares Punktraster auf der ganzen Oberfläche – gelesen mit einem Lesestift.',
    pro: [
      'Unauffällig bis unsichtbar (IR-Tinte) – keine Etiketten auf Sichtbeton, Fassade, Möbeln',
      'Die ganze Oberfläche ist codiert: auch Bruchstücke und teilweise verschmutzte Flächen bleiben lesbar',
      'Zonen: verschiedene Informationen je Bereich (z. B. Anschluss, Bewehrung, Beschichtung)',
      'Am besten lesbar beim Rückbau (Simulation ca. 80 %+), altert kaum',
      'Gleiche Kennung über mehrere Lebenszyklen wie beim festen QR-Code',
      'Schwer zu fälschen, da nicht als Code erkennbar',
    ],
    con: [
      'Spezieller Lesestift nötig – kein normales Smartphone',
      'Aufbringung im Werk aufwendiger (Druck- bzw. Prägetechnik je Material)',
      'Sehr kleine Datenmenge (Bauteilnummer + Zone) → ohne Datenbank nur die ID',
      'Unter Putz oder Farbe nicht lesbar (erst nach Freilegen)',
      'Kein Bau-Standard (anders als GS1) → Abhängigkeit vom Systemanbieter',
    ],
    db: [
      ['Schlüssel', 'Zusammengesetzt aus Bauteilnummer (32 bit) und Zone (8 bit) → die Zone wird über eine eigene Zuordnungstabelle in Informationsbereiche übersetzt.'],
      ['Nummernkreis', '32-bit-Nummern müssen über alle Hersteller eindeutig sein → zentrale Vergabe von Nummernblöcken (ähnlich GS1-Präfixen).'],
      ['Kritischer Punkt', 'Wie beim festen QR-Code: alle Daten liegen in der Datenbank – Archiv, Backups und offene Exporte sind Pflicht.'],
      ['Lesevorgänge', 'Der Stift erzeugt viele Lesungen (jede Berührung) → Lesungen als Zeitreihe/Log speichern, nur relevante als Ereignis übernehmen.'],
      ['Zonen-Daten', 'Je Bauteiltyp eine Zonen-Definition (welcher Bereich zeigt welche Felder) → gut als JSON-Dokument je Typ abzulegen.'],
      ['Empfehlung', 'Relationale DB mit Zonen-Zuordnung und Ereignistabelle; Graph-DB für Herkunft und zweites Leben.'],
    ],
    schema: 'bauteil(nr PK 32 bit, stammdaten JSON)\nzone(bauteiltyp, zone_nr, bereich, felder JSON)\nlesung(zeit, nr FK, zone, geraet)   -- Rohdaten Lesestift\nereignis(seq PK, nr FK, zeit, typ, daten JSON, prev_hash, hash)',
  },
  punktoffline: {
    titel: 'TipToi offline (Punktraster mit Infos vor Ort)',
    kurz: 'Wie das Punktraster online – aber bei jedem Schritt kommt eine Zone mit Kerndaten dazu. Lesbar auch ohne Datenbank.',
    pro: [
      'Kerndaten am Bauteil selbst: Charge, Prüfung, Leistungserklärung, Einbau, Zustand – auch ohne Netz, Server oder Plattformbetreiber',
      'Eine Kennung fürs ganze Leben: es wird nur angehängt, nie ein neues Etikett (keine Verwechslung alter Etiketten)',
      'Gleiche Lesbarkeit wie Punktraster online: ganze Oberfläche codiert, altert kaum',
      'Unauffällig bis unsichtbar (IR-Tinte)',
      'Gedruckte Punkte lassen sich nicht ändern, nur ergänzen – passt zum append-only Ereignis-Log',
    ],
    con: [
      'Drucker bei jedem Schritt nötig (Handdrucker bzw. Druckkopf am Greifer) – Aufwand ca. 30 s je Nachdruck',
      'Begrenzte Kapazität (Annahme ca. 1 kB je Bauteil) – nur Kerndaten; bei häufiger Wartung ist das Raster irgendwann voll',
      'Verdeckte Bauteile (Putz, Dämmung) können im Betrieb nicht nachgedruckt werden',
      'Spezieller Lesestift nötig – kein Smartphone',
      'Fälschungsschutz nötig (Signatur je Zone), sonst kann jeder Punkte dazudrucken',
    ],
    db: [
      ['Schlüssel', 'Wie beim Punktraster online: Bauteilnummer (32 bit) + Zone; die Zonen-Nr. entspricht hier dem Lebenszyklus-Schritt.'],
      ['Redundanz', 'Kerndaten liegen doppelt: im Raster und in der Datenbank. Regel: die Datenbank ist führend, das Raster ist die Notfall-Kopie.'],
      ['Formatpflege', 'Der Zoneninhalt muss in 50 Jahren noch dekodierbar sein → offenes Format (hier JSON + zlib) mit Versionsnummer.'],
      ['Kapazität', 'Belegte Bytes je Bauteil mitführen; ist das Raster voll, bleibt die Information nur in der Datenbank.'],
      ['Empfehlung', 'Relationale DB mit Zonen-Tabelle (Zone, Schritt, Bytes, Inhalt) und Ereignistabelle mit Hash-Kette.'],
    ],
    schema: 'bauteil(nr PK 32 bit, stammdaten JSON)\nraster_zone(nr FK, zone_nr, schritt, gedruckt, bytes, inhalt JSON)\nereignis(seq PK, nr FK, zeit, typ, daten JSON, prev_hash, hash)',
  },
};

// Bewertung 1–3 je Kriterium (fest, punktcode, punktoffline)
const KRIT = [
  ['Lesbarkeit beim Rückbau (nach Jahrzehnten)', 1, 3, 3],
  ['Nutzbar ohne Datenbank / offline', 1, 1, 3],
  ['Aufwand für die Kennzeichnung', 3, 2, 1],
  ['Datenmenge direkt am Bauteil', 1, 1, 2],
  ['Unauffälligkeit / Ästhetik', 1, 3, 3],
  ['Standardisierung (z. B. GS1)', 3, 1, 1],
  ['Lesegerät (Smartphone = gut)', 3, 1, 1],
  ['Fälschungs- und Manipulationssicherheit', 2, 3, 2],
  ['Gleiche Kennung im zweiten Leben', 3, 3, 3],
  ['Einfachheit der Datenbank', 3, 2, 2],
];
const dots = (n) => `<span class="dots">${[1, 2, 3].map((i) => `<i class="${i <= n ? 'f' : ''}"></i>`).join('')}</span>`;

export function renderVN(info) {
  const k = info.variante, v = V[k], keys = ['fest', 'punktcode', 'punktoffline'];
  const andere = keys.filter((x) => x !== k);
  let h = `<div class="card"><span class="eyebrow">Gewählte Kennzeichnung</span><h1>${esc(v.titel)}</h1><p class="muted">${esc(v.kurz)}</p></div>
    <div class="pc"><div class="card pro"><div class="card-h"><h3>Vorteile</h3></div><ul>${v.pro.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div>
    <div class="card con"><div class="card-h"><h3>Nachteile</h3></div><ul>${v.con.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></div></div>
    <div class="card"><div class="card-h"><h3>Datenbanktechnisch</h3></div>
      <table class="t">${v.db.map(([a, b]) => `<tr><td style="width:170px"><b>${esc(a)}</b></td><td>${esc(b)}</td></tr>`).join('')}</table>
      <div class="sec">Minimales Datenmodell</div><div class="schema">${esc(v.schema)}</div></div>
    <div class="card"><div class="card-h"><h3>Alle drei Varianten im Vergleich</h3><span class="muted small">●●● gut · ●○○ schwach</span></div><div class="tscroll">
      <table class="t"><tr><th>Kriterium</th>${keys.map((x) => `<th class="${x === k ? 'hl' : ''}">${esc(V[x].titel)}</th>`).join('')}</tr>
      ${KRIT.map(([n, ...w]) => `<tr><td>${esc(n)}</td>${w.map((x, i) => `<td class="${keys[i] === k ? 'hl' : ''}">${dots(x)}</td>`).join('')}</tr>`).join('')}</table></div></div>
    <div class="card"><div class="card-h"><h3>Datenbank-Optionen für alle Varianten</h3></div><div class="tscroll"><table class="t">
      <tr><th></th><th>Relational (PostgreSQL)</th><th>Polyglot (MongoDB + Neo4j + Redis)</th></tr>
      <tr><td>Bauteilakte mit wechselnden Feldern</td><td>JSONB-Spalte + Index</td><td>Dokument in MongoDB</td></tr>
      <tr><td>Lebenslauf / Ereignisse</td><td>Tabelle, Transaktionen, Hash-Kette</td><td>Collection, Hash-Kette</td></tr>
      <tr><td>Kreislauf (ersetzt / wiederverwendet / recycelt)</td><td>rekursives SQL – ausreichend bei kleinen Graphen</td><td>Neo4j – Pfadabfragen nativ</td></tr>
      <tr><td>Scan-Auflösung, Live-Stand</td><td>Index-Lookup, LISTEN/NOTIFY</td><td>Redis (im Speicher, Pub/Sub)</td></tr>
      <tr><td>Konsistenz</td><td>eine Transaktion über alles</td><td>je System getrennt, Abgleich nötig</td></tr>
      <tr><td>Langzeitbetrieb (50+ Jahre)</td><td>1 System, 1 Backup, SQL-Export</td><td>3 Systeme, 3 Backups, 3 Versionsstände</td></tr>
      <tr><td>Passt besonders zu</td><td>${esc(V.fest.titel)}, ${esc(V.punktcode.titel)}, ${esc(V.punktoffline.titel)}</td><td>plattformweite Kreislauf-Analysen über viele Projekte</td></tr>
    </table></div><p class="muted small">Diese Simulations-App hält alle Daten nur im Arbeitsspeicher; die echten Datenbank-Varianten zeigt das Projekt v6 (PostgreSQL bzw. MongoDB + Neo4j + Redis).</p></div>
    <div class="card"><div class="card-h"><h3>Kurz: wann welche Variante?</h3></div><table class="t">
      <tr><td><b>${esc(V.fest.titel)}</b></td><td>wenn eine dauerhafte Plattform sicher betrieben wird und günstige, einfache Kennzeichnung zählt</td></tr>
      <tr><td><b>${esc(V.punktcode.titel)}</b></td><td>wenn Sichtflächen unberührt bleiben sollen und die Lesbarkeit nach Jahrzehnten (Rückbau) entscheidend ist</td></tr>
      <tr><td><b>${esc(V.punktoffline.titel)}</b></td><td>wenn die Kerndaten auch dann am Bauteil verfügbar sein müssen, wenn es die Datenbank nicht mehr gibt</td></tr></table>
      <p class="muted small">Umschalten: links unten in der Seitenleiste – ${andere.map((x) => esc(V[x].titel)).join(' · ')}</p></div>`;
  document.getElementById('vn').innerHTML = h;
}
