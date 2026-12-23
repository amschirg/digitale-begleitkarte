"""Begleitkarte eines Objekts zusammenstellen (Produkt, Charge, Palette oder Bauteil).

Die Karte eines verbauten Steins erbt die Vorgeschichte seiner Palette, Charge und seines
Produkts: Ab dem Greifen durch den Roboter ist der Stein mit Palette (SSCC) und Charge verknüpft.
"""
import html
import json

import segno

from app.core import ids, qr
from app.core.wetter import kurz as wetter_kurz, qr_code as wetter_qr

LEVEL_NAMES = {"gtin": "Produkt", "lot": "Charge", "sscc": "Palette", "el": "Bauteil", "delivery": "Lieferung",
               "section": "Abschnitt", "building": "Gebäude", "robot": "Roboter", "wall": "Wand", "handover": "Übergabe"}

STEP_DE = {"creating_class_instance": "Produktpass angelegt", "commissioning": "Produktion", "inspecting": "Prüfung",
           "packing": "Palettiert + QR", "shipping": "Versand", "transporting": "Transport", "arriving": "Ankunft",
           "receiving": "Warenannahme", "storing": "Lagerung", "picking": "Bereitstellung", "installing": "Verbau",
           "repairing": "Instandsetzung", "replacing": "Nacharbeit", "accepting": "Abnahme / Übergabe",
           "decommissioning": "ID deaktiviert", "removing": "Ausbau", "disassembling": "Rückbau",
           "destroying": "Abbruch", "other": "Planung / Steuerung"}


# Byte-Kapazität je QR-Version (Fehlerkorrektur M), ISO/IEC 18004
QR_CAP_M_BYTE = [14, 26, 42, 62, 84, 106, 122, 152, 180, 213, 251, 287, 331, 362, 412, 450, 504, 560, 624, 666,
                 711, 779, 857, 911, 997, 1059, 1125, 1190, 1264, 1370, 1452, 1538, 1628, 1722, 1809, 1911, 1989,
                 2099, 2213, 2331]


def subjects_for(P, kind, key):
    db = P.db
    if kind == "el":
        e = db.one("SELECT * FROM elements WHERE guid=?", (key,))
        if not e:
            return None, []
        subs = [f"el:{key}"]
        if e["sscc"]:
            subs.append(f"sscc:{e['sscc']}")
        if e["lot_key"]:
            subs.append(f"lot:{e['lot_key']}")
        subs.append(f"gtin:{e['gtin']}")
        return e, subs
    if kind == "sscc":
        u = db.one("SELECT * FROM units WHERE sscc=?", (key,))
        return (u, [f"sscc:{key}", f"lot:{u['lot_key']}", f"gtin:{u['gtin']}"]) if u else (None, [])
    if kind == "lot":
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (key,))
        return (lot, [f"lot:{key}", f"gtin:{lot['gtin']}"]) if lot else (None, [])
    if kind == "gtin":
        p = db.one("SELECT * FROM products WHERE gtin=?", (key,))
        return (p, [f"gtin:{key}"]) if p else (None, [])
    if kind == "wall":
        rows = db.q("SELECT * FROM elements WHERE wall=?", (key,))
        return ({"rows": rows, "name": rows[0]["wall_name"], "storey": rows[0]["storey"]}, [f"wall:{key}"]) if rows else (None, [])
    if kind == "building":
        info = db.get("model_info")
        return ({"info": info}, ["building"]) if info else (None, [])
    if kind == "section":
        sec = int(key) - 1
        rows = db.q("SELECT * FROM elements WHERE section=?", (sec,))
        return ({"rows": rows, "sec": sec}, [f"section:{sec}"]) if rows else (None, [])
    return None, []


def _status_summary(rows):
    c = {}
    for r in rows:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return ", ".join(f"{k} {v}" for k, v in sorted(c.items(), key=lambda kv: -kv[1]))


class Forbidden(Exception):
    pass


