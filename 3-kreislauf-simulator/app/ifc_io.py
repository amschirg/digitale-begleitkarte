"""IFC: Demo-Haus erzeugen, Upload lesen, Bauteile + Geometrie extrahieren, angereichert exportieren."""
import json
import uuid

import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.geom
import ifcopenshell.guid
import ifcopenshell.util.element as uel
import numpy as np

from app.kategorien import kategorie, KAT


def _stabile_guid(schluessel: str, vergeben: set) -> str:
    """Deterministische IFC-GlobalId (22 Zeichen) aus einem fachlichen Schlüssel."""
    import uuid
    n = 0
    while True:
        g = ifcopenshell.guid.compress(uuid.uuid5(uuid.NAMESPACE_URL, f"begleitkarte:{schluessel}:{n}").hex)
        if g not in vergeben:
            vergeben.add(g)
            return g
        n += 1




def _M(origin, xdir, ydir):
    m = np.eye(4)
    x = np.array(xdir, float); y = np.array(ydir, float); z = np.cross(x, y)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, y, z, origin
    return m


def _T(x, y, z):
    m = np.eye(4); m[:3, 3] = [x, y, z]; return m



def _base_file(name):
    f = api.run("project.create_file", version="IFC4")
    project = api.run("root.create_entity", f, ifc_class="IfcProject", name=name)
    units = [api.run("unit.add_si_unit", f, unit_type=t) for t in ("LENGTHUNIT", "AREAUNIT", "VOLUMEUNIT")]
    api.run("unit.assign_unit", f, units=units)
    model = api.run("context.add_context", f, context_type="Model")
    body = api.run("context.add_context", f, context_type="Model", context_identifier="Body",
                   target_view="MODEL_VIEW", parent=model)
    site = api.run("root.create_entity", f, ifc_class="IfcSite", name="Baugrundstück")
    bldg = api.run("root.create_entity", f, ifc_class="IfcBuilding", name="Demo-Haus")
    storey = api.run("root.create_entity", f, ifc_class="IfcBuildingStorey", name="EG")
    api.run("aggregate.assign_object", f, products=[site], relating_object=project)
    api.run("aggregate.assign_object", f, products=[bldg], relating_object=site)
    api.run("aggregate.assign_object", f, products=[storey], relating_object=bldg)
    for p in (site, bldg, storey):
        api.run("geometry.edit_object_placement", f, product=p, matrix=np.eye(4))
    return f, body, storey


def build_demo():
    """Kleines eingeschossiges Mauerwerkshaus 6,00 x 5,00 m, Wandhöhe 2,75 m."""
    f, body, storey = _base_file("Demo-Haus Digitale Begleitkarte")
    mat = api.run("material.add_material", f, name="Mauerwerk Planziegel", category="brick")
    T_out, T_in, H, LX, LY = 0.365, 0.175, 2.75, 6.0, 5.0
    inner_len = LY - 2 * T_out
    walls = [  # name, origin, xdir, ydir, length, thickness, openings (x0, w, z0, h)
        ("Außenwand Süd", (0, 0, 0), (1, 0, 0), (0, 1, 0), LX, T_out, [(0.875, 1.01, 0.0, 2.0), (3.625, 1.51, 0.75, 1.25)]),
        ("Außenwand Ost", (LX, T_out, 0), (0, 1, 0), (-1, 0, 0), inner_len, T_out, [(1.375, 1.51, 0.75, 1.25)]),
        ("Außenwand Nord", (LX, LY, 0), (-1, 0, 0), (0, -1, 0), LX, T_out, [(1.125, 1.26, 0.75, 1.25), (3.875, 1.26, 0.75, 1.25)]),
        ("Außenwand West", (0, LY - T_out, 0), (0, -1, 0), (1, 0, 0), inner_len, T_out, [(1.625, 1.01, 0.75, 1.25)]),
        ("Innenwand", (3.5, T_out, 0), (0, 1, 0), (-1, 0, 0), inner_len, T_in, [(2.375, 0.885, 0.0, 2.0)]),
    ]
    for name, o, xd, yd, L, t, ops in walls:
        w = api.run("root.create_entity", f, ifc_class="IfcWall", name=name, predefined_type="SOLIDWALL")
        rep = api.run("geometry.add_wall_representation", f, context=body, length=L, height=H, thickness=t)
        api.run("geometry.assign_representation", f, product=w, representation=rep)
        M = _M(o, xd, yd)
        api.run("geometry.edit_object_placement", f, product=w, matrix=M)
        api.run("spatial.assign_container", f, products=[w], relating_structure=storey)
        api.run("material.assign_material", f, products=[w], material=mat)
        for (x0, ow, z0, oh) in ops:
            op = api.run("root.create_entity", f, ifc_class="IfcOpeningElement", name=f"Öffnung {name}")
            orep = api.run("geometry.add_wall_representation", f, context=body, length=ow, height=oh,
                           thickness=t + 0.1, offset=-0.05)
            api.run("geometry.assign_representation", f, product=op, representation=orep)
            api.run("geometry.edit_object_placement", f, product=op, matrix=M @ _T(x0, 0, z0))
            api.run("feature.add_feature", f, feature=op, element=w)
    slab = api.run("root.create_entity", f, ifc_class="IfcSlab", name="Bodenplatte", predefined_type="BASESLAB")
    srep = api.run("geometry.add_slab_representation", f, context=body, depth=0.25,
                   polyline=[(-0.3, -0.3), (LX + 0.3, -0.3), (LX + 0.3, LY + 0.3), (-0.3, LY + 0.3)])
    api.run("geometry.assign_representation", f, product=slab, representation=srep)
    api.run("geometry.edit_object_placement", f, product=slab, matrix=_T(0, 0, -0.25))
    api.run("spatial.assign_container", f, products=[slab], relating_structure=storey)
    m_beton = api.run("material.add_material", f, name="Stahlbeton C25/30", category="concrete")
    api.run("material.assign_material", f, products=[slab], material=m_beton)
    _demo_gewerke(f, body, storey, walls, T_out, H, LX, LY)
    # dauerhafte IDs im Demo-Haus: jedes Objekt bekommt bei jedem Erzeugen dieselbe GlobalId
    vergeben = set()
    for ent in sorted(f.by_type("IfcRoot"), key=lambda x: x.id()):
        ent.GlobalId = _stabile_guid(f"demo|{ent.is_a()}|{ent.Name or ''}|{ent.id()}", vergeben)
    return f


