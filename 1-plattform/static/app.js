// Digitale Begleitkarte – Prototyp-Oberfläche
// 3D-Zwilling (three.js), Prozesssteuerung, Begleitkarte mit QR-Code, Ereignis-Log.
import * as THREE from 'three';
import { OrbitControls } from '/static/vendor/OrbitControls.js';

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (r.status === 401) { location.href = '/login?next=/'; throw new Error('Bitte anmelden'); }
  if (!r.ok) {
    let t = r.statusText;
    try { t = (await r.json()).detail || t; } catch (_) { /* ignore */ }
    throw new Error(t);
  }
  return r.json();
}
const post = (p, body) => api(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });

// ------------------------------------------------------------------ Status / Farben
const STATUS = [
  { k: 'geplant', label: 'geplant (Soll)', color: null },
  { k: 'sensorisch_bestaetigt', label: 'verlegt/montiert, Sensor ok', color: '#EF9F27' },
  { k: 'abweichend', label: 'abweichend / Issue', color: '#E24B4A' },
  { k: 'extern_verifiziert', label: 'Scan verifiziert', color: '#1D9E75' },
  { k: 'abgenommen', label: 'abgenommen (Betrieb)', color: '#B5583A' },
  { k: 'in_pruefung', label: 'in Prüfung (Charge)', color: '#7F77DD' },
  { k: 'beschaedigt', label: 'beschädigt', color: '#6E1A1A' },
  { k: 'ausgebaut', label: 'ausgebaut (Umbau)', color: null },
  { k: 'rueckgebaut', label: 'rückgebaut', color: null },
];
const HIGHLIGHT = new THREE.Color('#F2D13A');
const LINTEL_DONE = new THREE.Color('#9A948A');
const PALLET_COL = { ziegel: '#B5583A', ausgleich: '#C9806A', sturz: '#8C8C84', moertel: '#D9D2C3' };

$('#legend').innerHTML = STATUS.filter((s) => s.k !== 'rueckgebaut').map((s) =>
  `<div><i style="background:${s.color || 'transparent'};border:1px ${s.color ? 'solid' : 'dashed'} ${s.color || '#9aa3a8'}"></i>${s.label}</div>`).join('') +
  `<div><i style="background:#F2D13A"></i>markierte Charge</div>`;

// ------------------------------------------------------------------ three.js
const canvas = $('#three');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 500);
camera.up.set(0, 0, 1);
camera.position.set(14, -16, 12);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8478, 1.1));
const sun = new THREE.DirectionalLight(0xffffff, 1.4);
sun.position.set(10, -14, 22);
scene.add(sun);
const world = new THREE.Group();
scene.add(world);

function resize() {
  const r = canvas.parentElement.getBoundingClientRect();
  renderer.setSize(r.width, r.height, false);
  camera.aspect = r.width / Math.max(r.height, 1);
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(canvas.parentElement);
(function loop() { controls.update(); renderer.render(scene, camera); requestAnimationFrame(loop); })();

function textSprite(text, size = 0.5, color = '#3d3d3a') {
  const c = document.createElement('canvas');
  const ctx = c.getContext('2d');
  ctx.font = '600 44px system-ui, sans-serif';
  const w = ctx.measureText(text).width + 30;
  c.width = w; c.height = 64;
  ctx.font = '600 44px system-ui, sans-serif';
  ctx.fillStyle = 'rgba(255,255,255,0.82)';
  ctx.fillRect(0, 0, w, 64);
  ctx.fillStyle = color;
  ctx.fillText(text, 15, 46);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false }));
  s.scale.set(size * w / 64, size, 1);
  s.renderOrder = 10;
  return s;
}

// ------------------------------------------------------------------ Modell
const M = { els: [], base: [], solid: null, ghost: null, ctx: null, bbox: null, codes: '', highlight: new Set(),
  products: {}, pallets: [], palBase: null, palLoad: null, palIndex: [], robots: {}, labels: null, sel: null, selBox: null, minZ: 0 };
const ZERO = new THREE.Matrix4().makeScale(0, 0, 0);
const unitBox = new THREE.BoxGeometry(1, 1, 1);

function clearWorld() {
  while (world.children.length) world.remove(world.children[0]);
}

async function loadModel() {
  const data = await api('/api/model');
  clearWorld();
  M.els = data.elements; M.products = data.products; M.codes = ''; M.highlight.clear(); M.sel = null;
  if (!M.els.length) { M.solid = M.ghost = null; return; }
  const n = M.els.length;
  M.solid = new THREE.InstancedMesh(unitBox, new THREE.MeshStandardMaterial({ roughness: 0.85 }), n);
  M.ghost = new THREE.InstancedMesh(unitBox, new THREE.MeshBasicMaterial({ color: 0x9fb0ba, transparent: true, opacity: 0.16, depthWrite: false }), n);
  M.base = [];
  const box = new THREE.Box3();
  M.minZ = Infinity;
  M.els.forEach((e, i) => {
    const m = new THREE.Matrix4().set(...e.m);
    const [l, t, h] = e.d;
    const inst = m.clone().multiply(new THREE.Matrix4().makeTranslation(l / 2, t / 2, h / 2)).multiply(new THREE.Matrix4().makeScale(l, t, h));
    M.base.push({ m, inst, l, t, h });
    M.ghost.setMatrixAt(i, inst);
    M.solid.setMatrixAt(i, ZERO);
    M.solid.setColorAt(i, new THREE.Color('#ffffff'));
    const p = new THREE.Vector3().setFromMatrixPosition(inst);
    box.expandByPoint(p);
    M.minZ = Math.min(M.minZ, e.m[11]);
  });
  M.solid.instanceMatrix.needsUpdate = true;
  world.add(M.ghost, M.solid);
  // Kontext (Bodenplatte, weitere Bauteile aus der IFC)
  const ctxMat = new THREE.MeshStandardMaterial({ color: 0xcfccc4, roughness: 0.95 });
  // v4: Bauteile der Gewerke (aus dem IFC) bekommen ein eigenes Material und werden nach Status eingefärbt
  M.bt = data.bauteile || []; M.btIdx = Object.fromEntries(M.bt.map((b, i) => [b.g, i])); M.btMesh = []; M.btCodes = '';
  (data.context || []).forEach((c) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(c.v, 3));
    g.setIndex(c.f);
    g.computeVertexNormals();
    const bi = M.btIdx[c.guid];
    const mat = bi !== undefined ? new THREE.MeshStandardMaterial({ color: 0x9fb0ba, roughness: 0.85, transparent: true, opacity: 0.16, depthWrite: false })
      : c.cls === 'IfcSlab' ? ctxMat : new THREE.MeshStandardMaterial({ color: 0xd9d6ce, roughness: 0.9, transparent: true, opacity: 0.55 });
    const mesh = new THREE.Mesh(g, mat);
    if (bi !== undefined) { M.btMesh[bi] = mesh; mesh.userData.bt = bi; }
    mesh.userData = { ...mesh.userData, ctx: c };
    world.add(mesh);
    g.computeBoundingBox();
    box.union(g.boundingBox);
  });
  M.bbox = box;
  const size = box.getSize(new THREE.Vector3());
  const centre = box.getCenter(new THREE.Vector3());
  const grid = new THREE.GridHelper(Math.max(60, size.x * 4), 60, 0xb8b4aa, 0xd8d4ca);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(centre.x, centre.y - 4, M.minZ - 0.27);
  world.add(grid);
  // Beschriftungen der Bereiche
  const lab = (t, x, y) => { const s = textSprite(t, 0.42); s.position.set(x, y, M.minZ + 2.2); world.add(s); };
  lab('Ziegelwerk A (Fertigung)', box.min.x - 13, box.min.y + 1);
  lab('Lagerzonen Baustelle', box.min.x + 3, box.min.y - 3.2);
  lab('Zufahrt / Warenannahme', box.max.x + 4.5, box.min.y - 2.5);
  lab('Arbeitsbereich R1', box.max.x + 2.3, box.max.y + 0.4);
  lab('Arbeitsbereich R2', box.min.x - 3.3, box.max.y + 0.4);
  // Roboter
  M.robots = {};
  [['R1', 0x00706a], ['R2', 0x185fa5]].forEach(([id, col]) => {
    const g = new THREE.Group();
    g.up.set(0, 0, 1);
    const mat = new THREE.MeshStandardMaterial({ color: col, roughness: 0.5 });
    const baseM = new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.38, 0.3, 24), mat); baseM.rotation.x = Math.PI / 2; baseM.position.z = 0.15;
    const col1 = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.16, 1.5), mat); col1.position.z = 1.0;
    const arm = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.9, 0.12), mat); arm.position.set(0, -0.4, 1.7);
    g.add(baseM, col1, arm);
    const s = textSprite(id, 0.4, '#' + col.toString(16).padStart(6, '0')); s.position.z = 2.3; g.add(s);
    g.userData = { arm };
    world.add(g);
    M.robots[id] = g;
  });
  M.selBox = new THREE.LineSegments(new THREE.EdgesGeometry(unitBox), new THREE.LineBasicMaterial({ color: 0x111111 }));
  M.selBox.matrixAutoUpdate = false; M.selBox.visible = false;
  world.add(M.selBox);
  // Kamera
  const d = Math.max(size.x, size.y, 6);
  controls.target.copy(centre);
  camera.position.set(centre.x + d * 0.6, centre.y - d * 2.6, centre.z + d * 1.9);
  camera.near = 0.05; camera.far = d * 40; camera.updateProjectionMatrix();
  M.palBase = M.palLoad = null;
  await loadPallets(true);
}

