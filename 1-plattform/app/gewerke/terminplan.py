"""v4: Terminplan mit Logistik – wer wann liefern und wann welches Gewerk auf der Baustelle sein muss.

- **Soll** (Rahmenterminplan): beim ersten Aufruf aus dem Baubeginn berechnet und festgeschrieben (Arbeitstage Mo–Fr, 07–17 Uhr).
  Je Gewerk drei Vorgänge: Fertigung im Werk → Lieferung auf die Baustelle (spätester Termin) → Montage. Danach Abnahme.
- **Prognose**: wird nach jedem Simulationsschritt, jeder gemeldeten Verzögerung und jedem Ist-Ereignis neu gerechnet
  (Vorwärtsrechnung über die Abhängigkeiten, Ist-Daten aus den Begleitkarten, Rest-Dauer aus dem Fortschritt).
- **Benachrichtigungen**: verschiebt sich ein Termin um ≥ 3 Arbeitsstunden, bekommt jede betroffene Firma eine Nachricht
  *nur mit ihren eigenen Terminen* (+ E-Mail an hinterlegte Adressen), Objektüberwachung/GU eine Gesamtübersicht.
"""
import json
from datetime import datetime, timedelta

from app.auth import STORE, mail
from app.gewerke.catalog import BY_KEY, GEWERKE

P = None
AT = 10.0                     # Stunden je Arbeitstag
W0, W1 = 7, 17                # Arbeitszeit
SCHWELLE_H = 3.0              # ab dieser Verschiebung wird benachrichtigt
# Soll-Dauern in Arbeitstagen: (Fertigung, Montage)
DAUER = {"beton": (0.5, 1), "mauerwerk": (4, 2), "fertigteile": (1, 1), "stahlbau": (2, 1), "holzbau": (1, 1),
         "fenster": (2, 2), "fassade": (1, 3), "trockenbau": (1, 2), "tga": (1, 1), "ausbau": (1, 1)}
TRANSPORT_H = 5.0
TRANSPORT = {"beton": 1.0}       # Transportbeton: kurze Anfahrt


def tr(k):
    return TRANSPORT.get(k, TRANSPORT_H)


def ende(t):
    """Endtermine auf Feierabend normieren (07:00 = Ende des Vortags)."""
    t = _naive(t)
    if t.hour == W0 and t.minute == 0:
        t = (t - timedelta(days=1)).replace(hour=W1)
        while t.weekday() >= 5:
            t -= timedelta(days=1)
    return t
SCHEMA = """
CREATE TABLE IF NOT EXISTS benachrichtigungen(id INTEGER PRIMARY KEY AUTOINCREMENT, t TEXT, t_real TEXT, typ TEXT, org TEXT,
  perms TEXT, titel TEXT, text TEXT, link TEXT, aenderungen TEXT, mail TEXT);
CREATE TABLE IF NOT EXISTS benachrichtigung_gelesen(nid INTEGER, username TEXT, PRIMARY KEY(nid, username));
CREATE TABLE IF NOT EXISTS tp_stoerungen(id INTEGER PRIMARY KEY AUTOINCREMENT, vorgang TEXT, tage REAL, grund TEXT, von TEXT, org TEXT, t TEXT);
"""
UEBERSICHT_PERMS = ["objektueberwachung", "gu"]
MAUER = dict(key="mauerwerk", kurz="Mauerwerk", werk="Ziegelwerk A GmbH", spedition="Spedition Huber",
             montage_firma="RoboBau Systems", ico="▦")
BAUFIRMA = "Bau Mustermann GmbH"          # Warenannahme/Polier, Bauleitung


def init(platform):
    global P
    P = platform
    P.db.conn.executescript(SCHEMA)
    P.db.conn.commit()
    P.reset_hooks.append(_reset)
    P.after_run_hooks.append(lambda: aktualisieren())


def _reset():
    for t in ("benachrichtigungen", "benachrichtigung_gelesen", "tp_stoerungen"):
        P.db.x(f"DELETE FROM {t}")
    for k in ("tp_soll", "tp_stand", "tp_meta", "tp_versionen"):
        P.db.set(k, None)


# ------------------------------------------------------------------ Arbeitszeit
def _naive(t):
    if t is None:
        return None
    if isinstance(t, str):
        t = datetime.fromisoformat(t)
    return t.replace(tzinfo=None)


def snap(t):
    t = _naive(t)
    while True:
        if t.weekday() >= 5:
            t = (t + timedelta(days=7 - t.weekday())).replace(hour=W0, minute=0, second=0, microsecond=0)
        elif t.hour < W0:
            t = t.replace(hour=W0, minute=0, second=0, microsecond=0)
        elif t.hour >= W1:
            t = (t + timedelta(days=1)).replace(hour=W0, minute=0, second=0, microsecond=0)
        else:
            return t


def add(t, h):
    t = snap(t)
    rest = h
    while rest > 1e-6:
        ende = t.replace(hour=W1, minute=0, second=0, microsecond=0)
        frei = (ende - t).total_seconds() / 3600
        if rest <= frei:
            return t + timedelta(hours=rest)
        rest -= frei
        t = snap(ende)
    return t


def sub(t, h):
    t = _naive(t)
    rest = h
    while rest > 1e-6:
        if t.weekday() >= 5 or t.hour < W0 or (t.hour == W0 and t.minute == 0):
            t = (t - timedelta(days=1)).replace(hour=W1, minute=0, second=0, microsecond=0)
            while t.weekday() >= 5:
                t -= timedelta(days=1)
            continue
        if t.hour >= W1:
            t = t.replace(hour=W1, minute=0, second=0, microsecond=0)
        start = t.replace(hour=W0, minute=0, second=0, microsecond=0)
        frei = (t - start).total_seconds() / 3600
        if rest <= frei:
            return t - timedelta(hours=rest)
        rest -= frei
        t = start
    return t


def diff_h(a, b):
    """Arbeitsstunden von a nach b (negativ, wenn b früher liegt)."""
    a, b = _naive(a), _naive(b)
    if a == b:
        return 0.0
    sgn = 1
    if b < a:
        a, b, sgn = b, a, -1
    h, t = 0.0, snap(a)
    b = _naive(b)
    while t < b:
        ende = t.replace(hour=W1, minute=0, second=0, microsecond=0)
        if b <= ende:
            h += (b - t).total_seconds() / 3600
            break
        h += (ende - t).total_seconds() / 3600
        t = snap(ende)
        if t >= b:
            break
    return sgn * h


