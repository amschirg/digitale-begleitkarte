// Kreislauf-Begleitkarte – Oberfläche (Tabs, Live-Zwilling, Bauteilakte, Kennzeichnung, Vergleich, Datenbank)
import * as THREE from 'three';
import { OrbitControls } from '/static/vendor/OrbitControls.js';
import { renderVN } from '/static/vornach.js?v=7a';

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
    const sel = S.sel && st && (st.id === S.sel || st.guid === S.selGuid);
    const gl = st && S.gleich?.has(st.id);
    mesh.material.emissive?.set(sel ? 0x664400 : gl ? 0x0a3d6b : 0x000000);
    if (S.gleich?.size && !sel && !gl && op > .2) mesh.material.opacity = .2;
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
  $('#seitentitel').textContent = $(`#tabs a[data-tab="${t}"]`)?.textContent.trim() || '';
  $$('.tab').forEach((s) => s.classList.toggle('on', s.id === 'tab-' + t));
  if (t === 'lebenszyklus') zwillingIn('#slot-lz');
  if (t === 'zwilling') { zwillingIn('#slot-zw'); ladeListe(); }
  if (t === 'modell') renderModell();
  if (t === 'kennung') renderKennung();
  if (t === 'vergleich') renderVergleich();
  if (t === 'export') { renderDB(); renderIfcExport(); }
  if (t === 'terminplan' || t === 'lebenszyklus') ladeTerminplan();
  if (t === 'vornach') renderVN(S.info);
  if (t === 'studie') renderStudie();
  history.replaceState(null, '', '#' + t);
  $('.content').scrollTop = 0;
}
$$('#tabs a').forEach((a) => a.onclick = () => zeigeTab(a.dataset.tab));
document.addEventListener('click', (e) => { const g = e.target.closest('[data-go]'); if (g) zeigeTab(g.dataset.go); });
$$('.farbmodus').forEach((s) => {
  s.innerHTML = Object.entries(MODI).map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
  s.onchange = () => { S.modus = s.value; $$('.farbmodus').forEach((x) => x.value = s.value); faerben(); };
});

// ====================================================================== Info / Übersicht
async function ladeInfo() {
  S.info = await api('/api/info');
  const I = S.info;
  if (!S.portalGeprueft) {                              // Einstellungen von der Startseite (?kennung=…&db=…&portal=…)
    S.portalGeprueft = true;
    const qp = new URLSearchParams(location.search), wk = qp.get('kennung'), wdb = qp.get('db');
    if (qp.get('portal')) { try { localStorage.setItem('bk-portal', qp.get('portal')); } catch (_) {} }
    if (qp.toString()) history.replaceState(null, '', location.pathname + location.hash);
    if (wk && wk !== I.variante && I.varianten && I.varianten[wk]) { await post('/api/variante', { variante: wk }); location.reload(); return; }
    try { const pu = localStorage.getItem('bk-portal'); if (pu) { const a = $('#portal-link'); a.href = pu; a.hidden = false; } } catch (_) {}
  }
  document.title = `3 · Kreislauf-Simulator · ${I.v.titel}`;
  $('#v-kurz').textContent = I.v.kurz; $('#v-titel').textContent = I.v.kurz + ' aktiv';
  $('#v-wahl').value = I.variante;
  $$('#v-seg input').forEach((r) => { r.checked = r.value === I.variante; });
  $('#h-eyebrow').textContent = 'Simulation · ' + I.v.titel;
  $('#h-titel').textContent = 'Informationen von der Produktion bis zur Wiederverwendung weitergeben';
  $('#v-text').textContent = I.v.text;
  const m = I.modell || {};
  $('#m-info2').innerHTML = `<b>Quelle</b><span>${esc(m.quelle || '–')}</span><b>Schema</b><span>${esc(m.schema || '–')}</span><b>Bauteile</b><span>${m.bauteile ?? '–'}</span><b>Geladen</b><span>${esc(m.geladen || '–')}</span>`;
  const lauf = $('#lauf'); lauf.classList.toggle('on', !!I.sim.laeuft);
  lauf.classList.toggle('halt', !!I.sim.angehalten);
  lauf.querySelector('span').textContent = I.sim.angehalten ? 'angehalten – Weiter drücken' : I.sim.laeuft ? `läuft: ${I.schritte.find((x) => x.k === I.sim.schritt)?.titel || ''}` : (I.stand >= 6 ? 'Simulation abgeschlossen' : I.stand > 0 ? `${I.stand} von 6 Schritten simuliert` : 'bereit');
  renderTiles();
  haltKnoepfe();
  renderPipeline(); renderSchritte(); renderKPI(); renderMomente(); renderParam();
  const fk = $('#filter-kat'); const alt = fk.value;
  fk.innerHTML = '<option value="">alle Kategorien</option>' + I.kategorien.map((k) => `<option>${esc(k.kategorie)}</option>`).join('');
  fk.value = alt;
}
function renderTiles() {
  const k = S.info.kpi;
  const t = (l, v, sub) => `<div class="tile"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${sub}</div></div>`;
  $('#tiles').innerHTML =
    t('Bauteile im Modell', S.info.modell?.bauteile ?? '–', esc(S.info.modell?.quelle || '')) +
    t('Gebäudepass bei Übergabe', k.einbau ? num(k.einbau.gebaeudepass_pct) + ' %' : '–', 'Daten vollständig am Ende der Bauphase') +
    t('Kennung beim Rückbau lesbar', k.rueckbau ? num(k.rueckbau.identifiziert_pct) + ' %' : '–', k.rueckbau ? `Daten angekommen: ${num(k.rueckbau.vollstaendig_pct)} %` : 'Rückbau noch nicht simuliert') +
    t('Wiederverwendung', k.rueckbau ? num(k.rueckbau.wiederverwendung_pct) + ' %' : '–', k.wiederverwendung ? `${k.wiederverwendung.zweites_leben} Bauteile im 2. Leben` : 'der Masse');
}
function renderPipeline() {
  const I = S.info;
  $('#pipeline').innerHTML = I.schritte.map((s, i) => {
    const k = I.kpi[s.k]; const done = I.stand >= i + 1; const run = I.sim.laeuft && I.sim.schritt === s.k;
    return `<div class="step ${done ? 'done' : ''} ${run ? 'run' : ''}"><span class="n">Schritt ${i + 1}</span><b>${esc(s.titel)}</b>
      ${k ? `<div class="k">Kennung gelesen <em>${num(k.identifiziert_pct)} %</em></div><div class="bar-p"><i style="width:${k.identifiziert_pct || 0}%"></i></div>
      <div class="k">Daten angekommen <em>${num(k.vollstaendig_pct)} %</em></div><div class="bar-p"><i style="width:${k.vollstaendig_pct || 0}%;background:${infoFarbe(k.vollstaendig_pct)}"></i></div>`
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
      <div class="row" style="margin:0">${done ? `<button class="btn sm" data-bericht="${s.k}">Bericht</button>` : ''}<button class="btn sm" data-sim="${s.k}" ${moeglich ? '' : 'disabled'} title="${moeglich ? '' : 'erst vorherige Schritte simulieren'}">${done ? '↻' : '▶'} einzeln</button></div></div>`;
  }).join('');
  $$('[data-sim]').forEach((b) => b.onclick = () => starte(b.dataset.sim));
  if (document.activeElement !== $('#tempo')) { $('#tempo').value = tempoZuRegler(I.param.tempo_s ?? 0.25); tempoText(); }
}
function renderParam() {
  const p = S.info.param;
  $('#p-jahre').value = p.betrieb_jahre; $('#p-netz').value = p.netz_baustelle; $('#p-db').checked = !!p.db_beim_rueckbau;
  $('#p-zmin').value = p.zustand_min; $('#p-seed').value = p.seed; $$('[name=ablauf]').forEach((r) => r.checked = r.value === (p.ablauf || 'meilensteine'));
  const sel = p.rueckbau_kategorien;
  $('#p-kats').innerHTML = S.info.kategorien.map((k) => `<label class="chk"><input type="checkbox" value="${esc(k.kategorie)}" ${!sel || sel.includes(k.kategorie) ? 'checked' : ''}>
    ${esc(k.kategorie)} <span class="muted">(${k.anzahl})</span></label>`).join('');
}
async function speichereParam() {
  const kats = $$('#p-kats input').filter((i) => i.checked).map((i) => i.value);
  await post('/api/param', {
    betrieb_jahre: +$('#p-jahre').value, netz_baustelle: +$('#p-netz').value, db_beim_rueckbau: $('#p-db').checked,
    zustand_min: +$('#p-zmin').value, seed: +$('#p-seed').value, tempo_s: reglerZuTempo(+$('#tempo').value), ablauf: $('[name=ablauf]:checked')?.value || 'meilensteine',
    rueckbau_kategorien: kats.length === S.info.kategorien.length ? null : kats,
  });
}
$('#btn-param').onclick = async () => { await speichereParam(); toast('Annahmen gespeichert – wirken ab dem nächsten simulierten Schritt'); ladeInfo(); };
// Tempo-Regler: 0 = sofort, 100 = sehr langsam (ca. 2 s je Simulationsschritt-Block); wirkt sofort, auch im laufenden Schritt
function reglerZuTempo(v) { return v <= 0 ? 0 : Math.round(0.02 * Math.pow(100, v / 100) * 1000) / 1000; }
function tempoZuRegler(t) { return t <= 0 ? 0 : Math.round(100 * Math.log(t / 0.02) / Math.log(100)); }
function tempoText() {
  const v = +$('#tempo').value, t = reglerZuTempo(v);
  $('#tempo-txt').textContent = v === 0 ? 'sofort' : v < 30 ? 'schnell' : v < 60 ? 'normal' : v < 85 ? 'langsam' : 'sehr langsam';
  $('#tempo').title = `${t} s Pause je Block`;
}
let tempoTimer = null;
$('#tempo').oninput = () => { tempoText(); clearTimeout(tempoTimer); tempoTimer = setTimeout(() => post('/api/param', { tempo_s: reglerZuTempo(+$('#tempo').value) }), 150); };
// Modellprüfung: vor dem ersten Start auf schwerwiegende Auffälligkeiten hinweisen
function pruefOk() {
  const p = S.info?.pruefung;
  if (!p || !p.hoch || S.pruefBestaetigt) return true;
  if (!confirm(`Die Modellprüfung meldet ${p.hoch} schwerwiegende Auffälligkeit${p.hoch > 1 ? 'en' : ''} im IFC-Modell (siehe „Modell & Bedarf“ → Modellprüfung).\n\nTrotzdem starten?`)) {
    zeigeTab('modell'); return false;
  }
  S.pruefBestaetigt = true; return true;
}
async function starte(schritt) {
  if (S.info?.sim?.angehalten && schritt === 'gesamt') return fortsetzen();
  if ((S.info?.stand ?? 0) <= 0 && !pruefOk()) return;
  try {
    await speichereParam();
    await post('/api/sim/' + schritt);
    if (S.tab !== 'lebenszyklus') zeigeTab('lebenszyklus');
    await ladeInfo();
  } catch (e) { toast(e.message, 1); }
}
$('#btn-gesamt').onclick = () => starte('gesamt');
$('#btn-gesamt-start').onclick = () => starte('gesamt');
$('#btn-gesamt-top').onclick = () => starte('gesamt');
async function neustart() {
  if (!confirm('Simulation auf Anfang setzen? Alle simulierten Schritte und Ereignisse werden gelöscht (das Modell bleibt).')) return;
  try { await post('/api/neustart'); $('#ticker').innerHTML = ''; $('#lz-zeit').textContent = ''; await ladeInfo(); toast('Neustart – Simulation steht wieder am Anfang'); }
  catch (e) { toast(e.message, 1); }
}
$('#btn-neustart-top').onclick = neustart;
$('#btn-neustart').onclick = neustart;