function colorFor(i, code) {
  if (M.highlight.has(i)) return HIGHLIGHT;
  const e = M.els[i];
  if (e.k === 'sturz' && code === 4) return LINTEL_DONE;
  return new THREE.Color(STATUS[code].color || '#ffffff');
}

function applyStatus(codes, force = false) {
  if (!M.solid || codes.length !== M.els.length) return;
  let ch = false;
  for (let i = 0; i < codes.length; i++) {
    if (!force && codes[i] === M.codes[i]) continue;
    ch = true;
    const c = +codes[i];
    const b = M.base[i].inst;
    if (c === 7 || c === 8) { M.solid.setMatrixAt(i, ZERO); M.ghost.setMatrixAt(i, c === 7 ? ZERO : ZERO); }
    else if (c === 0) { M.solid.setMatrixAt(i, ZERO); M.ghost.setMatrixAt(i, b); }
    else { M.solid.setMatrixAt(i, b); M.ghost.setMatrixAt(i, ZERO); M.solid.setColorAt(i, colorFor(i, c)); }
  }
  M.codes = codes;
  if (ch) {
    M.solid.instanceMatrix.needsUpdate = true; M.ghost.instanceMatrix.needsUpdate = true;
    if (M.solid.instanceColor) M.solid.instanceColor.needsUpdate = true;
    M.solid.computeBoundingSphere(); M.ghost.computeBoundingSphere();
  }
}

// ------------------------------------------------------------------ Paletten
async function loadPallets(force) {
  if (!M.bbox) return;
  const units = await api('/api/pallets');
  const key = JSON.stringify(units.map((u) => [u.status, u.qty_left, u.zone, u.slot, u.location]));
  if (!force && key === M.palKey) return;
  M.palKey = key;
  if (M.palBase) { world.remove(M.palBase); world.remove(M.palLoad); }
  const b = M.bbox;
  const counters = { werk: 0, ann: 0, R1: 0, R2: 0 };
  const placed = [];
  units.forEach((u) => {
    let x, y;
    if (u.status === 'im_werk') { const k = counters.werk++; x = b.min.x - 9 - (k % 8) * 1.25; y = b.min.y + 2.5 - Math.floor(k / 8) * 1.45; }
    else if (u.status === 'angenommen') { const k = counters.ann++; x = b.max.x + 4 + (k % 3) * 1.25; y = b.min.y - 4 - Math.floor(k / 3) * 1.45; }
    else if (u.status === 'gelagert' && u.zone) { const zi = u.zone.charCodeAt(0) - 65; x = b.min.x + zi * 2.8 + (u.slot % 2) * 1.25; y = b.min.y - 4.2 - Math.floor(u.slot / 2) * 1.45; }
    else if (u.status === 'bereitgestellt') {
      const r = (u.location || '').endsWith('R2') ? 'R2' : 'R1'; const k = counters[r]++;
      x = r === 'R1' ? b.max.x + 1.6 + (k % 2) * 1.25 : b.min.x - 2.9 - (k % 2) * 1.25; y = b.max.y - 0.8 - Math.floor(k / 2) * 1.45;
    } else return;
    placed.push({ u, x, y });
  });
  M.palIndex = placed;
  const n = Math.max(placed.length, 1);
  M.palBase = new THREE.InstancedMesh(unitBox, new THREE.MeshStandardMaterial({ color: 0x8b6a43, roughness: 0.9 }), n);
  M.palLoad = new THREE.InstancedMesh(unitBox, new THREE.MeshStandardMaterial({ roughness: 0.85 }), n);
  const z0 = M.minZ - 0.25;
  placed.forEach((p, i) => {
    const prod = M.products[p.u.gtin] || { kind: 'ziegel' };
    const frac = Math.max(0.06, p.u.qty_left / Math.max(p.u.qty, 1));
    const h = 0.95 * frac;
    M.palBase.setMatrixAt(i, new THREE.Matrix4().compose(new THREE.Vector3(p.x, p.y, z0 + 0.07), new THREE.Quaternion(), new THREE.Vector3(1.0, 1.2, 0.14)));
    M.palLoad.setMatrixAt(i, new THREE.Matrix4().compose(new THREE.Vector3(p.x, p.y, z0 + 0.14 + h / 2), new THREE.Quaternion(), new THREE.Vector3(0.96, 1.16, h)));
    M.palLoad.setColorAt(i, new THREE.Color(PALLET_COL[prod.kind] || '#B5583A'));
  });
  if (!placed.length) { M.palBase.count = 0; M.palLoad.count = 0; }
  world.add(M.palBase, M.palLoad);
}

// ------------------------------------------------------------------ Roboter
function updateRobots(robots) {
  const html = [];
  for (const id of ['R1', 'R2']) {
    const r = robots[id] || {};
    const g = M.robots[id];
    if (g && M.bbox) {
      let pos;
      if (r.element !== undefined && r.element !== null && M.base[r.element]) {
        const bb = M.base[r.element];
        const c = new THREE.Vector3().setFromMatrixPosition(bb.inst);
        const yAxis = new THREE.Vector3().setFromMatrixColumn(bb.m, 1).normalize();
        pos = c.clone().add(yAxis.multiplyScalar(bb.t / 2 + 0.75));
        pos.z = M.minZ;
        g.userData.arm.position.z = Math.min(2.6, Math.max(0.5, c.z - M.minZ + 0.25));
        g.lookAt(new THREE.Vector3(c.x, c.y, M.minZ));
        g.rotateZ(Math.PI);
      } else {
        pos = id === 'R1' ? new THREE.Vector3(M.bbox.max.x + 1.5, M.bbox.max.y + 1.4, M.minZ) : new THREE.Vector3(M.bbox.min.x - 1.5, M.bbox.max.y + 1.4, M.minZ);
      }
      g.position.copy(pos);
    }
    const prog = r.total ? ` · ${r.placed}/${r.total}` : '';
    const cfg = (STATE.robots_cfg || []).find((x) => x.id === id) || {};
    const mtag = cfg.mode === 'real' ? `<span class="m ${cfg.online ? 'on' : ''}">echt · ${cfg.online ? 'online' : 'offline'}</span>` : '<span class="m">sim</span>';
    html.push(`<div class="rob"><b class="${id.toLowerCase()}">${id}</b>${mtag} ${esc(r.status || '–')}${r.section !== undefined && r.section !== null ? ` · Abschnitt ${r.section + 1}` : ''}${prog}</div>`);
  }
  $('#robots').innerHTML = html.join('');
}