def iso(t):
    return _naive(t).isoformat(timespec="minutes") if t else None


# ------------------------------------------------------------------ Kette
def _kette():
    """Montage-Reihenfolge = Bauablauf (wie die Simulation): Beton, Mauerwerk, dann die Gewerke laut Katalog."""
    out = [BY_KEY["beton"] | {"key": "beton"}, MAUER]
    out += [G for G in GEWERKE if G["key"] != "beton"]
    return out


def _vorhanden(k):
    if k == "mauerwerk":
        return (P.db.one("SELECT COUNT(*) n FROM elements WHERE section IS NOT NULL")["n"] or 0) > 0
    return P.gewerke.stand(k).get("n", 0) > 0


def _param():
    p = P.db.get("tp_param") or {}
    return {"baubeginn": p.get("baubeginn") or iso(snap(P.db.get("baubeginn") or "2027-04-12T07:00:00")),
            "dauer": {k: list(p.get("dauer", {}).get(k, v)) for k, v in DAUER.items()},
            "transport_h": float(p.get("transport_h", TRANSPORT_H))}


def generieren(param=None):
    """Automatischer Rahmenterminplan: Ziegel ab Baubeginn, Bodenplatte direkt vor dem Mauerwerk,
    danach die Gewerke in Bauablauf-Reihenfolge, Fertigung jeweils just in time vor der Lieferung."""
    pa = param or _param()
    dauer = {k: tuple(float(x) for x in v) for k, v in pa["dauer"].items()}
    trh = lambda k: TRANSPORT.get(k, pa["transport_h"])
    t0 = snap(pa["baubeginn"])
    soll, m_ende = {}, t0
    mw_ma = add(add(t0, dauer.get("mauerwerk", DAUER["mauerwerk"])[0] * AT), trh("mauerwerk"))
    for G in _kette():
        k = G["key"]
        if not _vorhanden(k):
            continue
        df, dm = (x * AT for x in dauer.get(k, DAUER.get(k, (1, 1))))
        if k == "beton":
            ma = sub(mw_ma, dm)
            fb = ende(sub(ma, trh(k)))
            fa = sub(fb, df)
        elif k == "mauerwerk":
            fa, fb = t0, add(t0, df)
            ma = max(mw_ma, m_ende)
        else:
            ma = m_ende
            fb = ende(sub(ma, trh(k)))
            fa = sub(fb, df)
        mb = add(ma, dm) if k != "beton" else mw_ma
        soll[f"{k}:fertigung"] = {"a": iso(fa), "b": iso(ende(fb))}
        soll[f"{k}:lieferung"] = {"a": iso(ma), "b": iso(ma)}
        soll[f"{k}:montage"] = {"a": iso(ma), "b": iso(mb)}
        m_ende = mb
    soll["abnahme"] = {"a": iso(m_ende), "b": iso(add(m_ende, 2))}
    return soll


def _soll():
    s = P.db.get("tp_soll")
    if s:
        return s
    s = generieren()
    P.db.set("tp_soll", s)
    P.db.set("tp_meta", {"quelle": "automatisch erzeugt", "von": "Plattform", "t": datetime.now().isoformat(timespec="seconds"), "version": 1})
    P.db.set("tp_versionen", [{"version": 1, "quelle": "automatisch erzeugt", "von": "Plattform",
                               "t": datetime.now().isoformat(timespec="seconds"), "soll": s}])
    return s


def _vor(k):
    """Vorgänger-Gewerke (Montage) laut Katalog; Mauerwerk steht auf der Bodenplatte."""
    if k == "beton":
        return []
    if k == "mauerwerk":
        return ["beton"]
    return list(BY_KEY[k]["nach"])


def _ist(where, a=()):
    r = P.db.one(f"SELECT MIN(event_time) a, MAX(event_time) b, COUNT(*) n FROM events WHERE {where}", a)
    return {"a": iso(r["a"]), "b": iso(r["b"]), "n": r["n"]} if r and r["n"] else None


def _zustand(k):
    """Ist-Daten und Fortschritt je Gewerk aus den Begleitkarten."""
    done = P.db.get("phases_done") or []
    if k == "mauerwerk":
        brick = "json_extract(body,'$.\"bk:gewerk\"') IS NULL"
        n = P.db.one("SELECT COUNT(*) n FROM elements WHERE section IS NOT NULL")["n"] or 1
        gebaut = P.db.one("SELECT COUNT(*) n FROM elements WHERE section IS NOT NULL AND status!='geplant'")["n"]
        return {"f": _ist(f"phase='fertigung' AND {brick}"), "f_ok": "produktion" in done,
                "l": _ist(f"biz_step='receiving' AND {brick}"), "l_ok": "anlieferung" in done,
                "m": _ist(f"biz_step='installing' AND {brick}"), "m_ok": "bau" in done, "frac": gebaut / n}
    s = P.gewerke.stand(k)
    st = s.get("stufe")
    order = ["geplant", "in_fertigung", "gefertigt", "geliefert", "in_montage", "montiert", "geprueft"]
    i = order.index(st) if st in order else 0
    g = (k,)
    return {"f": _ist("phase='fertigung' AND json_extract(body,'$.\"bk:gewerk\"')=?", g), "f_ok": i >= 2,
            "l": _ist("biz_step='receiving' AND json_extract(body,'$.\"bk:gewerk\"')=?", g), "l_ok": i >= 3,
            "m": _ist("phase='bau' AND biz_step='installing' AND json_extract(body,'$.\"bk:gewerk\"')=?", g), "m_ok": i >= 6,
            "frac": (s.get("montiert") or 0) / max(1, s.get("n") or 1)}


def _stoer():
    out = {}
    for r in P.db.q("SELECT * FROM tp_stoerungen ORDER BY id"):
        out.setdefault(r["vorgang"], []).append(dict(r))
    return out