def _demo_gewerke(f, body, storey, walls, T_out, H, LX, LY):
    """Weitere Gewerke im Demo-Haus: Fenster/Türen, Elementdecken, Fertigteilstufe, BSP-Dach, Dämmung, Putz, Stahl-Vordach,
    Glasdach/-brüstung, Holz-Pergola, Parkett, Einbauküche, TGA."""
    def place(product, rep, M, material=None):
        api.run("geometry.assign_representation", f, product=product, representation=rep)
        api.run("geometry.edit_object_placement", f, product=product, matrix=M)
        api.run("spatial.assign_container", f, products=[product], relating_structure=storey)
        if material is not None:
            api.run("material.assign_material", f, products=[product], material=material)

    def box(cls, name, L, T, Hh, M, material=None, ptype=None):
        el = api.run("root.create_entity", f, ifc_class=cls, name=name, predefined_type=ptype)
        rep = api.run("geometry.add_wall_representation", f, context=body, length=L, height=Hh, thickness=T)
        place(el, rep, M, material)
        return el

    def slab(cls, name, x0, y0, lx, ly, z, d, material, ptype):
        el = api.run("root.create_entity", f, ifc_class=cls, name=name, predefined_type=ptype)
        rep = api.run("geometry.add_slab_representation", f, context=body, depth=d, polyline=[(0, 0), (lx, 0), (lx, ly), (0, ly)])
        place(el, rep, _T(x0, y0, z), material)
        return el

    mat = {k: api.run("material.add_material", f, name=n, category=c) for k, n, c in (
        ("ft", "Stahlbeton-Fertigteil C30/37", "concrete"), ("bsp", "Brettsperrholz (CLT)", "wood"),
        ("fen", "Kunststoff/Glas", "glass"), ("pir", "PIR-Dämmung", "insulation"), ("putz", "Leichtputz", "plaster"),
        ("pe", "PE-Xa", "plastic"), ("st", "Stahl verzinkt", "steel"), ("s355", "Baustahl S355J2", "steel"),
        ("glas", "Verbundsicherheitsglas VSG", "glass"), ("bsh", "Brettschichtholz GL24h", "wood"), ("parkett", "Eiche Parkett", "wood"),
        ("moebel", "Spanplatte melaminbeschichtet", "wood"))}
    # Fenster und Türen in den Öffnungen (mittig in der Wanddicke)
    nf = nt = 0
    for name, o, xd, yd, L, t, ops in walls:
        M = _M(o, xd, yd)
        for (x0, ow, z0, oh) in ops:
            if z0 == 0:
                nt += 1
                tn = ("Haustür " if "Außen" in name else "Innentür ") + name.replace("Außenwand ", "")
                box("IfcDoor", tn, ow, 0.10, oh, M @ _T(x0, t / 2 - 0.05, z0), mat["fen"], "DOOR")
            else:
                nf += 1
                box("IfcWindow", f"Fenster {name.replace('Außenwand ', '')} {nf}", ow, 0.12, oh, M @ _T(x0, t / 2 - 0.06, z0), mat["fen"], "WINDOW")
    # Elementdecken (3 Platten) über EG
    for i in range(3):
        slab("IfcSlab", f"Elementdecke {i + 1}", i * LX / 3, 0, LX / 3, LY, H, 0.20, mat["ft"], "FLOOR")
    # Fertigteil-Blockstufe vor der Haustür
    box("IfcStair", "Fertigteil-Blockstufe Eingang", 1.40, 0.90, 0.17, _T(0.68, -0.92, -0.17), mat["ft"], "STRAIGHT_RUN_STAIR")
    # Brettsperrholz-Dach (2 Elemente) + Aufdachdämmung
    for i in range(2):
        slab("IfcSlab", f"BSP-Dachelement {i + 1}", -0.25, -0.25 + i * (LY + 0.5) / 2, LX + 0.5, (LY + 0.5) / 2, H + 0.20, 0.16, mat["bsp"], "ROOF")
    slab("IfcCovering", "Aufdachdämmung PIR 160", -0.25, -0.25, LX + 0.5, LY + 0.5, H + 0.36, 0.16, mat["pir"], "INSULATION")
    # Außenputz: Felder zwischen den Öffnungen (damit Fenster sichtbar bleiben)
    for name, o, xd, yd, L, t, ops in walls:
        if "Außen" not in name:
            continue
        M = _M(o, xd, yd)
        x_start, x_end = (0.0, L) if name.endswith(("Süd", "Nord")) else (-T_out, L + T_out)
        cuts = sorted([x_start, x_end] + [v for (x0, ow, _, _) in ops for v in (x0, x0 + ow)])
        nfeld = 0
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 0.05:
                continue
            op = next((op for op in ops if op[0] <= a + 1e-6 and op[0] + op[1] >= b - 1e-6), None)
            pieces = [(0.0, H)] if op is None else [(0.0, op[2]), (op[2] + op[3], H)]
            for z0, z1 in pieces:
                if z1 - z0 < 0.05:
                    continue
                nfeld += 1
                box("IfcCovering", f"Außenputz {name.replace('Außenwand ', '')} Feld {nfeld}", b - a, 0.02, z1 - z0,
                    M @ _T(a, -0.02, z0), mat["putz"], "CLADDING")
    # Stahlbau: Vordach über dem Eingang (2 Stützen HEA, 1 Träger IPE, Geländer), Glasbau: Glasdach + Glasbrüstung
    for i, x in enumerate((0.35, 2.35)):
        box("IfcColumn", f"Vordach-Stütze HEA 140 Nr. {i + 1}", 0.14, 0.14, 2.45, _T(x, -1.75, 0), mat["s355"], "COLUMN")
    box("IfcBeam", "Vordach-Träger IPE 200", 2.3, 0.10, 0.20, _T(0.3, -1.73, 2.45), mat["s355"], "BEAM")
    box("IfcPlate", "Glasdach Vordach VSG 2 × 8 mm", 2.4, 1.9, 0.02, _T(0.25, -1.85, 2.65), mat["glas"], "CURTAIN_PANEL")
    box("IfcRailing", "Treppengeländer Eingang", 0.9, 0.04, 1.0, _M((0.66, -0.92, 0.0), (0, 1, 0), (-1, 0, 0)), mat["st"], "HANDRAIL")
    box("IfcRailing", "Glasbrüstung Terrasse", 2.0, 0.02, 1.0, _T(3.4, LY + 1.4, 0.0), mat["glas"], "BALUSTRADE")
    # Holzbau: Pergola Terrasse (BSH-Stützen + Pfette)
    for i, x in enumerate((3.3, 5.3)):
        box("IfcColumn", f"Pergola-Stütze BSH 12/12 Nr. {i + 1}", 0.12, 0.12, 2.4, _T(x, LY + 1.5, 0), mat["bsh"], "COLUMN")
    box("IfcBeam", "Pergola-Pfette BSH 12/20", 2.3, 0.12, 0.20, _T(3.25, LY + 1.5, 2.4), mat["bsh"], "BEAM")
    # Ausbau: Parkett, Einbauküche
    slab("IfcCovering", "Bodenbelag Eiche Parkett", T_out, T_out, LX - 2 * T_out, LY - 2 * T_out, 0.0, 0.015, mat["parkett"], "FLOORING")
    box("IfcFurniture", "Einbauküche Zeile 2,40 m", 2.4, 0.60, 0.90, _T(T_out + 0.05, LY - T_out - 0.65, 0.015), mat["moebel"], None)
    # TGA: Trinkwasser, Abwasser, Lüftung
    box("IfcPipeSegment", "Trinkwasserleitung PE-Xa 20 Innenwand", 3.2, 0.04, 0.04, _M((3.45, 0.6, 0.35), (0, 1, 0), (-1, 0, 0)), mat["pe"], "RIGIDSEGMENT")
    box("IfcPipeSegment", "Abwasserleitung HT DN 100", 2.6, 0.11, 0.11, _M((1.0, 4.4, 0.02), (1, 0, 0), (0, 1, 0)), mat["pe"], "RIGIDSEGMENT")
    box("IfcDuctSegment", "Lüftungsleitung DN 125", 4.6, 0.13, 0.13, _M((0.7, 2.4, H - 0.2), (1, 0, 0), (0, 1, 0)), mat["st"], "RIGIDSEGMENT")