// ---------------------------------------------------------------- Kennzeichnung umschalten
async function varianteWaehlen(v) {
  const I = S.info || {};
  if (!v || v === I.variante) return;
  const name = (I.varianten && I.varianten[v] && I.varianten[v].titel) || v;
  if ((I.stand > 0 || (I.sim && I.sim.laeuft)) &&
      !confirm(`Auf „${name}“ umschalten?\n\nDie Simulation beginnt dann mit dieser Kennzeichnung von vorn. Modell und Einstellungen bleiben erhalten.`)) {
    $('#v-wahl').value = I.variante; $$('#v-seg input').forEach((r) => { r.checked = r.value === I.variante; });
    return;
  }
  try { await post('/api/variante', { variante: v }); location.reload(); }
  catch (e) { toast('Umschalten nicht möglich: ' + (e.message || e)); $('#v-wahl').value = I.variante; }
}
$('#v-wahl').onchange = (e) => varianteWaehlen(e.target.value);
$$('#v-seg input').forEach((r) => { r.onchange = () => varianteWaehlen(r.value); });
// Anhalten = Pause an genau dieser Stelle; »Fortsetzen« läuft dort weiter (kein Neubeginn)
async function anhalten() {
  if (!S.info?.sim?.laeuft) return toast('Es läuft gerade keine Simulation.');
  await post('/api/sim-stopp'); toast('angehalten – mit „Weiter“ geht es genau hier weiter');
}
async function fortsetzen() {
  if (S.info?.sim) S.info.sim.angehalten = false;
  haltKnoepfe();
  await post('/api/sim-fortsetzen'); $('#ms').classList.remove('on'); toast('Simulation läuft weiter'); infoBald();
}
// Während angehalten: Anhalten-Knöpfe werden zu »▶ Weiter« – so ist klar, dass es an dieser Stelle weitergeht
function haltKnoepfe() {
  const an = !!S.info?.sim?.angehalten, laeuft = !!S.info?.sim?.laeuft;
  // nur EIN Weiter-Knopf: der Anhalten-Knopf wird zu »Weiter«, »Gesamt simulieren« wird so lange ausgeblendet
  $('#btn-gesamt-top').style.display = an ? 'none' : '';
  $('#btn-gesamt').style.display = an ? 'none' : '';
  $('#btn-gesamt-start').textContent = an ? '▶ Weiter' : '▶ Gesamt simulieren';
  $('#btn-stopp').textContent = an ? '▶ Weiter' : '⏸ Anhalten';
  $('#btn-stopp').classList.toggle('pri', an);
  $('#btn-stopp').disabled = !laeuft;
  const top = $('#btn-stopp-top');
  top.classList.toggle('weiter', an); top.disabled = !laeuft;
  top.title = an ? 'Weiter – genau an dieser Stelle fortsetzen' : 'Anhalten – später genau hier fortsetzen';
  top.innerHTML = an ? '<svg viewBox="0 0 24 24"><path d="M7 4l13 8-13 8z"/></svg><span>Weiter</span>'
                     : '<svg viewBox="0 0 24 24"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>';
}
const anhaltenOderWeiter = () => (S.info?.sim?.angehalten ? fortsetzen() : anhalten());
$('#btn-stopp-top').onclick = anhaltenOderWeiter;
$('#theme').onclick = () => {
  const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem('ks-theme', t); } catch (_) { }
};
$('#btn-stopp').onclick = anhaltenOderWeiter;

