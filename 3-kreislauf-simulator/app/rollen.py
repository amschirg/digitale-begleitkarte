"""Wer scannt was in welcher Phase? Rollen, Leserechte je Datenbereich und mögliche Aktionen."""
from app import sim

ROLLEN = {
    "hersteller": dict(titel="Hersteller / Werk", icon="🏭"),
    "logistik": dict(titel="Logistik / Spedition", icon="🚚"),
    "bauleitung": dict(titel="Bauleitung / GU", icon="📋"),
    "monteur": dict(titel="Monteur (Gewerk)", icon="🔧"),
    "bauherr": dict(titel="Bauherr / Eigentümer", icon="🏠"),
    "fm": dict(titel="Facility Management", icon="🛠"),
    "rueckbau": dict(titel="Rückbauunternehmen", icon="🏗"),
    "pruefer": dict(titel="Prüfstelle / Bauteilbörse", icon="🔍"),
    "gast": dict(titel="Öffentlichkeit / Gast", icon="👤"),
}
BEREICHE = [("stamm", "Stammdaten"), ("plan", "Plan / Bedarf"), ("produktion", "Produktion"), ("logistik", "Logistik"),
            ("einbau", "Einbau & Übergabe"), ("betrieb", "Betrieb"), ("rueckbau", "Rückbau"), ("wiederverwendung", "Wiederverwendung"),
            ("lebenslauf", "Lebenslauf (Ereignisse)")]
# Leserechte: Bereich → Rollen
LESEN = {
    "stamm": set(ROLLEN),
    "plan": {"hersteller", "logistik", "bauleitung", "monteur"},
    "produktion": {"hersteller", "bauleitung", "monteur", "bauherr", "fm", "rueckbau", "pruefer"},
    "logistik": {"hersteller", "logistik", "bauleitung", "monteur"},
    "einbau": {"bauleitung", "monteur", "bauherr", "fm", "rueckbau", "pruefer"},
    "betrieb": {"bauherr", "fm", "rueckbau", "pruefer"},
    "rueckbau": {"bauherr", "rueckbau", "pruefer"},
    "wiederverwendung": {"bauherr", "rueckbau", "pruefer", "gast"},
    "lebenslauf": {"bauleitung", "bauherr", "fm", "rueckbau", "pruefer"},
}
# interne Felder, die nur bestimmte Rollen sehen
INTERN = {"produktion.prozess": {"hersteller", "bauleitung", "pruefer", "rueckbau", "fm"}, "produktion.auftrag": {"hersteller"}, "produktion.dauer_h": {"hersteller"}, "logistik.co2_transport_kg": {"logistik", "bauherr"},
          "einbau.abweichung_mm": {"bauleitung", "monteur", "pruefer"}}
GAST_STAMM = {"name", "kategorie", "material"}
# Aktionen je Rolle und Phase (Schritt, in dem gescannt wird)
AKTIONEN = {
    ("hersteller", "produktion"): ["Werkprüfung erfassen", "Kennzeichnung anbringen", "Leistungserklärung hochladen"],
    ("logistik", "logistik"): ["Verladen bestätigen", "Lieferschein / SSCC zuordnen"],
    ("bauleitung", "logistik"): ["Wareneingang buchen", "Lagerplatz zuweisen", "Mangel bei Anlieferung melden"],
    ("monteur", "einbau"): ["Einbau melden (Position bestätigen)", "Abweichung erfassen"],
    ("bauleitung", "einbau"): ["Abnahme", "Übergabe / Gebäudepass freigeben"],
    ("bauherr", "einbau"): ["Übergabe annehmen"],
    ("fm", "betrieb"): ["Wartung erfassen", "Schaden melden", "Austausch beauftragen"],
    ("bauherr", "betrieb"): ["Wartungsplan ansehen"],
    ("rueckbau", "rueckbau"): ["Zustand bewerten", "Schadstoffprüfung", "Verwertung festlegen"],
    ("pruefer", "rueckbau"): ["Bauteil für Börse vormerken"],
    ("pruefer", "wiederverwendung"): ["Requalifizierung erfassen", "Neues Projekt zuordnen"],
}


def phase_zu_schritt(stand):
    """Stand nach Schritt n → in welcher Phase wird gescannt (der nächste Schritt; nach 6 = Wiederverwendung)."""
    return sim.SCHRITTE[min(stand, len(sim.SCHRITTE) - 1)][0] if stand > 0 else "produktion"


