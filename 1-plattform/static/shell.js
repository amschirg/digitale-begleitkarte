// App-Shell der Digitalen Begleitkarte: Navigation je Prozessschritt mit eigenen Unterseiten.
// Jede Unterseite ist eine eigene Ansicht (#/bereich/seite) – keine Wiederholung derselben Tabellen.
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (x, d = 0) => (x ?? 0).toLocaleString('de-DE', { maximumFractionDigits: d });
const eur = (x) => (x ?? 0).toLocaleString('de-DE', { style: 'currency', currency: 'EUR' });
const dt = (s) => (s || '').slice(0, 16).replace('T', ' ');

async function api(url, opt = {}) {
  if (opt.json !== undefined) { opt.body = JSON.stringify(opt.json); opt.headers = { 'Content-Type': 'application/json' }; opt.method ||= 'POST'; }
  const r = await fetch(url, opt);
  if (r.status === 401) { location.href = '/login?next=' + encodeURIComponent('/' + location.hash); throw new Error('Bitte anmelden'); }
  const ct = r.headers.get('content-type') || '';
  const d = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) throw new Error((d && d.detail) || r.statusText);
  return d;
}
const post = (url, json = {}) => api(url, { json });
function toast(msg, bad) {
  const t = document.createElement('div'); t.className = 'toast' + (bad ? ' bad' : ''); t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), bad ? 6500 : 3200);
}
async function guard(fn) { try { return await fn(); } catch (e) { toast(e.message, true); } }