# ====================================================================== Auslesen
SKIP = {"IfcOpeningElement", "IfcSpace", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcAnnotation", "IfcGrid",
        "IfcVirtualElement", "IfcBuildingElementPart", "IfcProject"}


def _material(el):
    try:
        m = uel.get_material(el, should_skip_usage=True)
    except Exception:  # noqa: BLE001
        m = None
    if m is None:
        return ""
    if m.is_a("IfcMaterial"):
        return m.Name or ""
    names = []
    for attr in ("MaterialLayers", "MaterialConstituents", "MaterialProfiles", "Materials"):
        for x in getattr(m, attr, None) or []:
            mm = getattr(x, "Material", x)
            if mm is not None and getattr(mm, "Name", None):
                names.append(mm.Name)
    return " / ".join(dict.fromkeys(names))


def _volume(v, f):
    if len(f) == 0:
        return 0.0
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6.0)


def _psets(el, limit=12):
    out = {}
    try:
        for k, props in list(uel.get_psets(el).items())[:limit]:
            out[k] = {pk: pv for pk, pv in props.items() if pk != "id" and isinstance(pv, (str, int, float, bool))}
    except Exception:  # noqa: BLE001
        pass
    return out


def extrahieren(f, max_tris=600_000):
    """Liefert (bauteile, meshes). Ein Bauteil je IfcElement mit Geometrie."""
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    bauteile, meshes, tris = [], {}, 0
    nr = 0
    for p in f.by_type("IfcElement"):
        if p.is_a() in SKIP or p.Representation is None:
            continue
        try:
            sh = ifcopenshell.geom.create_shape(settings, p)
        except Exception:  # noqa: BLE001
            continue
        v = np.array(sh.geometry.verts, float).reshape(-1, 3)
        fa = np.array(sh.geometry.faces, int).reshape(-1, 3)
        if len(fa) == 0:
            continue
        tris += len(fa)
        if tris > max_tris:
            break
        nr += 1
        mat = _material(p)
        ptype = getattr(p, "PredefinedType", None) or ""
        kat = kategorie(p.is_a(), mat, p.Name or "", str(ptype))
        vol = _volume(v, fa)
        lo, hi = v.min(0), v.max(0)
        storey = uel.get_container(p)
        k = KAT[kat]
        bauteile.append(dict(
            id=f"BT-{nr:04d}", nr=nr, guid=p.GlobalId, ifc_klasse=p.is_a(), name=p.Name or p.is_a(),
            typ=str(ptype), material=mat or "unbekannt", kategorie=kat, geschoss=getattr(storey, "Name", "") or "",
            volumen_m3=round(vol, 4), masse_kg=round(vol * k["dichte"], 1),
            abmessungen_m=[round(float(x), 3) for x in (hi - lo)], z_min=round(float(lo[2]), 3),
            schwerpunkt=[round(float(x), 3) for x in v.mean(0)], ifc_psets=_psets(p),
        ))
        meshes[p.GlobalId] = dict(v=np.round(v, 4).ravel().tolist(), f=fa.ravel().tolist())
    return bauteile, meshes


