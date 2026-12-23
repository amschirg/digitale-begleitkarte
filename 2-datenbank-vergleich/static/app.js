// Kreislauf-Begleitkarte – Oberfläche (Tabs, Live-Zwilling, Bauteilakte, Kennzeichnung, Vergleich, Datenbank)
import * as THREE from 'three';
import { OrbitControls } from '/static/vendor/OrbitControls.js';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const num = (x, d = 0) => (x == null || x === '' || isNaN(x)) ? '–' : Number(x).toLocaleString('de-DE', { maximumFractionDigits: d, minimumFractionDigits: d });
const dat = (s) => s ? String(s).slice(0, 10).split('-').reverse().join('.') : '–';
async function api(p, o) {
  const r = await fetch(p, o);
  if (!r.ok) { let t = r.statusText; try { t = (await r.json()).detail || t; } catch (_) { } throw new Error(t); }
  return r.json();
}
const post = (p, b) => api(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
function toast(t, err) { const e = $('#toast'); e.textContent = t; e.className = 'toast on' + (err ? ' err' : ''); clearTimeout(e._t); e._t = setTimeout(() => e.className = 'toast', 3500); }

const S = { info: null, live: new Map(), tab: 'start', modus: 'phase', sel: null, bauteile: [] };
const SCHRITT_TXT = {
  produktion: 'IFC-Bedarf → Fertigungsauftrag, Charge, Prüfung; Kennzeichnung wird angebracht',
  logistik: 'Touren je Werk (≤ 24 t), Verladen, Wareneingang mit Scan an der Baustelle',
  einbau: 'Einbau in Soll-Reihenfolge, Abweichung, Abnahme – am Ende Übergabe mit Gebäudepass',
  betrieb: 'Wartungen, Schäden, Austausch am Lebensdauerende über die Betriebsjahre',
  rueckbau: 'Ausgewählte Bauteilarten: Zustand, Nachweise, Entscheidung Wiederverwendung / Recycling',
  wiederverwendung: 'Requalifizierung, zweites Leben in Projekt 2, Materialkreislauf',
};
const FELD = {
  'stamm.id': 'Bauteil-ID', 'stamm.name': 'Bezeichnung', 'stamm.kategorie': 'Kategorie', 'stamm.material': 'Material', 'stamm.masse_kg': 'Masse',
  'stamm.abmessungen_m': 'Abmessungen', 'plan.bedarf_termin': 'Bedarfstermin', 'plan.position': 'Soll-Position (IFC)',
  'produktion.werk': 'Herstellwerk', 'produktion.charge': 'Charge', 'produktion.pruefung': 'Werkprüfung', 'produktion.leistungserklaerung': 'Leistungserklärung',
  'produktion.inhaltsstoffe': 'Inhaltsstoffe', 'produktion.co2_kg': 'CO₂ (Herstellung)', 'logistik.lieferschein': 'Lieferschein', 'logistik.lagerplatz': 'Lagerplatz',
  'einbau.datum': 'Einbaudatum', 'einbau.gewerk': 'Gewerk', 'einbau.verbindung': 'Verbindungsart', 'betrieb.letzte_wartung': 'Letzte Wartung',
  'betrieb.zustand': 'Zustand', 'betrieb.schaeden': 'Schäden', 'betrieb.wartungen': 'Wartungen', 'rueckbau.zustand_bewertung': 'Zustandsbewertung',
  'rueckbau.demontage': 'Demontageart',
};

// ====================================================================== Farben
const PHASE = {
  geplant: ['#cfcabe', 'geplant'], produziert: ['#8e86d6', 'produziert'], geliefert: ['#4a90d9', 'geliefert'], eingebaut: ['#2f9e78', 'eingebaut'],
  in_betrieb: ['#6aa84f', 'in Betrieb'], ausgetauscht: ['#bdb6a8', 'ausgetauscht'], rueckgebaut: ['#d98c3a', 'rückgebaut'],
  wiederverwendet: ['#e0a526', 'wiederverwendet'], recycelt: ['#a0703c', 'recycelt'], beseitigt: ['#6e6e6e', 'beseitigt'],
};
const VERW = { Wiederverwendung: '#e0a526', Recycling: '#a0703c', Beseitigung: '#6e6e6e', verbleibt: '#6aa84f' };
const MODI = {
  phase: 'Farbe: Phase', ident: 'Farbe: Kennung gelesen?', info: 'Farbe: Informationsstand', verwertung: 'Farbe: Verwertung',
};
function infoFarbe(p) {
  if (p == null) return '#cfcabe';
  const t = Math.max(0, Math.min(1, p / 100));
  const a = [194, 69, 61], m = [217, 154, 43], b = [47, 158, 120];
  const c = t < .5 ? a.map((x, i) => x + (m[i] - x) * t * 2) : m.map((x, i) => x + (b[i] - x) * (t - .5) * 2);
  return `rgb(${c.map(Math.round).join(',')})`;
}
function farbe(st) {
  if (!st) return '#cfcabe';
  if (S.modus === 'ident') return st.gelesen == null ? '#cfcabe' : st.gelesen ? '#2f9e78' : '#c2453d';
  if (S.modus === 'info') return infoFarbe(st.info);
  if (S.modus === 'verwertung') return VERW[st.verwertung] || '#e6e2d8';
  return (PHASE[st.phase] || PHASE.geplant)[0];
}
function legende() {
  let h = '';
  if (S.modus === 'phase') h = Object.values(PHASE).map(([c, t]) => `<span><i style="background:${c}"></i>${t}</span>`).join('');
  if (S.modus === 'ident') h = '<span><i style="background:#2f9e78"></i>Kennung gelesen</span><span><i style="background:#c2453d"></i>nicht lesbar → manuell / Probe</span><span><i style="background:#cfcabe"></i>noch kein Lesevorgang</span>';
  if (S.modus === 'info') h = [0, 25, 50, 75, 100].map((p) => `<span><i style="background:${infoFarbe(p)}"></i>${p} %</span>`).join('') + '<span>der benötigten Daten kamen beim letzten Akteur an</span>';
  if (S.modus === 'verwertung') h = Object.entries(VERW).map(([k, c]) => `<span><i style="background:${c}"></i>${k}</span>`).join('');
  $$('.legende').forEach((e) => e.innerHTML = h);
}

// ====================================================================== 3D-Zwilling
const canvas = document.createElement('canvas');
const hover = Object.assign(document.createElement('div'), { className: 'hover' });
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 2000);
camera.up.set(0, 0, 1);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8478, 1.15));
const sun = new THREE.DirectionalLight(0xffffff, 1.3); sun.position.set(10, -14, 22); scene.add(sun);
const welt = new THREE.Group(); scene.add(welt);
const MESH = new Map();   // guid → mesh
function resize() {
  const p = canvas.parentElement; if (!p) return;
  const r = p.getBoundingClientRect();
  renderer.setSize(r.width, r.height, false);
  camera.aspect = r.width / Math.max(1, r.height); camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(document.body);
(function loop() { controls.update(); if (canvas.isConnected) renderer.render(scene, camera); requestAnimationFrame(loop); })();

async function ladeGeometrie() {
  welt.clear(); MESH.clear();
  let g;
  try { g = await api('/api/modell/geometrie'); } catch (_) { return; }
  const box = new THREE.Box3();
  let tris = 0;
  for (const [guid, m] of Object.entries(g)) tris += m.f.length / 3;
  for (const [guid, m] of Object.entries(g)) {
    let geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(m.v, 3));
    geo.setIndex(m.f);
    geo = geo.toNonIndexed(); geo.computeVertexNormals();
    const mat = new THREE.MeshLambertMaterial({ color: '#cfcabe', transparent: true, opacity: 1 });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.userData.guid = guid;
    if (tris < 150000) mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo, 30), new THREE.LineBasicMaterial({ color: 0x000000, transparent: true, opacity: .12 })));
    welt.add(mesh); MESH.set(guid, mesh);
    geo.computeBoundingBox(); box.union(geo.boundingBox);
  }
  const c = box.getCenter(new THREE.Vector3()), s = box.getSize(new THREE.Vector3()).length();
  controls.target.copy(c);
  camera.position.set(c.x + s * .75, c.y - s * .95, c.z + s * .65);
  camera.near = s / 500; camera.far = s * 20; camera.updateProjectionMatrix();
  faerben();
}
function statusFuerGuid() {
  const m = new Map();
  for (const st of S.live.values()) {
    if (st.lz && st.lz !== 1) continue;
    const alt = m.get(st.guid);
    if (!alt || (st.aktiv && !alt.aktiv) || (st.aktiv === alt.aktiv && st.id > alt.id)) m.set(st.guid, st);
  }
  return m;
}
function faerben() {
  const g = statusFuerGuid();
  const ghost = $('#ghost')?.checked ?? true;
  const kat = $('#filter-kat')?.value || '';
  for (const [guid, mesh] of MESH) {
    const st = g.get(guid);
    mesh.material.color.set(farbe(st));
    let op = 1;
    if (!st || st.phase === 'geplant') op = S.modus === 'phase' ? .28 : .5;
    if (st && !st.aktiv && ghost) op = .32;
    if (kat && st && st.kategorie !== kat) op = .06;
    mesh.material.opacity = op;
    mesh.material.depthWrite = op > .5;
    mesh.material.emissive?.set(S.sel && st && (st.id === S.sel || st.guid === S.selGuid) ? 0x553300 : 0x000000);
  }
  legende();
}
const ray = new THREE.Raycaster(), maus = new THREE.Vector2();
function treffer(ev) {
  const r = canvas.getBoundingClientRect();
  maus.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(maus, camera);
  const hits = ray.intersectObjects([...MESH.values()], false).filter((h) => h.object.material.opacity > .1);
  return hits[0]?.object;
}
let down = null;
canvas.addEventListener('pointerdown', (e) => down = [e.clientX, e.clientY]);
canvas.addEventListener('pointerup', async (e) => {
  if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
  const o = treffer(e); if (!o) return;
  try { const r = await api('/api/guid/' + o.userData.guid); oeffneAkte(r.id); } catch (err) { toast(err.message, 1); }
});
canvas.addEventListener('pointermove', (e) => {
  const o = treffer(e);
  if (!o) { hover.style.display = 'none'; return; }
  const st = statusFuerGuid().get(o.userData.guid);
  const r = canvas.getBoundingClientRect();
  hover.style.display = 'block';
  hover.style.left = (e.clientX - r.left + 12) + 'px'; hover.style.top = (e.clientY - r.top + 12) + 'px';
  hover.innerHTML = st ? `<b>${esc(st.name)}</b><br>${esc(st.id)} · ${esc((PHASE[st.phase] || [0, st.phase])[1])}${st.info != null ? ' · Info ' + st.info + ' %' : ''}` : 'unbekannt';
});
canvas.addEventListener('pointerleave', () => hover.style.display = 'none');
function zwillingIn(slot) { const el = $(slot); if (!el) return; el.append(canvas, hover); resize(); }

