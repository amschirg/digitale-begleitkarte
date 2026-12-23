// Gemeinsame Hilfen für die PRO-Seiten
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const eur = x => (x ?? 0).toLocaleString('de-DE', {style: 'currency', currency: 'EUR'});
const num = (x, d = 2) => (x ?? 0).toLocaleString('de-DE', {maximumFractionDigits: d});
if (window.self !== window.top || location.search.includes('embed')) document.documentElement.classList.add('embed');
async function api(url, opt = {}) {
  if (opt.json !== undefined) { opt.body = JSON.stringify(opt.json); opt.headers = {'Content-Type': 'application/json'}; opt.method ||= 'POST'; }
  const r = await fetch(url, opt);
  if (r.status === 401) { location.href = '/login?next=' + location.pathname; throw new Error('Anmeldung nötig'); }
  const d = r.headers.get('content-type')?.includes('json') ? await r.json() : await r.text();
  if (!r.ok) throw new Error(d.detail || d || r.statusText);
  return d;
}
function toast(msg, bad) {
  const t = document.createElement('div'); t.className = 'toast' + (bad ? ' bad' : ''); t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), bad ? 6000 : 3000);
}
async function run(fn) { try { await fn(); } catch (e) { toast(e.message, true); } }
function pill(status) {
  const c = /erfüllt|abgenommen|freigegeben|beauftragt|geprüft/.test(status) && !/nicht/.test(status) ? 'p-ok'
          : /nicht erfüllt|abgelehnt|gesperrt|überfällig|offen/.test(status) ? 'p-bad'
          : /prüfbar|bearbeitung|angeboten|behoben|teilweise|erstellt/.test(status) ? 'p-warn' : '';
  return `<span class="pill ${c}">${esc(status)}</span>`;
}
async function whoami() {
  const m = await api('/api/me'); const u = m.user;
  if ($('#who')) $('#who').textContent = `${u.name} · ${u.org || ''} · ${u.role_label || u.role}`;
  return u;
}
// Einbettung in die App-Shell: ?sec=… zeigt nur die Bereiche dieser Unterseite
const SEC = new URLSearchParams(location.search).get('sec');
if (SEC) {
  document.documentElement.classList.add('sec-mode');
  document.querySelectorAll('[data-sec]').forEach((e) => e.classList.toggle('sec-off', !e.dataset.sec.split(' ').includes(SEC)));
}
