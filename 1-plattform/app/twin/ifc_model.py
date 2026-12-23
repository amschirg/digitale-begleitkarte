"""Digitaler Zwilling: IFC-Modell erzeugen / laden, Wände in Ziegel zerlegen, Status als Psets zurückschreiben.

Ablauf
1. Demo-Haus erzeugen ODER eigene IFC-Datei laden
2. Gerade Mauerwerkswände (IfcWall) erkennen und in Steine zerlegen
   -> je Stein ein IfcBuildingElementPart (über IfcRelAggregates an der Wand),
      je Öffnung ein IfcBeam (LINTEL) als Sturz
3. Während Bau/Betrieb/Rückbau ändern sich die Daten in der Datenbank;
   beim Export werden sie als Property Sets an die IFC-Elemente geschrieben.
"""
import json
import time
from pathlib import Path

import ifcopenshell
import ifcopenshell.api as api
import ifcopenshell.geom
import ifcopenshell.guid
import ifcopenshell.util.element as uel
import ifcopenshell.util.placement as upl
import ifcopenshell.util.unit as uun
import numpy as np

from app.core import ids
from app.sim import catalog
from app.twin.layout import WallSpec, decompose

NON_MASONRY = ("beton", "concrete", "stb", "stahlbeton", "gips", "gypsum", "drywall", "trockenbau", "holz",
               "timber", "wood", "glas", "glass", "stahl", "steel", "metall", "metal", "dämm", "insulation", "stud",
               "plaster", "putz", "air", "luft", "cavity", "membrane", "folie", "partition", "board", "tile", "fliese", "render")
# eindeutige Hinweise auf Mauerwerk (haben Vorrang, z. B. „Concrete Masonry Units“, „Brick, Common“, „Blockwork“)
MASONRY = ("masonry", "mauerwerk", "brick", "ziegel", "blockwork", "block", "cmu", "klinker", "kalksand", "porenbeton",
           "poroton", "planstein", "hlz", "vormauer", "verblend")
MIN_LEAF = 0.07   # dünnste Mauerwerksschale, die zerlegt wird (m)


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


def _mas(txt: str):
    t = (txt or "").lower()
    if any(k in t for k in MASONRY):
        return True
    return not any(k in t for k in NON_MASONRY)


def _M(origin, xdir, ydir):
    m = np.eye(4)
    x = np.array(xdir, float); y = np.array(ydir, float); z = np.cross(x, y)
    m[:3, 0], m[:3, 1], m[:3, 2], m[:3, 3] = x, y, z, origin
    return m


def _T(x, y, z):
    m = np.eye(4); m[:3, 3] = [x, y, z]; return m


def ensure_owner(f):
    """IFC2X3 verlangt eine OwnerHistory an jedem Objekt – Benutzer/Anwendung für den Prototyp anlegen."""
    import ifcopenshell.api.owner.settings as ows
    if f.schema != "IFC2X3":
        return
    pao = (f.by_type("IfcPersonAndOrganization") or [None])[0]
    if pao is None:
        person = api.run("owner.add_person", f, identification="BK", family_name="Prototyp", given_name="Begleitkarte")
        org = api.run("owner.add_organisation", f, identification="BK", name="Begleitkarte-Prototyp")
        pao = api.run("owner.add_person_and_organisation", f, person=person, organisation=org)
    app = (f.by_type("IfcApplication") or [None])[0]
    if app is None:
        app = api.run("owner.add_application", f, application_full_name="Begleitkarte-Prototyp",
                      application_identifier="BK-Prototyp")
    ows.get_user = lambda _f: pao
    ows.get_application = lambda _f: app