function renderKPI() {
  const I = S.info;
  const zeilen = I.schritte.map((s) => {
    const k = I.kpi[s.k];
    if (!k) return `<tr><td>${esc(s.titel)}</td><td colspan="6" class="muted">noch nicht simuliert</td></tr>`;
    let extra = '';
    if (s.k === 'produktion') extra = `${num(k.masse_t, 1)} t · ${num(k.co2_t, 1)} t CO₂e`;
    if (s.k === 'einbau') extra = `Gebäudepass ${num(k.gebaeudepass_pct)} %` + (k.gleichteile ? ` · Gleichteile: ${k.lage_bestaetigt}/${k.gleichteile} Lage per Kennung bestätigt${k.vertauscht ? `, <b style="color:var(--bad)">${k.vertauscht} vertauscht</b>` : ''}` : '');
    if (s.k === 'betrieb') extra = `${k.wartungen} Wartungen · ${k.schaeden} Schäden · ${k.austausch} Austausch`;
    if (s.k === 'rueckbau') extra = Object.entries(k.verwertung_kg || {}).map(([a, b]) => `${a} ${num(b / 1000, 1)} t`).join(' · ') + (Object.keys(k.hinderungsgruende || {}).length ? '<br><span class="muted">Hindernisse: ' + Object.entries(k.hinderungsgruende).map(([a, b]) => `${esc(a)} (${b})`).join(', ') + '</span>' : '');
    if (s.k === 'wiederverwendung') extra = `${k.zweites_leben} Bauteile im 2. Leben · ${num(k.co2_eingespart_t, 2)} t CO₂e eingespart`;
    return `<tr><td><b>${esc(s.titel)}</b></td><td class="num">${k.lesungen}</td><td class="num">${num(k.identifiziert_pct, 1)} %</td>
      <td><div class="vgl-cell"><span>${num(k.vollstaendig_pct, 1)} %</span><div class="bar-p"><i style="width:${k.vollstaendig_pct}%;background:${infoFarbe(k.vollstaendig_pct)}"></i></div></div></td>
      <td class="num">${num(k.aufwand_h, 1)} h</td><td>${Object.entries(k.quellen).map(([q, n]) => `<span class="pill ${q === 'Datenbank' ? 'ok' : q.startsWith('Code') ? 'mid' : q === 'keine' || q.startsWith('nur') || q.includes('vertauscht') ? 'no' : ''}">${esc(q)} ${n}</span>`).join('')}</td>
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
    if (d.typ === 'schritt') { $('#lauf').classList.add('on'); $('#lauf span').textContent = 'läuft: ' + d.titel; liveSetzen(d.bauteile, true); $('#lz-titel').textContent = 'Live: ' + d.titel; infoBald(); }
    if (d.typ === 'fortschritt' || d.typ === 'schritt' || d.typ === 'neustart' || d.typ === 'fertig') terminplanBald();
    if (d.typ === 'fortschritt') { liveSetzen(d.bauteile); ticker(d.ereignisse || []); $('#lz-zeit').textContent = `Simulationszeit ${dat(d.simzeit)} – ${d.text}`; }
    if (d.typ === 'fertig') { infoBald(); S.letzterSchritt = d.schritt; if (ablauf() === 'meilensteine') zeigeBericht(d.schritt); }
    if (d.typ === 'pause') pauseZeigen(d);
    if (d.typ === 'angehalten') {
      S.info.sim.angehalten = true; haltKnoepfe(); $('#ms').classList.remove('on');
      $('#lauf').classList.remove('on'); $('#lauf').classList.add('halt'); $('#lauf span').textContent = 'angehalten – Weiter drücken';
      infoBald();
    }
    if (d.typ === 'fortgesetzt') {
      S.info.sim.angehalten = false; haltKnoepfe(); $('#lauf').classList.remove('halt'); infoBald();
      if (d.wartet && d.letzte_pause) pauseZeigen(d.letzte_pause); else $('#lauf').classList.add('on');
    }
    if (false) {
      S.wartet = true; $('#lauf').classList.remove('on');
      $('#lauf span').textContent = 'Pause' + (d.meilensteine?.length ? ' – Meilenstein' : d.titel_naechster ? ' – weiter mit ' + d.titel_naechster : '');
      S.pauseMs = d.meilensteine || [];
      S.vorRueckbau = !!d.vor_rueckbau;
      if (d.schritte_fertig?.length) {
        const sf = d.schritte_fertig[d.schritte_fertig.length - 1];
        if ($('#modal').classList.contains('on') && S.bericht?.schritt === sf) berichtFuss(sf); else zeigeBericht(sf);
      }
      else zeigeMeilenstein(d);
    }
    if (d.typ === 'ende') $('#ms').classList.remove('on');
    if (d.typ === 'ende' && ablauf() === 'durchlauf' && S.letzterSchritt) { zeigeBericht(S.letzterSchritt); S.letzterSchritt = null; }
    if (d.typ === 'ende') { $('#lz-titel').textContent = 'Live-Zwilling'; infoBald(); if (S.tab === 'zwilling') ladeListe(); if (S.sel) oeffneAkte(S.sel, true); }
    if (d.typ === 'variante' && S.info && d.variante !== S.info.variante) { location.reload(); return; }
    if (d.typ === 'neustart') { liveSetzen(d.bauteile, true); $('#ticker').innerHTML = ''; infoBald(); if (S.sel) oeffneAkte(S.sel, true); }
    if (d.typ === 'modell') { ladeGeometrie(); ladeLive(); infoBald(); $('#ticker').innerHTML = ''; }
    if (d.typ === 'fehler') toast('Fehler: ' + d.text, 1);
    if (d.typ === 'abbruch') toast('Simulation abgebrochen');
  };
}
async function ladeLive() { liveSetzen(await api('/api/live'), true); }

// ====================================================================== Modell & Bedarf
async function renderModell() {
  renderPruefung();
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
    const pr = m.pruefung || {};
    $('#upl-status').textContent = `${m.bauteile} Bauteile aus ${file.name} (${m.dauer_s} s)` + (pr.ausgeschlossen ? `, ${pr.ausgeschlossen} Außenanlagen ausgeschlossen` : '') + (pr.hoch || pr.mittel ? ` – Modellprüfung: ${pr.hoch} schwerwiegend, ${pr.mittel} zu prüfen` : '');
    await nachModell();
  } catch (e) { $('#upl-status').textContent = ''; toast(e.message, 1); }
}
$('#btn-demo').onclick = async () => {
  try { $('#upl-status').textContent = 'Demo-Haus wird erzeugt …'; const m = await post('/api/modell/demo'); $('#upl-status').textContent = `Demo-Haus: ${m.bauteile} Bauteile`; await nachModell(); }
  catch (e) { toast(e.message, 1); }
};
async function nachModell() { S.pruefBestaetigt = false; await ladeInfo(); await ladeGeometrie(); await ladeLive(); renderModell(); }
$('#aussen-aus').onchange = async (e) => {
  try { await post('/api/param', { aussenanlagen_ausschliessen: e.target.checked }); toast('Gilt beim nächsten Laden des Modells'); } catch (err) { toast(err.message, 1); }
};
const STUFE = { hoch: ['no', 'schwerwiegend'], mittel: ['mid', 'prüfen'], info: ['ok', 'Hinweis'] };
async function renderPruefung() {
  const r = await api('/api/modell/pruefung').catch(() => null);
  const box = $('#pruef');
  $('#aussen-aus').checked = S.info?.param?.aussenanlagen_ausschliessen !== false;
  if (!r) { box.innerHTML = '<p class="muted">Noch kein Modell geprüft – Modell laden.</p>'; $('#pruef-kurz').textContent = ''; return; }
  $('#pruef-kurz').innerHTML = r.hoch || r.mittel
    ? `<span class="pill no">${r.hoch} schwerwiegend</span> <span class="pill mid">${r.mittel} prüfen</span> <span class="pill ok">${r.info} Hinweise</span>`
    : '<span class="pill ok">keine Auffälligkeiten</span>';
  const opts = r.kategorien_alle.map((k) => `<option>${esc(k)}</option>`).join('');
  box.innerHTML = r.warnungen.length ? r.warnungen.map((w) => `
    <div class="pruef-w" style="padding:.5em 0;border-bottom:1px solid var(--line,#e3e5ea)">
      <span class="pill ${STUFE[w.stufe][0]}">${STUFE[w.stufe][1]}</span> <b>${esc(w.titel)}</b>${w.anzahl ? ` <span class="muted">(${w.anzahl})</span>` : ''}
      <div class="small muted">${esc(w.hinweis)}</div>
      ${w.beispiele?.length ? `<details class="small"><summary class="muted">Beispiele</summary>${w.beispiele.map((b) => esc(b)).join('<br>')}</details>` : ''}
      ${w.gruppen ? `<table class="t small" style="margin-top:.4em"><tr><th>IFC-Klasse</th><th>Material</th><th class="num">Anzahl</th><th>Kategorie zuordnen</th></tr>` +
        w.gruppen.map((g, i) => `<tr><td>${esc(g.klasse)}</td><td>${esc(g.material)}</td><td class="num">${g.anzahl}</td>
          <td><select data-g="${i}">${opts}</select> <button class="btn sm" data-zuordnen="${i}">zuordnen</button></td></tr>`).join('') + '</table>' : ''}
    </div>`).join('') : '<p class="muted">Keine Auffälligkeiten gefunden.</p>';
  const gr = r.warnungen.find((w) => w.gruppen)?.gruppen || [];
  $$('#pruef select[data-g]').forEach((s) => { s.value = 'Sonstiges'; });
  $$('#pruef [data-zuordnen]').forEach((btn) => btn.onclick = async () => {
    const g = gr[+btn.dataset.zuordnen]; const kat = $(`#pruef select[data-g="${btn.dataset.zuordnen}"]`).value;
    if (kat === 'Sonstiges') return toast('Bitte eine Kategorie wählen', 1);
    if (!confirm(`${g.anzahl} Bauteile (${g.klasse}, ${g.material}) der Kategorie „${kat}“ zuordnen? Die Simulation beginnt danach neu.`)) return;
    try { const x = await post('/api/modell/zuordnung', { klasse: g.klasse, material: g.material, kategorie: kat }); toast(`${x.geaendert} Bauteile → ${x.kategorie}`); await nachModell(); }
    catch (e) { toast(e.message, 1); }
  });
}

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
    if (r.kennungen.length > 1) h += `<div class="small">Etiketten-Historie (anklicken): ${r.kennungen.map((x) => `<a class="pill ${x.gueltig ? 'ok' : 'no'}" data-kv="${esc(x.code)}" data-ziel="akte-version" style="cursor:pointer">v${x.version}</a>`).join('')}</div><div id="akte-version"></div>`;
  } else h += '<p class="muted small">Noch keine Kennzeichnung – wird in der Produktion angebracht.</p>';
  h += `<div class="sec">Stammdaten (aus IFC)</div>` + dl({
    'IFC-Klasse': b.ifc_klasse, GUID: b.guid, Material: b.material, Masse: num(b.masse_kg, 1) + ' kg', Volumen: num(b.volumen_m3, 3) + ' m³',
    Abmessungen: (b.abmessungen_m || []).map((x) => num(x, 2)).join(' × ') + ' m', Geschoss: b.geschoss, Zustand: (b.zustand ?? 100) + ' %',
  });
  const gleich = b.gleichteile || [];
  const zu = b.daten?.einbau?.zuordnung;
  h += `<div class="sec">Lage im Gebäude</div>` + dl({ Position: b.lage, 'IFC-GUID (Soll-Position)': b.guid,
    'Typgleiche Teile': gleich.length ? `${gleich.length} (gleiche Kategorie, Material, Abmessungen)` : 'keine – Unikat, Lage immer eindeutig',
    'Zuordnung beim Einbau': zu || 'noch nicht eingebaut' });
  if (gleich.length) h += `<div class="row small">${gleich.map((g) => `<a class="pill" data-akte="${esc(g)}">${esc(g)}</a>`).join('')}
    <button class="btn sm" id="akte-gleich">${S.gleich?.size ? 'Hervorhebung aus' : 'Gleichteile im Zwilling zeigen'}</button></div>
    <p class="small muted">Typgleiche Teile sehen gleich aus. Nur wenn die Kennung beim Einbau gelesen wird, ist sicher, welches Exemplar (Charge, Prüfung, Schäden) an genau dieser Position sitzt.
    Sonst kann das Modell nur die Position, nicht das Exemplar liefern.</p>`;
  if (b.plan) h += `<div class="sec">Plan / Bedarf</div>` + dl({ Reihenfolge: b.plan.reihenfolge, Gewerk: b.plan.gewerk, 'Soll-Einbau': dat(b.plan.soll_einbau), Bedarfstermin: dat(b.plan.bedarf_termin), Werk: b.plan.werk });
  h += `<div class="sec">Informationsweitergabe je Schritt</div>`;
  const inf = reihe.filter((s) => info[s]);
  h += inf.length ? `<table class="t"><tr><th>Schritt</th><th>Kennung</th><th>Quelle</th><th class="num">Daten</th></tr>` + inf.map((s) => {
    const i = info[s];
    return `<tr><td>${esc(S.info.schritte.find((x) => x.k === s).titel)}</td><td><span class="pill ${i.gelesen ? 'ok' : 'no'}">${esc(i.methode)}</span></td>
      <td>${esc(i.quelle)}</td><td class="num"><b style="color:${infoFarbe(i.vollstaendig)}">${i.vollstaendig} %</b></td></tr>
      ${i.fehlend?.length ? `<tr><td></td><td colspan="3" class="small muted">fehlt: ${i.fehlend.map((f) => FELD[f] || f).join(', ')}</td></tr>` : ''}`;
  }).join('') + '</table>' : '<p class="muted small">Noch keine Übergaben.</p>';
  const pr = b.daten?.produktion?.prozess;
  if (pr) h += `<div class="sec">Prozessdaten aus der Produktion</div><div class="row"><b>${esc(pr.titel)}</b><span class="pill ${pr.ok ? 'ok' : 'no'}">${pr.ok ? 'im Soll' : 'Abweichung'}</span></div>
    ${pr.kurve ? kurveSvg(pr.kurve) : ''}${dl(pr.werte)}${pr.hinweis ? `<div class="ps-hint" style="margin-top:6px">${esc(pr.hinweis)}</div>` : ''}`;
  for (const s of reihe) if (b.daten?.[s]) h += `<div class="sec">${esc(S.info.schritte.find((x) => x.k === s).titel)}</div>` + dl(Object.fromEntries(Object.entries(b.daten[s]).filter(([k]) => k !== 'prozess' && k !== 'prozess_kurz')));
  h += `<div class="sec">Kreislauf-Graph</div>` + graphSvg(r.graph, b.id);
  const evs = [...(r.vorgaenger_ereignisse || []), ...r.ereignisse];
  h += `<div class="sec">Lebenslauf – ${evs.length} Ereignisse (Hash-Kette)</div><ul class="tl">` + evs.map((e) =>
    `<li style="--c:${EV_FARBE[e.schritt] || '#aaa'}"><span class="z">${dat(e.zeit)}</span> <b>${esc(e.typ)}</b>${e.bauteil_id !== b.id ? ` <span class="pill">${esc(e.bauteil_id)}</span>` : ''}<br>${esc(e.daten?.text || '')}
      <br><span class="muted">${esc(e.daten?.akteur || '')} · #${e.seq} · ${esc((e.hash || '').slice(0, 10))}…</span></li>`).join('') + '</ul>';
  if (b.ifc_psets && Object.keys(b.ifc_psets).length) h += `<div class="sec">Property Sets aus der IFC</div>` + Object.entries(b.ifc_psets).map(([n, p]) => `<b class="small">${esc(n)}</b>` + dl(p)).join('');
  $('#akte-inhalt').innerHTML = h;
  $('#akte').classList.add('on');
  if ($('#akte-gleich')) $('#akte-gleich').onclick = () => { S.gleich = S.gleich?.size ? null : new Set([b.id, ...gleich]); faerben(); oeffneAkte(b.id, true); };
  $('#akte-kenn').onclick = () => { $('#akte').classList.remove('on'); zeigeTab('kennung'); $('#k-bauteil').value = b.id; zeigeKennung(); };
}
$('#akte-zu').onclick = () => { $('#akte').classList.remove('on'); S.sel = null; S.gleich = null; faerben(); };
// Messkurve (Ofenkurve, Festigkeit, Trocknung, Schichtdicke) mit Soll-Bereich / Soll-Linie
function kurveSvg(k) {
  const W = 480, H = 210, L = 46, R = 12, T = 12, B = 34;
  const ys = [...k.y, ...(k.band || []), ...(k.linie != null ? [k.linie] : [])];
  const xmin = Math.min(...k.x), xmax = Math.max(...k.x);
  let ymin = Math.min(0, ...ys), ymax = Math.max(...ys) * 1.08;
  if (k.punkte) ymin = Math.min(...ys) * 0.8;
  const x = (v) => L + (v - xmin) / (xmax - xmin || 1) * (W - L - R), y = (v) => H - B - (v - ymin) / (ymax - ymin || 1) * (H - T - B);
  let g = `<svg class="kurve" viewBox="0 0 ${W} ${H}" width="100%">`;
  for (let i = 0; i <= 4; i++) { const v = ymin + (ymax - ymin) * i / 4; g += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" class="k-grid"/><text x="${L - 6}" y="${y(v) + 3}" text-anchor="end" class="k-ax">${Math.round(v)}</text>`; }
  if (k.band) g += `<rect x="${L}" width="${W - L - R}" y="${y(k.band[1])}" height="${y(k.band[0]) - y(k.band[1])}" class="k-band"/><text x="${W - R - 4}" y="${y(k.band[1]) - 3}" text-anchor="end" class="k-bandt">${esc(k.band_label || 'Soll')}</text>`;
  if (k.linie != null) g += `<line x1="${L}" x2="${W - R}" y1="${y(k.linie)}" y2="${y(k.linie)}" class="k-soll"/><text x="${W - R - 4}" y="${y(k.linie) - 4}" text-anchor="end" class="k-bandt">${esc(k.linie_label || 'Soll')}</text>`;
  const pts = k.x.map((v, i) => `${x(v).toFixed(1)},${y(k.y[i]).toFixed(1)}`).join(' ');
  g += `<polyline points="${pts}" class="k-linie${k.punkte ? ' duenn' : ''}"/>`;
  k.x.forEach((v, i) => { const aus = (k.linie != null && k.punkte && k.y[i] < k.linie); if (k.punkte || k.x.length <= 15) g += `<circle cx="${x(v)}" cy="${y(k.y[i])}" r="3" class="${aus ? 'k-aus' : 'k-pkt'}"><title>${v}: ${k.y[i]}</title></circle>`; });
  g += `<text x="${(L + W - R) / 2}" y="${H - 6}" text-anchor="middle" class="k-ax">${esc(k.xlabel)}</text><text x="12" y="${T + (H - T - B) / 2}" transform="rotate(-90 12 ${T + (H - T - B) / 2})" text-anchor="middle" class="k-ax">${esc(k.ylabel)}</text>`;
  [k.x[0], k.x[Math.floor(k.x.length / 2)], k.x[k.x.length - 1]].forEach((v) => { g += `<text x="${x(v)}" y="${H - B + 14}" text-anchor="middle" class="k-ax">${v}</text>`; });
  return g + '</svg>';
}
const GF = { Bauteil: '#2f9e78', Werk: '#8e86d6', Lieferung: '#4a90d9', Projekt: '#7a7a72', Material: '#a0703c' };
function graphSvg(g, mitte) {
  if (!g || !g.knoten?.length) return '<p class="muted small">keine Beziehungen</p>';
  const W = 480, H = 260, pos = {};
  const andere = g.knoten.filter((k) => k.id !== mitte);
  pos[mitte] = [W / 2, H / 2];
  andere.forEach((k, i) => { const a = (i / andere.length) * Math.PI * 2 - Math.PI / 2; pos[k.id] = [W / 2 + Math.cos(a) * 190, H / 2 + Math.sin(a) * 100]; });
  const typ = Object.fromEntries(g.knoten.map((k) => [k.id, k]));
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" style="background:var(--card2);border-radius:8px">`;
  for (const e of g.kanten) {
    const a = pos[e.von], b = pos[e.nach]; if (!a || !b) continue;
    s += `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="var(--line)" stroke-width="1.5"/><text x="${(a[0] + b[0]) / 2}" y="${(a[1] + b[1]) / 2 - 3}" font-size="8" text-anchor="middle" style="fill:var(--mut);stroke:none">${esc(e.rel)}</text>`;
  }
  for (const [id, [x, y]] of Object.entries(pos)) {
    const k = typ[id] || { typ: 'Bauteil', name: id };
    const lab = (k.name || id).slice(0, 26);
    s += `<g ${k.typ === 'Bauteil' ? `data-akte="${esc(id)}" style="cursor:pointer"` : ''}><circle cx="${x}" cy="${y}" r="${id === mitte ? 9 : 6}" style="fill:${GF[k.typ] || '#999'};stroke:none"/>
      <text x="${x}" y="${y + 18}" font-size="9" text-anchor="middle" style="fill:var(--ink);stroke:none">${esc(lab)}</text><text x="${x}" y="${y + 28}" font-size="8" text-anchor="middle" style="fill:var(--mut);stroke:none">${esc(k.typ)}${k.typ === 'Bauteil' ? ' ' + esc(id) : ''}</text></g>`;
  }
  return s + '</svg>';
}

// ====================================================================== Kennzeichnung & Scan
async function renderKennung() {
  const I = S.info;
  $('#k-titel').textContent = 'Kennzeichnung: ' + I.v.titel;
  $('#k-text').textContent = I.v.text;
  $('#btn-scan').textContent = I.variante === 'fest' ? '📷 Kamera-Scan (Handy)' : '✎ Lesestift-Ansicht (Handy)';
  $('#pc-card').style.display = ['punktcode', 'punktoffline'].includes(I.variante) ? '' : 'none';
  if (!S.bauteile.length) S.bauteile = await api('/api/bauteile');
  const sel = $('#k-bauteil'), alt = sel.value;
  sel.innerHTML = S.bauteile.map((b) => `<option value="${esc(b.id)}">${esc(b.id)} – ${esc(b.name)}</option>`).join('');
  if (alt) sel.value = alt;
  $('#u-schritt').innerHTML = I.schritte.map((s) => `<option value="${s.k}">an: ${esc(s.titel)}</option>`).join('');
  $('#u-schritt').value = 'rueckbau';
  $('#lese-tab').innerHTML = `<table class="t"><tr><th>Kontext</th><th class="num">QR dauerhaft</th><th class="num">Punktraster online</th><th class="num">Punktraster offline</th></tr>
    <tr><td>Werk</td><td class="num">99,5 %</td><td class="num">98,5 %</td><td class="num">98,5 %</td></tr>
    <tr><td>Transport / Verladen</td><td class="num">98 %</td><td class="num">97,5 %</td><td class="num">97,5 %</td></tr>
    <tr><td>Baustelle (Wareneingang, Einbau)</td><td class="num">96 %</td><td class="num">97 %</td><td class="num">97 %</td></tr>
    <tr><td>Betrieb – sichtbares Bauteil</td><td class="num">93 % · e<sup>−Alter/60</sup></td><td class="num">96 % · e<sup>−Alter/300</sup></td><td class="num">96 % · e<sup>−Alter/300</sup></td></tr>
    <tr><td>Betrieb – verdecktes Bauteil (unter Putz/Dämmung)</td><td class="num">0 %</td><td class="num">0 %</td><td class="num">0 %</td></tr>
    <tr><td>Rückbau (freigelegt)</td><td class="num">80 % · Alterung, verdeckt × 0,5</td><td class="num">95 % · e<sup>−Alter/300</sup></td><td class="num">95 % · e<sup>−Alter/300</sup></td></tr>
    <tr><td>Nachdruck je Schritt</td><td>nein</td><td>nein</td><td>ja – neue Zone mit Kerndaten (Handdrucker / Druckkopf am Greifer, 30 s), max. ca. 1 kB je Bauteil</td></tr>
    <tr class="hl"><td>Wenn gelesen, aber Datenbank weg</td><td>nur ID + Kategorie (GTIN)</td><td>nur ID + Zone</td><td>Kerndaten aller gedruckten Zonen</td></tr>
    <tr class="hl"><td>Wenn nicht lesbar</td><td colspan="3">Zuordnung manuell über das Modell (240 s, exemplarbezogene Daten wie Charge/Prüfung/Schäden nicht sicher) – ohne DB: Sichtprüfung/Probe (900 s)</td></tr></table>`;
  zeigeKennung();
  renderScan();
}
$('#k-bauteil').onchange = () => { zeigeKennung(); scanAnsicht(); };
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
    $('#k-bild').innerHTML = `<div style="width:260px;flex:none"><div style="opacity:.22">${r.bild.svg}</div><div class="small muted">so (kaum sichtbar) auf der Oberfläche – vergrößert unten im Lesestift</div></div>
      <div>${dl(r.bild.offline
        ? { Code: k.code, Träger: k.traeger, 'Gedruckte Zonen': (k.zonen || []).join(' → '), Belegt: `${r.bild.bytes} von ${r.bild.kapazitaet} Byte` + (r.bild.voll ? ` – Raster voll, ${r.bild.voll}× nicht nachgedruckt` : ''),
            Inhalt: 'je Zone: Kennungs-Kachel (Bauteil-Nr., Zone, CRC-16) + Kerndaten des Schritts' }
        : { Code: k.code, Träger: k.traeger, Zonen: k.zonen, Inhalt: '72 bit je 6×6-Kachel: Sync, Bauteil-Nr. (32 bit), Zone (8 bit), CRC-16' })}${r.bild.offline ? `<div class="sec">Gedruckte Zonen – ohne Datenbank lesbar</div><ol class="small">${(k.zonen_gedruckt || []).map((z) => `<li><b>${esc(SCHRITT_NAME[z.schritt] || z.schritt)}</b> (${dat(z.zeit)}, ${z.bytes} B): ${esc(Object.entries(z.daten || {}).map(([kk, vv]) => (INHALT_NAME[kk] || kk) + ': ' + (vv && typeof vv === 'object' ? (vv.kurz || JSON.stringify(vv)) : vv)).join(' · '))}</li>`).join('')}</ol>` : `<p class="small muted">Das Raster trägt nur Nummer + Zone – alle Angaben kommen aus der Datenbank. Ohne Datenbank: nur die Nummer.</p>`}</div>`;
    $('#pc-svg').innerHTML = r.bild.svg;
    $('#pc-svg svg').onclick = lesestift;
    $('#pc-res').innerHTML = '<p class="muted">In das Raster klicken …</p>';
  }
  $('#k-hist').innerHTML = r.kennungen.length ? `<div class="sec">Kennungen in der Datenbank${r.kennungen.length > 1 ? ' – Version anklicken für den damaligen Inhalt' : ''}</div>
    <table class="t klick"><tr><th>Code</th><th>Version</th><th>gedruckt</th><th>bei Schritt</th><th>Status</th></tr>` +
    r.kennungen.map((x) => `<tr data-kv="${esc(x.code)}"><td>${esc(x.code)}</td><td>${x.version}</td><td>${dat(x.gedruckt)}</td><td>${esc(SCHRITT_NAME[x.schritt] || x.schritt || '–')}</td>
      <td><span class="pill ${x.gueltig ? 'ok' : 'no'}">${x.gueltig ? 'gültig' : 'veraltet'}</span></td></tr>`).join('') + '</table><div id="k-version"></div>' : '';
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
    ? `<p><span class="pill ok">erkannt</span> <b>${esc(res.code)}</b> → <a data-akte="${esc(res.bauteil_id)}">${esc(res.bauteil_id)}</a><br>Zone ${res.zone}: <b>${esc(res.zone_name)}</b>${res.offline ? ' <span class="pill ok">aus dem Raster – offline lesbar</span>' : ''}</p>${dl(res.zone_info)}`
    : '<p><span class="pill no">nicht lesbar</span> Stift leicht verschieben (Zonengrenze oder zu viel Schmutz)</p>');
  $('#pc-res .row div').replaceWith(c);
}