// Fertig verbaute Bauteile der Gewerke in Materialfarbe, sonst Statusfarbe wie bei den Ziegeln
const GW_COL = { beton: '#a7a9a6', fertigteile: '#b9bbb7', holzbau: '#c8a172', fenster: '#7fa9c4', fassade: '#ece6da', trockenbau: '#e3e1dc', tga: '#8b98a6', stahlbau: '#6f7c86', glas: '#9cc7dd', ausbau: '#c9b79c' };
function applyGw(codes) {
  if (!M.btMesh || !codes || codes === M.btCodes) return;
  M.btCodes = codes;
  for (let i = 0; i < codes.length; i++) {
    const m = M.btMesh[i]; if (!m) continue;
    const c = +codes[i]; const mat = m.material; const b = M.bt[i];
    const ghost = c === 0 || c === 7 || c === 8;
    m.visible = c !== 7 && c !== 8;
    mat.transparent = ghost || b.k === 'fenster';
    mat.opacity = ghost ? 0.16 : (b.k === 'fenster' ? 0.75 : 1);
    mat.depthWrite = !ghost;
    mat.color.set(ghost ? '#9fb0ba' : c === 4 ? (GW_COL[b.gw] || '#cccccc') : (STATUS[c].color || '#cccccc'));
    mat.needsUpdate = true;
  }
}

// ------------------------------------------------------------------ Auswahl (Klick)
const ray = new THREE.Raycaster();
const PICK_QS = new URLSearchParams(location.search);
let downAt = null;
canvas.addEventListener('pointerdown', (e) => { downAt = [e.clientX, e.clientY]; });
canvas.addEventListener('pointerup', (e) => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 4) return;
  if (PICK_QS.has('pick')) { pickAt(e); return; }
  if (PICK_QS.has('mark')) return;
  const r = canvas.getBoundingClientRect();
  const v = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(v, camera);
  const targets = [M.solid, M.ghost, M.palLoad, M.palBase, ...(M.btMesh || []).filter((m) => m && m.visible)].filter(Boolean);
  const hits = ray.intersectObjects(targets, false).filter((h) => h.instanceId !== undefined || h.object.userData.bt !== undefined);
  if (!hits.length) return;
  const h = hits[0];
  if (h.object.userData.bt !== undefined) { M.selBox.visible = false; openCard('el', M.bt[h.object.userData.bt].g); return; }
  if (h.object === M.solid || h.object === M.ghost) selectElement(h.instanceId);
  else { const p = M.palIndex[h.instanceId]; if (p) openCard('sscc', p.u.sscc); }
});

function selectElement(i) {
  M.sel = i;
  M.selBox.matrix.copy(M.base[i].inst).multiply(new THREE.Matrix4().makeScale(1.02, 1.04, 1.04));
  M.selBox.visible = true;
  openCard('el', M.els[i].g);
}

// ------------------------------------------------------------------ Begleitkarte
const CARD = { kind: null, key: null, mode: 'url', lastLoad: 0, lastEvents: -1 };

async function openCard(kind, key) {
  CARD.kind = kind; CARD.key = key;
  if (kind !== 'el') M.selBox && (M.selBox.visible = false);
  await renderCard();
}

async function renderCard() {
  if (!CARD.kind) return;
  let c;
  try { c = await api(`/api/card?kind=${CARD.kind}&key=${encodeURIComponent(CARD.key)}`); }
  catch (err) { $('#card').innerHTML = `<p class="err">${esc(err.message)}</p>`; return; }
  CARD.lastLoad = Date.now();
  const qrSrc = `/api/qr?kind=${CARD.kind}&key=${encodeURIComponent(CARD.key)}&mode=${CARD.mode}&scale=6&t=${Date.now()}`;
  const vmax = 40;
  const spark = c.qr_versions.map((v) => `<i class="${v === null ? 'over' : ''}" style="height:${Math.round(((v ?? vmax) / vmax) * 100)}%" title="${v === null ? 'zu groß' : 'Version ' + v}"></i>`).join('');
  const curV = CARD.mode === 'url' ? c.qr_version_url : (c.qr_versions[c.qr_versions.length - 1] ?? '> 40');
  const K = c.kennung || { variante: 'fest' }; const tip = K.variante !== 'fest';
  const head = Object.entries(c.head).map(([k, v]) => `<tr><th>${esc(k)}</th><td class="${k === 'Ist-Pose' || k === 'IFC-GlobalId' || k === 'Prüfwerte' ? 'mono' : ''}">${esc(v)}</td></tr>`).join('');
  const links = [];
  if (CARD.kind === 'el' || CARD.kind === 'sscc' || CARD.kind === 'lot') {
    const lotKey = CARD.kind === 'lot' ? CARD.key : null;
    links.push(`<button class="btn ghost" id="cHi">Charge im Modell markieren</button>`);
  }
  if (c.head['Palette (SSCC)'] && c.head['Palette (SSCC)'] !== '–') links.push(`<button class="btn ghost" data-open="sscc:${esc(c.head['Palette (SSCC)'])}">Palette</button>`);
  if (c.head.GTIN && c.head.Charge && !String(c.head.Charge).startsWith('–') && CARD.kind !== 'lot') links.push(`<button class="btn ghost" data-open="lot:${esc(c.head.GTIN)}/${esc(c.head.Charge)}">Charge</button>`);
  if (c.head.GTIN && CARD.kind !== 'gtin') links.push(`<button class="btn ghost" data-open="gtin:${esc(c.head.GTIN)}">Produktpass</button>`);
  const tl = c.timeline.slice().reverse().map((t) => {
    const bad = ['non_conformant', 'damaged', 'destroyed'].includes(t.disposition);
    return `<li class="${t.phase} ${bad ? 'badev' : ''}"><div class="t">${esc(t.time.slice(0, 16).replace('T', ' '))} <span class="lvl">${esc(t.ebene)}</span></div>
      <div class="ev" data-seq="${t.seq}"><b>${esc(t.step_de)}</b> – ${esc(t.summary)}${t.wetter ? `<div class="small" style="opacity:.75;${t.wetter.includes('⚠') ? 'color:#E24B4A' : ''}">☁ ${esc(t.wetter)}</div>` : ''}</div></li>`;
  }).join('');
  const agg = Object.keys(c.aggregiert || {}).length ? `<p class="small mut">Folgeereignisse einzelner Bauteile: ${Object.entries(c.aggregiert).map(([k, v]) => `${esc(k)} × ${v}`).join(', ')}</p>` : '';
  $('#card').className = '';
  $('#card').innerHTML = `
    <div class="tag">BEGLEITKARTE · ${esc({ el: 'BAUTEIL', sscc: 'PALETTE', lot: 'CHARGE', gtin: 'PRODUKT' }[c.kind])}</div>
    <h2>${esc(c.title)}</h2>
    <a class="dl" href="${esc(c.digital_link)}" target="_blank" rel="noopener">${esc(c.digital_link)} ↗</a>
    ${tip ? `<div class="qrwrap"><img src="${qrSrc}" alt="Punktraster" style="background:#fff">
      <div style="flex:1;min-width:0">
        <div class="small"><b>${esc(K.titel)}</b> · Nr. <span class="mono">${esc(K.nummer)}</span></div>
        <div class="small" style="margin:2px 0 4px">Gelesen mit dem <b>IR-Lesestift</b>. ${K.variante === 'punktcode' ? 'Das Raster trägt nur Nummer + Zone – alle Angaben kommen aus der Begleitkarte (Datenbank).' : `<b style="color:var(--ok)">Kerndaten am Bauteil</b> – ohne Datenbank lesbar: ${K.zonen.length} Zonen, ${K.bytes} / ${K.kapazitaet} Byte${K.voll ? ' · <b style="color:var(--warn)">Raster voll</b>' : ''}.`}</div>
        ${K.variante === 'punktoffline' ? `<ol class="small" style="margin:4px 0;padding-left:18px;max-height:120px;overflow:auto">${K.zonen.map((z) => `<li>${esc(z.kerndaten)}</li>`).join('')}</ol>` : ''}
        <div class="small mut">${c.timeline.length} Ereignisse in der Karte</div>
      </div></div>` : `<div class="qrwrap"><img src="${qrSrc}" alt="QR-Code">
      <div style="flex:1;min-width:0">
        <div class="seg"><button data-m="url" class="${CARD.mode === 'url' ? 'on' : ''}">Dauerhaft</button><button data-m="compact" class="${CARD.mode === 'compact' ? 'on' : ''}">Momentaufnahme</button></div>
        <div class="small"><b>QR-Version ${esc(curV)}</b>${CARD.mode === 'compact' ? ` · ${c.compact_bytes} Byte` : ''}</div>
        <div class="small" style="margin:2px 0 4px">${CARD.mode === 'url' ? '<b style="color:var(--ok)">✓ Dauerhaft</b> – dieser QR-Code ändert sich nie (nur feste ID). Neue Einträge erscheinen automatisch beim Scannen.' : '<b style="color:var(--warn)">Momentaufnahme</b> – Daten direkt im Code, ändert sich mit jedem Schritt (nicht zum Drucken).'}</div>
        <div class="small mut">Wachstum des Kompakt-QR je Schritt:</div>
        <div class="spark">${spark}</div>
        <div class="small mut">${c.timeline.length} Ereignisse in der Karte</div>
      </div></div>`}
    ${!tip && CARD.mode === 'compact' ? `<div class="mono small" style="word-break:break-all;background:var(--hov);padding:6px 8px;border-radius:6px;max-height:90px;overflow:auto">${esc(c.compact)}</div>` : ''}
    <div class="cardbtns">${links.join('')}</div>
    ${(c.aktionen || []).length ? `<div class="cardbtns">${c.aktionen.map((a, i) => `<button class="btn ${a.style === 'primary' ? 'primary' : 'ghost'}" data-act="${i}">${esc(a.label)}</button>`).join('')}</div>` : ''}
    <div class="small mut">Ansicht: ${esc(c.sicht || '')}</div>
    <table class="kv">${head}</table>
    <h3 style="font-size:13px;margin:14px 0 0">Lebenslauf (neueste zuerst)</h3>${agg}
    <ul class="tl">${tl}</ul>`;
  $('#card').querySelectorAll('.seg button').forEach((b) => b.onclick = () => { CARD.mode = b.dataset.m; renderCard(); });
  $('#card').querySelectorAll('[data-open]').forEach((b) => b.onclick = () => { const [k, ...rest] = b.dataset.open.split(':'); openCard(k, rest.join(':')); });
  $('#card').querySelectorAll('.ev').forEach((d) => d.onclick = () => showEvent(+d.dataset.seq));
  $('#card').querySelectorAll('[data-act]').forEach((b) => b.onclick = () => cardAction(c, c.aktionen[+b.dataset.act]));
  const hi = $('#cHi');
  if (hi) hi.onclick = () => highlightLot(c).catch((err) => { console.error(err); toast('Fehler: ' + err.message); });
}

