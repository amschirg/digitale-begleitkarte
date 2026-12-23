"""v4: Vorleistungen simulieren.

Wer sich als späteres Gewerk, Objektüberwachung, Bauherr usw. anmeldet, findet ohne die Vorgänger kein Projekt vor,
an dem er arbeiten kann. Dieses Modul bringt das Projekt *stellvertretend* bis zum Einstiegspunkt der angemeldeten Rolle:

- Einstiegspunkte (Ziele) sind aus dem Bauablauf abgeleitet: Schritte 1–4 und die Gewerke-Reihenfolge aus dem Katalog ("nach").
- Jede Rolle darf nur bis zu ihrem eigenen Einstieg simulieren – ihre eigenen Schritte bleiben gesperrt (Prüfung im Server).
- Alles, was so entsteht, läuft unter dem Akteur „Simulation – stellvertretend für <Firma>“ und ist mit
  ``simuliert: true`` gekennzeichnet (Begleitkarte, Bautagebuch, Audit). Die Nachweiskette bleibt ehrlich.
- Im Echtbetrieb (oder wenn in den Einstellungen abgeschaltet) gibt es keine Simulation, sondern nur „Warte auf …“.
"""
import traceback

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import ROLES, STORE, User, require
from app.gewerke.catalog import BY_KEY, GEWERKE

router = APIRouter()
P = None
_err = None

BASIS = ["bedarf", "produktion", "versand", "anlieferung", "logistik", "gw:beton", "bau"]
SCHRITT_LABEL = {"bedarf": "Bedarf ermitteln", "produktion": "Ziegel produzieren", "versand": "Versand",
                 "anlieferung": "Anlieferung & Warenannahme", "logistik": "Lager & Bereitstellung",
                 "bau": "Mauerwerk bauen (Roboter R1/R2)", "abnahme": "Abnahme"}
# Wer den Schritt normalerweise ausführt (Organisationstyp → erste Firma dieses Typs)
SCHRITT_ORG = {"bedarf": "hersteller", "produktion": "hersteller", "versand": "spedition", "anlieferung": "bauunternehmen",
               "logistik": "bauunternehmen", "bau": "roboterbetreiber", "abnahme": "eigentuemer"}
# Höchster Einstieg je Rolle (Rang der Ziele siehe ziele()); None = Rolle beginnt selbst (nichts zu simulieren)
ROLLE_ZIEL = {"werk": None, "spedition": "versand", "polier": "versand", "roboter": "logistik", "pruefer": "bau",
              "objektueberwachung": "gewerke", "bauherr": "gewerke", "fm": "abnahme", "rueckbau": "abnahme"}
ROLLE_EMPF = {"objektueberwachung": "bau"}       # sinnvoller Standard-Einstieg (Bau läuft – Gewerke noch offen)


def init(platform, err):
    global P, _err
    P, _err = platform, err


# ------------------------------------------------------------------ Ziele
def _huelle(g):
    """Alle Vorgänger eines Gewerks (transitiv), inkl. "mauerwerk"."""
    out, stack = set(), list(BY_KEY[g]["nach"])
    while stack:
        v = stack.pop()
        if v in out:
            continue
        out.add(v)
        if v != "mauerwerk":
            stack += BY_KEY[v]["nach"]
    return out


def _schritte_vor(g):
    h = _huelle(g)
    s = list(BASIS) if "mauerwerk" in h else []
    for G in GEWERKE:                                   # Katalogreihenfolge = Bauablauf
        k = f"gw:{G['key']}"
        if G["key"] in h and k not in s:
            s.append(k)
    return s


def ziele():
    alle_gw = list(BASIS) + [f"gw:{G['key']}" for G in GEWERKE if f"gw:{G['key']}" not in BASIS]
    z = [{"key": "versand", "label": "Ziegel produziert und versandt", "rang": 1, "schritte": BASIS[:3]},
         {"key": "logistik", "label": "Ziegel angeliefert und auf der Baustelle bereitgestellt", "rang": 2, "schritte": BASIS[:5]},
         {"key": "bau", "label": "Rohbau Mauerwerk fertig (inkl. Bodenplatte/Beton)", "rang": 3, "schritte": list(BASIS)}]
    for G in GEWERKE:
        s = _schritte_vor(G["key"])
        if s:
            z.append({"key": f"vor:{G['key']}", "gewerk": G["key"], "rang": 4, "schritte": s,
                      "label": f"Vorleistungen für {G['kurz']} fertig"})
    z.append({"key": "gewerke", "label": "Alle Gewerke montiert und geprüft (bereit zur Abnahme)", "rang": 5, "schritte": alle_gw})
    z.append({"key": "abnahme", "label": "Abnahme erfolgt (Gebäude im Betrieb)", "rang": 6, "schritte": alle_gw + ["abnahme"]})
    return z


def _eigenes_gewerk(user):
    org = user.get("org")
    return next((G["key"] for G in GEWERKE if org and org in (G["montage_firma"], G.get("werk"))), None)


def _max_rang(user):
    if user.can("simulation"):
        return 99
    role = user["role"]
    if role == "gewerk":
        return 3
    k = ROLLE_ZIEL.get(role)
    return next((z["rang"] for z in ziele() if z["key"] == k), 0) if k else 0


def erlaubt(user, z):
    if user.can("simulation"):
        return True
    if user["role"] == "gewerk":
        g = _eigenes_gewerk(user)
        return z["rang"] <= 3 or (g is not None and z["key"] == f"vor:{g}")
    return z["rang"] <= _max_rang(user)