def _compact_code(ev, own_level):
    b = ev["body"]
    s = ev["biz_step"]
    d = b.get("eventTime", "")[:10].replace("-", "")
    disp = b.get("disposition", "")
    if s == "creating_class_instance":
        return "PP"
    if s == "commissioning":
        return f"PR:{d}"
    if s == "inspecting":
        if ev["phase"] == "fertigung":
            gm = b.get("bk:gemessen") or {}
            fb = gm.get("Druckfestigkeit_N_mm2", next(iter(gm.values()), "") if gm else "")
            return f"QS:{'OK' if disp == 'conformant' else 'X'}{fb}"
        bad = own_level.split(":", 1)[-1] in (b.get("bk:ausserhalb") or [])
        return f"PF:{'X' if bad or disp == 'damaged' else 'OK'}"
    if s == "packing":
        return f"PK:{b.get('parentID', '')[-6:]}"
    if s == "shipping":
        return f"SH:{(b.get('bk:lieferschein') or {}).get('nummer', '')}"
    if s == "receiving":
        w = wetter_qr(b.get("bk:bedingungen"))
        return f"RC:{'OK' if disp == 'conformant' else 'DMG'}{',' + w if w else ''}"
    if s == "storing":
        return f"ST:{b.get('bk:lagerplatz', '')}"
    if s == "installing":
        return f"IN:{b.get('bk:ausfuehrung', '')[:12]},{b.get('bk:abweichung_mm', '')}mm,{d},{wetter_qr(b.get('bk:bedingungen'))}"
    if s == "other" and b.get("bk:typ") == "wetterpause":
        return f"WP:{d}"
    if s == "accepting":
        return f"AB:{d}"
    if s in ("disassembling", "destroying", "removing"):
        return f"RB:{(b.get('bk:verwertung') or '')[:6]}"
    return {"transporting": "TR", "arriving": "AR", "picking": "BP", "replacing": "NA", "repairing": "IS",
            "decommissioning": "DX", "other": None}.get(s)