function cardAction(c, a) {
  const fields = a.fields.filter((f) => f.type !== 'photo').map((f) => f.type === 'select'
    ? `<label class="small mut">${esc(f.label)}</label><select name="${f.name}" style="width:100%;margin:2px 0 8px">${f.options.map((o) => `<option ${o === f.value ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`
    : `<label class="small mut">${esc(f.label)}</label><input name="${f.name}" type="${f.type === 'number' ? 'number' : 'text'}" step="any" value="${esc(f.value ?? '')}" style="width:100%;margin:2px 0 8px">`).join('');
  $('#dlgBody').innerHTML = `<div class="tag">AKTION</div><h3 style="margin:4px 0 8px">${esc(a.label)}</h3>${a.confirm ? `<p class="small">${esc(a.confirm)}</p>` : ''}
    <form id="actf">${fields}<div id="acterr" class="err hidden"></div><button class="btn primary" style="margin-top:6px">Bestätigen</button></form>`;
  $('#dlg').showModal();
  $('#actf').onsubmit = async (e) => {
    e.preventDefault();
    const params = {};
    a.fields.filter((f) => f.type !== 'photo').forEach((f) => { const el = $('#actf').querySelector(`[name="${f.name}"]`); params[f.name] = f.type === 'number' ? parseFloat(el.value) : el.value; });
    const fd = new FormData(); fd.append('kind', c.kind); fd.append('key', c.id); fd.append('action', a.id); fd.append('params', JSON.stringify(params));
    try { const r = await api('/api/scan/action', { method: 'POST', body: fd }); $('#dlg').close(); toast(r.message); renderCard(); poll(); }
    catch (err) { const x = $('#acterr'); x.textContent = err.message; x.classList.remove('hidden'); }
  };
}

async function highlightLot(c) {
  let lotKey = null;
  if (CARD.kind === 'lot') lotKey = CARD.key;
  else if (c.head.GTIN && c.head.Charge && !String(c.head.Charge).startsWith('–')) lotKey = `${c.head.GTIN}/${c.head.Charge}`;
  if (!lotKey) return;
  const guids = new Set();
  const res = await api('/api/elements-by-lot?lot=' + encodeURIComponent(lotKey));
  res.forEach((g) => guids.add(g));
  M.highlight.clear();
  M.els.forEach((e, i) => { if (guids.has(e.g)) M.highlight.add(i); });
  applyStatus(M.codes, true);
  toast(`${M.highlight.size} Bauteile aus Charge ${lotKey.split('/')[1]} markiert`);
}

async function showEvent(seq) {
  const e = await api('/api/event/' + seq);
  $('#dlgBody').innerHTML = `<div class="tag">EPCIS-EREIGNIS #${e.seq}</div><h3 style="margin:4px 0">${esc(e.summary)}</h3>
    <p class="small mut">Hash ${esc(e.hash)}<br>vorher ${esc(e.prev_hash)}</p>
    <p class="small">Betrifft: ${e.subjects.map((s) => `<span class="mono">${esc(s)}</span>`).join(', ')}</p>
    <pre>${esc(JSON.stringify(e.body, null, 2))}</pre>`;
  $('#dlg').showModal();
}

function toast(msg) {
  const t = document.createElement('div');
  t.textContent = msg;
  Object.assign(t.style, { position: 'fixed', left: '50%', bottom: '24px', transform: 'translateX(-50%)', background: '#1b2327', color: '#fff', padding: '8px 14px', borderRadius: '8px', fontSize: '13px', zIndex: 99 });
  document.body.appendChild(t);
  setTimeout(() => t.remove(), 2600);
}

// ------------------------------------------------------------------ Tabs
let TAB = 'events';
const EV = { list: [], last: 0 };
document.querySelectorAll('#tabs nav button').forEach((b) => b.onclick = () => setTab(b.dataset.t));
function setTab(t) {
  TAB = t;
  document.querySelectorAll('#tabs nav button').forEach((b) => b.classList.toggle('on', b.dataset.t === t));
  renderTab();
}

async function pullEvents() {
  const evs = await api(`/api/events?since=${EV.last}&limit=500`);
  if (evs.length) { EV.list.push(...evs); EV.last = evs[evs.length - 1].seq; if (EV.list.length > 1500) EV.list = EV.list.slice(-1500); }
  return evs.length;
}

async function renderTab() {
  const body = $('#tabbody');
  try {
    if (TAB === 'events') {
      const vis = EV.list.filter((e) => !e.hidden);
      const hid = EV.list.length - vis.length;
      const rows = vis.slice(-300).reverse().map((e) => `<tr class="click" data-seq="${e.seq}"><td class="mono">#${e.seq}</td><td class="mono">${esc(e.event_time.slice(0, 16).replace('T', ' '))}</td>
        <td><span class="ph ${e.phase}">${esc(e.phase)}</span></td><td class="mono">${esc(e.biz_step)}</td><td>${esc(e.summary)}</td><td class="small mut">${esc(e.akteur || '')}</td></tr>`).join('');
      body.innerHTML = (hid ? `<p class="small mut">${hid} Ereignisse sind für deine Rolle ausgeblendet.</p>` : '') +
        `<table><tr><th>#</th><th>Zeit</th><th>System</th><th>bizStep</th><th>Ereignis</th><th>Akteur</th></tr>${rows}</table>`;
      body.querySelectorAll('tr.click').forEach((r) => r.onclick = () => showEvent(+r.dataset.seq));
    } else if (TAB === 'bom') {
      const bom = await api('/api/bom');
      body.innerHTML = bom.length ? `<table><tr><th>Produkt</th><th>GTIN</th><th>Einbauteile</th><th>davon Zuschnitt</th><th>Bestellmenge</th></tr>
        ${bom.map((b) => `<tr class="click" data-g="${b.gtin}"><td>${esc(b.name)}</td><td class="mono">${b.gtin}</td><td>${b.einbauteile}</td><td>${b.zuschnitte}</td><td><b>${b.bestellmenge}</b></td></tr>`).join('')}</table>`
        : '<p class="mut">Noch keine Stückliste – Schritt 1 „Bedarf“ ausführen.</p>';
      body.querySelectorAll('tr.click').forEach((r) => r.onclick = () => openCard('gtin', r.dataset.g));
    } else if (TAB === 'lots') {
      const lots = await api('/api/lots');
      body.innerHTML = lots.length ? `<table><tr><th>Charge</th><th>Produkt</th><th>Menge</th><th>Produziert</th><th>QS</th><th>Prüfwerte</th></tr>
        ${lots.map((l) => `<tr class="click" data-k="${esc(l.lot_key)}"><td class="mono">${esc(l.lot)}</td><td>${esc(l.name)}</td><td>${l.qty}</td><td class="mono">${esc((l.produced_at || '').slice(0, 16).replace('T', ' '))}</td>
        <td class="${l.qs_status === 'gesperrt' ? 'bad' : 'ok'}">${esc(l.qs_status)}</td><td class="mono">${esc(l.measured)}</td></tr>`).join('')}</table>` : '<p class="mut">Noch keine Chargen.</p>';
      body.querySelectorAll('tr.click').forEach((r) => r.onclick = () => openCard('lot', r.dataset.k));
    } else if (TAB === 'pallets') {
      const us = await api('/api/pallets');
      body.innerHTML = us.length ? `<table><tr><th>SSCC</th><th>Produkt</th><th>Charge</th><th>Menge</th><th>Status</th><th>Ort</th></tr>
        ${us.map((u) => `<tr class="click" data-s="${u.sscc}"><td class="mono">${u.sscc}</td><td>${esc((M.products[u.gtin] || {}).name || u.gtin)}</td><td class="mono">${esc(u.lot_key.split('/')[1])}</td>
        <td>${u.qty_left}/${u.qty}</td><td class="${u.status === 'reklamiert' ? 'bad' : ''}">${esc(u.status)}</td><td>${esc(u.location)}</td></tr>`).join('')}</table>` : '<p class="mut">Noch keine Paletten.</p>';
      body.querySelectorAll('tr.click').forEach((r) => r.onclick = () => openCard('sscc', r.dataset.s));
    } else if (TAB === 'issues') {
      const is = await api('/api/issues');
      body.innerHTML = is.length ? `<table><tr><th>Erstellt</th><th>Art</th><th>Titel</th><th>Status</th><th>Bauteil</th></tr>
        ${is.map((i) => { const els = JSON.parse(i.elements); return `<tr class="click" data-g="${esc(els[0] || '')}"><td class="mono">${esc(i.created.slice(0, 16).replace('T', ' '))}</td><td>${esc(i.kind)}</td><td>${esc(i.title)}</td>
        <td class="${i.status === 'offen' ? 'bad' : 'ok'}">${esc(i.status)}</td><td class="mono">${esc(els[0] || '')}</td></tr>`; }).join('')}</table>` : '<p class="mut">Keine Issues.</p>';
      body.querySelectorAll('tr.click').forEach((r) => r.onclick = () => { const i = M.els.findIndex((e) => e.g === r.dataset.g); if (i >= 0) selectElement(i); });
    } else if (TAB === 'handovers') {
      const hs = await api('/api/handovers');
      body.innerHTML = hs.length ? hs.map((h) => `<details open><summary><b>${esc(h.paketId)}</b> · ${esc(h.von)} → ${esc(h.an)} · Abschnitt ${h.abschnittFertig} fertig, weiter mit ${h.naechsterAbschnitt}</summary><pre class="mono small" style="white-space:pre-wrap">${esc(JSON.stringify(h, null, 2))}</pre></details>`).join('')
        : '<p class="mut">Noch keine Übergabe. Sie entsteht, wenn Roboter 1 einen Abschnitt fertig hat und der Scan ihn freigegeben hat.</p>';
    } else if (TAB === 'rueckbau') {
      let o;
      try { o = await api('/api/rueckbau/optionen'); } catch (err) { body.innerHTML = `<p class="mut">${esc(err.message)}</p>`; return; }
      const g = o.gesamt;
      const cards = o.optionen.map((x) => {
        const tot = x.wiederverwendung + x.recycling + x.deponie;
        const st = (n, c) => `<i style="width:${(100 * n) / tot}%;background:${c}"></i>`;
        return `<div class="opt"><h4>${x.key} · ${esc(x.name)}</h4><div class="small mut">${esc(x.beschreibung)}</div>
          <div class="stack">${st(x.wiederverwendung, '#1D9E75')}${st(x.recycling, '#EF9F27')}${st(x.deponie, '#888780')}</div>
          <table class="kv"><tr><th>Wiederverwendung</th><td><b>${x.wiederverwendung}</b> (${x.wiederverwendungsquote} %)</td></tr>
          <tr><th>Recycling</th><td>${x.recycling}</td></tr><tr><th>Deponie</th><td>${x.deponie}</td></tr>
          <tr><th>CO₂ eingespart</th><td class="big">${x.co2_eingespart_kg.toLocaleString('de-DE')} kg</td></tr>
          <tr><th>Dauer / Kosten</th><td>${x.dauer_tage} Tage · ${x.kosten_eur.toLocaleString('de-DE')} €</td></tr>
          <tr><th>Zwilling nötig</th><td>${x.zwilling_noetig ? 'ja (Posen, Reihenfolge, Chargen)' : 'nein'}</td></tr></table>
          <button class="btn ${x.key === 'C' ? 'primary' : ''}" data-opt="${x.key}" style="margin-top:6px">Option ${x.key} ausführen</button></div>`;
      }).join('');
      body.innerHTML = `<p class="small">Bestand: <b>${g.elemente}</b> Elemente, ${g.masse_t} t, ${g.chargen} Chargen · für Wiederverwendung geeignet (unbeschädigt, kein Zuschnitt, Charge QS-freigegeben): <b>${g.wiederverwendbar_geeignet}</b></p>
        <div class="opts">${cards}</div><p class="small mut">Kennwerte (Anteile, Kosten, Dauer) sind Annahmen des Prototyps. Die Grundlage – welche Steine wo liegen, aus welcher Charge und wie verbunden – kommt aus dem Zwilling.</p>`;
      body.querySelectorAll('[data-opt]').forEach((b) => b.onclick = () => run('rueckbau', { option: b.dataset.opt }));
    }
  } catch (err) { body.innerHTML = `<p class="err">${esc(err.message)}</p>`; }
}

