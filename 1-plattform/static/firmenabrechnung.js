// v4 PRO: Abrechnung je Firma – Rechnungen und Nachträge, so weit wie möglich automatisch aus Zwilling und Begleitkarten.
'use strict';
const ART_DE = { lieferung: 'Lieferung', roboter: 'Roboterleistung', vermessung: 'Prüfung', spedition: 'Transport', gw_lieferung: 'Lieferung', gw_montage: 'Liefern + Montieren', ou: 'Ingenieurleistung', vorprodukt: 'Werkstoff-Lieferung' };
const qty = (x) => x == null ? 'n. Aufmaß' : (+x).toLocaleString('de-DE', { maximumFractionDigits: 2 });
const reCls = (s) => s === 'bezahlt' || s === 'freigegeben' ? 'ok' : s === 'zurückgewiesen' ? 'bad' : 'warn';
const ntCls = (s) => s === 'beauftragt' ? 'ok' : s === 'abgelehnt' ? 'bad' : 'warn';

PAGES['kaufm/firmen'] = { live: true, render: async (el) => {
  const r = await api('/api/fa/vertraege');
  const mine = r.vertraege.filter((v) => v.rolle.includes('an') && (!r.admin || v.an === r.org));
  const ag = r.vertraege.filter((v) => v.rolle.includes('ag') && (!r.admin || v.ag === r.org));
  const offen = r.vertraege.filter((v) => v.rolle.includes('ag')).reduce((a, v) => a + v.re_offen + v.nt_offen, 0);
  const row = (v) => `<tr class="click" data-v="${esc(v.key)}"><td><b>${esc(v.an)}</b><div class="small mut">${esc(v.titel)}</div></td><td>${esc(v.ag)}</td><td>${pill(ART_DE[v.art] || v.art, 'acc')}</td>
    <td class="num">${eur(v.vertragssumme)}</td><td style="width:120px"><div class="bar" style="margin:0"><i style="width:${Math.min(100, v.leistung_prozent)}%;background:var(--acc)"></i></div><div class="small mut">${fmt(v.leistung_prozent, 1)} %</div></td>
    <td class="num">${eur(v.abgerechnet)}</td><td class="num" style="${v.faellig_netto > 0.005 ? 'color:var(--acc);font-weight:600' : ''}">${v.faellig_netto > 0.005 ? eur(v.faellig_netto) : '–'}</td>
    <td>${v.schluss ? pill('Schlussrechnung', 'ok') : v.re_offen ? pill(v.re_offen + ' zu prüfen', 'warn') : v.rechnungen ? pill(v.rechnungen + ' Rechnung(en)', 'acc') : '–'}</td>
    <td>${v.nt_offen ? pill(v.nt_offen + ' offen', 'warn') : ''}${v.vorschlaege && v.rolle.includes('an') ? ` ${pill(v.vorschlaege + ' Vorschlag', 'acc')}` : ''}</td></tr>`;
  const head = ['Auftragnehmer / Vertrag', 'Auftraggeber', 'Art', 'Vertragssumme', 'Leistung', 'abgerechnet', 'jetzt fällig', 'Rechnungen', 'Nachträge'];
  el.innerHTML = header('Kaufmännisch', 'Rechnungen & Nachträge je Firma',
    'Jede Firma rechnet ihre Leistung gegenüber ihrem Auftraggeber selbst ab. Verträge entstehen automatisch aus dem Projekt; die Mengen kommen aus dem Digitalen Zwilling und den Begleitkarten (gelieferte Stück, montierte m²/Stk, geprüfte Abschnitte, Fahrten). Nachträge werden aus den Begleitkarten vorgeschlagen (Wetterpausen, Mehrmengen). Der Auftraggeber beauftragt Nachträge und prüft Rechnungen. Den GU-Vertrag mit dem Bauherrn (LV) findest du unter „Abschlagsrechnungen“.',
    `<button class="btn primary" id="jetzt">⚡ ${r.admin || can('gu') ? 'Alle fälligen Rechnungen + Nachträge jetzt erstellen' : 'Meine fälligen Rechnungen + Nachträge erstellen'}</button>`) +
    `<div class="kpis">${kpi('Verträge', r.vertraege.length)}${kpi('Vertragssumme', eur(r.summe.vertrag))}${kpi('abgerechnet (kum.)', eur(r.summe.abgerechnet), '', 'acc')}${kpi('Zu prüfen', offen, 'Rechnungen + Nachträge an dich', offen ? 'bad' : 'ok')}</div>` +
    (r.darf_auto ? card('Autopilot', `<label style="display:flex;gap:10px;padding:6px 0"><input type="checkbox" id="ar" ${r.auto.rechnungen ? 'checked' : ''}><span><b>Rechnungen automatisch einreichen</b><br><span class="small mut">Nach jedem Prozessschritt (Lieferung, Montage, Teilabnahme …) stellt jede Firma automatisch eine Abschlagsrechnung über den Leistungszuwachs, bei 100 % die Schlussrechnung – mit PDF, Excel und E-Rechnung (XML).</span></span></label>
      <label style="display:flex;gap:10px;padding:6px 0"><input type="checkbox" id="an" ${r.auto.nachtraege ? 'checked' : ''}><span><b>Nachträge automatisch anbieten</b><br><span class="small mut">Wetterbedingter Stillstand (aus den Wetterpausen) und Mehrmengen über 110 % werden sofort als Nachtrag angeboten. Beauftragen oder ablehnen bleibt beim Auftraggeber.</span></span></label>`) : '') +
    (mine.length ? card(r.admin ? 'Als Auftragnehmer (alle Firmen)' : `Meine Verträge – ${esc(r.org || '')} als Auftragnehmer`, table(head, mine.map(row)), '', true) : '') +
    (ag.length ? card(r.admin ? 'Als Auftraggeber' : `Meine Nachunternehmer / Lieferanten – ${esc(r.org || '')} als Auftraggeber`, table(head, ag.map(row)), '', true) : '') +
    (r.admin ? card('Alle Verträge', table(head, r.vertraege.map(row)), '', true) : '') +
    (!r.vertraege.length ? card('Keine Verträge', empty('Für deine Firma gibt es noch keinen Vertrag', 'Verträge entstehen, sobald ein Modell geladen ist. Deine Firma muss Auftragnehmer oder Auftraggeber sein.')) : '');
  $$('tr[data-v]', el).forEach((t) => t.onclick = () => { location.hash = '#/kaufm/vertrag/' + encodeURIComponent(t.dataset.v); });
  $('#jetzt', el).onclick = () => guard(async () => { const x = await post('/api/fa/auto', { jetzt: true }); toast(`${x.rechnungen} Rechnung(en) und ${x.nachtraege} Nachtrag/Nachträge erstellt`); route(); });
  const sv = () => guard(async () => { await post('/api/fa/auto', { rechnungen: $('#ar', el).checked, nachtraege: $('#an', el).checked }); toast('Autopilot gespeichert'); });
  if ($('#ar', el)) { $('#ar', el).onchange = sv; $('#an', el).onchange = sv; }
} };