def berechnen():
    soll = _soll()
    jetzt = snap(P.clock.now())
    st = _stoer()
    done = P.db.get("phases_done") or []
    rows, m_ende, m_end = [], None, {}

    def zeile(key, art, G, name, firma, orgs, prog, ist, ok, frac=None):
        s = soll.get(key) or {}
        verzug = diff_h(s["b"], prog[1]) if s.get("b") else 0.0
        status = "erledigt" if ok else ("läuft" if ist else "geplant")
        rows.append({"key": key, "gewerk": G["key"] if G else None, "gewerk_name": G["kurz"] if G else "Abnahme",
                     "ico": G.get("ico", "") if G else "✓", "art": art, "name": name, "firma": firma,
                     "orgs": sorted({o for o in orgs if o}), "soll": s, "prog": {"a": iso(prog[0]), "b": iso(prog[1])},
                     "ist": ist, "status": status, "fortschritt": frac, "verzug_h": round(verzug, 1),
                     "stoerungen": st.get(key, [])})

    for G in _kette():
        k = G["key"]
        if f"{k}:montage" not in soll:
            continue
        z = _zustand(k)
        # Dauern aus dem (ggf. selbst angepassten) Soll-Plan
        df = max(1.0, diff_h(soll[f"{k}:fertigung"]["a"], soll[f"{k}:fertigung"]["b"])) if f"{k}:fertigung" in soll else DAUER.get(k, (1, 1))[0] * AT
        dm = max(1.0, diff_h(soll[f"{k}:montage"]["a"], soll[f"{k}:montage"]["b"]))
        stoer = lambda key: sum(r["tage"] for r in st.get(key, [])) * AT
        s_ma = _naive(soll[f"{k}:montage"]["a"])
        # frühester Montagebeginn: Soll-Start und Ende der Vorgänger-Gewerke (Abhängigkeiten aus dem Katalog)
        m_req = max([s_ma] + [m_end[v] for v in _vor(k) if v in m_end])
        # Fertigung
        kf = f"{k}:fertigung"
        if z["f_ok"] and z["f"]:
            pf = (_naive(z["f"]["a"]), _naive(z["f"]["b"]))
        elif z["f"]:
            pf = (_naive(z["f"]["a"]), max(add(z["f"]["a"], df + stoer(kf)), add(jetzt, 1 + stoer(kf))))
        else:
            fa = max(jetzt, _naive(soll[kf]["a"]), sub(m_req, df + tr(k)) if k not in ("beton", "mauerwerk") else jetzt)
            pf = (fa, ende(add(fa, df + stoer(kf))))
        werk = G["werk"]
        zeile(kf, "fertigung", G, f"Fertigung {G['kurz']} im Werk", werk, [werk, G["montage_firma"]], pf, z["f"], z["f_ok"] and bool(z["f"]))
        # Lieferung (spätester Termin = Montagebeginn)
        kl = f"{k}:lieferung"
        if z["l_ok"] and z["l"]:
            pl = _naive(z["l"]["b"])
        else:
            # Soll-Liefertermin, um die Verschiebung der Montage mitgeschoben (just in time), frühestens Fertigung + Transport
            pl_soll = add(soll[kl]["a"], max(0.0, diff_h(s_ma, m_req))) if kl in soll else m_req
            pl = max(add(pf[1], tr(k) + stoer(kl)), pl_soll)
        zeile(kl, "lieferung", G, f"Lieferung {G['kurz']} auf die Baustelle", G["spedition"],
              [G["spedition"], werk, BAUFIRMA, G["montage_firma"]], (pl, pl), z["l"], z["l_ok"] and bool(z["l"]))
        # Montage
        km = f"{k}:montage"
        if z["m_ok"] and z["m"]:
            pm = (_naive(z["m"]["a"]), _naive(z["m"]["b"]))
        elif z["m"]:
            rest = dm * (1 - (z["frac"] or 0))
            pm = (_naive(z["m"]["a"]), add(jetzt, max(rest, 1) + stoer(km)))
        else:
            a = max(m_req, pl, jetzt)
            pm = (a, add(a, dm + stoer(km)))
        zeile(km, "montage", G, f"Montage {G['kurz']}", G["montage_firma"], [G["montage_firma"], BAUFIRMA], pm, z["m"],
              z["m_ok"] and bool(z["m"]), round(z["frac"] or 0, 3))
        m_end[k] = pm[1]
        m_ende = max(m_ende, pm[1]) if m_ende else pm[1]
    # Abnahme
    ab_ist = _ist("biz_step='accepting'")
    ok = "abnahme" in done
    if ok and ab_ist:
        pa = (_naive(ab_ist["a"]), _naive(ab_ist["b"]))
    else:
        a = max(m_ende or jetzt, _naive(soll["abnahme"]["a"]), jetzt)
        pa = (a, add(a, 2 + sum(r["tage"] for r in st.get("abnahme", [])) * AT))
    zeile("abnahme", "abnahme", None, "Abnahme durch den Bauherrn", "Hausverwaltung Lech", ["Hausverwaltung Lech", BAUFIRMA], pa, ab_ist, ok)
    return rows


# ------------------------------------------------------------------ Benachrichtigungen
def _fmt(t):
    t = _naive(t)
    return t.strftime("%a %d.%m. %H:%M").replace("Mon", "Mo").replace("Tue", "Di").replace("Wed", "Mi").replace(
        "Thu", "Do").replace("Fri", "Fr").replace("Sat", "Sa").replace("Sun", "So")


def _at(h):
    return f"{'+' if h > 0 else '−'}{abs(h) / AT:.1f} AT".replace(".", ",")


def _mail(org, perms, titel, text):
    if perms:
        rollen = ("objektueberwachung", "bauleitung", "gu")
        us = STORE.q(f"SELECT email FROM users WHERE email IS NOT NULL AND active=1 AND role IN ({','.join('?' * len(rollen))})", rollen)
    else:
        us = STORE.q("SELECT u.email FROM users u JOIN orgs o ON o.id=u.org_id WHERE o.name=? AND u.email IS NOT NULL AND u.active=1", (org,))
    adr = sorted({u["email"] for u in us if u["email"]})
    for a in adr:
        try:
            mail.send(STORE, a, f"[Begleitkarte] {titel}", text + "\n\n– Digitale Begleitkarte · Terminplan (automatische Nachricht)")
        except Exception as exc:  # noqa: BLE001
            print("[terminplan] Mail fehlgeschlagen:", exc)
    if not adr:
        return "keine E-Mail-Adresse hinterlegt – nur Benachrichtigung in der Plattform"
    return f"E-Mail an {len(adr)} Empfänger" + ("" if mail.smtp_configured() else " (Postausgang – kein SMTP konfiguriert)")