// ====================================================================== Tabs
function zeigeTab(t) {
  S.tab = t;
  $$('#tabs a').forEach((a) => a.classList.toggle('on', a.dataset.tab === t));
  $$('.tab').forEach((s) => s.classList.toggle('on', s.id === 'tab-' + t));
  if (t === 'lebenszyklus') zwillingIn('#slot-lz');
  if (t === 'zwilling') { zwillingIn('#slot-zw'); ladeListe(); }
  if (t === 'modell') renderModell();
  if (t === 'kennung') renderKennung();
  if (t === 'vergleich') renderVergleich();
  if (t === 'db') renderDB();
  history.replaceState(null, '', '#' + t);
}
$$('#tabs a').forEach((a) => a.onclick = () => zeigeTab(a.dataset.tab));
document.addEventListener('click', (e) => { const g = e.target.closest('[data-go]'); if (g) zeigeTab(g.dataset.go); });
$$('.farbmodus').forEach((s) => {
  s.innerHTML = Object.entries(MODI).map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
  s.onchange = () => { S.modus = s.value; $$('.farbmodus').forEach((x) => x.value = s.value); faerben(); };
});

// ====================================================================== Auswahl Kennzeichnung / Datenbank
async function auswahl(feld, wert) {
  const I = S.info || {};
  const neu = { variante: I.variante, db: I.db, [feld]: wert };
  if (neu.variante === I.variante && neu.db === I.db) return;
  const txt = feld === 'db' ? I.dbs[wert].titel : I.varianten[wert].titel;
  if (I.stand > 0 && !confirm(`Auf „${txt}“ umschalten?\n\nDas Modell bleibt, die Simulation beginnt mit der neuen Auswahl von vorn.`)) {
    $('#w-variante').value = I.variante; $('#w-db').value = I.db; return;
  }
  toast('Schalte um auf ' + txt + ' …');
  try { await post('/api/auswahl', neu); location.reload(); }
  catch (e) { toast('Umschalten nicht möglich: ' + (e.message || e), 1); $('#w-variante').value = I.variante; $('#w-db').value = I.db; }
}
$('#w-variante').onchange = (e) => auswahl('variante', e.target.value);
$('#w-db').onchange = (e) => auswahl('db', e.target.value);