def build(P, kind, key, max_events=400, user=None):
    from app.auth import GUEST, ROLES
    from app.auth.visibility import filter_head, strip_event, visible_event
    user = user or GUEST
    obj, subs = subjects_for(P, kind, key)
    if obj is None:
        return None
    # Firmen-Abgrenzung: Speditionen sehen nur Paletten ihrer eigenen Lieferungen
    if user["role"] == "spedition":
        if kind != "sscc":
            raise Forbidden("Als Spedition sind nur Paletten der eigenen Lieferungen einsehbar.")
        carrier = (P.db.get("carriers") or {}).get(obj.get("delivery") or "", {})
        if carrier.get("org_id") != user.get("org_id"):
            raise Forbidden("Diese Palette gehört nicht zu einer Lieferung Ihrer Spedition.")
    evs = P.events.for_subjects(subs)
    seq_subjects = {}
    if evs:
        ph = ",".join("?" * len(evs))
        for r in P.db.q(f"SELECT seq, subject FROM subjects WHERE seq IN ({ph})", tuple(e["seq"] for e in evs)):
            seq_subjects.setdefault(r["seq"], set()).add(r["subject"])
    own = f"{kind}:{key}"
    level_order = {"gtin": 0, "lot": 1, "sscc": 2, "el": 3}
    timeline, codes, agg = [], [], {}
    inst_w = None                 # Außenbedingungen beim Verbau/der Montage dieses Bauteils (immer sichtbar)
    for e in evs:
        matched = [s for s in subs if s in seq_subjects.get(e["seq"], ())]
        lvl = max((m.split(":")[0] for m in matched), key=lambda x: level_order.get(x, 0)) if matched else kind
        esubs = seq_subjects.get(e["seq"], set())
        own_hit = own in esubs
        # Ereignisse, die eine andere Palette bzw. Charge derselben Produkt-/Chargen-Ebene betreffen, ausblenden
        foreign = False
        for dim in ("sscc", "lot"):
            mine = {x for x in subs if x.startswith(dim + ":")}
            theirs = {x for x in esubs if x.startswith(dim + ":")}
            if mine and theirs and not (mine & theirs) and not own_hit:
                foreign = True
        if foreign and kind != "gtin":
            continue
        brick_level = e["biz_step"] in ("installing", "disassembling", "destroying", "replacing", "repairing", "removing") or (
            e["biz_step"] in ("inspecting", "accepting") and e["phase"] != "fertigung")
        if brick_level and kind == "el" and not own_hit:
            continue
        if kind == "el" and own_hit and e["biz_step"] == "installing":
            inst_w = e["body"].get("bk:bedingungen")              # Ereignisse anderer Steine derselben Charge/Palette gehören nicht zu diesem Stein
        if brick_level and kind != "el" and "building" not in esubs and not e["summary"].startswith(("Rückverfolgung", "Re-Use")):
            agg[STEP_DE.get(e["biz_step"], e["biz_step"])] = agg.get(STEP_DE.get(e["biz_step"], e["biz_step"]), 0) + 1
            continue
        if not visible_event(user, e["phase"], e["biz_step"], e["body"]):
            hidden = agg.setdefault("ausgeblendet (keine Berechtigung)", 0)
            agg["ausgeblendet (keine Berechtigung)"] = hidden + 1
            continue
        b = strip_event(user, e["body"])
        timeline.append({"seq": e["seq"], "time": e["event_time"], "step": e["biz_step"],
                         "step_de": STEP_DE.get(e["biz_step"], e["biz_step"]), "phase": e["phase"],
                         "summary": e["summary"], "ebene": LEVEL_NAMES.get(lvl, lvl), "disposition": b.get("disposition"),
                         "readPoint": (b.get("readPoint") or {}).get("id"), "hash": e["hash"][:12], "event": b,
                         "wetter": wetter_kurz(b.get("bk:bedingungen")) if (b.get("bk:bedingungen") or {}).get("temp") is not None else None})
        c = _compact_code(e, own)
        if c:
            codes.append(c)
    # ---- Kopf + Digital Link
    db = P.db
    if kind == "el" and obj["section"] is None:
        from app.gewerke.catalog import BY_KEY as GW
        gk = obj["wall"][3:]
        G = GW.get(gk, {})
        prod = db.one("SELECT * FROM products WHERE gtin=?", (obj["gtin"],)) or P.planned_products.get(obj["gtin"], {})
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (obj["lot_key"],)) if obj["lot_key"] else None
        title = f"{obj['wall_name']} – {G.get('kurz', gk)}"
        dl = ids.dl_element(key)
        head = {"Status": obj["status"], "Gewerk": G.get("name", gk), "IFC-GlobalId": key, "Produkt": prod.get("name"),
                "GTIN": obj["gtin"], "Hersteller": G.get("werk"), "Charge": lot["lot"] if lot else "– (noch nicht gefertigt)",
                "Werkstoffe & Produktionen": " · ".join(f"{k['produktion']} – {k['werk']}, Charge {k['lot']}"
                                                         for k in ((db.get("gw_komponenten") or {}).get(obj["lot_key"]) or [])) or "–",
                "Transporteinheit (SSCC)": obj["sscc"] or "–", "Montiert von": obj["robot"] or "–", "Montiert am": obj["installed_at"] or "–",
                "Bedingungen bei Montage": wetter_kurz(inst_w) or "–",
                "Abweichung": f"{obj['deviation']:.1f} mm (Toleranz {G.get('toleranz_mm')} mm)" if obj["deviation"] is not None else "–",
                "Prüfung": obj["verified"] or "–", "Verwertung": obj["disposition"] or "–"}
        base = f"BK1;BT={key};GW={gk}"
        if lot:
            base += f";01={lot['gtin']};10={lot['lot']}"
        if inst_w and inst_w.get("temp") is not None:
            base += ";" + wetter_qr(inst_w)
    elif kind == "el":
        prod = db.one("SELECT * FROM products WHERE gtin=?", (obj["gtin"],)) or {}
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (obj["lot_key"],)) if obj["lot_key"] else None
        title = f"{'Sturz' if obj['kind'] == 'sturz' else 'Ziegel'} – {obj['wall_name']}, Schicht {obj['course'] + 1}"
        dl = ids.dl_element(key)
        head = {"Status": obj["status"], "IFC-GlobalId": key, "Produkt": prod.get("name", P.planned_products.get(obj["gtin"], {}).get("name")),
                "GTIN": obj["gtin"], "Charge": lot["lot"] if lot else "– (noch nicht verknüpft)",
                "Palette (SSCC)": obj["sscc"] or "–", "Verlegt von": obj["robot"] or "–", "Verlegt am": obj["installed_at"] or "–",
                "Abweichung": f"{obj['deviation']:.1f} mm" if obj["deviation"] is not None else "–",
                "Zuschnitt": "ja" if obj["cut"] else "nein", "Abschnitt": obj["section"] + 1,
                "Bedingungen beim Verbau": wetter_kurz(inst_w) or "–",
                "Verwertung": obj["disposition"] or "–"}
        if obj["pose"]:
            head["Ist-Pose"] = obj["pose"]
        base = f"BK1;BT={key}"
        if inst_w and inst_w.get("temp") is not None:
            base += ";" + wetter_qr(inst_w)
        if lot:
            base += f";01={lot['gtin']};10={lot['lot']}"
    elif kind == "sscc":
        lot = db.one("SELECT * FROM lots WHERE lot_key=?", (obj["lot_key"],))
        prod = db.one("SELECT * FROM products WHERE gtin=?", (obj["gtin"],)) or {}
        title = f"Palette {key}"
        dl = ids.dl_sscc(key)
        head = {"Status": obj["status"], "SSCC": key, "Produkt": prod.get("name"), "Charge": lot["lot"],
                "Menge": f"{obj['qty_left']} / {obj['qty']}", "Ort": obj["location"], "Lieferschein": obj["delivery"] or "–"}
        base = f"BK1;00={key};01={obj['gtin']};10={lot['lot']}"
    elif kind == "lot":
        prod = db.one("SELECT * FROM products WHERE gtin=?", (obj["gtin"],)) or {}
        title = f"Charge {obj['lot']} – {prod.get('name', '')}"
        dl = ids.dl_lot(obj["gtin"], obj["lot"])
        head = {"QS-Status": obj["qs_status"], "Produkt": prod.get("name"), "GTIN": obj["gtin"], "Charge": obj["lot"],
                "Menge": obj["qty"], "Produziert": obj["produced_at"], "Werk / Anlage": f"{obj['plant']} / {obj['kiln']}",
                "Prüfwerte": obj["measured"]}
        komp = (db.get("gw_komponenten") or {}).get(key)
        if komp:
            head["Werkstoffe (Vorprodukte)"] = " · ".join(f"{k['produktion']}: {k['werk']}, Charge {k['lot']} ({k['menge']:g} {k['einheit']})" for k in komp)
        if prod.get("ifc_type") == "Vorprodukt":
            used = [lk for lk, ks in (db.get("gw_komponenten") or {}).items() if any(k["lot_key"] == key for k in ks)]
            zl = [z for z in (db.get("zulieferungen") or []) if z["lot_key"] == key]
            head["Verwendet in Chargen"] = ", ".join(u.split("/")[1] for u in used) or "–"
            head["Zulieferung"] = " · ".join(f"{z['nr']} an {z['an']} ({z['spedition']})" for z in zl) or "– (im selben Werk verarbeitet)"
        base = f"BK1;01={obj['gtin']};10={obj['lot']}"
    elif kind == "wall":
        rows = obj["rows"]
        lots_used = sorted({r["lot_key"].split("/")[1] for r in rows if r["lot_key"]})
        issues = [i for i in db.q("SELECT * FROM issues WHERE status='offen'") if set(json.loads(i["elements"])) & {r["guid"] for r in rows}]
        title = f"Wand – {obj['name']}"
        dl = ids.dl_wall(key)
        head = {"Status": _status_summary(rows), "Geschoss": obj["storey"] or "–", "Elemente": len(rows),
                "Zuschnitte": sum(r["cut"] for r in rows), "Abschnitte": ", ".join(str(x + 1) for x in sorted({r["section"] for r in rows})),
                "Verlegt von": ", ".join(sorted({r["robot"] for r in rows if r["robot"]})) or "–",
                "Chargen": ", ".join(lots_used) or "–", "Offene Issues": len(issues), "IFC-GlobalId": key}
        base = f"BK1;WAND={key}"
    elif kind == "building":
        info = obj["info"]
        rows = db.q("SELECT status, gtin FROM elements")
        gwp = sum((db.one("SELECT gwp_kg FROM products WHERE gtin=?", (r["gtin"],)) or {"gwp_kg": 0})["gwp_kg"] or 0 for r in rows) if rows else 0
        title = f"Gebäude – {info.get('source')}"
        dl = ids.dl_building()
        head = {"Status": _status_summary(rows), "Elemente": len(rows), "Wände": info.get("walls"),
                "Produkte": info.get("products"), "GWP Mauerwerk (A1–A3)": f"{gwp:,.0f} kg CO2e".replace(",", "."),
                "Offene Issues": db.one("SELECT COUNT(*) n FROM issues WHERE status='offen'")["n"]}
        base = "BK1;GEB"
    elif kind == "section":
        rows = obj["rows"]
        st = (db.get("sections") or {}).get(str(obj["sec"]), {})
        title = f"Bauabschnitt {obj['sec'] + 1}"
        dl = ids.dl_section(obj["sec"] + 1)
        head = {"Status": st.get("state", "offen"), "Roboter": st.get("robot") or "–", "Elemente": len(rows),
                "Fortschritt": _status_summary(rows), "Wände": ", ".join(sorted({r["wall_name"] for r in rows}))}
        base = f"BK1;ABS={obj['sec'] + 1}"
    else:
        title = f"Produkt {obj['name']}"
        dl = ids.dl_gtin(key)
        head = {"Produkt": obj["name"], "GTIN": key, "Masse": f"{obj['mass_kg']} kg", "GWP (A1–A3)": f"{obj['gwp_kg']} kg CO2e",
                **json.loads(obj["declared"] or "{}")}
        base = f"BK1;01={key}"
    head = filter_head(user, head)
    if agg:
        codes.append("+" + ",".join(f"{k}x{v}" for k, v in agg.items() if not k.startswith("ausgeblendet")))
    compact = base + (";" + ";".join(codes) if codes else "")
    def ver(txt):
        n = len(txt.encode())
        return next((v for v, cap in enumerate(QR_CAP_M_BYTE, 1) if n <= cap), None)   # None = passt in keinen QR
    versions = [ver(base)]
    acc = base
    for c in codes:
        acc += ";" + c
        versions.append(ver(acc))
    from app.core import kennung as _kennung
    return {"kind": kind, "id": key, "title": title, "digital_link": dl, "head": head,
            "kennung": _kennung.info(kind, key, timeline[-max_events:]),
            "sicht": ROLES[user["role"]]["label"],
            "timeline": timeline[-max_events:], "aggregiert": agg, "compact": compact,
            "compact_bytes": len(compact.encode()), "qr_versions": versions,
            "qr_version_url": ver(dl)}