def _notify(typ, org, perms, titel, text, aend):
    m = _mail(org, perms, titel, text)
    P.db.x("INSERT INTO benachrichtigungen(t,t_real,typ,org,perms,titel,text,link,aenderungen,mail) VALUES(?,?,?,?,?,?,?,?,?,?)",
           (P.clock.iso(), datetime.now().isoformat(timespec="seconds"), typ, org, json.dumps(perms), titel, text,
            "#/projekt/terminplan", json.dumps(aend, ensure_ascii=False), m))


def aktualisieren(ursache=None):
    """Prognose neu rechnen, mit dem zuletzt gemeldeten Stand vergleichen und Betroffene benachrichtigen."""
    try:
        if not P.db.get("model_info"):
            return []
        rows = berechnen()
    except Exception as exc:  # noqa: BLE001
        print("[terminplan] Berechnung fehlgeschlagen:", exc)
        return []
    alt = P.db.get("tp_stand")
    neu = {r["key"]: r["prog"] for r in rows}
    if not alt:
        P.db.set("tp_stand", neu)
        _veroeffentlichen(rows)
        return []
    aend = []
    for r in rows:
        a = alt.get(r["key"])
        if not a or r["status"] == "erledigt":
            continue
        d = diff_h(a["b"], r["prog"]["b"])
        if abs(d) >= SCHWELLE_H:
            aend.append({"key": r["key"], "name": r["name"], "firma": r["firma"], "orgs": r["orgs"], "art": r["art"],
                         "alt": a, "neu": r["prog"], "delta_h": round(d, 1)})
    P.db.set("tp_stand", neu)
    if not aend:
        return []
    ende_alt = alt.get("abnahme", {}).get("b")
    ende = next(r for r in rows if r["key"] == "abnahme")["prog"]["b"]
    grund = ursache or _ursache(aend[0], rows)
    # je Firma nur die eigenen Termine
    orgs = sorted({o for x in aend for o in x["orgs"]})
    for org in orgs:
        mine = [x for x in aend if org in x["orgs"]]
        titel = (f"Terminänderung: {mine[0]['name']} {_at(mine[0]['delta_h'])}" if len(mine) == 1
                 else f"{len(mine)} Terminänderungen für {org}")
        text = "\n".join(f"• {x['name']}: bisher {_fmt(x['alt']['b'] if x['art'] != 'montage' else x['alt']['a'])} → neu "
                         f"{_fmt(x['neu']['b'] if x['art'] != 'montage' else x['neu']['a'])} ({_at(x['delta_h'])})" for x in mine)
        _notify("termin", org, [], titel, f"{text}\nGrund: {grund}", mine)
    # Gesamtübersicht für Objektüberwachung / GU
    text = "\n".join(f"• {x['name']} ({x['firma']}): {_fmt(x['alt']['b'])} → {_fmt(x['neu']['b'])} ({_at(x['delta_h'])})" for x in aend)
    if ende_alt and abs(diff_h(ende_alt, ende)) >= SCHWELLE_H:
        text += f"\nFertigstellung/Abnahme: {_fmt(ende_alt)} → {_fmt(ende)} ({_at(diff_h(ende_alt, ende))})"
    _notify("uebersicht", None, UEBERSICHT_PERMS, f"Terminplan aktualisiert: {len(aend)} Termin(e) verschoben", f"{text}\nGrund: {grund}", aend)
    return aend


def _ursache(x, rows):
    r = next((r for r in rows if r["key"] == x["key"]), None)
    if r and r["stoerungen"]:
        s = r["stoerungen"][-1]
        return f"gemeldete Verzögerung „{s['grund']}“ ({s['von']})"
    for r in rows:                              # erster verspäteter, laufender/erledigter Vorgang in der Kette
        if r["verzug_h"] >= SCHWELLE_H and r["ist"]:
            return f"Ist-Fortschritt „{r['name']}“ liegt {_at(r['verzug_h'])} hinter dem Soll (aus den Begleitkarten)"
    return "Ist-Termine aus den Begleitkarten weichen vom Plan ab"


def _veroeffentlichen(rows):
    for org in sorted({o for r in rows for o in r["orgs"]}):
        mine = [r for r in rows if org in r["orgs"]]
        text = "\n".join(f"• {r['name']}: {_fmt(r['prog']['a'])}" + (f" – {_fmt(r['prog']['b'])}" if r["art"] != "lieferung" else " (spätestens)")
                         for r in mine)
        _notify("termin", org, [], f"Terminplan veröffentlicht – {len(mine)} Termin(e) für {org}", text, [])
    ende = rows[-1]["prog"]["b"]
    _notify("uebersicht", None, UEBERSICHT_PERMS, "Terminplan veröffentlicht",
            f"{len(rows)} Vorgänge (Fertigung, Lieferung, Montage je Gewerk). Geplante Abnahme: {_fmt(ende)}.", [])


def sichtbar_sql(user):
    """WHERE-Teil: Firmen-Nachrichten an die eigene Firma, Übersichten an Objektüberwachung/GU."""
    ue = any(user.can(p) for p in UEBERSICHT_PERMS) and user["role"] in ("objektueberwachung", "bauleitung", "admin")
    if ue:
        return "(org=? OR typ='uebersicht')", (user.get("org") or "",)
    return "org=?", (user.get("org") or "",)


# ------------------------------------------------------------------ API
from fastapi import APIRouter, Depends, HTTPException, Request  # noqa: E402

from app.auth import User, require  # noqa: E402

router = APIRouter()


def _alles(user):
    return user["role"] in ("admin", "bauleitung", "objektueberwachung", "bauherr") or user.can("gu")


@router.get("/api/terminplan")
def api_terminplan(user: User = Depends(require())):
    if not P.db.get("model_info"):
        return {"vorgaenge": [], "uhr": P.clock.iso(), "hat_modell": False}
    rows = berechnen()
    org = user.get("org")
    for r in rows:
        r["meins"] = org in r["orgs"]
        r["darf_melden"] = r["status"] != "erledigt" and (r["meins"] or _alles(user))
    ab = rows[-1]
    return {"vorgaenge": rows, "uhr": iso(P.clock.now()), "jetzt": iso(snap(P.clock.now())), "hat_modell": True,
            "ende_soll": ab["soll"].get("b"), "ende_prog": ab["prog"]["b"], "verzug_h": ab["verzug_h"],
            "alles": _alles(user), "org": org, "darf_festschreiben": _darf_bearbeiten(user), "meta": P.db.get("tp_meta") or {},
            "arbeitszeit": f"Mo–Fr {W0:02d}–{W1:02d} Uhr, 1 AT = {AT:.0f} h"}