// ------------------------------------------------------------------ Reiter je Prozessschritt
let STEP = 'uebersicht';
const STEP_TAB = { fertigung: 'lots', lieferung: 'pallets', logistik: 'pallets', bau: 'issues', abnahme: 'events', betrieb: 'issues', rueckbau: 'rueckbau' };
const STEP_DONE = { fertigung: 'versand', lieferung: 'anlieferung', logistik: 'logistik', bau: 'bau', abnahme: 'abnahme', betrieb: 'betrieb', rueckbau: 'rueckbau' };
const STEP_LABEL = { fertigung: 'Fertigung', lieferung: 'Lieferung & Warenannahme', logistik: 'Baustellenlogistik', bau: 'Bau mit Robotern', abnahme: 'Abnahme', betrieb: 'Betrieb', rueckbau: 'Rückbau' };
document.querySelectorAll('#steps button').forEach((b) => b.onclick = () => setStep(b.dataset.step));
function setStep(st) {
  const pro = st.startsWith('pro:');
  document.querySelector('main').classList.toggle('hidden', pro);
  document.getElementById('workspace').classList.toggle('hidden', !pro);
  if (pro) {
    const url = '/' + st.replace(':', '/') + '?embed=1', f = document.getElementById('wsFrame');
    if (!f.src.endsWith(url)) f.src = url;
    document.querySelectorAll('#steps button').forEach((b) => b.classList.toggle('on', b.dataset.step === st));
    STEP = st; return;
  }
  STEP = st;
  document.querySelectorAll('#steps button').forEach((b) => b.classList.toggle('on', b.dataset.step === st));
  document.querySelectorAll('#left .pane').forEach((p) => p.classList.toggle('hidden', p.dataset.pane !== st));
  if (STEP_TAB[st]) setTab(STEP_TAB[st]);
  renderStepInfo(true);
}
function stepDone(st, s) {
  const done = s.done || [];
  if (st === 'lieferung') return done.includes('anlieferung') || (s.units && Object.keys(s.units).length && !s.units.verladen && !s.units.unterwegs && !s.units.angeliefert && !s.units.im_werk);
  if (st === 'logistik') return done.includes('logistik') || (s.units && (s.units.gelagert || s.units.bereitgestellt || s.units.leer) && !s.units.angenommen);
  if (st === 'bau') return done.includes('bau') || ((s.sections || []).length && s.sections.every((x) => x.state === 'freigegeben'));
  return done.includes(STEP_DONE[st]);
}
let infoAt = 0;
async function renderStepInfo(force) {
  if (!force && Date.now() - infoAt < 2500) return;
  infoAt = Date.now();
  const s = STATE;
  if (!s || !s.user) return;
  document.querySelectorAll('#steps button[data-step]').forEach((b) => b.classList.toggle('done', b.dataset.step !== 'uebersicht' && !b.dataset.step.startsWith('pro:') && !!stepDone(b.dataset.step, s)));
  const tbl = (head, rows) => `<table><tr>${head.map((h) => `<th>${h}</th>`).join('')}</tr>${rows.join('') || `<tr><td colspan="${head.length}" class="mut">–</td></tr>`}</table>`;
  try {
    if (STEP === 'uebersicht') {
      $('#overview').innerHTML = '<div class="ov">' + Object.keys(STEP_LABEL).map((k, i) =>
        `<div class="o ${stepDone(k, s) ? 'done' : ''}" data-go="${k}"><span>${i + 1} ${STEP_LABEL[k]}</span><span>${stepDone(k, s) ? '✓ erledigt' : 'offen'}</span></div>`).join('') + '</div>';
      document.querySelectorAll('[data-go]').forEach((d) => d.onclick = () => setStep(d.dataset.go));
    } else if (STEP === 'fertigung') {
      const lots = await api('/api/lots');
      $('#info-fertigung').innerHTML = `<div class="kpi"><div><b>${lots.length}</b>Chargen</div><div><b>${lots.filter((l) => l.qs_status === 'gesperrt').length}</b>gesperrt</div></div>` +
        tbl(['Charge', 'Produkt', 'Stk.', 'QS'], lots.map((l) => `<tr class="click" data-lot="${esc(l.lot_key)}"><td class="mono">${esc(l.lot)}</td><td>${esc((l.name || '').split('(')[0])}</td><td>${l.qty}</td><td class="${l.qs_status === 'gesperrt' ? 'bad' : 'ok'}">${esc(l.qs_status)}</td></tr>`));
      document.querySelectorAll('#info-fertigung [data-lot]').forEach((r) => r.onclick = () => openCard('lot', r.dataset.lot));
    } else if (STEP === 'lieferung') {
      const ds = await api('/api/deliveries');
      $('#info-lieferung').innerHTML = tbl(['Lieferschein', 'Spedition', 'Pal.', 'Status'], ds.map((d) =>
        `<tr><td class="mono">${esc(d.lieferschein)}</td><td>${esc(d.spedition || '–')}</td><td>${d.paletten}</td><td class="small">${Object.entries(d.status).map(([k, v]) => `${esc(k)} ${v}`).join(', ')}</td></tr>`));
    } else if (STEP === 'logistik') {
      const us = await api('/api/pallets');
      const g = {};
      us.filter((u) => ['gelagert', 'bereitgestellt', 'angenommen'].includes(u.status)).forEach((u) => {
        const k = u.status === 'gelagert' ? `Lagerzone ${u.zone}` : u.location;
        const x = g[k] = g[k] || { n: 0, stk: 0, prod: new Set() }; x.n++; x.stk += u.qty_left; x.prod.add(((M.products[u.gtin] || {}).name || '').split('(')[0]);
      });
      $('#info-logistik').innerHTML = tbl(['Ort', 'Paletten', 'Stück', 'Produkt'], Object.entries(g).sort().map(([k, x]) =>
        `<tr><td>${esc(k)}</td><td>${x.n}</td><td>${x.stk}</td><td class="small">${esc([...x.prod].join(', '))}</td></tr>`));
    } else if (STEP === 'bau') {
      const is = await api('/api/issues');
      const open = is.filter((i) => i.status === 'offen');
      $('#info-bau').innerHTML = `<div class="kpi"><div><b>${(s.elements.sensorisch_bestaetigt || 0) + (s.elements.extern_verifiziert || 0) + (s.elements.abgenommen || 0)}</b>verlegt</div><div><b>${s.elements.geplant || 0}</b>offen</div>
        <div><b>${open.length}</b>offene Issues</div><div><b>${is.length}</b>Issues gesamt</div></div>` +
        tbl(['Roboter', 'Modus', 'Status'], (s.robots_cfg || []).map((r) => `<tr><td><b>${esc(r.id)}</b></td><td>${r.mode === 'real' ? (r.online ? 'echt · online' : 'echt · offline') : 'sim'}</td><td class="small">${esc((s.robots[r.id] || {}).status || r.status || '')}</td></tr>`));
    } else if (STEP === 'abnahme') {
      const secs = s.sections || [];
      const el = s.elements || {};
      const tot = Object.values(el).reduce((a, b) => a + b, 0);
      const ok = (el.extern_verifiziert || 0) + (el.abgenommen || 0);
      const chk = [[secs.length && secs.every((x) => x.state === 'freigegeben'), 'Alle Bauabschnitte freigegeben'],
        [tot && ok === tot, `Alle Elemente geprüft (${ok}/${tot})`], [!(s.issues && s.issues.offen), `Keine offenen Issues (${(s.issues && s.issues.offen) || 0})`],
        [(s.done || []).includes('abnahme'), 'Abnahme erklärt']];
      $('#info-abnahme').innerHTML = chk.map(([c, t]) => `<div class="${c ? 'ok' : 'mut'}" style="margin:3px 0">${c ? '✓' : '○'} ${t}</div>`).join('');
    } else if (STEP === 'betrieb') {
      const is = await api('/api/issues');
      const fm = is.filter((i) => ['fm', 'rueckruf'].includes(i.kind));
      $('#info-betrieb').innerHTML = `<div class="kpi"><div><b>${s.elements.beschaedigt || 0}</b>beschädigt</div><div><b>${s.elements.in_pruefung || 0}</b>in Prüfung</div></div>` +
        tbl(['Seit', 'Meldung', 'Status'], fm.map((i) => `<tr class="click" data-g="${esc(JSON.parse(i.elements)[0] || '')}"><td class="mono">${esc(i.created.slice(0, 10))}</td><td>${esc(i.title)}</td><td class="${i.status === 'offen' ? 'bad' : 'ok'}">${esc(i.status)}</td></tr>`));
      document.querySelectorAll('#info-betrieb [data-g]').forEach((r) => r.onclick = () => { const i = M.els.findIndex((e) => e.g === r.dataset.g); if (i >= 0) selectElement(i); });
    } else if (STEP === 'rueckbau') {
      let o;
      try { o = await api('/api/rueckbau/optionen'); } catch (err) { $('#info-rueckbau').innerHTML = `<p class="small mut">${esc(err.message)}</p>`; return; }
      $('#info-rueckbau').innerHTML = `<p class="small">Bestand ${o.gesamt.elemente} Elemente, ${o.gesamt.masse_t} t · wiederverwendbar geeignet: <b>${o.gesamt.wiederverwendbar_geeignet}</b></p>` +
        o.optionen.map((x) => `<div class="opt" style="margin-bottom:8px"><h4>${x.key} · ${esc(x.name)}</h4><div class="small">Wiederverwendung <b>${x.wiederverwendung}</b> · Recycling ${x.recycling} · Deponie ${x.deponie}<br>
        CO₂ eingespart <b>${x.co2_eingespart_kg.toLocaleString('de-DE')} kg</b> · ${x.dauer_tage} Tage · ${x.kosten_eur.toLocaleString('de-DE')} €</div>
        <button class="btn ${x.key === 'C' ? 'primary' : ''}" data-opt="${x.key}" style="margin-top:6px">Option ${x.key} ausführen</button></div>`).join('');
      document.querySelectorAll('#info-rueckbau [data-opt]').forEach((b) => b.onclick = () => run('rueckbau', { option: b.dataset.opt }));
    }
  } catch (err) { /* Info-Bereich ist optional */ }
}

