"""Data Hall 1 (MDC-2026-014) - coordinated MEP model, dc_model hall_seed000_d000.

Builds the coordination background (access floor, columns, 128 racks, 18 in-row
and 4 perimeter CRAHs, 6 PDUs, cold-aisle containment roofs and end doors,
79 sprinkler heads) from the seven-sheet drawing set and routes the three
services CT-1 (telecom tray), BW-1 (busway) and CHW-1 (chilled water) as
straight axis-aligned segments.  Writes one IFC4 file (mm units) to sys.argv[1].

All data read off the drawings is baked in below as literals.
Routing: all three services run in the access-floor plenum (A-301 note 3,
A-602 note 1: under-floor pathway zone slab -900 .. -55), each on its own tier:
    CHW-1  insulated OD 168.3 (M-101 note 4), centre -145.85 (top -61.7)
    CT-1   683 W x 127 H tray, z -400 .. -273
    BW-1   128 W x 147 H busway, z -860 .. -713 (313 mm below the tray: TIA-942 300 mm)
No service enters the clear height (0..+2600), the sprinkler standoff, the
PDU dedicated space (+1959..+3759) or a column.
"""
import os
import sys
import math
import hashlib
import uuid

import ifcopenshell
import ifcopenshell.guid

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "model.ifc")

# ----------------------------------------------------------------------------
# Drawing data (A-101, A-301, A-601, A-602, M-101, E-101, F-101)
# ----------------------------------------------------------------------------
ROOM_X, ROOM_Y = 27000.0, 21000.0          # A-101 overall dims
SOFFIT = 3600.0                            # A-301
DEFLECTOR = 3575.0                         # A-602 (governs over A-301 25.4)
SLAB_TOP = -900.0                          # A-301
PANEL = 35.0                               # A-301 / A-602 floor panel
CLEAR_HEIGHT = 2600.0                      # A-301 / TIA-942
STANDOFF = 460.0                           # F-101 / A-602
CAB_DEPTH, CAB_H = 1200.0, 2000.0          # A-601
ROW_X0 = 1800.0                            # A-601 first tile column D
ROWS = {  # tag: (centreline y, front faces, bay sequence, cross-aisle width)
    "A": (3000.0, "SOUTH", "4C1 CU 3C1 N1 3C1 CU CA 6C1 SP CU 5C1", 1600.0),
    "B": (6000.0, "NORTH", "4C1 CU 5C1 2N1 CU CA 7C1 SP CU 5C1", 1400.0),
    "C": (8400.0, "SOUTH", "3C1 CU 6C1 2X600 CU CA N1 4C1 CU SP C1 2X600 3C1", 1800.0),
    "D": (11400.0, "NORTH", "4C1 CU 3C1 2N1 2C1 CU CA 7C1 SP CU 5C1", 1400.0),
    "E": (13800.0, "SOUTH", "4C1 CU 5C1 N1 C1 CU CA 6C1 SP CU 5C1", 1600.0),
    "F": (16800.0, "NORTH", "4C1 CU 5C1 2X600 CU CA 2N1 5C1 SP X600 CU 4C1", 1800.0),
}
ROW_QTY = {"A": 22, "B": 23, "C": 18, "D": 23, "E": 22, "F": 20}
ROW_XEAST = {"A": 19200.0, "B": 19800.0, "C": 19400.0, "D": 19800.0, "E": 19200.0, "F": 20200.0}
BAY_W = {"C1": 600.0, "N1": 800.0, "CU": 600.0, "SP": 600.0, "X600": 600.0}
PERIM_CRAH = [("CRAH-01", "B01", 600.0), ("CRAH-02", "P01", 9000.0),
              ("CRAH-03", "AC01", 16800.0), ("CRAH-04", "AQ01", 25200.0)]   # 1200 x 900, y 0..900, faces N
