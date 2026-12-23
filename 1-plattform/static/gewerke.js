// v4: Gewerke & Produktionen, Objektüberwachung, Generalunternehmer, Außenbedingungen.
// Nutzt die Hilfen aus shell.js (PAGES, header, card, table, kpi, pill, api, post, guard, S, can …).
'use strict';
const STUFEN = ['geplant', 'in_fertigung', 'gefertigt', 'geliefert', 'in_montage', 'montiert', 'geprueft'];
const STUFE_DE = { geplant: 'geplant', in_fertigung: 'in Fertigung', gefertigt: 'gefertigt', geliefert: 'geliefert', in_montage: 'in Montage',
  montiert: 'montiert', geprueft: 'teilabgenommen', 'keine Bauteile': 'keine Bauteile im Modell' };
const SCHRITT_DE = { fertigen: 'Fertigen (Werk + QS)', liefern: 'Liefern (Lieferschein)', montieren: 'Montieren (mit Wetterprüfung)', pruefen: 'Prüfen / Teilabnahme', komplett: 'Alles nacheinander' };
const GWKEYS = ['beton', 'fertigteile', 'stahlbau', 'holzbau', 'fenster', 'fassade', 'trockenbau', 'tga', 'ausbau'];
const num = (x, d = 1) => (x ?? 0).toLocaleString('de-DE', { minimumFractionDigits: d, maximumFractionDigits: d });
const wxKurz = (w) => w ? `${num(w.temp)} °C · ${Math.round(w.rh)} % rF · ${num(w.wind)} m/s · ${w.regen ? num(w.regen) + ' mm/h' : 'trocken'}` : '–';
const canGw = () => can('gewerk', 'gu', 'simulation');

function stages(stufe) {
  const i = STUFEN.indexOf(stufe);
  return `<div class="stages">${STUFEN.map((s, k) => `<i class="${k <= i ? (stufe === 'geprueft' ? 'ok' : 'on') : ''}" title="${STUFE_DE[s]}"></i>`).join('')}</div>
    <div class="stlbl"><span>Fertigung</span><span>Lieferung</span><span>Montage</span><span>Teilabnahme</span></div>`;
}
async function gwSummary() {
  try { const r = await api('/api/gewerke'); S.gwList = r.gewerke; S.gw = { n: r.gewerke.length, offen: r.gewerke.filter((g) => g.n && g.stufe !== 'geprueft').length }; }
  catch (e) { S.gw = null; }
  return S.gwList || [];
}
async function gewerkeMini() {
  if (!can('dashboard', 'gewerk', 'gu', 'objektueberwachung')) return '';
  const gs = await gwSummary();
  return card('Gewerke', `<table class="t"><tbody>${gs.map((g) => `<tr class="click" onclick="location.hash='#/${g.key === 'mauerwerk' ? 'bau' : 'gewerke/' + g.key}'"><td>${esc(g.ico || '')} <b>${esc(g.kurz)}</b></td>
    <td style="width:46%">${stages(g.stufe).split('<div class="stlbl">')[0]}</td><td>${pill(STUFE_DE[g.stufe] || g.stufe, g.stufe === 'geprueft' ? 'ok' : g.stufe === 'geplant' ? 'warn' : 'acc')}</td>
    <td class="num small">${g.wetterpausen ? `☂ ${g.wetterpausen}` : ''}</td></tr>`).join('')}</tbody></table>`, '<a class="btn sm" href="#/gewerke/uebersicht">Alle Gewerke</a>', true);
}
async function wetterMini() {
  let w; try { w = await api('/api/wetter'); } catch (e) { return ''; }
  const a = w.aktuell; const bad = Object.entries(w.pruefung).filter(([, v]) => v.length);
  return card('Außenbedingungen Baustelle', `<div class="wx"><div><div class="big">${num(a.temp)} °C</div><div class="small mut">${esc(a.ort)} · ${dt(a.zeit)}</div></div>
    <div class="it">Luftfeuchte<b>${Math.round(a.rh)} %</b></div><div class="it">Wind<b>${num(a.wind)} m/s</b></div><div class="it">Niederschlag<b>${a.regen ? num(a.regen) + ' mm/h' : 'trocken'}</b></div></div>
    <div style="margin-top:10px">${pill('Quelle: ' + a.quelle, a.quelle === 'simuliert' ? 'warn' : 'acc')}</div>
    <div class="small" style="margin-top:8px">${bad.length ? `<b style="color:var(--bad)">Gerade nicht zulässig:</b> ${bad.map(([g]) => esc(g)).join(', ')}` : '<span style="color:var(--ok)">Alle Gewerke können arbeiten.</span>'}</div>`,
    '<a class="btn sm" href="#/ou/wetter">Details</a>');
}

// ---------- Gewerke-Übersicht
PAGES['gewerke/uebersicht'] = { live: true, render: async (el) => {
  const r = await api('/api/gewerke'); S.gwList = r.gewerke;
  const acts = can('gu', 'simulation') && !noModel() ? `<button class="btn primary" data-gw="alle/komplett" ${r.busy ? 'disabled' : ''}>▶ Alle Gewerke ausführen</button>` : '';
  el.innerHTML = header('Gewerke & Produktionen', 'Übersicht aller Gewerke',
    'Neben dem Mauerwerk (Ziegelwerk + Roboter) hat jedes Gewerk eine eigene Produktion, Lieferung und Montage. Die Bauteile kommen direkt aus dem IFC. Bei jedem Arbeitsschritt auf der Baustelle werden die Außenbedingungen gemessen, gegen die Ausführungsbedingungen des Gewerks geprüft und auf die Begleitkarte (und in den QR-Code) geschrieben.', acts) +
    (noModel() ? noModelCard() : '') +
    `<div class="kpis">${kpi('Gewerke', r.gewerke.length)}${kpi('Bauteile', fmt(r.gewerke.reduce((a, g) => a + (g.n || 0), 0)), 'aus dem IFC')}
      ${kpi('Teilabgenommen', r.gewerke.filter((g) => g.stufe === 'geprueft').length + ' / ' + r.gewerke.length, '', 'ok')}
      ${kpi('Wetterpausen', r.gewerke.reduce((a, g) => a + (g.wetterpausen || 0), 0), 'Arbeit wetterbedingt unterbrochen', 'acc')}
      ${kpi('Ereignisse mit ⚠', r.gewerke.reduce((a, g) => a + (g.verstoesse || 0), 0), 'Bedingungen nicht erfüllt (inkl. Pausen)', r.gewerke.some((g) => g.verstoesse) ? 'bad' : '')}</div>` +
    `<div class="gwgrid">${r.gewerke.map((g) => `<a class="gwc st-${g.stufe}" href="#/${g.key === 'mauerwerk' ? 'bau' : 'gewerke/' + g.key}">
      <h3><span class="ic">${esc(g.ico || '•')}</span>${esc(g.name)}</h3><div class="f">Werk: ${esc(g.werk)}<br>Montage: ${esc(g.montage_firma)}</div>
      ${stages(g.stufe)}<div style="display:flex;justify-content:space-between;align-items:center;margin-top:8px">${pill(STUFE_DE[g.stufe] || g.stufe, g.stufe === 'geprueft' ? 'ok' : g.stufe === 'geplant' ? 'warn' : 'acc')}
      <span class="small mut">${fmt(g.montiert || 0)} / ${fmt(g.n || 0)} Bauteile${g.wetterpausen ? ` · ☂ ${g.wetterpausen}× Pause` : ''}</span></div>
      ${g.voraussetzungen && g.voraussetzungen.length && g.stufe !== 'geprueft' ? `<div class="small" style="margin-top:6px;color:var(--warn)">wartet auf: ${esc(g.voraussetzungen.join(', '))}</div>` : ''}</a>`).join('')}</div>`;
  bindGw(el);
} };
function bindGw(el) {
  $$('[data-gw]', el).forEach((b) => b.onclick = () => guard(async () => {
    const [g, s] = b.dataset.gw.split('/');
    await post(`/api/gewerke/${g}/${s}`); toast(`Gestartet: ${g === 'alle' ? 'alle Gewerke' : g} – ${SCHRITT_DE[s]}`); await poll(true);
  }));
  $$('[data-oa]', el).forEach((b) => b.onclick = () => guard(async () => { await post('/api/ou/teilabnahme/' + b.dataset.oa); toast('Teilabnahme gestartet'); await poll(true); }));
  $$('tr[data-open]', el).forEach((r) => r.onclick = () => openObj(r.dataset.open));
}