// ====================================================================== Info / Übersicht
async function ladeInfo() {
  S.info = await api('/api/info');
  const I = S.info;
  if (!S.qpFertig) {                                   // Einstellungen von der Startseite (?kennung=…&db=…)
    S.qpFertig = true;
    const qp = new URLSearchParams(location.search), wk = qp.get('kennung'), wdb = qp.get('db');
    if (qp.toString()) history.replaceState(null, '', location.pathname + location.hash);
    if ((wk && wk !== I.variante && I.varianten[wk]) || (wdb && wdb !== I.db && I.dbs[wdb])) {
      await post('/api/auswahl', { variante: I.varianten[wk] ? wk : I.variante, db: I.dbs[wdb] ? wdb : I.db }); location.reload(); return;
    }
  }
  $('#untertitel').textContent = `${I.v.kurz} · ${I.d.titel}`;
  document.title = `2 · Datenbank-Vergleich · ${I.v.kurz} · ${I.d.kurz}`;
  $('#badges').innerHTML = `<span class="badge v">${esc(I.v.titel)}</span><span class="badge d">${esc(I.d.titel)}</span>`;
  $('#v-text').textContent = I.v.text;
  $('#v-vgl').innerHTML = 'Umschalten oben rechts: ' + Object.entries(I.varianten).filter(([k]) => k !== I.variante).map(([, v]) => v.titel).join(' · ');
  $('#w-variante').value = I.variante; $('#w-db').value = I.db;
  $('#d-text').textContent = I.d.text;
  $('#d-sys').innerHTML = I.systeme.map((s) => `<span class="chip">${esc(s)}</span>`).join('');
  const m = I.modell || {};
  const mi = `<b>Quelle</b><span>${esc(m.quelle || '–')}</span><b>Schema</b><span>${esc(m.schema || '–')}</span><b>Bauteile</b><span>${m.bauteile ?? '–'}</span><b>Geladen</b><span>${esc(m.geladen || '–')}</span>`;
  $('#m-info').innerHTML = mi; $('#m-info2').innerHTML = mi;
  renderPipeline(); renderSchritte(); renderKPI(); renderMomente(); renderParam();
  const fk = $('#filter-kat'); const alt = fk.value;
  fk.innerHTML = '<option value="">alle Kategorien</option>' + I.kategorien.map((k) => `<option>${esc(k.kategorie)}</option>`).join('');
  fk.value = alt;
}
function renderPipeline() {
  const I = S.info;
  $('#pipeline').innerHTML = I.schritte.map((s, i) => {
    const k = I.kpi[s.k]; const done = I.stand >= i + 1; const run = I.sim.laeuft && I.sim.schritt === s.k;
    return `<div class="step ${done ? 'done' : ''} ${run ? 'run' : ''}"><span class="n">Schritt ${i + 1}</span><b>${esc(s.titel)}</b>
      ${k ? `<div class="k">Kennung gelesen <em>${num(k.identifiziert_pct)} %</em></div><div class="bar"><i style="width:${k.identifiziert_pct || 0}%"></i></div>
      <div class="k">Daten angekommen <em>${num(k.vollstaendig_pct)} %</em></div><div class="bar"><i style="width:${k.vollstaendig_pct || 0}%;background:${infoFarbe(k.vollstaendig_pct)}"></i></div>`
      : `<div class="k">${run ? 'läuft …' : 'noch nicht simuliert'}</div>`}</div>`;
  }).join('');
}
function renderMomente() {
  const k = S.info.kpi;
  const box = (cls, titel, gross, sub) => `<div class="moment ${cls}"><div class="muted small">${titel}</div><div class="big">${gross}</div><div class="small">${sub}</div></div>`;
  $('#momente').innerHTML =
    box('', 'Ende der Bauphase (Übergabe)', k.einbau ? num(k.einbau.gebaeudepass_pct) + ' %' : '–', k.einbau ? `Gebäudepass vollständig · Kennung beim Einbau ${num(k.einbau.identifiziert_pct)} % gelesen` : 'Einbau noch nicht simuliert') +
    box('b', 'Während des Betriebs', k.betrieb ? num(k.betrieb.identifiziert_pct) + ' %' : '–', k.betrieb ? `Kennung bei Wartung lesbar · ${k.betrieb.wartungen} Wartungen, ${k.betrieb.austausch} Austausch` : 'Betrieb noch nicht simuliert') +
    box('c', 'Beim Rückbau', k.rueckbau ? num(k.rueckbau.vollstaendig_pct) + ' %' : '–', k.rueckbau ? `der nötigen Daten verfügbar · Wiederverwendung ${num(k.rueckbau.wiederverwendung_pct)} % der Masse` : 'Rückbau noch nicht simuliert');
}
function renderSchritte() {
  const I = S.info;
  $('#schritte').innerHTML = I.schritte.map((s, i) => {
    const done = I.stand >= i + 1, run = I.sim.laeuft && I.sim.schritt === s.k, moeglich = !I.sim.laeuft && I.stand >= i;
    return `<div class="sch ${done ? 'done' : ''} ${run ? 'run' : ''}"><span class="nr">${i + 1}</span>
      <div><b>${esc(s.titel)}</b><small>${esc(SCHRITT_TXT[s.k])}</small></div>
      <button class="btn sm" data-sim="${s.k}" ${moeglich ? '' : 'disabled'} title="${moeglich ? '' : 'erst vorherige Schritte simulieren'}">${done ? '↻' : '▶'} einzeln</button></div>`;
  }).join('');
  $$('[data-sim]').forEach((b) => b.onclick = () => starte(b.dataset.sim));
  $('#tempo').value = I.param.tempo;
}
function renderParam() {
  const p = S.info.param;
  $('#p-jahre').value = p.betrieb_jahre; $('#p-netz').value = p.netz_baustelle; $('#p-db').checked = !!p.db_beim_rueckbau;
  $('#p-zmin').value = p.zustand_min; $('#p-seed').value = p.seed;
  const sel = p.rueckbau_kategorien;
  $('#p-kats').innerHTML = S.info.kategorien.map((k) => `<label class="chk"><input type="checkbox" value="${esc(k.kategorie)}" ${!sel || sel.includes(k.kategorie) ? 'checked' : ''}>
    ${esc(k.kategorie)} <span class="muted">(${k.anzahl})</span></label>`).join('');
}
async function speichereParam() {
  const kats = $$('#p-kats input').filter((i) => i.checked).map((i) => i.value);
  await post('/api/param', {
    betrieb_jahre: +$('#p-jahre').value, netz_baustelle: +$('#p-netz').value, db_beim_rueckbau: $('#p-db').checked,
    zustand_min: +$('#p-zmin').value, seed: +$('#p-seed').value, tempo: $('#tempo').value,
    rueckbau_kategorien: kats.length === S.info.kategorien.length ? null : kats,
  });
}
$('#btn-param').onclick = async () => { await speichereParam(); toast('Annahmen gespeichert – wirken ab dem nächsten simulierten Schritt'); ladeInfo(); };
$('#tempo').onchange = () => post('/api/param', { tempo: $('#tempo').value });
async function starte(schritt) {
  try {
    await speichereParam();
    await post('/api/sim/' + schritt);
    if (S.tab !== 'lebenszyklus') zeigeTab('lebenszyklus');
    await ladeInfo();
  } catch (e) { toast(e.message, 1); }
}
$('#btn-gesamt').onclick = () => starte('gesamt');
$('#btn-gesamt-start').onclick = () => starte('gesamt');
$('#btn-stopp').onclick = () => post('/api/sim-stopp').then(() => toast('wird gestoppt …'));