PDUS = [  # name, tile, x_sw, y_s, y_n, row served
    ("PDU-01", "AJ05", 21000.0, 2400.0, 3213.0, "A"),
    ("PDU-02", "AK10", 21600.0, 5787.0, 6600.0, "B"),
    ("PDU-03", "AJ14", 21200.0, 7800.0, 8613.0, "C"),
    ("PDU-04", "AK19", 21600.0, 11187.0, 12000.0, "D"),
    ("PDU-05", "AJ23", 21000.0, 13200.0, 14013.0, "E"),
    ("PDU-06", "AK28", 22000.0, 16587.0, 17400.0, "F"),
]
PDU_W, PDU_H, PDU_DED = 762.0, 1959.0, 1800.0
COL_X, COL_Y, COL_SIZE = (8400.0, 16800.0, 25200.0), (8400.0, 16800.0), 600.0
# containment (A-101 / A-301 / A-602)
CAC = {"CAC-BC": (6500.0, 7900.0, 7200.0), "CAC-DE": (11900.0, 13300.0, 12600.0)}
ROOF_SEGS = [(1800.0, 10200.0), (11400.0, 19800.0)]
ROOF_Z0, ROOF_T = 2000.0, 55.5
DOOR_T, DOOR_H = 60.0, 2055.5
AISLE_CLEAR = 1200.0
# sprinklers (F-101)
HEAD_INAISLE_X = (2284.0, 4748.0, 7214.0, 9683.0, 11882.0, 14348.0, 16814.0, 19282.0)
HEAD_INAISLE_Z = 1890.0
RELOCATED = {(16500.0, 16500.0): (16440.0, 16510.0), (25500.0, 16500.0): (25500.0, 16440.0)}
# services
ENTRY = (0.0, 9900.0)
TRAY_W, TRAY_H = 683.0, 127.0
BUS_W, BUS_H = 128.0, 147.0
CHW_OD = 168.3                               # jacketed OD (M-101 note 4)
TIER = {  # bottom, top of each service's clash solid (under-floor zone -899..-56)
    "CHW-1": (-145.85 - CHW_OD / 2, -145.85 + CHW_OD / 2),
    "CT-1": (-400.0, -400.0 + TRAY_H),
    "BW-1": (-860.0, -860.0 + BUS_H),
}
COVER = 0.812                                # served fraction targeted (task 80 %, check 81 %)

# ----------------------------------------------------------------------------
# IFC helpers
# ----------------------------------------------------------------------------
f = ifcopenshell.file(schema="IFC4")


def gid(key):
    return ifcopenshell.guid.compress(uuid.UUID(hashlib.md5(key.encode()).hexdigest()).hex)


def pt3(x, y, z):
    return f.createIfcCartesianPoint((float(x), float(y), float(z)))


def dirn(v):
    return f.createIfcDirection(tuple(float(a) for a in v))


Z_UP = dirn((0, 0, 1))


def ax3(x, y, z, axis=None, ref=None):
    return f.createIfcAxis2Placement3D(pt3(x, y, z), dirn(axis) if axis else None,
                                       dirn(ref) if ref else None)


ORIGIN2 = f.createIfcAxis2Placement2D(f.createIfcCartesianPoint((0.0, 0.0)), None)

project = f.createIfcProject(gid("project"), None, "MDC-2026-014 Meridian Data Center Phase 1")
mm = f.createIfcSIUnit(None, "LENGTHUNIT", "MILLI", "METRE")
m2 = f.createIfcSIUnit(None, "AREAUNIT", None, "SQUARE_METRE")
m3 = f.createIfcSIUnit(None, "VOLUMEUNIT", None, "CUBIC_METRE")
rad = f.createIfcSIUnit(None, "PLANEANGLEUNIT", None, "RADIAN")
project.UnitsInContext = f.createIfcUnitAssignment([mm, m2, m3, rad])
ctx = f.createIfcGeometricRepresentationContext(None, "Model", 3, 1.0e-5, ax3(0, 0, 0), None)
body = f.createIfcGeometricRepresentationSubContext("Body", "Model", None, None, None, None, ctx,
                                                    None, "MODEL_VIEW", None)