// ------------------------------------------------------------------ Status-/Darstellungshilfen
const GOOD = ['freigegeben', 'abgenommen', 'extern_verifiziert', 'gelagert', 'bereitgestellt', 'angenommen', 'geprueft', 'erledigt', 'geschlossen', 'aktiv', 'erfüllt', 'online', 'verbaut', 'beauftragt'];
const BAD = ['gesperrt', 'reklamiert', 'beschaedigt', 'abweichung', 'nacharbeit', 'offen', 'fehler', 'abgelehnt', 'non_conformant', 'nicht', 'offline'];
function pill(s, cls) {
  const t = String(s ?? '');
  const c = cls || (BAD.some((b) => t.toLowerCase().includes(b)) ? 'bad' : GOOD.some((g) => t.toLowerCase().startsWith(g)) ? 'ok' : 'warn');
  return `<span class="pill ${c}">${esc(t.replace(/_/g, ' '))}</span>`;
}
const kpi = (l, v, s = '', cls = '') => `<div class="kpi ${cls}"><div class="l">${esc(l)}</div><div class="v">${v}</div>${s ? `<div class="s">${s}</div>` : ''}</div>`;
const card = (title, body, right = '', np = false) => `<div class="card"><div class="hd"><h2>${title}</h2>${right ? `<div class="r">${right}</div>` : ''}</div><div class="bd ${np ? 'np' : ''}">${body}</div></div>`;
const table = (head, rows, empty = 'Keine Einträge') => rows.length
  ? `<table class="t"><thead><tr>${head.map((h) => `<th class="${/^(Menge|Stk|Anzahl|Paletten|Elemente|verlegt|Stück|Rest|#|offen)/.test(h) ? 'num' : ''}">${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`
  : `<div class="empty">${esc(empty)}</div>`;
const empty = (title, text, btn = '') => `<div class="empty"><b>${esc(title)}</b>${esc(text)}${btn ? `<div>${btn}</div>` : ''}</div>`;
function header(eyebrow, title, text, acts = '') {
  return `<div class="pghd"><div class="tx"><div class="eyebrow">${esc(eyebrow)}</div><h1>${esc(title)}</h1>${text ? `<p>${text}</p>` : ''}</div><div class="acts">${acts}</div></div>`;
}
const ELSTAT = {
  geplant: ['geplant', '#c9c6bd'], sensorisch_bestaetigt: ['verlegt (Sensor)', '#c08a1e'], extern_verifiziert: ['per Scan geprüft', '#3b8bd0'],
  abgenommen: ['abgenommen', '#2e7d32'], abweichung: ['Abweichung', '#a32d2d'], in_pruefung: ['in Prüfung', '#7a5cc2'], beschaedigt: ['beschädigt', '#a32d2d'],
  ausgebaut: ['ausgebaut', '#6b6a64'], rueckgebaut: ['rückgebaut', '#444441'], wiederverwendet: ['wiederverwendet', '#00706a'],
};
const VERBAUT = ['sensorisch_bestaetigt', 'extern_verifiziert', 'abgenommen', 'abweichung', 'in_pruefung', 'beschaedigt'];
function statusBar(counts) {
  const tot = Object.values(counts || {}).reduce((a, b) => a + b, 0) || 1;
  const parts = Object.entries(counts || {}).sort((a, b) => Object.keys(ELSTAT).indexOf(a[0]) - Object.keys(ELSTAT).indexOf(b[0]));
  return `<div class="bar">${parts.map(([k, n]) => `<i style="width:${100 * n / tot}%;background:${(ELSTAT[k] || [k, '#999'])[1]}" title="${esc((ELSTAT[k] || [k])[0])}: ${n}"></i>`).join('')}</div>
    <div class="legend">${parts.map(([k, n]) => `<span style="--c:${(ELSTAT[k] || [k, '#999'])[1]}">${esc((ELSTAT[k] || [k])[0])} <b>${fmt(n)}</b></span>`).join('')}</div>`;
}

// ------------------------------------------------------------------ Zustand
const S = { me: null, st: null, meta: null, route: null, evCount: -1, busy: null, regs: 0, products: {} };
const can = (...p) => p.some((x) => (S.me?.perms || []).includes(x));
const sees = (...s) => s.some((x) => (S.me?.scopes || []).includes(x));
const PRO = () => S.meta?.edition === 'pro';
const done = (k) => (S.st?.done || []).includes(k);
async function runAction(name, params = {}) {
  await guard(async () => { await post('/api/action/' + name, params); toast('Gestartet: ' + name); await poll(true); });
}
const actBtn = (name, label, perm, cls = '', params) => (can(perm, 'simulation') && !(name === 'auto' && !can('simulation')))
  ? `<button class="btn ${cls}" data-run="${name}" ${params ? `data-p='${esc(JSON.stringify(params))}'` : ''} ${S.st?.busy ? 'disabled' : ''}>${label}</button>` : '';
function bindRun(root = document) {
  $$('[data-run]', root).forEach((b) => b.onclick = () => runAction(b.dataset.run, b.dataset.p ? JSON.parse(b.dataset.p) : {}));
  $$('[data-open]', root).forEach((b) => b.onclick = (e) => { e.stopPropagation(); openObj(b.dataset.open); });
}

// ------------------------------------------------------------------ Navigation (oben, mit Dropdowns)
// need: Rechte (perms) ODER Sichtbarkeiten (s:scope) – eines reicht. d = Kurzbeschreibung für Dropdown und Kacheln.
const NAV = [
  { key: 'projekt', title: 'Projekt', flat: true, d: 'Gesamtstand, Modell, Digitaler Zwilling und Projektbeteiligte', ico: '◫', items: [
    { p: 'cockpit/uebersicht', g: 'Steuerung', ico: '◫', t: 'Cockpit', d: 'Kennzahlen, Prozessstand, Roboter und letzte Ereignisse', need: ['dashboard'] },
    { p: 'cockpit/aufgaben', g: 'Steuerung', ico: '☑', t: 'Meine Aufgaben', d: 'Was für deine Rolle als Nächstes ansteht', need: [] },
    { p: 'projekt/terminplan', g: 'Steuerung', ico: '📅', t: 'Terminplan & Logistik', d: 'Wann gefertigt, geliefert und montiert wird – aktualisiert sich bei Verzögerungen automatisch', need: [] },
    { p: 'projekt/terminplan-bearbeiten', g: 'Steuerung', ico: '✎', t: 'Terminplan bearbeiten', d: 'Automatisch erzeugen, selbst anpassen, Excel/CSV/MS Project hochladen, Versionen', need: [] },
    { p: 'projekt/vorleistungen', g: 'Steuerung', ico: '▶', t: 'Vorleistungen simulieren', d: 'Projekt stellvertretend bis zu deinem Einstieg bringen (spätere Gewerke, Objektüberwachung, Bauherr …)', need: [] },
    { p: 'projekt/modell', g: 'Modell & Daten', ico: '⬚', t: 'Modell / IFC', d: 'Demo-Haus erzeugen oder IFC hochladen, Wände im Verlegeplan', need: ['dashboard'] },
    { p: 'projekt/zwilling', g: 'Modell & Daten', ico: '◈', t: '3D-Zwilling', d: 'Der Zwilling in 3D – Klick auf einen Stein zeigt seine Begleitkarte', need: ['dashboard'] },
    { p: 'projekt/begleitkarten', g: 'Modell & Daten', ico: '≡', t: 'Begleitkarten-Protokoll', d: 'Alle EPCIS-Ereignisse mit Filter und Hash-Kette', need: ['dashboard'] },
    { p: 'projekt/exporte', g: 'Modell & Daten', ico: '⇩', t: 'Exporte & Etiketten', d: 'IFC, EPCIS, Materialpass und QR-Etiketten', need: ['dashboard', 'export'] },
    { p: 'projekt/firmen', g: 'Beteiligte', ico: '◎', t: 'Projektbeteiligte', d: 'Firmenprofile aller beteiligten Unternehmen', need: [] },
    { p: 'firmen/profil', t: 'Firmenprofil', need: [], hidden: true },
  ] },
  { key: 'fertigung', n: 1, title: 'Fertigung', d: 'System 1 – Ziegelwerk: vom Bedarf bis zur palettierten, geprüften Charge', phase: 'produktion', items: [
    { p: 'fertigung/bedarf', t: 'Bedarf & Stückliste', d: 'Stückliste aus dem Zwilling, Produktpässe anlegen', need: ['fertigung', 's:fertigung', 'bau_steuern'] },
    { p: 'fertigung/produktion', t: 'Produktion', d: 'Brennen, Werks-QS, Palettieren und QR-Etikett', need: ['fertigung', 's:fertigung'], pro: 'LIVE' },
    { p: 'fertigung/chargen', t: 'Chargen & Werks-QS', d: 'Prüfwerte je Charge, Sperren und Rückruf', need: ['s:produkt'] },
    { p: 'fertigung/produkte', t: 'Produktpässe', d: 'Leistungserklärung, EPD und Chargen je Produkt', need: ['s:produkt'] },
  ] },
  { key: 'lieferung', n: 2, title: 'Lieferung', d: 'Vom Werk zur Baustelle: Lieferschein, Transport und Warenannahme per QR-Scan', phase: 'anlieferung', items: [
    { p: 'lieferung/versand', t: 'Versand & Lieferscheine', d: 'Lieferungen mit digitalem Lieferschein', need: ['fertigung', 'transport', 's:logistik'] },
    { p: 'lieferung/transport', t: 'Transport', d: 'Abholung und Zustellung je Lieferung', need: ['transport', 's:logistik'] },
    { p: 'lieferung/warenannahme', t: 'Warenannahme', d: 'Annahme, Sichtprüfung und Reklamationen', need: ['warenannahme', 'bau_steuern'] },
  ] },
  { key: 'logistik', n: 3, title: 'Logistik', long: 'Baustellenlogistik', d: 'Lagerzonen auf der Baustelle und Bereitstellung am Roboter', phase: 'logistik', items: [
    { p: 'logistik/paletten', t: 'Paletten', d: 'Alle Paletten mit Charge, Rest, Status und Ort', need: ['lager', 'warenannahme', 'dashboard'] },
    { p: 'logistik/lager', t: 'Lagerzonen', d: 'Belegung der Lagerzonen', need: ['lager', 'dashboard'] },
    { p: 'logistik/bereitstellung', t: 'Bereitstellung am Roboter', d: 'Paletten im Greifbereich der Roboter', need: ['bereitstellen', 'dashboard'] },
  ] },
  { key: 'bau', n: 4, title: 'Bau', d: 'System 2 – Roboter verlegen, Sensor und Scan prüfen, Übergabe an den nächsten Roboter', phase: 'bau', items: [
    { p: 'bau/ablauf', t: 'Bauablauf & Abschnitte', d: 'Abschnitte vergeben, prüfen, freigeben', need: ['bau_steuern', 'pruefen', 'dashboard'] },
    { p: 'bau/live', t: 'Live-Ansicht 3D', d: 'Baufortschritt in Echtzeit im Zwilling', need: ['dashboard'] },
    { p: 'bau/roboter', t: 'Roboter', d: 'Status, Modus (sim/echt) und Anbindung', need: ['roboter', 'bau_steuern', 'dashboard'] },
    { p: 'bau/pruefung', t: 'Prüfung & Abweichungen', d: 'Issues aus Sensorprüfung und Scan (BCF)', need: ['pruefen', 's:bau_asbuilt'] },
    { p: 'bau/uebergaben', t: 'Übergaben R1 → R2', d: 'Übergabepakete zwischen den Robotern', need: ['s:bau'] },
    { p: 'bau/maengel', t: 'Mängel', d: 'Objektüberwachung: Mängel melden und verfolgen', need: ['maengel', 'abrechnung_pruefen'], onlyPro: true },
  ] },
  { key: 'abnahme', n: 5, title: 'Abnahme', d: 'Übergang von der Bauphase in den Betrieb', phase: 'abnahme', items: [
    { p: 'abnahme/checkliste', t: 'Checkliste', d: 'Voraussetzungen und Abnahme erklären', need: ['abnahme', 'dashboard'] },
    { p: 'abnahme/protokoll', t: 'Protokoll & Übergabe', d: 'Kennzahlen und Übergabe-Unterlagen', need: ['abnahme', 'dashboard'] },
  ] },
  { key: 'betrieb', n: 6, title: 'Betrieb', d: 'System 3 – Begehungen, Schäden, Rückverfolgung und Umbau', phase: 'betrieb', items: [
    { p: 'betrieb/zustand', t: 'Gebäudezustand', d: 'Zustand der Bauteile, Begehung, Schaden, Umbau', need: ['betrieb', 's:betrieb'] },
    { p: 'betrieb/meldungen', t: 'Meldungen & Rückverfolgung', d: 'Schäden mit Chargen-Rückverfolgung', need: ['betrieb', 's:betrieb'] },
    { p: 'betrieb/gewaehrleistung', t: 'Gewährleistung', d: 'Mängel in der Gewährleistungsfrist', need: ['maengel'], onlyPro: true },
  ] },
  { key: 'rueckbau', n: 7, title: 'Rückbau', d: 'Varianten bewerten, ausführen und Bauteile wiederverwenden', phase: 'rueckbau', items: [
    { p: 'rueckbau/optionen', t: 'Rückbau-Varianten', d: 'Konventionell, selektiv oder robotisch – im Vergleich', need: ['rueckbau', 's:rueckbau'] },
    { p: 'rueckbau/bilanz', t: 'Materialbilanz & Re-Use', d: 'Was mit jedem Bauteil passiert ist', need: ['rueckbau', 's:rueckbau'] },
  ] },
  { key: 'gewerke', title: 'Gewerke', long: 'Gewerke & Produktionen', ico: '▤', sep: true, d: 'Alle Gewerke außer Mauerwerk: eigene Produktion, Lieferung und Montage – mit Außenbedingungen auf der Begleitkarte', items: [
    { p: 'gewerke/uebersicht', t: 'Übersicht aller Gewerke', d: 'Stand je Gewerk von der Fertigung bis zur Teilabnahme', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/beton', t: 'Rohbau: Beton & Bewehrung', d: 'Bodenplatte – Transportbeton, Bewehrung, Betonierbedingungen', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/fertigteile', t: 'Rohbau: Betonfertigteile', d: 'Elementdecken und Fertigteiltreppe – Werk, Kranmontage', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/stahlbau', t: 'Stahl- & Metallbau', d: 'Stahlträger, Stützen, Bleche, Geländer, Brüstungen – Werkstatt + Kranmontage', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/holzbau', t: 'Zimmerer- & Holzbau', d: 'Alle Holzbauteile – Abbund, Lieferung, Montage nur trocken', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/fenster', t: 'Fenster, Türen & Verglasung', d: 'Fenster, Türen, Pfosten-Riegel, Verglasungen – Fensterwerk, RAL-Montage', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/fassade', t: 'Dämmung, Fassade & Putz', d: 'Aufdachdämmung und Außenputz – Temperatur- und Regengrenzen', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/trockenbau', t: 'Trockenbau & Innenwände', d: 'Alle Nicht-Mauerwerkswände aus dem IFC: Metallständerwände, Vorsatzschalen, Unterdecken', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/tga', t: 'Haustechnik (TGA)', d: 'Lüftung, Abwasser, Trinkwasser – Druckprüfung frostfrei', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/ausbau', t: 'Bodenbeläge & Innenausbau', d: 'Alles Übrige aus dem IFC: Böden, Einbauten, Möbel, Proxy-Bauteile …', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/produktionen', t: 'Produktionen je Werkstoff', d: 'Beton, Stahl, Holz, Glas, Profile, Dämmstoff, Gips … – Werke, Chargen, QS, Zulieferungen', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung', 's:qs'] },
    { p: 'gewerke/qr', t: 'QR-Codes der Bauteile', d: 'QR-Code jedes Bauteils (Digital Link / Kompakt mit Wettercode), Etiketten drucken', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung'] },
    { p: 'gewerke/lieferungen', t: 'Alle Lieferungen', d: 'Lieferscheine auf die Baustelle + Zulieferungen zwischen den Werken', need: ['dashboard', 'gewerk', 'gu', 'objektueberwachung', 's:logistik'] },
  ] },
  { key: 'ou', title: 'Objektüberwachung', ico: '◉', d: 'Bauüberwachung für den Bauherrn: Bautagebuch, Witterung, Teilabnahmen und Mängel', items: [
    { p: 'ou/vorleistungen', t: 'Vorleistungen simulieren', d: 'Rohbau bzw. Gewerke stellvertretend simulieren, damit die Objektüberwachung loslegen kann', need: ['objektueberwachung'] },
    { p: 'ou/bautagebuch', t: 'Bautagebuch', d: 'Je Arbeitstag: Witterung, Leistungen, Lieferungen, Prüfungen – automatisch aus den Begleitkarten', need: ['objektueberwachung', 'gu', 'abnahme', 'admin'] },
    { p: 'ou/wetter', t: 'Wetter & Ausführungsbedingungen', d: 'Aktuelle Werte, Verlauf, Grenzwerte je Gewerk, Quelle (simuliert/echt/Sensor)', need: ['dashboard', 'gewerk', 'objektueberwachung'] },
    { p: 'ou/teilabnahmen', t: 'Teilabnahmen & Prüfungen', d: 'Teilabnahmen je Gewerk und alle Prüfereignisse', need: ['objektueberwachung', 'gu', 'pruefen', 'abnahme'] },
    { p: 'ou/maengel', t: 'Mängel', d: 'Mängel melden und verfolgen (alle Gewerke)', need: ['maengel', 'abrechnung_pruefen'], onlyPro: true },
  ] },
  { key: 'gu', title: 'GU', long: 'Generalunternehmer', ico: '◆', d: 'Steuerung aller Gewerke: Bauzeitenplan, Koordination und Nachunternehmer', items: [
    { p: 'gu/bauzeitenplan', t: 'Bauzeitenplan', d: 'Soll/Ist je Gewerk als Balkenplan – direkt aus den Ereignissen', need: ['gu', 'objektueberwachung', 'abnahme', 'admin'] },
    { p: 'gu/koordination', t: 'Koordination & Behinderungen', d: 'Vorleistungen, Wetterpausen, Freigaben – wer kann als Nächstes?', need: ['gu', 'objektueberwachung', 'admin'] },
    { p: 'gu/nachunternehmer', t: 'Nachunternehmer', d: 'Firmen je Gewerk mit Leistungsstand', need: ['gu', 'objektueberwachung', 'admin', 'gewerk'] },
  ] },
  { key: 'kaufm', title: 'Kaufmännisch', d: 'LV, Nachträge, Rechnungen, Verträge und Nachweise', onlyPro: true, sep: true, items: [
    { p: 'kaufm/firmen', t: 'Rechnungen & Nachträge je Firma', d: 'Jede Firma rechnet ihre Leistung selbst ab – Mengen automatisch aus Zwilling und Begleitkarten', need: ['dashboard', 'gewerk', 'fertigung', 'transport', 'roboter', 'pruefen', 'abrechnung', 'abrechnung_pruefen', 'objektueberwachung', 'gu'] },
    { p: 'kaufm/vertrag', t: 'Vertrag', need: [], hidden: true },
    { p: 'kaufm/lv', t: 'Leistungsverzeichnis', d: 'LV hochladen, Mengen aus dem Zwilling', need: ['abrechnung', 'abrechnung_pruefen'] },
    { p: 'kaufm/nachtraege', t: 'Nachträge', d: 'Anbieten, beauftragen, ablehnen', need: ['abrechnung', 'abrechnung_pruefen'] },
    { p: 'kaufm/rechnungen', t: 'Abschlagsrechnungen', d: 'Rechnung auf Knopfdruck als PDF + Excel', need: ['abrechnung', 'abrechnung_pruefen'] },
    { p: 'vertrag/dokumente', t: 'Verträge & Dokumente', d: 'Vertrag, LEED, Brandschutzkonzept hochladen', need: ['dokumente', 'abrechnung'] },
    { p: 'vertrag/anforderungen', t: 'Anforderungen', d: 'Erkannte Anforderungen und Erfüllung', need: ['dokumente', 'abrechnung'] },
    { p: 'vertrag/nachweise', t: 'LEED · Brandschutz · DoP', d: 'Nachweisdokumente automatisch erzeugen', need: ['dokumente'] },
  ] },
  { key: 'verwaltung', title: 'Verwaltung', d: 'Nur für den Administrator', right: true, sep: true, items: [
    { p: 'verwaltung/personen', t: 'Personen', d: 'Konten, Rollen, Einladungen', need: ['admin'] },
    { p: 'verwaltung/registrierungen', t: 'Registrierungen', d: 'Neue Konten freischalten', need: ['admin'], badge: () => S.regs },
    { p: 'verwaltung/firmen', t: 'Firmen', d: 'Firmen anlegen und Profile pflegen', need: ['admin'] },
    { p: 'verwaltung/rollen', t: 'Rollen & Rechte', d: 'Sichtbarkeit und Rechte je Rolle', need: ['admin'] },
    { p: 'verwaltung/roboter', t: 'Roboter & Tokens', d: 'Roboter anlegen, Modus, Tokens', need: ['admin'] },
    { p: 'verwaltung/einstellungen', t: 'Einstellungen', d: 'Betriebsmodus, Registrierung, Google, Mail', need: ['admin'] },
    { p: 'verwaltung/postausgang', t: 'Postausgang', d: 'Alle verschickten E-Mails', need: ['admin'] },
    { p: 'verwaltung/audit', t: 'Audit-Log', d: 'Wer hat wann was getan', need: ['admin'] },
  ] },
  { key: 'konto', title: 'Mein Konto', hidden: true, items: [{ p: 'konto', t: 'Profil & Sicherheit', need: [] }] },
];
// Nur die Prozessschritte 1–7 haben ein Dropdown – alle anderen Bereiche öffnen eine Übersichtsseite (Wichtigstes oben, Unterseiten als Kacheln)
NAV.forEach((s) => { if (!s.n) s.flat = true; });
const allowed = (it) => (!it.onlyPro || PRO()) && (!it.need.length || it.need.some((n) => n.startsWith('s:') ? sees(n.slice(2)) : can(n)));
const sections = () => NAV.filter((s) => !s.onlyPro || PRO()).map((s) => ({ ...s, items: s.items.filter(allowed) })).filter((s) => s.items.length);
const findItem = (p) => { for (const s of sections()) for (const it of s.items) if (it.p === p) return [s, it]; return [null, null]; };
const SOLO = new URLSearchParams(location.search).has('fenster');
const nextPhase = () => ['produktion', 'anlieferung', 'logistik', 'bau', 'abnahme', 'betrieb', 'rueckbau'].find((k) => !done(k));

function renderNav() {
  const secs = sections(); const np = nextPhase(); const cur = S.area;
  const keepOpen = $('#navbar .it.open')?.dataset.sec;
  $('#navbar').innerHTML = secs.filter((s) => !s.hidden && s.items.some((it) => !it.hidden)).map((s) => {
    const vis = s.items.filter((it) => !it.hidden);
    const badge = vis.reduce((a, it) => a + (it.badge ? it.badge() || 0 : 0), 0);
    const cls = [s.phase && done(s.phase) ? 'done' : '', s.phase && s.phase === np ? 'next' : '', cur === s.key ? 'active' : '', s.right ? 'right' : '', keepOpen === s.key ? 'open' : ''].join(' ');
    if (s.flat) return `${s.sep ? '<span class="sep"></span>' : ''}<div class="it flat ${cls}" data-sec="${s.key}"><a href="#/${s.key}" title="${esc(s.d || s.title)}"><span>${esc(s.title)}</span>${badge ? `<span class="badge">${badge}</span>` : ''}</a></div>`;
    return `${s.sep ? '<span class="sep"></span>' : ''}<div class="it ${cls}" data-sec="${s.key}"><a href="#/${s.key}" title="${esc(s.long || s.title)}">${s.n ? `<span class="sn">${done(s.phase) ? '✓' : s.n}</span>` : ''}<span class="${s.n ? 'lbl' : ''}">${esc(s.title)}${s.long ? `<span class="lbl-long"></span>` : ''}</span>${badge ? `<span class="badge">${badge}</span>` : ''}<span class="caret">▼</span></a>
      <div class="dd"><div class="dh"><b>${s.n ? `Schritt ${s.n} · ` : ''}${esc(s.long || s.title)}</b><span>${esc(s.d || '')}</span></div>
      ${vis.map((it) => `<a href="#/${it.p}" class="${S.route === it.p ? 'on' : ''}"><b>${esc(it.t)}${it.pro && PRO() ? ` <span class="tag">${it.pro}</span>` : ''}${it.badge && it.badge() ? ` <span class="badge" style="background:var(--bad);color:#fff;border-radius:8px;padding:0 5px;font-size:10px">${it.badge()}</span>` : ''}</b><span>${esc(it.d || '')}</span></a>`).join('')}
      <a href="#/${s.key}" class="all">Alle Funktionen im Bereich ${esc(s.title)} →</a></div></div>`;
  }).join('');
  $$('#navbar .it:not(.flat)').forEach((it) => {
    let t;
    it.onmouseenter = () => { if (matchMedia('(pointer:fine)').matches && innerWidth > 900) { clearTimeout(t); $$('#navbar .it.open').forEach((x) => x !== it && x.classList.remove('open')); it.classList.add('open'); } };
    it.onmouseleave = () => { t = setTimeout(() => it.classList.remove('open'), 160); };
    it.querySelector('.caret').onclick = (e) => { e.preventDefault(); e.stopPropagation(); it.classList.toggle('open'); };
    $$('a', it).forEach((a) => a.addEventListener('click', () => { it.classList.remove('open'); document.body.classList.remove('nav-open'); }));
  });
}
document.addEventListener('click', (e) => { if (!e.target.closest('#navbar')) $$('#navbar .it.open').forEach((x) => x.classList.remove('open')); });

// ------------------------------------------------------------------ Router
let TWIN = null;
function twinFrame() {
  if (!TWIN) { TWIN = document.createElement('iframe'); TWIN.src = '/zwilling?embed=1'; TWIN.title = '3D-Zwilling';
    TWIN.style.cssText = 'position:absolute;left:0;right:0;width:100%;border:0;background:var(--bg)'; TWIN.onload = () => { TWIN.dataset.loaded = 1; }; $('#main').appendChild(TWIN); }
  return TWIN;
}
function showTwin(top = 0) {
  const f = twinFrame(); const h = SOLO ? 44 : (innerWidth > 900 ? 98 : 52);
  $('#main').style.height = `calc(100vh - ${h}px)`; f.style.display = 'block'; f.style.top = top + 'px'; f.style.height = `calc(100% - ${top}px)`;
}
function hideTwin() { if (TWIN) TWIN.style.display = 'none'; $('#main').style.height = ''; }
function openWindow(p) { window.open('/?fenster=1#/' + p, '_blank', 'width=1320,height=880'); }

function decorate(page, sec, it) {
  const hd = $('.pghd', page);
  if (!hd || !it) return;
  hd.insertAdjacentHTML('beforebegin', `<div class="crumbs">${SOLO ? '' : `<a href="#/${sec.key}">${esc(sec.long || sec.title)}</a> › `}${esc(it.t)}</div>`);
  const acts = $('.acts', hd);
  acts.insertAdjacentHTML('afterbegin', resetBtn(ROUTE_PHASE[it.p]));
  if (!SOLO) acts.insertAdjacentHTML('beforeend', `<button class="btn win" title="Diese Ansicht ohne Navigation in einem eigenen Fenster öffnen">⧉ Eigenes Fenster</button>`);
  $('.win', hd)?.addEventListener('click', () => openWindow(it.p));
  const sib = sec.items.filter((x) => !x.hidden);
  if (sec.flat) hd.insertAdjacentHTML('afterend', `<nav class="subnav chips"><a href="#/${sec.key}" class="home">← Übersicht ${esc(sec.long || sec.title)}</a>${sib.map((x) => `<a href="#/${x.p}" class="${x.p === it.p ? 'on' : ''}">${esc(x.t)}</a>`).join('')}</nav>`);
  else if (sib.length > 1) hd.insertAdjacentHTML('afterend', `<nav class="subnav">${sib.map((x) => `<a href="#/${x.p}" class="${x.p === it.p ? 'on' : ''}">${esc(x.t)}</a>`).join('')}</nav>`);
}

async function route() {
  const raw = (location.hash.replace(/^#\/?/, '') || '').split('?')[0];
  let p = raw; S.param = null;
  const fm = raw.match(/^firmen\/(\d+)$/);
  if (fm) { p = 'firmen/profil'; S.param = +fm[1]; }
  const vm = raw.match(/^kaufm\/vertrag\/(.+)$/);
  if (vm) { p = 'kaufm/vertrag'; S.param = decodeURIComponent(vm[1]); }
  const area = sections().find((s) => s.key === p && !s.hidden);
  let [sec, it] = findItem(p);
  if (!it && !area) {
    const def = sections().some((s) => s.key === 'projekt') ? 'projekt' : (can('dashboard') ? 'cockpit/uebersicht' : sections()[0]?.items[0]?.p);
    if (p !== def) { location.replace('#/' + def); return; }
    [sec, it] = findItem(p);
  }
  S.route = raw; S.area = area ? area.key : sec.key;
  S.page = area ? { render: (el) => renderArea(el, area), live: !!area.flat } : (PAGES[p] || null);
  document.body.classList.remove('nav-open'); $('#drawer').classList.remove('open');
  const title = area ? (area.long || area.title) : it.t;
  document.title = `${title} – Digitale Begleitkarte${PRO() ? ' PRO' : ''}`;
  $('#solotitle').innerHTML = `${esc(area ? title : (sec.long || sec.title) + ' › ' + it.t)} <span class="mut">· Digitale Begleitkarte</span>`;
  $('#solomain').href = '/#/' + raw;
  renderNav(); hideTwin();
  const page = $('#page'); page.className = 'page'; page.innerHTML = '<div class="empty">Lade …</div>';
  window.scrollTo(0, 0);
  try { await (S.page ? S.page.render(page) : (page.innerHTML = empty('Seite fehlt', p))); if (!area) decorate(page, sec, it); bindRun(page); bindReset(page); S.lastHtml = page.innerHTML; }
  catch (e) { page.innerHTML = header(sec?.title || '', it?.t || '', '') + `<div class="note warn">${esc(e.message)}</div>`; }
}
async function refreshPage() {
  if (!S.page || !S.page.live) return;
  const page = $('#page');
  if ($('iframe', page)) return;                     // eingebettete Arbeitsbereiche aktualisieren sich selbst – nie neu laden
  if (page.contains(document.activeElement) && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  const [sec, it] = findItem(S.route);
  const tmp = document.createElement('div'); tmp.className = page.className;
  try { await S.page.render(tmp); if (it) decorate(tmp, sec, it); } catch (e) { return; }
  if (tmp.innerHTML === S.lastHtml) return;          // nichts geändert → DOM unangetastet lassen
  // Scrollpositionen (Fenster, scrollbare Tabellen) und aufgeklappte Details merken und nach dem Tausch wiederherstellen
  const y = window.scrollY, inner = $$('.scroll', page).map((e) => e.scrollTop), open = $$('details', page).map((d) => d.open);
  page.style.minHeight = page.offsetHeight + 'px';
  page.replaceChildren(...tmp.childNodes); S.lastHtml = page.innerHTML;
  bindRun(page); bindReset(page);
  $$('.scroll', page).forEach((e, i) => { if (inner[i]) e.scrollTop = inner[i]; });
  $$('details', page).forEach((d, i) => { if (open[i]) d.open = true; });
  window.scrollTo(0, y); requestAnimationFrame(() => { page.style.minHeight = ''; window.scrollTo(0, y); });
}
// Bereichsübersicht: jede Unterfunktion als Kachel – öffnet als eigene Seite oder in einem eigenen Fenster
function renderArea(el, s) {
  if (s.flat && s.key === 'projekt' && typeof projektStart === 'function') return projektStart(el, s);
  if (s.flat && typeof bereichStart === 'function') return bereichStart(el, s);
  const st = s.phase ? (done(s.phase) ? pill('erledigt', 'ok') : s.phase === nextPhase() ? pill('als Nächstes', 'acc') : pill('offen')) : '';
  const rb = s.key === 'projekt' ? resetAllBtn() : (s.key === 'fertigung' ? resetBtn('produktion') + resetBtn('bedarf') : s.key === 'lieferung' ? resetBtn('anlieferung') + resetBtn('versand') : resetBtn(ROUTE_PHASE[s.key]));
  el.innerHTML = `<div class="crumbs">Übersicht</div>` + header(s.n ? `Schritt ${s.n}` : 'Bereich', s.long || s.title, `${esc(s.d || '')} ${st}`, rb) +
    `<div class="tiles">${s.items.filter((it) => !it.hidden).map((it, i) => `<a class="tile" href="#/${it.p}"><span class="ti">${s.n ? s.n + '.' + (i + 1) : (s.ico || '•')}</span><b>${esc(it.t)}${it.pro && PRO() ? ` <span class="pill acc">${it.pro}</span>` : ''}</b><span>${esc(it.d || '')}</span>
      <div class="ft"><span class="btn sm primary">Öffnen</span><button class="btn sm" data-win="${it.p}" title="ohne Navigation in eigenem Fenster">⧉ Eigenes Fenster</button></div></a>`).join('')}</div>`;
  $$('[data-win]', el).forEach((b) => b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); openWindow(b.dataset.win); });
}


// ------------------------------------------------------------------ Zurücksetzen (einzelner Schritt oder Gesamtprozess)
const PH_ORDER = ['bedarf', 'produktion', 'versand', 'anlieferung', 'logistik', 'bau', 'abnahme', 'betrieb', 'rueckbau'];
const PH_LABEL = { bedarf: 'Bedarf', produktion: 'Produktion', versand: 'Versand', anlieferung: 'Anlieferung', logistik: 'Baustellenlogistik', bau: 'Bau', abnahme: 'Abnahme', betrieb: 'Betrieb', rueckbau: 'Rückbau' };
const ROUTE_PHASE = { fertigung: 'bedarf', 'fertigung/bedarf': 'bedarf', 'fertigung/produktion': 'produktion', 'fertigung/chargen': 'produktion', 'fertigung/produkte': 'bedarf',
  lieferung: 'versand', 'lieferung/versand': 'versand', 'lieferung/transport': 'anlieferung', 'lieferung/warenannahme': 'anlieferung',
  logistik: 'logistik', 'logistik/paletten': 'logistik', 'logistik/lager': 'logistik', 'logistik/bereitstellung': 'logistik',
  bau: 'bau', 'bau/ablauf': 'bau', 'bau/live': 'bau', 'bau/roboter': 'bau', 'bau/pruefung': 'bau', 'bau/uebergaben': 'bau',
  abnahme: 'abnahme', 'abnahme/checkliste': 'abnahme', 'abnahme/protokoll': 'abnahme', betrieb: 'betrieb', 'betrieb/zustand': 'betrieb', 'betrieb/meldungen': 'betrieb',
  rueckbau: 'rueckbau', 'rueckbau/optionen': 'rueckbau', 'rueckbau/bilanz': 'rueckbau' };
const canReset = () => can('simulation', 'modell');
function resetBtn(phase) {
  if (!canReset() || !phase || !(S.st?.resettable || {})[phase]) return '';
  return `<button class="btn reset" data-reset="${phase}" title="${esc(PH_LABEL[phase])} und alle folgenden Schritte auf den Stand davor zurücksetzen">↺ ${esc(PH_LABEL[phase])} zurücksetzen</button>`;
}
function resetAllBtn() {
  if (!canReset() || !Object.values(S.st?.resettable || {}).some(Boolean)) return '';
  return '<button class="btn reset" data-reset="alles" title="Alle Prozessschritte zurücksetzen – das Modell bleibt geladen">↺ Gesamtprozess zurücksetzen</button>';
}
async function doReset(phase) {
  const later = phase === 'alles' ? PH_ORDER.filter((k) => done(k)) : PH_ORDER.slice(PH_ORDER.indexOf(phase)).filter((k) => done(k));
  const msg = phase === 'alles'
    ? 'Gesamtprozess zurücksetzen?\n\nAlle Schritte ab „Bedarf“ werden rückgängig gemacht. Das Modell bleibt geladen, Benutzer und Firmen bleiben erhalten.'
    : `„${PH_LABEL[phase]}“ zurücksetzen?\n\nDamit werden auch alle folgenden Schritte rückgängig gemacht:\n${later.map((k) => '• ' + PH_LABEL[k]).join('\n')}\n\nDanach kannst du den Schritt neu ausführen und zeigen.`;
  if (!confirm(msg + (PRO() ? '\n\nHochgeladenes LV, Nachträge und Verträge bleiben erhalten; Mängel und Rechnungen aus diesen Schritten werden entfernt.' : ''))) return;
  await guard(async () => {
    const r = await post('/api/reset', { schritt: phase });
    S.lotName = null;
    if (String(r.stand).startsWith('neuaufbau')) toast('Es gab noch keinen gespeicherten Zwischenstand – das Demo-Haus wird neu aufgebaut und die Schritte bis davor wiederholt (dauert ein paar Sekunden).');
    else toast(phase === 'alles' ? 'Gesamtprozess zurückgesetzt – Stand: Modell geladen' : `Zurückgesetzt auf den Stand nach „${PH_LABEL[r.stand] || 'Modell'}“`);
    TWIN?.contentWindow?.location.reload();
    await poll(true); await route();
  });
}
function bindReset(root) { $$('[data-reset]', root).forEach((b) => b.onclick = () => doReset(b.dataset.reset)); }

// ------------------------------------------------------------------ Polling / Kopfzeile
async function poll(force) {
  let st;
  try { st = await api('/api/status'); } catch (e) { return; }
  delete st.s;
  const changed = force || !S.st || st.events !== S.st.events || st.busy !== S.st.busy || JSON.stringify(st.done) !== JSON.stringify(S.st.done);
  S.st = st;
  $('#mode').textContent = st.mode === 'live' ? 'Echtbetrieb' : 'Simulation';
  $('#mode').className = 'tchip ' + (st.mode === 'live' ? 'live' : 'sim') + (can('simulation') ? ' click' : '');
  $('#clock').textContent = st.model ? '🕒 ' + dt(st.clock) : 'kein Modell';
  $('#busy').classList.toggle('hidden', !st.busy);
  $('#busytxt').textContent = st.busy ? `${st.busy}${st.progress?.msg ? ' – ' + st.progress.msg : ''}${st.progress?.p != null ? ` (${Math.round(st.progress.p * 100)} %)` : ''}` : '';
  $('#stop').classList.toggle('hidden', !can('simulation', 'roboter'));
  if (st.error && st.error !== S.lastErr) { S.lastErr = st.error; toast(st.error, true); }
  if (can('admin')) { try { const r = await api('/api/admin/registrations'); if (r.length !== S.regs) { S.regs = r.length; renderNav(); } } catch (e) { /* */ } }
  if (changed) { renderNav(); await refreshPage(); }
}
$('#stop').onclick = () => guard(() => post('/api/stop'));
$('#mode').onclick = () => guard(async () => {
  if (!can('simulation')) return;
  const n = S.st.mode === 'live' ? 'simulation' : 'live';
  if (!confirm(`Betriebsmodus auf „${n === 'live' ? 'Echtbetrieb' : 'Simulation'}“ umstellen?`)) return;
  await post('/api/admin/settings', { mode: n }); poll(true);
});
$('#ubtn').onclick = (e) => { e.stopPropagation(); $('#umenu').classList.toggle('hidden'); };
document.addEventListener('click', () => $('#umenu').classList.add('hidden'));
$('#logout').onclick = async () => { await post('/api/logout'); location.href = '/login?msg=abgemeldet'; };
$('#burger').onclick = (e) => { e.stopPropagation(); document.body.classList.toggle('nav-open'); };
$('#search').onkeydown = (e) => { if (e.key === 'Enter' && e.target.value.trim()) { openObj(e.target.value.trim()); e.target.value = ''; } };

// ------------------------------------------------------------------ Drawer: Begleitkarte eines Objekts (rollengefiltert, mit Aktionen)
function openObj(code) {
  $('#dframe').src = '/scan?embed=1&open=' + encodeURIComponent(code);
  $('#dpop').href = '/scan?open=' + encodeURIComponent(code);
  $('#drawer').classList.add('open');
}
$('#dclose').onclick = () => { $('#drawer').classList.remove('open'); $('#dframe').src = 'about:blank'; };
window.addEventListener('message', (e) => {
  if (e.origin !== location.origin || !e.data) return;
  if (e.data.type === 'bk-changed') poll(true);
  if (e.data.type === 'bk-select') {
    $('#drawer').classList.remove('open');
    if (!['projekt/zwilling', 'bau/live'].includes(S.route)) location.hash = '#/projekt/zwilling';
    const send = () => TWIN?.contentWindow?.postMessage({ type: 'bk-select', guid: e.data.guid }, location.origin);
    setTimeout(send, TWIN && TWIN.dataset.loaded ? 50 : 2500);
  }
});

// ------------------------------------------------------------------ Seiten
const PAGES = {};
const noModel = () => !S.st?.model;
const noModelCard = () => card('Noch kein Modell', empty('Noch kein Modell geladen', 'Zuerst ein IFC-Modell hochladen oder das Demo-Haus erzeugen.',
  can('modell') ? '<a class="btn primary" href="#/projekt/modell">Zum Modell</a>' : ''));
const iframePage = (url, eyebrow, title, text) => ({ render: async (el) => {
  el.className = 'page full';
  el.innerHTML = `<div class="fr">${header(eyebrow, title, text)}<iframe src="${url}" title="${esc(title)}"></iframe></div>`;
} });

// ---------- Cockpit
PAGES['cockpit/uebersicht'] = { live: true, render: async (el) => {
  const st = S.st; const e = st.elements || {}; const tot = Object.values(e).reduce((a, b) => a + b, 0);
  const verbaut = VERBAUT.reduce((a, k) => a + (e[k] || 0), 0);
  const steps = [['fertigung', 'Fertigung', 'produktion'], ['lieferung', 'Lieferung', 'anlieferung'], ['logistik', 'Logistik', 'logistik'],
    ['bau', 'Bau', 'bau'], ['abnahme', 'Abnahme', 'abnahme'], ['betrieb', 'Betrieb', 'betrieb'], ['rueckbau', 'Rückbau', 'rueckbau']];
  const nxt = steps.find((s) => !done(s[2]));
  const acts = resetAllBtn() + (done('abnahme') ? '' : actBtn('auto', '▶ Automatik bis Abnahme', 'simulation', 'primary'));
  if (noModel()) { el.innerHTML = header('Projekt', 'Cockpit', 'Gesamtstand des Projekts auf einen Blick.') + noModelCard(); return; }
  const evs = (await api(`/api/events?since=${Math.max(0, st.events - 14)}&limit=14`)).filter((x) => !x.hidden).reverse();
  el.innerHTML = header('Projekt', 'Cockpit', `${esc(st.model.source === 'demo' ? 'Demo-Haus' : st.model.source)} · ${fmt(st.model.elements)} Bauteile in ${st.model.walls} Wänden · ${st.model.storeys} Geschoss(e)`, acts) +
    `<div class="kpis">${kpi('Baufortschritt', tot ? Math.round(100 * verbaut / tot) + ' %' : '–', `${fmt(verbaut)} von ${fmt(tot)} Bauteilen verlegt`, 'acc')}
      ${kpi('Abgenommen', fmt(e.abgenommen || 0), 'Bauteile', 'ok')}${kpi('Chargen', fmt(st.lots?.n || 0), `${st.lots?.gesperrt || 0} gesperrt`)}
      ${kpi('Paletten', fmt(Object.values(st.units || {}).reduce((a, b) => a + b, 0)), Object.entries(st.units || {}).map(([k, v]) => `${v} ${k}`).join(' · '))}
      ${kpi('Offene Issues', fmt(st.issues?.offen || 0), `${st.issues?.n || 0} insgesamt`, st.issues?.offen ? 'bad' : '')}${kpi('Begleitkarten-Ereignisse', fmt(st.events), 'EPCIS 2.0, Hash-Kette')}</div>` +
    card('Prozess', `<div class="flow">${steps.map((s, i) => `<a href="#/${s[0]}" class="${done(s[2]) ? 'done' : ''} ${nxt === s ? 'next' : ''}"><span class="n">Schritt ${i + 1}</span><b>${s[1]}</b><span class="small mut">${done(s[2]) ? '✓ erledigt' : nxt === s ? 'als Nächstes' : 'offen'}</span></a>`).join('')}</div>`) +
    `<div class="grid g21">${card('Bauteile nach Status', statusBar(e))}${card('Roboter', (await robotsMini()) || '<div class="mut small">keine</div>', '<a class="btn sm" href="#/bau/roboter">Details</a>')}</div>` +
    `<div class="grid g21">${await gewerkeMini()}${await wetterMini()}</div>` +
    card('Letzte Ereignisse auf den Begleitkarten', `<ul class="feed">${evs.map((x) => `<li data-ev="${x.seq}"><span class="dot ${x.phase}"></span><div><div>${esc(x.summary)}</div><div class="tm">#${x.seq} · ${dt(x.event_time)} · ${esc(x.akteur || '')}</div></div></li>`).join('') || '<li class="mut">–</li>'}</ul>`,
      '<a class="btn sm" href="#/projekt/begleitkarten">Alle</a>', true);
  $$('[data-ev]', el).forEach((li) => li.onclick = () => showEvent(+li.dataset.ev));
} };
async function robotsMini() {
  let rs = [];
  try { rs = await api('/api/robots'); } catch (e) { return ''; }
  return rs.map((r) => `<div style="display:flex;align-items:center;gap:8px;padding:6px 0"><b>${esc(r.id)}</b><span class="small mut">${esc(r.name)}</span>
    <span style="margin-left:auto">${pill(r.mode === 'real' ? (r.online ? 'echt · online' : 'echt · offline') : 'simuliert', r.mode === 'real' ? (r.online ? 'ok' : 'bad') : 'acc')} ${pill((S.st.robots[r.id] || {}).status || r.status || 'bereit')}</span></div>`).join('');
}
PAGES['cockpit/aufgaben'] = { live: true, render: async (el) => {
  const ts = await api('/api/tasks');
  el.innerHTML = header('Cockpit', 'Meine Aufgaben', 'Was für deine Rolle als Nächstes ansteht – dieselbe Liste wie in der Scanner-App.',
    '<a class="btn" href="/scan" target="_blank">Scanner-App öffnen</a>') +
    card('Offen', table(['Aufgabe', 'Details', ''], ts.map((t) => `<tr class="${t.open ? 'click' : ''}" ${t.open ? `data-open="${esc(t.open.kind + ':' + t.open.key)}"` : ''}><td><b>${esc(t.title)}</b></td><td class="mut">${esc(t.sub)}</td><td>${t.open ? '<span class="btn sm">Öffnen</span>' : ''}</td></tr>`), 'Keine offenen Aufgaben – alles erledigt.'), '', true);
  $$('tr[data-open]', el).forEach((r) => r.onclick = () => openObj(r.dataset.open));
} };

// ---------- Modell & Zwilling
PAGES['projekt/modell'] = { live: true, render: async (el) => {
  const m = S.st.model;
  let walls = [];
  if (m) { const md = await api('/api/model'); S.products = md.products;
    const g = {}; md.elements.forEach((x) => { const w = g[x.w] ||= { n: 0, steine: 0, stuerze: 0, secs: new Set(), schichten: 0 }; w.n++; x.k === 'sturz' ? w.stuerze++ : w.steine++; w.secs.add(x.s + 1); w.schichten = Math.max(w.schichten, x.c + 1); });
    walls = Object.entries(g); }
  el.innerHTML = header('Modell & Zwilling', 'Modell / IFC', 'Das IFC-Modell ist der Ausgangspunkt: Gerade Mauerwerkswände werden automatisch in Steine zerlegt (Verlegeplan). Beton-, Gips- oder Holzwände werden nur als Kontext angezeigt.') +
    `<div class="grid g2">${card('Modell laden', can('modell') ? `<div class="form"><button class="btn primary" id="demo">Demo-Haus erzeugen</button>
        <label class="btn" style="flex-direction:row">IFC hochladen (IFC4 / IFC2X3)<input type="file" id="ifc" accept=".ifc" hidden></label></div>
        <p class="small mut" style="margin:10px 0 0">Achtung: Ein neues Modell setzt alle Begleitkarten des Projekts zurück. Benutzer und Einstellungen bleiben erhalten. Testmodell: <code>beispiele/</code>.</p>`
      : '<p class="mut">Nur die Bauleitung bzw. der Administrator kann ein Modell laden.</p>')}
      ${card('Aktuelles Modell', m ? `<table class="kv"><tr><th>Quelle</th><td>${esc(m.source)}</td></tr><tr><th>Bauteile</th><td>${fmt(m.elements)}</td></tr><tr><th>Wände (zerlegt)</th><td>${m.walls}</td></tr>
        <tr><th>Geschosse</th><td>${m.storeys}</td></tr><tr><th>Produkte</th><td>${m.products}</td></tr><tr><th>Nicht zerlegt</th><td>${(m.skipped || []).length ? esc(m.skipped.join(', ')) : '–'}</td></tr></table>` : empty('Kein Modell', 'Noch nichts geladen.'))}</div>` +
    (m ? card('Wände im Verlegeplan', table(['Wand', 'Elemente', 'Steine', 'Stürze', 'Schichten', 'Bauabschnitt'], walls.map(([w, x]) => `<tr><td><b>${esc(w)}</b></td><td class="num">${x.n}</td><td class="num">${x.steine}</td><td class="num">${x.stuerze}</td><td class="num">${x.schichten}</td><td>${[...x.secs].join(', ')}</td></tr>`)), '<a class="btn sm" href="#/projekt/zwilling">Im 3D ansehen</a>', true) : '');
  if ($('#demo', el)) {
    $('#demo', el).onclick = () => guard(async () => { if (m && !confirm('Neues Demo-Haus erzeugen? Alle Begleitkarten werden zurückgesetzt.')) return; await post('/api/model/demo'); toast('Demo-Haus wird erzeugt'); resetTwin(); poll(true); });
    $('#ifc', el).onchange = (e) => guard(async () => { const f = e.target.files[0]; if (!f) return; const fd = new FormData(); fd.append('file', f);
      await api('/api/model/upload', { method: 'POST', body: fd }); toast('IFC wird verarbeitet'); resetTwin(); poll(true); });
  }
} };
function resetTwin() { if (TWIN) { TWIN.remove(); TWIN = null; } }
PAGES['projekt/zwilling'] = { render: async (el) => {
  el.className = 'page full'; el.innerHTML = '';
  if (noModel()) { el.className = 'page'; el.innerHTML = header('Modell & Zwilling', '3D-Zwilling', '') + noModelCard(); return; }
  showTwin(0); TWIN.onload = () => { TWIN.dataset.loaded = 1; };
} };
PAGES['projekt/begleitkarten'] = { render: async (el) => {
  const total = S.st.events; const page = +(new URLSearchParams(location.hash.split('?')[1]).get('s') || Math.max(0, total - 200));
  const evs = (await api(`/api/events?since=${page}&limit=200`)).reverse();
  const vis = evs.filter((x) => !x.hidden); const hid = evs.length - vis.length;
  el.innerHTML = header('Modell & Zwilling', 'Begleitkarten-Protokoll', 'Alle EPCIS-Ereignisse des Projekts – unveränderlich und per SHA-256 verkettet. Jede Zeile ist ein Eintrag auf einer oder mehreren Begleitkarten.',
    '<button class="btn" id="chain">Hash-Kette prüfen</button>') +
    `<div class="form" style="margin-bottom:12px"><label>Phase<select id="fph"><option value="">alle</option><option>planung</option><option>fertigung</option><option>bau</option><option>betrieb</option></select></label>
      <label style="flex:1">Suche<input id="fq" placeholder="z. B. Charge, Palette, Wand, Roboter …"></label></div>` +
    card(`Ereignisse ${page + 1}–${page + evs.length} von ${total}${hid ? ` · ${hid} ausgeblendet (keine Berechtigung)` : ''}`, `<div class="scroll" style="max-height:640px"><table class="t"><thead><tr><th>#</th><th>Zeit</th><th>Phase</th><th>Schritt</th><th>Ereignis</th><th>Person / System</th></tr></thead><tbody id="evb"></tbody></table></div>`,
      `${page > 0 ? `<a class="btn sm" href="#/projekt/begleitkarten?s=${Math.max(0, page - 200)}">← ältere</a>` : ''}${page + 200 < total ? `<a class="btn sm" href="#/projekt/begleitkarten?s=${page + 200}">neuere →</a>` : ''}`, true);
  const draw = () => { const ph = $('#fph', el).value, q = $('#fq', el).value.toLowerCase();
    $('#evb', el).innerHTML = vis.filter((x) => (!ph || x.phase === ph) && (!q || (x.summary + ' ' + (x.akteur || '')).toLowerCase().includes(q))).map((x) =>
      `<tr class="click" data-ev="${x.seq}"><td class="mono">${x.seq}</td><td class="mono">${dt(x.event_time)}</td><td>${pill(x.phase, 'acc')}</td><td class="mono">${esc(x.biz_step)}</td><td>${esc(x.summary)}</td><td class="mut">${esc(x.akteur || '')}</td></tr>`).join('');
    $$('[data-ev]', el).forEach((r) => r.onclick = () => showEvent(+r.dataset.ev)); };
  $('#fph', el).onchange = draw; $('#fq', el).oninput = draw; draw();
  $('#chain', el).onclick = () => guard(async () => { const r = await api('/api/verify-chain'); r.ok ? toast(`Hash-Kette intakt: ${r.checked} Ereignisse geprüft`) : toast(`Kette gebrochen bei Ereignis #${r.broken_at}`, true); });
} };
async function showEvent(seq) {
  await guard(async () => {
    const r = await api('/api/event/' + seq);
    const w = document.createElement('div'); w.className = 'drawer open'; w.style.zIndex = 80;
    w.innerHTML = `<div class="dh"><b>Ereignis #${seq} · ${esc(r.biz_step)}</b><button class="btn sm">✕ Schließen</button></div>
      <div style="overflow:auto;padding:14px">${card('Inhalt', `<table class="kv"><tr><th>Zeit</th><td>${dt(r.event_time)}</td></tr><tr><th>Phase</th><td>${esc(r.phase)}</td></tr><tr><th>Typ</th><td>${esc(r.etype)}</td></tr>
        <tr><th>Zusammenfassung</th><td>${esc(r.summary)}</td></tr><tr><th>Hash</th><td class="mono" style="word-break:break-all">${esc(r.hash || '')}</td></tr></table>`)}
        ${card('Betroffene Objekte', (r.subjects || []).map((s) => `<button class="btn sm" data-open="${esc(s)}" style="margin:2px">${esc(s.length > 40 ? s.slice(0, 40) + '…' : s)}</button>`).join('') || '–')}
        ${card('EPCIS 2.0 (JSON-LD)', `<pre style="font-size:11px;white-space:pre-wrap;word-break:break-all;margin:0">${esc(JSON.stringify(r.body, null, 2))}</pre>`)}</div>`;
    document.body.appendChild(w);
    w.querySelector('.dh button').onclick = () => w.remove();
    $$('[data-open]', w).forEach((b) => b.onclick = () => { w.remove(); openObj(b.dataset.open); });
  });
}
PAGES['projekt/exporte'] = { render: async (el) => {
  const ex = (href, t, d, f) => `<div class="opt"><h3>${t}</h3><p class="small mut" style="margin:0;flex:1">${d}</p><div><a class="btn primary" href="${href}" ${f ? 'download' : 'target="_blank"'}>${f || 'Öffnen'}</a></div></div>`;
  el.innerHTML = header('Modell & Zwilling', 'Exporte & Etiketten', 'Der Digitale Zwilling verlässt die Plattform in offenen Formaten – für den Betrieb, für Zertifizierung oder als Nachweis.') +
    (noModel() ? noModelCard() : `<div class="grid g2">
      ${ex('/api/export/ifc', 'IFC-Modell (As-built)', 'Alle Steine als IfcBuildingElementPart mit Pset BK_Begleitkarte (Charge, Palette, Verbau, Prüfung, Status). Für BIM-Viewer, CAFM und Rückbauplanung.', 'IFC herunterladen')}
      ${ex('/api/export/epcis', 'EPCIS-Dokument', 'Alle Ereignisse als GS1 EPCIS 2.0 JSON-LD (gefiltert nach deiner Rolle). Austauschformat zwischen Fertigung, Bau und Betrieb.', 'EPCIS herunterladen')}
      ${ex('/api/export/materialpass', 'Materialpass', 'Material, Massen, Herkunft und Wiederverwendbarkeit je Bauteil (JSON) – Grundlage für Gebäuderessourcenpass und Rückbau.', 'Materialpass herunterladen')}
      ${ex('/etiketten', 'QR-Etiketten', 'Druckbare Etiketten für Paletten, Wände, Bauabschnitte und das Gebäude – zum Testen der Scanner-App.')}</div>`);
} };