// ---------- Einzelnes Gewerk
function gewerkPage(key) {
  return { live: true, render: async (el) => {
    if (noModel()) { el.innerHTML = header('Gewerke', key, '') + noModelCard(); return; }
    const g = await api('/api/gewerke/' + key);
    const busy = S.st?.busy;
    const next = { geplant: 'fertigen', in_fertigung: 'fertigen', gefertigt: 'liefern', geliefert: 'montieren', in_montage: 'montieren', montiert: 'pruefen' }[g.stufe];
    const mine = can('gu', 'simulation') || (can('gewerk') && [g.werk, g.montage_firma].includes(S.me.org));
    const acts = mine && g.stufe !== 'geprueft' && g.n ? ['fertigen', 'liefern', 'montieren', 'pruefen'].map((s) => `<button class="btn ${s === next ? 'primary' : ''}" data-gw="${key}/${s}" ${busy || s !== next ? 'disabled' : ''}>${esc(SCHRITT_DE[s])}</button>`).join('') +
      `<button class="btn" data-gw="${key}/komplett" ${busy ? 'disabled' : ''} title="Alle offenen Schritte nacheinander">▶ Komplett</button>` : '';
    const rg = g.regel || {}; const lim = [];
    if (rg.temp_min != null) lim.push(`≥ ${num(rg.temp_min, 0)} °C`); if (rg.temp_max != null) lim.push(`≤ ${num(rg.temp_max, 0)} °C`);
    if (rg.wind_max != null) lim.push(`Wind ≤ ${num(rg.wind_max)} m/s`); if (rg.regen_max != null) lim.push(rg.regen_max ? `Regen ≤ ${num(rg.regen_max)} mm/h` : 'kein Niederschlag');
    if (rg.rh_max != null) lim.push(`rF ≤ ${rg.rh_max} %`);
    el.innerHTML = header('Gewerke & Produktionen', g.name, `${esc(g.beschreibung)}<br><span class="small mut">Werk/Fertigung: <b>${esc(g.werk)}</b> (${esc(g.anlage)}) · Transport: ${esc(g.spedition)} · Montage: <b>${esc(g.montage_firma)}</b> (${esc(g.montage)})</span>`, acts) +
      (g.voraussetzungen.length && g.stufe !== 'geprueft' ? `<div class="note warn">Montage erst möglich nach: <b>${esc(g.voraussetzungen.join(', '))}</b>. Fertigung und Lieferung können schon laufen.</div>` : '') +
      (!mine && can('gewerk') ? `<div class="note">Du siehst dieses Gewerk zur Information – ausführen kann es nur ${esc(g.werk)} / ${esc(g.montage_firma)} oder der Generalunternehmer.</div>` : '') +
      `<div class="kpis">${kpi('Stand', esc(STUFE_DE[g.stufe] || g.stufe), '', g.stufe === 'geprueft' ? 'ok' : 'acc')}${kpi('Bauteile', `${fmt(g.montiert)} / ${fmt(g.n)}`, 'montiert')}
        ${kpi('Chargen', g.chargen.length, `${g.gesperrt} gesperrt (QS) – automatisch nachproduziert`, g.gesperrt ? 'bad' : '')}${kpi('Lieferungen', g.lieferscheine.length, `${g.einheiten.length} Transporteinheiten`)}
        ${kpi('Wetterpausen', g.wetterpausen, 'Unterbrechungen')}${kpi('Toleranz', '± ' + g.toleranz_mm + ' mm', 'Montage')}</div>` +
      card('Ablauf', stages(g.stufe)) +
      `<div class="grid g2">${card('Ausführungsbedingungen (Außen)', `<p style="margin-top:0"><b>${lim.join(' · ') || 'keine Einschränkung'}</b></p><p class="small mut">${esc(rg.quelle || '')}</p>
        <p class="small">Vor jedem Montageschritt wird das Wetter geprüft. Ist eine Grenze verletzt, wartet die Kolonne stundenweise (Ereignis „Wetterpause“ auf der Begleitkarte), höchstens 10 Tage. Der Zustand bei der Montage steht auf der Begleitkarte und als Kurzcode (z. B. <code>W8C84R0</code> = 8 °C, 84 % rF, kein Regen; <code>X</code> = Grenze verletzt) im Kompakt-QR.</p>`)}
        ${card('Werks-QS (Prüfmerkmale)', table(['Merkmal', 'Soll', 'zulässig'], g.qs.map((q) => `<tr><td>${esc(q.name.replace(/_/g, ' '))}</td><td class="num">${q.soll}</td><td class="num">${q.min ?? '–'} … ${q.max ?? '–'}</td></tr>`)), '', true)}</div>` +
      card('Bauteile aus dem IFC', `<div class="scroll" style="max-height:420px">${table(['QR', 'Bauteil', 'Produkt', 'Status', 'Charge', 'Montiert', 'Abw. mm'], g.bauteile.map((b) => `<tr class="click" data-open="el:${esc(b.guid)}"><td style="width:56px"><img src="/api/qr?kind=el&key=${encodeURIComponent(b.guid)}&mode=url&scale=2" alt="QR" style="width:44px;height:44px;display:block;background:#fff"></td><td><b>${esc(b.name)}</b></td><td class="small">${esc(b.produkt || '')}</td><td>${pill(b.status)}</td><td class="mono">${esc(b.charge || '–')}</td><td class="mono small">${dt(b.montiert) || '–'}</td><td class="num">${b.abweichung != null ? num(b.abweichung) : '–'}</td></tr>`))}</div>`, `<span class="small mut">Klick öffnet Begleitkarte + QR-Code</span> <a class="btn sm" href="/etiketten?was=gewerke&gewerk=${key}" target="_blank">QR-Etiketten drucken</a>`, true) +
      `<div class="grid g2">${card('Chargen & Prüfwerte', table(['Charge', 'Menge', 'QS', 'Werte'], g.chargen.map((l) => `<tr class="click" data-open="lot:${esc(l.lot_key)}"><td class="mono"><b>${esc(l.lot)}</b></td><td class="num">${l.qty}</td><td>${pill(l.qs_status)}</td><td class="small">${esc(Object.entries(l.qs_values || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · '))}</td></tr>`), 'Noch nicht gefertigt.'), '', true)}
        ${card('Lieferscheine', table(['Lieferschein', 'Spedition', 'Positionen'], g.lieferscheine.map((d) => `<tr><td class="mono"><b>${esc(d.nummer)}</b></td><td>${esc(d.spedition)}</td><td class="num">${d.positionen.length}</td></tr>`), 'Noch nicht geliefert.'), '', true)}</div>` +
      card('Ereignisse dieses Gewerks (mit Außenbedingungen)', `<div class="scroll" style="max-height:420px">${table(['#', 'Zeit', 'Schritt', 'Ereignis', 'Bedingungen'], g.ereignisse.map((e) => `<tr><td class="mono">${e.seq}</td><td class="mono small">${dt(e.event_time)}</td><td>${pill(e.biz_step, 'acc')}</td><td>${esc(e.summary)}</td><td class="small" style="${e.ok === false ? 'color:var(--bad);font-weight:600' : ''}">${esc(e.wetter || '–')}</td></tr>`), 'Noch keine Ereignisse.')}</div>`, '', true);
    bindGw(el);
  } };
}
GWKEYS.forEach((k) => { PAGES['gewerke/' + k] = gewerkPage(k); });

const fq2 = (x, e) => (e === 'kg' || e === 'm' || e === 'Stk') ? fmt(Math.round(x)) : (+x).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
PAGES['gewerke/produktionen'] = { live: true, render: async (el) => {
  const r = noModel() ? { produktionen: [], ziegelwerk: {}, zulieferungen: 0 } : await api('/api/produktionen');
  const aktiv = r.produktionen.filter((p) => p.bedarf > 0 || p.chargen.length);
  el.innerHTML = header('Gewerke & Produktionen', 'Produktionen je Werkstoff',
    'Ein Werkstoff ist kein Gewerk: Die Gewerke montieren auf der Baustelle, die Werkstoffe ihrer Bauteile entstehen in eigenen Produktionen. Ein Fenster besteht z. B. aus Profilen (Profilwerk) und Isolierglas (Isolierglaswerk) und wird im Fensterwerk zusammengebaut; eine Elementdecke aus Beton und Betonstahl. Jede Produktion fertigt Chargen mit eigener Werks-QS, liefert per Zulieferschein (LZ-…) an das Werk des Gewerks und rechnet selbst ab. Auf der Begleitkarte jedes Bauteils stehen alle Vorprodukt-Chargen.',
    '<a class="btn" href="#/fertigung/produktion">Ziegelwerk (Ofen live)</a>') +
    `<div class="kpis">${kpi('Produktionen', aktiv.length + 1, 'inkl. Ziegelwerk')}${kpi('Vorprodukt-Chargen', aktiv.reduce((a, p) => a + p.chargen.length, 0))}${kpi('gesperrt (QS)', aktiv.reduce((a, p) => a + p.gesperrt, 0), 'automatisch nachproduziert', 'bad')}${kpi('Zulieferungen', r.zulieferungen, 'zwischen den Werken', 'acc')}</div>` +
    card('Übersicht', table(['Werkstoff', 'Produktion (Werk)', 'Bedarf', 'produziert', 'liefert an Gewerke', 'Chargen'], [
      `<tr><td><b>▦ Mauerziegel</b></td><td>Ziegelwerk A GmbH</td><td class="num">–</td><td class="num">${fmt(r.ziegelwerk.stueck || 0)} Stk</td><td>Mauerwerk (Roboter)</td><td class="num">${r.ziegelwerk.chargen || 0}</td></tr>`,
      ...aktiv.map((p) => `<tr class="click" onclick="document.getElementById('pw-${p.key}').scrollIntoView({behavior:'smooth'})"><td><b>${esc(p.ico)} ${esc(p.name)}</b></td><td>${esc(p.werk)}<div class="small mut">${esc(p.anlage)}</div></td>
        <td class="num">${fq2(p.bedarf, p.einheit)} ${esc(p.einheit)}</td><td class="num"><b>${fq2(p.produziert, p.einheit)}</b> ${esc(p.einheit)}</td><td class="small">${esc(Object.keys(p.gewerke).join(', '))}</td><td class="num">${p.chargen.length}</td></tr>`)]), '', true) +
    aktiv.map((p) => `<div id="pw-${p.key}">` + card(`${esc(p.ico)} ${esc(p.name)} – ${esc(p.werk)}`,
      `<div class="small mut" style="padding:10px 16px 0">Anlage: ${esc(p.anlage)} · Transport: ${esc(p.spedition)} · Werks-QS: ${p.qs.map((q) => `${esc(q.name.replace(/_/g, ' '))} ${q.min ?? ''}…${q.max ?? ''}`).join(' · ')}</div>` +
      table(['Charge', 'Menge', 'produziert', 'QS', 'Prüfwerte', 'verwendet in'], p.chargen.map((l) => `<tr class="click" data-open="lot:${esc(l.lot_key)}"><td class="mono"><b>${esc(l.lot)}</b></td><td class="num">${fq2(l.qty, p.einheit)} ${esc(p.einheit)}</td><td class="mono small">${dt(l.produced_at)}</td><td>${pill(l.qs_status)}</td>
        <td class="small">${esc(Object.entries(l.measured || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · '))}</td><td class="mono small">${esc(l.verwendet.join(', ') || '–')}</td></tr>`), 'Noch nicht produziert.') +
      (p.zulieferungen.length ? table(['Zulieferschein', 'an', 'Gewerk', 'Menge', 'Spedition', 'Datum'], p.zulieferungen.map((z) => `<tr><td class="mono"><b>${esc(z.nr)}</b></td><td>${esc(z.an)}</td><td>${esc(z.gewerk)}</td><td class="num">${fq2(z.menge, z.einheit)} ${esc(z.einheit)}</td><td>${esc(z.spedition)}</td><td class="mono small">${dt(z.datum)}</td></tr>`)) : ''),
      `<span class="small mut">Bedarf ${fq2(p.bedarf, p.einheit)} ${esc(p.einheit)}</span>`, true) + '</div>').join('');
  bindGw(el);
} };

async function zulieferungenCard() {
  if (noModel()) return '';
  const r = await api('/api/produktionen'); const zl = r.produktionen.flatMap((p) => p.zulieferungen.map((z) => ({ ...z, ico: p.ico })));
  return card('Zulieferungen zwischen den Werken (Werkstoffe → Werk des Gewerks)', table(['Zulieferschein', 'Werkstoff', 'von', 'an', 'Menge', 'Spedition', 'Datum'],
    zl.sort((a, b) => a.datum < b.datum ? -1 : 1).map((z) => `<tr class="click" data-open="lot:${esc(z.lot_key)}"><td class="mono"><b>${esc(z.nr)}</b></td><td>${esc(z.ico)} ${esc(z.produktion)}</td><td>${esc(z.von)}</td><td>${esc(z.an)}</td><td class="num">${fq2(z.menge, z.einheit)} ${esc(z.einheit)}</td><td>${esc(z.spedition)}</td><td class="mono small">${dt(z.datum)}</td></tr>`),
    'Noch keine Zulieferung – entsteht beim Fertigen eines Gewerks.'), '', true);
}
PAGES['gewerke/lieferungen'] = { live: true, render: async (el) => {
  const ds = noModel() ? [] : await api('/api/deliveries');
  el.innerHTML = header('Gewerke & Produktionen', 'Alle Lieferungen', 'Alle Lieferscheine (Ziegel und Gewerke). LS-Z… = Ziegel, LS-BT/FT/HB/FE/FA/TG = Beton, Fertigteile, Holzbau, Fenster, Fassade, TGA. Bei der Warenannahme werden auch die Außenbedingungen festgehalten.') +
    `<div class="kpis">${kpi('Lieferungen', ds.length)}${kpi('Transporteinheiten', fmt(ds.reduce((a, d) => a + d.paletten, 0)))}${kpi('Speditionen', new Set(ds.map((d) => d.spedition)).size)}</div>` +
    await zulieferungenCard() +
    card('Lieferscheine auf die Baustelle', table(['Lieferschein', 'Gewerk', 'Spedition', 'Einheiten', 'Status'], ds.map((d) => {
      const m = /^LS-([A-Z]{2})-/.exec(d.lieferschein); const gk = { BT: 'Beton', FT: 'Fertigteile', HB: 'Holzbau', FE: 'Fenster/Türen', FA: 'Fassade/Putz', TB: 'Trockenbau', TG: 'TGA', ST: 'Stahl-/Metallbau', AU: 'Innenausbau' }[m && m[1]] || 'Mauerwerk (Ziegel)';
      return `<tr><td class="mono"><b>${esc(d.lieferschein)}</b></td><td>${esc(gk)}</td><td>${esc(d.spedition || '–')}</td><td class="num">${d.paletten}</td><td>${Object.entries(d.status).map(([k, v]) => `${pill(k)} ${v}`).join(' ')}</td></tr>`;
    }), 'Noch keine Lieferung.'), '', true);
} };

PAGES['gewerke/qr'] = { live: true, render: async (el) => {
  if (noModel()) { el.innerHTML = header('Gewerke & Produktionen', 'QR-Codes', '') + noModelCard(); return; }
  const gs = await Promise.all(GWKEYS.map((k) => api('/api/gewerke/' + k)));
  const mode = S.qrMode || 'url';
  el.innerHTML = header('Gewerke & Produktionen', 'QR-Codes der Bauteile',
    'Jedes Bauteil hat einen QR-Code. <b>Dauerhaft</b> = nur feste Adresse + ID: der Code ändert sich nie, die Begleitkarte dahinter wächst mit jedem Schritt – zum Drucken. <b>Momentaufnahme</b> = die wichtigsten Daten direkt im Code, offline lesbar (inkl. Außenbedingungen, z. B. W8C84R0) – ändert sich mit jedem Schritt. Klick auf einen Code öffnet die Begleitkarte.',
    `<button class="btn ${mode === 'url' ? 'primary' : ''}" data-qrm="url">Dauerhaft</button><button class="btn ${mode === 'compact' ? 'primary' : ''}" data-qrm="compact">Momentaufnahme</button>
     <a class="btn" href="/etiketten?was=gewerke" target="_blank">Etiketten drucken</a><a class="btn" href="/etiketten" target="_blank">Alle Etiketten (Paletten, Wände …)</a>`) +
    (await qrBasisCard()) +
    gs.map((g) => card(`${esc(g.ico)} ${esc(g.name)}`, `<div class="qrgrid">${g.bauteile.map((b) => `<a class="qrc" data-open="el:${esc(b.guid)}" href="javascript:void 0">
      <img loading="lazy" src="/api/qr?kind=el&key=${encodeURIComponent(b.guid)}&mode=${mode}&scale=3" alt="QR ${esc(b.name)}"><b>${esc(b.name)}</b><span>${pill(b.status)}</span></a>`).join('')}</div>`,
      `<a class="btn sm" href="/etiketten?was=gewerke&gewerk=${g.key}" target="_blank">Etiketten</a>`)).join('');
  $$('[data-qrm]', el).forEach((b) => b.onclick = () => { S.qrMode = b.dataset.qrm; route(); });
  $$('.qrc', el).forEach((a) => a.onclick = () => openObj(a.dataset.open));
} };

// ---------- Objektüberwachung
function wetterSvg(v) {
  if (!v || !v.length) return '';
  const W = 900, H = 150, p = 28;
  const ts = v.map((x) => x.temp); const lo = Math.floor(Math.min(...ts, 0) - 1), hi = Math.ceil(Math.max(...ts) + 1);
  const X = (i) => p + i * (W - 2 * p) / (v.length - 1); const Y = (t) => H - 18 - (t - lo) / (hi - lo) * (H - 34);
  const rain = v.map((x, i) => x.regen ? `<rect x="${X(i) - 4}" y="${H - 18 - Math.min(40, x.regen * 12)}" width="8" height="${Math.min(40, x.regen * 12)}" fill="#3b8bd0" opacity=".55"><title>${num(x.regen)} mm/h</title></rect>` : '').join('');
  const line = v.map((x, i) => `${i ? 'L' : 'M'}${X(i).toFixed(1)},${Y(x.temp).toFixed(1)}`).join('');
  const ticks = v.map((x, i) => i % 6 === 0 ? `<text x="${X(i)}" y="${H - 4}" font-size="10" text-anchor="middle" fill="currentColor" opacity=".6">${x.zeit.slice(8, 10)}. ${x.zeit.slice(11, 13)} h</text>` : '').join('');
  const zero = lo < 5 && hi > 5 ? `<line x1="${p}" x2="${W - p}" y1="${Y(5)}" y2="${Y(5)}" stroke="#a32d2d" stroke-dasharray="4 4" opacity=".6"/><text x="${W - p}" y="${Y(5) - 3}" font-size="10" text-anchor="end" fill="#a32d2d">+5 °C</text>` : '';
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${rain}${zero}<path d="${line}" fill="none" stroke="var(--acc)" stroke-width="2"/>
    <text x="4" y="${Y(hi) + 4}" font-size="10" fill="currentColor" opacity=".6">${hi} °C</text><text x="4" y="${Y(lo)}" font-size="10" fill="currentColor" opacity=".6">${lo} °C</text>${ticks}</svg>`;
}
PAGES['ou/wetter'] = { live: true, render: async (el) => {
  const w = await api('/api/wetter'); const p = await api('/api/wetter/protokoll'); const a = w.aktuell;
  const G = { baustelle: 'Baustelle allgemein (Lieferung, Logistik)', mauerwerk: 'Mauerwerk', beton: 'Beton', fertigteile: 'Fertigteile', holzbau: 'Holzbau', fenster: 'Fenster/Türen', fassade: 'Fassade/Putz', trockenbau: 'Trockenbau', tga: 'TGA', stahlbau: 'Stahl-/Metallbau', ausbau: 'Innenausbau' };
  const lim = (r) => [r.temp_min != null ? `≥ ${r.temp_min} °C` : '', r.temp_max != null ? `≤ ${r.temp_max} °C` : '', r.wind_max != null ? `Wind ≤ ${r.wind_max} m/s` : '', r.regen_max != null ? (r.regen_max ? `Regen ≤ ${r.regen_max} mm/h` : 'trocken') : '', r.rh_max != null ? `rF ≤ ${r.rh_max} %` : ''].filter(Boolean).join(' · ');
  el.innerHTML = header('Objektüberwachung', 'Wetter & Ausführungsbedingungen',
    'Außenbedingungen auf der Baustelle und ihre Prüfung gegen die Ausführungsbedingungen je Gewerk. In der Simulation läuft ein reproduzierbarer Wetterverlauf zur Simulationszeit, im Echtbetrieb kommen die Werte live von Open-Meteo für den Baustellenstandort – oder von einem Sensor am Roboter / einer Wetterstation.') +
    `<div class="grid g21">${card('Jetzt', `<div class="wx"><div><div class="big">${num(a.temp)} °C</div><div class="small mut">${esc(a.ort)} · ${dt(a.zeit)}</div></div>
      <div class="it">Luftfeuchte<b>${Math.round(a.rh)} %</b></div><div class="it">Wind<b>${num(a.wind)} m/s</b></div><div class="it">Niederschlag<b>${a.regen ? num(a.regen) + ' mm/h' : 'trocken'}</b></div></div>
      <div style="margin-top:10px">${pill('Quelle: ' + a.quelle, /simuliert/.test(a.quelle) ? 'warn' : 'acc')} ${pill('Einstellung: ' + w.quelle_einstellung, 'acc')}</div>`)}
      ${card('Im QR-Code', `<p class="small" style="margin-top:0">Jedes Baustellen-Ereignis trägt <code>bk:bedingungen</code> (Temperatur, Feuchte, Wind, Niederschlag, Quelle, Prüfergebnis). Im Kompakt-QR steht der Zustand bei Montage als Kurzcode:</p>
      <p class="mono" style="font-size:15px"><b>W${Math.round(a.temp)}C${Math.round(a.rh)}R${Math.round(10 * (a.regen || 0))}</b></p><p class="small mut">W = °C · C = % rF · R = Niederschlag in 0,1 mm/h · angehängtes X = Grenze verletzt</p>`)}</div>` +
    card(w.quelle === 'echt' ? 'Verlauf (Simulation, ±24 h) ' : 'Verlauf ±24 h um die Simulationszeit', wetterSvg(w.verlauf) + '<div class="small mut" style="padding:4px 2px">Linie = Temperatur, blaue Balken = Niederschlag, rot gestrichelt = +5 °C (Grenze für Mörtel, Beton, Putz, Abdichtung)</div>') +
    (w.vorhersage ? card('Vorhersage 48 h (Open-Meteo)', wetterSvg(w.vorhersage)) : w.vorhersage_fehler ? `<div class="note warn">Vorhersage nicht abrufbar: ${esc(w.vorhersage_fehler)}</div>` : '') +
    card('Ausführungsbedingungen je Gewerk – Prüfung jetzt', `<table class="t rules"><thead><tr><th>Gewerk</th><th>Grenzwerte</th><th>jetzt</th><th>Grundlage</th></tr></thead><tbody>${Object.entries(w.regeln).map(([k, r]) => `<tr><td><b>${esc(G[k] || k)}</b></td><td>${esc(lim(r))}</td>
      <td class="${w.pruefung[k].length ? 'bad' : 'ok'}">${w.pruefung[k].length ? '✗ ' + esc(w.pruefung[k].join('; ')) : '✓ zulässig'}</td><td class="small mut">${esc(r.quelle)}</td></tr>`).join('')}</tbody></table>
      <p class="small mut" style="padding:0 14px">Vereinfachte Richtwerte für den Prototyp – maßgeblich sind die jeweiligen Normen und Herstellerangaben.</p>`, '', true) +
    card('Witterungsprotokoll (aus den Ereignissen)', `<div class="scroll" style="max-height:420px">${table(['Tag', 'Gewerk', 'min °C', 'max °C', 'Wind max', 'Regen max', 'Ereignisse', 'Verstöße', 'Pausen'], p.tage.map((t) => `<tr><td class="mono">${t.tag}</td><td>${esc(G[t.gewerk] || t.gewerk)}</td><td class="num">${num(t.tmin)}</td><td class="num">${num(t.tmax)}</td><td class="num">${num(t.wind)}</td><td class="num">${num(t.regen)}</td><td class="num">${t.n}</td><td class="num" style="${t.verstoesse ? 'color:var(--bad);font-weight:600' : ''}">${t.verstoesse || 0}</td><td class="num">${t.pausen || 0}</td></tr>`), 'Noch keine Baustellen-Ereignisse.')}</div>`, '', true) +
    (can('admin', 'objektueberwachung') ? await wetterSettingsCard() : '');
  bindWetterSettings(el);
} };
async function wetterSettingsCard() {
  let w; try { w = await api('/api/wetter'); } catch (e) { return ''; }
  const q = w.quelle_einstellung; const s = w.standort;
  const r = (v, t, d) => `<label style="display:flex;gap:10px;padding:6px 0"><input type="radio" name="wq" value="${v}" ${q === v ? 'checked' : ''}><span><b>${t}</b><br><span class="small mut">${d}</span></span></label>`;
  return card('Außenbedingungen – Quelle & Standort', r('auto', 'Automatisch', 'Simulation → simuliertes Wetter zur Simulationszeit, Echtbetrieb → echte Wetterdaten') +
    r('simuliert', 'Immer simuliert', 'Reproduzierbar, ohne Internet') + r('echt', 'Immer echte Daten (Open-Meteo)', 'Aktuelle Werte am Standort; ohne Verbindung automatisch simuliert') +
    `<div class="form" style="margin-top:8px"><label>Ort<input id="wo" value="${esc(s.ort)}"></label><label>Breite<input id="wla" value="${s.lat}" style="width:90px"></label><label>Länge<input id="wlo" value="${s.lon}" style="width:90px"></label><button class="btn" id="wsv">Standort speichern</button></div>
    <p class="small mut">Sensor anbinden: <code>POST /api/robot/{id}/wetter</code> mit Roboter-Token und <code>{"temp":7.5,"rh":80,"wind":3.2,"regen":0}</code> – hat im Echtbetrieb 30 min Vorrang.</p>`);
}
function bindWetterSettings(el) {
  $$('[name=wq]', el).forEach((x) => x.onchange = () => guard(async () => { await post('/api/wetter/einstellungen', { quelle: x.value }); toast('Wetterquelle gespeichert'); route(); }));
  const b = $('#wsv', el); if (b) b.onclick = () => guard(async () => { await post('/api/wetter/einstellungen', { ort: $('#wo', el).value, lat: $('#wla', el).value.replace(',', '.'), lon: $('#wlo', el).value.replace(',', '.') }); toast('Standort gespeichert'); route(); });
}

PAGES['ou/teilabnahmen'] = { live: true, render: async (el) => {
  const gs = await gwSummary(); const r = await api('/api/ou/teilabnahmen');
  const ta = r.pruefungen.filter((x) => x.typ === 'teilabnahme');
  el.innerHTML = header('Objektüberwachung', 'Teilabnahmen & Prüfungen', 'Nach der Montage prüft die Objektüberwachung jedes Gewerk (Aufmaß/Scan gegen die Toleranz). Bauteile außerhalb der Toleranz werden nachgearbeitet, danach folgt die Teilabnahme – sie steht auf der Begleitkarte jedes Bauteils.') +
    card('Gewerke', table(['Gewerk', 'Montagefirma', 'Stand', 'Bauteile', ''], gs.map((g) => `<tr><td><b>${esc(g.kurz)}</b></td><td>${esc(g.montage_firma)}</td><td>${pill(STUFE_DE[g.stufe] || g.stufe, g.stufe === 'geprueft' ? 'ok' : 'acc')}</td><td class="num">${fmt(g.geprueft || 0)} / ${fmt(g.n || 0)}</td>
      <td>${g.key !== 'mauerwerk' && g.stufe === 'montiert' && can('objektueberwachung', 'gu', 'pruefen') ? `<button class="btn sm primary" data-oa="${g.key}">Teilabnahme durchführen</button>` : g.key === 'mauerwerk' ? '<a class="btn sm" href="#/bau/ablauf">Abschnitte</a>' : ''}</td></tr>`)), '', true) +
    card('Teilabnahmen', table(['Zeit', 'Gewerk', 'Ergebnis', 'durch'], ta.map((x) => `<tr><td class="mono small">${dt(x.event_time)}</td><td>${esc(x.gewerk || '')}</td><td>${esc(x.summary)}</td><td>${esc(x.akteur || '')}</td></tr>`), 'Noch keine Teilabnahme.'), '', true) +
    card('Alle Prüfereignisse auf der Baustelle', `<div class="scroll" style="max-height:420px">${table(['Zeit', 'Ereignis', 'durch'], r.pruefungen.slice().reverse().map((x) => `<tr><td class="mono small">${dt(x.event_time)}</td><td>${esc(x.summary)}</td><td>${esc(x.akteur || '')}</td></tr>`))}</div>`, '', true);
  bindGw(el);
} };

// ---------- Generalunternehmer
PAGES['gu/bauzeitenplan'] = { live: true, render: async (el) => {
  const r = await api('/api/gu/bauzeitenplan');
  const rows = r.zeilen; const ts = rows.flatMap((x) => [x.a, x.b, x.soll && x.soll.a, x.soll && x.soll.b]).filter(Boolean).map((x) => +new Date(x));
  let body = empty('Noch keine Termine', 'Sobald gefertigt, geliefert und montiert wird, entsteht der Ist-Plan.');
  if (ts.length) {
    const t0 = Math.min(...ts), t1 = Math.max(...ts, +new Date(r.uhr)); const span = Math.max(1, t1 - t0);
    const P = (x) => (100 * (+new Date(x) - t0) / span).toFixed(2);
    const days = []; for (let d = new Date(new Date(t0).toDateString()); +d <= t1; d.setDate(d.getDate() + 1)) days.push(new Date(d));
    let grp = '';
    body = `<div class="gantt"><div class="ax">${days.filter((d, i) => days.length < 22 || i % 2 === 0).map((d) => `<span style="left:${P(d)}%">${d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' })}</span>`).join('')}</div>` +
      rows.map((x) => { const g = x.gruppe !== grp ? `<div class="grp">${esc(grp = x.gruppe)}</div>` : '';
        return g + `<div class="row"><div>${esc(x.name)}<div class="small mut">${x.n ? `${x.n} Ereignisse` : 'noch nicht begonnen'}</div></div><div class="lane">
          ${x.soll ? `<i class="bar-s" style="left:${P(x.soll.a)}%;width:${Math.max(0.6, P(x.soll.b) - P(x.soll.a))}%" title="Soll ${dt(x.soll.a)} – ${dt(x.soll.b)}"></i>` : ''}
          ${x.a ? `<i class="bar-i" style="left:${P(x.a)}%;width:${Math.max(0.6, P(x.b) - P(x.a))}%" title="Ist ${dt(x.a)} – ${dt(x.b)}"></i>` : ''}
          <i class="now" style="left:${P(r.uhr)}%"></i></div></div>`; }).join('') + '</div>';
  }
  el.innerHTML = header('Generalunternehmer', 'Bauzeitenplan', 'Ist-Termine direkt aus den Begleitkarten-Ereignissen (dunkel) gegen den Rahmenterminplan (hell). Rote Linie = aktuelle (Simulations-)Zeit. Wetterpausen verschieben die Montage sichtbar.') +
    card('Balkenplan', `<div style="padding:12px 16px">${body}</div>`, '<span class="small mut">hell = Soll · dunkel = Ist</span>', true) +
    card('Termine', table(['Vorgang', 'Soll Beginn', 'Soll Ende', 'Ist Beginn', 'Ist Ende', 'Ereignisse'], rows.map((x) => `<tr><td>${esc(x.name)}</td><td class="mono small">${dt(x.soll && x.soll.a) || '–'}</td><td class="mono small">${dt(x.soll && x.soll.b) || '–'}</td><td class="mono small">${dt(x.a) || '–'}</td><td class="mono small">${dt(x.b) || '–'}</td><td class="num">${x.n}</td></tr>`)), '', true);
} };
PAGES['gu/koordination'] = { live: true, render: async (el) => {
  const r = await api('/api/gu/koordination');
  el.innerHTML = header('Generalunternehmer', 'Koordination & Behinderungen', 'Welches Gewerk kann als Nächstes? Fehlende Vorleistungen (z. B. Fenster erst nach dem Mauerwerk, Putz erst nach den Fenstern) und Wetterpausen auf einen Blick.',
    can('gu', 'simulation') && !noModel() ? '<button class="btn primary" data-gw="alle/komplett">▶ Alle Gewerke ausführen</button>' : '') +
    card('Gewerke', table(['Gewerk', 'Nachunternehmer', 'Stand', 'Behinderung', 'Wetterpausen', 'Verstöße', ''], r.gewerke.map((g) => `<tr><td>${esc(g.ico)} <b>${esc(g.kurz)}</b></td><td>${esc(g.firma)}</td><td>${pill(STUFE_DE[g.stufe] || g.stufe, g.stufe === 'geprueft' ? 'ok' : 'acc')}</td>
      <td class="small" style="${g.fehlt.length && g.stufe !== 'geprueft' ? 'color:var(--warn)' : ''}">${g.stufe === 'geprueft' ? '–' : g.fehlt.length ? 'wartet auf ' + esc(g.fehlt.join(', ')) : '<span style="color:var(--ok)">frei</span>'}</td>
      <td class="num">${g.wetterpausen}</td><td class="num" style="${g.verstoesse ? 'color:var(--bad)' : ''}">${g.verstoesse}</td><td><a class="btn sm" href="#/gewerke/${g.key}">Öffnen</a></td></tr>`)), '', true) +
    card('Wetterpausen', table(['Zeit', 'Gewerk', 'Grund'], r.wetterpausen.map((x) => `<tr><td class="mono small">${dt(x.event_time)}</td><td>${esc(x.gewerk)}</td><td>${esc(x.summary)}</td></tr>`), 'Bisher keine Wetterpausen.'), '', true);
  bindGw(el);
} };
PAGES['gu/nachunternehmer'] = { live: true, render: async (el) => {
  const [gs, fs] = await Promise.all([gwSummary(), api('/api/firmen')]);
  const fid = (n) => (fs.find((f) => f.name === n) || {}).id;
  const link = (n) => fid(n) ? `<a href="#/firmen/${fid(n)}">${esc(n)}</a>` : esc(n);
  el.innerHTML = header('Generalunternehmer', 'Nachunternehmer', 'Hersteller und ausführende Firmen je Gewerk mit Leistungsstand. Nachunternehmer melden sich mit eigener Rolle an und können nur ihr eigenes Gewerk ausführen (Demo: nu / demo = Holzbau Allgäu).') +
    card('Firmen je Gewerk', table(['Gewerk', 'Hersteller / Werk', 'Montage', 'Stand', 'Leistung'], gs.map((g) => `<tr><td>${esc(g.ico || '')} <b>${esc(g.kurz)}</b></td><td>${link(g.werk)}</td><td>${link(g.montage_firma.replace(/ \(.*/, ''))}</td>
      <td>${pill(STUFE_DE[g.stufe] || g.stufe, g.stufe === 'geprueft' ? 'ok' : 'acc')}</td><td style="width:22%">${stages(g.stufe).split('<div class="stlbl">')[0]}</td></tr>`)), '', true);
} };

// ---------- Rücksetzen: Gewerke hängen am Schritt „Bau“
Object.assign(ROUTE_PHASE, { gewerke: 'bau', 'gewerke/uebersicht': 'bau', 'gu/koordination': 'bau' });
GWKEYS.forEach((k) => { ROUTE_PHASE['gewerke/' + k] = 'bau'; });

// ---------- 1 Fertigung (v4): alle Produktionen mit Auswahlmenü – alles gleichzeitig oder jede Produktion einzeln
const ORIG_FERT = { produktion: PAGES['fertigung/produktion'], chargen: PAGES['fertigung/chargen'], produkte: PAGES['fertigung/produkte'] };
const getSel = () => { if (!S.prodSel) { try { S.prodSel = localStorage.getItem('bk_prodsel') || 'alle'; } catch (e) { S.prodSel = 'alle'; } } return S.prodSel; };
const setSel = (v) => { S.prodSel = v; try { localStorage.setItem('bk_prodsel', v); } catch (e) { /* egal */ } };
async function prodListe() { try { return await api('/api/fertigung/produktionen'); } catch (e) { return { liste: [] }; } }
function prodBar(r, sel, mitStart) {
  const grp = (t, typ) => { const xs = r.liste.filter((p) => p.typ === typ); return xs.length ? `<optgroup label="${t}">${xs.map((p) => `<option value="${esc(p.id)}" ${p.id === sel ? 'selected' : ''}>${p.fertig ? '✓ ' : ''}${esc(p.name)}</option>`).join('')}</optgroup>` : ''; };
  const cur = r.liste.find((p) => p.id === sel);
  const busy = r.busy || S.st?.busy; const darf = can('fertigung', 'simulation', 'gewerk', 'gu');
  const btn = !mitStart || !darf || noModel() ? '' : sel === 'alle'
    ? `<button class="btn primary" data-fstart="alle" ${busy ? 'disabled' : ''}>▶ Alle gleichzeitig produzieren</button>`
    : `<button class="btn primary" data-fstart="${esc(sel)}" ${busy || (cur && cur.fertig) ? 'disabled' : ''}>${cur && cur.fertig ? '✓ bereits produziert' : '▶ Diese Produktion starten'}</button>`;
  return `<div class="card" style="margin-bottom:14px"><div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:12px 16px">
    <label style="display:flex;flex-direction:column;gap:4px;flex:1;min-width:280px"><span class="small mut">Produktion / Werk auswählen</span>
    <select id="prodsel" style="padding:8px 10px;font:inherit;border:1px solid var(--bd);border-radius:6px;background:var(--panel);color:var(--tx)">
      <option value="alle" ${sel === 'alle' ? 'selected' : ''}>Alle Produktionen (Übersicht)</option>
      ${grp('Ziegel (Mauerwerk)', 'Ziegel')}${grp('Werke der Gewerke – Endprodukte', 'Werk (Endprodukt)')}${grp('Werkstoff-Produktionen – Vorprodukte', 'Werkstoff')}</select></label>${btn}</div>
    <div class="small mut" style="padding:0 16px 12px">„Alle gleichzeitig“ startet alle Werke in einem Auftrag (Ziegelwerk, alle Werkstoff-Produktionen und Werke der Gewerke). Einzeln: Werk auswählen und starten – eine Werkstoff-Produktion legt ihren Werkstoff auf Lager, das Werk des Gewerks nimmt ihn später von dort.</div></div>`;
}
function bindProdBar(el) {
  const s = $('#prodsel', el); if (s) s.onchange = () => { setSel(s.value); route(); };
  $$('[data-fstart]', el).forEach((b) => b.onclick = () => guard(async () => { await post('/api/fertigung/start', { auswahl: b.dataset.fstart }); toast('Produktion gestartet'); await poll(true); }));
}
async function zieglerAnsicht(el, r, sel, orig) {
  // bisherige Ziegel-Ansicht (inkl. Ofen live in PRO) unverändert – nur das Auswahlmenü kommt unter die Überschrift
  await orig.render(el);
  const hd = $('.pghd', el);
  if (hd) hd.insertAdjacentHTML('afterend', prodBar(r, sel, false)); else el.insertAdjacentHTML('afterbegin', prodBar(r, sel, false));
  bindProdBar(el);
}
const stPill = (p) => pill(p.status, p.fertig ? 'ok' : p.status === 'offen' ? 'warn' : 'acc');

PAGES['fertigung/produktion'] = { live: true, render: async (el) => {
  const sel = getSel(); const r = await prodListe();
  if (sel === 'ziegel') {
return zieglerAnsicht(el, r, sel, ORIG_FERT.produktion);
  }
  const cur = r.liste.find((p) => p.id === sel);
  let body;
  if (sel === 'alle' || !cur) {
    body = `<div class="kpis">${kpi('Produktionen', r.liste.length)}${kpi('fertig', r.liste.filter((p) => p.fertig).length + ' / ' + r.liste.length, '', 'ok')}${kpi('Chargen', r.liste.reduce((a, p) => a + p.chargen, 0))}${kpi('gesperrt (QS)', r.liste.reduce((a, p) => a + p.gesperrt, 0), 'automatisch nachproduziert', 'bad')}</div>` +
      card('Alle Produktionen', table(['Produktion / Werk', 'Art', 'Produkte', 'Menge', 'Chargen', 'Status', ''], r.liste.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="small mut">${esc(p.anlage || '')}</div></td><td>${esc(p.typ)}</td>
        <td class="small">${esc(p.produkte.slice(0, 3).join(' · '))}${p.produkte.length > 3 ? ` <span class="mut">+${p.produkte.length - 3}</span>` : ''}</td><td class="num small">${esc(p.menge)}</td><td class="num">${p.chargen}${p.gesperrt ? ` <span style="color:var(--bad)">(${p.gesperrt}✗)</span>` : ''}</td><td>${stPill(p)}</td>
        <td style="white-space:nowrap"><button class="btn sm" data-psel="${esc(p.id)}">Öffnen</button> ${can('fertigung', 'simulation', 'gewerk', 'gu') && !p.fertig ? `<button class="btn sm primary" data-fstart="${esc(p.id)}" ${r.busy ? 'disabled' : ''}>Einzeln starten</button>` : ''}</td></tr>`), 'Noch kein Modell geladen.'), '', true);
  } else {
    const ls = await api('/api/fertigung/chargen?auswahl=' + encodeURIComponent(sel));
    body = `<div class="kpis">${kpi('Status', esc(cur.status), '', cur.fertig ? 'ok' : 'acc')}${kpi('Menge', esc(cur.menge))}${kpi('Chargen', cur.chargen, `${cur.gesperrt} gesperrt`, cur.gesperrt ? 'bad' : '')}${cur.lager ? kpi('auf Lager', `${cur.lager} ${esc(cur.einheit)}`, 'für spätere Abnehmer', 'acc') : ''}</div>` +
      `<div class="grid g2">${card('Werk', `<table class="kv"><tr><th>Werk</th><td><b>${esc(cur.werk)}</b></td></tr><tr><th>Anlage</th><td>${esc(cur.anlage || '–')}</td></tr><tr><th>Art</th><td>${esc(cur.typ)}</td></tr>
        ${cur.zulieferer ? `<tr><th>Werkstoffe von</th><td class="small">${cur.zulieferer.map(esc).join('<br>') || '–'}</td></tr>` : ''}${cur.abnehmer ? `<tr><th>liefert an Gewerke</th><td class="small">${cur.abnehmer.map(esc).join(', ')}</td></tr>` : ''}
        ${cur.gewerk ? `<tr><th>Gewerk</th><td><a href="#/gewerke/${cur.gewerk}">Seite des Gewerks öffnen</a></td></tr>` : ''}</table>`)}
        ${card('Produkte', `<ul style="margin:0;padding:10px 16px 10px 32px">${cur.produkte.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`, '', true)}</div>` +
      card('Chargen & Werks-QS', table(['Charge', 'Produkt', 'Menge', 'produziert', 'QS', 'Prüfwerte'], ls.map((l) => `<tr class="click" data-open="lot:${esc(l.lot_key)}"><td class="mono"><b>${esc(l.lot)}</b></td><td>${esc((l.name || '').slice(0, 60))}</td><td class="num">${(+l.qty).toLocaleString('de-DE', { maximumFractionDigits: 2 })}</td><td class="mono small">${dt(l.produced_at)}</td><td>${pill(l.qs_status)}</td>
        <td class="small">${esc(Object.entries(JSON.parse(l.measured || '{}')).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · '))}</td></tr>`), 'Noch nicht produziert.'), '', true);
  }
  el.innerHTML = header('1 · Fertigung', 'Produktion', 'Alle Produktionen des Projekts: Ziegelwerk, die Werke der Gewerke (Endprodukte wie Fenster, Elementdecken, Stahlträger …) und die Werkstoff-Produktionen (Beton, Stahl, Holz, Glas, Profile …). Oben auswählen, ob alles gleichzeitig oder ein einzelnes Werk produziert wird.') +
    prodBar(r, sel, true) + body;
  bindProdBar(el); bindGw(el);
  $$('[data-psel]', el).forEach((b) => b.onclick = () => { setSel(b.dataset.psel); route(); });
} };

PAGES['fertigung/chargen'] = { live: true, render: async (el) => {
  const sel = getSel(); const r = await prodListe();
  if (sel === 'ziegel') { return zieglerAnsicht(el, r, sel, ORIG_FERT.chargen); }
  const ls = noModel() ? [] : await api('/api/fertigung/chargen?auswahl=' + encodeURIComponent(sel));
  const name = (g) => (r.liste.find((p) => p.id === g) || {}).werk || g;
  el.innerHTML = header('1 · Fertigung', 'Chargen & Werks-QS', 'Prüfwerte je Charge aus den Werkslaboren aller Produktionen. Gesperrte Chargen werden automatisch nachproduziert. Ein Klick öffnet die Begleitkarte der Charge – bei Endprodukten mit allen verwendeten Werkstoff-Chargen.') +
    prodBar(r, sel, false) +
    `<div class="kpis">${kpi('Chargen', ls.length)}${kpi('freigegeben', ls.filter((l) => l.qs_status === 'freigegeben').length, '', 'ok')}${kpi('gesperrt', ls.filter((l) => l.qs_status === 'gesperrt').length, '', 'bad')}</div>` +
    card('Chargen', `<div class="scroll" style="max-height:640px">${table(['Charge', 'Produkt', 'Werk', 'Menge', 'produziert', 'QS', 'Prüfwerte'], ls.map((l) => `<tr class="click" data-open="lot:${esc(l.lot_key)}"><td class="mono"><b>${esc(l.lot)}</b></td><td>${esc((l.name || '').split('(')[0].slice(0, 50))}</td><td class="small">${esc(name(l.gruppe))}</td>
      <td class="num">${(+l.qty).toLocaleString('de-DE', { maximumFractionDigits: 2 })}</td><td class="mono small">${dt(l.produced_at)}</td><td>${pill(l.qs_status)}</td><td class="small">${esc(Object.entries(JSON.parse(l.measured || '{}')).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · '))}</td></tr>`), 'Noch keine Chargen.')}</div>`, '', true);
  bindProdBar(el); bindGw(el);
} };

PAGES['fertigung/produkte'] = { render: async (el) => {
  const sel = getSel(); const r = await prodListe();
  if (sel === 'ziegel') { return zieglerAnsicht(el, r, sel, ORIG_FERT.produkte); }
  const ps = noModel() ? [] : await api('/api/fertigung/produkte?auswahl=' + encodeURIComponent(sel));
  el.innerHTML = header('1 · Fertigung', 'Produktpässe', 'Je Produkt (GTIN) ein Produktpass mit Leistungserklärung, Umweltdaten und allen Chargen – für Ziegel, alle Endprodukte der Gewerke und die Werkstoffe. Öffentlich über den QR-Code abrufbar, sobald das Produkt gefertigt wurde.') +
    prodBar(r, sel, false) +
    `<div class="grid g3">${ps.map((b) => `<div class="opt"><span class="small mut mono">${b.gtin}</span><h3>${esc(b.name)}</h3><div class="row"><span>Werk</span><b>${esc(b.werk || '–')}</b></div><div class="row"><span>Art</span><b>${esc(b.kind)}</b></div>
      <div class="row"><span>Bedarf</span><b>${esc(b.bedarf)}</b></div><div class="row"><span>Chargen</span><b>${b.chargen} (${b.gesperrt} gesperrt)</b></div>
      <div style="display:flex;gap:6px;margin-top:4px">${b.angelegt ? `<button class="btn sm primary" data-open="gtin:${b.gtin}">Produktpass</button><a class="btn sm" href="/01/${b.gtin}" target="_blank">öffentliche Ansicht</a>` : '<span class="small mut">Produktpass entsteht bei der Fertigung</span>'}</div></div>`).join('') || empty('Keine Produkte', 'Erst ein Modell laden.')}</div>`;
  bindProdBar(el);
  $$('[data-open]', el).forEach((b) => b.onclick = () => openObj(b.dataset.open));
} };

// ---------- Objektüberwachung: Dialoge (Bautagebuch-Einträge, Mängel mit Lokalisierung im Modell)
(function () {
  const st = document.createElement('style');
  st.textContent = `
.mdl-bg{position:fixed;inset:0;background:rgba(16,24,40,.45);z-index:200;display:flex;align-items:flex-start;justify-content:center;padding:4vh 16px;overflow:auto}
.mdl{background:var(--panel);color:var(--tx);border-radius:8px;box-shadow:0 24px 60px rgba(0,0,0,.3);width:min(780px,100%)}
.mdl.wide{width:min(1280px,100%)}
.mdl-h{display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--panel);border-radius:8px 8px 0 0;z-index:2}
.mdl-h b{font-size:15px}.mdl-h .r{margin-left:auto;display:flex;gap:6px;flex-wrap:wrap}.mdl-h .x{border:0;background:none;font-size:18px;cursor:pointer;color:var(--mut);padding:0 4px}
.mdl-b{padding:16px}
.fgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px}
.fgrid label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--mut)}.fgrid .full{grid-column:1/-1}
.fgrid textarea{min-height:58px;resize:vertical}
.fsec{grid-column:1/-1;font-size:11.5px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:var(--acc);border-top:1px solid var(--line);padding-top:10px;margin-top:4px}
.loc3d{position:relative;height:440px;border:1px solid var(--bd);border-radius:6px;overflow:hidden;background:var(--bg)}
.loc3d iframe{width:100%;height:100%;border:0;display:block}
.loc3d .hint{position:absolute;left:10px;top:10px;right:10px;background:rgba(255,255,255,.93);color:#1b2327;padding:7px 10px;border-radius:4px;font-size:12.5px;box-shadow:0 2px 8px rgba(0,0,0,.12);pointer-events:none}
.mgrid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:18px;align-items:start}
.locbox{background:var(--hov);border-radius:6px;padding:9px 11px;font-size:12.5px;line-height:1.5}
.locbox.ok{background:var(--okbg);border-left:3px solid var(--ok)}
.fotos img{max-height:110px;border-radius:6px;margin:4px 6px 0 0}
.persrow{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1.3fr) 74px 30px;gap:6px;margin-bottom:6px}
.vl{margin:6px 0 0;padding-left:18px;font-size:12.5px}.vl li{margin-bottom:3px}
.chipb{display:inline-block;white-space:nowrap;font-size:11.5px;font-weight:600;border-radius:3px;padding:2px 7px;margin:1px 3px 1px 0;background:var(--acc-l);color:var(--acc);cursor:pointer;border:0}
.chipb.entwurf{background:var(--warnbg);color:var(--warn)}
.filt{display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end;margin-bottom:12px}.filt label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--mut)}
td.ue{color:var(--bad);font-weight:600}
@media(max-width:900px){.mgrid,.fgrid{grid-template-columns:1fr}.persrow{grid-template-columns:1fr 1fr 60px 30px}}`;
  document.head.appendChild(st);
})();
function modal(title, body, o = {}) {
  closeModal();
  const m = document.createElement('div'); m.className = 'mdl-bg'; m.id = 'mdl';
  m.innerHTML = `<div class="mdl ${o.wide ? 'wide' : ''}"><div class="mdl-h"><b>${title}</b><span class="r">${o.acts || ''}</span><button class="x" data-x title="Schließen">✕</button></div><div class="mdl-b">${body}</div></div>`;
  document.body.appendChild(m);
  m.addEventListener('click', (e) => { if ((e.target === m && !o.sticky) || e.target.closest('[data-x]')) closeModal(); });
  return m.querySelector('.mdl');
}
function closeModal() { $('#mdl')?.remove(); }
window.addEventListener('hashchange', closeModal);   // Seitenwechsel schließt offene Dialoge
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('#mdl') && !$('#drawer')?.classList.contains('open')) closeModal(); });
const nl2br = (s) => esc(s || '').replace(/\n/g, '<br>') || '<span class="mut">–</span>';
const tagDe = (t) => new Date(t + 'T12:00').toLocaleDateString('de-DE', { weekday: 'long', day: '2-digit', month: '2-digit', year: 'numeric' });
function printHtml(title, html) {
  const w = window.open('', '_blank'); if (!w) return toast('Pop-up blockiert', true);
  w.document.write(`<!doctype html><html lang="de"><head><meta charset="utf-8"><title>${esc(title)}</title><link rel="stylesheet" href="/static/shell.css"><style>body{padding:24px;background:#fff}.r,.x,button,.loc3d{display:none!important}</style></head><body><h1 style="font-size:20px">${esc(title)}</h1>${html}</body></html>`);
  w.document.close(); setTimeout(() => w.print(), 400);
}
function showInTwin(m) {
  closeModal(); $('#drawer')?.classList.remove('open');
  location.hash = '#/projekt/zwilling';
  const send = () => TWIN?.contentWindow?.postMessage({ type: 'bk-mark', ...m }, location.origin);
  setTimeout(send, TWIN && TWIN.dataset.loaded ? 300 : 3000);
}

// ---------- Bautagebuch
const BTB_FELDER = [['leistungen', 'Ausgeführte Leistungen'], ['lieferungen', 'Lieferungen / Materialeingang'], ['geraete', 'Geräte & Maschinen'],
  ['behinderungen', 'Behinderungen / Unterbrechungen'], ['anordnungen', 'Anordnungen & Weisungen (AG / Bauleitung)'],
  ['besuche', 'Besuche, Besprechungen, Abnahmen'], ['besonderes', 'Besondere Vorkommnisse']];
const wxTag = (w) => w ? `${num(w.tmin)} … ${num(w.tmax)} °C · Wind bis ${num(w.wind)} m/s · ${w.regen ? 'Niederschlag bis ' + num(w.regen) + ' mm/h' : 'trocken'}` : '–';

PAGES['ou/bautagebuch'] = { live: true, render: async (el) => {
  const r = await api('/api/ou/bautagebuch'); S.btb = r;
  if (!S.gwList) await gwSummary();
  const gname = (k) => (S.gwList || []).find((g) => g.key === k)?.kurz || (k === 'mauerwerk' ? 'Mauerwerk' : k);
  const all = r.tage.flatMap((d) => d.eintraege); const ent = all.filter((e) => e.status === 'entwurf').length;
  const rows = r.tage.slice().reverse().map((d) => `<tr class="click" data-tag="${d.tag}">
    <td><b>${esc(new Date(d.tag + 'T12:00').toLocaleDateString('de-DE', { weekday: 'short', day: '2-digit', month: '2-digit', year: 'numeric' }))}</b></td>
    <td class="small">${d.witterung ? esc(wxTag(d.witterung)) : '–'}</td>
    <td class="small">${Object.entries(d.leistungen).map(([k, v]) => `${esc(gname(k))} <b>${fmt(v)}</b>`).join(' · ') || '–'}</td>
    <td class="num">${d.lieferungen.length || ''}</td><td class="num">${d.pruefungen.length || ''}</td>
    <td class="num" style="${d.besonderes.length ? 'color:var(--warn);font-weight:600' : ''}">${d.besonderes.length || ''}</td>
    <td>${d.eintraege.map((e) => `<button class="chipb ${e.status}" data-btb="${e.id}" title="${esc(e.kurz)}">${esc(e.nr)}${e.status === 'entwurf' ? ' ✎' : ' ✓'}</button>`).join('')}</td>
    <td style="text-align:right">${r.darf_anlegen ? `<button class="btn sm" data-new="${d.tag}">+ Eintrag</button>` : ''}</td></tr>`);
  el.innerHTML = header('Objektüberwachung', 'Bautagebuch', `Je Arbeitstag automatisch aus den Begleitkarten (Witterung, Leistungen je Gewerk, Lieferungen, Prüfungen, Besonderheiten) – ergänzt um eigene Einträge mit Personal, Geräten, Behinderungen, Anordnungen, Besuchen und Fotos. Klick auf einen Tag öffnet den Tagesbericht. ${esc(r.ou)}.`,
    (r.darf_anlegen ? '<button class="btn primary" id="btbNew">+ Eintrag anlegen</button>' : '')) +
    `<div class="kpis">${kpi('Bautage', fmt(r.tage.length))}${kpi('Einträge', fmt(all.length), 'manuell angelegt', 'acc')}${kpi('Entwürfe', fmt(ent), 'noch nicht freigegeben', ent ? 'bad' : 'ok')}${kpi('Tage mit Besonderheiten', fmt(r.tage.filter((d) => d.besonderes.length).length))}</div>` +
    card('Bautage', table(['Datum', 'Witterung', 'Leistungen', 'Lieferungen', 'Prüfungen', 'Besonderheiten', 'Einträge', ''], rows,
      'Noch keine Bautage – sobald auf der Baustelle gearbeitet wird (oder du einen Eintrag anlegst), erscheinen sie hier.'), '', true);
  $('#btbNew', el)?.addEventListener('click', () => btbForm({ tag: r.heute }));
  $$('[data-new]', el).forEach((b) => b.onclick = (e) => { e.stopPropagation(); btbForm({ tag: b.dataset.new }); });
  $$('[data-btb]', el).forEach((b) => b.onclick = (e) => { e.stopPropagation(); guard(() => btbShow(+b.dataset.btb)); });
  $$('tr[data-tag]', el).forEach((t) => t.onclick = () => btbTag(t.dataset.tag));
} };

function btbTag(tag) {
  const r = S.btb; const d = r.tage.find((x) => x.tag === tag); if (!d) return;
  const gname = (k) => (S.gwList || []).find((g) => g.key === k)?.kurz || (k === 'mauerwerk' ? 'Mauerwerk' : k);
  const auto = `<table class="kv">
    <tr><th>Witterung</th><td>${d.witterung ? esc(wxTag(d.witterung)) + ` <span class="small mut">(${esc(d.witterung.quelle || '')})</span>` : '–'}</td></tr>
    <tr><th>Arbeitszeit (erste/letzte Buchung)</th><td>${d.von ? `${esc(d.von)} – ${esc(d.bis)} Uhr` : '–'}</td></tr>
    <tr><th>Firmen auf der Baustelle</th><td>${Object.entries(d.firmen || {}).map(([f, g]) => `${esc(f)} <span class="small mut">(${g.map(gname).map(esc).join(', ')})</span>`).join('<br>') || '–'}</td></tr>
    <tr><th>Leistungen</th><td>${Object.entries(d.leistungen).map(([k, v]) => `${esc(gname(k))}: <b>${fmt(v)}</b> Bauteile`).join('<br>') || '–'}</td></tr>
    <tr><th>Lieferungen</th><td class="small">${d.lieferungen.map(esc).join('<br>') || '–'}</td></tr>
    <tr><th>Prüfungen</th><td class="small">${d.pruefungen.map(esc).join('<br>') || '–'}</td></tr>
    <tr><th>Besonderheiten</th><td class="small" style="${d.besonderes.length ? 'color:var(--warn)' : ''}">${d.besonderes.map(esc).join('<br>') || '–'}</td></tr></table>`;
  const ein = d.eintraege.length ? `<table class="t"><tbody>${d.eintraege.map((e) => `<tr class="click" data-btb="${e.id}"><td><b class="mono">${esc(e.nr)}</b></td><td>${pill(e.status === 'entwurf' ? 'Entwurf' : 'freigegeben', e.status === 'entwurf' ? 'warn' : 'ok')}</td><td class="small">${esc(e.kurz || '')}</td><td class="small mut">${esc(e.verfasser || '')}</td></tr>`).join('')}</tbody></table>`
    : '<div class="empty">Noch kein Eintrag für diesen Tag.</div>';
  const m = modal(`Bautagebuch · ${esc(tagDe(tag))}`, `<div class="mgrid"><div>${card('Automatisch aus den Begleitkarten', auto)}</div><div>${card('Einträge', ein, r.darf_anlegen ? '<button class="btn sm primary" id="tNew">+ Eintrag für diesen Tag</button>' : '', true)}</div></div>`,
    { wide: true, acts: '<button class="btn sm" id="tPr">Drucken</button>' });
  $('#tNew', m)?.addEventListener('click', () => btbForm({ tag }));
  $$('[data-btb]', m).forEach((x) => x.onclick = () => guard(() => btbShow(+x.dataset.btb)));
  $('#tPr', m).onclick = () => printHtml(`Bautagebuch ${tagDe(tag)}`, auto);
}

async function btbShow(id) {
  const e = await api('/api/ou/bautagebuch/' + id);
  const pers = e.personal.length ? `<table class="t"><thead><tr><th>Firma</th><th>Gewerk / Tätigkeit</th><th class="num">Arbeitskräfte</th></tr></thead><tbody>${e.personal.map((p) => `<tr><td>${esc(p.firma)}</td><td>${esc(p.gewerk || '')}</td><td class="num">${fmt(+p.anzahl || 0)}</td></tr>`).join('')}
    <tr><td colspan="2"><b>Summe</b></td><td class="num"><b>${fmt(e.personal.reduce((a, p) => a + (+p.anzahl || 0), 0))}</b></td></tr></tbody></table>` : '<span class="mut">–</span>';
  const body = `<table class="kv">
    <tr><th>Datum</th><td><b>${esc(tagDe(e.tag))}</b></td></tr>
    <tr><th>Status</th><td>${e.status === 'entwurf' ? pill('Entwurf – noch nicht freigegeben', 'warn') : pill(`freigegeben von ${e.freigabe?.wer || ''} am ${dt(e.freigabe?.t)}`, 'ok')}</td></tr>
    <tr><th>Arbeitszeit</th><td>${esc(e.beginn || '–')} – ${esc(e.ende || '–')} Uhr</td></tr>
    <tr><th>Witterung</th><td>${nl2br(e.wetter_text)}${e.wetter ? `<div class="small mut">Messwerte: ${esc(wxTag(e.wetter))}${e.wetter.rh != null ? ` · ${Math.round(e.wetter.rh)} % rF` : ''} (${esc(e.wetter.quelle || '')})</div>` : ''}</td></tr>
    <tr><th>Personal</th><td>${pers}</td></tr>
    ${BTB_FELDER.map(([k, l]) => `<tr><th>${esc(l)}</th><td>${nl2br(e[k])}</td></tr>`).join('')}
    <tr><th>Fotos</th><td class="fotos">${e.fotos.map((f) => `<a href="${esc(f)}" target="_blank"><img src="${esc(f)}" alt="Foto"></a>`).join('') || '<span class="mut">–</span>'}</td></tr>
    <tr><th>Verfasser</th><td>${esc(e.verfasser || '')} <span class="mut">(${esc(e.verfasser_org || '')})</span> · angelegt ${esc(dt(e.erstellt))}${e.geaendert ? ` · geändert ${esc(dt(e.geaendert))}` : ''}</td></tr></table>`;
  const m = modal(`${esc(e.nr)} · Bautagebuch ${esc(new Date(e.tag + 'T12:00').toLocaleDateString('de-DE'))}`, body, {
    acts: `${e.darf_bearbeiten ? '<button class="btn sm" id="bEd">Bearbeiten</button>' : ''}${e.darf_freigeben ? '<button class="btn sm primary" id="bFr">Freigeben (unterzeichnen)</button>' : ''}<button class="btn sm" id="bPr">Drucken</button>` });
  $('#bEd', m)?.addEventListener('click', () => btbForm(e));
  $('#bFr', m)?.addEventListener('click', () => guard(async () => { if (!confirm(`${e.nr} freigeben? Danach ist der Eintrag nicht mehr änderbar.`)) return; await post(`/api/ou/bautagebuch/${id}/freigeben`); toast(`${e.nr} freigegeben`); refreshPage(); btbShow(id); }));
  $('#bPr', m).onclick = () => printHtml(`${e.nr} – Bautagebuch ${tagDe(e.tag)}`, body);
}

async function btbForm(pre) {
  const edit = !!pre.id;
  const v = edit ? pre : await api('/api/ou/bautagebuch/vorschlag?tag=' + encodeURIComponent(pre.tag || ''));
  const firmen = edit ? (S.btbFirmen || []) : (S.btbFirmen = v.firmen_alle || []);
  const prow = (p = {}) => `<div class="persrow"><input list="btbF" placeholder="Firma" data-p="firma" value="${esc(p.firma || '')}"><input placeholder="Gewerk / Tätigkeit" data-p="gewerk" value="${esc(p.gewerk || '')}"><input type="number" min="0" placeholder="Anz." data-p="anzahl" value="${esc(p.anzahl ?? '')}"><button type="button" class="btn sm ghost" data-del title="Zeile entfernen">✕</button></div>`;
  const body = `<form id="btbF0" class="fgrid">
    <label>Datum<input type="date" name="tag" value="${esc(v.tag)}" ${edit ? 'disabled' : ''} required></label>
    <div class="fgrid" style="grid-template-columns:1fr 1fr;gap:10px"><label>Arbeitsbeginn<input type="time" name="beginn" value="${esc(v.beginn || '')}"></label><label>Arbeitsende<input type="time" name="ende" value="${esc(v.ende || '')}"></label></div>
    <label class="full">Witterung <span class="small">(aus den Wetterdaten vorbelegt – ergänzbar, z. B. „bewölkt, ab 14 Uhr Schauer“)</span><input name="wetter_text" value="${esc(v.wetter_text || '')}"></label>
    ${v.wetter ? `<div class="full small mut" style="margin-top:-6px">Messwerte: ${esc(wxTag(v.wetter))}${v.wetter.rh != null ? ` · ${Math.round(v.wetter.rh)} % rF` : ''} · Quelle ${esc(v.wetter.quelle || '')}</div>` : ''}
    <div class="fsec">Personal auf der Baustelle</div>
    <div class="full"><div id="pers">${(v.personal.length ? v.personal : [{}]).map(prow).join('')}</div>
      <button type="button" class="btn sm" id="pAdd">+ Firma</button> <span class="small mut" id="pSum"></span><datalist id="btbF">${firmen.map((f) => `<option value="${esc(f)}">`).join('')}</datalist></div>
    <div class="fsec">Tagesbericht</div>
    ${BTB_FELDER.map(([k, l]) => `<label class="${['leistungen', 'besonderes'].includes(k) ? 'full' : ''}">${esc(l)}<textarea name="${k}" rows="${k === 'leistungen' ? 4 : 3}">${esc(v[k] || '')}</textarea></label>`).join('')}
    <div class="fsec">Fotos & Verfasser</div>
    <label>Fotos (mehrere möglich)<input type="file" name="fotos" accept="image/*" multiple capture="environment"></label>
    <div class="small mut" style="align-self:end">Verfasser: <b>${esc(S.me?.name || '')}</b> (${esc(S.me?.org || '')})${edit && pre.fotos.length ? `<br>${pre.fotos.length} Foto(s) bereits angehängt` : ''}</div>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end;border-top:1px solid var(--line);padding-top:12px"><button type="button" class="btn" data-x>Abbrechen</button><button class="btn primary">${edit ? 'Änderungen speichern' : 'Eintrag anlegen'}</button></div>
  </form>`;
  const m = modal(edit ? `${esc(pre.nr)} bearbeiten` : 'Neuer Bautagebuch-Eintrag', body, { sticky: true });
  const f = $('#btbF0', m);
  const sum = () => { $('#pSum', m).textContent = `Summe: ${$$('[data-p=anzahl]', m).reduce((a, x) => a + (+x.value || 0), 0)} Arbeitskräfte`; };
  const bindRows = () => { $$('[data-del]', m).forEach((b) => b.onclick = () => { b.parentElement.remove(); sum(); }); $$('[data-p=anzahl]', m).forEach((x) => x.oninput = sum); };
  bindRows(); sum();
  $('#pAdd', m).onclick = () => { $('#pers', m).insertAdjacentHTML('beforeend', prow()); bindRows(); };
  if (!edit) f.tag.onchange = () => guard(async () => {
    const n = await api('/api/ou/bautagebuch/vorschlag?tag=' + f.tag.value);
    ['beginn', 'ende', 'wetter_text', ...BTB_FELDER.map((x) => x[0])].forEach((k) => { if (f[k] && n[k] != null && !['behinderungen', 'anordnungen', 'besuche'].includes(k)) f[k].value = n[k]; });
    $('#pers', m).innerHTML = (n.personal.length ? n.personal : [{}]).map(prow).join(''); bindRows(); sum(); v.wetter = n.wetter;
  });
  f.onsubmit = (ev) => { ev.preventDefault(); guard(async () => {
    const fd = new FormData(f);
    if (edit) fd.delete('tag');
    fd.append('personal', JSON.stringify($$('.persrow', m).map((r) => ({ firma: $('[data-p=firma]', r).value.trim(), gewerk: $('[data-p=gewerk]', r).value.trim(), anzahl: +$('[data-p=anzahl]', r).value || 0 })).filter((p) => p.firma)));
    if (v.wetter) fd.append('wetter', JSON.stringify(v.wetter));
    const r = await api(edit ? `/api/ou/bautagebuch/${pre.id}` : '/api/ou/bautagebuch', { method: 'POST', body: fd });
    toast(edit ? `${r.nr} gespeichert` : `${r.nr} angelegt`); refreshPage(); btbShow(r.id);
  }); };
}

// ---------- Mängel (mit Lokalisierung im 3D-Modell)
const M_LBL = { offen: 'offen', in_bearbeitung: 'in Bearbeitung', behoben: 'behoben – Abnahme ausstehend', abgenommen: 'abgenommen', abgelehnt: 'abgelehnt' };
const M_CLS = { offen: 'bad', in_bearbeitung: 'warn', behoben: 'acc', abgenommen: 'ok', abgelehnt: '' };
S.mf = { status: '', gewerk: '', geschoss: '', ue: false, q: '' };
const gwName = (D, k) => (D.gewerke?.[k]?.name) || k || '–';
const mOrt = (m) => [m.geschoss, m.bauteil || m.wall_name || (m.objekt_kind === 'section' ? 'Abschnitt ' + m.objekt_key : m.objekt_kind === 'building' ? 'Gebäude' : ''), m.ort_text].filter(Boolean).join(' · ');

async function maengelPage(el, eyebrow, title) {
  const D = await api('/api/pro/maengel'); S.mD = D; const f = S.mf;
  const s = D.statistik, ue = D.maengel.filter((m) => m.ueberfaellig).length;
  const geschosse = [...new Set([...D.maengel.map((m) => m.geschoss), ...D.bauteile.map((b) => b.geschoss), ...D.waende.map((w) => w.geschoss)].filter(Boolean))].sort();
  const rows = D.maengel.filter((m) => (!f.status || m.status === f.status) && (!f.gewerk || m.gewerk === f.gewerk) && (!f.geschoss || m.geschoss === f.geschoss)
    && (!f.ue || m.ueberfaellig) && (!f.q || `${m.nr} ${m.titel} ${m.beschreibung} ${mOrt(m)} ${m.org_name}`.toLowerCase().includes(f.q.toLowerCase())));
  const g = D.gewaehrleistung;
  el.innerHTML = header(eyebrow, title, 'Mängel an jedem Bauteil aller Gewerke – im 3D-Modell lokalisiert, mit Fotos, Frist und zuständiger Firma. Klick auf einen Mangel öffnet alle Details mit seiner Lage im Modell. Jeder Statuswechsel steht auf der Begleitkarte des Bauteils.',
    D.darf_melden ? '<button class="btn primary" id="mNew">+ Mangel anlegen</button>' : '') +
    `<div class="kpis">${kpi('offen', fmt(s.offen || 0), '', s.offen ? 'bad' : '')}${kpi('in Bearbeitung', fmt(s.in_bearbeitung || 0))}${kpi('behoben (zu prüfen)', fmt(s.behoben || 0), '', 'acc')}${kpi('abgenommen', fmt(s.abgenommen || 0), '', 'ok')}${kpi('überfällig', fmt(ue), '', ue ? 'bad' : '')}</div>` +
    `<div class="note">${g.abnahme ? `Abnahme am <b>${esc(g.abnahme)}</b> · Gewährleistung ${g.jahre} Jahre bis <b>${esc(g.ende)}</b> → neue Mängel laufen als <b>Gewährleistungsmängel</b>.` : `Bauphase (noch keine Abnahme). Gewährleistungsfrist laut Vertrag: ${g.jahre} Jahre ab Abnahme.`}</div>` +
    `<div class="filt"><label>Status<select id="fS"><option value="">alle</option>${Object.entries(M_LBL).map(([k, l]) => `<option value="${k}" ${f.status === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></label>
      <label>Gewerk<select id="fG"><option value="">alle</option>${Object.entries(D.gewerke).map(([k, x]) => `<option value="${k}" ${f.gewerk === k ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select></label>
      <label>Geschoss<select id="fO"><option value="">alle</option>${geschosse.map((x) => `<option ${f.geschoss === x ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select></label>
      <label style="flex:1;min-width:180px">Suche<input id="fQ" value="${esc(f.q)}" placeholder="Nr., Titel, Ort, Firma …"></label>
      <label style="flex-direction:row;align-items:center;gap:6px;padding-bottom:8px"><input type="checkbox" id="fU" ${f.ue ? 'checked' : ''}> nur überfällige</label></div>` +
    card(`Mängelliste (${rows.length}${rows.length !== D.maengel.length ? ' von ' + D.maengel.length : ''})`, table(['Nr.', 'Mangel', 'Ort im Modell', 'Gewerk', 'Schwere', 'Zuständig', 'Frist', 'Status'], rows.map((m) => `<tr class="click" data-m="${m.id}">
      <td class="mono"><b>${esc(m.nr)}</b></td><td><b>${esc(m.titel)}</b><div class="small mut">${esc(m.kategorie)}${m.fotos.length ? ` · 📷 ${m.fotos.length}` : ''}${m.phase === 'gewaehrleistung' ? ' · Gewährleistung' : ''}</div></td>
      <td class="small">${m.pos || m.element ? '📍 ' : ''}${esc(mOrt(m) || '–')}</td><td class="small">${esc(gwName(D, m.gewerk))}</td>
      <td>${pill(m.schwere, m.schwere.startsWith('schwer') ? 'bad' : m.schwere === 'mittel' ? 'warn' : '')}</td><td class="small">${esc(m.org_name || 'offen')}</td>
      <td class="${m.ueberfaellig ? 'ue' : ''} small">${esc(m.frist || '–')}${m.ueberfaellig ? ' ⚠' : ''}</td><td>${pill(M_LBL[m.status] || m.status, M_CLS[m.status])}</td></tr>`),
      D.maengel.length ? 'Kein Mangel passt zum Filter.' : 'Noch keine Mängel gemeldet.'), '', true);
  $('#mNew', el)?.addEventListener('click', () => mForm());
  const upd = () => { f.status = $('#fS', el).value; f.gewerk = $('#fG', el).value; f.geschoss = $('#fO', el).value; f.ue = $('#fU', el).checked; f.q = $('#fQ', el).value; route(); };
  ['#fS', '#fG', '#fO', '#fU'].forEach((s) => $(s, el).onchange = upd);
  $('#fQ', el).onkeydown = (e) => { if (e.key === 'Enter') upd(); }; $('#fQ', el).onchange = upd;
  $$('tr[data-m]', el).forEach((t) => t.onclick = () => guard(() => mDetail(+t.dataset.m)));
}
PAGES['ou/maengel'] = { live: true, render: (el) => maengelPage(el, 'Objektüberwachung', 'Mängel') };
PAGES['bau/maengel'] = { live: true, render: (el) => maengelPage(el, '4 · Bau', 'Mängel & Objektüberwachung') };

async function mDetail(id) {
  const m = await api('/api/pro/maengel/' + id); const D = S.mD || await api('/api/pro/maengel');
  const loc = !!(m.pos || m.element);
  const src = loc ? `/zwilling?embed=1${m.element ? '&guid=' + encodeURIComponent(m.element) : ''}${m.pos ? '&mark=' + m.pos.join(',') : '&mark='}&label=${encodeURIComponent(m.nr)}` : '';
  const info = `<table class="kv">
    <tr><th>Status</th><td>${pill(M_LBL[m.status] || m.status, M_CLS[m.status])} ${m.ueberfaellig ? pill('überfällig', 'bad') : ''} ${m.phase === 'gewaehrleistung' ? pill('Gewährleistung', 'acc') : ''}</td></tr>
    <tr><th>Kategorie · Schwere</th><td>${esc(m.kategorie)} · ${pill(m.schwere, m.schwere.startsWith('schwer') ? 'bad' : m.schwere === 'mittel' ? 'warn' : '')}</td></tr>
    <tr><th>Beschreibung</th><td>${nl2br(m.beschreibung)}</td></tr>
    <tr><th>Geschoss</th><td>${esc(m.geschoss || '–')}</td></tr>
    <tr><th>Gewerk</th><td>${esc(gwName(D, m.gewerk))}</td></tr>
    <tr><th>Bauteil</th><td>${esc(m.bauteil || m.wall_name || (m.objekt_kind === 'building' ? 'Gebäude allgemein' : m.objekt_kind === 'section' ? 'Bauabschnitt ' + m.objekt_key : '–'))}${m.element ? `<div class="small mono mut">${esc(m.element)}</div>` : ''}</td></tr>
    <tr><th>Ortsangabe</th><td>${esc(m.ort_text || '–')}</td></tr>
    <tr><th>Lage im Modell (x / y / z)</th><td class="mono">${m.pos ? m.pos.map((x) => num(x, 2)).join(' / ') + ' m' : (m.element ? 'Bauteilmitte' : '–')}</td></tr>
    <tr><th>Zuständige Firma</th><td><b>${esc(m.org_name || 'offen')}</b></td></tr>
    <tr><th>Frist</th><td class="${m.ueberfaellig ? 'ue' : ''}">${esc(m.frist || '–')}</td></tr>
    <tr><th>Gemeldet</th><td>${esc(dt(m.erstellt))} von ${esc(m.verlauf[0]?.wer || m.erstellt_von || '')} <span class="mut">(${esc(m.verlauf[0]?.org || '')})</span></td></tr>
    <tr><th>Fotos</th><td class="fotos">${m.fotos.map((x) => `<a href="${esc(x)}" target="_blank"><img src="${esc(x)}" alt="Foto"></a>`).join('') || '<span class="mut">–</span>'}</td></tr></table>
    <h3 style="font-size:13px;margin:14px 0 4px">Verlauf</h3><ul class="vl">${m.verlauf.map((v) => `<li>${esc(dt(v.t))} – <b>${esc(M_LBL[v.status] || v.status)}</b> · ${esc(v.wer || '')} (${esc(v.org || '')})${v.text ? ': ' + esc(v.text) : ''}</li>`).join('')}</ul>
    ${m.aktionen.length ? `<div class="locbox" style="margin-top:12px"><b>Bearbeiten</b><div class="form" style="margin-top:6px"><input id="mK" placeholder="Kommentar" style="flex:1;min-width:160px"><input type="file" id="mF" accept="image/*" style="max-width:200px"></div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">${m.aktionen.map((a) => `<button class="btn sm ${['behoben', 'abgenommen'].includes(a.status) ? 'primary' : ''}" data-s="${a.status}">${esc(a.label)}</button>`).join('')}</div></div>` : ''}`;
  const right = loc ? `<div class="loc3d"><iframe src="${src}" title="Lage im Modell"></iframe><div class="hint">📍 <b>${esc(m.nr)}</b> – ${esc(mOrt(m))}</div></div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">${m.element ? `<button class="btn sm" id="mBk">Begleitkarte des Bauteils</button>` : ''}<button class="btn sm" id="mTw">Im großen 3D-Zwilling zeigen</button></div>`
    : `<div class="locbox">Dieser Mangel ist nicht im Modell lokalisiert (${esc(mOrt(m) || 'Gebäude allgemein')}).</div>`;
  const md = modal(`${esc(m.nr)} · ${esc(m.titel)}`, `<div class="mgrid"><div>${info}</div><div>${right}</div></div>`, { wide: true, acts: '<button class="btn sm" id="mPr">Drucken</button>' });
  $('#mPr', md).onclick = () => printHtml(`${m.nr} – ${m.titel}`, info);
  $('#mBk', md)?.addEventListener('click', () => openObj('el:' + m.element));
  $('#mTw', md)?.addEventListener('click', () => showInTwin({ guid: m.element, point: m.pos, label: m.nr }));
  $$('[data-s]', md).forEach((b) => b.onclick = () => guard(async () => {
    const fd = new FormData(); fd.append('status', b.dataset.s); fd.append('kommentar', $('#mK', md).value);
    const fl = $('#mF', md).files[0]; if (fl) fd.append('foto', fl);
    await api(`/api/pro/maengel/${id}/status`, { method: 'POST', body: fd }); toast('Status geändert'); refreshPage(); mDetail(id);
  }));
}

async function mForm() {
  const D = await api('/api/pro/maengel'); S.mD = D;
  const geschosse = [...new Set([...D.bauteile.map((b) => b.geschoss), ...D.waende.map((w) => w.geschoss)].filter(Boolean))].sort();
  const L = { mode: '3d' }; let orgTouched = false;
  const body = `<div class="mgrid"><form id="mF0" class="fgrid">
    <label class="full">Titel *<input name="titel" required placeholder="z. B. Riss im Putz, Fuge offen, Glas zerkratzt"></label>
    <label>Kategorie<select name="kategorie">${D.kategorien.map((k) => `<option>${esc(k)}</option>`).join('')}</select></label>
    <label>Schwere<select name="schwere">${D.schwere.map((k) => `<option ${k === 'mittel' ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select></label>
    <label class="full">Beschreibung<textarea name="beschreibung" rows="3" placeholder="Was ist mangelhaft? Ausmaß, Ursache (falls bekannt), gefordertes Soll"></textarea></label>
    <div class="fsec">Lokalisierung im Modell</div>
    <label class="full">Art<select id="lMode"><option value="3d">Im 3D-Modell anklicken (rechts)</option><option value="liste">Bauteil aus Liste wählen</option><option value="wand">Mauerwerk: Wand / Schicht / Position</option><option value="gebaeude">Gebäude allgemein (ohne Bauteil)</option></select></label>
    <div class="full fgrid hidden" id="lListe" style="grid-template-columns:1fr 1fr">
      <label>Geschoss<select id="lG"><option value="">alle</option>${geschosse.map((x) => `<option>${esc(x)}</option>`).join('')}</select></label>
      <label>Gewerk<select id="lW"><option value="">alle</option>${Object.entries(D.gewerke).filter(([k]) => k !== 'mauerwerk').map(([k, x]) => `<option value="${k}">${esc(x.name)}</option>`).join('')}</select></label>
      <label class="full">Bauteil<select id="lB"></select></label></div>
    <div class="full fgrid hidden" id="lWand" style="grid-template-columns:2fr 1fr 1fr">
      <label>Wand<select id="wW">${D.waende.map((w) => `<option value="${esc(w.wall)}">${esc(w.wall_name)}${w.geschoss ? ' · ' + esc(w.geschoss) : ''}</option>`).join('')}</select></label>
      <label>Schicht<input id="wS" type="number" min="1" value="1"></label><label>Position (m)<input id="wP" type="number" step="0.1" value="0"></label></div>
    <label class="full">Ortsangabe (Raum, Achse, Höhe …)<input name="ort_text" placeholder="z. B. Wohnen EG, Achse B/3, ca. 1,20 m über OKFF"></label>
    <div class="full locbox" id="lInfo">Noch keine Stelle gewählt – klicke rechts im 3D-Modell auf die Stelle des Mangels.</div>
    <div class="fsec">Zuständigkeit & Nachweis</div>
    <label>Zuständige Firma<select name="org_id" id="mOrg"><option value="">– offen –</option>${D.firmen.map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select></label>
    <label>Frist (leer = automatisch)<input type="date" name="frist"></label>
    <label class="full">Fotos (mehrere möglich)<input type="file" name="fotos" accept="image/*" multiple capture="environment"></label>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end;border-top:1px solid var(--line);padding-top:12px"><button type="button" class="btn" data-x>Abbrechen</button><button class="btn primary">Mangel anlegen</button></div>
  </form>
  <div><div class="loc3d"><iframe id="mPick" src="/zwilling?embed=1&pick=1" title="Mangel im Modell lokalisieren"></iframe><div class="hint" id="mHint">🖱 Klicke auf die Stelle des Mangels – drehen: ziehen · zoomen: Mausrad</div></div>
    <p class="small mut">Der Klickpunkt wird als Koordinate (x/y/z im Modell) gespeichert; das getroffene Bauteil, sein Geschoss und Gewerk werden übernommen und die zuständige Firma vorgeschlagen.</p></div></div>`;
  const md = modal('Neuen Mangel anlegen', body, { wide: true, sticky: true });
  const f = $('#mF0', md);
  const wallGeschoss = (w) => D.waende.find((x) => x.wall === w)?.geschoss;
  const firma = (gw) => { if (orgTouched || !gw) return; const n = D.gewerke[gw]?.firma; const o = n && D.firmen.find((x) => x.name === n); if (o) f.org_id.value = o.id; };
  const info = () => {
    const t = L.mode === 'gebaeude' ? 'Gebäude allgemein – ohne Bauteilbezug.' : L.mode === 'wand' ? `Mauerwerk: ${esc($('#wW', md).selectedOptions[0]?.text || '')}, Schicht ${esc($('#wS', md).value)}, Position ${esc($('#wP', md).value)} m (nächster Stein wird verknüpft)`
      : L.guid || L.pos ? `<b>${esc(L.name || '')}</b>${L.geschoss ? ' · ' + esc(L.geschoss) : ''}${L.gewerk ? ' · ' + esc(gwName(D, L.gewerk)) : ''}${L.pos ? `<br><span class="mono">x ${num(L.pos[0], 2)} · y ${num(L.pos[1], 2)} · z ${num(L.pos[2], 2)} m</span>` : ''}${L.kind === 'ctx' ? '<br><span class="small mut">Objekt ohne eigene Begleitkarte – wird als Ort am Gebäude gespeichert.</span>' : ''}`
      : (L.mode === 'liste' ? 'Bauteil in der Liste wählen.' : 'Noch keine Stelle gewählt – klicke rechts im 3D-Modell auf die Stelle des Mangels.');
    $('#lInfo', md).innerHTML = t; $('#lInfo', md).classList.toggle('ok', !!(L.guid || L.pos || ['gebaeude', 'wand'].includes(L.mode)));
  };
  const fillB = () => { const g = $('#lG', md).value, w = $('#lW', md).value;
    const bs = D.bauteile.filter((b) => (!g || b.geschoss === g) && (!w || b.gewerk === w));
    $('#lB', md).innerHTML = `<option value="">– ${bs.length} Bauteile –</option>` + bs.map((b) => `<option value="${esc(b.guid)}">${esc(b.name)} · ${esc(gwName(D, b.gewerk))}${b.geschoss ? ' · ' + esc(b.geschoss) : ''}</option>`).join(''); };
  fillB();
  $('#lMode', md).onchange = () => { L.mode = $('#lMode', md).value; $('#lListe', md).classList.toggle('hidden', L.mode !== 'liste'); $('#lWand', md).classList.toggle('hidden', L.mode !== 'wand');
    if (L.mode === 'wand') firma('mauerwerk'); info(); };
  $('#lG', md).onchange = $('#lW', md).onchange = fillB;
  $('#lB', md).onchange = () => { const b = D.bauteile.find((x) => x.guid === $('#lB', md).value);
    Object.assign(L, b ? { guid: b.guid, kind: 'el', name: b.name, gewerk: b.gewerk, geschoss: b.geschoss, pos: null } : { guid: null, pos: null });
    if (b) { firma(b.gewerk); $('#mPick', md).contentWindow?.postMessage({ type: 'bk-mark', guid: b.guid, label: '?' }, location.origin); }
    info(); };
  ['#wW', '#wS', '#wP'].forEach((s) => $(s, md).oninput = info);
  f.org_id.onchange = () => { orgTouched = true; };
  const onPick = (e) => {
    if (e.origin !== location.origin || !e.data || e.data.type !== 'bk-picked' || !document.body.contains(md)) return;
    const p = e.data; const b = D.bauteile.find((x) => x.guid === p.guid);
    Object.assign(L, { mode: '3d', guid: p.guid, kind: p.kind, name: p.name, pos: p.point, gewerk: p.gewerk || b?.gewerk || null, geschoss: b?.geschoss || (p.wall ? wallGeschoss(p.wall) : null) });
    $('#lMode', md).value = '3d'; $('#lListe', md).classList.add('hidden'); $('#lWand', md).classList.add('hidden');
    $('#mHint', md).innerHTML = `📍 gewählt: <b>${esc(p.name)}</b> – erneut klicken zum Ändern`;
    firma(L.gewerk); info();
  };
  window.addEventListener('message', onPick);
  f.onsubmit = (ev) => { ev.preventDefault(); guard(async () => {
    const fd = new FormData(f);
    if (L.mode === 'wand') { fd.append('kind', 'wall'); fd.append('key', $('#wW', md).value); fd.append('schicht', $('#wS', md).value); fd.append('position', $('#wP', md).value); fd.append('geschoss', wallGeschoss($('#wW', md).value) || ''); }
    else if (L.mode === 'gebaeude' || !(L.guid || L.pos)) {
      if (L.mode !== 'gebaeude' && !confirm('Keine Stelle im Modell gewählt. Als Mangel „Gebäude allgemein“ anlegen?')) return;
      fd.append('kind', 'building'); fd.append('key', 'gebaeude');
    } else if (L.kind === 'el') { fd.append('kind', 'el'); fd.append('key', L.guid); fd.append('element', L.guid); }
    else { fd.append('kind', 'building'); fd.append('key', 'gebaeude'); fd.set('ort_text', [L.name, fd.get('ort_text')].filter(Boolean).join(' · ')); }
    if (L.mode !== 'wand' && L.mode !== 'gebaeude') { if (L.pos) fd.append('pos', L.pos.join(',')); if (L.geschoss) fd.append('geschoss', L.geschoss); }
    const r = await api('/api/pro/maengel', { method: 'POST', body: fd });
    window.removeEventListener('message', onPick);
    toast(`Mangel ${r.nr} angelegt`); refreshPage(); mDetail(r.id);
  }); };
  info();
}

// ---------- Vorleistungen simulieren: Einstieg für spätere Rollen (Gewerke, Objektüberwachung, Bauherr, FM …)
(function () {
  const st = document.createElement('style');
  st.textContent = `
#vlbar{max-width:1320px;margin:16px auto 0;padding:0 28px}#vlbar.hidden{display:none}
.vl{display:flex;gap:14px;align-items:center;background:var(--acc-l);border:1px solid var(--acc);border-radius:8px;padding:12px 16px}
.vl.warte{background:var(--warnbg);border-color:var(--warn)}
.vl-ic{font-size:20px;color:var(--acc)}.vl.warte .vl-ic{color:var(--warn)}
.vl-t{flex:1;min-width:0;font-size:13px;line-height:1.5}.vl-t b{font-size:14px}
.vl-a{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.vl-a select{max-width:340px}
@media(max-width:900px){#vlbar{padding:0 16px}.vl{flex-direction:column;align-items:stretch}}`;
  document.head.appendChild(st);
})();
S.vlKey = '';
async function vlUpdate(force) {
  if (!S.me || !S.st) return;
  if (can('simulation')) { $('#vlbar')?.remove(); return; }
  const key = JSON.stringify([S.st.done, S.st.events, S.st.busy, S.st.mode]);
  if (!force && key === S.vlKey) return;
  if (document.activeElement && document.activeElement.id === 'vlZiel') return;
  S.vlKey = key;
  let r; try { r = await api('/api/vorleistungen'); } catch (e) { return; }
  let bar = $('#vlbar');
  if (!bar) { bar = document.createElement('div'); bar.id = 'vlbar'; $('#main').insertBefore(bar, $('#page')); }
  const emp = r.ziele.find((z) => z.key === r.empfohlen);
  const opts = r.ziele.filter((z) => z.erlaubt && !z.erreicht);
  if (r.hat_modell && emp && emp.erreicht && r.aktiv && opts.length && !r.eigenes_gewerk) {
    // Einstieg erreicht – optional weiter simulieren (z. B. Objektüberwachung: Gewerke ablaufen lassen)
    bar.className = '';
    bar.innerHTML = `<div class="vl" style="padding:8px 14px"><div class="vl-t small">✓ Einstieg erreicht (${esc(emp.label)}). Optional weitere Vorleistungen stellvertretend simulieren:</div>
      <div class="vl-a"><select id="vlZiel">${opts.map((z) => `<option value="${esc(z.key)}">${esc(z.label)}</option>`).join('')}</select>
      <button class="btn sm" id="vlGo" ${r.busy ? 'disabled' : ''}>${r.busy ? 'Simulation läuft …' : 'Simulieren'}</button></div></div>`;
  } else if (!r.hat_modell || !emp || emp.erreicht) { bar.className = 'hidden'; bar.innerHTML = ''; return; }
  else {
  const off = emp.offen.slice(0, 6).map((o) => `${esc(o.label)} <span class="mut">(${esc(o.firma)})</span>`).join(' · ') + (emp.offen.length > 6 ? ` · <span class="mut">+${emp.offen.length - 6} weitere</span>` : '');
  bar.className = '';
  bar.innerHTML = `<div class="vl ${r.aktiv ? '' : 'warte'}"><div class="vl-ic">${r.aktiv ? '▶' : '⏳'}</div>
    <div class="vl-t"><b>${r.aktiv ? 'Dein Einstieg' : 'Warte auf Vorleistungen'} als ${esc(r.rolle)}: ${esc(emp.label)}</b>
      <div>Noch offen: ${off}</div>
      <div class="small mut">${r.aktiv ? 'Die fehlenden Schritte werden stellvertretend für die zuständigen Firmen simuliert und auf den Begleitkarten als „simuliert“ gekennzeichnet. Deine eigenen Schritte führst du danach selbst aus.'
        : (r.modus === 'live' ? 'Echtbetrieb: ' : 'Die Simulation der Vorleistungen ist abgeschaltet: ') + 'die zuständigen Firmen schließen ihre Schritte selbst ab – sobald sie fertig sind, kannst du loslegen.'}</div></div>
    ${r.aktiv ? `<div class="vl-a"><select id="vlZiel" title="Bis wohin simulieren?">${opts.map((z) => `<option value="${esc(z.key)}" ${z.key === emp.key ? 'selected' : ''}>${esc(z.label)}</option>`).join('')}</select>
      <button class="btn primary" id="vlGo" ${r.busy ? 'disabled' : ''}>${r.busy ? 'Simulation läuft …' : 'Vorleistungen simulieren'}</button></div>` : ''}</div>`;
  }
  $('#vlGo', bar)?.addEventListener('click', () => guard(async () => {
    const z = $('#vlZiel', bar).value;
    await post('/api/vorleistungen/simulieren', { ziel: z });
    toast('Vorleistungen werden simuliert …'); S.vlKey = ''; poll(true);
  }));
}
setInterval(() => vlUpdate(), 2500);
setTimeout(() => vlUpdate(true), 1200);

// Einstellungen (Admin): Simulation der Vorleistungen ein-/ausschalten
if (PAGES['verwaltung/einstellungen']) {
  const orig = PAGES['verwaltung/einstellungen'].render;
  PAGES['verwaltung/einstellungen'] = { ...PAGES['verwaltung/einstellungen'], render: async (el) => {
    await orig(el);
    const r = await api('/api/vorleistungen');
    el.insertAdjacentHTML('beforeend', card('Vorleistungen simulieren (Einstieg späterer Rollen)', `<p class="small">Wer sich als späteres Gewerk, Objektüberwachung, Bauherr, Hausverwaltung oder Rückbau anmeldet, kann die fehlenden Vorleistungen bis zu seinem eigenen Einstieg stellvertretend simulieren lassen. Die Schritte laufen als „Simulation – stellvertretend für &lt;Firma&gt;“ und sind auf den Begleitkarten gekennzeichnet. Im Echtbetrieb ist die Funktion immer aus – dann zeigt die Plattform „Warte auf …“.</p>
      <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="vlOn" ${r.eingeschaltet ? 'checked' : ''}> Vorleistungen simulieren erlauben (Demo- / Lehrbetrieb)</label>`));
    $('#vlOn', el).onchange = (e) => guard(async () => { await post('/api/vorleistungen/einstellung', { an: e.target.checked }); toast('Gespeichert'); });
  } };
}

// Seite „Vorleistungen simulieren“ (Projekt → … und Objektüberwachung → …)
async function vorleistungenPage(el) {
  let r;
  try { r = await api('/api/vorleistungen'); }
  catch (e) {
    el.innerHTML = header('Projekt', 'Vorleistungen simulieren', '') + `<div class="note warn">Der Server kennt diese Funktion noch nicht (${esc(e.message)}). Wahrscheinlich läuft noch der alte Docker-Container: im Ordner <code>docker compose up -d --build v4-basis v4-pro</code> ausführen und danach Strg+F5.</div>`;
    return;
  }
  const emp = r.ziele.find((z) => z.key === r.empfohlen);
  const zust = !r.hat_modell ? '<div class="note warn">Es ist noch kein Modell geladen. Bitte zuerst als <b>admin</b> oder <b>bauleitung</b> unter Projekt → Modell / IFC das Demo-Haus erzeugen oder ein IFC hochladen.</div>'
    : !r.aktiv ? `<div class="note warn">${r.modus === 'live' ? 'Echtbetrieb' : 'In den Einstellungen abgeschaltet'} – Vorleistungen werden nicht simuliert. Die zuständigen Firmen führen ihre Schritte selbst aus.</div>` : '';
  const rows = r.ziele.map((z) => `<tr>
    <td><b>${esc(z.label)}</b>${z.key === r.empfohlen ? ' ' + pill('dein Einstieg', 'acc') : ''}
      ${z.offen.length ? `<div class="small mut">${z.offen.slice(0, 8).map((o) => `${esc(o.label)} (${esc(o.firma)})`).join(' · ')}${z.offen.length > 8 ? ` · +${z.offen.length - 8}` : ''}</div>` : ''}</td>
    <td>${z.erreicht ? pill('✓ erreicht', 'ok') : pill(`${z.offen.length} Schritt${z.offen.length === 1 ? '' : 'e'} offen`, 'warn')}</td>
    <td style="text-align:right">${z.erreicht ? '' : !z.erlaubt ? '<span class="small mut">nicht deine Rolle</span>'
      : `<button class="btn sm ${z.key === r.empfohlen ? 'primary' : ''}" data-vl="${esc(z.key)}" ${!r.aktiv || !r.hat_modell || r.busy ? 'disabled' : ''}>Bis hierhin simulieren</button>`}</td></tr>`);
  el.innerHTML = header('Projekt', 'Vorleistungen simulieren', `Angemeldet als <b>${esc(r.rolle)}</b>. Fehlende Schritte anderer Firmen werden stellvertretend simuliert (ohne Wartezeit) und auf den Begleitkarten als „simuliert – stellvertretend für …“ gekennzeichnet. Deine eigenen Schritte führst du selbst aus.`) +
    zust + (r.busy ? `<div class="note">⏳ Läuft gerade: ${esc(r.busy)}</div>` : '') +
    (emp ? `<div class="note ${emp.erreicht ? 'ok' : ''}">${emp.erreicht ? '✓ Dein Einstieg ist erreicht' : 'Dein Einstieg'}: <b>${esc(emp.label)}</b></div>` : '') +
    card('Bis wohin simulieren?', table(['Stand', 'Status', ''], rows), '', true) +
    card('Modell tauschen', `<p class="small">Unter <a href="#/projekt/modell">Projekt → Modell / IFC</a> erzeugst du das Demo-Haus neu oder lädst ein eigenes IFC hoch. ${can('modell') ? '' : 'Das dürfen nur <b>admin</b> und <b>bauleitung</b> – kurz als einer von beiden anmelden, Modell laden, dann wieder mit deiner Rolle anmelden.'}</p>`);
  $$('[data-vl]', el).forEach((b) => b.onclick = () => guard(async () => {
    await post('/api/vorleistungen/simulieren', { ziel: b.dataset.vl });
    toast('Vorleistungen werden simuliert …'); S.vlKey = ''; poll(true);
  }));
}
PAGES['projekt/vorleistungen'] = { live: true, render: vorleistungenPage };
PAGES['ou/vorleistungen'] = { live: true, render: vorleistungenPage };

// =====================================================================================================
// Terminplan & Logistik + Benachrichtigungen (Glocke oben, Hinweisleiste, Cockpit-Karte, eigene Seite)
(function () {
  const st = document.createElement('style');
  st.textContent = `
.bell{position:relative;cursor:pointer;border:0;font-size:14px;padding:3px 9px}
.bell .bdg{position:absolute;top:-6px;right:-6px;background:#E24B4A;color:#fff;border-radius:9px;font-size:10.5px;font-weight:700;min-width:17px;height:17px;line-height:17px;text-align:center;padding:0 4px}
.bell .bdg:empty{display:none}
#bellp{position:fixed;top:54px;right:14px;width:min(460px,calc(100vw - 28px));max-height:72vh;overflow:auto;background:var(--panel);color:var(--tx);border:1px solid var(--bd);border-radius:8px;box-shadow:0 18px 50px rgba(0,0,0,.28);z-index:150}
#bellp .bh{display:flex;align-items:center;gap:8px;padding:10px 14px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--panel)}
#bellp .bh b{flex:1}
#bellp .ni{padding:10px 14px;border-bottom:1px solid var(--line);font-size:12.5px}
#bellp .ni.neu{background:var(--acc-l)}#bellp .ni b{font-size:13px}
#bellp .ni pre{white-space:pre-wrap;font:inherit;margin:4px 0 2px}
#tpbar{max-width:1320px;margin:12px auto 0;padding:0 28px}#tpbar.hidden{display:none}
.tpb{display:flex;gap:12px;align-items:center;background:var(--warnbg);border:1px solid var(--warn);border-radius:8px;padding:10px 14px;font-size:13px}
.tpb .tx{flex:1;min-width:0}.tpb .tx b{display:block}.tpb .tx span{color:var(--mut);font-size:12px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.gantt{position:relative;font-size:12px}
.gantt .gr{display:grid;grid-template-columns:250px 1fr;align-items:center;min-height:26px;border-bottom:1px solid var(--line)}
.gantt .gr.grp{background:var(--hov);font-weight:600;min-height:28px}
.gantt .gl{padding:3px 10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.gantt .gt{position:relative;height:26px}
.gantt .bar{position:absolute;top:6px;height:13px;border-radius:3px;background:var(--acc);opacity:.92}
.gantt .bar.ok{background:var(--ok)}.gantt .bar.late{background:var(--bad)}.gantt .bar.run{background:var(--warn)}
.gantt .soll{position:absolute;top:20px;height:3px;border-radius:2px;background:var(--mut);opacity:.55}
.gantt .dia{position:absolute;top:6px;width:12px;height:12px;transform:translateX(-6px) rotate(45deg);background:var(--acc)}
.gantt .dia.ok{background:var(--ok)}.gantt .dia.late{background:var(--bad)}
.gantt .dia.s{background:none;border:2px solid var(--mut);opacity:.6;top:7px;width:9px;height:9px;transform:translateX(-5px) rotate(45deg)}
.gantt .now{position:absolute;top:0;bottom:0;width:2px;background:#E24B4A;z-index:2;pointer-events:none}
.gantt .days{position:relative;height:22px}.gantt .days span{position:absolute;top:4px;font-size:10.5px;color:var(--mut);transform:translateX(-50%);white-space:nowrap}
.gantt .grid{position:absolute;top:0;bottom:0;width:1px;background:var(--line)}
.gantt .gr.mine .gl{font-weight:600;color:var(--acc)}
.leg{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--mut);margin-top:8px}.leg i{display:inline-block;width:14px;height:9px;border-radius:2px;margin-right:5px;vertical-align:middle}
@media(max-width:900px){.gantt .gr{grid-template-columns:130px 1fr}#tpbar{padding:0 16px}.tpb{flex-wrap:wrap}.tpb .tx{flex:1 1 calc(100% - 44px)}.tpb .tx span{white-space:normal}}`;
  document.head.appendChild(st);
})();
const fmtT = (t) => t ? new Date(t).toLocaleString('de-DE', { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '–';
const fmtAT = (h) => (h > 0 ? '+' : h < 0 ? '−' : '±') + (Math.abs(h) / 10).toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' AT';
const ART = { fertigung: 'Fertigung', lieferung: 'Lieferung', montage: 'Montage', abnahme: 'Abnahme' };

// ---- Glocke + Hinweisleiste
S.nb = { liste: [], ungelesen: 0, lastId: 0 };
function bellInit() {
  if ($('#bell') || !$('#clock')) return;
  $('#clock').insertAdjacentHTML('beforebegin', '<button class="tchip bell" id="bell" title="Benachrichtigungen (Terminplan)">🔔<span class="bdg"></span></button>');
  $('#bell').onclick = (e) => { e.stopPropagation(); $('#bellp') ? $('#bellp').remove() : bellOpen(); };
  document.addEventListener('click', (e) => { if ($('#bellp') && !e.target.closest('#bellp')) $('#bellp').remove(); });
  const tb = document.createElement('div'); tb.id = 'tpbar'; tb.className = 'hidden'; $('#main').insertBefore(tb, $('#main').firstChild);
}
async function nbPoll() {
  if (!S.me) return;
  bellInit();
  let r; try { r = await api('/api/benachrichtigungen?limit=30'); } catch (e) { return; }
  S.nb.liste = r.liste; S.nb.ungelesen = r.ungelesen;
  $('#bell .bdg').textContent = r.ungelesen ? (r.ungelesen > 99 ? '99+' : r.ungelesen) : '';
  const neu = r.liste.filter((n) => !n.gelesen);
  const tb = $('#tpbar');
  if (!neu.length) { tb.className = 'hidden'; tb.innerHTML = ''; return; }
  const n = neu[0];
  if (tb.dataset.id === String(n.id) && tb.dataset.c === String(neu.length) && !tb.classList.contains('hidden')) return;
  tb.dataset.id = n.id; tb.dataset.c = neu.length; tb.className = '';
  tb.innerHTML = `<div class="tpb"><div style="font-size:20px">📅</div><div class="tx"><b>${esc(n.titel)}${neu.length > 1 ? ` <span style="display:inline;color:var(--mut);font-weight:400">· ${neu.length - 1} weitere neue</span>` : ''}</b><span>${esc((n.text || '').split('\n')[0])}</span></div>
    <button class="btn sm" id="tpShow">Anzeigen</button><a class="btn sm" href="#/projekt/terminplan">Terminplan</a><button class="btn sm ghost" id="tpOk" title="Als gelesen markieren">✓ Gelesen</button></div>`;
  $('#tpShow', tb).onclick = (e) => { e.stopPropagation(); bellOpen(); };
  $('#tpOk', tb).onclick = () => guard(async () => { await post('/api/benachrichtigungen/gelesen', { alle: true }); nbPoll(); });
}
function bellOpen() {
  $('#bellp')?.remove();
  const p = document.createElement('div'); p.id = 'bellp';
  p.innerHTML = `<div class="bh"><b>Benachrichtigungen</b><button class="btn sm" id="nbAll">Alle gelesen</button><a class="btn sm" href="#/projekt/terminplan">Terminplan</a></div>` +
    (S.nb.liste.length ? S.nb.liste.map((n) => `<div class="ni ${n.gelesen ? '' : 'neu'}"><b>${esc(n.titel)}</b><pre>${esc(n.text || '')}</pre>
      <div class="small mut">${esc(fmtT(n.t))} (Simulationszeit) · ${esc(n.typ === 'uebersicht' ? 'an Objektüberwachung/GU' : 'an ' + (n.org || ''))} · ✉ ${esc(n.mail || '')}</div></div>`).join('')
      : '<div class="ni mut">Noch keine Benachrichtigungen.</div>');
  document.body.appendChild(p);
  p.addEventListener('click', (e) => e.stopPropagation());
  $('#nbAll', p).onclick = () => guard(async () => { await post('/api/benachrichtigungen/gelesen', { alle: true }); await nbPoll(); bellOpen(); });
  $$('a', p).forEach((a) => a.addEventListener('click', () => p.remove()));
}
setInterval(nbPoll, 4000); setTimeout(nbPoll, 900);

// ---- Gantt
function gantt(rows, jetzt) {
  const ts = rows.flatMap((r) => [r.soll?.a, r.soll?.b, r.prog.a, r.prog.b]).filter(Boolean).map((t) => +new Date(t));
  if (jetzt) ts.push(+new Date(jetzt));
  const d0 = new Date(Math.min(...ts)); d0.setHours(0, 0, 0, 0);
  const d1 = new Date(Math.max(...ts)); d1.setHours(24, 0, 0, 0);
  const T0 = +d0, span = +d1 - T0;
  const x = (t) => ((+new Date(t) - T0) / span * 100).toFixed(3) + '%';
  const days = []; const nd = Math.round(span / 864e5); const step = nd > 28 ? 3 : nd > 14 ? 2 : 1;
  for (let i = 0; i < nd; i += 1) { const d = new Date(T0 + i * 864e5); days.push({ d, l: i % step === 0, we: d.getDay() === 0 || d.getDay() === 6 }); }
  const grid = days.map((d) => `<div class="grid" style="left:${x(d.d)};${d.we ? 'background:var(--hov);width:' + (100 / nd).toFixed(3) + '%' : ''}"></div>`).join('');
  const now = jetzt ? `<div class="now" style="left:${x(jetzt)}"></div>` : '';
  let html = `<div class="gantt"><div class="gr" style="border:0"><div></div><div class="days">${jetzt ? `<div class="now" style="left:${x(jetzt)};top:16px"></div>` : ''}${days.filter((d) => d.l).map((d) => `<span style="left:calc(${x(d.d)} + ${(50 / nd).toFixed(3)}%)">${d.d.toLocaleDateString('de-DE', { weekday: 'short', day: '2-digit', month: '2-digit' })}</span>`).join('')}</div></div>`;
  let g = null;
  rows.forEach((r) => {
    if (r.gewerk_name !== g) { g = r.gewerk_name; html += `<div class="gr grp"><div class="gl">${esc(r.ico || '')} ${esc(g)}</div><div class="gt">${grid}${now}</div></div>`; }
    const cls = r.status === 'erledigt' ? 'ok' : r.verzug_h >= 3 ? 'late' : r.status === 'läuft' ? 'run' : '';
    const tip = `${r.name} · ${r.firma}\nSoll: ${fmtT(r.soll?.a)} – ${fmtT(r.soll?.b)}\n${r.status === 'erledigt' ? 'Ist' : 'Prognose'}: ${fmtT(r.prog.a)} – ${fmtT(r.prog.b)}\nAbweichung: ${fmtAT(r.verzug_h)}`;
    const bar = r.art === 'lieferung'
      ? (r.soll?.a ? `<div class="dia s" style="left:${x(r.soll.a)}"></div>` : '') + `<div class="dia ${cls}" style="left:${x(r.prog.a)}" title="${esc(tip)}"></div>`
      : (r.soll?.a ? `<div class="soll" style="left:${x(r.soll.a)};width:calc(${x(r.soll.b)} - ${x(r.soll.a)})"></div>` : '') +
        `<div class="bar ${cls}" style="left:${x(r.prog.a)};width:max(4px, calc(${x(r.prog.b)} - ${x(r.prog.a)}))" title="${esc(tip)}"></div>`;
    html += `<div class="gr ${r.meins ? 'mine' : ''}" data-tp="${esc(r.key)}"><div class="gl" title="${esc(r.name + ' · ' + r.firma)}">${esc(ART[r.art])} <span class="small mut">· ${esc(r.firma)}</span></div><div class="gt">${grid}${bar}${now}</div></div>`;
  });
  return html + `</div><div class="leg"><span><i style="background:var(--acc)"></i>geplant (Prognose)</span><span><i style="background:var(--warn)"></i>läuft</span><span><i style="background:var(--ok)"></i>erledigt (Ist)</span><span><i style="background:var(--bad)"></i>verspätet ≥ 3 h</span><span><i style="background:var(--mut);height:3px"></i>Soll</span><span>◆ Liefertermin (spätestens)</span><span><i style="background:#E24B4A;width:2px"></i>jetzt</span></div>`;
}

S.tpMine = null;
PAGES['projekt/terminplan'] = { live: true, render: async (el) => {
  const r = await api('/api/terminplan');
  if (!r.hat_modell) { el.innerHTML = header('Projekt', 'Terminplan & Logistik', '') + empty('Noch kein Modell geladen.', ''); return; }
  if (S.tpMine === null) S.tpMine = !r.alles;
  const rows = r.vorgaenge.filter((v) => !S.tpMine || v.meins || v.art === 'abnahme');
  const late = r.vorgaenge.filter((v) => v.status !== 'erledigt' && v.verzug_h >= 3).length;
  const naechst = r.vorgaenge.filter((v) => v.status !== 'erledigt' && v.art === 'lieferung').sort((a, b) => a.prog.a.localeCompare(b.prog.a))[0];
  el.innerHTML = header('Projekt', 'Terminplan & Logistik', `Wann was im Werk gefertigt, auf die Baustelle geliefert und von welchem Gewerk montiert werden muss. Die Prognose rechnet sich nach jedem Schritt, jeder Ist-Meldung aus den Begleitkarten und jeder gemeldeten Verzögerung automatisch neu – jede betroffene Firma bekommt eine Benachrichtigung (🔔 oben) und eine E-Mail mit <b>ihren</b> geänderten Terminen. Arbeitszeit ${esc(r.arbeitszeit)}.`,
    `<button class="btn primary" id="tpSt">⚠ Verzögerung melden</button>${r.darf_festschreiben ? '<button class="btn" id="tpFest" title="Aktuelle Prognose als neuen Soll-Plan übernehmen">Soll neu festschreiben</button>' : ''}`) +
    `<div class="kpis">${kpi('Abnahme (Soll)', esc(fmtT(r.ende_soll)))}${kpi('Abnahme (Prognose)', esc(fmtT(r.ende_prog)), fmtAT(r.verzug_h), r.verzug_h >= 3 ? 'bad' : 'ok')}${kpi('Verspätete Vorgänge', fmt(late), 'offen, ≥ 3 h hinter Soll', late ? 'bad' : 'ok')}${kpi('Nächste Lieferung', naechst ? esc(fmtT(naechst.prog.a)) : '–', naechst ? esc(naechst.gewerk_name + ' · ' + naechst.firma) : '')}</div>` +
    card('Bauablauf (Gantt)', `<div class="filt" style="margin:0 0 10px"><label style="flex-direction:row;align-items:center;gap:6px"><input type="checkbox" id="tpMine" ${S.tpMine ? 'checked' : ''}> nur meine Termine (${esc(r.org || '')})</label></div>${rows.length ? gantt(rows, r.jetzt) : empty('Keine Termine für deine Firma.', '')}`) +
    card('Termine im Detail', table(['Gewerk', 'Vorgang', 'Verantwortlich', 'Soll', 'Prognose / Ist', 'Abweichung', 'Status', ''], rows.map((v) => `<tr class="${v.meins ? 'mine' : ''}">
      <td>${esc(v.ico || '')} ${esc(v.gewerk_name)}</td><td><b>${esc(ART[v.art])}</b>${v.stoerungen.length ? `<div class="small" style="color:var(--warn)">⚠ ${v.stoerungen.map((s) => `${fmtAT(s.tage * 10)} ${esc(s.grund)} (${esc(s.von)})`).map((x) => x).join('; ')}</div>` : ''}</td>
      <td class="small">${esc(v.firma)}</td>
      <td class="small">${esc(fmtT(v.soll?.a))}${v.art !== 'lieferung' ? '<br>– ' + esc(fmtT(v.soll?.b)) : ''}</td>
      <td class="small"><b>${esc(fmtT(v.prog.a))}</b>${v.art !== 'lieferung' ? '<br>– ' + esc(fmtT(v.prog.b)) : ''}</td>
      <td class="num" style="${v.verzug_h >= 3 ? 'color:var(--bad);font-weight:600' : v.verzug_h <= -3 ? 'color:var(--ok)' : ''}">${fmtAT(v.verzug_h)}</td>
      <td>${pill(v.status + (v.fortschritt != null && v.status === 'läuft' ? ' ' + Math.round(v.fortschritt * 100) + ' %' : ''), v.status === 'erledigt' ? 'ok' : v.status === 'läuft' ? 'warn' : '')}</td>
      <td>${v.darf_melden ? `<button class="btn sm" data-st="${esc(v.key)}">Verzögerung</button>` : ''}</td></tr>`)), '', true);
  $('#tpMine', el).onchange = (e) => { S.tpMine = e.target.checked; route(); };
  $('#tpSt', el).onclick = () => tpStoerung(r);
  $$('[data-st]', el).forEach((b) => b.onclick = () => tpStoerung(r, b.dataset.st));
  $('#tpFest', el)?.addEventListener('click', () => guard(async () => { if (!confirm('Aktuelle Prognose als neuen Soll-Terminplan festschreiben?')) return; await post('/api/terminplan/festschreiben', {}); toast('Soll-Terminplan festgeschrieben'); route(); }));
} };

function tpStoerung(r, key) {
  const opts = r.vorgaenge.filter((v) => v.darf_melden);
  if (!opts.length) return toast('Du kannst für keinen offenen Vorgang eine Verzögerung melden.', true);
  const m = modal('Verzögerung / Terminänderung melden', `<form id="tpF" class="fgrid">
    <label class="full">Vorgang<select name="vorgang">${opts.map((v) => `<option value="${esc(v.key)}" ${v.key === key ? 'selected' : ''}>${esc(v.gewerk_name)} · ${esc(ART[v.art])} (${esc(v.firma)}) – Prognose ${esc(fmtT(v.art === 'lieferung' ? v.prog.a : v.prog.b))}</option>`).join('')}</select></label>
    <label>Verschiebung in Arbeitstagen<input name="tage" type="number" step="0.5" value="1" required><span class="small">negativ = früher fertig</span></label>
    <label>Grund<input name="grund" placeholder="z. B. Anlage defekt, Lieferengpass Glas, Starkregen" required></label>
    <div class="full note">Der Terminplan wird sofort neu gerechnet. Alle Firmen, deren Termine sich dadurch verschieben (auch nachfolgende Gewerke und Lieferungen), werden benachrichtigt – jede mit ihren eigenen Terminen.</div>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button type="button" class="btn" data-x>Abbrechen</button><button class="btn primary">Melden & Plan aktualisieren</button></div></form>`, { sticky: true });
  $('#tpF', m).onsubmit = (e) => { e.preventDefault(); guard(async () => {
    const f = e.target; const res = await post('/api/terminplan/stoerung', { vorgang: f.vorgang.value, tage: f.tage.value, grund: f.grund.value });
    closeModal(); toast(res.aenderungen ? `Terminplan aktualisiert – ${res.aenderungen} Termine verschoben, Betroffene benachrichtigt` : 'Gemeldet – keine Terminverschiebung ≥ 3 h'); route(); nbPoll();
  }); };
}

// ---- „Deine nächsten Termine“ ganz oben im Cockpit und in „Meine Aufgaben“
async function meineTermineCard() {
  let r; try { r = await api('/api/terminplan'); } catch (e) { return ''; }
  if (!r.hat_modell) return '';
  const mine = r.vorgaenge.filter((v) => v.status !== 'erledigt' && (r.alles || v.meins)).sort((a, b) => a.prog.a.localeCompare(b.prog.a)).slice(0, 5);
  const ab = r.vorgaenge[r.vorgaenge.length - 1];
  return card(`📅 ${r.alles ? 'Nächste Termine auf der Baustelle' : 'Deine nächsten Termine'}`, mine.length ? table(['Wann', 'Was', 'Wer', 'Abweichung'], mine.map((v) => `<tr class="click" data-href="#/projekt/terminplan">
      <td><b>${esc(fmtT(v.prog.a))}</b>${v.art !== 'lieferung' ? `<div class="small mut">bis ${esc(fmtT(v.prog.b))}</div>` : '<div class="small mut">Liefertermin (spätestens)</div>'}</td>
      <td>${esc(v.ico || '')} ${esc(v.gewerk_name)} · ${esc(ART[v.art])}</td><td class="small">${esc(v.firma)}</td>
      <td class="num" style="${v.verzug_h >= 3 ? 'color:var(--bad);font-weight:600' : ''}">${fmtAT(v.verzug_h)}</td></tr>`)) : '<div class="empty">Keine offenen Termine für deine Firma.</div>',
    `<span class="small mut" style="margin-right:8px">Abnahme: ${esc(fmtT(ab.prog.b))} (${fmtAT(ab.verzug_h)})</span><a class="btn sm" href="#/projekt/terminplan">Ganzer Terminplan</a>`, true);
}
['cockpit/uebersicht', 'cockpit/aufgaben'].forEach((k) => {
  const P0 = PAGES[k]; if (!P0) return;
  PAGES[k] = { ...P0, render: async (el) => {
    const [c] = await Promise.all([meineTermineCard(), P0.render(el)]);
    if (c) { const hd = $('.pghd', el); (hd || el.firstChild)?.insertAdjacentHTML(hd ? 'afterend' : 'beforebegin', `<div id="tpcard">${c}</div>`); }
    $$('#tpcard tr[data-href]', el).forEach((t) => t.onclick = () => { location.hash = t.dataset.href; });
  } };
});

// ---------- Terminplan bearbeiten: automatisch erzeugen, selbst anpassen, Excel/CSV/MS-Project hochladen, Versionen
(function () {
  const st = document.createElement('style');
  st.textContent = `
.tpe td{padding-top:4px;padding-bottom:4px;vertical-align:middle}
.tpe input[type=datetime-local]{width:178px;padding:4px 6px;font-size:12.5px}.tpe input[type=number]{width:70px;padding:4px 6px;font-size:12.5px}
.tpe tr.chg td{background:var(--warnbg)}.tpe tr.auto td{background:var(--acc-l)}
.tpe tr.grp td{background:var(--hov);font-weight:600}
.tbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.tbar .sep{width:1px;height:24px;background:var(--line);margin:0 4px}
.rep{font-size:12.5px}.rep ul{margin:4px 0 0;padding-left:18px}`;
  document.head.appendChild(st);
})();
// Arbeitszeit wie im Server: Mo–Fr 07–17 Uhr
const W0 = 7, W1 = 17;
const pd = (s) => new Date(s);
const fmtL = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}T${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
function snapW(d) {
  d = new Date(d);
  for (;;) {
    const wd = d.getDay();
    if (wd === 0 || wd === 6) { d.setDate(d.getDate() + (wd === 6 ? 2 : 1)); d.setHours(W0, 0, 0, 0); }
    else if (d.getHours() < W0) d.setHours(W0, 0, 0, 0);
    else if (d.getHours() >= W1) { d.setDate(d.getDate() + 1); d.setHours(W0, 0, 0, 0); }
    else return d;
  }
}
function addW(d, h) {
  d = snapW(d); let rest = h;
  while (rest > 1e-6) {
    const e = new Date(d); e.setHours(W1, 0, 0, 0);
    const frei = (e - d) / 36e5;
    if (rest <= frei) return new Date(+d + rest * 36e5);
    rest -= frei; d = snapW(e);
  }
  return d;
}
function diffW(a, b) {
  a = new Date(a); b = new Date(b); if (+b <= +a) return 0;
  let h = 0, t = snapW(a);
  while (t < b) { const e = new Date(t); e.setHours(W1, 0, 0, 0); if (b <= e) { h += (b - t) / 36e5; break; } h += (e - t) / 36e5; t = snapW(e); }
  return h;
}

S.tpe = null;
async function tpeLaden(force) {
  const r = await api('/api/terminplan/soll');
  if (!r.hat_modell) return r;
  S.tpeInfo = r;
  if (force || !S.tpe) {
    const saved = Object.fromEntries(r.vorgaenge.map((v) => [v.key, { a: v.a, b: v.b }]));
    S.tpe = { saved, entwurf: JSON.parse(JSON.stringify(saved)), quelle: 'manuell angepasst', dirty: false, mark: new Set(), report: '' };
  }
  return r;
}
function tpeSet(entwurf, quelle, mark, report) {
  S.tpe.entwurf = Object.fromEntries(Object.entries(entwurf).map(([k, v]) => [k, { a: v.a, b: v.b }]));
  S.tpe.quelle = quelle; S.tpe.dirty = true; S.tpe.mark = new Set(mark || []); if (report !== undefined) S.tpe.report = report;
  route();
}

PAGES['projekt/terminplan-bearbeiten'] = { render: async (el) => {
  const r = await tpeLaden(false);
  if (!r.hat_modell) { el.innerHTML = header('Projekt', 'Terminplan bearbeiten', '') + empty('Noch kein Modell geladen.', ''); return; }
  const E = S.tpe, m = r.meta || {};
  const struk = r.vorgaenge;
  const chg = (k) => E.entwurf[k] && E.saved[k] && (E.entwurf[k].a !== E.saved[k].a || E.entwurf[k].b !== E.saved[k].b);
  const nChg = struk.filter((v) => chg(v.key)).length;
  let g = null;
  const rows = struk.map((v) => {
    const e = E.entwurf[v.key] || {}; let out = '';
    if (v.gewerk_name !== g) { g = v.gewerk_name; out += `<tr class="grp"><td colspan="6">${esc(v.ico || '')} ${esc(g)}${v.vor.length ? ` <span class="small mut" style="font-weight:400">· Montage nach: ${v.vor.map(esc).join(', ')}</span>` : ''}</td></tr>`; }
    const dur = e.a && e.b ? (diffW(e.a, e.b) / 10) : 0;
    const lief = v.art === 'lieferung';
    return out + `<tr data-k="${esc(v.key)}" class="${E.mark.has(v.key) ? 'auto' : chg(v.key) ? 'chg' : ''}">
      <td><b>${esc(ART[v.art])}</b>${lief ? '<div class="small mut">spätester Liefertermin</div>' : ''}</td><td class="small">${esc(v.firma)}</td>
      <td><input type="datetime-local" data-f="a" value="${esc((e.a || '').slice(0, 16))}" ${r.darf_bearbeiten ? '' : 'disabled'}></td>
      <td>${lief ? '<span class="mut small">–</span>' : `<input type="datetime-local" data-f="b" value="${esc((e.b || '').slice(0, 16))}" ${r.darf_bearbeiten ? '' : 'disabled'}>`}</td>
      <td>${lief ? '' : `<input type="number" step="0.5" min="0.1" data-f="d" value="${Math.round(dur * 100) / 100}" ${r.darf_bearbeiten ? '' : 'disabled'}>`}</td>
      <td class="small mut">${chg(v.key) && E.saved[v.key] ? `bisher ${esc(fmtT(E.saved[v.key].a))}` : ''}</td></tr>`;
  });
  el.innerHTML = header('Projekt', 'Terminplan bearbeiten', `Soll-Terminplan automatisch erzeugen, selbst anpassen oder als Excel/CSV/MS-Project-Datei hochladen. Erst mit <b>„Speichern & veröffentlichen“</b> wird er gültig – dann bekommt jede betroffene Firma ihre geänderten Termine (🔔 + E-Mail). Gespeichert: <b>Version ${esc(m.version || 1)}</b> · ${esc(m.quelle || '')} · ${esc(m.von || '')}.`,
    `<a class="btn" href="#/projekt/terminplan">← Zum Terminplan</a>`) +
    (r.darf_bearbeiten ? '' : '<div class="note warn">Nur Bauleitung/GU, Objektüberwachung oder Admin können den Soll-Terminplan ändern – du siehst ihn hier schreibgeschützt.</div>') +
    card('Werkzeuge', `<div class="tbar">
      <button class="btn" id="eAuto" ${r.darf_bearbeiten ? '' : 'disabled'}>⚙ Automatisch erzeugen …</button>
      <span class="sep"></span>
      <a class="btn" href="/api/terminplan/export.xlsx">⬇ Excel-Vorlage</a><a class="btn" href="/api/terminplan/export.csv">⬇ CSV</a>
      <label class="btn" style="cursor:pointer;${r.darf_bearbeiten ? '' : 'opacity:.5;pointer-events:none'}">⬆ Plan hochladen<input type="file" id="eUp" accept=".xlsx,.xlsm,.csv,.txt,.xml" hidden></label>
      <span class="sep"></span>
      <button class="btn" id="eCalc" ${r.darf_bearbeiten ? '' : 'disabled'} title="Lieferung nach Fertigung + Transport, Montage nach Lieferung und Vorgänger-Gewerken – Nachfolger werden verschoben">↻ Abhängigkeiten prüfen</button>
      <button class="btn" id="eReset" ${E.dirty ? '' : 'disabled'}>Verwerfen</button>
      <button class="btn primary" id="eSave" ${r.darf_bearbeiten && E.dirty ? '' : 'disabled'}>💾 Speichern & veröffentlichen</button></div>
      <div class="small mut" style="margin-top:8px">${E.dirty ? `<b style="color:var(--warn)">Entwurf – nicht gespeichert</b> · Quelle: ${esc(E.quelle)} · ${nChg} Vorgang/Vorgänge geändert` : 'Keine ungespeicherten Änderungen.'}
        · Upload-Formate: Excel/CSV mit Spalten „Soll-Start“, „Soll-Ende“ und „Schlüssel“ (oder Gewerk + Vorgang) – am einfachsten die Excel-Vorlage herunterladen, ändern, hochladen. MS Project: XML-Export (Vorgangsnamen mit Gewerk + Fertigung/Lieferung/Montage).</div>
      ${E.report ? `<div class="note rep" style="margin-top:10px">${E.report}</div>` : ''}`) +
    card('Vorschau (grau = gespeicherter Plan, farbig = Entwurf)', `<div id="ePrev"></div>`) +
    card('Termine', `<table class="t tpe"><thead><tr><th>Vorgang</th><th>Verantwortlich</th><th>Start</th><th>Ende</th><th>Dauer (AT)</th><th></th></tr></thead><tbody>${rows.join('')}</tbody></table>`, '', true) +
    card('Versionen', table(['Version', 'Quelle', 'Von', 'Gespeichert', ''], (r.versionen || []).map((x) => `<tr><td><b>${esc(x.version)}</b></td><td>${esc(x.quelle)}</td><td class="small">${esc(x.von)}</td><td class="small">${esc(dt(x.t))}</td>
      <td style="text-align:right">${r.darf_bearbeiten ? `<button class="btn sm" data-ver="${x.version}">In Entwurf laden</button>` : ''}</td></tr>`)), '', true);
  const prev = () => {
    const rowsG = struk.filter((v) => E.entwurf[v.key]?.a).map((v) => ({ ...v, meins: false, status: 'geplant', soll: E.saved[v.key] || {},
      prog: { a: E.entwurf[v.key].a, b: E.entwurf[v.key].b || E.entwurf[v.key].a },
      verzug_h: E.saved[v.key] ? (diffW(E.saved[v.key].b, E.entwurf[v.key].b || E.entwurf[v.key].a) - diffW(E.entwurf[v.key].b || E.entwurf[v.key].a, E.saved[v.key].b)) : 0 }));
    $('#ePrev', el).innerHTML = gantt(rowsG, r.jetzt);
  };
  prev();
  const mark = (tr) => { tr.className = 'chg'; E.dirty = true; $('#eSave', el).disabled = !r.darf_bearbeiten; $('#eReset', el).disabled = false; prev(); };
  $$('tr[data-k]', el).forEach((tr) => {
    const k = tr.dataset.k, e = E.entwurf[k] || (E.entwurf[k] = {});
    const ia = $('[data-f=a]', tr), ib = $('[data-f=b]', tr), id = $('[data-f=d]', tr);
    ia.onchange = () => { if (!ia.value) return; const d = e.a && e.b ? diffW(e.a, e.b) : 10; e.a = fmtL(snapW(pd(ia.value))); ia.value = e.a;
      if (ib) { e.b = fmtL(addW(pd(e.a), d)); ib.value = e.b; } else e.b = e.a; mark(tr); };
    if (ib) ib.onchange = () => { if (!ib.value) return; e.b = ib.value; if (pd(e.b) < pd(e.a)) { e.b = e.a; ib.value = e.b; toast('Ende vor Start – auf Start gesetzt', true); }
      id.value = Math.round(diffW(e.a, e.b) / 10 * 100) / 100; mark(tr); };
    if (id) id.onchange = () => { const d = Math.max(0.1, +id.value || 0.1); e.b = fmtL(addW(pd(e.a), d * 10)); ib.value = e.b; mark(tr); };
  });
  $('#eReset', el).onclick = () => { S.tpe = null; route(); };
  $('#eCalc', el).onclick = () => guard(async () => {
    const x = await post('/api/terminplan/durchrechnen', { entwurf: E.entwurf });
    tpeSet(x.entwurf, E.quelle, x.geaendert, x.geaendert.length ? `↻ Abhängigkeiten geprüft: <b>${x.geaendert.length}</b> Termin(e) verschoben (blau markiert) – Dauern bleiben erhalten.` : '✓ Abhängigkeiten geprüft – alles passt, nichts verschoben.');
  });
  $('#eSave', el).onclick = () => guard(async () => {
    if (!confirm(`Terminplan als neue Version speichern und veröffentlichen?\nAbhängigkeiten werden dabei geprüft; alle Firmen mit geänderten Terminen werden benachrichtigt.`)) return;
    const x = await post('/api/terminplan/speichern', { entwurf: E.entwurf, quelle: E.quelle });
    S.tpe = null; toast(`Version ${x.version} veröffentlicht – ${x.geaendert} Termine geändert, Firmen benachrichtigt`); nbPoll(); location.hash = '#/projekt/terminplan';
  });
  $('#eUp', el).onchange = (ev) => guard(async () => {
    const f = ev.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    const x = await api('/api/terminplan/upload', { method: 'POST', body: fd });
    const rep = `<b>⬆ ${esc(x.datei)}</b> (${esc(x.format)}) eingelesen: <b>${x.zugeordnet.length}</b> Zeilen zugeordnet` +
      (x.nicht_zugeordnet.length ? `, <b style="color:var(--bad)">${x.nicht_zugeordnet.length} nicht zugeordnet</b><ul>${x.nicht_zugeordnet.slice(0, 12).map((n) => `<li>Zeile ${n.zeile}: „${esc(n.text)}“ – ${esc(n.grund)}</li>`).join('')}</ul>` : '.') +
      (x.aus_aktuellem_plan.length ? `<div class="small mut" style="margin-top:4px">Nicht in der Datei, aus dem aktuellen Plan übernommen: ${x.aus_aktuellem_plan.map(esc).join(', ')}</div>` : '') +
      '<div class="small" style="margin-top:4px">Bitte prüfen, ggf. „Abhängigkeiten prüfen“ und dann speichern.</div>';
    tpeSet(x.entwurf, `Upload ${x.datei}`, x.zugeordnet.map((z) => z.key), rep);
  });
  $$('[data-ver]', el).forEach((b) => b.onclick = () => guard(async () => {
    const x = await api('/api/terminplan/version/' + b.dataset.ver);
    tpeSet(x.entwurf, `Version ${x.meta.version} wiederhergestellt`, [], `Version ${x.meta.version} (${esc(x.meta.quelle)}) in den Entwurf geladen.`);
  }));
  $('#eAuto', el).onclick = () => {
    const p = r.param;
    const md = modal('Terminplan automatisch erzeugen', `<form id="aF" class="fgrid">
      <label>Baubeginn<input type="datetime-local" name="baubeginn" value="${esc(p.baubeginn.slice(0, 16))}"></label>
      <label>Transport Werk → Baustelle (Stunden)<input type="number" step="0.5" min="0" name="transport_h" value="${p.transport_h}"></label>
      <div class="full"><table class="t"><thead><tr><th>Gewerk</th><th>Fertigung (AT)</th><th>Montage (AT)</th></tr></thead><tbody>
        ${r.gewerke.map((G) => `<tr><td>${esc(G.kurz)}</td><td><input type="number" step="0.5" min="0.1" data-g="${G.key}" data-i="0" value="${(p.dauer[G.key] || [1, 1])[0]}" style="width:80px"></td><td><input type="number" step="0.5" min="0.1" data-g="${G.key}" data-i="1" value="${(p.dauer[G.key] || [1, 1])[1]}" style="width:80px"></td></tr>`).join('')}
      </tbody></table></div>
      <div class="full note">Erzeugt einen Rahmenterminplan in Bauablauf-Reihenfolge: Ziegel ab Baubeginn, Bodenplatte direkt vor dem Mauerwerk, danach die Gewerke; Fertigung jeweils just in time vor der Lieferung. Das Ergebnis landet als <b>Entwurf</b> im Editor – du kannst es danach frei anpassen.</div>
      <div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button type="button" class="btn" data-x>Abbrechen</button><button class="btn primary">Entwurf erzeugen</button></div></form>`, { sticky: true });
    $('#aF', md).onsubmit = (ev) => { ev.preventDefault(); guard(async () => {
      const dauer = {}; $$('[data-g]', md).forEach((i) => { (dauer[i.dataset.g] = dauer[i.dataset.g] || [0, 0])[+i.dataset.i] = +i.value; });
      const x = await post('/api/terminplan/erzeugen', { baubeginn: ev.target.baubeginn.value, transport_h: +ev.target.transport_h.value, dauer });
      closeModal(); tpeSet(x.entwurf, 'automatisch erzeugt (eigene Parameter)', [], '⚙ Automatischer Entwurf erzeugt – jetzt anpassen und speichern.');
    }); };
  };
} };
// Button auf der Terminplan-Seite
{
  const P0 = PAGES['projekt/terminplan'];
  PAGES['projekt/terminplan'] = { ...P0, render: async (el) => {
    await P0.render(el);
    const acts = $('.pghd .acts', el);
    if (acts) acts.insertAdjacentHTML('afterbegin', '<a class="btn" href="#/projekt/terminplan-bearbeiten">✎ Bearbeiten / Hochladen</a>');
  } };
}

// ---------- Projekt-Startseite (statt Dropdown): oben das Wichtigste, darunter alle Unterseiten als Kacheln
(function () {
  const st = document.createElement('style');
  st.textContent = `
.pgrid{display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);gap:16px;align-items:start}
.pgroup{margin:22px 0 8px;font-size:11.5px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--mut)}
.tiles.sm{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
.tiles.sm .tile{padding:12px 14px;display:flex;flex-direction:row;align-items:flex-start;gap:12px;min-width:0;overflow:hidden}
.tiles.sm .tile .ti{flex:0 0 32px;width:32px;height:32px;font-size:15px}
.tiles.sm .tile .tx{display:flex;flex-direction:column;gap:3px;min-width:0;flex:1}
.tiles.sm .tile .tx b{display:block;font-size:13.5px}
.tiles.sm .tile .tx span{display:block;font-size:12px;flex:none;white-space:normal;overflow-wrap:anywhere;color:var(--mut)}
.nb-mini{list-style:none;margin:0;padding:0}.nb-mini li{padding:8px 0;border-bottom:1px solid var(--line);font-size:12.5px}.nb-mini li:last-child{border:0}
.nb-mini li.neu b::before{content:'● ';color:#E24B4A}
.subnav.chips{border:0;gap:6px;margin:0 0 18px;flex-wrap:wrap}
.subnav.chips a{border:1px solid var(--bd);border-radius:16px;padding:4px 12px;margin:0;font-size:12.5px;background:var(--panel)}
.subnav.chips a.on{background:var(--acc);border-color:var(--acc);color:#fff;font-weight:600}
.subnav.chips a.home{border-style:dashed;color:var(--acc)}
.subnav{flex-wrap:wrap;overflow:visible}
@media(max-width:1000px){.pgrid{grid-template-columns:1fr}}`;
  document.head.appendChild(st);
})();
async function projektStart(el, s) {
  const st = S.st || {}; const e = st.elements || {};
  const tot = Object.values(e).reduce((a, b) => a + b, 0), verbaut = VERBAUT.reduce((a, k) => a + (e[k] || 0), 0);
  const steps = [['fertigung', 'Fertigung', 'produktion'], ['lieferung', 'Lieferung', 'anlieferung'], ['logistik', 'Logistik', 'logistik'],
    ['bau', 'Bau', 'bau'], ['abnahme', 'Abnahme', 'abnahme'], ['betrieb', 'Betrieb', 'betrieb'], ['rueckbau', 'Rückbau', 'rueckbau']];
  const nxt = steps.find((x) => !done(x[2]));
  const ohne = noModel();
  const [tp, tasks0, termine, nbr] = await Promise.all([
    ohne ? null : api('/api/terminplan').catch(() => null),
    api('/api/tasks').catch(() => []),
    ohne ? '' : meineTermineCard(),
    api('/api/benachrichtigungen?limit=5').catch(() => null)]);
  const tasks = tasks0.filter((t) => !/^Keine offenen/i.test(t.title || ''));
  if (nbr) { S.nb.liste = S.nb.liste?.length ? S.nb.liste : nbr.liste; S.nb.ungelesen = nbr.ungelesen; }
  const ab = tp?.vorgaenge?.length ? tp.vorgaenge[tp.vorgaenge.length - 1] : null;
  const nb = nbr?.liste || S.nb?.liste || [];
  const modell = ohne ? 'Noch kein Modell geladen' : `${st.model.source === 'demo' ? 'Demo-Haus' : st.model.source} · ${fmt(st.model.elements)} Bauteile · ${st.model.walls} Wände · ${st.model.storeys} Geschoss(e)`;
  const acts = resetAllBtn() + (ohne || done('abnahme') ? '' : actBtn('auto', '▶ Automatik bis Abnahme', 'simulation', 'primary'));
  const groups = [];
  s.items.filter((it) => !it.hidden).forEach((it) => { const g = it.g || 'Weitere'; let x = groups.find((y) => y.g === g); if (!x) groups.push(x = { g, items: [] }); x.items.push(it); });
  el.innerHTML = header('Projekt', 'Projekt', esc(modell), acts) +
    (ohne ? noModelCard() : `<div class="kpis">
      ${kpi('Baufortschritt', tot ? Math.round(100 * verbaut / tot) + ' %' : '–', `${fmt(verbaut)} von ${fmt(tot)} Bauteilen verlegt`, 'acc')}
      ${kpi('Als Nächstes', nxt ? `<a href="#/${nxt[0]}" style="color:inherit">${nxt[1]}</a>` : '✓ fertig', nxt ? `Schritt ${steps.indexOf(nxt) + 1} von 7` : 'alle Schritte erledigt')}
      ${ab ? kpi('Abnahme (Prognose)', esc(fmtT(ab.prog.b)), `${fmtAT(ab.verzug_h)} gegenüber Soll`, ab.verzug_h >= 3 ? 'bad' : 'ok') : ''}
      ${kpi('Neue Nachrichten', fmt(S.nb?.ungelesen || 0), 'Terminänderungen & Hinweise', S.nb?.ungelesen ? 'bad' : '')}
      ${kpi('Offene Aufgaben', fmt(tasks.length), 'für deine Rolle')}</div>`) +
    `<div class="pgrid"><div>${termine || ''}</div><div>
      ${card('☑ Meine Aufgaben', tasks.length ? `<ul class="nb-mini">${tasks.slice(0, 5).map((t) => `<li class="${t.open ? 'click' : ''}" ${t.open ? `data-open="${esc(t.open.kind + ':' + t.open.key)}" style="cursor:pointer"` : ''}><b>${esc(t.title)}</b><div class="mut">${esc(t.sub || '')}</div></li>`).join('')}</ul>` : '<div class="mut small">Keine offenen Aufgaben.</div>',
        '<a class="btn sm" href="#/cockpit/aufgaben">Alle</a>')}
      ${card('🔔 Neueste Nachrichten', nb.length ? `<ul class="nb-mini">${nb.slice(0, 3).map((n) => `<li class="${n.gelesen ? '' : 'neu'}"><b>${esc(n.titel)}</b><div class="mut">${esc((n.text || '').split('\n')[0])}</div></li>`).join('')}</ul>` : '<div class="mut small">Keine Nachrichten.</div>',
        '<button class="btn sm" id="pNb">Alle</button>')}</div></div>` +
    groups.map((x) => `<div class="pgroup">${esc(x.g)}</div><div class="tiles sm">${x.items.map((it) => `<a class="tile" href="#/${it.p}"><span class="ti">${it.ico || '•'}</span><span class="tx"><b>${esc(it.t)}</b><span class="td">${esc(it.d || '')}</span></span></a>`).join('')}</div>`).join('');
  $$('[data-open]', el).forEach((li) => li.onclick = () => openObj(li.dataset.open));
  $('#pNb', el)?.addEventListener('click', (ev) => { ev.stopPropagation(); bellOpen(); });
  $$('#tpcard tr[data-href], .card tr[data-href]', el).forEach((t) => t.onclick = () => { location.hash = t.dataset.href; });
}

// ---------- Übersichtsseiten der übrigen Bereiche (Gewerke, Objektüberwachung, GU, Kaufmännisch, Verwaltung)
{
  const G = (key, fn) => { const s = NAV.find((x) => x.key === key); if (s) s.items.forEach((it) => { it.g = fn(it.p); }); };
  G('gewerke', (p) => /\/(uebersicht|produktionen|qr|lieferungen)$/.test(p) ? 'Überblick, Produktion & Logistik' : 'Die Gewerke');
  G('ou', (p) => /vorleistungen/.test(p) ? 'Einstieg' : /bautagebuch|wetter/.test(p) ? 'Dokumentation' : 'Qualität & Abnahme');
  G('gu', () => 'Steuerung');
  G('kaufm', (p) => p.startsWith('vertrag/') ? 'Verträge & Nachweise' : 'Abrechnung');
  G('verwaltung', (p) => /personen|registrierungen|firmen|rollen/.test(p) ? 'Personen & Firmen' : 'System');
}
function bereichKacheln(s) {
  const groups = [];
  s.items.filter((it) => !it.hidden).forEach((it) => { const g = it.g || s.long || s.title; let x = groups.find((y) => y.g === g); if (!x) groups.push(x = { g, items: [] }); x.items.push(it); });
  return groups.map((x) => `<div class="pgroup">${esc(x.g)}</div><div class="tiles sm">${x.items.map((it) => `<a class="tile" href="#/${it.p}"><span class="ti">${it.ico || s.ico || '•'}</span><span class="tx"><b>${esc(it.t)}${it.pro && PRO() ? ` <span class="pill acc">${it.pro}</span>` : ''}</b><span class="td">${esc(it.d || '')}</span></span></a>`).join('')}</div>`).join('');
}
async function bereichStart(el, s) {
  const ohne = noModel();
  const opt = async (f) => { try { return await f(); } catch (e) { return null; } };
  let oben = '';
  if (!ohne && s.key === 'gewerke') {
    const [t, w, g] = await Promise.all([opt(meineTermineCard), opt(wetterMini), opt(gewerkeMini)]);
    oben = `<div class="pgrid"><div>${g || ''}</div><div>${w || ''}${t || ''}</div></div>`;
  } else if (!ohne && s.key === 'ou') {
    const [t, w, btb, mg, tp] = await Promise.all([opt(meineTermineCard), opt(wetterMini), opt(() => api('/api/ou/bautagebuch')),
      PRO() ? opt(() => api('/api/pro/maengel')) : null, opt(() => api('/api/terminplan'))]);
    const ent = btb ? btb.tage.flatMap((d) => d.eintraege).filter((e) => e.status === 'entwurf').length : null;
    const ab = tp?.vorgaenge?.length ? tp.vorgaenge[tp.vorgaenge.length - 1] : null;
    oben = `<div class="kpis">${btb ? kpi('Bautage', fmt(btb.tage.length), `${fmt(btb.tage.flatMap((d) => d.eintraege).length)} Einträge`) + kpi('Bautagebuch-Entwürfe', fmt(ent), 'noch nicht freigegeben', ent ? 'bad' : 'ok') : ''}
      ${mg ? kpi('Offene Mängel', fmt((mg.statistik.offen || 0) + (mg.statistik.in_bearbeitung || 0)), `${mg.maengel.filter((m) => m.ueberfaellig).length} überfällig`, mg.statistik.offen ? 'bad' : 'ok') : ''}
      ${ab ? kpi('Abnahme (Prognose)', esc(fmtT(ab.prog.b)), `${fmtAT(ab.verzug_h)} gegenüber Soll`, ab.verzug_h >= 3 ? 'bad' : 'ok') : ''}</div>
      <div class="pgrid"><div>${t || ''}</div><div>${w || ''}</div></div>`;
  } else if (!ohne && s.key === 'gu') {
    const [t, k] = await Promise.all([opt(meineTermineCard), opt(() => api('/api/gu/koordination'))]);
    const kc = k ? card('Koordination – wer kann als Nächstes?', `<table class="t"><tbody>${k.gewerke.map((g) => `<tr class="click" onclick="location.hash='#/gewerke/${g.key}'"><td>${esc(g.ico || '')} <b>${esc(g.kurz)}</b><div class="small mut">${esc(g.firma)}</div></td>
      <td>${pill(STUFE_DE[g.stufe] || g.stufe || '–', g.stufe === 'geprueft' ? 'ok' : g.fehlt?.length ? 'warn' : 'acc')}</td><td class="small">${g.fehlt?.length ? `wartet auf: ${g.fehlt.map(esc).join(', ')}` : '<span style="color:var(--ok)">frei</span>'}${g.wetterpausen ? ` · ☂ ${g.wetterpausen}` : ''}</td></tr>`).join('')}</tbody></table>`, '<a class="btn sm" href="#/gu/koordination">Details</a>', true) : '';
    oben = `<div class="pgrid"><div>${t || ''}</div><div>${kc}</div></div>`;
  }
  el.innerHTML = header('Bereich', s.long || s.title, esc(s.d || ''), '') + (ohne && ['gewerke', 'ou', 'gu'].includes(s.key) ? noModelCard() : '') + oben + bereichKacheln(s);
  $$('#tpcard tr[data-href], .card tr[data-href]', el).forEach((t) => t.onclick = () => { location.hash = t.dataset.href; });
}


// ---------- Dauerhafte QR-Adresse (einmal festlegen – danach ändern sich gedruckte QR-Codes nie mehr)
async function qrBasisCard() {
  let b; try { b = await api('/api/qr/basis'); } catch (e) { return ''; }
  const lokal = /localhost|127\.0\.0\.1/.test(b.basis);
  return `<div id="qrbasis">${card('🔒 Dauerhafter QR-Code', `<p class="small" style="margin-top:0">Jeder dauerhafte QR-Code enthält nur <b>diese Adresse + die feste ID</b> des Objekts (z. B. <code>${esc(b.basis)}/bauteil/…</code>). Die IDs bleiben gleich – auch wenn das Modell neu geladen wird. Alle neuen Informationen hängen an der Begleitkarte hinter dem Code und erscheinen beim Scannen automatisch.</p>
    <table class="kv"><tr><th>Adresse im QR-Code</th><td class="mono"><b>${esc(b.basis)}</b> ${b.festgelegt ? pill('festgelegt', 'ok') : pill('noch nicht festgelegt', 'warn')}</td></tr>
    <tr><th>Quelle</th><td>${esc(b.quelle)}</td></tr></table>
    ${lokal ? '<div class="note warn" style="margin-top:8px">„localhost“ ist vom Handy aus nicht erreichbar. Vor dem Drucken eine Adresse festlegen, unter der der Server dauerhaft erreichbar ist – am besten ein fester Name (z. B. <code>https://begleitkarte.meine-firma.de</code>) oder eine feste IP im Baustellen-WLAN.</div>' : ''}
    ${b.darf ? `<div class="form" style="margin-top:10px"><input id="qbIn" value="${esc(b.basis)}" style="flex:1;min-width:260px" placeholder="https://…"><button class="btn primary" id="qbSet">${b.festgelegt ? 'Ändern' : 'Festlegen'}</button></div>
      <p class="small mut">Nach dem Festlegen nicht mehr ändern – sonst zeigen bereits gedruckte Codes auf die alte Adresse. Die Scanner-App liest die Codes unabhängig von der Adresse (sie wertet nur die ID aus).</p>` : '<p class="small mut">Festlegen kann nur ein Administrator (Verwaltung → Einstellungen).</p>'}`)}</div>`;
}
document.addEventListener('click', (e) => {
  if (!e.target.closest('#qbSet')) return;
  guard(async () => {
    const v = $('#qbIn').value.trim();
    const b = await api('/api/qr/basis');
    if (b.festgelegt && !confirm('Die Adresse ist schon festgelegt. Bereits gedruckte QR-Codes zeigen weiterhin auf die alte Adresse. Trotzdem ändern?')) return;
    await post('/api/qr/basis', { basis: v }); toast('QR-Adresse festgelegt'); route();
  });
});
{
  const P0 = PAGES['verwaltung/einstellungen'];
  if (P0) PAGES['verwaltung/einstellungen'] = { ...P0, render: async (el) => { await P0.render(el); el.insertAdjacentHTML('beforeend', await qrBasisCard()); } };
}