def empfehlung(user):
    if user.can("simulation"):
        return None
    if user["role"] == "gewerk":
        g = _eigenes_gewerk(user)
        return f"vor:{g}" if g and _schritte_vor(g) else ("bau" if not g else None)
    return ROLLE_EMPF.get(user["role"]) or ROLLE_ZIEL.get(user["role"])


# ------------------------------------------------------------------ Stand
def _erledigt(schritt):
    done = P.db.get("phases_done") or []
    if schritt.startswith("gw:"):
        return P.gewerke.stand(schritt[3:])["stufe"] in ("geprueft", "keine Bauteile")
    return schritt in done


def _org(typ):
    r = STORE.one("SELECT name FROM orgs WHERE type=? ORDER BY id LIMIT 1", (typ,))
    return r["name"] if r else typ


def _firma(schritt):
    if schritt.startswith("gw:"):
        return BY_KEY[schritt[3:]]["montage_firma"]
    return _org(SCHRITT_ORG.get(schritt, "bauunternehmen"))


def _label(schritt):
    if schritt.startswith("gw:"):
        return f"{BY_KEY[schritt[3:]]['kurz']} fertigen, liefern, montieren, prüfen"
    return SCHRITT_LABEL.get(schritt, schritt)


def aktiv():
    return P.mode() != "live" and bool(STORE.setting("vorleistung_sim", True))


def uebersicht(user):
    zs = []
    for z in ziele():
        offen = [s for s in z["schritte"] if not _erledigt(s)]
        zs.append({**{k: z[k] for k in ("key", "label", "rang")}, "erreicht": not offen, "erlaubt": erlaubt(user, z),
                   "offen": [{"schritt": s, "label": _label(s), "firma": _firma(s)} for s in offen]})
    emp = empfehlung(user)
    return {"aktiv": aktiv(), "modus": P.mode(), "eingeschaltet": bool(STORE.setting("vorleistung_sim", True)),
            "rolle": ROLES[user["role"]]["label"], "eigenes_gewerk": _eigenes_gewerk(user) if user["role"] == "gewerk" else None,
            "empfohlen": emp, "ziele": zs, "busy": P.busy, "hat_modell": bool(P.db.get("model_info"))}


def ausfuehren(user, key):
    if not aktiv():
        raise RuntimeError("Vorleistungen werden nur im Simulationsmodus (und wenn in den Einstellungen erlaubt) simuliert. "
                           "Im Echtbetrieb führen die zuständigen Firmen ihre Schritte selbst aus.")
    z = next((x for x in ziele() if x["key"] == key), None)
    if not z:
        raise ValueError("Unbekannter Einstiegspunkt")
    if not erlaubt(user, z):
        raise PermissionError("Deine Rolle darf nur bis zu ihrem eigenen Einstieg simulieren – deine eigenen Schritte führst du selbst aus.")
    offen = [s for s in z["schritte"] if not _erledigt(s)]
    if not offen:
        raise RuntimeError("Dieser Stand ist bereits erreicht.")
    wer = f"{user.get('name')} ({user.get('org')})"
    A = P._steps()

    def work(pr):
        old_speed, P.speed = P.speed, 0          # Nachholen ohne Wartezeiten
        try:
            for n, s in enumerate(offen, 1):
                if P._stop:
                    return
                if _erledigt(s):
                    continue
                firma = _firma(s)
                P.events.set_actor({"name": f"Simulation – stellvertretend für {firma}", "org": firma,
                                    "rolle": "Simulation (Vorleistung)", "quelle": "vorleistung", "simuliert": True,
                                    "angefordert_von": wer})
                pr((n - 1) / len(offen), f"{_label(s)} – stellvertretend für {firma}")
                if s.startswith("gw:"):
                    g = s[3:]
                    fehlt = P.gewerke.voraussetzungen(g)
                    if fehlt:
                        raise RuntimeError(f"{BY_KEY[g]['kurz']}: Voraussetzungen fehlen ({', '.join(fehlt)})")
                    P.gewerke.komplett(g, pr, P.stopped)
                else:
                    A[s](pr)
                for h in P.after_run_hooks:
                    try:
                        h()
                    except Exception:  # noqa: BLE001
                        traceback.print_exc()
        finally:
            P.speed = old_speed

    P.run(f"Vorleistungen simulieren: {z['label']}", work,
          {"name": "Simulation", "org": None, "rolle": "Simulation (Vorleistung)", "quelle": "vorleistung", "simuliert": True,
           "angefordert_von": wer})
    STORE.audit(user, "vorleistungen:simulieren", key, {"schritte": offen})
    return {"ok": True, "schritte": offen}


# ------------------------------------------------------------------ API
@router.get("/api/vorleistungen")
def api_uebersicht(user: User = Depends(require())):
    return uebersicht(user)


@router.post("/api/vorleistungen/simulieren")
async def api_simulieren(request: Request, user: User = Depends(require())):
    b = await request.json()
    try:
        return ausfuehren(user, b.get("ziel", ""))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    except Exception as exc:  # noqa: BLE001
        _err(exc)


@router.post("/api/vorleistungen/einstellung")
async def api_einstellung(request: Request, user: User = Depends(require("admin"))):
    b = await request.json()
    STORE.set_setting("vorleistung_sim", bool(b.get("an")))
    STORE.audit(user, "einstellung:vorleistung_sim", "", {"an": bool(b.get("an"))})
    return {"ok": True}