// ---------- 1 Fertigung
PAGES['fertigung/bedarf'] = { live: true, render: async (el) => {
  const bom = noModel() ? [] : await api('/api/bom');
  el.innerHTML = header('1 · Fertigung', 'Bedarf & Stückliste', 'Die Stückliste kommt direkt aus dem Digitalen Zwilling. Für jedes Produkt wird ein Produktpass (Begleitkarte auf Produktebene) angelegt.',
    actBtn('bedarf', done('bedarf') ? 'Bedarf neu ermitteln' : 'Bedarf ermitteln', 'fertigung', 'primary')) +
    (noModel() ? noModelCard() : `<div class="kpis">${kpi('Produkte', bom.length)}${kpi('Einbauteile', fmt(bom.reduce((a, b) => a + b.einbauteile, 0)))}${kpi('davon Zuschnitte', fmt(bom.reduce((a, b) => a + b.zuschnitte, 0)))}${kpi('Bestellmenge inkl. Reserve', fmt(bom.reduce((a, b) => a + b.bestellmenge, 0)), 'Stück', 'acc')}</div>` +
    card('Mauerwerk (Ziegel, Roboter) – Stückliste', table(['GTIN', 'Produkt', 'Art', 'Einbauteile', 'Zuschnitte', 'Bestellmenge'], bom.map((b) => `<tr class="click" data-open="gtin:${b.gtin}"><td class="mono">${b.gtin}</td><td><b>${esc(b.name)}</b></td><td>${esc(b.kind)}</td><td class="num">${fmt(b.einbauteile)}</td><td class="num">${fmt(b.zuschnitte)}</td><td class="num"><b>${fmt(b.bestellmenge)}</b></td></tr>`),
      'Noch kein Bedarf ermittelt.'), '', true) + (noModel() ? '' : await bedarfGewerke()));
} };
async function bedarfGewerke() {
  let r; try { r = await api('/api/bedarf/gewerke'); } catch (e) { return ''; }
  const fq = (x, e) => e === 'Stk' ? fmt(Math.round(x)) : (+x).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `<div class="note">Neben den Ziegeln gibt es den Bedarf aller anderen Gewerke – direkt aus den IFC-Bauteilen (Stückzahl und Menge in m², m³, m). Jedes Werk fertigt danach seine Chargen (Seite des Gewerks → „Fertigen“).${r.nicht_zerlegt ? ` <b>${r.nicht_zerlegt} Wände</b> sind kein Mauerwerk und laufen als Bauteile der Gewerke Trockenbau bzw. Beton.` : ''}${r.schalen && r.schalen > r.waende ? ` ${r.schalen - r.waende} mehrschalige Wände wurden je Mauerwerksschale zerlegt.` : ''}</div>` +
    (r.werkstoffe && r.werkstoffe.length ? card('Bedarf je Werkstoff / Produktion (alle Gewerke)', table(['Werkstoff', 'Produktion (Werk)', 'Menge', 'Einheit', 'für Gewerke'],
      r.werkstoffe.map((w) => `<tr><td><b>${esc(w.ico)} ${esc(w.name)}</b></td><td>${esc(w.werk)}</td><td class="num"><b>${fq(w.menge, w.einheit === 'kg' || w.einheit === 'm' ? 'Stk' : w.einheit)}</b></td><td>${esc(w.einheit)}</td>
        <td class="small">${esc(Object.entries(w.gewerke).map(([k, v]) => `${k}: ${fq(v, w.einheit === 'kg' || w.einheit === 'm' ? 'Stk' : w.einheit)}`).join(' · '))}</td></tr>`)),
      '<a class="btn sm" href="#/gewerke/produktionen">Produktionen</a>', true) : '') +
    (r.gewerke.length ? r.gewerke.map((g) => card(`${esc(g.ico)} ${esc(g.name)} – ${fmt(g.bauteile)} Bauteile`, table(['GTIN', 'Produkt', 'Stück', 'Menge', 'Einheit'],
      g.positionen.map((p) => `<tr class="click" data-open="gtin:${p.gtin}"><td class="mono">${p.gtin}</td><td><b>${esc(p.name)}</b></td><td class="num">${fmt(p.stueck)}</td><td class="num"><b>${fq(p.menge, p.einheit)}</b></td><td>${esc(p.einheit)}</td></tr>`)),
      `<span class="small mut">Werk: ${esc(g.werk)} · Montage: ${esc(g.montage_firma)}</span> <a class="btn sm" href="#/gewerke/${g.key}">Gewerk öffnen</a>`, true)).join('')
      : card('Bedarf der Gewerke', empty('Keine Bauteile anderer Gewerke im Modell', 'Fenster, Türen, Decken, Dächer, Innenwände, Leitungen … werden aus dem IFC erkannt.')));
}
PAGES['fertigung/produktion'] = { live: true, render: async (el) => {
  if (PRO()) return iframePage('/pro/produktion?embed=1', '1 · Fertigung', 'Produktion live', 'Die Chargen laufen in Echtzeit durch die Linie im Ziegelwerk. Jeder Stationswechsel wird an die Begleitkarte der Charge gehängt.').render(el);
  const lots = noModel() ? [] : await api('/api/lots');
  el.innerHTML = header('1 · Fertigung', 'Produktion', 'Brennen, Werks-QS, Palettieren und QR-Etikett. Jede Charge bekommt Prüfwerte; fällt eine Charge durch, wird sie gesperrt und nachproduziert.',
    actBtn('produktion', 'Produktion starten', 'fertigung', 'primary')) +
    (noModel() ? noModelCard() : !done('bedarf') ? `<div class="note warn">Zuerst den Bedarf ermitteln.</div>` : '') +
    `<div class="kpis">${kpi('Chargen', lots.length)}${kpi('freigegeben', lots.filter((l) => l.qs_status === 'freigegeben').length, '', 'ok')}${kpi('gesperrt', lots.filter((l) => l.qs_status === 'gesperrt').length, '', 'bad')}${kpi('Steine produziert', fmt(lots.reduce((a, l) => a + l.qty, 0)))}</div>` +
    card('Produzierte Chargen', table(['Charge', 'Produkt', 'Menge', 'Ofen', 'produziert', 'QS'], lots.map((l) => `<tr class="click" data-open="lot:${esc(l.lot_key)}"><td class="mono">${esc(l.lot)}</td><td>${esc(l.name)}</td><td class="num">${fmt(l.qty)}</td><td>${esc(l.kiln)}</td><td class="mono">${dt(l.produced_at)}</td><td>${pill(l.qs_status)}</td></tr>`), 'Noch keine Produktion.'), '<a class="btn sm" href="#/fertigung/chargen">QS-Details</a>', true);
} };
PAGES['fertigung/chargen'] = { live: true, render: async (el) => {
  const lots = noModel() ? [] : await api('/api/lots');
  const keys = [...new Set(lots.flatMap((l) => Object.keys(JSON.parse(l.measured || '{}'))))];
  el.innerHTML = header('1 · Fertigung', 'Chargen & Werks-QS', 'Prüfwerte je Charge aus dem Werkslabor. Ein Klick öffnet die Begleitkarte der Charge – mit Rückverfolgung bis zu jedem verbauten Stein und Rückruf-Funktion für das Werk.') +
    card('Chargen', table(['Charge', 'Produkt', 'Menge', ...keys.map((k) => k.replace(/_/g, ' ')), 'QS'], lots.map((l) => { const m = JSON.parse(l.measured || '{}');
      return `<tr class="click" data-open="lot:${esc(l.lot_key)}"><td class="mono">${esc(l.lot)}</td><td>${esc(l.name.split('(')[0])}</td><td class="num">${fmt(l.qty)}</td>${keys.map((k) => `<td class="num">${m[k] ?? '–'}</td>`).join('')}<td>${pill(l.qs_status)}</td></tr>`; }), 'Noch keine Chargen.'), '', true);
} };
PAGES['fertigung/produkte'] = { render: async (el) => {
  const bom = noModel() ? [] : await api('/api/bom'); const lots = noModel() ? [] : await api('/api/lots');
  el.innerHTML = header('1 · Fertigung', 'Produktpässe', 'Je Produkt (GTIN) gibt es einen Produktpass mit Leistungserklärung nach EN 771-1, Umweltdaten (EPD) und allen Chargen. Er ist auch ohne Anmeldung über den QR-Code öffentlich abrufbar.') +
    `<div class="grid g3">${bom.map((b) => { const ls = lots.filter((l) => l.gtin === b.gtin);
      return `<div class="opt"><span class="small mut mono">${b.gtin}</span><h3>${esc(b.name)}</h3><div class="row"><span>Art</span><b>${esc(b.kind)}</b></div><div class="row"><span>Bedarf</span><b>${fmt(b.bestellmenge)} Stk.</b></div>
        <div class="row"><span>Chargen</span><b>${ls.length} (${ls.filter((l) => l.qs_status === 'gesperrt').length} gesperrt)</b></div><div style="display:flex;gap:6px;margin-top:4px"><button class="btn sm primary" data-open="gtin:${b.gtin}">Produktpass</button><a class="btn sm" href="/01/${b.gtin}" target="_blank">öffentliche Ansicht</a></div></div>`; }).join('') || empty('Keine Produkte', 'Erst Bedarf ermitteln.')}</div>`;
} };