def ansicht(b, rolle, stand, online, variante, ereignisse):
    from app import kennzeichnung as kz
    phase = sim.SCHRITTE[stand - 1][0] if stand > 0 else None
    k = b.get("kennung") or {}
    out = dict(rolle=rolle, rolle_titel=ROLLEN[rolle]["titel"], icon=ROLLEN[rolle]["icon"], stand=stand,
               phase=phase, phase_titel=sim.TITEL.get(phase, "Planung (noch nichts produziert)"),
               kennung=k.get("code"), version=k.get("version"), online=online, bereiche=[], aktionen=[], hinweise=[])
    if not k:
        out["hinweise"].append("Noch keine Kennzeichnung – das Bauteil wird erst in der Produktion gekennzeichnet. Es gibt nichts zu scannen.")
        return out
    if variante in ("punktcode", "punktoffline") and rolle == "gast":
        out["hinweise"].append("Der Aufdruck ist nur mit Lesestift lesbar – ein Gast mit Smartphone sieht nichts.")
        return out
    if variante in ("punktcode", "punktoffline"):
        out["hinweise"].append("Gelesen mit Lesestift (Aufdruck) – die Zone bestimmt, welcher Bereich zuerst angezeigt wird.")
    offline_felder = None
    if not online:
        if variante == "punktoffline" and k.get("offline"):
            offline_felder = dict(k["offline"])
            out["hinweise"].append("Offline: Angezeigt wird nur, was im Punktraster selbst steht (%d Zonen, %d Byte)." % (len(k.get("zonen_gedruckt") or []), k.get("bytes", 0)))
        elif variante == "dynamisch" and "#" in (k.get("url") or ""):
            offline_felder = kz.dekodieren(k["url"].split("#", 1)[1])
            out["hinweise"].append("Offline: Angezeigt wird nur, was im Etikett selbst steht (Version %s)." % k.get("version"))
        else:
            out["hinweise"].append("Offline: Der Code enthält nur die Kennung – ohne Datenbank keine weiteren Informationen.")
    daten = b.get("daten") or {}
    for key, titel in BEREICHE:
        if key == "stamm":
            felder = {x: b.get(x) for x in ("id", "name", "kategorie", "material", "masse_kg", "abmessungen_m")}
            if rolle == "gast":
                felder = {x: v for x, v in felder.items() if x in GAST_STAMM}
        elif key == "plan":
            felder = dict(b.get("plan") or {})
        elif key == "lebenslauf":
            felder = {f"{e['zeit'][:10]} {e['typ']}": e["daten"].get("text", "")[:90] for e in ereignisse if e["schritt_idx"] <= stand}
        else:
            felder = dict(daten.get(key) or {})
            if isinstance(felder.get("prozess"), dict):   # Prozessdaten kompakt (Kurve nur in der Bauteilakte)
                pr = felder.pop("prozess")
                felder.pop("prozess_kurz", None)
                felder["prozess"] = pr.get("kurz") + ("" if pr.get("ok") else " ⚠")
        if not felder:
            continue
        erlaubt = rolle in LESEN[key]
        if erlaubt:
            felder = {f: v for f, v in felder.items() if rolle in INTERN.get(f"{key}.{f}", {rolle})}
        grund = None if erlaubt else "keine Leserechte für diese Rolle"
        if erlaubt and offline_felder is not None:
            karte = {"stamm": {"id": "id", "name": "name", "kategorie": "kategorie", "material": "material", "masse_kg": "masse_kg"},
                     "produktion": {"werk": "werk", "charge": "charge", "datum": "pd", "co2_kg": "co2", "prozess": "pk",
                                    "pruefung": "pr", "leistungserklaerung": "dop"},
                     "logistik": {"lieferschein": "ls"},
                     "einbau": {"datum": "eb", "gewerk": "gew", "verbindung": "vb"},
                     "betrieb": {"zustand": "zst", "letzte_wartung": "lw", "schaeden": "sch"},
                     "rueckbau": {"verwertung": "vw"}}.get(key, {})
            felder = {f: offline_felder.get(c) for f, c in karte.items() if offline_felder.get(c) is not None}
            if key == "stamm" and rolle == "gast":
                felder = {f: v for f, v in felder.items() if f in GAST_STAMM}
            if not felder:
                erlaubt, grund = False, "nicht im Etikett enthalten (nur online)"
        elif erlaubt and not online:
            erlaubt, grund = False, "nur online abrufbar"
        out["bereiche"].append(dict(key=key, titel=titel, sichtbar=erlaubt, grund=grund, felder=felder if erlaubt else {}))
    scan_phase = sim.SCHRITTE[stand][0] if stand < len(sim.SCHRITTE) else "wiederverwendung"
    out["scan_phase"] = scan_phase
    out["aktionen"] = AKTIONEN.get((rolle, scan_phase), []) + AKTIONEN.get((rolle, phase), []) if phase else AKTIONEN.get((rolle, scan_phase), [])
    out["aktionen"] = list(dict.fromkeys(out["aktionen"]))
    return out


def matrix():
    return dict(rollen=[dict(k=k, **v) for k, v in ROLLEN.items()], bereiche=[dict(k=k, titel=t) for k, t in BEREICHE],
                lesen={k: sorted(v) for k, v in LESEN.items()})