def modell_info(f, quelle):
    proj = (f.by_type("IfcProject") or [None])[0]
    return dict(quelle=quelle, schema=f.schema, projekt=getattr(proj, "Name", "") or "",
                gebaeude=[b.Name for b in f.by_type("IfcBuilding")], geschosse=[s.Name for s in f.by_type("IfcBuildingStorey")])


# ====================================================================== Export mit Psets
def _ensure_owner(f):
    if f.schema != "IFC2X3":
        return
    import ifcopenshell.api.owner.settings as ows
    pao = (f.by_type("IfcPersonAndOrganization") or [None])[0]
    if pao is None:
        person = api.run("owner.add_person", f, identification="BK", family_name="Prototyp", given_name="Begleitkarte")
        org = api.run("owner.add_organisation", f, identification="BK", name="Begleitkarte-Prototyp")
        pao = api.run("owner.add_person_and_organisation", f, person=person, organisation=org)
    app = (f.by_type("IfcApplication") or [None])[0]
    if app is None:
        app = api.run("owner.add_application", f, application_full_name="Begleitkarte-Prototyp", application_identifier="BK")
    ows.get_user = lambda _f: pao
    ows.get_application = lambda _f: app


def _flach(d, prefix=""):
    out = {}
    for k, v in (d or {}).items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flach(v, key + "_"))
        elif isinstance(v, (list, tuple)):
            out[key] = json.dumps(v, ensure_ascii=False)[:250]
        elif isinstance(v, bool):
            out[key] = v
        elif isinstance(v, (int, float)):
            out[key] = float(v) if isinstance(v, float) else int(v)
        elif v is not None:
            out[key] = str(v)[:250]
    return out