// ---------- 2 Lieferung
PAGES['lieferung/versand'] = { live: true, render: async (el) => {
  const ds = noModel() ? [] : await api('/api/deliveries');
  el.innerHTML = header('2 · Lieferung', 'Versand & Lieferscheine', 'Paletten werden zu Lieferungen zusammengefasst; jede Lieferung bekommt einen digitalen Lieferschein (angelehnt an DESADV / DIN SPEC 91454) mit Verweis auf alle Paletten-SSCC.',
    actBtn('versand', 'Versand auslösen', 'fertigung', 'primary')) +
    `<div class="kpis">${kpi('Lieferungen', ds.length)}${kpi('Paletten', fmt(ds.reduce((a, d) => a + d.paletten, 0)))}${kpi('Speditionen', new Set(ds.map((d) => d.spedition)).size)}</div>` +
    card('Lieferscheine', table(['Lieferschein', 'Spedition', 'Paletten', 'Status'], ds.map((d) => `<tr><td class="mono"><b>${esc(d.lieferschein)}</b></td><td>${esc(d.spedition || '–')}</td><td class="num">${d.paletten}</td><td>${Object.entries(d.status).map(([k, v]) => `${pill(k)} ${v}`).join(' ')}</td></tr>`), 'Noch kein Versand.'), '', true);
} };
PAGES['lieferung/transport'] = { live: true, render: async (el) => {
  const ds = noModel() ? [] : await api('/api/deliveries'); const ps = noModel() || !can('dashboard', 'lager', 'warenannahme') ? [] : await api('/api/pallets');
  el.innerHTML = header('2 · Lieferung', 'Transport', 'Abholung im Werk und Zustellung auf der Baustelle bestätigt der Fahrer per QR-Scan in der Scanner-App. Speditionen sehen nur ihre eigenen Lieferungen.',
    actBtn('anlieferung', 'Transport & Anlieferung simulieren', 'simulation', 'primary') + '<a class="btn" href="/scan" target="_blank">Scanner-App</a>') +
    `<div class="grid g2">${ds.map((d) => { const mine = ps.filter((p) => p.delivery === d.lieferschein);
      return card(`${esc(d.lieferschein)} <span class="small mut">· ${esc(d.spedition || '')}</span>`, `<div style="margin-bottom:8px">${Object.entries(d.status).map(([k, v]) => `${pill(k)} ${v}`).join(' ')}</div>` +
        (mine.length ? `<div class="scroll" style="max-height:220px">${table(['SSCC', 'Charge', 'Status'], mine.map((p) => `<tr class="click" data-open="sscc:${p.sscc}"><td class="mono">…${p.sscc.slice(-8)}</td><td class="mono">${esc(p.lot_key.split('/')[1])}</td><td>${pill(p.status)}</td></tr>`))}</div>` : ''));
    }).join('') || card('Lieferungen', empty('Keine Lieferungen', 'Noch nichts versandt.'))}</div>`;
} };
PAGES['lieferung/warenannahme'] = { live: true, render: async (el) => {
  const ps = noModel() ? [] : await api('/api/pallets'); const is = await api('/api/issues');
  const rek = is.filter((i) => /reklam/i.test(i.kind + i.title));
  const ank = ps.filter((p) => ['angeliefert', 'unterwegs', 'verladen'].includes(p.status));
  el.innerHTML = header('2 · Lieferung', 'Warenannahme', 'Der Polier scannt jede Palette bei der Ankunft: Abgleich mit dem Lieferschein, Sichtprüfung, bei Schäden Reklamation mit Foto – das Werk produziert automatisch nach.', '<a class="btn primary" href="/scan" target="_blank">Palette scannen</a>') +
    `<div class="kpis">${kpi('erwartet / angeliefert', ank.length)}${kpi('angenommen', ps.filter((p) => !['angeliefert', 'unterwegs', 'verladen', 'reklamiert', 'im_werk'].includes(p.status)).length, '', 'ok')}${kpi('reklamiert', ps.filter((p) => p.status === 'reklamiert').length, '', 'bad')}</div>` +
    `<div class="grid g2">${card('Zur Annahme', table(['SSCC', 'Lieferschein', 'Status'], ank.map((p) => `<tr class="click" data-open="sscc:${p.sscc}"><td class="mono">…${p.sscc.slice(-8)}</td><td class="mono">${esc(p.delivery || '')}</td><td>${pill(p.status)}</td></tr>`), 'Nichts zur Annahme offen.'), '', true)}
      ${card('Reklamationen', table(['Seit', 'Meldung', 'Status'], rek.map((i) => `<tr><td class="mono">${dt(i.created)}</td><td>${esc(i.title)}</td><td>${pill(i.status)}</td></tr>`), 'Keine Reklamationen.'), '', true)}</div>`;
} };

