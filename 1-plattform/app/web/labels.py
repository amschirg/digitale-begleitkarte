"""Druckbare QR-Etiketten: Paletten (SSCC), Wände, Bauabschnitte und Gebäude.

Zum Testen ausdrucken (oder am zweiten Bildschirm anzeigen) und mit der Scanner-App scannen.
"""
import html

from app.core import ids, kennung, qr


def _label(title, sub, url, extra=""):
    svg = kennung.bild_url(url, 4)
    return (f'<div class="lbl"><div class="q">{svg}</div><div class="t"><div class="h">{html.escape(title)}</div>'
            f'<div class="s">{sub}</div><div class="u">{html.escape(url)}</div>{extra}</div></div>')


def render(P, user, was="alle", gewerk=None):
    db = P.db
    groups = []
    if was in ("alle", "gebaeude") and db.get("model_info"):
        groups.append(("Gebäude", [_label("Gebäude-Begleitkarte", html.escape(db.get("model_info").get("source", "")), ids.dl_building(),
                                          "<div class='s'>Eingang / Hausanschlussraum</div>")]))
    if was in ("alle", "abschnitte"):
        groups.append(("Bauabschnitte", [_label(f"Bauabschnitt {s['nr']}", f"{s['n']} Elemente · {html.escape(s['geschoss'] or '')}",
                                                ids.dl_section(s["nr"])) for s in P.bau.sections()]))
    if was in ("alle", "waende"):
        walls = db.q("SELECT wall, wall_name, storey, COUNT(*) n FROM elements WHERE section IS NOT NULL GROUP BY wall ORDER BY storey, wall_name")
        groups.append(("Wände", [_label(w["wall_name"], f"{w['n']} Elemente · Geschoss {html.escape(w['storey'] or '–')}", ids.dl_wall(w["wall"]))
                                 for w in walls]))
    if was in ("alle", "gewerke"):
        from app.gewerke.catalog import BY_KEY
        els = db.q("SELECT guid, wall, wall_name, status, lot_key FROM elements WHERE section IS NULL AND (? IS NULL OR wall=?) ORDER BY wall, idx",
                   (gewerk and f"gw:{gewerk}", gewerk and f"gw:{gewerk}"))
        groups.append(("Bauteile der Gewerke (QR am Bauteil)", [
            _label(html.escape(e["wall_name"]), f"{html.escape(BY_KEY.get(e['wall'][3:], {}).get('name', e['wall'][3:]))}<br>Status: {html.escape(e['status'])}"
                   + (f" · Charge {html.escape(e['lot_key'].split('/')[1])}" if e["lot_key"] else ""), ids.dl_element(e["guid"])) for e in els]))
    if was in ("alle", "paletten") and user.sees("logistik"):
        units = db.q("SELECT u.*, p.name FROM units u JOIN products p ON p.gtin=u.gtin WHERE u.status NOT IN ('leer','reklamiert') ORDER BY u.rowid")
        groups.append(("Paletten / Transporteinheiten (GS1-Logistiketikett, vereinfacht)", [
            _label(u["name"], f"(00) {u['sscc']}<br>(01) {u['gtin']} · (10) {u['lot_key'].split('/')[1]} · {u['qty']} Stk.<br>"
                              f"Status: {html.escape(u['status'])}{' · ' + html.escape(u['delivery']) if u['delivery'] else ''}",
                   ids.dl_sscc(u["sscc"])) for u in units]))
    body = "".join(f"<h2>{html.escape(t)} <span>({len(items)})</span></h2><div class='grid'>{''.join(items)}</div>" for t, items in groups if items)
    if not body:
        body = "<p>Noch keine Objekte vorhanden – erst Modell laden bzw. produzieren.</p>"
    nav = " · ".join(f'<a href="?was={k}">{v}</a>' for k, v in
                     [("alle", "Alle"), ("paletten", "Paletten"), ("gewerke", "Gewerke"), ("waende", "Wände"), ("abschnitte", "Abschnitte"), ("gebaeude", "Gebäude")])
    ktitel = kennung.VARIANTEN[kennung.aktuell()]["titel"]
    khinweis = ("Die QR-Codes enthalten GS1-Digital-Link-URLs." if kennung.aktuell() == "fest" else
                "TipToi: Das Punktraster wird im Werk gedruckt und mit dem IR-Lesestift gelesen. "
                "In der Scanner-App die Nummer (PC-…) unter „Lesestift“ eingeben.")
    return f"""<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Etiketten</title><style>
body{{font:13px system-ui,sans-serif;margin:16px;color:#1d1d1b}} h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:15px;margin:18px 0 8px}} h2 span{{color:#888;font-weight:400}}
.bar{{display:flex;gap:16px;align-items:center;margin-bottom:8px}} .bar button{{padding:6px 12px}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}}
.lbl{{border:1px dashed #999;border-radius:6px;padding:8px;display:flex;gap:10px;break-inside:avoid;page-break-inside:avoid}}
.q svg{{width:110px;height:110px}} .h{{font-weight:600;font-size:13px}} .s{{font-size:11.5px;color:#444;margin-top:3px}}
.u{{font-family:ui-monospace,monospace;font-size:9px;color:#777;word-break:break-all;margin-top:4px}}
@media print{{.bar{{display:none}} body{{margin:8mm}} .grid{{gap:4mm}}}}
</style></head><body><div class="bar"><h1>Etiketten · {ktitel}</h1><button onclick="print()">Drucken</button><span>{nav}</span></div>
<p style="color:#666;margin:0 0 8px">Ausdrucken oder am Bildschirm anzeigen und mit der Scanner-App (<b>/scan</b>) scannen. {khinweis}</p>
{body}</body></html>"""