@router.post("/api/terminplan/stoerung")
async def api_stoerung(request: Request, user: User = Depends(require())):
    b = await request.json()
    rows = {r["key"]: r for r in berechnen()}
    r = rows.get(b.get("vorgang"))
    if not r:
        raise HTTPException(404, "Vorgang unbekannt")
    if r["status"] == "erledigt":
        raise HTTPException(400, "Vorgang ist bereits erledigt")
    if not (user.get("org") in r["orgs"] or _alles(user)):
        raise HTTPException(403, "Verzögerungen melden nur die beteiligten Firmen, Bauleitung/GU und Objektüberwachung")
    try:
        tage = float(str(b.get("tage", "")).replace(",", "."))
    except ValueError:
        raise HTTPException(400, "Dauer in Arbeitstagen angeben")
    if not -10 <= tage <= 30 or tage == 0:
        raise HTTPException(400, "Verschiebung zwischen −10 und +30 Arbeitstagen")
    grund = (b.get("grund") or "").strip() or "ohne Angabe"
    P.db.x("INSERT INTO tp_stoerungen(vorgang,tage,grund,von,org,t) VALUES(?,?,?,?,?,?)",
           (r["key"], tage, grund, user.get("name"), user.get("org"), P.clock.iso()))
    P.events.capture("ObjectEvent", "other", phase="bau", subjects=["building"], read_point="urn:terminplan",
                     summary=f"Terminplan: {r['name']} {_at(tage * AT)} gemeldet von {user.get('name')} ({user.get('org')}) – {grund}",
                     extra={"typ": "terminverschiebung", "vorgang": r["key"], "tage": tage, "grund": grund})
    STORE.audit(user, "terminplan:stoerung", r["key"], {"tage": tage, "grund": grund})
    aend = aktualisieren(f"{r['name']}: {_at(tage * AT)} gemeldet von {user.get('name')} ({user.get('org')}) – „{grund}“")
    return {"ok": True, "aenderungen": len(aend)}


@router.post("/api/terminplan/festschreiben")
def api_festschreiben(user: User = Depends(require())):
    if not _darf_bearbeiten(user):
        raise HTTPException(403, "Nur Bauleitung/GU/Objektüberwachung")
    return speichern(user, {r["key"]: r["prog"] for r in berechnen()}, "aktuelle Prognose festgeschrieben")


@router.get("/api/benachrichtigungen")
def api_benachrichtigungen(limit: int = 40, user: User = Depends(require())):
    w, a = sichtbar_sql(user)
    rows = P.db.q(f"SELECT b.*, (SELECT 1 FROM benachrichtigung_gelesen g WHERE g.nid=b.id AND g.username=?) gelesen "
                  f"FROM benachrichtigungen b WHERE {w} ORDER BY id DESC LIMIT ?", (user.get("username"), *a, min(limit, 200)))
    n = P.db.one(f"SELECT COUNT(*) n FROM benachrichtigungen b WHERE {w} AND NOT EXISTS "
                 f"(SELECT 1 FROM benachrichtigung_gelesen g WHERE g.nid=b.id AND g.username=?)", (*a, user.get("username")))["n"]
    return {"liste": [dict(r) | {"gelesen": bool(r["gelesen"]), "aenderungen": json.loads(r["aenderungen"] or "[]")} for r in rows],
            "ungelesen": n}


@router.post("/api/benachrichtigungen/gelesen")
async def api_gelesen(request: Request, user: User = Depends(require())):
    b = await request.json()
    w, a = sichtbar_sql(user)
    ids = [r["id"] for r in P.db.q(f"SELECT id FROM benachrichtigungen WHERE {w}", a)]
    if not b.get("alle"):
        ids = [i for i in ids if i in set(b.get("ids") or [])]
    for i in ids:
        P.db.x("INSERT OR IGNORE INTO benachrichtigung_gelesen(nid,username) VALUES(?,?)", (i, user.get("username")))
    return {"ok": True, "n": len(ids)}


# ================================================================== Eigener Terminplan: bearbeiten, hochladen, exportieren
import csv  # noqa: E402
import io  # noqa: E402
import re  # noqa: E402
import xml.etree.ElementTree as ET  # noqa: E402

from fastapi import File, UploadFile  # noqa: E402
from fastapi.responses import Response  # noqa: E402

ART_LABEL = {"fertigung": "Fertigung", "lieferung": "Lieferung", "montage": "Montage", "abnahme": "Abnahme"}


def _darf_bearbeiten(user):
    return user["role"] in ("admin", "bauleitung", "objektueberwachung") or user.can("gu")


def _struktur():
    """Alle Vorgänge des aktuellen Modells (ohne Termine) in Planreihenfolge."""
    out = []
    for G in _kette():
        if not _vorhanden(G["key"]):
            continue
        for art, firma in (("fertigung", G["werk"]), ("lieferung", G["spedition"]), ("montage", G["montage_firma"])):
            out.append({"key": f"{G['key']}:{art}", "gewerk": G["key"], "gewerk_name": G["kurz"], "ico": G.get("ico", ""),
                        "art": art, "name": f"{ART_LABEL[art]} {G['kurz']}", "firma": firma, "vor": _vor(G["key"]) if art == "montage" else []})
    out.append({"key": "abnahme", "gewerk": None, "gewerk_name": "Abnahme", "ico": "✓", "art": "abnahme", "name": "Abnahme",
                "firma": "Hausverwaltung Lech", "vor": []})
    return out


def _zeilen(soll):
    return [v | {"a": (soll.get(v["key"]) or {}).get("a"), "b": (soll.get(v["key"]) or {}).get("b"),
                 "dauer_at": round(diff_h(soll[v["key"]]["a"], soll[v["key"]]["b"]) / AT, 2) if v["key"] in soll else None}
            for v in _struktur()]