function renderKPI() {
  const I = S.info;
  const zeilen = I.schritte.map((s) => {
    const k = I.kpi[s.k];
    if (!k) return `<tr><td>${esc(s.titel)}</td><td colspan="6" class="muted">noch nicht simuliert</td></tr>`;
    let extra = '';
    if (s.k === 'produktion') extra = `${num(k.masse_t, 1)} t · ${num(k.co2_t, 1)} t CO₂e`;
    if (s.k === 'einbau') extra = `Gebäudepass ${num(k.gebaeudepass_pct)} %`;
    if (s.k === 'betrieb') extra = `${k.wartungen} Wartungen · ${k.schaeden} Schäden · ${k.austausch} Austausch`;
    if (s.k === 'rueckbau') extra = Object.entries(k.verwertung_kg || {}).map(([a, b]) => `${a} ${num(b / 1000, 1)} t`).join(' · ') + (Object.keys(k.hinderungsgruende || {}).length ? '<br><span class="muted">Hindernisse: ' + Object.entries(k.hinderungsgruende).map(([a, b]) => `${esc(a)} (${b})`).join(', ') + '</span>' : '');
    if (s.k === 'wiederverwendung') extra = `${k.zweites_leben} Bauteile im 2. Leben · ${num(k.co2_eingespart_t, 2)} t CO₂e eingespart`;
    return `<tr><td><b>${esc(s.titel)}</b></td><td class="num">${k.lesungen}</td><td class="num">${num(k.identifiziert_pct, 1)} %</td>
      <td><div class="vgl-cell"><span>${num(k.vollstaendig_pct, 1)} %</span><div class="bar"><i style="width:${k.vollstaendig_pct}%;background:${infoFarbe(k.vollstaendig_pct)}"></i></div></div></td>
      <td class="num">${num(k.aufwand_h, 1)} h</td><td>${Object.entries(k.quellen).map(([q, n]) => `<span class="pill ${q === 'Datenbank' ? 'ok' : q.startsWith('Code') ? 'mid' : q === 'keine' || q.startsWith('nur') ? 'no' : ''}">${esc(q)} ${n}</span>`).join('')}</td>
      <td class="small">${extra}</td></tr>`;
  }).join('');
  $('#kpi-tab').innerHTML = `<table class="t"><tr><th>Schritt</th><th class="num">Lesungen</th><th class="num">Kennung gelesen</th><th>Benötigte Daten angekommen</th>
    <th class="num">Aufwand Identifikation</th><th>Datenquelle beim Empfänger</th><th>Ergebnis</th></tr>${zeilen}</table>`;
}

// ====================================================================== Live (SSE aus der Datenbank)
function ticker(evs) {
  const ul = $('#ticker');
  for (const e of evs) {
    const li = document.createElement('li');
    li.innerHTML = `<span>${dat(e.zeit)}</span><a data-akte="${esc(e.bauteil_id)}">${esc(e.bauteil_id)}</a><span><b>${esc(e.typ)}</b> ${esc(e.text || e.daten?.text || '')}</span>`;
    ul.prepend(li);
  }
  while (ul.children.length > 120) ul.lastChild.remove();
}
document.addEventListener('click', (e) => { const a = e.target.closest('[data-akte]'); if (a) oeffneAkte(a.dataset.akte); });
function liveSetzen(list, ersetzen) {
  if (ersetzen) S.live.clear();
  for (const st of list || []) S.live.set(st.id, st);
  faerben();
}
let infoTimer = null;
function infoBald() { clearTimeout(infoTimer); infoTimer = setTimeout(ladeInfo, 400); }
function verbinde() {
  const es = new EventSource('/api/stream');
  es.onopen = () => $('#livebadge').classList.add('ok');
  es.onerror = () => $('#livebadge').classList.remove('ok');
  es.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.typ === 'schritt') { liveSetzen(d.bauteile, true); $('#lz-titel').textContent = 'Live: ' + d.titel; infoBald(); }
    if (d.typ === 'fortschritt') { liveSetzen(d.bauteile); ticker(d.ereignisse || []); $('#lz-zeit').textContent = `Simulationszeit ${dat(d.simzeit)} – ${d.text}`; }
    if (d.typ === 'fertig') { toast(`${d.titel} fertig – Daten angekommen: ${num(d.kpi.vollstaendig_pct, 1)} %`); infoBald(); }
    if (d.typ === 'ende') { $('#lz-titel').textContent = 'Live-Zwilling'; infoBald(); if (S.tab === 'zwilling') ladeListe(); if (S.sel) oeffneAkte(S.sel, true); }
    if (d.typ === 'modell') { ladeGeometrie(); ladeLive(); infoBald(); $('#ticker').innerHTML = ''; }
    if (d.typ === 'fehler') toast('Fehler: ' + d.text, 1);
    if (d.typ === 'auswahl' && S.info && (d.variante !== S.info.variante || d.db !== S.info.db)) location.reload();
    if (d.typ === 'abbruch') toast('Simulation gestoppt');
  };
}
async function ladeLive() { liveSetzen(await api('/api/live'), true); }

// ====================================================================== Modell & Bedarf
async function renderModell() {
  $('#kat-tab').innerHTML = `<tr><th>Kategorie</th><th class="num">Anzahl</th><th class="num">Masse</th><th>Wiederverwendung</th><th>Verbindung</th><th>nach Einbau</th></tr>` +
    S.info.kategorien.map((k) => `<tr><td>${esc(k.kategorie)}</td><td class="num">${k.anzahl}</td><td class="num">${num(k.masse_kg / 1000, 2)} t</td>
      <td><span class="pill ${k.potenzial === 'hoch' ? 'ok' : k.potenzial === 'mittel' ? 'mid' : 'no'}">${k.potenzial}</span></td>
      <td>${esc(k.verbindung)} ${k.loesbar ? '' : '<span class="pill no">nicht lösbar</span>'}</td><td>${k.verdeckt ? 'verdeckt' : 'sichtbar'}</td></tr>`).join('');
  const b = await api('/api/bedarf');
  $('#bedarf').innerHTML = `<table class="t"><tr><th>Werk</th><th>Kategorie</th><th class="num">Bauteile</th><th class="num">Volumen</th><th class="num">Masse</th>
    <th class="num">CO₂e</th><th>Bedarf ab</th><th>bis</th><th>Material / Besonderheit</th></tr>` + b.map((g, i) => `
    <tr><td><b>${esc(g.werk)}</b></td><td>${esc(g.kategorie)}</td><td class="num">${g.anzahl}</td><td class="num">${num(g.volumen_m3, 2)} m³</td>
      <td class="num">${num(g.masse_kg / 1000, 2)} t</td><td class="num">${num(g.co2_kg / 1000, 2)} t</td><td>${dat(g.termin_frueh)}</td><td>${dat(g.termin_spaet)}</td>
      <td class="small">${esc(g.materialien.join(', '))}${g.ziegel_stk ? `<br><b>${num(g.ziegel_stk)} Planziegel</b> + ${num(g.duennbettmoertel_kg)} kg Dünnbettmörtel` : ''}
      <details><summary class="muted">${g.positionen.length} Positionen</summary>${g.positionen.map((p) => `<div><a data-akte="${p.id}">${p.id}</a> ${esc(p.name)} – ${num(p.volumen_m3, 3)} m³, Termin ${dat(p.termin)}${p.ziegel_stk ? `, ${p.ziegel_stk} Ziegel` : ''}</div>`).join('')}</details></td></tr>`).join('') + '</table>';
}
const drop = $('#drop');
drop.onclick = () => $('#ifc').click();
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); if (e.dataTransfer.files[0]) hochladen(e.dataTransfer.files[0]); };
$('#ifc').onchange = (e) => e.target.files[0] && hochladen(e.target.files[0]);
async function hochladen(file) {
  const fd = new FormData(); fd.append('datei', file);
  $('#upl-status').textContent = `${file.name} wird gelesen …`;
  try {
    const m = await api('/api/modell/upload', { method: 'POST', body: fd });
    $('#upl-status').textContent = `${m.bauteile} Bauteile aus ${file.name} (${m.dauer_s} s)`;
    await nachModell();
  } catch (e) { $('#upl-status').textContent = ''; toast(e.message, 1); }
}
$('#btn-demo').onclick = async () => {
  try { $('#upl-status').textContent = 'Demo-Haus wird erzeugt …'; const m = await post('/api/modell/demo'); $('#upl-status').textContent = `Demo-Haus: ${m.bauteile} Bauteile`; await nachModell(); }
  catch (e) { toast(e.message, 1); }
};
async function nachModell() { await ladeInfo(); await ladeGeometrie(); await ladeLive(); renderModell(); }