project.RepresentationContexts = [ctx]

site_pl = f.createIfcLocalPlacement(None, ax3(0, 0, 0))
site = f.createIfcSite(gid("site"), None, "Site", None, None, site_pl, None, None, "ELEMENT",
                       None, None, None, None, None)
bldg_pl = f.createIfcLocalPlacement(site_pl, ax3(0, 0, 0))
bldg = f.createIfcBuilding(gid("building"), None, "Meridian Data Center", None, None, bldg_pl,
                           None, None, "ELEMENT", None, None, None)
st_pl = f.createIfcLocalPlacement(bldg_pl, ax3(0, 0, 0))
storey = f.createIfcBuildingStorey(gid("storey"), None, "Data Hall 1", None, None, st_pl, None,
                                   None, "ELEMENT", 0.0)
f.createIfcRelAggregates(gid("agg-p"), None, None, None, project, [site])
f.createIfcRelAggregates(gid("agg-s"), None, None, None, site, [bldg])
f.createIfcRelAggregates(gid("agg-b"), None, None, None, bldg, [storey])

ELEMENTS = []
PSETS = []   # (element, pset name, {prop: value})


def shape(items):
    rep = f.createIfcShapeRepresentation(body, "Body", "SweptSolid", items)
    return f.createIfcProductDefinitionShape(None, None, [rep])


def rect_solid(dx, dy, dz):
    prof = f.createIfcRectangleProfileDef("AREA", None, ORIGIN2, float(dx), float(dy))
    return f.createIfcExtrudedAreaSolid(prof, ax3(0, 0, 0), Z_UP, float(dz))


def add(cls, key, name, x0, x1, y0, y1, z0, z1, objtype=None, ptype=None, facing=None,
        tag=None, desc=None):
    """Box element.  Placement origin = footprint centre at z0; facing NORTH = local
    axes equal to world, SOUTH = rotated 180 deg about Z through the footprint centre."""
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    ref = (-1, 0, 0) if facing == "SOUTH" else (1, 0, 0)
    pl = f.createIfcLocalPlacement(st_pl, ax3(cx, cy, z0, (0, 0, 1), ref))
    sol = rect_solid(x1 - x0, y1 - y0, z1 - z0)
    kw = dict(GlobalId=gid(key), Name=name, ObjectPlacement=pl, Representation=shape([sol]))
    if objtype:
        kw["ObjectType"] = objtype
    if ptype:
        kw["PredefinedType"] = ptype
    if tag:
        kw["Tag"] = tag
    if desc:
        kw["Description"] = desc
    e = f.create_entity(cls, **kw)
    ELEMENTS.append(e)
    return e


# ----------------------------------------------------------------------------
# Background
# ----------------------------------------------------------------------------
add("IfcSlab", "floor", "Access floor", 0, ROOM_X, 0, ROOM_Y, -PANEL, 0.0, ptype="FLOOR",
    desc="600 tile raised access floor, 35 panel, top at FF +-0")
for cx in COL_X:
    for cy in COL_Y:
        n = "COL-%d-%d" % (cx, cy)
        add("IfcColumn", n, n, cx - COL_SIZE / 2, cx + COL_SIZE / 2, cy - COL_SIZE / 2,
            cy + COL_SIZE / 2, 0.0, SOFFIT, ptype="COLUMN")