// ---- ältere Etikett-Versionen einsehen (wechselnder QR-Code)
const SCHRITT_NAME = { produktion: 'Produktion', logistik: 'Logistik', einbau: 'Einbau', betrieb: 'Betrieb', rueckbau: 'Rückbau', wiederverwendung: 'Wiederverwendung' };
const INHALT_NAME = { id: 'Bauteil', name: 'Bezeichnung', kategorie: 'Kategorie', material: 'Material', masse_kg: 'Masse kg', v: 'Etikett-Version',
  s: 'gedruckt bei', vh: 'Prüfsumme Vorgänger', werk: 'Werk', charge: 'Charge', pd: 'Produziert', co2: 'CO₂ kg', eb: 'Eingebaut', gew: 'Gewerk',
  zst: 'Zustand %', lw: 'Letzte Wartung', vw: 'Verwertung', pk: 'Prozess', pr: 'Prüfung', dop: 'Leistungserklärung', ls: 'Lieferschein',
  vb: 'Verbindung', sch: 'Schäden', pos: 'Position (GUID)' };
async function zeigeVersion(code, ziel) {
  const box = document.getElementById(ziel); if (!box) return;
  $$(`[data-kv]`).forEach((e) => e.classList.toggle('akt', e.dataset.kv === code));
  try {
    const r = await api('/api/kennung-version?code=' + encodeURIComponent(code));
    const k = r.kennung, i = k.inhalt || {};
    const felder = Object.fromEntries(Object.entries(i).filter(([, v]) => v != null && v !== '').map(([a, v]) =>
      [INHALT_NAME[a] || a, ['pd', 'eb', 'lw'].includes(a) ? dat(v) : a === 's' ? (SCHRITT_NAME[v] || v) : v]));
    box.innerHTML = `<div class="version"><div class="card-h"><b>Etikett ${esc(code)}</b><span class="pill ${k.gueltig ? 'ok' : 'no'}">${k.gueltig ? 'aktuell gültig' : 'veraltet – aktuell: ' + esc(r.aktuell || '–')}</span></div>
      <div class="kbild">${r.svg ? `<div class="qr">${r.svg}</div>` : ''}<div>${Object.keys(felder).length ? '<div class="small muted">Das stand damals im Code (offline lesbar):</div>' + dl(felder) : '<p class="muted small">Für diese Kennung ist kein Inhalt gespeichert (feste Kennung – Daten nur in der Datenbank).</p>'}
      <div class="small muted" style="margin-top:6px">gedruckt ${dat(k.gedruckt)} · ${esc(k.traeger || '')}${k.bytes ? ' · ' + k.bytes + ' Byte' : ''}</div></div></div></div>`;
  } catch (e) { box.innerHTML = `<p class="muted small">${esc(e.message)}</p>`; }
}
document.addEventListener('click', (e) => { const a = e.target.closest('[data-kv]'); if (a) zeigeVersion(a.dataset.kv, a.dataset.ziel || 'k-version'); });