// ---------- 3 Logistik
const palTable = (ps) => table(['SSCC', 'Produkt', 'Charge', 'Rest / Menge', 'Status', 'Ort'], ps.map((p) => `<tr class="click" data-open="sscc:${p.sscc}"><td class="mono">…${p.sscc.slice(-10)}</td><td>${esc(((S.lotName || {})[p.lot_key] || '').split('(')[0])}</td><td class="mono">${esc(p.lot_key.split('/')[1])}</td><td class="num">${p.qty_left} / ${p.qty}</td><td>${pill(p.status)}</td><td>${esc(p.location || '')}</td></tr>`), 'Keine Paletten.');
async function lotNames() { if (!S.lotName) { try { S.lotName = Object.fromEntries((await api('/api/lots')).map((l) => [l.lot_key, l.name])); } catch (e) { S.lotName = {}; } } }
PAGES['logistik/paletten'] = { live: true, render: async (el) => {
  const ps = noModel() ? [] : await api('/api/pallets'); S.lotName = null; await lotNames();
  const stats = [...new Set(ps.map((p) => p.status))];
  el.innerHTML = header('3 · Baustellenlogistik', 'Paletten', 'Jede Palette (SSCC) mit Charge, Restmenge, Status und Ort. Ein Klick öffnet die Begleitkarte der Palette mit allen Aktionen deiner Rolle.') +
    `<div class="form" style="margin-bottom:12px"><label>Status<select id="fs"><option value="">alle (${ps.length})</option>${stats.map((s) => `<option>${s}</option>`).join('')}</select></label></div><div id="tb"></div>`;
  const draw = () => { $('#tb', el).innerHTML = card('Paletten', `<div class="scroll" style="max-height:640px">${palTable(ps.filter((p) => !$('#fs', el).value || p.status === $('#fs', el).value))}</div>`, '', true); bindRun(el); };
  $('#fs', el).onchange = draw; draw();
} };
PAGES['logistik/lager'] = { live: true, render: async (el) => {
  const ps = noModel() ? [] : await api('/api/pallets'); await lotNames();
  const z = {}; ps.filter((p) => p.status === 'gelagert').forEach((p) => { const x = z[p.zone || '?'] ||= { n: 0, stk: 0, prod: new Set(), ps: [] }; x.n++; x.stk += p.qty_left; x.prod.add((S.lotName[p.lot_key] || '').split('(')[0]); x.ps.push(p); });
  el.innerHTML = header('3 · Baustellenlogistik', 'Lagerzonen', 'Angenommene Paletten werden Lagerzonen zugewiesen – sortiert nach Bauabschnitt und Produkt, damit der Roboter kurze Wege hat.',
    actBtn('logistik', 'Einlagern & Bereitstellen (Simulation)', 'simulation', 'primary')) +
    `<div class="grid g3">${Object.entries(z).sort().map(([k, x]) => `<div class="opt"><span class="small mut">Lagerzone</span><h3>${esc(k)}</h3><div class="row"><span>Paletten</span><b>${x.n}</b></div><div class="row"><span>Steine</span><b>${fmt(x.stk)}</b></div><div class="small mut">${esc([...x.prod].join(', '))}</div></div>`).join('') || card('Lager', empty('Lager leer', 'Noch keine eingelagerten Paletten.'))}</div>`;
} };
PAGES['logistik/bereitstellung'] = { live: true, render: async (el) => {
  const ps = noModel() ? [] : await api('/api/pallets'); await lotNames();
  const b = ps.filter((p) => p.status === 'bereitgestellt'); const g = {}; b.forEach((p) => (g[p.location] ||= []).push(p));
  el.innerHTML = header('3 · Baustellenlogistik', 'Bereitstellung am Roboter', 'Paletten im Greifbereich der Roboter. Der Roboter scannt vor dem Greifen die Palette – falsches Material oder gesperrte Chargen werden abgewiesen.') +
    (Object.keys(g).length ? Object.entries(g).map(([loc, list]) => card(esc(loc), palTable(list), `${list.length} Paletten · ${fmt(list.reduce((a, p) => a + p.qty_left, 0))} Stk.`, true)).join('') : card('Bereitstellung', empty('Nichts bereitgestellt', 'Paletten werden mit dem Einlagern bereitgestellt.')));
} };

// ---------- 4 Bau
PAGES['bau/ablauf'] = { live: true, render: async (el) => {
  const secs = S.st.sections || []; let robots = [];
  try { robots = (await api('/api/robots')).map((r) => r.id); } catch (e) { robots = Object.keys(S.st.robots || {}); }
  const rows = secs.map((x, i) => {
    const prev = secs[i - 1]; const ready = !prev || prev.state === 'freigegeben'; const b = [];
    if (['offen', 'zugewiesen'].includes(x.state) && ready && can('bau_steuern')) robots.forEach((r) => b.push(`<button class="btn sm" data-sec="${x.nr}" data-w="zuweisen" data-r="${r}">→ ${r}</button>`));
    if (['fertig_gemeldet', 'nacharbeit'].includes(x.state) && can('pruefen')) b.push(`<button class="btn sm primary" data-sec="${x.nr}" data-w="pruefen_scan">Scan prüfen</button>`);
    if (x.state === 'nacharbeit' && can('bau_steuern')) b.push(`<button class="btn sm" data-sec="${x.nr}" data-w="nacharbeit_alle">Nacharbeit ok</button>`);
    if (x.state === 'geprueft' && can('bau_steuern')) b.push(`<button class="btn sm primary" data-sec="${x.nr}" data-w="freigeben">Freigeben</button>`);
    const pct = x.n ? Math.round(100 * x.fertig / x.n) : 0;
    return `<tr><td><b>Abschnitt ${x.nr}</b><div class="small mut">${esc(x.geschoss || '')}</div></td><td class="num">${x.n}</td><td style="min-width:140px"><div class="bar"><i style="width:${pct}%;background:var(--s2)"></i></div><span class="small mut">${x.fertig} / ${x.n} (${pct} %)</span></td>
      <td class="num">${x.abweichend ? `<span class="pill bad">${x.abweichend}</span>` : 0}</td><td>${pill(x.state)}</td><td>${esc(x.robot || '–')}</td><td><div style="display:flex;gap:4px;flex-wrap:wrap">${b.join('') || (!ready && x.state === 'offen' ? '<span class="small mut">wartet auf Vorgänger</span>' : '')}</div></td>
      <td><button class="btn sm" data-open="section:${x.nr}">Karte</button></td></tr>`;
  });
  el.innerHTML = header('4 · Bau', 'Bauablauf & Abschnitte', 'Steuerung je Bauabschnitt: an einen Roboter vergeben → Roboter verlegt → Prüfer scannt → Bauleitung gibt frei → Übergabepaket an den nächsten Roboter.',
    actBtn('bau', 'Alle Abschnitte simulieren', 'simulation', 'primary')) +
    (noModel() ? noModelCard() : card('Bauabschnitte', table(['Abschnitt', 'Elemente', 'Fortschritt', 'Abweichungen', 'Status', 'Roboter', 'Aktionen', ''], rows), '', true) +
      `<div class="note">Statusfolge: offen → zugewiesen → in Arbeit → fertig gemeldet → (Nacharbeit) → geprüft → freigegeben. ${S.st.mode === 'live' ? 'Im Echtbetrieb melden echte Roboter über die Roboter-API.' : 'In der Simulation baut der vergebene Roboter automatisch.'}</div>`);
  $$('[data-sec]', el).forEach((b) => b.onclick = () => guard(async () => {
    const r = await post(`/api/section/${b.dataset.sec}/${b.dataset.w}`, b.dataset.r ? { roboter: b.dataset.r } : {}); toast(r.message || 'ok'); poll(true); }));
} };
PAGES['bau/live'] = { render: async (el) => {
  if (noModel()) { el.innerHTML = header('4 · Bau', 'Live-Ansicht', '') + noModelCard(); return; }
  el.className = 'page full'; el.innerHTML = '<div id="rbar" style="height:48px;display:flex;align-items:center;gap:14px;padding:0 16px;border-bottom:1px solid var(--bd);background:var(--panel);font-size:13px"></div>';
  showTwin(48); TWIN.onload = () => { TWIN.dataset.loaded = 1; };
  const e = S.st.elements || {}; const tot = Object.values(e).reduce((a, b) => a + b, 0); const v = VERBAUT.reduce((a, k) => a + (e[k] || 0), 0);
  $('#rbar').innerHTML = `<b>Live</b><span>${fmt(v)} / ${fmt(tot)} verlegt</span>${Object.entries(S.st.robots || {}).map(([k, r]) => `<span>${esc(k)}: ${pill(r.status || 'bereit')}</span>`).join('')}<span class="mut" style="margin-left:auto">Klick auf einen Stein zeigt seine Begleitkarte</span>`;
}, live: false };
PAGES['bau/roboter'] = { live: true, render: async (el) => {
  const rs = await api('/api/robots');
  el.innerHTML = header('4 · Bau', 'Roboter', 'Jeder Roboter läuft simuliert oder echt – beides gleichzeitig ist möglich. Echte Roboter melden sich mit ihrem Token über REST oder MQTT.', can('admin') ? '<a class="btn" href="#/verwaltung/roboter">Tokens & Modus verwalten</a>' : '') +
    `<div class="grid g2">${rs.map((r) => { const live = S.st.robots[r.id] || {};
      return card(`${esc(r.id)} · ${esc(r.name)}`, `<table class="kv"><tr><th>Betreiber</th><td>${esc(r.org || '–')}</td></tr><tr><th>Modus</th><td>${pill(r.mode === 'real' ? 'echt' : 'simuliert', r.mode === 'real' ? 'ok' : 'acc')}</td></tr>
        <tr><th>Verbindung</th><td>${r.mode === 'real' ? pill(r.online ? 'online' : 'offline') : '<span class="mut">– (Simulation)</span>'}</td></tr><tr><th>Status</th><td>${pill(live.status || r.status || 'bereit')}</td></tr>
        <tr><th>Aktueller Abschnitt</th><td>${esc((S.st.sections || []).filter((s) => s.robot === r.id && !['freigegeben', 'geprueft'].includes(s.state)).map((s) => 'Abschnitt ' + s.nr).join(', ') || '–')}</td></tr>
        <tr><th>Zuletzt gesehen</th><td>${r.last_seen ? new Date(r.last_seen * 1000).toLocaleString('de-DE') : '–'}</td></tr></table>`); }).join('')}</div>` +
    card('Anbindung echter Roboter', `<ol class="small" style="margin:0;padding-left:18px;line-height:1.7"><li>Unter Verwaltung → Roboter den Roboter auf <b>echt</b> stellen und das Token kopieren.</li><li>Im Bauablauf einen Abschnitt an diesen Roboter vergeben.</li>
      <li>Auf dem Roboter-Rechner: <code>python tools/roboter_client.py --url ${esc(location.origin)} --id R1 --token &lt;TOKEN&gt;</code></li><li>Der Roboter holt seinen Auftrag (<code>GET /api/robot/R1/auftrag</code>) und meldet jeden Stein (<code>POST …/verlegt</code>).</li></ol>`);
} };
PAGES['bau/pruefung'] = { live: true, render: async (el) => {
  const is = await api('/api/issues'); const bau = is.filter((i) => !['fm', 'rueckruf'].includes(i.kind));
  el.innerHTML = header('4 · Bau', 'Prüfung & Abweichungen', 'Abweichungen aus Sensorprüfung und Scan (BCF-Issues). Jedes Issue verweist auf die betroffenen Steine; Nacharbeit wird wieder als Ereignis auf der Begleitkarte festgehalten.') +
    `<div class="kpis">${kpi('Issues gesamt', bau.length)}${kpi('offen', bau.filter((i) => i.status === 'offen').length, '', 'bad')}${kpi('erledigt', bau.filter((i) => i.status !== 'offen').length, '', 'ok')}</div>` +
    card('Issues', table(['Seit', 'Art', 'Titel', 'Elemente', 'Status', ''], bau.map((i) => { const els = JSON.parse(i.elements || '[]');
      return `<tr><td class="mono">${dt(i.created)}</td><td>${esc(i.kind)}</td><td>${esc(i.title)}</td><td class="num">${els.length}</td><td>${pill(i.status)}</td><td>${els[0] ? `<button class="btn sm" data-open="el:${esc(els[0])}">Bauteil</button>` : ''}</td></tr>`; }), 'Keine Abweichungen.'), '', true);
} };
PAGES['bau/uebergaben'] = { live: true, render: async (el) => {
  const hs = await api('/api/handovers');
  el.innerHTML = header('4 · Bau', 'Übergaben zwischen Robotern', 'Wenn ein Abschnitt freigegeben ist, entsteht ein Übergabepaket: Ist-Höhe der letzten Lage je Wand, Startpose, Referenzmarker, offene Issues und Restmaterial – damit der nächste Roboter exakt weiterbauen kann.') +
    (hs.map((h) => card(`${esc(h.paketId)} · Abschnitt ${h.abschnittFertig} → ${h.naechsterAbschnitt}`, `<div class="grid g2"><table class="kv"><tr><th>von</th><td>${esc(h.von)}</td></tr><tr><th>an</th><td>${esc(h.an)}</td></tr><tr><th>erstellt</th><td>${dt(h.erstellt)}</td></tr>
        <tr><th>Startpose</th><td class="mono">x ${h.startPose?.x} · y ${h.startPose?.y} · z ${h.startPose?.z}</td></tr><tr><th>Referenzmarker</th><td>${esc((h.referenzmarker || []).join(', '))}</td></tr><tr><th>offene Issues</th><td>${(h.offeneIssues || []).length}</td></tr></table>
        <div>${table(['Wand', 'Soll mm', 'Ist mm'], Object.entries(h.letzteLage?.waende || {}).map(([w, v]) => `<tr><td>${esc(w)}</td><td class="num">${v.sollHoehe_mm}</td><td class="num">${v.istHoehe_mm}</td></tr>`))}</div></div>`)).join('') || card('Übergaben', empty('Noch keine Übergabe', 'Entsteht, sobald ein Abschnitt freigegeben ist.')));
} };
PAGES['bau/maengel'] = iframePage('/pro/maengel?embed=1', '4 · Bau', 'Mängel & Objektüberwachung', 'Mängel am Stein, an der Wand, am Abschnitt oder am Gebäude melden – mit Foto, Frist und zuständiger Firma. Jeder Statuswechsel steht auf der Begleitkarte.');