def _kennung_box(card, svg_url, svg_compact, v_compact):
    k = card.get("kennung") or {}
    if k.get("variante", "fest") == "fest":
        return (f"{svg_url}<p>QR mit fester Digital-Link-URL (Version {card['qr_version_url']})</p>"
                f"{svg_compact}<p>Kompakt-QR mit allen Schritten: {card['compact_bytes']} Byte, Version {v_compact}</p>")
    txt = f"<p><b>{html.escape(k.get('titel', ''))}</b> · Nr. {html.escape(k.get('nummer', ''))}<br>Lesen mit IR-Lesestift</p>"
    if k.get("variante") == "punktoffline":
        zl = "".join(f"<li>Zone {z['nr']}: {html.escape(z['kerndaten'])}</li>" for z in k.get("zonen", []))
        txt += (f"<p>Am Bauteil gedruckt, ohne Datenbank lesbar ({k.get('bytes', 0)} / {k.get('kapazitaet', 0)} Byte"
                f"{', Raster voll' if k.get('voll') else ''}):</p><ol style='font-size:12px;padding-left:18px;max-width:260px'>{zl}</ol>")
    else:
        txt += "<p>Raster trägt nur Nummer + Zone, alle Angaben kommen aus der Datenbank.</p>"
    return svg_url + txt