def _pruefen(entwurf):
    """Entwurf {key: {a, b}} prüfen und auf bekannte Vorgänge beschränken."""
    keys = {v["key"] for v in _struktur()}
    out, fehler = {}, []
    for k in keys:
        x = entwurf.get(k)
        if not x or not x.get("a"):
            fehler.append(f"{k}: kein Starttermin")
            continue
        try:
            a = _naive(x["a"])
            b = _naive(x.get("b") or x["a"])
        except (TypeError, ValueError):
            fehler.append(f"{k}: Datum nicht lesbar")
            continue
        if b < a:
            fehler.append(f"{k}: Ende liegt vor dem Start")
            continue
        a0, a = a, snap(a)                                  # auf Arbeitszeit legen (Wochenende/Nacht → nächster Arbeitsbeginn)
        b = a if k.endswith(":lieferung") else ende(add(a, max(0.5, diff_h(a0, b))))
        out[k] = {"a": iso(a), "b": iso(b)}
    return out, fehler


def durchrechnen(entwurf):
    """Abhängigkeiten prüfen: Lieferung frühestens nach Fertigung + Transport, Montage frühestens nach Lieferung und den
    Vorgänger-Gewerken; Dauern bleiben erhalten, Nachfolger werden verschoben."""
    plan, fehler = _pruefen(entwurf)
    if fehler:
        return plan, fehler, []
    geaendert, m_end = [], {}

    def setze(k, a, b):
        if iso(a) != plan[k]["a"] or iso(b) != plan[k]["b"]:
            geaendert.append(k)
        plan[k] = {"a": iso(a), "b": iso(b)}

    for G in _kette():
        k = G["key"]
        if f"{k}:montage" not in plan:
            continue
        f, l, m = plan[f"{k}:fertigung"], plan[f"{k}:lieferung"], plan[f"{k}:montage"]
        la = max(_naive(l["a"]), add(f["b"], tr(k)))
        setze(f"{k}:lieferung", la, la)
        dm = diff_h(m["a"], m["b"])
        ma = max([_naive(m["a"]), la] + [m_end[v] for v in _vor(k) if v in m_end])
        mb = add(ma, dm) if ma != _naive(m["a"]) else _naive(m["b"])
        setze(f"{k}:montage", ma, mb)
        m_end[k] = mb
    ab = plan["abnahme"]
    da = diff_h(ab["a"], ab["b"])
    aa = max([_naive(ab["a"])] + list(m_end.values()))
    setze("abnahme", aa, add(aa, da) if aa != _naive(ab["a"]) else _naive(ab["b"]))
    return plan, [], geaendert


def speichern(user, plan, quelle):
    alt = _soll()
    rows_alt = {r["key"]: r for r in _zeilen(alt)}
    P.db.set("tp_soll", plan)
    meta = P.db.get("tp_meta") or {}
    ver = int(meta.get("version", 1)) + 1
    meta = {"quelle": quelle, "von": f"{user.get('name')} ({user.get('org')})", "t": datetime.now().isoformat(timespec="seconds"), "version": ver}
    P.db.set("tp_meta", meta)
    hist = (P.db.get("tp_versionen") or [])[-14:] + [meta | {"soll": plan}]
    P.db.set("tp_versionen", hist)
    # Benachrichtigen: jede Firma ihre geänderten Soll-Termine
    aend = []
    for r in _zeilen(plan):
        o = rows_alt.get(r["key"])
        if not o or not o.get("a"):
            continue
        d = diff_h(o["a"], r["a"]) if r["art"] != "montage" else diff_h(o["a"], r["a"])
        d2 = diff_h(o["b"], r["b"])
        if abs(d) >= SCHWELLE_H or abs(d2) >= SCHWELLE_H:
            orgs = {"fertigung": [r["firma"], next((G["montage_firma"] for G in _kette() if G["key"] == r["gewerk"]), None)],
                    "lieferung": [r["firma"], BAUFIRMA] + [G[x] for G in _kette() if G["key"] == r["gewerk"] for x in ("werk", "montage_firma")],
                    "montage": [r["firma"], BAUFIRMA], "abnahme": ["Hausverwaltung Lech", BAUFIRMA]}[r["art"]]
            aend.append({"key": r["key"], "name": r["name"], "firma": r["firma"], "art": r["art"], "orgs": sorted({x for x in orgs if x}),
                         "alt": {"a": o["a"], "b": o["b"]}, "neu": {"a": r["a"], "b": r["b"]}, "delta_h": round(d2 if r["art"] != "lieferung" else d, 1)})
    grund = f"neuer Soll-Terminplan Version {ver} ({quelle}) von {meta['von']}"
    for org in sorted({o for x in aend for o in x["orgs"]}):
        mine = [x for x in aend if org in x["orgs"]]
        text = "\n".join(f"• {x['name']}: bisher {_fmt(x['alt']['a'])}" + ("" if x["art"] == "lieferung" else f" – {_fmt(x['alt']['b'])}")
                         + f" → neu {_fmt(x['neu']['a'])}" + ("" if x["art"] == "lieferung" else f" – {_fmt(x['neu']['b'])}") for x in mine)
        _notify("termin", org, [], f"Neuer Terminplan: {len(mine)} Termin(e) für {org} geändert", f"{text}\nGrund: {grund}", mine)
    _notify("uebersicht", None, UEBERSICHT_PERMS, f"Soll-Terminplan Version {ver} veröffentlicht",
            f"{len(aend)} Termin(e) gegenüber Version {ver - 1} geändert. Quelle: {quelle}. Von: {meta['von']}.\n"
            f"Geplante Abnahme: {_fmt(plan['abnahme']['b'])}", aend)
    P.events.capture("ObjectEvent", "other", phase="bau", subjects=["building"], read_point="urn:terminplan",
                     summary=f"Soll-Terminplan Version {ver} veröffentlicht ({quelle}) – {len(aend)} Termine geändert",
                     extra={"typ": "terminplan", "version": ver, "quelle": quelle})
    STORE.audit(user, "terminplan:speichern", str(ver), {"quelle": quelle, "geaendert": len(aend)})
    # Prognose-Stand still neu setzen (die Firmen wurden eben schon informiert)
    P.db.set("tp_stand", {r["key"]: r["prog"] for r in berechnen()})
    return {"version": ver, "geaendert": len(aend)}


# ---------------- Upload (Excel, CSV, MS Project XML)
_KEYS_START = ("soll-start", "soll start", "sollstart", "start", "beginn", "anfang", "von", "anfangstermin")
_KEYS_ENDE = ("soll-ende", "soll ende", "sollende", "ende", "finish", "bis", "endtermin", "fertigstellung")