// ------------------------------------------------------------------ Steuerung
async function run(action, params) {
  try { await post('/api/action/' + action, params); poll(); }
  catch (err) { showErr(err.message); }
}
function showErr(m) { const e = $('#err'); e.textContent = m; e.classList.toggle('hidden', !m); }

document.querySelectorAll('.step[data-a]').forEach((b) => b.onclick = () => run(b.dataset.a));
$('#btnAuto').onclick = () => run('auto');
$('#btnStop').onclick = () => post('/api/stop');
$('#speed').oninput = (e) => post('/api/speed', { delay: +e.target.value });
$('#btnDemo').onclick = async () => { try { await post('/api/model/demo'); resetClient(); poll(); } catch (err) { showErr(err.message); } };
$('#fileIfc').onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  const fd = new FormData(); fd.append('file', f);
  try { await api('/api/model/upload', { method: 'POST', body: fd }); resetClient(); poll(); } catch (err) { showErr(err.message); }
  e.target.value = '';
};
$('#chain').onclick = async () => {
  const r = await api('/api/verify-chain');
  const c = $('#chain');
  c.className = 'chip ' + (r.ok ? 'ok' : 'bad');
  c.textContent = r.ok ? `Kette ok (${r.checked})` : `Kette gebrochen bei #${r.broken_at}`;
};
$('#exIfc').onclick = (e) => { if (STATE.busy) { e.preventDefault(); toast('Bitte warten, bis der laufende Schritt fertig ist.'); } };