ROW_DATA = {}
n_racks = 0
for r, (yc, face, seq, caw) in ROWS.items():
    x = ROW_X0
    num_rack, num_crah = 0, 0
    crahs = []
    for term in seq.split():
        k = 1
        t = term
        if term[0].isdigit() and term[1:] in BAY_W:
            k, t = int(term[0]), term[1:]
        for _ in range(k):
            if t == "CA":
                w = caw
            else:
                w = BAY_W[t]
            if t in ("C1", "N1"):
                num_rack += 1
                nm = "RACK-%s%02d" % (r, num_rack)
                e = add("IfcFurniture", nm, nm, x, x + w, yc - CAB_DEPTH / 2, yc + CAB_DEPTH / 2, 0.0,
                        CAB_H, objtype="Rack", ptype="USERDEFINED", facing=face, tag=t)
                PSETS.append((e, "Pset_DCM_Rack", {"Row": r, "CabinetType": t, "FrontFaces": face,
                                                    "Width": w, "Depth": CAB_DEPTH, "Height": CAB_H,
                                                    "RackUnits": 42, "DesignLoad_kW": 8.0}))
                n_racks += 1
            elif t == "CU":
                num_crah += 1
                nm = "CRAH-%s%02d" % (r, num_crah)
                e = add("IfcUnitaryEquipment", nm, nm, x, x + w, yc - CAB_DEPTH / 2, yc + CAB_DEPTH / 2,
                        0.0, 2000.0, objtype="CRAH", ptype="USERDEFINED", facing=face)
                PSETS.append((e, "Pset_DCM_CRAH", {"Type": "IN-ROW", "FrontFaces": face,
                                                    "Capacity_kW": 50.0, "CHWBranch": "DN50"}))
                crahs.append((nm, x + w / 2, yc))
            x += w
    assert num_rack == ROW_QTY[r], (r, num_rack)
    assert abs(x - ROW_XEAST[r]) < 1e-6, (r, x)
    ROW_DATA[r] = dict(yc=yc, x0=ROW_X0, x1=x, crahs=crahs)
assert n_racks == 128

CRAH_PTS = []
for r in ROW_DATA.values():
    CRAH_PTS += [(c[1], c[2]) for c in r["crahs"]]
for nm, tile, x0 in PERIM_CRAH:
    e = add("IfcUnitaryEquipment", nm, nm, x0, x0 + 1200.0, 0.0, 900.0, 0.0, 2000.0,
            objtype="CRAH", ptype="USERDEFINED", facing="NORTH")
    PSETS.append((e, "Pset_DCM_CRAH", {"Type": "PERIMETER", "Tile": tile, "FrontFaces": "NORTH",
                                        "Capacity_kW": 100.0, "CHWBranch": "DN100"}))
    CRAH_PTS.append((x0 + 600.0, 450.0))
assert len(CRAH_PTS) == 22

for nm, tile, xs, ys, yn, row in PDUS:
    face = ROWS[row][1]
    e = add("IfcElectricDistributionBoard", nm, nm, xs, xs + PDU_W, ys, yn, 0.0, PDU_H,
            objtype="PDU", ptype="USERDEFINED", facing=face)
    PSETS.append((e, "Pset_DCM_PDU", {"Tile": tile, "ServesRow": row, "FrontFaces": face,
                                       "Rating_kVA": 225.0, "WorkingSpace": 900.0,
                                       "DedicatedSpaceHeight": PDU_DED}))

for cac, (y0, y1, yc) in CAC.items():
    for i, (x0, x1) in enumerate(ROOF_SEGS):
        nm = "%s-ROOF-%s" % (cac, "W" if i == 0 else "E")
        add("IfcCovering", nm, nm, x0, x1, y0, y1, ROOF_Z0, ROOF_Z0 + ROOF_T,
            objtype="ContainmentRoof", ptype="USERDEFINED")
        for j, (dx0, dx1) in enumerate(((x0 - DOOR_T, x0), (x1, x1 + DOOR_T))):
            dn = "%s-DOOR-%s%d" % (cac, "W" if i == 0 else "E", j + 1)
            add("IfcDoor", dn, dn, dx0, dx1, yc - AISLE_CLEAR / 2 + 10, yc + AISLE_CLEAR / 2 - 10,
                0.0, DOOR_H, ptype="DOOR")