def _datum(v, start=True):
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        t = v
        if t.hour == 0 and t.minute == 0:
            t = t.replace(hour=W0 if start else W1)
        return t
    v = str(v).strip()
    for f, nur_tag in (("%Y-%m-%dT%H:%M:%S", 0), ("%Y-%m-%dT%H:%M", 0), ("%Y-%m-%d %H:%M:%S", 0), ("%Y-%m-%d %H:%M", 0),
                       ("%d.%m.%Y %H:%M", 0), ("%d.%m.%y %H:%M", 0), ("%Y-%m-%d", 1), ("%d.%m.%Y", 1), ("%d.%m.%y", 1)):
        try:
            t = datetime.strptime(v[:19] if "T" in v else v, f)
            return t.replace(hour=W0 if start else W1) if nur_tag else t
        except ValueError:
            continue
    v2 = re.sub(r"^[A-Za-zÄÖÜäöü]{2,3}\.?,?\s*", "", v)       # "Mo 12.04.27" / "Mo., 12.04.2027"
    return _datum(v2, start) if v2 != v else None


def _zuordnen(text):
    """Freitext (Gewerk + Vorgang) → Vorgangsschlüssel."""
    t = text.lower()
    if "abnahme" in t and not any(x in t for x in ("teilabnahme",)):
        return "abnahme"
    gew = None
    kand = [("mauerwerk", ("mauerwerk", "ziegel", "mauer"))]
    for G in GEWERKE:
        kand.append((G["key"], tuple({G["key"], G["kurz"].lower(), G["name"].lower()} | set(G["kurz"].lower().replace("/", " ").split()))))
    best = 0
    for k, words in kand:
        for w in words:
            if len(w) >= 3 and w in t and len(w) > best:
                gew, best = k, len(w)
    if not gew:
        return None
    if re.search(r"liefer|anliefer|transport|logistik", t):
        art = "lieferung"
    elif re.search(r"fertigung|produktion|vorfertig|herstell|werk\b|im werk|abbund", t):
        art = "fertigung"
    else:
        art = "montage"
    return f"{gew}:{art}"


def _spalte(kopf, namen, verbot=("prognose", "ist")):
    kopf = [str(h or "").strip().lower() for h in kopf]
    for n in namen:                                  # genaue Treffer zuerst ("soll-start"), dann enthalten
        for i, h in enumerate(kopf):
            if h == n:
                return i
    for n in namen:
        for i, h in enumerate(kopf):
            if n in h and not any(v in h for v in verbot):
                return i
    return None


def _tabelle_lesen(rows):
    kopf_i = next((i for i, r in enumerate(rows[:15]) if _spalte(r, _KEYS_START) is not None), None)
    if kopf_i is None:
        raise ValueError("Keine Kopfzeile mit Start/Beginn gefunden (erwartet z. B. „Soll-Start“ und „Soll-Ende“)")
    kopf = rows[kopf_i]
    c_key = _spalte(kopf, ("schlüssel", "schluessel", "key", "id"), ())
    c_a, c_b = _spalte(kopf, _KEYS_START), _spalte(kopf, _KEYS_ENDE)
    c_txt = [i for i, h in enumerate(kopf) if any(w in str(h or "").lower() for w in ("gewerk", "vorgang", "name", "aufgabe", "task", "bezeichnung", "art"))]
    out = []
    for n, r in enumerate(rows[kopf_i + 1:], kopf_i + 2):
        if not any(c not in (None, "") for c in r):
            continue
        g = lambda i: r[i] if i is not None and i < len(r) else None
        txt = " ".join(str(g(i)) for i in c_txt if g(i))
        key = str(g(c_key)).strip() if g(c_key) else None
        out.append({"zeile": n, "text": txt or key or "", "key": key, "a": _datum(g(c_a), True), "b": _datum(g(c_b), False)})
    return out