// ====================================================================== Schritt-Bericht (nach jedem Schritt)
const PHASE_TXT = (p) => (PHASE[p] || [0, p])[1];
async function zeigeBericht(schritt) {
  let r;
  try { r = await api('/api/bericht/' + schritt); } catch (e) { return; }
  S.bericht = r;
  const k = r.kpi || {};
  const t = (l, v, sub) => `<div class="tile"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${sub || ''}</div></div>`;
  const NEU = { produktion: 'neu produziert', logistik: 'neu ausgeliefert', einbau: 'neu eingebaut', betrieb: 'Ersatzteile neu eingebaut', rueckbau: 'neu entstanden', wiederverwendung: 'Bauteile im 2. Leben' };
  const neuN = schritt === 'produktion' ? r.geaendert.length : schritt === 'logistik' || schritt === 'einbau' ? r.geaendert.length : r.neu.length;
  let h = `<div class="mtiles">${t(NEU[schritt], neuN, schritt === 'produktion' ? `in ${Object.keys(r.werke).length} Werken` : '')}
    ${t('Kennung gelesen', num(k.identifiziert_pct, 0) + ' %', 'beim Empfänger')}${t('Daten angekommen', num(k.vollstaendig_pct, 0) + ' %', 'der benötigten Daten')}
    ${t('Ereignisse', r.ereignisse, `${r.neue_kennungen} neue Kennungen`)}</div>`;
  if (schritt === 'produktion') h += `<div class="sec">Neu produziert je Werk</div><table class="t"><tr><th>Werk</th><th class="num">Bauteile</th><th class="num">Masse</th><th>Bauteile</th></tr>` +
    Object.entries(r.werke).map(([w, g]) => `<tr><td>${esc(w)}</td><td class="num">${g.anzahl}</td><td class="num">${num(g.masse_kg / 1000, 2)} t</td><td class="small">${g.ids.map((i) => `<a data-akte="${i}">${i}</a>`).join(' ')}</td></tr>`).join('') + '</table>';
  if (schritt === 'produktion' && r.prozess) h += `<div class="sec">Prozessdaten</div><p>${r.prozess.gesamt} Bauteile mit Prozessdaten, davon <b style="color:${r.prozess.abweichend.length ? 'var(--bad)' : 'var(--acc)'}">${r.prozess.abweichend.length} mit Abweichung</b>${r.prozess.abweichend.length ? ': ' + r.prozess.abweichend.map((a) => `<a data-akte="${a.id}">${a.id}</a> ${esc(a.kurz)}`).join(' · ') : ''}</p>`;
  if (schritt === 'einbau') h += `<p>Gebäudepass bei Übergabe: <b>${num(k.gebaeudepass_pct)} %</b>${k.gleichteile ? ` · Gleichteile: ${k.lage_bestaetigt}/${k.gleichteile} Lage per Kennung bestätigt${k.vertauscht ? `, <b style="color:var(--bad)">${k.vertauscht} vertauscht</b>` : ''}` : ''}</p>`;
  if (schritt === 'betrieb') h += `<p>${k.wartungen} Wartungen · ${k.schaeden} Schäden · ${k.austausch} Bauteile am Lebensdauerende ausgetauscht</p>`;
  if (schritt === 'rueckbau') h += `<p>Verwertung: ${Object.entries(k.verwertung_kg || {}).map(([a, b]) => `${esc(a)} <b>${num(b / 1000, 1)} t</b>`).join(' · ')} – Wiederverwendung ${num(k.wiederverwendung_pct)} % der Masse</p>`;
  if (r.neu.length) h += `<div class="sec">Neu entstanden (${r.neu.length})</div><ul class="bl">${r.neu.map((b) => `<li><a data-akte="${b.id}">${esc(b.id)}</a> ${esc(b.name)} <span class="muted small">${esc(b.status || '')}</span></li>`).join('')}</ul>`;
  if (Object.keys(r.phasenwechsel).length) h += `<div class="sec">Phasenwechsel</div><div class="row">${Object.entries(r.phasenwechsel).map(([a, n]) => `<span class="chip">${esc(a.split(' → ').map(PHASE_TXT).join(' → '))}: ${n}</span>`).join('')}</div>`;
  h += `<div class="sec">Ereignisse dieses Schritts</div><div class="row">${Object.entries(r.ereignistypen).map(([a, n]) => `<span class="chip">${esc(a)} ${n}</span>`).join('')}</div>`;
  if (r.geaendert.length && schritt !== 'produktion') h += `<details><summary class="muted small" style="cursor:pointer;margin-top:10px">Alle geänderten Bauteile (${r.geaendert.length})</summary><ul class="bl">${r.geaendert.map((b) => `<li><a data-akte="${b.id}">${esc(b.id)}</a> ${esc(b.name)}</li>`).join('')}</ul></details>`;
  $('#mo-eyebrow').textContent = `Schritt ${r.idx} von 6 abgeschlossen`;
  $('#mo-titel').textContent = r.titel;
  $('#mo-inhalt').innerHTML = h;
  berichtFuss(schritt);
  $('#modal').classList.add('on');
}
function pauseZeigen(d) {
  S.wartet = true; $('#lauf').classList.remove('on');
  $('#lauf span').textContent = 'Pause' + (d.meilensteine?.length ? ' – Meilenstein' : d.titel_naechster ? ' – weiter mit ' + d.titel_naechster : '');
  S.pauseMs = d.meilensteine || [];
  S.vorRueckbau = !!d.vor_rueckbau;
  if (d.schritte_fertig?.length) {
    const sf = d.schritte_fertig[d.schritte_fertig.length - 1];
    if ($('#modal').classList.contains('on') && S.bericht?.schritt === sf) berichtFuss(sf); else zeigeBericht(sf);
  } else zeigeMeilenstein(d);
}
function ablauf() { return $('[name=ablauf]:checked')?.value || 'meilensteine'; }
$$('[name=ablauf]').forEach((r) => r.onchange = () => post('/api/param', { ablauf: ablauf() }).then(() => toast(ablauf() === 'durchlauf' ? 'Durchlauf: Simulation läuft ohne Halt' : 'Meilensteine: hält, wenn ein Gewerk ein-/aussteigt, ein Werk startet/fertig ist oder ein Schritt endet')));
function zeigeMeilenstein(d) {
  $('#ms-zeit').textContent = dat(d.zeit);
  $('#ms-liste').innerHTML = d.meilensteine.map((m) => `<li>${esc(m)}</li>`).join('');
  $('#ms').classList.add('on');
  if (['terminplan', 'lebenszyklus'].includes(S.tab)) ladeTerminplan();
}
$('#ms-weiter').onclick = async () => { $('#ms').classList.remove('on'); S.wartet = null; await post('/api/sim-weiter'); };
$('#ms-durch').onclick = async () => {
  $$('[name=ablauf]').forEach((r) => r.checked = r.value === 'durchlauf');
  await post('/api/param', { ablauf: 'durchlauf' }); $('#ms').classList.remove('on'); await post('/api/sim-weiter');
};
$('#ms-stopp').onclick = async () => { $('#ms').classList.remove('on'); await anhalten(); };
async function berichtFuss(schritt) {
  const r = S.bericht; if (!r || r.schritt !== schritt) return;
  const st = await api('/api/sim-status');
  let f = `<button class="btn" id="mo-zwilling">Im Zwilling ansehen</button>`;
  if (st.wartet) f += `<button class="btn" id="mo-halt">Hier anhalten</button><button class="btn" id="mo-durch">Durchlaufen lassen</button><button class="btn pri" id="mo-weiter">▶ Weiter${st.naechster ? ': ' + esc(r.naechster_titel) + ' ausführen' : ' im Terminplan'}</button>`;
  else if (r.naechster && !st.laeuft && S.info?.stand === r.idx) f += `<button class="btn" id="mo-ok">Schließen</button><button class="btn pri" id="mo-next">▶ ${esc(r.naechster_titel)} ausführen</button>`;
  else f += `<button class="btn pri" id="mo-ok">Schließen</button>`;
  $('#mo-fuss').innerHTML = f;
  const zu = () => $('#modal').classList.remove('on');
  $('#mo-zwilling').onclick = () => { zu(); zeigeTab('zwilling'); };
  if ($('#mo-ok')) $('#mo-ok').onclick = zu;
  if ($('#mo-weiter')) $('#mo-weiter').onclick = async () => { zu(); S.wartet = null; await post('/api/sim-weiter'); };
  if ($('#mo-durch')) $('#mo-durch').onclick = async () => { zu(); $$('[name=ablauf]').forEach((x) => x.checked = x.value === 'durchlauf'); await post('/api/param', { ablauf: 'durchlauf' }); await post('/api/sim-weiter'); };
  if (S.vorRueckbau && st.wartet && !$('#mo-inhalt .rb-im')) {
    $('#mo-inhalt').insertAdjacentHTML('afterbegin', `<div class="ps-hint rb-im"><b>Vor dem Rückbau wird immer angehalten.</b> Lege jetzt fest, welche Bauteilarten rückgebaut werden:
      <div class="kats" id="rb-kats">${S.info.kategorien.map((k) => `<label class="chk"><input type="checkbox" value="${esc(k.kategorie)}" ${!S.info.param.rueckbau_kategorien || S.info.param.rueckbau_kategorien.includes(k.kategorie) ? 'checked' : ''}> ${esc(k.kategorie)} <span class="muted">(${k.anzahl})</span></label>`).join('')}</div>
      <label class="chk small"><input type="checkbox" id="rb-db" ${S.info.param.db_beim_rueckbau ? 'checked' : ''}> Ursprüngliche Datenbank beim Rückbau noch verfügbar</label></div>`);
    const w = $('#mo-weiter'); const alt = w.onclick;
    const speichern = async () => {
      const kats = $$('#rb-kats input').filter((i) => i.checked).map((i) => i.value);
      await post('/api/param', { rueckbau_kategorien: kats.length === S.info.kategorien.length ? null : kats, db_beim_rueckbau: $('#rb-db').checked });
    };
    w.onclick = async () => { await speichern(); S.vorRueckbau = false; await alt(); infoBald(); };
    if ($('#mo-durch')) { const ad = $('#mo-durch').onclick; $('#mo-durch').onclick = async () => { await speichern(); S.vorRueckbau = false; await ad(); infoBald(); }; }
  }
  if (S.pauseMs?.length && st.wartet && !$('#mo-inhalt .ms-im')) $('#mo-inhalt').insertAdjacentHTML('afterbegin', `<div class="ps-hint ms-im"><b>Gleichzeitig im Terminplan:</b> ${S.pauseMs.map(esc).join(' · ')}</div>`);
  if ($('#mo-halt')) $('#mo-halt').onclick = async () => { zu(); await anhalten(); };
  if ($('#mo-next')) $('#mo-next').onclick = () => { zu(); starte(r.naechster); };
}
$('#mo-zu').onclick = () => $('#modal').classList.remove('on');
document.addEventListener('click', (e) => { const b = e.target.closest('[data-bericht]'); if (b) zeigeBericht(b.dataset.bericht); });
document.addEventListener('click', (e) => { if (e.target.closest('#mo-inhalt [data-akte]')) $('#modal').classList.remove('on'); }, true);