// ---------- 5 Abnahme
function checklist() {
  const s = S.st; const secs = s.sections || []; const el = s.elements || {}; const tot = Object.values(el).reduce((a, b) => a + b, 0); const ok = (el.extern_verifiziert || 0) + (el.abgenommen || 0);
  return [[secs.length && secs.every((x) => x.state === 'freigegeben'), 'Alle Bauabschnitte freigegeben', `${secs.filter((x) => x.state === 'freigegeben').length} / ${secs.length}`],
    [tot && ok === tot, 'Alle Bauteile per Scan geprüft', `${fmt(ok)} / ${fmt(tot)}`], [!(s.issues && s.issues.offen), 'Keine offenen Issues', `${(s.issues && s.issues.offen) || 0} offen`],
    [S.gw ? S.gw.offen === 0 : true, 'Alle Gewerke montiert und teilabgenommen', S.gw ? `${S.gw.n - S.gw.offen} / ${S.gw.n}` : '–'],
    [done('abnahme'), 'Förmliche Abnahme erklärt', done('abnahme') ? 'erledigt' : 'ausstehend']];
}
PAGES['abnahme/checkliste'] = { live: true, render: async (el) => {
  await gwSummary();
  const c = checklist(); const ready = c.slice(0, 4).every((x) => x[0]);
  el.innerHTML = header('5 · Abnahme', 'Checkliste', 'Die Abnahme ist der Übergang von der Bauphase in den Betrieb: Der geprüfte Digitale Zwilling wird als IFC an den Eigentümer übergeben, ab jetzt läuft die Gewährleistung.',
    !done('abnahme') ? actBtn('abnahme', 'Abnahme erklären', 'abnahme', ready ? 'primary' : '') : '') +
    card('Voraussetzungen', `<ul class="check">${c.map(([ok, t, d]) => `<li><span class="ic ${ok ? 'ok' : ''}">${ok ? '✓' : '·'}</span><span>${t}</span><span class="mut small" style="margin-left:auto">${d}</span></li>`).join('')}</ul>`, '', true) +
    (!ready && !done('abnahme') ? '<div class="note warn">Noch nicht alle Voraussetzungen erfüllt – offene Punkte zuerst im Bauablauf bzw. bei Prüfung & Abweichungen erledigen.</div>' : '');
} };
PAGES['abnahme/protokoll'] = { live: true, render: async (el) => {
  const s = S.st; const e = s.elements || {};
  el.innerHTML = header('5 · Abnahme', 'Protokoll & Übergabe', 'Zusammenfassung für das Abnahmeprotokoll und die Übergabe an den Betrieb.', '<button class="btn" onclick="print()">Drucken</button>') +
    (done('abnahme') ? '<div class="note ok">Die Abnahme ist erklärt. Der Zwilling ist an den Betrieb übergeben.</div>' : '<div class="note warn">Die Abnahme ist noch nicht erklärt.</div>') +
    `<div class="grid g2">${card('Kennzahlen', `<table class="kv"><tr><th>Bauteile</th><td>${fmt(Object.values(e).reduce((a, b) => a + b, 0))}</td></tr><tr><th>abgenommen</th><td>${fmt(e.abgenommen || 0)}</td></tr>
      <tr><th>Chargen</th><td>${s.lots?.n || 0}</td></tr><tr><th>Issues (gesamt / offen)</th><td>${s.issues?.n || 0} / ${s.issues?.offen || 0}</td></tr><tr><th>Ereignisse</th><td>${fmt(s.events)}</td></tr><tr><th>Stand</th><td>${dt(s.clock)}</td></tr></table>`)}
      ${card('Übergabe-Unterlagen', `<div style="display:grid;gap:8px"><a class="btn" href="/api/export/ifc" download>IFC As-built mit Begleitkarten</a><a class="btn" href="/api/export/epcis" download>EPCIS-Dokument</a><a class="btn" href="/api/export/materialpass" download>Materialpass</a></div>`)}</div>`;
} };

// ---------- 6 Betrieb
PAGES['betrieb/zustand'] = { live: true, render: async (el) => {
  const e = S.st.elements || {};
  el.innerHTML = header('6 · Betrieb', 'Gebäudezustand', 'Der Zwilling lebt weiter: Begehungen, Schäden, Instandsetzungen und Umbauten werden auf den Begleitkarten der betroffenen Bauteile festgehalten.',
    actBtn('jahr', 'Jahresbegehung simulieren', 'betrieb') + actBtn('schaden', 'Schaden simulieren', 'betrieb') + actBtn('umbau', 'Umbau simulieren', 'betrieb')) +
    (!done('abnahme') ? '<div class="note warn">Der Betrieb beginnt nach der Abnahme.</div>' : '') +
    `<div class="kpis">${kpi('in Betrieb', fmt(e.abgenommen || 0), 'Bauteile', 'ok')}${kpi('in Prüfung', fmt(e.in_pruefung || 0))}${kpi('beschädigt', fmt(e.beschaedigt || 0), '', 'bad')}${kpi('ausgebaut', fmt(e.ausgebaut || 0))}</div>` + card('Bauteile nach Status', statusBar(e));
} };
PAGES['betrieb/meldungen'] = { live: true, render: async (el) => {
  const is = (await api('/api/issues')).filter((i) => ['fm', 'rueckruf'].includes(i.kind));
  el.innerHTML = header('6 · Betrieb', 'Meldungen & Rückverfolgung', 'Meldet die Hausverwaltung einen Riss, findet die Plattform über die Charge alle Steine derselben Charge im Gebäude – und das Werk kann eine Charge zurückrufen.') +
    card('Meldungen', table(['Seit', 'Art', 'Meldung', 'Bauteile', 'Status', ''], is.map((i) => { const els = JSON.parse(i.elements || '[]');
      return `<tr><td class="mono">${dt(i.created)}</td><td>${pill(i.kind, 'acc')}</td><td>${esc(i.title)}</td><td class="num">${els.length}</td><td>${pill(i.status)}</td><td>${els[0] ? `<button class="btn sm" data-open="el:${esc(els[0])}">Bauteil</button>` : ''}</td></tr>`; }), 'Keine Meldungen.'), '', true);
} };
PAGES['betrieb/gewaehrleistung'] = iframePage('/pro/maengel?embed=1', '6 · Betrieb', 'Gewährleistung', 'Nach der Abnahme laufen neue Mängel automatisch als Gewährleistungsmängel – Frist aus dem Vertrag.');

// ---------- 7 Rückbau
PAGES['rueckbau/optionen'] = { render: async (el) => {
  let o;
  try { o = await api('/api/rueckbau/optionen'); } catch (e) { el.innerHTML = header('7 · Rückbau', 'Rückbau-Varianten', '') + `<div class="note warn">${esc(e.message)}</div>`; return; }
  const best = o.optionen.reduce((a, b) => (b.co2_eingespart_kg > a.co2_eingespart_kg ? b : a));
  const mx = (k) => Math.max(...o.optionen.map((x) => x[k])) || 1;
  el.innerHTML = header('7 · Rückbau', 'Rückbau-Varianten', `Bestand: ${fmt(o.gesamt.elemente)} Bauteile · ${fmt(o.gesamt.masse_t, 1)} t · davon für Wiederverwendung geeignet: <b>${fmt(o.gesamt.wiederverwendbar_geeignet)}</b>. Weil jeder Stein seine Historie kennt, lässt sich selektiv zurückbauen.`) +
    `<div class="grid g3">${o.optionen.map((x) => `<div class="opt ${x === best ? 'best' : ''}"><span class="small mut">Variante ${x.key}${x === best ? ' · Empfehlung' : ''}</span><h3>${esc(x.name)}</h3>
      <div class="row"><span>Wiederverwendung</span><b>${esc(x.wiederverwendung)}</b></div><div class="row"><span>Recycling</span><b>${esc(x.recycling)}</b></div><div class="row"><span>Deponie</span><b>${esc(x.deponie)}</b></div>
      <div class="small mut">CO₂ eingespart</div><div class="bar"><i style="width:${100 * x.co2_eingespart_kg / mx('co2_eingespart_kg')}%;background:var(--ok)"></i></div><b>${fmt(x.co2_eingespart_kg)} kg</b>
      <div class="row"><span>Dauer</span><b>${x.dauer_tage} Tage</b></div><div class="row"><span>Kosten</span><b>${eur(x.kosten_eur)}</b></div>
      ${can('rueckbau') && !done('rueckbau') ? `<button class="btn ${x === best ? 'primary' : ''}" data-run="rueckbau" data-p='{"option":"${x.key}"}' ${S.st.busy ? 'disabled' : ''}>Variante ${x.key} ausführen</button>` : ''}</div>`).join('')}</div>` +
    (done('rueckbau') ? '<div class="note ok" style="margin-top:14px">Rückbau ausgeführt – siehe Materialbilanz.</div>' : '');
} };
PAGES['rueckbau/bilanz'] = { live: true, render: async (el) => {
  const e = S.st.elements || {}; const lots = noModel() ? [] : await api('/api/lots'); const re = lots.filter((l) => /re-?use|R\d/i.test(l.lot + ' ' + l.name + ' ' + (l.plant || '')) && l.plant !== 'Ziegelwerk A');
  el.innerHTML = header('7 · Rückbau', 'Materialbilanz & Re-Use', 'Was mit jedem Bauteil passiert ist. Wiederverwendbare Steine bekommen eine neue Begleitkarte (Re-Use-Charge), die auf ihre Vorgeschichte verweist.') +
    (!done('rueckbau') ? '<div class="note">Noch kein Rückbau ausgeführt.</div>' : '') +
    `<div class="kpis">${kpi('rückgebaut', fmt(e.rueckgebaut || 0))}${kpi('wiederverwendet', fmt(e.wiederverwendet || 0), '', 'ok')}${kpi('ausgebaut (Umbau)', fmt(e.ausgebaut || 0))}${kpi('Re-Use-Chargen', re.length, '', 'acc')}</div>` +
    card('Bauteile nach Status', statusBar(e)) + (re.length ? card('Re-Use-Chargen', table(['Charge', 'Produkt', 'Menge', ''], re.map((l) => `<tr><td class="mono">${esc(l.lot)}</td><td>${esc(l.name)}</td><td class="num">${l.qty}</td><td><button class="btn sm" data-open="lot:${esc(l.lot_key)}">Begleitkarte</button></td></tr>`)), '', true) : '');
} };

// ---------- PRO: Abrechnung, Verträge
PAGES['kaufm/lv'] = iframePage('/pro/abrechnung?embed=1&sec=lv', 'Abrechnung', 'Leistungsverzeichnis', 'LV hochladen (GAEB, CSV, Excel). Jede Position bekommt eine Regel, nach der die Menge aus dem Digitalen Zwilling ermittelt wird.');
PAGES['kaufm/nachtraege'] = iframePage('/pro/abrechnung?embed=1&sec=nachtraege', 'Abrechnung', 'Nachträge', 'Die Bauleitung bietet Nachträge an, der Bauherr beauftragt oder lehnt ab. Abgerechnet wird erst nach der Beauftragung.');
PAGES['kaufm/rechnungen'] = iframePage('/pro/abrechnung?embed=1&sec=rechnungen', 'Abrechnung', 'Abschlagsrechnungen', 'Auf Knopfdruck: kumulierte Abschlagsrechnung aus dem aktuellen Leistungsstand als PDF und Excel. Der Bauherr prüft und gibt frei.');
PAGES['vertrag/dokumente'] = iframePage('/pro/anforderungen?embed=1&sec=dokumente', 'Verträge & Nachweise', 'Dokumente', 'Bauvertrag, LEED-Vorgaben oder Brandschutzkonzept hochladen. Anforderungen werden automatisch erkannt.');
PAGES['vertrag/anforderungen'] = iframePage('/pro/anforderungen?embed=1&sec=anforderungen', 'Verträge & Nachweise', 'Anforderungen', 'Jede erkannte Anforderung wird laufend gegen den Digitalen Zwilling und die Begleitkarten geprüft.');
PAGES['vertrag/nachweise'] = iframePage('/pro/anforderungen?embed=1&sec=nachweise', 'Verträge & Nachweise', 'LEED · Brandschutz · DoP', 'Nachweisdokumente automatisch aus den Daten erzeugen – als Word-Entwurf zur fachlichen Prüfung.');