HEADS = []
for k in range(9):
    for j in range(7):
        x, y = 1500.0 + 3000.0 * k, 1500.0 + 3000.0 * j
        x, y = RELOCATED.get((x, y), (x, y))
        HEADS.append((x, y, DEFLECTOR, SOFFIT, "CEILING"))
for yc in (CAC["CAC-BC"][2], CAC["CAC-DE"][2]):
    for x in HEAD_INAISLE_X:
        HEADS.append((x, yc, HEAD_INAISLE_Z, ROOF_Z0, "IN-AISLE"))
assert len(HEADS) == 79
for i, (x, y, z0, z1, kind) in enumerate(HEADS):
    nm = "SPK-%02d" % (i + 1)
    add("IfcFireSuppressionTerminal", nm, nm, x - 25, x + 25, y - 25, y + 25, z0, z1,
        ptype="SPRINKLER", desc="Pendent head, %s, deflector +%.0f" % (kind, z0))

# ----------------------------------------------------------------------------
# Routing (plan layout; all services in the under-floor plenum)
# ----------------------------------------------------------------------------
X_SPINE = ROW_X0                     # trunk spine along the west service strip edge
Y_MID = ENTRY[1]                     # rows C/D branch straight from the entry (y 9900)


def cover_end(rows):
    return max(ROW_X0 + math.ceil(COVER * (ROW_XEAST[r] - ROW_X0)) for r in rows)


def plan_for(svc):
    """Return list of (axis, fixed1, fixed2, a, b): x-runs ('x', y, a..b) / y-runs ('y', x, a..b)."""
    x_cd = cover_end("CD")
    x_ab = cover_end("AB")
    x_ef = cover_end("EF")
    if svc in ("CT-1", "BW-1"):
        y_ab = 3000.0 + 2450.0      # within 2475 of rows A and B
        y_ef = 16800.0 - 2450.0     # within 2475 of rows E and F
        return [("x", Y_MID, 0.0, float(x_cd)), ("y", X_SPINE, y_ab, y_ef),
                ("x", y_ab, X_SPINE, float(x_ab)), ("x", y_ef, X_SPINE, float(x_ef))]
    # CHW-1: also reach every CRAH (in-row on the row headers, perimeter by a south run)
    zc = (TIER["CHW-1"][0] + TIER["CHW-1"][1]) / 2
    reach = math.sqrt(2440.0 ** 2 - (1000.0 - zc) ** 2)        # plan reach to a CRAH centroid
    dy_p = reach / math.sqrt(2.0)
    y_p = round(450.0 + dy_p)
    x_p = math.ceil(PERIM_CRAH[-1][2] + 600.0 - math.sqrt(reach ** 2 - (y_p - 450.0) ** 2))
    y_ab = 4500.0
    # lowest EF header that still reaches every row-F in-row unit (shortest spine)
    y_ef = max(cy - math.sqrt(reach ** 2 - max(0.0, cx - x_ef) ** 2)
               for cx, cy in CRAH_PTS if cy > 16000.0)
    y_ef = float(math.ceil(y_ef / 10.0) * 10.0)
    return [("x", Y_MID, 0.0, float(x_cd)), ("y", X_SPINE, float(y_p), y_ef),
            ("x", y_ab, X_SPINE, float(x_ab)), ("x", y_ef, X_SPINE, float(x_ef)),
            ("x", float(y_p), X_SPINE, float(x_p))]


SEC = {"CT-1": (TRAY_W, TRAY_H), "BW-1": (BUS_W, BUS_H), "CHW-1": (CHW_OD, CHW_OD)}
CLS = {"CT-1": ("IfcCableCarrierSegment", "CABLETRAYSEGMENT"),
       "BW-1": ("IfcCableSegment", "BUSBARSEGMENT"),
       "CHW-1": ("IfcPipeSegment", "RIGIDSEGMENT")}