class TwinModel:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.path = data_dir / "zwilling.ifc"
        self.f = None
        self.source = None
        self.info = {}
        self.context_meshes = []

    # ================================================================ Erzeugen / Laden
    def _base_file(self, name):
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

    def build_demo(self):
        """Kleines eingeschossiges Mauerwerkshaus 6,00 x 5,00 m, Wandhöhe 2,75 m."""
        f, body, storey = self._base_file("Demo-Haus Digitale Begleitkarte")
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
        self._demo_gewerke(f, body, storey, walls, T_out, H, LX, LY)
        # dauerhafte IDs im Demo-Haus: jedes Objekt bekommt bei jedem Erzeugen dieselbe GlobalId
        vergeben = set()
        for ent in sorted(f.by_type("IfcRoot"), key=lambda x: x.id()):
            ent.GlobalId = _stabile_guid(f"demo|{ent.is_a()}|{ent.Name or ''}|{ent.id()}", vergeben)
        self.f = f
        self.source = "demo"

    def _demo_gewerke(self, f, body, storey, walls, T_out, H, LX, LY):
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

    def load_upload(self, path: Path, name: str | None = None):
        self.f = ifcopenshell.open(str(path))
        ensure_owner(self.f)
        self.source = name or path.name

    # ================================================================ Zerlegen
    def _material_text(self, wall):
        txt = (wall.Name or "") + " " + (wall.ObjectType or "")
        mat = uel.get_material(wall, should_skip_usage=True)
        if mat is not None:
            for attr in ("Name", "Category"):
                txt += " " + str(getattr(mat, attr, "") or "")
            for sub in ("MaterialLayers", "MaterialConstituents", "Materials"):
                for m in getattr(mat, sub, None) or []:
                    mm = getattr(m, "Material", m)
                    txt += " " + str(getattr(mm, "Name", "") or "") + " " + str(getattr(mm, "Category", "") or "")
        return txt

    def _layers(self, wall, scale):
        """Schichtaufbau (Revit/ArchiCAD-Wandtypen): [(Name, Dicke m)], Richtung (+1/-1), Versatz m – oder None."""
        mat = uel.get_material(wall)
        if mat is None:
            return None
        sense, off, ls = 1, None, mat
        if mat.is_a("IfcMaterialLayerSetUsage"):
            sense = -1 if str(mat.DirectionSense) == "NEGATIVE" else 1
            off = float(mat.OffsetFromReferenceLine or 0) * scale
            ls = mat.ForLayerSet
        if not ls.is_a("IfcMaterialLayerSet") or not ls.MaterialLayers:
            return None
        out = []
        for l in ls.MaterialLayers:
            m = l.Material
            name = " ".join(str(x or "") for x in (getattr(l, "Name", None), getattr(m, "Name", None), getattr(m, "Category", None))).strip()
            out.append((name or "Schicht", float(l.LayerThickness or 0) * scale))
        return out, sense, off

    def _is_masonry(self, wall) -> bool:
        return _mas(self._material_text(wall))

    def _leaves(self, wall, scale, lo, hi, swapped):
        """Mauerwerksschalen der Wand als (Name, y0, y1) im lokalen System. Einschalig: ganze Dicke.
        Mehrschalig (z. B. Revit „CW 102-50-100p“ = Verblender + Luftschicht/Dämmung + Hintermauerung): jede Mauerwerksschicht."""
        info = self._layers(wall, scale)
        if not info or len(info[0]) < 2:
            return [("", lo[1], hi[1])] if self._is_masonry(wall) else []
        layers, sense, off = info
        mas = [i for i, (n, d) in enumerate(layers) if d >= MIN_LEAF and any(k in n.lower() for k in MASONRY)]
        if not mas:
            return []
        total = sum(d for _, d in layers)
        # Lage der Schichten: aus Referenzlinie + Richtung, sonst (oder wenn unplausibel) von der Wandseite lo aus gestapelt
        pos = []
        if off is not None and not swapped:
            y = off
            for _, d in layers:
                a, b = (y, y + d) if sense > 0 else (y - d, y)
                pos.append((a, b))
                y = y + d if sense > 0 else y - d
            if min(a for a, _ in pos) < lo[1] - 0.03 or max(b for _, b in pos) > hi[1] + 0.03:
                pos = []
        if not pos:
            k = (hi[1] - lo[1]) / total if total > 0 else 1
            y = lo[1]
            for _, d in layers:
                pos.append((y, y + d * k))
                y += d * k
        return [(layers[i][0], pos[i][0], pos[i][1]) for i in mas]

    def wall_specs(self):
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        scale = uun.calculate_unit_scale(self.f)
        specs, skipped = [], []
        for wall in self.f.by_type("IfcWall"):
            if any(r.is_a("IfcRelAggregates") and r.RelatedObjects and
                   any(o.is_a("IfcBuildingElementPart") for o in r.RelatedObjects) for r in wall.IsDecomposedBy or []):
                pass  # bereits zerlegt (Neustart) -> trotzdem Spezifikation berechnen
            info = self._layers(wall, scale)
            if not (self._is_masonry(wall) or (info and any(any(k in n.lower() for k in MASONRY) for n, d in info[0]))):
                skipped.append((wall, "kein Mauerwerk → Bauteil der Gewerke (Trockenbau/Beton)"))
                continue
            try:
                shape = ifcopenshell.geom.create_shape(settings, wall)
            except Exception:
                skipped.append((wall, "Geometrie nicht lesbar"))
                continue
            M = np.array(upl.get_local_placement(wall.ObjectPlacement), float)
            M[:3, 3] *= scale
            V = np.array(shape.geometry.verts, float).reshape(-1, 3)
            Minv = np.linalg.inv(M)
            loc = (Minv @ np.c_[V, np.ones(len(V))].T).T[:, :3]
            lo, hi = loc.min(0), loc.max(0)
            ext = hi - lo
            swapped = False
            if ext[1] > ext[0]:             # Wandachse liegt entlang lokal y -> Achsen tauschen
                swapped = True
                R = _M((0, 0, 0), (0, 1, 0), (-1, 0, 0))
                M = M @ R
                loc = (np.linalg.inv(R) @ np.c_[loc, np.ones(len(loc))].T).T[:, :3]
                lo, hi = loc.min(0), loc.max(0)
                ext = hi - lo
            t = ext[1]
            if not (MIN_LEAF <= t <= 0.8) or ext[0] < 0.3 or ext[2] < 0.3:
                skipped.append((wall, f"Abmessungen ungeeignet (Dicke {t:.2f} m)"))
                continue
            # gekrümmte / schräge Wände grob ausschließen: Volumen des Netzes ~ Boxvolumen?
            openings = []
            for rel in wall.HasOpenings or []:
                op = rel.RelatedOpeningElement
                try:
                    os_ = ifcopenshell.geom.create_shape(settings, op)
                except Exception:
                    continue
                OV = np.array(os_.geometry.verts, float).reshape(-1, 3)
                ol = (np.linalg.inv(M) @ np.c_[OV, np.ones(len(OV))].T).T[:, :3]
                a, b = ol.min(0), ol.max(0)
                if b[0] - a[0] > 0.1 and b[2] - a[2] > 0.1:
                    openings.append((max(a[0], lo[0]), min(b[0], hi[0]), max(a[2], lo[2]), min(b[2], hi[2])))
            container = uel.get_container(wall)
            leaves = self._leaves(wall, scale, lo, hi, swapped)
            if not leaves:
                skipped.append((wall, "keine Mauerwerksschicht ≥ 7 cm im Schichtaufbau"))
                continue
            for i, (lname, a, b) in enumerate(leaves):
                nm = (wall.Name or wall.GlobalId) + (f" · Schale {i + 1} ({lname[:28]}, {(b - a) * 100:.1f} cm)" if len(leaves) > 1 else "")
                specs.append(WallSpec(guid=wall.GlobalId, name=nm, storey=getattr(container, "Name", "") or "",
                                      matrix=M, x0=lo[0], x1=hi[0], y0=a, y1=b, z0=lo[2], z1=hi[2], openings=openings))
        return specs, skipped

    def plan_elements(self):
        """Verlegeplan: Liste aller Einzelbauteile inkl. Produkt (GTIN), Abschnitt und Reihenfolge."""
        specs, skipped = self.wall_specs()
        storeys = sorted({round(float(s.matrix[2, 3] + s.z0), 1) for s in specs})
        elements, products = [], {}
        for s in specs:
            items, n_courses = decompose(s)
            st_idx = storeys.index(round(float(s.matrix[2, 3] + s.z0), 1))
            half = max(1, n_courses // 2)
            for it in items:
                l, t, h = it["dims"]
                p = catalog.product_for(it["kind"], t, h, l)
                products[p["gtin"]] = p
                section = st_idx * 2 + (0 if it["course"] < half else 1)
                elements.append(dict(kind=it["kind"], gtin=p["gtin"], wall=s.guid, wall_name=s.name, storey=s.storey,
                                     section=section, course=it["course"], x=it["x"], dims=it["dims"], cut=it["cut"],
                                     matrix=it["matrix"]))
        elements.sort(key=lambda e: (e["section"], e["course"], e["wall_name"], e["x"]))
        for i, e in enumerate(elements):
            e["seq"] = i
        self.info = dict(source=self.source, walls=len({s.guid for s in specs}), schalen=len(specs), skipped=[(w.Name or w.GlobalId, why) for w, why in skipped],
                         storeys=len(storeys))
        return elements, products, specs

    # ================================================================ Steine ins IFC schreiben
    def add_parts(self, elements, products):
        f = self.f
        body = next((c for c in f.by_type("IfcGeometricRepresentationSubContext") if c.ContextIdentifier == "Body"), None)
        if body is None:
            parent = f.by_type("IfcGeometricRepresentationContext")[0]
            body = api.run("context.add_context", f, context_type="Model", context_identifier="Body",
                           target_view="MODEL_VIEW", parent=parent)
        ensure_owner(f)
        ifc4 = f.schema != "IFC2X3"           # IFC2X3 kennt keinen IfcBuildingElementPartType
        mat = api.run("material.add_material", f, name="Ziegel", category="brick") if ifc4 else \
            api.run("material.add_material", f, name="Ziegel")
        types = {}
        vergeben = set()
        for g, p in products.items():
            if not ifc4:
                types[g] = (None, p)
                continue
            cls = "IfcBeamType" if p["kind"] == "sturz" else "IfcBuildingElementPartType"
            ptype = "LINTEL" if p["kind"] == "sturz" else "USERDEFINED"
            ty = api.run("root.create_entity", f, ifc_class=cls, name=p["name"], predefined_type=ptype)
            if cls == "IfcBuildingElementPartType":
                ty.ElementType = "Ziegel"
            l, t, h = p["dims"]
            rep = api.run("geometry.add_wall_representation", f, context=body, length=l, height=h, thickness=t)
            api.run("geometry.assign_representation", f, product=ty, representation=rep)
            api.run("material.assign_material", f, products=[ty], material=mat)
            pset = api.run("pset.add_pset", f, product=ty, name="BK_Produkt")
            api.run("pset.edit_pset", f, pset=pset, properties={"GTIN": g, "DigitalLink": ids.dl_gtin(g),
                                                                 **{k: str(v) for k, v in p["declared"].items()}})
            types[g] = (ty, p)
        walls = {w.GlobalId: w for w in f.by_type("IfcWall")}
        by_wall, by_type_full = {}, {}
        for e in elements:
            ty, p = types[e["gtin"]]
            cls = "IfcBeam" if e["kind"] == "sturz" else "IfcBuildingElementPart"
            ptype = ("LINTEL" if cls == "IfcBeam" else "USERDEFINED") if ifc4 else None
            el = api.run("root.create_entity", f, ifc_class=cls,
                         name=f'{"Sturz" if e["kind"] == "sturz" else "Ziegel"} {e["wall_name"]} S{e["course"] + 1:02d}-{e["seq"]:04d}',
                         predefined_type=ptype)
            el.ObjectType = "Sturz" if cls == "IfcBeam" else "Ziegel"
            # dauerhafte ID: aus Wand-GUID, Schale, Schicht und Lage abgeleitet – dasselbe IFC ergibt dieselben IDs
            # (der QR-Code eines Steins bleibt beim erneuten Laden/Aktualisieren des Modells gleich)
            el.GlobalId = _stabile_guid(f"stein|{e['wall']}|{e['wall_name']}|{e['course']}|{round(float(e['x']), 3)}|{e['kind']}", vergeben)
            e["guid"] = el.GlobalId
            api.run("geometry.edit_object_placement", f, product=el, matrix=e["matrix"])
            full = ifc4 and e["kind"] != "sturz" and not e["cut"] and abs(e["dims"][2] - p["dims"][2]) < 1e-3
            if not ifc4:
                l, t, h = e["dims"]
                rep = api.run("geometry.add_wall_representation", f, context=body, length=l, height=h, thickness=t)
                api.run("geometry.assign_representation", f, product=el, representation=rep)
                api.run("material.assign_material", f, products=[el], material=mat)
            elif full:
                by_type_full.setdefault(e["gtin"], []).append(el)
            else:
                l, t, h = e["dims"]
                rep = api.run("geometry.add_wall_representation", f, context=body, length=l, height=h, thickness=t)
                api.run("geometry.assign_representation", f, product=el, representation=rep)
                api.run("type.assign_type", f, related_objects=[el], relating_type=ty, should_map_representations=False)
            by_wall.setdefault(e["wall"], []).append(el)
        for g, els in by_type_full.items():
            api.run("type.assign_type", f, related_objects=els, relating_type=types[g][0])
        for wg, els in by_wall.items():
            api.run("aggregate.assign_object", f, products=els, relating_object=walls[wg])
        self.f.write(str(self.path))

    # ================================================================ Kontextgeometrie für den Viewer
    def compute_context(self, decomposed_walls: set, part_guids: set = frozenset(), max_tris=500_000):
        settings = ifcopenshell.geom.settings()
        settings.set("use-world-coords", True)
        out, tris = [], 0
        skip = {"IfcOpeningElement", "IfcSpace", "IfcBuildingElementPart", "IfcSite", "IfcAnnotation", "IfcGrid"}
        for p in self.f.by_type("IfcProduct"):
            if p.is_a() in skip or p.Representation is None or p.GlobalId in decomposed_walls or p.GlobalId in part_guids:
                continue
            try:
                sh = ifcopenshell.geom.create_shape(settings, p)
            except Exception:
                continue
            v = np.round(np.array(sh.geometry.verts, float), 4)
            fa = np.array(sh.geometry.faces, int)
            tris += len(fa) // 3
            if tris > max_tris:
                break
            out.append(dict(guid=p.GlobalId, cls=p.is_a(), name=p.Name or "", v=v.tolist(), f=fa.tolist()))
        self.context_meshes = out
        (self.data_dir / "kontext.json").write_text(json.dumps(out))
        return out

    def load_saved(self):
        if self.path.exists():
            self.f = ifcopenshell.open(str(self.path))
            kp = self.data_dir / "kontext.json"
            self.context_meshes = json.loads(kp.read_text()) if kp.exists() else []
            return True
        return False

    # ================================================================ Export mit Psets
    def export(self, db, out_path: Path) -> Path:
        f = self.f
        by_guid = {}
        for cls in ("IfcBuildingElementPart", "IfcBeam"):
            for el in f.by_type(cls):
                by_guid[el.GlobalId] = el
        t0 = time.time()
        for r in db.q("SELECT * FROM elements"):
            el = by_guid.get(r["guid"])
            if el is None:
                try:
                    el = f.by_guid(r["guid"])
                except Exception:  # noqa: BLE001
                    continue
            lot = db.one("SELECT * FROM lots WHERE lot_key=?", (r["lot_key"],)) if r["lot_key"] else None
            pose = json.loads(r["pose"]) if r["pose"] else None
            props = {
                "DigitaleBegleitkarte": ids.dl_element(r["guid"]),
                "Status": r["status"] or "",
                "GTIN": r["gtin"] or "",
                "Charge": lot["lot"] if lot else "",
                "Charge_DigitalLink": ids.dl_lot(lot["gtin"], lot["lot"]) if lot else "",
                "Palette_SSCC": r["sscc"] or "",
                "Moertel_Charge": r["mortar_lot"] or "",
                "Roboter": r["robot"] or "",
                "Verlegezeit": r["installed_at"] or "",
                "IstPose": json.dumps(pose) if pose else "",
                "Abweichung_mm": float(r["deviation"]) if r["deviation"] is not None else 0.0,
                "Pruefung": r["verified"] or "",
                "Zuschnitt": bool(r["cut"]),
                "Rueckbau_Verwertung": r["disposition"] or "",
            }
            if r["section"] is not None:
                props.update(Abschnitt=int(r["section"]), Schicht=int(r["course"] or 0) + 1)
            else:
                props.update(Gewerk=(r["wall"] or "")[3:])
            pset = uel.get_pset(el, "BK_Begleitkarte")
            if pset:
                api.run("pset.edit_pset", f, pset=f.by_id(pset["id"]), properties=props)
            else:
                ps = api.run("pset.add_pset", f, product=el, name="BK_Begleitkarte")
                api.run("pset.edit_pset", f, pset=ps, properties=props)
        f.write(str(out_path))
        print(f"[ifc] Export {out_path.name} in {time.time() - t0:.1f}s")
        return out_path