// ---------- Verwaltung (nur Administrator; der Server prüft jede Anfrage zusätzlich)
let ADM = null;
async function adm() { ADM = await api('/api/admin/overview'); return ADM; }
const orgOpts = (sel) => ADM.orgs.map((o) => `<option value="${o.id}" ${o.id === sel ? 'selected' : ''}>${esc(o.name)}</option>`).join('');
const roleOpts = (sel) => Object.entries(ADM.roles).map(([k, r]) => `<option value="${k}" ${k === sel ? 'selected' : ''}>${esc(r.label)}</option>`).join('');
function linkNote(r) { if (r && r.link) { prompt('Kein Mailserver eingerichtet – Link direkt weitergeben:', r.link); } }
PAGES['verwaltung/personen'] = { render: async (el) => {
  await adm();
  el.innerHTML = header('Verwaltung', 'Personen', 'Wer welche Rolle in welcher Firma hat. Die Rolle legt fest, was jemand sieht und tun darf; die Firma grenzt zusätzlich ab.') +
    card('Person einladen', `<div class="form"><label>Name<input id="iname"></label><label>E-Mail<input id="imail" type="email"></label><label>Firma<select id="iorg">${orgOpts()}</select></label><label>Rolle<select id="irole">${roleOpts('polier')}</select></label>
      <button class="btn primary" id="inv">Einladung senden</button></div><p class="small mut" style="margin:8px 0 0">Die Person bekommt einen Link (7 Tage gültig), legt ihr Passwort selbst fest und ist danach sofort aktiv.</p>`) +
    card(`Personen (${ADM.users.length})`, `<div style="overflow:auto"><table class="t"><thead><tr><th>Benutzer</th><th>Name</th><th>E-Mail</th><th>Firma</th><th>Rolle</th><th>aktiv</th><th>letzte Anmeldung</th><th></th></tr></thead><tbody>${ADM.users.map((u) =>
      `<tr data-id="${u.id}"><td class="mono">${esc(u.username)}${u.provider === 'google' ? ' <span class="pill acc">Google</span>' : ''}</td><td><input value="${esc(u.name)}" data-f="name"></td><td><input value="${esc(u.email || '')}" data-f="email" placeholder="–"></td>
       <td><select data-f="org_id">${orgOpts(u.org_id)}</select></td><td><select data-f="role">${roleOpts(u.role)}</select></td><td><input type="checkbox" data-f="active" ${u.active ? 'checked' : ''}></td><td class="mono small">${dt(u.last_login) || '–'}</td>
       <td style="white-space:nowrap"><button class="btn sm primary" data-a="save">Speichern</button> <button class="btn sm" data-a="reset" title="Link zum Passwort-Setzen schicken">Passwort-Link</button> <button class="btn sm danger" data-a="del">Löschen</button></td></tr>`).join('')}</tbody></table></div>`, '', true) +
    card('Person direkt mit Passwort anlegen', `<div class="form"><label>Benutzername<input id="nu"></label><label>Name<input id="nn"></label><label>E-Mail (optional)<input id="nm"></label><label>Firma<select id="no">${orgOpts()}</select></label><label>Rolle<select id="nr">${roleOpts()}</select></label><label>Startpasswort<input id="np" type="password"></label><button class="btn" id="nadd">Anlegen</button></div>`);
  $('#inv', el).onclick = () => guard(async () => { const r = await post('/api/admin/invite', { name: $('#iname', el).value, email: $('#imail', el).value, org_id: +$('#iorg', el).value, role: $('#irole', el).value }); toast('Einladung erstellt'); linkNote(r); route(); });
  $('#nadd', el).onclick = () => guard(async () => { await post('/api/admin/user', { username: $('#nu', el).value, name: $('#nn', el).value, email: $('#nm', el).value, org_id: +$('#no', el).value, role: $('#nr', el).value, password: $('#np', el).value }); toast('Angelegt'); route(); });
  $$('tr[data-id] button', el).forEach((b) => b.onclick = () => guard(async () => {
    const tr = b.closest('tr'); const g = (f) => tr.querySelector(`[data-f=${f}]`); const id = +tr.dataset.id;
    if (b.dataset.a === 'save') { await post('/api/admin/user', { id, name: g('name').value, email: g('email').value, org_id: +g('org_id').value, role: g('role').value, active: g('active').checked ? 1 : 0 }); toast('Gespeichert'); }
    if (b.dataset.a === 'reset') { const r = await post(`/api/admin/users/${id}/reset-link`); toast('Link verschickt'); linkNote(r); }
    if (b.dataset.a === 'del' && confirm('Konto löschen? Die Person kann sich nicht mehr anmelden; ihre Einträge in den Begleitkarten bleiben als Nachweis erhalten.')) { await post(`/api/admin/users/${id}/delete`); toast('Gelöscht'); route(); }
  }));
} };
PAGES['verwaltung/registrierungen'] = { render: async (el) => {
  await adm(); const rs = await api('/api/admin/registrations');
  el.innerHTML = header('Verwaltung', 'Registrierungen', 'Selbst registrierte Personen warten hier auf die Freigabe. Erst der Administrator ordnet sie einer Firma zu und vergibt die Rolle – vorher sehen sie nichts.') +
    (rs.map((r) => card(`${esc(r.name)} <span class="small mut">· ${esc(r.email)}</span>`, `<div class="grid g2"><table class="kv"><tr><th>Registriert</th><td>${dt(r.created)} ${r.provider === 'google' ? pill('Google', 'acc') : ''}</td></tr>
        <tr><th>E-Mail bestätigt</th><td>${r.email_verified ? pill('ja', 'ok') : pill('noch nicht', 'warn')}</td></tr><tr><th>Firma (Angabe)</th><td>${esc(r.wunsch.firma || '–')}</td></tr>
        <tr><th>Gewünschte Rolle</th><td>${esc(r.rolle_label || '–')}</td></tr><tr><th>Telefon</th><td>${esc(r.wunsch.telefon || '–')}</td></tr><tr><th>Nachricht</th><td>${esc(r.wunsch.nachricht || '–')}</td></tr></table>
        <div data-r="${r.id}"><div class="form" style="flex-direction:column;align-items:stretch"><label>Firma<select data-f="org"><option value="">– bestehende Firma wählen –</option>${orgOpts(ADM.orgs.find((o) => o.name.toLowerCase() === (r.wunsch.firma || '').toLowerCase())?.id)}<option value="neu">+ neue Firma anlegen …</option></select></label>
        <div data-f="neu" class="form hidden"><label style="flex:1">Name<input data-f="nname" value="${esc(r.wunsch.firma || '')}"></label><label>Art<select data-f="ntype">${Object.entries(ADM.org_types).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label></div>
        <label>Rolle<select data-f="role">${roleOpts(r.wunsch.rolle || 'polier')}</select></label>
        <div style="display:flex;gap:8px"><button class="btn primary" data-a="ok">Freischalten</button><button class="btn danger" data-a="no">Ablehnen</button></div></div></div></div>`)).join('') || card('Registrierungen', empty('Keine offenen Anfragen', 'Neue Registrierungen erscheinen hier, sobald die E-Mail-Adresse bestätigt ist.')));
  $$('[data-r]', el).forEach((box) => {
    const f = (n) => box.querySelector(`[data-f=${n}]`);
    f('org').onchange = () => f('neu').classList.toggle('hidden', f('org').value !== 'neu');
    box.querySelector('[data-a=ok]').onclick = () => guard(async () => {
      const b = { role: f('role').value }; if (f('org').value === 'neu') b.neue_firma = { name: f('nname').value, type: f('ntype').value }; else b.org_id = +f('org').value;
      await post(`/api/admin/registrations/${box.dataset.r}/approve`, b); toast('Freigeschaltet – die Person bekommt eine Mail'); S.regs = 0; poll(true); route(); });
    box.querySelector('[data-a=no]').onclick = () => guard(async () => { const g = prompt('Ablehnen – Begründung (optional, geht per Mail an die Person):'); if (g === null) return;
      await post(`/api/admin/registrations/${box.dataset.r}/reject`, { grund: g }); toast('Abgelehnt'); poll(true); route(); });
  });
} };
PAGES['verwaltung/firmen'] = { render: async (el) => {
  await adm();
  el.innerHTML = header('Verwaltung', 'Firmen', 'Firmen grenzen ab, was eine Person sieht – z. B. sieht eine Spedition nur ihre eigenen Lieferungen. Ein Klick öffnet das Firmenprofil.') +
    card('Firmen', table(['Firma', 'Art', 'Personen'], ADM.orgs.map((o) => `<tr class="click" onclick="location.hash='#/firmen/${o.id}'"><td><b>${esc(o.name)}</b></td><td>${esc(ADM.org_types[o.type] || o.type)}</td><td class="num">${ADM.users.filter((u) => u.org_id === o.id).length}</td></tr>`)), '', true) +
    card('Firma anlegen', `<div class="form"><label style="flex:1">Name<input id="on"></label><label>Art<select id="ot">${Object.entries(ADM.org_types).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label><button class="btn primary" id="oa">Anlegen</button></div>`);
  $('#oa', el).onclick = () => guard(async () => { await post('/api/admin/org', { name: $('#on', el).value, type: $('#ot', el).value }); toast('Firma angelegt'); route(); });
} };
PAGES['verwaltung/rollen'] = { render: async (el) => {
  await adm(); const scopes = [...new Set(Object.values(ADM.roles).flatMap((r) => r.scopes))]; const perms = [...new Set(Object.values(ADM.roles).flatMap((r) => r.perms))];
  const m = (list, keys) => `<div style="overflow:auto"><table class="t"><thead><tr><th>Rolle</th>${keys.map((k) => `<th style="writing-mode:vertical-rl;transform:rotate(180deg);height:110px">${esc(k)}</th>`).join('')}</tr></thead><tbody>${Object.entries(ADM.roles).map(([k, r]) =>
    `<tr><td><b>${esc(r.label)}</b></td>${keys.map((x) => `<td style="text-align:center;color:${r[list].includes(x) ? 'var(--ok)' : 'var(--bd)'}">${r[list].includes(x) ? '●' : '·'}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  el.innerHTML = header('Verwaltung', 'Rollen & Rechte', 'Jede Rolle hat zwei Seiten: was sie auf der Begleitkarte SIEHT (Sichtbarkeit) und was sie TUN darf (Rechte). Ausgeblendete Ereignisse erscheinen nur als Zähler.') +
    card('Sichtbarkeit (Scopes)', m('scopes', scopes), '', true) + card('Rechte (Aktionen)', m('perms', perms), '', true);
} };
PAGES['verwaltung/roboter'] = { render: async (el) => {
  await adm();
  el.innerHTML = header('Verwaltung', 'Roboter & Tokens', '„echt“: Der Roboter meldet sich mit seinem Token über REST oder MQTT. „sim“: Die Plattform simuliert ihn. Beides gleichzeitig ist möglich.') +
    card('Roboter', table(['ID', 'Name', 'Betreiber', 'Modus', 'Verbindung', 'Token', ''], ADM.robots.map((r) => `<tr data-id="${esc(r.id)}"><td><b>${esc(r.id)}</b></td><td>${esc(r.name)}</td><td>${esc(r.org || '')}</td>
      <td><select data-f="mode"><option value="sim" ${r.mode === 'sim' ? 'selected' : ''}>sim</option><option value="real" ${r.mode === 'real' ? 'selected' : ''}>echt</option></select></td><td>${r.mode === 'real' ? pill(r.online ? 'online' : 'offline') : '–'}</td>
      <td class="mono small" style="word-break:break-all;max-width:220px">${esc(r.token)}</td><td><button class="btn sm">neues Token</button></td></tr>`)), '', true) +
    card('Roboter anlegen', `<div class="form"><label>ID<input id="rid" placeholder="R3" size="6"></label><label>Name<input id="rn"></label><label>Betreiber<select id="ro">${orgOpts()}</select></label><button class="btn primary" id="ra">Anlegen</button></div>`);
  $$('tr[data-id] select', el).forEach((s) => s.onchange = () => guard(async () => { await post('/api/admin/robot', { id: s.closest('tr').dataset.id, mode: s.value }); toast('Modus geändert'); route(); }));
  $$('tr[data-id] button', el).forEach((b) => b.onclick = () => guard(async () => { if (!confirm('Neues Token erzeugen? Das alte wird sofort ungültig.')) return; await post('/api/admin/robot', { id: b.closest('tr').dataset.id, new_token: true }); route(); }));
  $('#ra', el).onclick = () => guard(async () => { await post('/api/admin/robot', { new: true, id: $('#rid', el).value, name: $('#rn', el).value, org_id: +$('#ro', el).value }); route(); });
} };
PAGES['verwaltung/einstellungen'] = { render: async (el) => {
  await adm(); const a = ADM.auth;
  const sw = (id, on, t, d) => `<label style="display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px solid var(--bd)"><input type="checkbox" id="${id}" ${on ? 'checked' : ''} style="margin-top:3px"><span><b>${t}</b><br><span class="small mut">${d}</span></span></label>`;
  el.innerHTML = header('Verwaltung', 'Einstellungen', 'Betrieb und Anmeldung der Plattform.') +
    `<div class="grid g2">${card('Betriebsmodus', `<label style="display:flex;gap:10px;padding:8px 0"><input type="radio" name="mode" value="simulation" ${ADM.mode !== 'live' ? 'checked' : ''}><span><b>Simulation</b><br><span class="small mut">Alle Schritte per Knopfdruck, Roboter simuliert.</span></span></label>
      <label style="display:flex;gap:10px;padding:8px 0"><input type="radio" name="mode" value="live" ${ADM.mode === 'live' ? 'checked' : ''}><span><b>Echtbetrieb</b><br><span class="small mut">Anlieferung, Logistik und Prüfung über die Scanner-App; Roboter je nach Einstellung echt oder simuliert.</span></span></label>`)}
     ${card('Anmeldung & Registrierung', sw('reg', a.registrierung, 'Selbstregistrierung erlauben', 'Personen können ein Konto beantragen. Freischalten, Firma und Rolle vergibt immer der Administrator. Aus = nur noch per Einladung.') +
       sw('demo', ADM.demo_logins, 'Demo-Zugänge auf der Anmeldeseite zeigen', 'Für Präsentationen. Im Echtbetrieb ausschalten (oder mit DEMO_USERS=0 starten).') +
       `<table class="kv" style="margin-top:10px"><tr><th>Google-Anmeldung</th><td>${a.google ? pill('eingerichtet', 'ok') : pill('nicht eingerichtet', 'warn')}</td></tr><tr><th>Mailversand (SMTP)</th><td>${a.smtp ? pill('eingerichtet', 'ok') : pill('nur Postausgang', 'warn')}</td></tr><tr><th>Adresse für Links/QR</th><td class="mono">${esc(a.base_url)}</td></tr></table>`)}</div>` +
    card('Google-Anmeldung und Mailversand einrichten', `<p class="small" style="margin-top:0">Beides wird über Umgebungsvariablen (Datei <code>.env</code> bei Docker) eingestellt:</p><pre style="font-size:12px;background:var(--hov);padding:10px;border-radius:8px;overflow:auto">GOOGLE_CLIENT_ID=…apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=…
GOOGLE_ALLOWED_DOMAINS=firma.de,partner.de    # optional: nur diese Domains
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=…
SMTP_PASSWORD=…
SMTP_FROM=Begleitkarte &lt;noreply@example.com&gt;</pre><p class="small mut">Google Cloud Console → APIs &amp; Dienste → Anmeldedaten → OAuth-Client (Webanwendung). Autorisierte Weiterleitungs-URI: <code>${esc(a.base_url)}/auth/google/callback</code></p>`);
  $$('[name=mode]', el).forEach((r) => r.onchange = () => guard(async () => { await post('/api/admin/settings', { mode: r.value }); toast('Modus geändert'); poll(true); }));
  $('#reg', el).onchange = (e) => guard(async () => { await post('/api/admin/auth-settings', { registrierung: e.target.checked }); toast('Gespeichert'); });
  $('#demo', el).onchange = (e) => guard(async () => { await post('/api/admin/settings', { demo_logins: e.target.checked }); toast('Gespeichert'); });
  el.insertAdjacentHTML('beforeend', await wetterSettingsCard()); bindWetterSettings(el);
} };
PAGES['verwaltung/postausgang'] = { render: async (el) => {
  const ms = await api('/api/admin/outbox');
  el.innerHTML = header('Verwaltung', 'Postausgang', 'Alle verschickten E-Mails (Bestätigung, Passwort, Einladung, Freigabe). Ohne Mailserver landen sie nur hier – die Links können dann direkt weitergegeben werden.') +
    card('E-Mails', ms.map((m) => `<details style="border-bottom:1px solid var(--bd);padding:10px 16px"><summary style="cursor:pointer"><b>${esc(m.betreff)}</b> <span class="small mut">→ ${esc(m.an)} · ${dt(m.t)}</span> ${pill(m.status, m.status === 'gesendet' ? 'ok' : m.status.startsWith('Fehler') ? 'bad' : 'warn')}</summary>
      <pre style="white-space:pre-wrap;font-size:12.5px;margin:8px 0 0">${esc(m.text).replace(/(https?:\/\/\S+)/g, '<a href="$1" target="_blank">$1</a>')}</pre></details>`).join('') || empty('Keine E-Mails', 'Noch nichts verschickt.'), '', true);
} };
PAGES['verwaltung/audit'] = { render: async (el) => {
  const au = await api('/api/admin/audit?limit=500');
  el.innerHTML = header('Verwaltung', 'Audit-Log', 'Wer hat wann was gescannt, gemeldet, exportiert oder geändert – inklusive Anmeldungen und fehlgeschlagener Versuche.') +
    `<div class="form" style="margin-bottom:12px"><label style="flex:1">Filter<input id="aq" placeholder="Person, Aktion, Objekt …"></label></div>` + card('Einträge', '<div class="scroll" style="max-height:640px"><table class="t"><thead><tr><th>Zeit</th><th>Person</th><th>Firma</th><th>Rolle</th><th>Aktion</th><th>Objekt</th></tr></thead><tbody id="ab"></tbody></table></div>', '', true);
  const draw = () => { const q = $('#aq', el).value.toLowerCase(); $('#ab', el).innerHTML = au.filter((a) => !q || JSON.stringify(a).toLowerCase().includes(q)).map((a) =>
    `<tr><td class="mono">${dt(a.t)}</td><td>${esc(a.user)}</td><td>${esc(a.org)}</td><td>${esc(a.role)}</td><td>${pill(a.action, /fehl|abgelehnt|geloescht/.test(a.action) ? 'bad' : 'acc')}</td><td class="mono small">${esc(a.object)}</td></tr>`).join(''); };
  $('#aq', el).oninput = draw; draw();
} };

// ---------- Firmen / Projektbeteiligte
const initials = (n) => (n || '?').replace(/GmbH|AG|KG|e\.K\./g, '').trim().split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase();
const flogo = (f, lg) => `<span class="flogo ${lg ? 'lg' : ''}">${f.logo ? `<img src="${esc(f.logo)}" alt="">` : esc(initials(f.kurzname || f.name))}</span>`;
PAGES['projekt/firmen'] = { render: async (el) => {
  const fs = await api('/api/firmen'); const types = [...new Set(fs.map((f) => f.type_label))];
  el.innerHTML = header('Projekt', 'Projektbeteiligte', 'Alle Firmen im Projekt mit Kontaktdaten, Leistungen und ihrem Beitrag zu den Begleitkarten.', can('admin') ? '<a class="btn" href="#/verwaltung/firmen">Firmen verwalten</a>' : '') +
    `<div class="form" style="margin-bottom:14px"><label>Art<select id="ft"><option value="">alle</option>${types.map((t) => `<option>${esc(t)}</option>`).join('')}</select></label><label style="flex:1">Suche<input id="fq" placeholder="Name, Ort, Leistung …"></label></div><div class="tiles" id="fl"></div>`;
  const draw = () => { const t = $('#ft', el).value, q = $('#fq', el).value.toLowerCase();
    $('#fl', el).innerHTML = fs.filter((f) => (!t || f.type_label === t) && (!q || JSON.stringify(f).toLowerCase().includes(q))).map((f) => `<a class="tile" href="#/firmen/${f.id}">
      <div class="firm">${flogo(f)}<div><b>${esc(f.name)}</b><div class="small mut">${esc(f.type_label)}${f.ort ? ' · ' + esc(f.ort) : ''}</div></div></div>
      <div class="chips">${f.leistungen.filter(Boolean).map((l) => `<span>${esc(l)}</span>`).join('')}</div>
      <span class="small mut">${f.mitglieder} Person(en) im Projekt${f.eigene ? ' · <b style="color:var(--acc)">deine Firma</b>' : ''}</span></a>`).join(''); };
  $('#ft', el).onchange = draw; $('#fq', el).oninput = draw; draw();
} };
PAGES['firmen/profil'] = { render: async (el) => {
  const f = await api('/api/firmen/' + S.param); const pj = f.projekt || {};
  const lines = (s) => (s || '').split('\n').filter(Boolean);
  const adr = [f.strasse, [f.plz, f.ort].filter(Boolean).join(' ')].filter(Boolean).join(', ');
  el.innerHTML = `<div class="pghd"><div class="tx"><div class="eyebrow">${esc(f.type_label)}</div><div class="firm" style="margin-top:6px">${flogo(f, true)}<div><h1 style="margin:0">${esc(f.name)}</h1><p>${esc(f.beschreibung || 'Noch keine Beschreibung.')}</p></div></div></div>
    <div class="acts">${f.darf_bearbeiten ? '<button class="btn primary" id="edit">Profil bearbeiten</button>' : ''}<a class="btn" href="#/projekt/firmen">Alle Beteiligten</a></div></div>` +
    `<div class="kpis">${kpi('Einträge in Begleitkarten', fmt(pj.ereignisse || 0), pj.letzte ? 'zuletzt ' + dt(pj.letzte) : 'noch keine', 'acc')}${kpi('Personen im Projekt', f.mitglieder.length)}
      ${pj.roboter?.length ? kpi('Roboter', pj.roboter.length, pj.roboter.map((r) => r.id).join(', ')) : ''}${pj.lieferungen?.length ? kpi('Lieferungen', pj.lieferungen.length, pj.lieferungen.slice(0, 3).join(', ')) : ''}
      ${pj.chargen ? kpi('Chargen', pj.chargen.n || 0, `${pj.chargen.g || 0} gesperrt`) : ''}${pj.maengel ? kpi('Mängel zuständig', pj.maengel.n || 0, `${pj.maengel.offen || 0} offen`, pj.maengel.offen ? 'bad' : '') : ''}</div>` +
    `<div class="grid g21"><div>${card('Leistungen', lines(f.leistungen).length ? `<div class="chips">${lines(f.leistungen).map((l) => `<span>${esc(l)}</span>`).join('')}</div>` : '<span class="mut">–</span>')}
      ${card('Zertifikate & Nachweise', lines(f.zertifikate).length ? `<ul style="margin:0;padding-left:18px">${lines(f.zertifikate).map((l) => `<li>${esc(l)}</li>`).join('')}</ul>` : '<span class="mut">–</span>')}
      ${card('Tätigkeiten im Projekt (EPCIS)', table(['Schritt (bizStep)', 'Anzahl'], (pj.taetigkeiten || []).map((t) => `<tr><td class="mono">${esc(t.schritt)}</td><td class="num">${fmt(t.n)}</td></tr>`), 'Diese Firma hat noch keine Einträge erzeugt.'), '', true)}</div>
      <div>${card('Kontakt', `<table class="kv"><tr><th>Adresse</th><td>${esc(adr || '–')}</td></tr><tr><th>Ansprechpartner</th><td>${esc(f.ansprechpartner || '–')}</td></tr>
        <tr><th>Telefon</th><td>${f.telefon ? `<a href="tel:${esc(f.telefon)}">${esc(f.telefon)}</a>` : '–'}</td></tr><tr><th>E-Mail</th><td>${f.email ? `<a href="mailto:${esc(f.email)}">${esc(f.email)}</a>` : '–'}</td></tr>
        <tr><th>Web</th><td>${f.website ? `<a href="${esc(f.website)}" target="_blank" rel="noopener">${esc(f.website.replace(/^https?:\/\//, ''))}</a>` : '–'}</td></tr><tr><th>USt-IdNr.</th><td>${esc(f.ustid || '–')}</td></tr></table>`)}
      ${card('Personen', table(['Name', 'Rolle', ...(f.mitglieder[0] && 'email' in f.mitglieder[0] ? ['E-Mail'] : [])], f.mitglieder.map((m) => `<tr><td>${esc(m.name)}</td><td class="small">${esc(m.rolle)}</td>${'email' in m ? `<td class="small">${esc(m.email || '–')}</td>` : ''}</tr>`), 'Keine Personen.'), '', true)}</div></div>`;
  if ($('#edit', el)) $('#edit', el).onclick = () => editFirm(el, f);
} };
function editFirm(el, f) {
  const fld = (k, l, ta) => `<label style="flex:1 1 ${ta ? '100%' : '260px'}">${l}${ta ? `<textarea data-k="${k}" rows="3">${esc(f[k] || '')}</textarea>` : `<input data-k="${k}" value="${esc(f[k] || '')}">`}</label>`;
  el.innerHTML = header(f.type_label, 'Profil bearbeiten', esc(f.name)) + card('Firmenprofil', `<div class="form">
    ${can('admin') ? fld('name', 'Firmenname') : ''}${fld('kurzname', 'Kurzname')}${fld('ansprechpartner', 'Ansprechpartner')}${fld('strasse', 'Straße')}${fld('plz', 'PLZ')}${fld('ort', 'Ort')}
    ${fld('telefon', 'Telefon')}${fld('email', 'E-Mail')}${fld('website', 'Website')}${fld('ustid', 'USt-IdNr.')}${fld('beschreibung', 'Beschreibung', 1)}
    ${fld('leistungen', 'Leistungen (eine pro Zeile)', 1)}${fld('zertifikate', 'Zertifikate & Nachweise (eine pro Zeile)', 1)}
    <label style="flex:1 1 100%">Logo (PNG/JPG/WebP, max. 2 MB)<input type="file" id="logo" accept="image/png,image/jpeg,image/webp"></label></div>
    <div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary" id="save">Speichern</button><a class="btn" href="#/firmen/${f.id}">Abbrechen</a></div>`);
  $('#save', el).onclick = () => guard(async () => {
    const b = Object.fromEntries($$('[data-k]', el).map((i) => [i.dataset.k, i.value]));
    await post('/api/firmen/' + f.id, b);
    const lf = $('#logo', el).files[0]; if (lf) { const fd = new FormData(); fd.append('file', lf); await api(`/api/firmen/${f.id}/logo`, { method: 'POST', body: fd }); }
    toast('Firmenprofil gespeichert'); route();
  });
}

// ---------- Mein Konto
PAGES['konto'] = { render: async (el) => {
  const me = (await api('/api/me')).user; const ss = await api('/api/me/sessions');
  el.innerHTML = header('Mein Konto', me.name || me.username, `${esc(me.role_label)}${me.org ? ' · ' + esc(me.org) : ''}`) +
    `<div class="grid g2">${card('Profil', `<div class="form" style="flex-direction:column;align-items:stretch"><label>Name<input id="pn" value="${esc(me.name)}"></label>
        <label>E-Mail<input value="${esc(me.email || '–')}" disabled></label><label>Benutzername<input value="${esc(me.username)}" disabled></label><div><button class="btn primary" id="ps">Speichern</button></div></div>
        <p class="small mut">Anmeldung über: ${me.provider === 'google' ? 'Google' : 'E-Mail/Benutzername + Passwort'}. E-Mail-Adresse, Firma und Rolle ändert der Administrator.</p>`)}
      ${card(me.has_pw ? 'Passwort ändern' : 'Passwort festlegen', `<div class="form" style="flex-direction:column;align-items:stretch">${me.has_pw ? '<label>Bisheriges Passwort<input id="po" type="password" autocomplete="current-password"></label>' : '<p class="small mut" style="margin:0">Du meldest dich mit Google an. Optional kannst du zusätzlich ein Passwort festlegen.</p>'}
        <label>Neues Passwort<input id="pw1" type="password" autocomplete="new-password"></label><label>Wiederholen<input id="pw2" type="password" autocomplete="new-password"></label>
        <div><button class="btn primary" id="pc">Passwort speichern</button></div></div><p class="small mut">Mind. 10 Zeichen, 3 von 4 Zeichenarten – oder ein langer Satz (16+ Zeichen).</p>`)}</div>` +
    card('Angemeldete Geräte', table(['Gerät / Browser', 'angemeldet seit', 'zuletzt aktiv', ''], ss.map((s) => `<tr><td class="small">${esc(s.geraet || '–')}</td><td class="mono">${esc(s.seit.replace('T', ' '))}</td><td class="mono">${esc(s.zuletzt.replace('T', ' '))}</td><td>${s.aktuell ? pill('dieses Gerät', 'ok') : ''}</td></tr>`)),
      ss.length > 1 ? '<button class="btn sm" id="lo">Alle anderen abmelden</button>' : '', true) +
    card('Konto löschen', `<p class="small" style="margin-top:0">Dein Konto wird gelöscht und anonymisiert. Einträge auf den Begleitkarten (wer hat wann was verbaut oder geprüft) bleiben als Bau-Nachweis erhalten.</p>
      <div class="form">${me.has_pw ? '<label>Passwort zur Bestätigung<input id="dp" type="password"></label>' : ''}<button class="btn danger" id="dd">Konto endgültig löschen</button></div>`);
  $('#ps', el).onclick = () => guard(async () => { await post('/api/me/profile', { name: $('#pn', el).value }); toast('Gespeichert'); S.me.name = $('#pn', el).value; setUser(); });
  $('#pc', el).onclick = () => guard(async () => { if ($('#pw1', el).value !== $('#pw2', el).value) throw new Error('Die Passwörter stimmen nicht überein.');
    await post('/api/me/password', { alt: $('#po', el)?.value || '', neu: $('#pw1', el).value }); toast('Passwort gespeichert'); route(); });
  if ($('#lo', el)) $('#lo', el).onclick = () => guard(async () => { await post('/api/me/logout-all'); toast('Andere Sitzungen beendet'); route(); });
  $('#dd', el).onclick = () => guard(async () => { if (!confirm('Konto wirklich löschen? Das kann nicht rückgängig gemacht werden.')) return;
    await post('/api/me/delete', { password: $('#dp', el)?.value || '' }); location.href = '/login'; });
} };

// ------------------------------------------------------------------ Start
function setUser() {
  const u = S.me;
  $('#uname').textContent = u.name || u.username; $('#urole').textContent = `${u.role_label}${u.org ? ' · ' + u.org : ''}`;
  $('#avatar').textContent = (u.name || u.username || '?').split(/\s+/).map((x) => x[0]).slice(0, 2).join('').toUpperCase();
  $('#m3d').classList.toggle('hidden', !can('dashboard'));
  $('#myfirm').classList.toggle('hidden', !u.org_id); $('#myfirm').href = '#/firmen/' + u.org_id;
}
(async () => {
  if (SOLO) document.body.classList.add('solo');
  const m = await api('/api/me');
  if (m.user.role === 'gast') { location.href = '/login'; return; }
  S.meta = m; S.me = m.user; setUser();
  try {
    const k = await api('/api/kennzeichnung'); S.kennung = k;
    const sel = $('#kz'); sel.value = k.variante;
    const darf = can('admin') || can('simulation') || can('dashboard');
    const qp = new URLSearchParams(location.search);              // Einstellungen von der Startseite
    if (qp.get('portal')) { try { localStorage.setItem('bk-portal', qp.get('portal')); } catch (_) {} }
    const wunsch = qp.get('kennung');
    if (qp.toString()) history.replaceState(null, '', location.pathname + location.hash);
    if (wunsch && wunsch !== k.variante && k.varianten[wunsch] && darf) {
      await api('/api/kennzeichnung', { json: { variante: wunsch } }); location.reload(); return;
    }
    try { const pu = localStorage.getItem('bk-portal'); if (pu) { const a = $('#portal-link'); a.href = pu; a.classList.remove('hidden'); } } catch (_) {}
    sel.disabled = !darf; sel.title = darf ? k.text : 'Nur Administrator/Bauleitung kann die Kennzeichnung umschalten';
    sel.onchange = async () => {
      if (!confirm(`Kennzeichnung auf „${k.varianten[sel.value].titel}“ umschalten?\n\nDaten und Ablauf bleiben gleich – es ändert sich, wie die Kennung am Bauteil aussieht, wie sie gelesen wird und was ohne Datenbank lesbar ist.`)) { sel.value = k.variante; return; }
      try { await api('/api/kennzeichnung', { json: { variante: sel.value } }); location.reload(); }
      catch (e) { toast(e.message, true); sel.value = k.variante; }
    };
  } catch (_) {}
  $('#edition').textContent = '1 · Plattform (ehem. v4 PRO)';
  await poll(true);
  window.addEventListener('hashchange', route);
  await route();
  setInterval(poll, 2500);
})();