VORHANDEN = {"eingebaut", "in_betrieb"}   # physisch im Gebäude


def export(pfad_in, pfad_out, bauteile_nach_guid, anzahl_ereignisse, nur_vorhanden=False, kopf=None):
    """Schreibt je Bauteil Property Sets zurück:
    BK_Kennzeichnung, BK_Lebenszyklus, BK_<Schritt> (Produktion, Logistik, Einbau, Betrieb, Rückbau, Wiederverwendung)."""
    f = ifcopenshell.open(str(pfad_in))
    _ensure_owner(f)
    n = 0
    entfernt = 0
    if nur_vorhanden:
        # Bautenstand: nur was zu diesem Zeitpunkt wirklich im Gebäude ist (noch nicht eingebaut / rückgebaut → raus)
        for guid, b in list(bauteile_nach_guid.items()):
            if b.get("phase") in VORHANDEN:
                continue
            try:
                el = f.by_guid(guid)
            except Exception:  # noqa: BLE001
                continue
            for rel in list(getattr(el, "HasOpenings", []) or []):
                try:
                    api.run("root.remove_product", f, product=rel.RelatedOpeningElement)
                except Exception:  # noqa: BLE001
                    pass
            api.run("root.remove_product", f, product=el)
            del bauteile_nach_guid[guid]
            entfernt += 1
    proj = (f.by_type("IfcProject") or [None])[0]
    if proj is not None and kopf:
        ps = api.run("pset.add_pset", f, product=proj, name="BK_Exportstand") if not uel.get_pset(proj, "BK_Exportstand") else f.by_id(uel.get_pset(proj, "BK_Exportstand")["id"])
        api.run("pset.edit_pset", f, pset=ps, properties={k: v for k, v in _flach(dict(kopf, entfernte_bauteile=entfernt)).items() if v not in ("", None)})
    for guid, b in bauteile_nach_guid.items():
        try:
            el = f.by_guid(guid)
        except Exception:  # noqa: BLE001
            continue
        sets = {
            "BK_Kennzeichnung": _flach(b.get("kennung")),
            "BK_Lebenszyklus": _flach(dict(BauteilID=b["id"], Kategorie=b["kategorie"], Phase=b.get("phase", ""),
                                                Status=b.get("status", ""), Zustand_Prozent=b.get("zustand", 100),
                                                Lebenszyklus=b.get("lebenszyklus", 1), Masse_kg=b.get("masse_kg", 0),
                                                Ereignisse=anzahl_ereignisse.get(b["id"], 0),
                                                Nachfolger=b.get("nachfolger") or "")),
        }
        for schritt, daten in (b.get("daten") or {}).items():
            sets[f"BK_{schritt.capitalize()}"] = _flach(daten)
        for name, props in sets.items():
            props = {k: v for k, v in props.items() if v not in ("", None)}
            if not props:
                continue
            ps = uel.get_pset(el, name)
            pset = f.by_id(ps["id"]) if ps else api.run("pset.add_pset", f, product=el, name=name)
            api.run("pset.edit_pset", f, pset=pset, properties=props)
        n += 1
    f.write(str(pfad_out))
    return n
