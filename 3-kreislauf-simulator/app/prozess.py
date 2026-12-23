"""Prozessdaten aus der Produktion je Bauteilart – mit Messkurven und Soll-Bereich.

Ziegel: Ofenkurve (Brenntemperatur über Zeit)   Beton: Festigkeitsentwicklung bis 28 Tage
Holz: Trocknungskurve (Holzfeuchte)              Stahl: Schichtdickenmessung entlang des Bauteils
Fenster/Glas/Dämmung/Putz/…: Einzelwerte          Werte sind plausible Simulationsannahmen, keine Normwerte.
"""
import math


def _r(x, n=1):
    return round(x, n)


def ziegel(rng):
    tmax = rng.gauss(1015, 18)
    if rng.random() < 0.07:                      # gelegentlich Unterbrand
        tmax = rng.uniform(930, 965)
    aufheiz, halte, abkuehl = rng.uniform(18, 22), rng.uniform(5, 7), rng.uniform(26, 32)
    xs, ys, t = [], [], 0.0
    while t <= aufheiz + halte + abkuehl + 0.01:
        if t < aufheiz:
            y = 20 + (tmax - 20) * (t / aufheiz) ** 1.25
        elif t < aufheiz + halte:
            y = tmax + rng.gauss(0, 3)
        else:
            y = 20 + (tmax - 20) * math.exp(-3.2 * (t - aufheiz - halte) / abkuehl)
        xs.append(_r(t)); ys.append(_r(y, 0)); t += 1.5
    ok = 980 <= tmax <= 1060 and halte >= 5
    return dict(art="ofenkurve", titel="Ofenkurve (Brand)", ok=ok,
                werte={"Brenntemperatur max. °C": _r(tmax, 0), "Haltezeit h": _r(halte), "Brenndauer gesamt h": _r(aufheiz + halte + abkuehl),
                       "Soll Brenntemperatur °C": "980–1060"},
                kurz=f"Brand {tmax:.0f} °C {'ok' if ok else 'Unterbrand'}",
                kurve=dict(x=xs, y=ys, xlabel="Zeit [h]", ylabel="Temperatur [°C]", band=[980, 1060], band_label="Soll-Brenntemperatur"),
                hinweis=None if ok else "Unterbrand: Festigkeit/Frostbeständigkeit prüfen", energie_faktor=_r(tmax / 1000 * (aufheiz + halte + abkuehl) / 54, 3))


def beton(rng, klasse):
    ziel = {"C30/37": 37, "C25/30": 30}.get(klasse, 37)
    f28 = ziel * rng.gauss(1.12, 0.06)
    if rng.random() < 0.06:
        f28 = ziel * rng.uniform(0.9, 0.99)
    frisch = rng.gauss(18, 3)
    xs = [0, 1, 2, 3, 5, 7, 10, 14, 21, 28]
    ys = [_r(f28 * (1 - math.exp(-0.32 * d)) / (1 - math.exp(-0.32 * 28)) if d else 0, 1) for d in xs]
    ok = f28 >= ziel
    return dict(art="festigkeit", titel="Festigkeitsentwicklung (Würfeldruck)", ok=ok,
                werte={"Festigkeit 28 d N/mm²": _r(f28), "Soll (charakt.) N/mm²": ziel, "Frischbetontemperatur °C": _r(frisch),
                       "Nachbehandlung": f"{rng.choice([3, 5, 7])} Tage feucht"},
                kurz=f"{f28:.1f} N/mm² {'ok' if ok else 'zu gering'}",
                kurve=dict(x=xs, y=ys, xlabel="Alter [Tage]", ylabel="Druckfestigkeit [N/mm²]", linie=ziel, linie_label=f"Soll {klasse}"),
                hinweis=None if ok else "Festigkeit unter Soll – Bauteil nachprüfen", energie_faktor=1.0)