// ====================================================================== Scan-Ansicht je Rolle
let MATRIX = null;
async function renderScan() {
  if (!MATRIX) MATRIX = await api('/api/rollen');
  const sr = $('#sa-rolle'), ss = $('#sa-stand');
  if (!sr.options.length) sr.innerHTML = MATRIX.rollen.map((r) => `<option value="${r.k}">${r.icon} ${esc(r.titel)}</option>`).join('');
  const alt = ss.value;
  ss.innerHTML = [0, ...S.info.schritte.map((_, i) => i + 1)].filter((i) => i <= S.info.stand)
    .map((i) => `<option value="${i}">${i === 0 ? 'vor der Produktion (Planung)' : 'nach ' + esc(S.info.schritte[i - 1].titel)}</option>`).join('');
  ss.value = alt && +alt <= S.info.stand ? alt : String(S.info.stand);
  $('#sa-matrix').innerHTML = `<table class="t"><tr><th>Bereich</th>${MATRIX.rollen.map((r) => `<th title="${esc(r.titel)}" style="text-align:center">${r.icon}<br><span class="small">${esc(r.titel.split(' ')[0])}</span></th>`).join('')}</tr>` +
    MATRIX.bereiche.map((b) => `<tr><td>${esc(b.titel)}</td>${MATRIX.rollen.map((r) => `<td style="text-align:center" class="${MATRIX.lesen[b.k].includes(r.k) ? 'ok-t' : 'no-t'}">${MATRIX.lesen[b.k].includes(r.k) ? '✓' : '–'}</td>`).join('')}</tr>`).join('') +
    '</table><p class="small muted">Annahme für den Prototyp. Interne Felder (z. B. Fertigungsauftrag, Abweichung in mm) sehen nur die zuständigen Rollen. Offline gilt zusätzlich: nur was im Code selbst steht.</p>';
  scanAnsicht();
}
async function scanAnsicht() {
  const id = $('#k-bauteil').value; if (!id || !$('#sa-rolle').value) return;
  const on = $('[name=sa-on]:checked').value;
  let r;
  try { r = await api(`/api/scanansicht?bauteil_id=${encodeURIComponent(id)}&rolle=${$('#sa-rolle').value}&stand=${$('#sa-stand').value}&online=${on}`); }
  catch (e) { $('#sa-screen').innerHTML = `<div class="ps-hint">${esc(e.message)}</div>`; return; }
  const wert = (v) => Array.isArray(v) ? v.join(' · ') : typeof v === 'object' && v ? JSON.stringify(v) : String(v ?? '');
  let h = `<div class="ps-head"><small>${r.icon} ${esc(r.rolle_titel)} scannt</small><b>${esc(r.kennung || 'keine Kennung')}${r.version ? ' · v' + r.version : ''}</b>
    <small>Stand: ${esc(r.phase_titel)}${r.scan_phase ? ' · Scan in Phase ' + esc((S.info.schritte.find((x) => x.k === r.scan_phase) || {}).titel || '') : ''}</small></div>`;
  h += r.hinweise.map((x) => `<div class="ps-hint">${esc(x)}</div>`).join('');
  for (const b of r.bereiche) {
    h += `<div class="ps-sec ${b.sichtbar ? '' : 'zu'}"><h4>${esc(b.titel)}<span>${b.sichtbar ? '' : '🔒'}</span></h4>` +
      (b.sichtbar ? dl(Object.fromEntries(Object.entries(b.felder).slice(0, 12).map(([a, v]) => [a, wert(v).slice(0, 80)]))) : `<span class="muted">${esc(b.grund)}</span>`) + '</div>';
  }
  if (r.aktionen.length) h += `<div class="sec">Mögliche Aktionen</div><div class="ps-act">${r.aktionen.map((a) => `<span>${esc(a)}</span>`).join('')}</div>`;
  $('#sa-screen').innerHTML = h;
}
$('#sa-rolle').onchange = scanAnsicht; $('#sa-stand').onchange = scanAnsicht;
$$('[name=sa-on]').forEach((r) => r.onchange = scanAnsicht);