def render_html(card, svg_url, svg_compact, v_compact, login_url="/scan"):
    rows = "".join(f"<tr><th>{html.escape(str(k))}</th><td>{html.escape(str(v))}</td></tr>" for k, v in card["head"].items())
    items = []
    for t in reversed(card["timeline"]):
        disp = t["disposition"] or ""
        cls = "bad" if disp in ("non_conformant", "damaged", "destroyed") else ""
        items.append(f"<li class='{cls}'><div class='t'>{html.escape(t['time'][:16].replace('T', ' '))}</div>"
                     f"<div><b>{html.escape(t['step_de'])}</b> <span class='lvl'>{html.escape(t['ebene'])}</span><br>"
                     f"{html.escape(t['summary'])}<div class='h'>#{t['seq']} · Hash {t['hash']} · {html.escape(t['readPoint'] or '')}</div></div></li>")
    agg = ""
    if card["aggregiert"]:
        agg = "<p class='agg'>Folgeereignisse einzelner Bauteile: " + ", ".join(
            f"{html.escape(k)} × {v}" for k, v in card["aggregiert"].items()) + "</p>"
    return f"""<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Begleitkarte – {html.escape(card['title'])}</title><style>
:root{{--bg:#f3f5f6;--card:#fff;--tx:#1b2327;--mut:#5f6b72;--acc:#00706a;--ok:#2e7d32;--bad:#a32d2d;--bd:#dde3e6}}
@media (prefers-color-scheme:dark){{:root{{--bg:#12171a;--card:#1a2125;--tx:#e6ecef;--mut:#93a1a8;--acc:#2fb3aa;--ok:#6cc070;--bad:#f09595;--bd:#2b353a}}}}
body{{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--tx)}}
main{{max-width:880px;margin:0 auto;padding:20px 16px 60px}} h1{{font-size:22px;margin:4px 0 2px}} .sub{{color:var(--mut);font-size:13px;word-break:break-all}}
.grid{{display:grid;grid-template-columns:1fr auto;gap:20px;margin-top:16px}} @media(max-width:640px){{.grid{{grid-template-columns:1fr}}}}
.box{{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:14px 16px}} table{{border-collapse:collapse;width:100%;font-size:13px}}
th{{text-align:left;color:var(--mut);font-weight:500;padding:4px 10px 4px 0;vertical-align:top;white-space:nowrap}} td{{padding:4px 0;word-break:break-word}}
.qr svg{{width:170px;height:auto;background:#fff;border-radius:6px}} .qr p{{font-size:12px;color:var(--mut);margin:4px 0 12px;max-width:180px}}
ol{{list-style:none;padding:0;margin:0}} li{{display:grid;grid-template-columns:130px 1fr;gap:10px;padding:10px 0;border-bottom:1px solid var(--bd);font-size:14px}}
li .t{{color:var(--mut);font-size:12px}} li.bad b{{color:var(--bad)}} .lvl{{font-size:11px;border:1px solid var(--bd);border-radius:10px;padding:0 6px;color:var(--mut)}}
.h{{font-size:11px;color:var(--mut);font-family:ui-monospace,monospace;margin-top:2px}} .tag{{color:var(--acc);font-size:12px;font-weight:600;letter-spacing:.04em}}
.agg{{font-size:13px;color:var(--mut)}} a{{color:var(--acc)}}
.login{{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:10px 12px;margin-bottom:14px;font-size:14px}} .login span{{color:var(--mut);font-size:12px}}
</style></head><body><main>
<div class="login"><a href="{html.escape(login_url)}">Anmelden für mehr Informationen und Aktionen →</a><span>Öffentliche Ansicht (Produktpass)</span></div>
<div class="tag">DIGITALE BEGLEITKARTE</div><h1>{html.escape(card['title'])}</h1>
<div class="sub">{html.escape(card['digital_link'])}</div>
<div class="grid"><div class="box"><table>{rows}</table></div>
<div class="qr box">{_kennung_box(card, svg_url, svg_compact, v_compact)}</div></div>
<h2 style="font-size:17px;margin:22px 0 6px">Lebenslauf ({len(card['timeline'])} Ereignisse, neueste zuerst)</h2>{agg}
<div class="box"><ol>{''.join(items)}</ol></div>
<p class="sub" style="margin-top:14px">Maschinenlesbar: <a href="?format=json">EPCIS-Ereignisse als JSON</a></p>
</main></body></html>"""