DESC = {"CT-1": "Telecom cable tray 610 ladder, 683 W x 127 H outside",
        "BW-1": "Power busway 128 W x 147 H",
        "CHW-1": "Chilled water DN100 (OD 114.3) insulated 25 mm, jacket OD 168.3"}
ROUTE_LEN = {}
SEGMENTS = {}
for svc in ("CHW-1", "CT-1", "BW-1"):
    w, h = SEC[svc]
    zb, zt = TIER[svc]
    zc = (zb + zt) / 2
    cls, pt = CLS[svc]
    segs = plan_for(svc)
    SEGMENTS[svc] = segs
    ROUTE_LEN[svc] = sum(b - a for _, _, a, b in segs)
    for i, (ax, c, a, b) in enumerate(segs):
        nm = "%s-%03d" % (svc, i + 1)
        L = b - a
        if ax == "x":
            x0, y0 = a, c
            axis, ref = (1, 0, 0), (0, 0, 1)
            bb = (a, b, c - w / 2, c + w / 2)
        else:
            x0, y0 = c, a
            axis, ref = (0, 1, 0), (0, 0, 1)
            bb = (c - w / 2, c + w / 2, a, b)
        pl = f.createIfcLocalPlacement(st_pl, ax3(x0, y0, zc))
        if svc == "CHW-1":
            prof = f.createIfcCircleProfileDef("AREA", None, ORIGIN2, CHW_OD / 2)
        else:
            # profile in the solid's local XY: local X = ref (world Z), local Y = axis x ref
            prof = f.createIfcRectangleProfileDef("AREA", None, ORIGIN2, float(h), float(w))
        sol = f.createIfcExtrudedAreaSolid(prof, ax3(0, 0, 0, axis, ref), Z_UP, float(L))
        e = f.create_entity(cls, GlobalId=gid(nm), Name=nm, ObjectType=svc,
                            Description=DESC[svc], ObjectPlacement=pl,
                            Representation=shape([sol]), PredefinedType=pt)
        ELEMENTS.append(e)
        PSETS.append((e, "Pset_DCM_Route", {
            "Service": svc, "Zone": "UNDERFLOOR", "Direction": ax.upper(),
            "CentrelineElevation": round(zc, 2), "BottomElevation": round(zb, 2),
            "TopElevation": round(zt, 2), "ElevationReference": "FF +-0 (top of access floor panel)",
            "Length": round(L, 1), "SectionWidth": w, "SectionHeight": h,
            "ServiceEntry": "x 0, y 9900 (west wall)"}))

# ----------------------------------------------------------------------------
# Property sets, containment, write
# ----------------------------------------------------------------------------


def pval(v):
    if isinstance(v, str):
        return f.createIfcLabel(v)
    if isinstance(v, int):
        return f.createIfcInteger(v)
    return f.createIfcReal(float(v))


for i, (e, pname, props) in enumerate(PSETS):
    ps = f.createIfcPropertySet(gid("ps-" + e.GlobalId + pname), None, pname, None,
                                [f.createIfcPropertySingleValue(k, None, pval(v), None)
                                 for k, v in props.items()])
    f.createIfcRelDefinesByProperties(gid("rdp-" + e.GlobalId + pname), None, None, None, [e], ps)

f.createIfcRelContainedInSpatialStructure(gid("contain"), None, "Data Hall 1 contents", None,
                                          ELEMENTS, storey)

if __name__ == "__main__":
    os.makedirs(os.path.dirname(os.path.abspath(OUT_PATH)), exist_ok=True)
    f.write(OUT_PATH)
    print("wrote", OUT_PATH, "elements", len(ELEMENTS),
          "route lengths", {k: round(v, 1) for k, v in ROUTE_LEN.items()},
          "total", round(sum(ROUTE_LEN.values()), 1))