def holz(rng):
    end = rng.gauss(11, 1.2)
    if rng.random() < 0.06:
        end = rng.uniform(15.5, 18)
    start = rng.uniform(55, 80)
    xs = list(range(0, 15))
    ys = [_r(end + (start - end) * math.exp(-0.38 * d), 1) for d in xs]
    ok = end <= 15
    return dict(art="trocknung", titel="Trocknungskurve (Holzfeuchte)", ok=ok,
                werte={"Holzfeuchte Ende %": _r(end), "Soll max. %": 15, "Trocknungsdauer Tage": 14},
                kurz=f"Feuchte {end:.1f} % {'ok' if ok else 'zu feucht'}",
                kurve=dict(x=xs, y=ys, xlabel="Trocknung [Tage]", ylabel="Holzfeuchte [%]", band=[8, 15], band_label="Soll-Bereich"),
                hinweis=None if ok else "Holzfeuchte zu hoch – Schwind-/Pilzrisiko", energie_faktor=1.0)


def stahl(rng, laenge):
    n = 12
    xs = [_r(laenge * i / (n - 1), 2) for i in range(n)]
    mittel = rng.gauss(135, 6)
    ys = [_r(rng.gauss(mittel, 7), 0) for _ in xs]
    if rng.random() < 0.08:
        ys[rng.randrange(n)] = _r(rng.uniform(95, 115), 0)
    ok = min(ys) >= 120
    return dict(art="schichtdicke", titel="Korrosionsschutz – Schichtdicke", ok=ok,
                werte={"Schichtdicke Mittel µm": _r(sum(ys) / len(ys), 0), "Minimum µm": min(ys), "Soll min. µm": 120},
                kurz=f"Schicht min. {min(ys):.0f} µm {'ok' if ok else 'zu dünn'}",
                kurve=dict(x=xs, y=ys, xlabel="Messpunkt entlang Bauteil [m]", ylabel="Schichtdicke [µm]", linie=120, linie_label="Soll min.", punkte=True),
                hinweis=None if ok else "Schichtdicke stellenweise zu gering – nachbeschichten", energie_faktor=1.0)


def einzelwerte(kat, rng):
    if kat == "Fenster/Türen":
        u = rng.gauss(0.9, 0.05); ok = u <= 1.0
        return dict(art="werte", titel="Werksprüfung", ok=ok, werte={"Uw W/m²K": _r(u, 2), "Soll max.": 1.0, "Luftdichtheit": "Klasse 4"},
                    kurz=f"Uw {u:.2f} {'ok' if ok else 'zu hoch'}", kurve=None, hinweis=None if ok else "Uw über Soll", energie_faktor=1.0)
    if kat == "Dämmung":
        lam = rng.gauss(0.022, 0.001); ok = lam <= 0.024
        return dict(art="werte", titel="Werksprüfung", ok=ok, werte={"λ W/mK": _r(lam, 4), "Soll max.": 0.024, "Rohdichte kg/m³": _r(rng.gauss(32, 1.5))},
                    kurz=f"λ {lam:.3f} {'ok' if ok else 'zu hoch'}", kurve=None, hinweis=None, energie_faktor=1.0)
    if kat == "Glasbau":
        return dict(art="werte", titel="Werksprüfung", ok=True, werte={"Aufbau": "VSG 2 × 8 mm", "Kugelfallprüfung": "bestanden", "Randverbund": "ok"},
                    kurz="VSG geprüft ok", kurve=None, hinweis=None, energie_faktor=1.0)
    return dict(art="werte", titel="Werksprüfung", ok=True, werte={"Sichtprüfung": "ok", "Maßhaltigkeit": f"±{rng.choice([1, 2, 3])} mm"},
                kurz="Werkprüfung ok", kurve=None, hinweis=None, energie_faktor=1.0)


def erzeugen(b, rng):
    kat = b["kategorie"]
    if kat == "Mauerwerk":
        return ziegel(rng)
    if kat in ("Betonfertigteil", "Ortbeton"):
        return beton(rng, "C30/37" if kat == "Betonfertigteil" else "C25/30")
    if kat == "Holzbau":
        return holz(rng)
    if kat == "Stahlbau":
        return stahl(rng, max(b.get("abmessungen_m") or [2]))
    return einzelwerte(kat, rng)