function applyUser(s) {
  const u = s.user;
  $('#uname').textContent = u.name || u.username;
  $('#urole').textContent = `${u.role_label}${u.org ? ' · ' + u.org : ''}`;
  document.querySelectorAll('[data-perm]').forEach((el) => el.classList.toggle('hidden', !el.dataset.perm.split(',').some((x) => u.perms.includes(x))));
  const m = $('#mode');
  m.className = 'chip ' + (s.mode === 'live' ? 'live' : 'sim');
  m.textContent = s.mode === 'live' ? 'Echtbetrieb' : 'Simulation';
  m.style.cursor = u.perms.includes('simulation') ? 'pointer' : 'default';
}
$('#mode').onclick = async () => {
  if (!STATE.user || !STATE.user.perms.includes('simulation')) return;
  const next = STATE.mode === 'live' ? 'simulation' : 'live';
  if (!confirm(`Modus auf „${next === 'live' ? 'Echtbetrieb' : 'Simulation'}“ umstellen?`)) return;
  await post('/api/admin/settings', { mode: next }); poll();
};
$('#logout').onclick = async () => { await post('/api/logout'); location.href = '/login'; };

function renderSections(s) {
  const box = $('#secs');
  if (!s.sections || !s.sections.length) { box.innerHTML = ''; return; }
  const can = (p) => s.user.perms.includes(p);
  const robots = (s.robots_cfg || []).map((r) => r.id);
  const html = s.sections.map((x, i) => {
    const prev = s.sections[i - 1];
    const ready = !prev || prev.state === 'freigegeben';
    const btns = [];
    if (['offen', 'zugewiesen'].includes(x.state) && ready && can('bau_steuern')) robots.forEach((r) => btns.push(`<button data-sec="${x.nr}" data-w="zuweisen" data-r="${r}">→ ${r}</button>`));
    if (['fertig_gemeldet', 'nacharbeit'].includes(x.state) && can('pruefen')) btns.push(`<button data-sec="${x.nr}" data-w="pruefen_scan">Scan prüfen</button>`);
    if (x.state === 'nacharbeit' && can('bau_steuern')) btns.push(`<button data-sec="${x.nr}" data-w="nacharbeit_alle">Nacharbeit ok</button>`);
    if (x.state === 'geprueft' && can('bau_steuern')) btns.push(`<button data-sec="${x.nr}" data-w="freigeben">Freigeben</button>`);
    return `<div class="sec"><b>Abschnitt ${x.nr}</b><span class="st ${x.state}">${esc(x.state)}</span><span class="mut">${x.robot || ''} ${x.fertig}/${x.n}</span><span class="grow"></span>${btns.join('')}</div>`;
  }).join('');
  if (box.dataset.h !== html) {
    box.dataset.h = html;
    box.innerHTML = '<div class="small mut" style="margin-bottom:2px">Bauablauf je Abschnitt</div>' + html;
    box.querySelectorAll('button').forEach((b) => b.onclick = async () => {
      try { const r = await post(`/api/section/${b.dataset.sec}/${b.dataset.w}`, b.dataset.r ? { roboter: b.dataset.r } : {}); toast(r.message); poll(); }
      catch (err) { showErr(err.message); }
    });
  }
}

function resetClient() {
  EV.list = []; EV.last = 0; M.modelKey = null; CARD.kind = null;
  $('#card').className = 'empty';
}

// ------------------------------------------------------------------ Polling
let STATE = {};
const ORDER = ['bedarf', 'produktion', 'versand', 'anlieferung', 'logistik', 'bau', 'abnahme'];
let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const s = await api('/api/status');
    STATE = s; proTabs(s.user);
    if (s.events < EV.last) { EV.list = []; EV.last = 0; }
    const modelKey = JSON.stringify(s.model) + (s.done.includes('modell') ? 'm' : '');
    if (modelKey !== M.modelKey && !(s.busy || '').startsWith('Demo') && !(s.busy || '').startsWith('IFC')) {
      M.modelKey = modelKey;
      if (s.model) await loadModel();
      else { clearWorld(); M.els = []; M.solid = null; }
    }
    applyStatus(s.s);
    applyGw(s.bt);
    updateRobots(s.robots);
    applyUser(s);
    renderSections(s);
    renderStepInfo(false);
    $('#clock').textContent = s.clock.slice(0, 16).replace('T', ' ');
    $('#evcount').textContent = s.events.toLocaleString('de-DE');
    const mi = s.model;
    $('#modelInfo').innerHTML = mi ? `<b>${esc(mi.source)}</b>: ${mi.elements} Elemente in ${mi.walls} Wänden, ${mi.products} Produkte` +
      (mi.skipped && mi.skipped.length ? `<br>${mi.skipped.length} Wände übersprungen (z. B. ${esc(mi.skipped[0][0])}: ${esc(mi.skipped[0][1])})` : '') : 'Noch kein Modell geladen.';
    const busy = !!s.busy;
    const live = s.mode === 'live';
    const ACTPERM = { bedarf: 'fertigung', produktion: 'fertigung', versand: 'fertigung', anlieferung: 'simulation', logistik: 'simulation', bau: 'simulation', abnahme: 'abnahme', jahr: 'betrieb', schaden: 'betrieb', umbau: 'betrieb' };
    const perms = s.user.perms;
    document.querySelectorAll('.step[data-a]').forEach((b) => {
      const p = ACTPERM[b.dataset.a];
      const simOnly = ['anlieferung', 'logistik', 'bau'].includes(b.dataset.a);
      b.disabled = busy || !s.model || !(perms.includes(p) || perms.includes('simulation')) || (live && simOnly);
      b.title = live && simOnly ? 'Im Echtbetrieb per Scanner-App bzw. Bauablauf unten' : '';
    });
    $('#btnAuto').disabled = busy || !s.model || live || !perms.includes('simulation');
    $('#btnDemo').disabled = busy || !perms.includes('modell');
    $('#fileIfc').disabled = busy || !perms.includes('modell');
    $('#modehint').textContent = live ? 'Echtbetrieb: Anlieferung, Lager und Prüfung über die Scanner-App; Bauabschnitte unten an echte oder simulierte Roboter vergeben.' : '';
    $('#busy').classList.toggle('hidden', !busy);
    if (busy) { $('#bar').style.width = s.progress.p != null ? `${Math.round(s.progress.p * 100)}%` : '35%'; $('#busyMsg').textContent = `${s.busy} – ${s.progress.msg || ''}`; }
    showErr(s.error || '');
    const next = ORDER.find((k) => !s.done.includes(k));
    document.querySelectorAll('.step[data-a]').forEach((b) => {
      b.classList.toggle('done', s.done.includes(b.dataset.a) || (b.dataset.a === 'jahr' && s.done.includes('betrieb')));
      b.classList.toggle('next', b.dataset.a === next && !!s.model);
    });
    const el = s.elements || {};
    const total = Object.values(el).reduce((a, b) => a + b, 0);
    $('#counts').innerHTML = total ? `${total} Elemente · ` + STATUS.filter((x) => el[x.k]).map((x) => `${x.label}: <b>${el[x.k]}</b>`).join(' · ') +
      `<br>Paletten: ${Object.entries(s.units || {}).map(([k, v]) => `${k} ${v}`).join(' · ') || '–'} · Issues offen: ${s.issues?.offen || 0}` : '';
    const nNew = await pullEvents();
    if (nNew) {
      await loadPallets(false);
      if (TAB === 'events' || (TAB !== 'rueckbau' && Date.now() - (renderTab.last || 0) > 2500)) { renderTab(); renderTab.last = Date.now(); }
      if (CARD.kind && Date.now() - CARD.lastLoad > 1500) renderCard();
    }
  } catch (err) {
    showErr('Server nicht erreichbar: ' + err.message);
  } finally {
    polling = false;
  }
}
setInterval(poll, 700);
poll().then(renderTab);