PAGES['kaufm/vertrag'] = { live: true, render: async (el) => {
  const key = S.param; const basis = S.faBasis || 'geprueft';
  const v = await api(`/api/fa/vertrag/${encodeURIComponent(key)}?basis=${basis}`);
  const an = v.rolle.includes('an'), ag = v.rolle.includes('ag'); const w = v.vorschau;
  const dl = (f) => `<a class="btn sm" href="/api/fa/datei/${encodeURIComponent(f)}" target="_blank">${esc(f.split('.').pop().toUpperCase())}</a>`;
  const kann = an && w.netto > 0.005;
  el.innerHTML = header(`Vertrag · ${ART_DE[v.art] || v.art}`, v.an, `${esc(v.titel)}<br><span class="small mut">Auftraggeber: <b>${esc(v.ag)}</b> · Sicherheitseinbehalt ${Math.round(v.einbehalt * 100)} % · Du bist hier: ${v.rolle.map((x) => x === 'an' ? 'Auftragnehmer' : 'Auftraggeber').join(' + ')}</span>`,
    `<a class="btn" href="#/kaufm/firmen">← Alle Verträge</a>${v.gewerk && v.gewerk !== 'mauerwerk' ? `<a class="btn" href="#/gewerke/${v.gewerk}">Gewerk</a>` : ''}
     ${an ? `<button class="btn ${kann ? 'primary' : ''}" id="re" ${kann ? '' : 'disabled'}>${w.schluss_gestellt ? 'Nachtragsrechnung erstellen' : w.fertig && v.art !== 'spedition' && !v.nachtraege.some((n) => n.status === 'angeboten') ? 'Schlussrechnung erstellen' : 'Abschlagsrechnung erstellen'}${kann ? ' · ' + eur(w.brutto) : ''}</button>` : ''}`) +
    `<div class="form" style="margin-bottom:12px"><label>Abrechnungsbasis <select id="basis"><option value="geprueft" ${basis === 'geprueft' ? 'selected' : ''}>nur geprüfte / teilabgenommene Leistung</option><option value="verlegt" ${basis === 'verlegt' ? 'selected' : ''}>alles montierte / verlegte</option></select></label></div>` +
    `<div class="kpis">${kpi('Vertragssumme', eur(w.vertragssumme))}${kpi('Leistungsstand', fmt(w.leistung_prozent, 1) + ' %', '', 'acc')}${kpi('kumuliert', eur(w.kumuliert), 'inkl. beauftragter Nachträge')}
      ${kpi('bisher berechnet', eur(w.vorher))}${kpi('jetzt fällig', eur(Math.max(0, w.brutto)), `netto ${eur(w.netto)}${w.schluss_gestellt ? ' · Schlussrechnung gestellt' : ''}`, w.netto > 0.005 ? 'acc' : '')}</div>` +
    card('Positionen – Mengen automatisch aus Zwilling und Begleitkarten', table(['Pos.', 'Leistung', 'Vertragsmenge', 'Einh.', 'EP', 'Ist-Menge', '%', 'Betrag kum.', 'Mengenquelle'],
      w.zeilen.map((z) => `<tr><td class="mono">${esc(z.oz)}</td><td>${esc(z.text)}${z.nt ? ' ' + pill('Nachtrag', 'acc') : ''}</td><td class="num">${qty(z.vm)}</td><td>${esc(z.einheit)}</td><td class="num">${eur(z.ep)}</td>
        <td class="num">${qty(z.abrechenbar)}${z.mehr ? `<div class="small" style="color:var(--warn)">+${qty(z.mehr)} über 110 %</div>` : ''}</td><td class="num">${z.vm ? fmt(100 * z.ist / z.vm, 0) : '–'}</td><td class="num"><b>${eur(z.betrag)}</b></td><td class="small mut">${esc(z.quelle)}</td></tr>`)), '', true) +
    (an && v.vorschlaege.length ? card('Nachtragsvorschläge aus den Begleitkarten', v.vorschlaege.map((s) => `<div style="padding:12px 16px;border-bottom:1px solid var(--line)"><div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><b style="flex:1">${esc(s.text)}</b><span class="mono">${qty(s.menge)} ${esc(s.einheit)} × ${eur(s.ep)} = <b>${eur(s.menge * s.ep)}</b></span><button class="btn sm primary" data-vs="${esc(s.key)}">Als Nachtrag anbieten</button></div><div class="small mut" style="margin-top:4px">${esc(s.begruendung)}</div></div>`).join(''), '', true) : '') +
    card('Nachträge', table(['Nr.', 'Leistung', 'Menge', 'EP', 'Betrag', 'Art', 'Status', ''], v.nachtraege.map((n) => `<tr><td class="mono">${esc(n.nr)}</td><td>${esc(n.text)}<div class="small mut">${esc(n.begruendung || '')}</div>${n.kommentar ? `<div class="small"><i>AG: ${esc(n.kommentar)}</i></div>` : ''}</td><td class="num">${qty(n.menge)} ${esc(n.einheit)}</td><td class="num">${eur(n.ep)}</td><td class="num"><b>${eur(n.menge * n.ep)}</b></td>
      <td>${pill({ wetter: 'Wetter', mehrmenge: 'Mehrmenge', manuell: 'manuell' }[n.art] || n.art, 'acc')}</td><td>${pill(n.status, ntCls(n.status))}</td>
      <td>${ag && n.status === 'angeboten' ? `<button class="btn sm primary" data-nt="${n.id}" data-s="beauftragt">Beauftragen</button> <button class="btn sm" data-nt="${n.id}" data-s="abgelehnt">Ablehnen</button>` : ''}</td></tr>`), 'Noch keine Nachträge.') +
      (an ? `<details style="padding:10px 16px;border-top:1px solid var(--line)"><summary style="cursor:pointer;font-weight:600">Nachtrag manuell anbieten</summary><div class="form" style="margin-top:10px">
        <label style="flex:2">Leistung<input id="nt" placeholder="z. B. Zusätzliche Ausgleichsschicht"></label><label>Menge<input id="nm" style="width:90px"></label>
        <label>Einheit<select id="ne">${['Stk', 'm²', 'm³', 'm', 'h', 'psch'].map((x) => `<option>${x}</option>`).join('')}</select></label><label>EP €<input id="np" style="width:100px"></label>
        <label style="flex:1 1 100%">Begründung<input id="nb" placeholder="Anordnung des AG, geänderte Leistung …"></label><button class="btn primary" id="nsend">Anbieten</button></div></details>` : ''), '', true) +
    card('Rechnungen', table(['Nr.', 'Art', 'Datum', 'netto', 'Einbehalt', 'brutto', 'Status', 'Dateien', ''], v.rechnungen.slice().reverse().map((x) => `<tr><td class="mono"><b>${esc(x.nr)}</b></td><td>${esc(x.art)}</td><td class="mono small">${esc(x.datum)}</td><td class="num">${eur(x.netto)}</td><td class="num">${eur(x.einbehalt)}</td><td class="num"><b>${eur(x.brutto)}</b></td>
      <td>${pill(x.status, reCls(x.status))}${x.kommentar ? `<div class="small"><i>${esc(x.kommentar)}</i></div>` : ''}<div class="small mut">${esc(x.von || '')}</div></td><td>${Object.values(x.dateien).map(dl).join(' ')}</td>
      <td>${ag && x.status === 'eingereicht' ? `<button class="btn sm primary" data-re="${x.id}" data-s="freigegeben">Prüfen + freigeben</button> <button class="btn sm" data-re="${x.id}" data-s="zurückgewiesen">Zurückweisen</button>` : ''}${ag && x.status === 'freigegeben' ? `<button class="btn sm" data-re="${x.id}" data-s="bezahlt">Zahlung buchen</button>` : ''}</td></tr>`), 'Noch keine Rechnung.'), '', true);
  $('#basis', el).onchange = (e) => { S.faBasis = e.target.value; route(); };
  if ($('#re', el)) $('#re', el).onclick = () => guard(async () => { const x = await post(`/api/fa/vertrag/${encodeURIComponent(key)}/rechnung`, { basis }); toast(`${x.art} ${x.nr} eingereicht (${eur(x.brutto)})`); route(); });
  $$('[data-vs]', el).forEach((b) => b.onclick = () => guard(async () => { const x = await post(`/api/fa/vertrag/${encodeURIComponent(key)}/nachtrag`, { vorschlag: b.dataset.vs }); toast(`Nachtrag ${x.nr} angeboten`); route(); }));
  $$('[data-nt]', el).forEach((b) => b.onclick = () => guard(async () => { const k = b.dataset.s === 'abgelehnt' ? prompt('Begründung der Ablehnung (optional):') ?? '' : '';
    await post(`/api/fa/nachtrag/${b.dataset.nt}/status`, { status: b.dataset.s, kommentar: k }); toast('Nachtrag ' + b.dataset.s); route(); }));
  $$('[data-re]', el).forEach((b) => b.onclick = () => guard(async () => { const k = b.dataset.s === 'zurückgewiesen' ? prompt('Grund der Zurückweisung:') ?? '' : '';
    await post(`/api/fa/rechnung/${b.dataset.re}/status`, { status: b.dataset.s, kommentar: k }); toast('Rechnung: ' + b.dataset.s); route(); }));
  if ($('#nsend', el)) $('#nsend', el).onclick = () => guard(async () => {
    const x = await post(`/api/fa/vertrag/${encodeURIComponent(key)}/nachtrag`, { text: $('#nt', el).value, menge: $('#nm', el).value, einheit: $('#ne', el).value, ep: $('#np', el).value, begruendung: $('#nb', el).value });
    toast(`Nachtrag ${x.nr} angeboten`); route(); });
} };

// Gewerk-Seite: Sprung zur Abrechnung des Gewerks
if (typeof gewerkPage === 'function') {
  GWKEYS.forEach((k) => {
    const orig = PAGES['gewerke/' + k].render;
    PAGES['gewerke/' + k].render = async (el) => { await orig(el); const a = $('.pghd .acts', el);
      if (a && PRO()) a.insertAdjacentHTML('beforeend', `<a class="btn" href="#/kaufm/vertrag/gw-${k}">€ Abrechnung</a>`); };
  });
}