// ====================================================================== Bauteilliste
async function ladeListe() {
  S.bauteile = await api('/api/bauteile');
  const q = ($('#suche').value || '').toLowerCase(), kat = $('#filter-kat').value;
  const l = S.bauteile.filter((b) => (!kat || b.kategorie === kat) && (!q || [b.id, b.name, b.kennung].join(' ').toLowerCase().includes(q)));
  $('#bt-n').textContent = `(${l.length})`;
  $('#bt-liste').innerHTML = l.map((b) => `<li data-akte="${esc(b.id)}"><i style="background:${farbe(S.live.get(b.id))}"></i>${esc(b.name)}<small>${esc(b.id)}</small></li>`).join('');
}
$('#suche').oninput = ladeListe;
$('#filter-kat').onchange = () => { faerben(); ladeListe(); };
$('#ghost').onchange = faerben;

// ====================================================================== Bauteilakte (Klick im Zwilling)
function dl(obj) {
  return '<div class="dl">' + Object.entries(obj || {}).filter(([, v]) => v !== null && v !== undefined && v !== '').map(([k, v]) =>
    `<b>${esc(k)}</b><span>${Array.isArray(v) ? esc(v.join(' · ')) : typeof v === 'object' ? esc(JSON.stringify(v)) : esc(v)}</span>`).join('') + '</div>';
}
const EV_FARBE = { produktion: '#8e86d6', logistik: '#4a90d9', einbau: '#2f9e78', betrieb: '#6aa84f', rueckbau: '#d98c3a', wiederverwendung: '#e0a526' };
async function oeffneAkte(id, still) {
  let r;
  try { r = await api('/api/bauteil/' + encodeURIComponent(id)); } catch (e) { if (!still) toast(e.message, 1); return; }
  const b = r.bauteil;
  S.sel = b.id; S.selGuid = b.guid; faerben();
  $('#akte-titel').textContent = b.name;
  const k = b.kennung || {};
  const info = b.info || {};
  const reihe = S.info.schritte.map((s) => s.k);
  let h = `<div class="row"><span class="pill">${esc(b.id)}</span><span class="pill">${esc(b.kategorie)}</span>
    <span class="pill" style="background:${(PHASE[b.phase] || PHASE.geplant)[0]}33">${esc((PHASE[b.phase] || [0, b.phase])[1])}</span>
    ${b.lebenszyklus === 2 ? '<span class="pill mid">2. Lebenszyklus</span>' : ''}<span class="muted small">${esc(b.status || '')}</span></div>`;
  h += `<div class="row">${b.vorgaenger ? `<button class="btn sm" data-akte="${esc(b.vorgaenger)}">← Vorgänger ${esc(b.vorgaenger)}</button>` : ''}
    ${b.nachfolger ? `<button class="btn sm" data-akte="${esc(b.nachfolger)}">Nachfolger ${esc(b.nachfolger)} →</button>` : ''}
    <a class="btn sm" href="/api/export/bauteil/${encodeURIComponent(b.id)}.json">Bauteilakte JSON</a>
    <button class="btn sm" id="akte-kenn">in Kennzeichnung öffnen</button></div>`;
  h += `<div class="sec">Kennzeichnung</div>`;
  if (k.code) {
    h += `<div class="kbild">${r.bild ? `<div class="${r.bild.art === 'qr' ? 'qr' : ''}" style="${r.bild.art === 'qr' ? '' : 'width:260px'}">${r.bild.svg}</div>` : ''}
      <div>${dl({ Code: k.code, Träger: k.traeger, Version: k.version, Gedruckt: dat(k.gedruckt), 'Inhalt (Bytes)': r.bild?.bytes, Adresse: k.url })}</div></div>`;
    if (r.kennungen.length > 1) h += `<div class="small">Etiketten-Historie: ${r.kennungen.map((x) => `<span class="pill ${x.gueltig ? 'ok' : 'no'}">${esc(x.code)}</span>`).join('')}</div>`;
  } else h += '<p class="muted small">Noch keine Kennzeichnung – wird in der Produktion angebracht.</p>';
  h += `<div class="sec">Stammdaten (aus IFC)</div>` + dl({
    'IFC-Klasse': b.ifc_klasse, GUID: b.guid, Material: b.material, Masse: num(b.masse_kg, 1) + ' kg', Volumen: num(b.volumen_m3, 3) + ' m³',
    Abmessungen: (b.abmessungen_m || []).map((x) => num(x, 2)).join(' × ') + ' m', Geschoss: b.geschoss, Zustand: (b.zustand ?? 100) + ' %',
  });
  if (b.plan) h += `<div class="sec">Plan / Bedarf</div>` + dl({ Reihenfolge: b.plan.reihenfolge, Gewerk: b.plan.gewerk, 'Soll-Einbau': dat(b.plan.soll_einbau), Bedarfstermin: dat(b.plan.bedarf_termin), Werk: b.plan.werk });
  h += `<div class="sec">Informationsweitergabe je Schritt</div>`;
  const inf = reihe.filter((s) => info[s]);
  h += inf.length ? `<table class="t"><tr><th>Schritt</th><th>Kennung</th><th>Quelle</th><th class="num">Daten</th></tr>` + inf.map((s) => {
    const i = info[s];
    return `<tr><td>${esc(S.info.schritte.find((x) => x.k === s).titel)}</td><td><span class="pill ${i.gelesen ? 'ok' : 'no'}">${esc(i.methode)}</span></td>
      <td>${esc(i.quelle)}</td><td class="num"><b style="color:${infoFarbe(i.vollstaendig)}">${i.vollstaendig} %</b></td></tr>
      ${i.fehlend?.length ? `<tr><td></td><td colspan="3" class="small muted">fehlt: ${i.fehlend.map((f) => FELD[f] || f).join(', ')}</td></tr>` : ''}`;
  }).join('') + '</table>' : '<p class="muted small">Noch keine Übergaben.</p>';
  for (const s of reihe) if (b.daten?.[s]) h += `<div class="sec">${esc(S.info.schritte.find((x) => x.k === s).titel)}</div>` + dl(b.daten[s]);
  h += `<div class="sec">Kreislauf-Graph (${esc(S.info.systeme.find((x) => x.startsWith('Neo4j')) ? 'Neo4j' : 'PostgreSQL rekursiv')})</div>` + graphSvg(r.graph, b.id);
  const evs = [...(r.vorgaenger_ereignisse || []), ...r.ereignisse];
  h += `<div class="sec">Lebenslauf – ${evs.length} Ereignisse (Hash-Kette)</div><ul class="tl">` + evs.map((e) =>
    `<li style="--c:${EV_FARBE[e.schritt] || '#aaa'}"><span class="z">${dat(e.zeit)}</span> <b>${esc(e.typ)}</b>${e.bauteil_id !== b.id ? ` <span class="pill">${esc(e.bauteil_id)}</span>` : ''}<br>${esc(e.daten?.text || '')}
      <br><span class="muted">${esc(e.daten?.akteur || '')} · #${e.seq} · ${esc((e.hash || '').slice(0, 10))}…</span></li>`).join('') + '</ul>';
  if (b.ifc_psets && Object.keys(b.ifc_psets).length) h += `<div class="sec">Property Sets aus der IFC</div>` + Object.entries(b.ifc_psets).map(([n, p]) => `<b class="small">${esc(n)}</b>` + dl(p)).join('');
  $('#akte-inhalt').innerHTML = h;
  $('#akte').classList.add('on');
  $('#akte-kenn').onclick = () => { $('#akte').classList.remove('on'); zeigeTab('kennung'); $('#k-bauteil').value = b.id; zeigeKennung(); };
}
$('#akte-zu').onclick = () => { $('#akte').classList.remove('on'); S.sel = null; faerben(); };
const GF = { Bauteil: '#2f9e78', Werk: '#8e86d6', Lieferung: '#4a90d9', Projekt: '#22221f', Material: '#a0703c' };
function graphSvg(g, mitte) {
  if (!g || !g.knoten?.length) return '<p class="muted small">keine Beziehungen</p>';
  const W = 480, H = 260, pos = {};
  const andere = g.knoten.filter((k) => k.id !== mitte);
  pos[mitte] = [W / 2, H / 2];
  andere.forEach((k, i) => { const a = (i / andere.length) * Math.PI * 2 - Math.PI / 2; pos[k.id] = [W / 2 + Math.cos(a) * 190, H / 2 + Math.sin(a) * 100]; });
  const typ = Object.fromEntries(g.knoten.map((k) => [k.id, k]));
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="background:#fbfaf6;border-radius:8px">`;
  for (const e of g.kanten) {
    const a = pos[e.von], b = pos[e.nach]; if (!a || !b) continue;
    s += `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="#c9c2b3"/><text x="${(a[0] + b[0]) / 2}" y="${(a[1] + b[1]) / 2 - 3}" font-size="8" fill="#8a857a" text-anchor="middle">${esc(e.rel)}</text>`;
  }
  for (const [id, [x, y]] of Object.entries(pos)) {
    const k = typ[id] || { typ: 'Bauteil', name: id };
    const lab = (k.name || id).slice(0, 26);
    s += `<g ${k.typ === 'Bauteil' ? `data-akte="${esc(id)}" style="cursor:pointer"` : ''}><circle cx="${x}" cy="${y}" r="${id === mitte ? 9 : 6}" fill="${GF[k.typ] || '#999'}"/>
      <text x="${x}" y="${y + 18}" font-size="9" text-anchor="middle" fill="#22221f">${esc(lab)}</text><text x="${x}" y="${y + 28}" font-size="8" text-anchor="middle" fill="#8a857a">${esc(k.typ)}${k.typ === 'Bauteil' ? ' ' + esc(id) : ''}</text></g>`;
  }
  return s + '</svg>';
}

// ====================================================================== Kennzeichnung & Scan
async function renderKennung() {
  const I = S.info;
  $('#k-titel').textContent = 'Kennzeichnung: ' + I.v.titel;
  $('#k-text').textContent = I.v.text;
  $('#btn-scan').textContent = I.variante === 'fest' ? '📷 Kamera-Scan (Handy)' : '✎ Lesestift-Ansicht (Handy)';
  $('#pc-card').style.display = (I.variante === 'punktcode' || I.variante === 'punktoffline') ? '' : 'none';
  if (!S.bauteile.length) S.bauteile = await api('/api/bauteile');
  const sel = $('#k-bauteil'), alt = sel.value;
  sel.innerHTML = S.bauteile.map((b) => `<option value="${esc(b.id)}">${esc(b.id)} – ${esc(b.name)}</option>`).join('');
  if (alt) sel.value = alt;
  $('#u-schritt').innerHTML = I.schritte.map((s) => `<option value="${s.k}">an: ${esc(s.titel)}</option>`).join('');
  $('#u-schritt').value = 'rueckbau';
  $('#lese-tab').innerHTML = `<table class="t"><tr><th>Kontext</th><th class="num">QR dauerhaft</th><th class="num">TipToi online</th><th class="num">TipToi offline</th></tr>
    <tr><td>Werk</td><td class="num">99,5 %</td><td class="num">98,5 %</td><td class="num">98,5 %</td></tr>
    <tr><td>Transport / Verladen</td><td class="num">98 %</td><td class="num">97,5 %</td><td class="num">97,5 %</td></tr>
    <tr><td>Baustelle (Wareneingang, Einbau)</td><td class="num">96 %</td><td class="num">97 %</td><td class="num">97 %</td></tr>
    <tr><td>Betrieb – sichtbares Bauteil</td><td class="num">93 % · e<sup>−Alter/60</sup></td><td class="num">96 % · e<sup>−Alter/300</sup></td><td class="num">96 % · e<sup>−Alter/300</sup></td></tr>
    <tr><td>Betrieb – verdecktes Bauteil (unter Putz/Dämmung)</td><td class="num">0 %</td><td class="num">0 %</td><td class="num">0 %</td></tr>
    <tr><td>Rückbau (freigelegt)</td><td class="num">80 % · Alterung, verdeckt × 0,5</td><td class="num">95 % · e<sup>−Alter/300</sup></td><td class="num">95 % · e<sup>−Alter/300</sup></td></tr>
    <tr class="hl"><td>Wenn gelesen, aber Datenbank weg</td><td>nur ID + Kategorie (GTIN)</td><td>nur ID + Zone</td><td>Kerndaten aller gedruckten Zonen</td></tr>
    <tr class="hl"><td>Wenn nicht lesbar</td><td colspan="3">Zuordnung manuell über das Modell (240 s, exemplarbezogene Daten wie Charge/Prüfung/Schäden nicht sicher) – ohne DB: Sichtprüfung/Probe (900 s)</td></tr></table>`;
  zeigeKennung();
}
$('#k-bauteil').onchange = () => zeigeKennung();
$('#u-schritt').onchange = () => uebergabeTest();
$$('[name=u-on]').forEach((r) => r.onchange = uebergabeTest);
async function zeigeKennung() {
  const id = $('#k-bauteil').value; if (!id) return;
  const r = await api('/api/bauteil/' + encodeURIComponent(id));
  const k = r.bauteil.kennung || {};
  if (!k.code) { $('#k-bild').innerHTML = '<p class="muted">Noch keine Kennzeichnung – zuerst »Produktion« simulieren.</p>'; $('#k-hist').innerHTML = ''; $('#pc-svg').innerHTML = ''; uebergabeTest(); return; }
  if (r.bild.art === 'qr') {
    $('#k-bild').innerHTML = `<div class="qr">${r.bild.svg}</div><div>${dl({ Code: k.code, Version: k.version, 'QR-Version': r.bild.qr_version, 'Inhalt': r.bild.bytes + ' Byte', Adresse: k.url })}
      <p class="small"><a href="${esc(k.url.replace(/^https?:\/\/[^/]+/, ''))}" target="_blank">Adresse öffnen (wie Handy-Scan) ↗</a></p></div>`;
  } else {
    const off = r.bild.art === 'punktoffline';
    $('#k-bild').innerHTML = `<div style="width:260px;flex:none"><div style="opacity:.22">${r.bild.svg}</div><div class="small muted">so (kaum sichtbar) auf der Oberfläche – vergrößert unten im Lesestift</div></div>
      <div>${dl({ Code: k.code, Träger: k.traeger, Zonen: r.bild.zonen, Inhalt: off ? `${r.bild.bytes} / ${r.bild.kapazitaet} Byte Kerndaten${r.bild.voll ? ' · Raster voll' : ''}` : '72 bit je 6×6-Kachel: Sync, Bauteil-Nr. (32 bit), Zone (8 bit), CRC-16' })}
      ${off ? `<div class="sec">Gedruckte Zonen – ohne Datenbank lesbar</div><ol class="small zonen-off">${(r.bild.zonen_gedruckt || []).map((z) => `<li><b>${esc(S.info.schritte.find((x) => x.k === z.schritt)?.titel || z.schritt)}</b> (${dat(z.zeit)}, ${z.bytes} B): ${esc(Object.entries(z.daten).map(([kk, vv]) => kk + ': ' + (typeof vv === 'object' ? JSON.stringify(vv) : vv)).join(' · '))}</li>`).join('')}</ol>` : ''}</div>`;
    $('#pc-svg').innerHTML = r.bild.svg;
    $('#pc-svg svg').onclick = lesestift;
    $('#pc-res').innerHTML = '<p class="muted">In das Raster klicken …</p>';
  }
  $('#k-hist').innerHTML = r.kennungen.length ? `<div class="sec">Kennungen in der Datenbank</div><table class="t"><tr><th>Code</th><th>Version</th><th>Status</th></tr>` +
    r.kennungen.map((x) => `<tr><td>${esc(x.code)}</td><td>${x.version}</td><td><span class="pill ${x.gueltig ? 'ok' : 'no'}">${x.gueltig ? 'gültig' : 'veraltet'}</span></td></tr>`).join('') + '</table>' : '';
  uebergabeTest();
}
async function uebergabeTest() {
  const id = $('#k-bauteil').value; if (!id) return;
  const online = $('[name=u-on]:checked').value === '1';
  const r = await post('/api/uebergabe', { bauteil_id: id, schritt: $('#u-schritt').value, online });
  $('#u-res').innerHTML = `<p>Quelle: <b>${esc(r.quelle)}</b> · angekommen: <b style="color:${infoFarbe(r.vollstaendig)}">${r.vollstaendig} %</b> der bisher erfassten, benötigten Daten</p>
    <table class="t"><tr><th>benötigt</th><th></th><th>Wert</th></tr>` + (r.felder.length ? r.felder.map((f) => `<tr><td>${esc(FELD[f.feld] || f.feld)}</td>
    <td><span class="pill ${f.vorhanden ? 'ok' : 'no'}">${f.vorhanden ? 'da' : 'fehlt'}</span></td><td class="small">${f.vorhanden ? esc(typeof f.wert === 'object' ? JSON.stringify(f.wert) : f.wert) : ''}</td></tr>`).join('')
    : '<tr><td colspan="3" class="muted">Für diesen Schritt liegen noch keine Daten vor – erst bis dahin simulieren.</td></tr>') + '</table>';
}
async function lesestift(ev) {
  const svg = ev.currentTarget, vb = svg.viewBox.baseVal, r = svg.getBoundingClientRect();
  const z = +svg.dataset.zelle;
  const x = (ev.clientX - r.left) / r.width * vb.width / z, y = (ev.clientY - r.top) / r.height * vb.height / z;
  if (y > 12) return;
  const res = await post('/api/punktcode/lesen', { bauteil_id: $('#k-bauteil').value, x, y, verlust: +$('#pc-verlust').value, rauschen: +$('#pc-rauschen').value });
  const c = document.createElement('canvas'); c.width = 170; c.height = 170;
  const g = c.getContext('2d'); g.fillStyle = '#3d3d3a';
  for (const [px, py] of res.kamera) { g.beginPath(); g.arc(85 + px * 15 - 75 + 0, 85 + py * 15 - 75, 2.2, 0, 7); g.fill(); }
  $('#pc-res').innerHTML = `<div class="row"><div></div><div class="small">Kamerabild: ${res.punkte} Punkte, gedreht um ${res.drehung_echt * 90}°<br>
    Decoder: ${res.versuche} Versuche, ${res.ms} ms</div></div>` + (res.ok
    ? `<p><span class="pill ok">erkannt</span> <b>${esc(res.code)}</b> → <a data-akte="${esc(res.bauteil_id)}">${esc(res.bauteil_id)}</a><br>Zone ${res.zone}: <b>${esc(res.zone_name)}</b>${res.offline ? ' <span class="pill ok">Kerndaten aus dem Raster (offline)</span>' : ''}</p>${dl(res.zone_info)}`
    : '<p><span class="pill no">nicht lesbar</span> Stift leicht verschieben (Zonengrenze oder zu viel Schmutz)</p>');
  $('#pc-res .row div').replaceWith(c);
}

// ====================================================================== Vergleich
async function renderVergleich(neu) {
  $('#vgl').innerHTML = '<p class="muted">rechne …</p>';
  if (neu) await post('/api/param', {});
  const v = await api('/api/vergleich');
  const cols = Object.values(v);
  const name = { fest: 'QR dauerhaft', punktcode: 'TipToi online', punktoffline: 'TipToi offline' };
  const kopf = cols.map((c) => `<th class="${c.variante === S.info.variante ? 'hl' : ''}">${name[c.variante]}<br><span class="muted small">${c.db_beim_rueckbau ? 'DB beim Rückbau da' : 'DB beim Rückbau weg'}</span></th>`).join('');
  const zelle = (p, c) => `<td class="${c.variante === S.info.variante ? 'hl' : ''}"><div class="vgl-cell"><span>${p == null ? '–' : num(p, 0) + ' %'}</span>${p == null ? '' : `<div class="bar"><i style="width:${p}%;background:${infoFarbe(p)}"></i></div>`}</div></td>`;
  let h = `<table class="t"><tr><th>Schritt</th><th></th>${kopf}</tr>`;
  for (const s of S.info.schritte) {
    h += `<tr><td rowspan="2"><b>${esc(s.titel)}</b></td><td class="small muted">Kennung gelesen</td>${cols.map((c) => zelle(c.kpis[s.k].identifiziert_pct, c)).join('')}</tr>`;
    h += `<tr><td class="small muted">Daten angekommen</td>${cols.map((c) => zelle(c.kpis[s.k].vollstaendig_pct, c)).join('')}</tr>`;
  }
  const sum = (c) => Object.values(c.kpis).reduce((a, k) => a + (k.aufwand_h || 0), 0);
  h += `<tr><td colspan="2"><b>Gebäudepass bei Übergabe</b></td>${cols.map((c) => zelle(c.kpis.einbau.gebaeudepass_pct, c)).join('')}</tr>`;
  h += `<tr><td colspan="2"><b>Wiederverwendung (Masse)</b></td>${cols.map((c) => zelle(c.kpis.rueckbau.wiederverwendung_pct, c)).join('')}</tr>`;
  h += `<tr><td colspan="2"><b>Bauteile im 2. Leben</b></td>${cols.map((c) => `<td class="num ${c.variante === S.info.variante ? 'hl' : ''}">${c.kpis.wiederverwendung.zweites_leben ?? 0}</td>`).join('')}</tr>`;
  h += `<tr><td colspan="2"><b>Aufwand Identifikation gesamt</b></td>${cols.map((c) => `<td class="num ${c.variante === S.info.variante ? 'hl' : ''}">${num(sum(c), 1)} h</td>`).join('')}</tr>`;
  h += `<tr><td colspan="2"><b>Kennungen erzeugt (Etiketten/Codes)</b></td>${cols.map((c) => `<td class="num ${c.variante === S.info.variante ? 'hl' : ''}">${c.etiketten}</td>`).join('')}</tr>`;
  $('#vgl').innerHTML = h + '</table>';
}
$('#btn-vgl').onclick = () => renderVergleich(true);

// ====================================================================== Datenbank
async function renderDB() {
  const r = await api('/api/db/statistik');
  $('#db-sys').innerHTML = r.systeme.map((s) => `<div class="card"><div class="row between"><b>${esc(s.system)}</b><span class="pill ${s.ok ? 'ok' : 'no'}">${s.ok ? 'verbunden' : 'nicht erreichbar'}</span></div>
    ${dl({ Version: s.version, Datenbank: s.datenbank, Rolle: s.rolle, Größe: s.bytes ? num(s.bytes / 1024, 0) + ' KB' : null, Fehler: s.fehler })}
    ${s.objekte ? `<table class="t">${Object.entries(s.objekte).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${num(v.eintraege)}</td></tr>`).join('')}</table>` : ''}</div>`).join('');
  $('#db-kette').innerHTML = `<p>Hash-Kette der Ereignisse: <span class="pill ${r.kette.ok ? 'ok' : 'no'}">${r.kette.ok ? 'unverändert' : 'manipuliert bei #' + r.kette.fehler_bei}</span> ${r.kette.geprueft} Ereignisse geprüft (SHA-256, jedes Ereignis enthält den Hash des vorigen).</p>`;
  $('#db-matrix').innerHTML = `<table class="t"><tr><th></th><th>Version 1: PostgreSQL</th><th>Version 2: MongoDB + Neo4j + Redis</th></tr>
    <tr><td>Bauteilakte (wechselnde Felder je Schritt)</td><td>JSONB-Spalte + GIN-Index – flexibel und trotzdem SQL</td><td>MongoDB-Dokument – natürliches Format, schema-frei</td></tr>
    <tr><td>Ereignisse / Lebenslauf</td><td>Tabelle, append-only, Transaktionen (ACID), Hash-Kette</td><td>MongoDB-Collection, Hash-Kette; Zähler per findAndModify</td></tr>
    <tr><td>Kreislauf (Ersetzt durch, Wiederverwendet als, Recycelt zu)</td><td>Kanten-Tabelle + rekursives CTE – geht, wird bei Tiefe/Größe zäh</td><td>Neo4j: Pfadabfragen in Cypher, Graph als natives Modell</td></tr>
    <tr><td>Live-Zustand / Benachrichtigung</td><td>LISTEN/NOTIFY (max. 8 kB je Nachricht)</td><td>Redis Hash + Pub/Sub – sehr schnell, im Speicher</td></tr>
    <tr><td>Scan-Auflösung (Kennung → Bauteil)</td><td>Primärschlüssel-Lookup</td><td>Redis HGET (Cache) + MongoDB als Sicherung</td></tr>
    <tr><td>Konsistenz</td><td>eine Transaktion über alles</td><td>je System getrennt – Abgleich nötig (eventual consistency)</td></tr>
    <tr><td>Betrieb / Langzeit (50+ Jahre)</td><td>1 Dienst, Standard-Backup, SQL-Export lange lesbar</td><td>3 Dienste, 3 Backups, 3 Versionsstände – höherer Aufwand</td></tr>
    <tr><td>Empfehlung</td><td><b>Prototyp, kleine/mittlere Projekte, Archiv</b></td><td><b>Plattform mit vielen Projekten, Graph-Analysen, Echtzeit</b></td></tr></table>`;
}
$('#btn-db').onclick = renderDB;
$('#btn-bench').onclick = async () => {
  $('#db-bench').innerHTML = '<p class="muted">misst …</p>';
  const r = await api('/api/db/benchmark');
  $('#db-bench').innerHTML = `<p class="small muted">Beispiel-Bauteil ${esc(r.bauteil)}, Kennung ${esc(r.code)} – je Abfrage 15 Durchläufe inkl. Netzwerk und Treiber.</p>
    <table class="t"><tr><th>Abfrage</th><th>System</th><th class="num">Ø ms</th><th class="num">Treffer</th><th>Abfrage</th></tr>` +
    r.abfragen.map((a) => `<tr><td>${esc(a.titel)}</td><td><span class="chip">${esc(a.system)}</span></td><td class="num">${num(a.ms, 2)}</td><td class="num">${a.treffer}</td>
      <td><code class="small" style="white-space:pre-wrap">${esc(a.abfrage)}</code></td></tr>`).join('') + '</table>';
};

// ====================================================================== Start
(async () => {
  try { await ladeInfo(); } catch (e) { toast('Server nicht erreichbar: ' + e.message, 1); return; }
  await ladeGeometrie();
  await ladeLive();
  try { ticker(await api('/api/ereignisse?limit=40')); } catch (_) { }
  verbinde();
  zeigeTab((location.hash || '#start').slice(1));
})();