// ------------------------------------------------------------------ PRO: Arbeitsbereiche (iframe) + „Im Modell zeigen“
window.addEventListener('message', (e) => {
  if (e.origin !== location.origin || !e.data || e.data.type !== 'bk-select') return;
  setStep('bau');
  const i = M.els ? M.els.findIndex((x) => x.g === e.data.guid) : -1;
  if (i >= 0) selectElement(i); else openCard('el', e.data.guid);
});
function proTabs(user) {
  if (!user) return;
  const has = (p) => p.split(',').some((x) => (user.perms || []).includes(x));
  document.querySelectorAll('#steps button[data-perm]').forEach((b) => b.classList.toggle('hidden', !has(b.dataset.perm)));
}
(function () {
  const sel = new URLSearchParams(location.search).get('select');
  const go = () => { const i = M.els ? M.els.findIndex((x) => x.g === sel) : -1; if (i >= 0) { selectElement(i); history.replaceState(null, '', '/'); } else setTimeout(go, 800); };
  if (sel) setTimeout(go, 1200);
})();

// ------------------------------------------------------------------ v4: Mängel im Modell lokalisieren (Pick) und markieren (Pin)
// ?pick=1  → Klick setzt einen Pin und meldet {guid, name, point} an die Seite, die den Zwilling einbettet
// ?mark=x,y,z&guid=…&label=…  bzw. postMessage {type:'bk-mark'} → Pin setzen, Bauteil umrahmen, Kamera ausrichten
function pinAt(p, label) {
  if (M.pin) world.remove(M.pin);
  if (!p) { M.pin = null; return; }
  const g = new THREE.Group();
  const mat = new THREE.MeshBasicMaterial({ color: 0xE24B4A, depthTest: false, transparent: true });
  const cone = new THREE.Mesh(new THREE.ConeGeometry(0.09, 0.42, 18), mat);
  cone.rotation.x = -Math.PI / 2; cone.position.z = 0.21; cone.renderOrder = 20;
  const ball = new THREE.Mesh(new THREE.SphereGeometry(0.14, 20, 14), mat);
  ball.position.z = 0.5; ball.renderOrder = 20;
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.16, 0.24, 32), new THREE.MeshBasicMaterial({ color: 0xE24B4A, depthTest: false, transparent: true, opacity: 0.55, side: THREE.DoubleSide }));
  ring.renderOrder = 19;
  g.add(cone, ball, ring);
  if (label) { const s = textSprite(label, 0.32, '#A32D2D'); s.position.z = 0.95; g.add(s); }
  g.position.set(p[0], p[1], p[2]);
  world.add(g); M.pin = g;
}
function boxAround(guid) {
  if (!guid || !M.selBox) return null;
  const i = (M.els || []).findIndex((x) => x.g === guid);
  if (i >= 0) {
    M.selBox.matrix.copy(M.base[i].inst).multiply(new THREE.Matrix4().makeScale(1.02, 1.04, 1.04)); M.selBox.visible = true;
    return new THREE.Vector3().setFromMatrixPosition(M.base[i].inst);
  }
  const mesh = world.children.find((o) => o.isMesh && o.userData && o.userData.ctx && o.userData.ctx.guid === guid);
  if (!mesh) return null;
  if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
  const b = mesh.geometry.boundingBox, c = b.getCenter(new THREE.Vector3()), s = b.getSize(new THREE.Vector3()).multiplyScalar(1.03).max(new THREE.Vector3(0.03, 0.03, 0.03));
  M.selBox.matrix.makeTranslation(c.x, c.y, c.z).multiply(new THREE.Matrix4().makeScale(s.x, s.y, s.z)); M.selBox.visible = true;
  return c;
}
function focusAt(v, dist = 9) {
  const dir = camera.position.clone().sub(controls.target).normalize();
  controls.target.copy(v);
  camera.position.copy(v.clone().add(dir.multiplyScalar(dist)));
}
function markIt(m) {
  const c = boxAround(m.guid);
  const p = m.point && m.point.length === 3 ? m.point.map(Number) : (c ? [c.x, c.y, c.z] : null);
  pinAt(p, m.label);
  if (p) focusAt(new THREE.Vector3(...p), m.dist || 9);
}
function pickAt(e) {
  const r = canvas.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
  const ctx = world.children.filter((o) => o.isMesh && o.visible && o.userData && o.userData.ctx);
  const hits = ray.intersectObjects([M.ghost, ...ctx].filter(Boolean), false).filter((h) => h.instanceId !== undefined || h.object.userData.ctx);
  if (!hits.length) return;
  const h = hits[0], p = [h.point.x, h.point.y, h.point.z].map((x) => Math.round(x * 1000) / 1000);
  let out;
  if (h.instanceId !== undefined) { const el = M.els[h.instanceId]; out = { guid: el.g, kind: 'el', wall: el.wg, gewerk: 'mauerwerk', name: `${el.k} · ${el.w} · Schicht ${(el.c ?? 0) + 1}` }; }
  else {
    const c = h.object.userData.ctx, bi = h.object.userData.bt;
    out = bi !== undefined ? { guid: M.bt[bi].g, kind: 'el', name: M.bt[bi].n || c.name || c.cls, gewerk: M.bt[bi].gw }
      : { guid: c.guid, kind: 'ctx', name: c.name || c.cls, cls: c.cls };
  }
  boxAround(out.guid); pinAt(p, '?');
  window.parent.postMessage({ type: 'bk-picked', ...out, point: p }, location.origin);
}
window.addEventListener('message', (e) => {
  if (e.origin !== location.origin || !e.data || e.data.type !== 'bk-mark') return;
  const big = !PICK_QS.has('mark') && !PICK_QS.has('pick') && !PICK_QS.has('guid');
  if (big) setStep('bau');
  markIt({ dist: big ? 13 : 9, ...e.data });
  if (big && e.data.guid) openCard('el', e.data.guid).then(() => boxAround(e.data.guid));
});
if (PICK_QS.has('mark') || PICK_QS.has('guid')) {
  const m = { guid: PICK_QS.get('guid'), point: PICK_QS.get('mark') ? PICK_QS.get('mark').split(',') : null, label: PICK_QS.get('label'), dist: 7 };
  const go = () => { if (M.selBox && ((M.els || []).length || (M.bt || []).length)) markIt(m); else setTimeout(go, 400); };
  setTimeout(go, 600);
}