// ====================================================================== Terminplan (mitlaufend)
let tpTimer = null, tpLetzt = 0;
function terminplanBald() {
  if (!['terminplan', 'lebenszyklus'].includes(S.tab)) return;
  clearTimeout(tpTimer);
  const warte = Math.max(0, 700 - (Date.now() - tpLetzt));
  tpTimer = setTimeout(ladeTerminplan, warte);
}
const TP_FARBE = { 'Produktion (Werke)': '#8e86d6', 'Anlieferung': '#4a90d9', 'Einbau (Gewerke)': '#2f9e78' };
async function ladeTerminplan() {
  tpLetzt = Date.now();
  let r; try { r = await api('/api/terminplan'); } catch (_) { return; }
  if (S.tab === 'terminplan') { $('#tp-gross').innerHTML = gantt(r, false); tpTabelle(r); }
  if (S.tab === 'lebenszyklus') $('#tp-mini').innerHTML = gantt(r, true);
}
function gantt(r, mini) {
  const zs0 = mini ? r.zeilen.filter((z) => z.gruppe === 'Einbau (Gewerke)') : r.zeilen;
  if (!zs0.length) return '<p class="muted">Kein Modell geladen.</p>';
  // Gruppenüberschriften als eigene Zeilen
  const zs = []; let gr = null;
  for (const z of zs0) { if (!mini && z.gruppe !== gr) { gr = z.gruppe; zs.push({ kopf: gr }); } zs.push(z); }
  const t = (x) => x ? new Date(x).getTime() : null;
  const alle = zs0.flatMap((z) => [t(z.soll_von), t(z.soll_bis), t(z.ist_von), t(z.ist_bis)]).filter(Boolean);
  const t0 = Math.min(...alle) - 864e5, t1 = Math.max(...alle) + 864e5;
  const L = mini ? 130 : 190, R = mini ? 10 : 110, W = 1100, rowH = mini ? 18 : 24, top = 26;
  const x = (v) => L + (v - t0) / (t1 - t0) * (W - L - R);
  const H = top + zs.length * rowH + 8;
  let g = `<svg class="gantt" viewBox="0 0 ${W} ${H}" width="100%">`;
  const tag = 864e5; let d = new Date(t0); d.setHours(0, 0, 0, 0); while (d.getDay() !== 1) d = new Date(d.getTime() + tag);
  for (let w = d.getTime(); w < t1; w += 7 * tag) {
    g += `<line x1="${x(w)}" y1="${top - 6}" x2="${x(w)}" y2="${H - 4}" class="g-grid"/><text x="${x(w) + 3}" y="${top - 10}" class="g-ax">KW ${kw(new Date(w))} · ${new Date(w).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' })}</text>`;
  }
  zs.forEach((z, i) => {
    const y = top + i * rowH;
    if (z.kopf) {
      g += `<rect x="0" y="${y + 2}" width="${W}" height="${rowH - 4}" class="g-kopfbg"/><circle cx="10" cy="${y + rowH / 2}" r="5" style="fill:${TP_FARBE[z.kopf]}"/><text x="22" y="${y + rowH * .68}" class="g-kopf">${esc(z.kopf)}</text>`;
      return;
    }
    const c = TP_FARBE[z.gruppe];
    g += `<text x="${L - 8}" y="${y + rowH * .68}" text-anchor="end" class="g-lab">${esc(z.name.length > (mini ? 18 : 26) ? z.name.slice(0, mini ? 17 : 25) + '…' : z.name)}</text>`;
    if (z.soll_von) g += `<rect x="${x(t(z.soll_von))}" y="${y + rowH * .18}" width="${Math.max(3, x(t(z.soll_bis)) - x(t(z.soll_von)))}" height="${rowH * .64}" rx="3" style="fill:${c};opacity:.18;stroke:${c};stroke-opacity:.5"><title>Soll ${dat(z.soll_von)} – ${dat(z.soll_bis)}</title></rect>`;
    if (z.ist_von) g += `<rect x="${x(t(z.ist_von))}" y="${y + rowH * .32}" width="${Math.max(3, x(t(z.ist_bis)) - x(t(z.ist_von)))}" height="${rowH * .36}" rx="2" style="fill:${c}"><title>${esc(z.name)}: Ist ${dat(z.ist_von)} – ${dat(z.ist_bis)} (${z.fertig}/${z.gesamt})</title></rect>`;
    if (!mini) g += `<text x="${W - R + 10}" y="${y + rowH * .68}" class="g-st">${z.status === 'fertig' ? '✓ fertig' : z.status === 'läuft' ? `▶ ${z.fertig}/${z.gesamt}` : '○ offen'}</text>`;
  });
  if (r.simzeit) { const xn = x(t(r.simzeit)); if (xn >= L && xn <= W - R) g += `<line x1="${xn}" y1="${top - 6}" x2="${xn}" y2="${H - 4}" class="g-now"/><text x="${xn + 3}" y="${H - 2}" class="g-nowt">${dat(r.simzeit)}</text>`; }
  return g + '</svg>';
}
function kw(d) { const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())); const n = t.getUTCDay() || 7; t.setUTCDate(t.getUTCDate() + 4 - n); const y0 = new Date(Date.UTC(t.getUTCFullYear(), 0, 1)); return Math.ceil(((t - y0) / 864e5 + 1) / 7); }
function tpTabelle(r) {
  $('#tp-stand').textContent = r.simzeit ? 'Simulationszeit ' + dat(r.simzeit) : r.stand >= 3 ? 'Bauphase abgeschlossen' : 'Bauphase noch nicht (vollständig) simuliert';
  const zs = r.zeilen.filter((z) => z.gruppe === 'Einbau (Gewerke)');
  $('#tp-tab').innerHTML = `<table class="t"><tr><th>Gewerk</th><th>Einstieg Soll</th><th>Ausstieg Soll</th><th>Einstieg Ist</th><th>Ausstieg Ist</th><th class="num">Bauteile</th><th>Status</th></tr>` +
    zs.map((z) => `<tr><td><b>${esc(z.name)}</b></td><td>${dat(z.soll_von)}</td><td>${dat(z.soll_bis)}</td><td>${dat(z.ist_von)}</td><td>${dat(z.ist_bis)}</td>
      <td class="num">${z.fertig}/${z.gesamt}</td><td><span class="pill ${z.status === 'fertig' ? 'ok' : z.status === 'läuft' ? 'mid' : ''}">${z.status}</span></td></tr>`).join('') + '</table>';
}

// ====================================================================== IFC-Export (immer aktueller Stand)
function renderIfcExport() {
  const I = S.info, sel = $('#ifc-stand');
  sel.innerHTML = [...Array(I.stand + 1).keys()].reverse().map((i) => `<option value="${i}">${i === I.stand ? 'aktueller Stand – ' : ''}${i === 0 ? 'Planung (vor Produktion)' : 'nach ' + esc(I.schritte[i - 1].titel)}</option>`).join('');
  const upd = () => {
    const st = sel.value;
    $('#ifc-bau').href = `/api/export/modell.ifc?modus=bautenstand&stand=${st}`;
    $('#ifc-alle').href = `/api/export/modell.ifc?modus=alle&stand=${st}`;
    $('#ifc-info').textContent = +st === 0 ? 'Planung: im Bautenstand ist noch nichts eingebaut – nimm „Alle Bauteile“ für das Soll-Modell.' : '';
  };
  sel.onchange = upd; upd();
}