def _msproject(data):
    root = ET.fromstring(data)
    ns = {"p": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
    q = (lambda tag: f"p:{tag}") if ns else (lambda tag: tag)
    out = []
    for n, t in enumerate(root.iter(f"{{{ns['p']}}}Task" if ns else "Task"), 1):
        name = t.findtext(q("Name"), "", ns)
        if t.findtext(q("Summary"), "0", ns) == "1" or not name:
            continue
        out.append({"zeile": n, "text": name, "key": None, "a": _datum(t.findtext(q("Start"), "", ns), True),
                    "b": _datum(t.findtext(q("Finish"), "", ns), False)})
    return out


def upload_lesen(name, data):
    n = (name or "").lower()
    if n.endswith(".xml"):
        eintraege, fmt_ = _msproject(data), "MS Project XML"
    elif n.endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        ws = next((w for w in wb.worksheets if w.title.lower().startswith("termin")), wb.worksheets[0])
        eintraege, fmt_ = _tabelle_lesen([list(r) for r in ws.iter_rows(values_only=True)]), "Excel"
    elif n.endswith((".csv", ".txt")):
        try:
            txt = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt = data.decode("latin-1")
        dia = csv.Sniffer().sniff(txt[:4000], delimiters=";,\t") if txt.strip() else csv.excel
        eintraege, fmt_ = _tabelle_lesen(list(csv.reader(io.StringIO(txt), dia))), "CSV"
    else:
        raise ValueError("Bitte Excel (.xlsx), CSV oder MS Project XML (.xml) hochladen")
    keys = {v["key"]: v for v in _struktur()}
    entwurf = {k: dict(v) for k, v in _soll().items()}
    zugeordnet, offen = [], []
    for e in eintraege:
        k = e["key"] if e["key"] in keys else _zuordnen(e["text"])
        if not k or k not in keys:
            offen.append({"zeile": e["zeile"], "text": e["text"], "grund": "keinem Vorgang zuordenbar"})
            continue
        if not e["a"]:
            offen.append({"zeile": e["zeile"], "text": e["text"], "grund": "Start fehlt oder unlesbar"})
            continue
        b = e["b"] or e["a"]
        entwurf[k] = {"a": iso(e["a"]), "b": iso(e["a"] if k.endswith(":lieferung") else b)}
        zugeordnet.append({"zeile": e["zeile"], "text": e["text"], "key": k, "name": keys[k]["name"]})
    fehlend = [keys[k]["name"] for k in keys if k not in {z["key"] for z in zugeordnet}]
    return {"format": fmt_, "entwurf": entwurf, "zugeordnet": zugeordnet, "nicht_zugeordnet": offen, "aus_aktuellem_plan": fehlend}


# ---------------- Export (auch Vorlage für den Upload)
def _export_rows():
    prog = {r["key"]: r for r in berechnen()}
    out = []
    for v in _zeilen(_soll()):
        p = prog.get(v["key"]) or {}
        out.append([v["key"], v["gewerk_name"], ART_LABEL[v["art"]], v["firma"],
                    _naive(v["a"]) if v["a"] else None, _naive(v["b"]) if v["b"] else None, v["dauer_at"],
                    _naive(p["prog"]["a"]) if p else None, _naive(p["prog"]["b"]) if p else None,
                    round(p.get("verzug_h", 0) / AT, 2) if p else None, p.get("status")])
    return out


EXPORT_KOPF = ["Schlüssel", "Gewerk", "Vorgang", "Verantwortlich", "Soll-Start", "Soll-Ende", "Dauer (AT)",
               "Prognose-Start", "Prognose-Ende", "Abweichung (AT)", "Status"]


@router.get("/api/terminplan/soll")
def api_soll(user: User = Depends(require())):
    if not P.db.get("model_info"):
        return {"hat_modell": False}
    return {"hat_modell": True, "vorgaenge": _zeilen(_soll()), "meta": P.db.get("tp_meta") or {}, "param": _param(),
            "darf_bearbeiten": _darf_bearbeiten(user), "jetzt": iso(snap(P.clock.now())),
            "versionen": [{k: v[k] for k in ("version", "quelle", "von", "t")} for v in reversed(P.db.get("tp_versionen") or [])],
            "gewerke": [{"key": G["key"], "kurz": G["kurz"]} for G in _kette() if _vorhanden(G["key"])]}


@router.post("/api/terminplan/erzeugen")
async def api_erzeugen(request: Request, user: User = Depends(require())):
    """Automatischen Entwurf mit eigenen Parametern erzeugen (wird erst mit „Speichern“ gültig)."""
    b = await request.json()
    pa = _param()
    if b.get("baubeginn"):
        pa["baubeginn"] = iso(snap(b["baubeginn"]))
    for k, v in (b.get("dauer") or {}).items():
        if k in pa["dauer"]:
            pa["dauer"][k] = [max(0.1, float(x)) for x in v][:2]
    if b.get("transport_h") is not None:
        pa["transport_h"] = max(0.0, float(b["transport_h"]))
    if _darf_bearbeiten(user):
        P.db.set("tp_param", pa)
    e = generieren(pa)
    return {"entwurf": e, "vorgaenge": _zeilen(e), "param": pa}


@router.post("/api/terminplan/durchrechnen")
async def api_durchrechnen(request: Request, user: User = Depends(require())):
    b = await request.json()
    plan, fehler, geaendert = durchrechnen(b.get("entwurf") or {})
    if fehler:
        raise HTTPException(400, "; ".join(fehler[:6]))
    return {"entwurf": plan, "vorgaenge": _zeilen(plan), "geaendert": geaendert}


@router.post("/api/terminplan/speichern")
async def api_speichern(request: Request, user: User = Depends(require())):
    if not _darf_bearbeiten(user):
        raise HTTPException(403, "Den Soll-Terminplan ändern nur Bauleitung/GU, Objektüberwachung oder Admin")
    b = await request.json()
    plan, fehler = _pruefen(b.get("entwurf") or {})
    if fehler:
        raise HTTPException(400, "; ".join(fehler[:6]))
    if b.get("durchrechnen", True):
        plan, _, _ = durchrechnen(plan)
    return speichern(user, plan, (b.get("quelle") or "manuell angepasst")[:120])


@router.post("/api/terminplan/upload")
async def api_upload(file: UploadFile = File(...), user: User = Depends(require())):
    data = await file.read()
    if len(data) > 8_000_000:
        raise HTTPException(400, "Datei zu groß (max. 8 MB)")
    try:
        r = upload_lesen(file.filename, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Datei konnte nicht gelesen werden: {exc}")
    r["vorgaenge"] = _zeilen(r["entwurf"])
    r["datei"] = file.filename
    return r


@router.get("/api/terminplan/version/{nr}")
def api_version(nr: int, user: User = Depends(require())):
    v = next((x for x in P.db.get("tp_versionen") or [] if int(x["version"]) == nr), None)
    if not v:
        raise HTTPException(404, "Version unbekannt")
    return {"entwurf": v["soll"], "vorgaenge": _zeilen(v["soll"]), "meta": {k: v[k] for k in ("version", "quelle", "von", "t")}}


@router.get("/api/terminplan/export.xlsx")
def api_export_xlsx(user: User = Depends(require())):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Terminplan"
    ws.append(EXPORT_KOPF)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0F6E56")
    for r in _export_rows():
        ws.append(r)
    for col, w in zip("ABCDEFGHIJK", (22, 18, 12, 30, 17, 17, 10, 17, 17, 14, 11)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for i in (4, 5, 7, 8):
            row[i].number_format = "DD.MM.YYYY HH:MM"
    ws.freeze_panes = "A2"
    h = wb.create_sheet("Hinweise")
    for line in ("So passt du den Terminplan an:", "1. Nur die Spalten „Soll-Start“ und „Soll-Ende“ ändern (Datum + Uhrzeit, Arbeitszeit Mo–Fr 07–17 Uhr).",
                 "2. Den „Schlüssel“ nicht ändern – darüber wird jede Zeile zugeordnet. Ohne Schlüssel wird über Gewerk + Vorgang zugeordnet.",
                 "3. Lieferung = spätester Liefertermin (nur Start zählt).", "4. Datei in der Plattform unter Terminplan → Bearbeiten → „Plan hochladen“ wieder einlesen,",
                 "   prüfen und „Speichern & veröffentlichen“. Alle betroffenen Firmen werden automatisch benachrichtigt.",
                 "Prognose-Spalten werden beim Hochladen ignoriert."):
        h.append([line])
    h.column_dimensions["A"].width = 120
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="terminplan.xlsx"'})


@router.get("/api/terminplan/export.csv")
def api_export_csv(user: User = Depends(require())):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(EXPORT_KOPF)
    for r in _export_rows():
        w.writerow([x.strftime("%d.%m.%Y %H:%M") if isinstance(x, datetime) else ("" if x is None else str(x).replace(".", ",") if isinstance(x, float) else x) for x in r])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="terminplan.csv"'})