// ====================================================================== Studien-Modus
let ST_OPT = null, stTimer = null;
const ST_VAR = ['fest', 'punktcode', 'punktoffline'];
const ST_FARBE = { fest: '#4a90d9', punktcode: '#2f9e78', punktoffline: '#e0a526' };
async function renderStudie() {
  if (!ST_OPT) {
    ST_OPT = await api('/api/studie/optionen');
    const grp = {};
    ST_OPT.szenarien.forEach((z) => (grp[z.gruppe] = grp[z.gruppe] || []).push(z));
    $('#st-sz').innerHTML = Object.entries(grp).map(([g, zs]) => `<div class="small muted" style="margin-top:6px">${esc(g)}</div>` +
      zs.map((z) => `<label class="chk small"><input type="checkbox" value="${z.k}" ${z.k === 'basis' ? 'checked disabled' : 'checked'}> ${esc(z.titel)}</label>`).join('')).join('');
  }
  studieLaden();
}
async function studieLaden() {
  const r = await api('/api/studie');
  const st = r.status;
  $('#st-bar').style.width = st.gesamt ? (100 * st.fertig / st.gesamt) + '%' : '0';
  $('#st-info').textContent = st.laeuft ? `läuft … ${st.fertig} von ${st.gesamt} Läufen` : st.fehler ? 'Fehler: ' + st.fehler :
    st.gesamt ? `fertig: ${st.gesamt} Läufe in ${st.dauer_s} s` : 'noch keine Studie gerechnet';
  $('#st-start').disabled = !!st.laeuft;
  clearTimeout(stTimer);
  if (st.laeuft) { stTimer = setTimeout(studieLaden, 500); return; }
  if (r.ergebnis) zeigeStudie(r.ergebnis);
}
$('#st-start').onclick = async () => {
  const sz = $$('#st-sz input').filter((i) => i.checked).map((i) => i.value);
  if (!pruefOk()) return;
  try { await post('/api/studie', { seeds: +$('#st-seeds').value, szenarien: sz }); $('#st-erg').innerHTML = ''; studieLaden(); } catch (e) { toast(e.message, 1); }
};
$('#st-stopp').onclick = () => post('/api/studie/abbrechen');
function fmtSt(x, e) { if (!x) return '–'; return `${num(x.mittel, 1)}${e === '%' ? ' %' : ''} <span class="muted small">± ${num(x.sd, 1)}</span>`; }
function zeigeStudie(E) {
  const V = E.varianten, K = E.kennzahlen, Z = Object.keys(E.szenarien);
  const sel = S.stKz || 'voll_rueckbau';
  let h = `<div class="card"><div class="card-h"><h3>Versuchsaufbau (Text für die Methodik)</h3><button class="btn sm" id="st-copy">Text kopieren</button></div>
    <p id="st-meth" class="st-text">${esc(E.methodik)}</p>
    <div class="row"><a class="btn pri sm" href="/api/export/studie_zusammenfassung.csv">CSV: Zusammenfassung</a><a class="btn sm" href="/api/export/studie_laeufe.csv">CSV: alle ${E.n_laeufe} Läufe</a><a class="btn sm" href="/api/export/studie.json">JSON</a></div></div>`;
  // Basis-Tabelle
  h += `<div class="card"><div class="card-h"><h3>Ergebnisse – Basisszenario (Mittelwert ± Standardabweichung, n = ${E.seeds})</h3></div><div class="tscroll"><table class="t">
    <tr><th>Kennzahl</th>${ST_VAR.map((v) => `<th class="num"><i class="dot" style="background:${ST_FARBE[v]}"></i>${esc(V[v])}</th>`).join('')}<th class="num">Spannweite</th></tr>` +
    Object.entries(K).map(([k, d]) => { const c = ST_VAR.map((v) => E.zusammenfassung['basis|' + v][k]);
      return `<tr><td>${esc(d.titel)} <span class="muted small">[${d.einheit}]</span></td>${c.map((x) => `<td class="num">${fmtSt(x, d.einheit)}</td>`).join('')}
        <td class="num small muted">${c.map((x) => x ? `${num(x.min, 0)}–${num(x.max, 0)}` : '–').join(' · ')}</td></tr>`; }).join('') + '</table></div></div>';
  // Szenarien-Diagramm
  h += `<div class="card"><div class="card-h"><h3>Szenarien & Sensitivität</h3><select id="st-kz">${Object.entries(K).map(([k, d]) => `<option value="${k}" ${k === sel ? 'selected' : ''}>${esc(d.titel)}</option>`).join('')}</select></div>
    <div id="st-chart"></div><div class="tscroll" id="st-sztab"></div></div>`;
  // Robustheit
  h += `<div class="card"><div class="card-h"><h3>Robustheit der Rangfolge</h3><span class="muted small">Rangfolge: links = besser · „=“ gleichauf (≤ 0,5 Prozentpunkte bzw. 2 %)</span></div><div class="tscroll"><table class="t">
    <tr><th>Kennzahl</th><th>Rangfolge im Basisszenario</th><th class="num">gleiche Rangfolge in</th><th>Beste Variante auch im Einzellauf (Basis)</th></tr>` +
    Object.entries(E.robustheit).map(([k, r]) => { const sr = (E.seed_rangfolge[k] || {}).basis || {};
      return `<tr><td>${esc(K[k].titel)}</td><td><b>${esc(r.basis || '–')}</b></td><td class="num">${r.gleich.length} von ${Z.length} Szenarien</td>
        <td>${sr.anteil == null ? esc(sr.beste || '–') : `${esc(sr.beste)}: ${sr.anteil} % der Läufe`}</td></tr>`; }).join('') + '</table></div>' +
    `<details style="margin-top:8px"><summary class="muted small" style="cursor:pointer">Rangfolge je Szenario anzeigen</summary><table class="t">${Object.entries(E.robustheit).map(([k, r]) =>
      `<tr><td colspan="2"><b>${esc(K[k].titel)}</b></td></tr>` + Z.map((z) => `<tr><td class="small">${esc(E.szenarien[z])}</td><td class="small ${r.szenarien[z] === r.basis ? '' : 'abw'}">${esc(r.szenarien[z] || '–')}</td></tr>`).join('')).join('')}</table></details></div>`;
  $('#st-erg').innerHTML = h;
  $('#st-copy').onclick = () => { navigator.clipboard?.writeText(E.methodik); toast('Methodik-Text kopiert'); };
  $('#st-kz').onchange = () => { S.stKz = $('#st-kz').value; szenarioChart(E, S.stKz); };
  szenarioChart(E, sel);
}
function szenarioChart(E, k) {
  const Z = Object.keys(E.szenarien), d = E.kennzahlen[k];
  const werte = Z.flatMap((z) => ST_VAR.map((v) => E.zusammenfassung[z + '|' + v][k]).filter(Boolean));
  const ymax = Math.max(1, ...werte.map((x) => x.mittel + x.ki95)) * 1.1;
  const W = 1100, H = 330, L = 120, B = 120, T = 14, grpW = (W - L - 20) / Z.length, bw = Math.min(22, grpW / 4.2);
  const y = (v) => H - B - v / ymax * (H - T - B);
  let g = `<svg viewBox="0 0 ${W} ${H}" width="100%" class="st-svg">`;
  for (let i = 0; i <= 4; i++) { const v = ymax * i / 4; g += `<line x1="${L}" x2="${W - 20}" y1="${y(v)}" y2="${y(v)}" class="k-grid"/><text x="${L - 6}" y="${y(v) + 3}" text-anchor="end" class="k-ax">${num(v, v < 10 ? 1 : 0)}</text>`; }
  Z.forEach((z, zi) => {
    const x0 = L + zi * grpW + grpW / 2 - 1.5 * bw;
    ST_VAR.forEach((v, vi) => { const s = E.zusammenfassung[z + '|' + v][k]; if (!s) return;
      const x = x0 + vi * bw;
      g += `<rect x="${x}" y="${y(s.mittel)}" width="${bw - 3}" height="${Math.max(0, y(0) - y(s.mittel))}" rx="2" style="fill:${ST_FARBE[v]}"><title>${esc(E.varianten[v])}: ${num(s.mittel, 1)} ± ${num(s.ki95, 1)} (95-%-KI)</title></rect>`;
      if (s.ki95 > 0) { const cx = x + (bw - 3) / 2; g += `<line x1="${cx}" x2="${cx}" y1="${y(s.mittel + s.ki95)}" y2="${y(Math.max(0, s.mittel - s.ki95))}" class="st-err"/><line x1="${cx - 3}" x2="${cx + 3}" y1="${y(s.mittel + s.ki95)}" y2="${y(s.mittel + s.ki95)}" class="st-err"/>`; }
    });
    const lab = E.szenarien[z].replace(/ \(.*\)/, '');
    g += `<text transform="translate(${L + zi * grpW + grpW / 2 + 6},${H - B + 12}) rotate(-30)" text-anchor="end" class="k-ax" style="font-size:10px">${esc(lab.length > 28 ? lab.slice(0, 27) + '…' : lab)}</text>`;
  });
  g += `<text x="12" y="${T + (H - T - B) / 2}" transform="rotate(-90 12 ${T + (H - T - B) / 2})" text-anchor="middle" class="k-ax">${esc(d.titel)} [${d.einheit}]</text></svg>`;
  g += `<div class="legende">${ST_VAR.map((v) => `<span><i style="background:${ST_FARBE[v]}"></i>${esc(E.varianten[v])}</span>`).join('')}<span>Fehlerbalken: 95-%-Konfidenzintervall des Mittelwerts</span></div>`;
  $('#st-chart').innerHTML = g;
  $('#st-sztab').innerHTML = `<table class="t"><tr><th>Szenario</th>${ST_VAR.map((v) => `<th class="num">${esc(E.varianten[v])}</th>`).join('')}<th>Rangfolge</th></tr>` +
    Z.map((z) => `<tr><td>${esc(E.szenarien[z])}</td>${ST_VAR.map((v) => { const s = E.zusammenfassung[z + '|' + v][k]; return `<td class="num">${s ? `${num(s.mittel, 1)} <span class="muted small">± ${num(s.ki95, 1)}</span>` : '–'}</td>`; }).join('')}
      <td class="small">${esc((E.robustheit[k] || {}).szenarien?.[z] || '')}</td></tr>`).join('') + '</table>';
}

// ====================================================================== Vergleich
async function renderVergleich(neu) {
  $('#vgl').innerHTML = '<p class="muted">rechne …</p>';
  if (neu) await post('/api/param', {});
  const v = await api('/api/vergleich');
  const cols = Object.values(v);
  const name = { fest: 'QR dauerhaft', punktcode: 'Punktraster online', punktoffline: 'Punktraster offline' };
  const kopf = cols.map((c) => `<th class="${c.variante === S.info.variante ? 'hl' : ''}">${name[c.variante]}<br><span class="muted small">${c.db_beim_rueckbau ? 'DB beim Rückbau da' : 'DB beim Rückbau weg'}</span></th>`).join('');
  const zelle = (p, c) => `<td class="${c.variante === S.info.variante ? 'hl' : ''}"><div class="vgl-cell"><span>${p == null ? '–' : num(p, 0) + ' %'}</span>${p == null ? '' : `<div class="bar-p"><i style="width:${p}%;background:${infoFarbe(p)}"></i></div>`}</div></td>`;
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
  h += `<tr><td colspan="2"><b>Punktraster: Nachdrucke · Ø belegt · Raster voll</b></td>${cols.map((c) => `<td class="num ${c.variante === S.info.variante ? 'hl' : ''}">${c.raster ? `${c.raster.nachdrucke} · ${c.raster.bytes_mittel} B · ${c.raster.raster_voll}` : '–'}</td>`).join('')}</tr>`;
  $('#vgl').innerHTML = h + '</table>';
}
$('#btn-vgl').onclick = () => { if (pruefOk()) renderVergleich(true); };

// ====================================================================== Simulationsdaten
async function renderDB() {
  const r = await api('/api/db/statistik');
  $('#db-sys').innerHTML = r.systeme.map((x) => `<table class="t">${Object.entries(x.objekte || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${num(v.eintraege)}</td></tr>`).join('')}</table>`).join('');
  $('#db-kette').innerHTML = `<p>Hash-Kette der Ereignisse: <span class="pill ${r.kette.ok ? 'ok' : 'no'}">${r.kette.ok ? 'unverändert' : 'manipuliert bei #' + r.kette.fehler_bei}</span> ${r.kette.geprueft} Ereignisse geprüft (SHA-256, jedes Ereignis enthält den Hash des vorigen).</p>`;
}
$('#btn-db').onclick = renderDB;

// ====================================================================== Start
(async () => {
  try { await ladeInfo(); } catch (e) { toast('Server nicht erreichbar: ' + e.message, 1); return; }
  await ladeGeometrie();
  await ladeLive();
  try { ticker(await api('/api/ereignisse?limit=40')); } catch (_) { }
  verbinde();
  zeigeTab('start');   // beim Öffnen immer das Dashboard
})();
