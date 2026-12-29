"""Coordinated MEP model of data hall MDC-2026-014 (dc_model hall_seed005_d100).

Builds the fit-out of the seven-sheet set (A-101, A-301, A-601, A-602, M-101, E-101, F-101)
and routes telecom tray CT-1, busway BW-1 and chilled water CHW-1 from the west-wall service
entry (x 0, y 12470).  All drawing data are baked in below as literals.

Datum reconciliation (A-602 note 2: its datum schedule governs over the section):
deflector +3025, 460 standoff -> nothing above +2565 under a head, which is below the 2600
minimum clear height, so there is NO overhead pathway zone (A-602 detail 4).  All three
services therefore run in the under-floor plenum (slab -600 to panel underside -35):
    CT-1 tray   683 x 127   z -598 .. -471   (top <= -55, A-301 note 3)
    CHW-1 DN100 OD 114.3    centre z -290    (25.4 insulation -> clash OD 168.3: -374.15..-205.85)
    BW-1 busway 128 x 147   z -200 .. -53    (hangers -53 .. -35 against the panel underside)
Tray and busway never cross in plan and keep >= 300 mm clear on a plan axis everywhere.

Units: millimetres; object placement matrices are given in metres (is_si=True).
"""
import sys
import os
import json
import math
import uuid
import hashlib
import time

_T0 = time.time()

import numpy as np
import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid
import ifcopenshell.validate

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_PATH = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "model.ifc")

# ----------------------------------------------------------------------------------------------
# Drawing data (literals read off the sheets)
# ----------------------------------------------------------------------------------------------
TILE = 600.0                              # A-101 note 3 / A-601
ROOM_X, ROOM_Y, CUT = 27000.0, 24000.0, 8400.0   # A-101: L-shape, NE 8400 x 8400 cut out
SOFFIT, FFL, SLAB, PANEL = 3050.0, 0.0, -600.0, 35.0   # A-301 / A-602 datums
DEFLECTOR = 3025.0                        # A-602 datum schedule (governs)
STANDOFF = 460.0                          # A-301 note 2 / F-101 note 5 / A-602
MIN_CLEAR = 2600.0                        # A-301 / A-602, ANSI/TIA-942
GRID_X = [7050.0, 14250.0, 21450.0]       # A, B, C
GRID_Y = [7050.0, 14250.0, 21450.0]       # 1, 2, 3
COL = 600.0
CAB_H = 2000.0

CAB_TYPES = {"C1": (600.0, 1200.0), "C2": (600.0, 1070.0), "N1": (800.0, 1200.0), "N2": (800.0, 1070.0)}
ROWS = {  # A-601 schedule + A-101 centrelines
    "A": dict(cl=3000.0, depth=1200.0, front="SOUTH", first="D05", last="AJ05",
              seq="4C1 CU 4C1 N1 4C1 CU CA 7C1 SP CU 6C1"),
    "B": dict(cl=5935.0, depth=1070.0, front="NORTH", first="D10", last="AI10",
              seq="4C2 CU 3C2 2-600 2C2 2N2 CU CA 2C2 2-600 3C2 CU SP 5C2 2-600"),
    "C": dict(cl=8400.0, depth=1200.0, front="SOUTH", first="D14", last="AH14",
              seq="4C1 CU 3C1 2-600 2C1 CU 2C1 CA N1 2-600 4C1 SP CU 4C1 2-600"),
    "D": dict(cl=11335.0, depth=1070.0, front="NORTH", first="D19", last="AK19",
              seq="5C2 CU 3C2 2N2 3C2 CU CA 8C2 SP CU 6C2"),
}
ROW_X0 = 1800.0     # tile D
CA_EAST = 12600.0   # cross-aisle east edge common to every row (A-601 detail 5 / A-101 note 5)

PERIM_CRAH = [("CRAH-01", "B01"), ("CRAH-02", "P01"), ("CRAH-03", "AC01"), ("CRAH-04", "AQ01")]
PERIM_CRAH_SIZE = (1200.0, 900.0, 2000.0)
PDUS = [("PDU-01", "AN05", "SOUTH", "A"), ("PDU-02", "AM10", "NORTH", "B"),
        ("PDU-03", "AL14", "SOUTH", "C"), ("PDU-04", "AO19", "NORTH", "D")]
PDU_SIZE = (762.0, 813.0, 1959.0)
PDU_DEDICATED = 1800.0
PDU_WORKING = 900.0

# F-101 ceiling heads (94) and in-aisle heads (10)
def ceiling_heads():
    pts = []
    for y in (1250.0, 3750.0, 6250.0, 8750.0, 11250.0):
        pts += [(1250.0 + 2500.0 * i, y) for i in range(11)]
    pts += [(1250.0 + 2500.0 * i, 13750.0) for i in range(7)] + [(21250.0, 13750.0)]
    pts += [(18750.0, 14350.0), (23750.0, 14350.0), (26250.0, 14350.0)]
    for y in (16250.0, 18750.0, 21250.0, 23750.0):
        pts += [(1250.0 + 2500.0 * i, y) for i in range(6)] + [(17350.0, y)]
    return pts

INAISLE_X = [2295.0, 4272.0, 6245.0, 7845.0, 10896.0, 13273.0, 15044.0, 16861.0, 18674.0, 20495.0]
INAISLE_Y = 7135.0
INAISLE_DEFL = 1890.0

# containment CAC-BC (A-602): roof 1530 wide on the B/C cabinet tops, 55.5 thick, underside +2000
ROOF_Y = (6370.0, 7900.0)
ROOF_Z = (2000.0, 2055.5)
# roof broken at the grid-1 columns (A1/B1/C1 stand in the cold aisle) and at the cross aisle
ROOF_PANELS = [(1800.0, 6750.0), (7350.0, 11200.0), (12600.0, 13950.0), (14550.0, 21090.0)]
DOOR_T = 60.0
DOORS = [(1740.0, 1800.0), (11200.0, 11260.0), (12540.0, 12600.0), (21090.0, 21150.0)]
DOOR_Y = (6472.0, 7798.0)

# services (A-602 pathway schedule / E-101 / M-101)
ENTRY = (0.0, 12470.0)
TRAY_W, TRAY_H = 683.0, 127.0
BUS_W, BUS_H = 128.0, 147.0
CHW_OD, CHW_INS = 114.3, 25.4
CHW_CLASH_OD = max(CHW_OD + 2 * CHW_INS, 168.3)
TRAY_Z = (-598.0, -471.0)
BUS_Z = (-200.0, -53.0)
HANGER_Z = (-53.0, -35.0)
CHW_ZC = -290.0
BUS_SUPPORT_MAX = 1500.0
HANGER_PITCH_MAX = 1400.0
TRAY_BUS_SEP = 300.0


def tile_index(addr):
    letters = "".join(c for c in addr if c.isalpha())
    num = int("".join(c for c in addr if c.isdigit()))
    col = 0
    for c in letters:
        col = col * 26 + (ord(c) - 64)
    col -= 1   # A = 0, Z = 25, AA = 26 ...
    return col * TILE, (num - 1) * TILE


def tile_of(x, y):
    col = int(math.floor(x / TILE + 1e-9))
    row = int(math.floor(y / TILE + 1e-9)) + 1
    s = ""
    n = col + 1
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return "%s%02d" % (s, row)


# ----------------------------------------------------------------------------------------------
# Fit-out geometry (boxes in world mm)
# ----------------------------------------------------------------------------------------------
def build_rows():
    racks, crahs, ca = [], [], {}
    for rname, r in ROWS.items():
        y0, y1 = r["cl"] - r["depth"] / 2, r["cl"] + r["depth"] / 2
        x = ROW_X0
        nc, ncrah = 0, 0
        for tok in r["seq"].split():
            if tok == "CA":
                ca[rname] = x
                x = CA_EAST
                continue
            cnt, kind = 1, tok
            if tok[0].isdigit() and tok[1] != "-":
                cnt, kind = int(tok[0]), tok[1:]
            elif tok[0].isdigit():
                cnt, kind = int(tok[0]), tok[1:]
            for _ in range(cnt):
                if kind in CAB_TYPES:
                    w = CAB_TYPES[kind][0]
                    nc += 1
                    racks.append(dict(name="RACK-%s%02d" % (rname, nc), row=rname, kind=kind,
                                      box=(x, y0, 0.0, x + w, y1, CAB_H), front=r["front"]))
                elif kind == "CU":
                    w = 600.0
                    ncrah += 1
                    crahs.append(dict(name="CRAH-%s%02d" % (rname, ncrah), row=rname, kind="IN-ROW",
                                      box=(x, y0, 0.0, x + w, y1, CAB_H), front=r["front"]))
                elif kind == "SP":
                    w = 600.0
                elif kind.startswith("-"):
                    w = float(kind[1:])
                else:
                    raise ValueError(tok)
                x += w
    return racks, crahs, ca


RACKS, INROW_CRAHS, CA_WEST = build_rows()
assert len(RACKS) == 94, len(RACKS)

PERIM = []
for name, t in PERIM_CRAH:
    x0, y0 = tile_index(t)
    PERIM.append(dict(name=name, row="PERIMETER", kind="PERIMETER",
                      box=(x0, y0, 0.0, x0 + PERIM_CRAH_SIZE[0], y0 + PERIM_CRAH_SIZE[1], PERIM_CRAH_SIZE[2]),
                      front="NORTH"))
ALL_CRAHS = INROW_CRAHS + PERIM

PDU_LIST = []
for name, t, front, row in PDUS:
    x0, _ty = tile_index(t)
    r = ROWS[row]
    if front == "SOUTH":   # front flush with the row's south (front) face
        y0 = r["cl"] - r["depth"] / 2
    else:
        y0 = r["cl"] + r["depth"] / 2 - PDU_SIZE[1]
    PDU_LIST.append(dict(name=name, row=row, tile=t, front=front,
                         box=(x0, y0, 0.0, x0 + PDU_SIZE[0], y0 + PDU_SIZE[1], PDU_SIZE[2])))

COLUMNS = []
for gi, gx in enumerate(GRID_X):
    for gj, gy in enumerate(GRID_Y):
        tag = "ABC"[gi] + str(gj + 1)
        if tag == "C3":      # falls in the NE no-slab cut-out (A-101 keyed note 1)
            continue
        COLUMNS.append(dict(name="COL-" + tag, box=(gx - COL / 2, gy - COL / 2, FFL, gx + COL / 2, gy + COL / 2, SOFFIT)))

# ----------------------------------------------------------------------------------------------
# Routes (axis-aligned boxes, world mm).  Each segment butts the next face to face.
# ----------------------------------------------------------------------------------------------
def seg(svc, name, x0, y0, z0, x1, y1, z1, role="RUN"):
    return dict(svc=svc, name=name, box=(x0, y0, z0, x1, y1, z1), role=role)


tz0, tz1 = TRAY_Z
bz0, bz1 = BUS_Z
th, bh = TRAY_W / 2, BUS_W / 2
cr = CHW_OD / 2

# --- CT-1 telecom tray: west comb.  Entry trunk y 12150, spine x 1450, lines y 4760 (rows A/B) & 8860 (C/D)
T_Y_ENTRY, T_X_SPINE, T_Y_AB, T_Y_CD, T_X_END = 12150.0, 1450.0, 4760.0, 8860.0, 18160.0
TRAY = [
    seg("CT-1", "CT-1 Entry trunk", 3.0, T_Y_ENTRY - th, tz0, T_X_SPINE + th, T_Y_ENTRY + th, tz1),
    seg("CT-1", "CT-1 Spine", T_X_SPINE - th, T_Y_AB + th, tz0, T_X_SPINE + th, T_Y_ENTRY - th, tz1),
    seg("CT-1", "CT-1 Rows C-D run", T_X_SPINE + th, T_Y_CD - th, tz0, T_X_END, T_Y_CD + th, tz1),
    seg("CT-1", "CT-1 Rows A-B run", T_X_SPINE - th, T_Y_AB - th, tz0, T_X_END, T_Y_AB + th, tz1),
]

# --- BW-1 busway: north entry y 12860, drop at x 2160, run C/D y 9570 east, east riser x 18528, run A/B y 5470 west
B_Y_ENTRY, B_X_DROP, B_Y_CD, B_X_EAST, B_Y_AB, B_X_WEST = 12860.0, 2160.0, 9570.0, 18528.0, 5470.0, 2200.0
BUS = [
    seg("BW-1", "BW-1 Entry trunk", 3.0, B_Y_ENTRY - bh, bz0, B_X_DROP + bh, B_Y_ENTRY + bh, bz1),
    seg("BW-1", "BW-1 West drop", B_X_DROP - bh, B_Y_CD + bh, bz0, B_X_DROP + bh, B_Y_ENTRY - bh, bz1),
    seg("BW-1", "BW-1 Rows C-D run", B_X_DROP - bh, B_Y_CD - bh, bz0, B_X_EAST + bh, B_Y_CD + bh, bz1),
    seg("BW-1", "BW-1 East link", B_X_EAST - bh, B_Y_AB + bh, bz0, B_X_EAST + bh, B_Y_CD - bh, bz1),
    seg("BW-1", "BW-1 Rows A-B run", B_X_WEST, B_Y_AB - bh, bz0, B_X_EAST + bh, B_Y_AB + bh, bz1),
]

# --- CHW-1: entry trunk y 12470, spine x 1740 down to CRAH-01, header rows C/D y 9870, header rows A/B + perimeter y 3870
C_Y_ENTRY, C_X_SPINE, C_Y_CD, C_Y_AB = 12470.0, 1740.0, 9870.0, 3870.0
C_X_CD_END, C_X_AB_END = 18200.0, 24330.0
C_Y_SPINE_END, C_Y_STUB_END, C_Y_EAST_END = 2461.0, 2520.0, 1920.0
cz0, cz1 = CHW_ZC - cr, CHW_ZC + cr
CHW = [
    seg("CHW-1", "CHW-1 Entry main", 3.0, C_Y_ENTRY - cr, cz0, C_X_SPINE + cr, C_Y_ENTRY + cr, cz1),
    seg("CHW-1", "CHW-1 Spine", C_X_SPINE - cr, C_Y_SPINE_END, cz0, C_X_SPINE + cr, C_Y_ENTRY - cr, cz1),
    seg("CHW-1", "CHW-1 Header rows C-D", C_X_SPINE + cr, C_Y_CD - cr, cz0, C_X_CD_END, C_Y_CD + cr, cz1),
    seg("CHW-1", "CHW-1 Header rows A-B + perimeter", C_X_SPINE + cr, C_Y_AB - cr, cz0, C_X_AB_END + cr, C_Y_AB + cr, cz1),
    seg("CHW-1", "CHW-1 Branch CRAH-02", 9600.0 - cr, C_Y_STUB_END, cz0, 9600.0 + cr, C_Y_AB - cr, cz1),
    seg("CHW-1", "CHW-1 Branch CRAH-03", 17400.0 - cr, C_Y_STUB_END, cz0, 17400.0 + cr, C_Y_AB - cr, cz1),
    seg("CHW-1", "CHW-1 Branch CRAH-04", C_X_AB_END - cr, C_Y_EAST_END, cz0, C_X_AB_END + cr, C_Y_AB - cr, cz1),
]
SERVICES = TRAY + BUS + CHW

# busway hangers: one per <= 1400 mm of every busway segment, between busway top and panel underside
HANGERS = []
for s in BUS:
    x0, y0, z0, x1, y1, z1 = s["box"]
    ax = 0 if (x1 - x0) >= (y1 - y0) else 1
    a0, a1 = (x0, x1) if ax == 0 else (y0, y1)
    L = a1 - a0
    n = max(1, int(math.ceil(L / HANGER_PITCH_MAX)))
    for i in range(n):
        c = a0 + (i + 0.5) * L / n
        if ax == 0:
            b = (c - 50.0, y0, HANGER_Z[0], c + 50.0, y1, HANGER_Z[1])
        else:
            b = (x0, c - 50.0, HANGER_Z[0], x1, c + 50.0, HANGER_Z[1])
        HANGERS.append(dict(name="BW-1 Hanger %03d" % (len(HANGERS) + 1), box=b, host=s["name"]))


# ----------------------------------------------------------------------------------------------
# Design checks / diagnostics computed in the script
# ----------------------------------------------------------------------------------------------
def run_axis(b):
    d = [b[3] - b[0], b[4] - b[1], b[5] - b[2]]
    return int(np.argmax(d))


def clash_box(s):
    b = list(s["box"])
    if s["svc"] == "CHW-1":
        ax = run_axis(b)
        for k in range(3):
            if k != ax:
                c = (b[k] + b[k + 3]) / 2
                h = max(b[k + 3] - b[k] + 2 * CHW_INS, CHW_CLASH_OD) / 2
                b[k], b[k + 3] = c - h, c + h
    return b


def axis_gaps(a, b):
    return [max(b[k] - a[k + 3], a[k] - b[k + 3]) for k in range(3)]


def centreline(b):
    ax = run_axis(b)
    c = [(b[k] + b[k + 3]) / 2 for k in range(3)]
    p0, p1 = list(c), list(c)
    p0[ax], p1[ax] = b[ax], b[ax + 3]
    return np.array(p0), np.array(p1)


def dist_pt_seg(p, a, b):
    d = b - a
    t = 0.0 if not d.any() else max(0.0, min(1.0, float(np.dot(p - a, d) / np.dot(d, d))))
    return float(np.linalg.norm(p - (a + t * d)))


def seg_len(s):
    b = s["box"]
    a, c = centreline(b)
    return float(np.linalg.norm(c - a))


TB_MIN_SEP = min(max(axis_gaps(t["box"], b["box"])) for t in TRAY for b in BUS)
assert TB_MIN_SEP >= TRAY_BUS_SEP + 0.5, TB_MIN_SEP

obstacles = [c["box"] for c in COLUMNS]
for s in SERVICES:
    cb = clash_box(s)
    for o in obstacles:
        ob = (o[0], o[1], SLAB, o[3], o[4], o[5])
        assert min(-g for g in axis_gaps(cb, ob)) <= 1.0, (s["name"], o)

CRAH_REACH = {}
for c in ALL_CRAHS:
    b = c["box"]
    p = np.array([(b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2])
    CRAH_REACH[c["name"]] = min(dist_pt_seg(p, *centreline(s["box"])) for s in CHW)
assert max(CRAH_REACH.values()) <= 2480.0, CRAH_REACH


def coverage(svc_segs, cl):
    iv = []
    for s in svc_segs:
        b = s["box"]
        if run_axis(b) != 0:
            continue
        if abs((b[1] + b[4]) / 2 - cl) > 2495.0:
            continue
        iv.append((max(b[0], ROW_X0), min(b[3], 22200.0)))
    iv.sort()
    tot, cur = 0.0, None
    for a, c in iv:
        if c <= a:
            continue
        if cur is None or a > cur[1]:
            if cur:
                tot += cur[1] - cur[0]
            cur = [a, c]
        else:
            cur[1] = max(cur[1], c)
    if cur:
        tot += cur[1] - cur[0]
    return tot


COVERAGE = {}
for svc, segs in (("CT-1", TRAY), ("BW-1", BUS), ("CHW-1", CHW)):
    for rn, r in ROWS.items():
        COVERAGE[(svc, rn)] = coverage(segs, r["cl"])
        assert COVERAGE[(svc, rn)] >= 16340.0 + 10.0, (svc, rn, COVERAGE[(svc, rn)])

LENGTH = {}
for svc, segs in (("CT-1", TRAY), ("BW-1", BUS), ("CHW-1", CHW)):
    under = sum(seg_len(s) for s in segs if s["box"][5] <= 0.5)
    over = sum(seg_len(s) for s in segs if s["box"][5] > 0.5)
    LENGTH[svc] = (round(under, 1), round(over, 1))

# busway unsupported span: largest along-run distance of any centreline point from a hanger box
MAX_UNSUPPORTED = 0.0
for s in BUS:
    p0, p1 = centreline(s["box"])
    L = float(np.linalg.norm(p1 - p0))
    hs = [h["box"] for h in HANGERS if max(axis_gaps(h["box"], s["box"])) <= 5.0]
    for t in np.linspace(0, 1, int(L // 50) + 2):
        p = p0 + t * (p1 - p0)
        d = min(float(np.linalg.norm(np.maximum(0, np.maximum(np.array(h[:3]) - p, p - np.array(h[3:]))))) for h in hs)
        MAX_UNSUPPORTED = max(MAX_UNSUPPORTED, d)
assert MAX_UNSUPPORTED <= 740.0, MAX_UNSUPPORTED

# ----------------------------------------------------------------------------------------------
# IFC authoring
# ----------------------------------------------------------------------------------------------
def guid(key):
    return ifcopenshell.guid.compress(uuid.UUID(hashlib.md5(key.encode()).hexdigest()).hex)


model = ifcopenshell.file(schema="IFC4")
project = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcProject", name="MDC-2026-014 Data Hall")
project.GlobalId = guid("project")
length = ifcopenshell.api.run("unit.add_si_unit", model, unit_type="LENGTHUNIT", prefix="MILLI")
area = ifcopenshell.api.run("unit.add_si_unit", model, unit_type="AREAUNIT")
volume = ifcopenshell.api.run("unit.add_si_unit", model, unit_type="VOLUMEUNIT")
ifcopenshell.api.run("unit.assign_unit", model, units=[length, area, volume])
ctx = ifcopenshell.api.run("context.add_context", model, context_type="Model")
body = ifcopenshell.api.run("context.add_context", model, context_type="Model", context_identifier="Body",
                            target_view="MODEL_VIEW", parent=ctx)

site = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcSite", name="Site")
building = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuilding", name="Data Centre MDC-2026-014")
storey = ifcopenshell.api.run("root.create_entity", model, ifc_class="IfcBuildingStorey", name="Data Hall Level")
for k, e in (("site", site), ("building", building), ("storey", storey)):
    e.GlobalId = guid(k)
ifcopenshell.api.run("aggregate.assign_object", model, relating_object=project, products=[site])
ifcopenshell.api.run("aggregate.assign_object", model, relating_object=site, products=[building])
ifcopenshell.api.run("aggregate.assign_object", model, relating_object=building, products=[storey])
for e in (site, building, storey):
    ifcopenshell.api.run("geometry.edit_object_placement", model, product=e, matrix=np.eye(4), is_si=True)
storey.Elevation = 0.0

PRODUCTS = []
BOXES = []


def place(el, x, y, z, rot180=False):
    m = np.eye(4)
    if rot180:
        m[0, 0] = -1.0
        m[1, 1] = -1.0
    m[0, 3], m[1, 3], m[2, 3] = x / 1000.0, y / 1000.0, z / 1000.0   # metres
    ifcopenshell.api.run("geometry.edit_object_placement", model, product=el, matrix=m, is_si=True)


def shape(items):
    rep = model.createIfcShapeRepresentation(body, "Body", "SweptSolid", items)
    return model.createIfcProductDefinitionShape(None, None, [rep])


def ax3(loc=(0.0, 0.0, 0.0), axis=None, ref=None):
    return model.createIfcAxis2Placement3D(
        model.createIfcCartesianPoint([float(v) for v in loc]),
        model.createIfcDirection([float(v) for v in axis]) if axis else None,
        model.createIfcDirection([float(v) for v in ref]) if ref else None)


def rect_solid(dx, dy, dz, ox=0.0, oy=0.0, oz=0.0):
    prof = model.createIfcRectangleProfileDef("AREA", None,
                                              model.createIfcAxis2Placement2D(model.createIfcCartesianPoint([0.0, 0.0]), None),
                                              float(dx), float(dy))
    return model.createIfcExtrudedAreaSolid(prof, ax3((ox, oy, oz)), model.createIfcDirection([0.0, 0.0, 1.0]), float(dz))


def make(ifc_class, name, box, key, predefined=None, object_type=None, rot180=False, solid=None):
    el = ifcopenshell.api.run("root.create_entity", model, ifc_class=ifc_class, name=name,
                              predefined_type=predefined)
    el.GlobalId = guid(key)
    if object_type is not None:
        el.ObjectType = object_type
    x0, y0, z0, x1, y1, z1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    place(el, cx, cy, z0, rot180)   # origin at the footprint centre: a facing turn keeps the footprint
    el.Representation = shape([solid if solid is not None else rect_solid(x1 - x0, y1 - y0, z1 - z0)])
    PRODUCTS.append(el)
    BOXES.append((ifc_class, name, list(box)))
    return el


def pset(el, name, props):
    ps = ifcopenshell.api.run("pset.add_pset", model, product=el, name=name)
    ifcopenshell.api.run("pset.edit_pset", model, pset=ps, properties=props)


# --- access floor (35 mm panel, top at +-0, L-shaped room outline as two panels areas)
for i, b in enumerate([(0.0, 0.0, -PANEL, ROOM_X, ROOM_Y - CUT, 0.0),
                       (0.0, ROOM_Y - CUT, -PANEL, ROOM_X - CUT, ROOM_Y, 0.0)]):
    e = make("IfcSlab", "Access Floor %d" % (i + 1), b, "floor%d" % i, "FLOOR", None)
    e.ObjectType = None
    pset(e, "Pset_DCM_AccessFloor", {"PanelThickness": PANEL, "TopElevation": 0.0, "TileGrid": TILE,
                                    "PlenumDepth": -SLAB - PANEL})

# --- perimeter walls (outside the internal outline, butting)
WALLS = [(-200.0, -200.0, 0.0, 0.0, ROOM_Y + 200.0, SOFFIT),
         (0.0, -200.0, 0.0, ROOM_X + 200.0, 0.0, SOFFIT),
         (ROOM_X, 0.0, 0.0, ROOM_X + 200.0, ROOM_Y - CUT, SOFFIT),
         (ROOM_X - CUT + 200.0, ROOM_Y - CUT, 0.0, ROOM_X + 200.0, ROOM_Y - CUT + 200.0, SOFFIT),
         (ROOM_X - CUT, ROOM_Y - CUT, 0.0, ROOM_X - CUT + 200.0, ROOM_Y + 200.0, SOFFIT),
         (0.0, ROOM_Y, 0.0, ROOM_X - CUT, ROOM_Y + 200.0, SOFFIT)]
for i, b in enumerate(WALLS):
    make("IfcWall", "Room Wall %d" % (i + 1), b, "wall%d" % i, "SOLIDWALL")

# --- columns
for c in COLUMNS:
    e = make("IfcColumn", c["name"], c["box"], c["name"], "COLUMN")
    pset(e, "Pset_DCM_Structure", {"GridX": (c["box"][0] + c["box"][3]) / 2, "GridY": (c["box"][1] + c["box"][4]) / 2,
                                    "Size": COL, "Base": FFL, "Top": SOFFIT})

# --- racks
for r in RACKS:
    b = r["box"]
    e = make("IfcFurniture", r["name"], b, r["name"], "USERDEFINED", "Rack", rot180=(r["front"] == "NORTH"))
    w, d = CAB_TYPES[r["kind"]]
    pset(e, "Pset_DCM_Rack", {"Row": r["row"], "EnclosureType": r["kind"], "Tile": tile_of(b[0], b[1]),
                              "FrontFaces": r["front"], "Width": w, "Depth": d, "Height": CAB_H,
                              "RackUnits": 42, "DesignLoad_kW": 8.0, "StaticLoad_kg": 1363.0})

# --- CRAHs
for c in ALL_CRAHS:
    b = c["box"]
    e = make("IfcUnitaryEquipment", c["name"], b, c["name"], "AIRCONDITIONINGUNIT", None,
             rot180=(c["front"] == "NORTH"))
    pset(e, "Pset_DCM_CRAH", {"Row": c["row"], "Type": c["kind"], "Tile": tile_of(b[0], b[1]),
                              "FrontFaces": c["front"], "Service": "CHILLED WATER",
                              "Branch": "DN100" if c["kind"] == "PERIMETER" else "DN50",
                              "CHWReach3D": round(CRAH_REACH[c["name"]], 1)})

# --- PDUs
PDU_CLEAR = {}
for p in PDU_LIST:
    b = p["box"]
    e = make("IfcElectricDistributionBoard", p["name"], b, p["name"], "USERDEFINED", "PDU",
             rot180=(p["front"] == "NORTH"))
    pc = np.array([(b[0] + b[3]) / 2, (b[1] + b[4]) / 2, b[5]])
    near = min(SERVICES[len(TRAY) + len(BUS):], key=lambda s: dist_pt_seg(pc, *centreline(s["box"])))
    vclear = b[5] - clash_box(near)[5]
    PDU_CLEAR[p["name"]] = round(vclear, 1)
    pset(e, "Pset_DCM_PDU", {"Row": p["row"], "Tile": p["tile"], "FrontFaces": p["front"], "Rating_kVA": 225.0,
                             "WorkingSpaceDepth": PDU_WORKING, "DedicatedSpaceHeight": PDU_DEDICATED,
                             "NearestCHW": near["name"], "VerticalClearanceTopToNearestCHW": round(vclear, 1)})

# --- containment CAC-BC
for i, (x0, x1) in enumerate(ROOF_PANELS):
    e = make("IfcBuildingElementProxy", "CAC-BC Roof %d" % (i + 1), (x0, ROOF_Y[0], ROOF_Z[0], x1, ROOF_Y[1], ROOF_Z[1]),
             "roof%d" % i, "USERDEFINED", "Containment Roof Panel")
    pset(e, "Pset_DCM_Containment", {"Aisle": "CAC-BC", "Rows": "B/C", "Width": ROOF_Y[1] - ROOF_Y[0],
                                     "Thickness": ROOF_Z[1] - ROOF_Z[0], "UndersideElevation": ROOF_Z[0]})
for i, (x0, x1) in enumerate(DOORS):
    e = make("IfcBuildingElementProxy", "CAC-BC Door %d" % (i + 1), (x0, DOOR_Y[0], 0.0, x1, DOOR_Y[1], ROOF_Z[1]),
             "door%d" % i, "USERDEFINED", "Containment End Door")
    pset(e, "Pset_DCM_Containment", {"Aisle": "CAC-BC", "Thickness": DOOR_T, "Height": ROOF_Z[1]})

# --- sprinkler heads
HEADS = [("SPR-C%03d" % (i + 1), x, y, DEFLECTOR, SOFFIT) for i, (x, y) in enumerate(ceiling_heads())]
HEADS += [("SPR-IA%02d" % (i + 1), x, INAISLE_Y, INAISLE_DEFL, ROOF_Z[0]) for i, x in enumerate(INAISLE_X)]
assert len(HEADS) == 104
HEAD_CLEAR = {}
for name, x, y, zb, zt in HEADS:
    e = make("IfcFireSuppressionTerminal", name, (x - 25.0, y - 25.0, zb, x + 25.0, y + 25.0, zt), name, "SPRINKLER")
    props = {"DeflectorElevation": zb, "StandoffKeepClear": STANDOFF, "Location": "IN-AISLE" if zt < 2500 else "CEILING"}
    for svc, segs in (("Tray", TRAY), ("Busway", BUS), ("CHW", CHW)):
        under = [s for s in segs if s["box"][0] <= x <= s["box"][3] and s["box"][1] <= y <= s["box"][4]]
        if under:
            top = max(clash_box(s)[5] for s in under)
            props["ClearanceDeflectorToTop" + svc] = round(zb - top, 1)
            HEAD_CLEAR[(name, svc)] = round(zb - top, 1)
        else:
            props["ClearanceDeflectorToTop" + svc] = "NONE PASSES UNDER"
    pset(e, "Pset_DCM_SprinklerClearance", props)

# --- services
SVC_CLASS = {"CT-1": ("IfcCableCarrierSegment", "CABLETRAYSEGMENT", "TELECOM CABLE TRAY"),
             "BW-1": ("IfcCableSegment", "BUSBARSEGMENT", "POWER BUSWAY"),
             "CHW-1": ("IfcPipeSegment", "RIGIDSEGMENT", "CHILLED WATER")}
for i, s in enumerate(SERVICES):
    cls, pdt, desc = SVC_CLASS[s["svc"]]
    b = s["box"]
    solid = None
    if s["svc"] == "CHW-1":
        ax = run_axis(b)
        L = b[ax + 3] - b[ax]
        prof = model.createIfcCircleProfileDef("AREA", None,
                                               model.createIfcAxis2Placement2D(model.createIfcCartesianPoint([0.0, 0.0]), None),
                                               CHW_OD / 2)
        if ax == 0:
            pos = ax3((-L / 2, 0.0, CHW_OD / 2), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
        else:
            pos = ax3((0.0, -L / 2, CHW_OD / 2), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0))
        solid = model.createIfcExtrudedAreaSolid(prof, pos, model.createIfcDirection([0.0, 0.0, 1.0]), float(L))
    e = make(cls, s["name"], b, s["name"], pdt, None, solid=solid)
    others = BUS if s["svc"] == "CT-1" else (TRAY if s["svc"] == "BW-1" else [])
    props = {"Service": desc, "Tag": s["svc"], "Zone": "UNDER-FLOOR PLENUM",
             "TopElevation": b[5], "BottomElevation": b[2],
             "CentrelineElevation": round((b[2] + b[5]) / 2, 2),
             "CentrelineLength": round(seg_len(s), 1),
             "LengthBelowFinishedFloor": round(seg_len(s), 1) if b[5] <= 0.5 else 0.0,
             "LengthOverheadPlenum": 0.0 if b[5] <= 0.5 else round(seg_len(s), 1),
             "LengthInClearBand_0_2600": 0.0}
    if others:
        props["MinTrayBuswayAxisSeparation"] = round(min(max(axis_gaps(b, o["box"])) for o in others), 1)
    if s["svc"] == "CHW-1":
        props["OutsideDiameter"] = CHW_OD
        props["InsulationThickness"] = CHW_INS
        props["ClashDiameter"] = CHW_CLASH_OD
    else:
        props["Width"] = TRAY_W if s["svc"] == "CT-1" else BUS_W
        props["Height"] = TRAY_H if s["svc"] == "CT-1" else BUS_H
    pset(e, "Pset_DCM_Service", props)

for h in HANGERS:
    e = make("IfcBuildingElementProxy", h["name"], h["box"], h["name"], "USERDEFINED", "Busway Hanger Support")
    pset(e, "Pset_DCM_Support", {"Supports": h["host"], "MaxSpacing": BUS_SUPPORT_MAX, "Pitch_Max": HANGER_PITCH_MAX,
                                 "MaxUnsupportedDistance": round(MAX_UNSUPPORTED, 1)})

# summary on the building
summ = {"TrayBuswayMinAxisSeparation": round(TB_MIN_SEP, 1), "BuswayMaxDistanceToHanger": round(MAX_UNSUPPORTED, 1),
        "BuswayHangerCount": len(HANGERS), "RoutingZone": "UNDER-FLOOR PLENUM (no overhead zone: 2565 standoff < 2600 clear)"}
for svc, (u, o) in LENGTH.items():
    summ[svc.replace("-", "") + "_LengthBelowFloor"] = u
    summ[svc.replace("-", "") + "_LengthOverhead"] = o
for k, v in CRAH_REACH.items():
    summ["CHWReach_" + k.replace("-", "")] = round(v, 1)
pset(building, "Pset_DCM_RoutingSummary", summ)

ifcopenshell.api.run("spatial.assign_container", model, relating_structure=storey, products=PRODUCTS)

# validation (express rules) before writing
_log = ifcopenshell.validate.json_logger()
ifcopenshell.validate.validate(model, _log, express_rules=True)
if _log.statements:
    for st in _log.statements[:20]:
        print("VALIDATION:", st, file=sys.stderr)

os.makedirs(os.path.dirname(os.path.abspath(OUT_PATH)) or ".", exist_ok=True)

# largest solid-solid overlap (bounding boxes, CHW at its insulated clash size, columns to the slab)
_svc_by_name = {s_["name"]: s_ for s_ in SERVICES}
_bb = []
_ischw = []
for cls_, nm_, b_ in BOXES:
    if nm_ in _svc_by_name:
        b_ = clash_box(_svc_by_name[nm_])
    if cls_ == "IfcColumn":
        b_ = [b_[0], b_[1], SLAB, b_[3], b_[4], b_[5]]
    _bb.append(b_)
    _ischw.append(nm_.startswith("CHW-1"))
_bb = np.array(_bb)
MAX_OVERLAP = -1e9
for i_ in range(len(_bb) - 1):
    ov_ = (np.minimum(_bb[i_, 3:], _bb[i_ + 1:, 3:]) - np.maximum(_bb[i_, :3], _bb[i_ + 1:, :3])).min(axis=1)
    for j_ in np.argsort(-ov_)[:3]:
        a_, b2_ = BOXES[i_], BOXES[i_ + 1 + j_]
        if {a_[0], b2_[0]} == {"IfcColumn", "IfcSlab"}:
            continue
        if _ischw[i_] and _ischw[i_ + 1 + j_]:
            o_ = min(min(a_[2][k + 3], b2_[2][k + 3]) - max(a_[2][k], b2_[2][k]) for k in range(3))
        else:
            o_ = float(ov_[j_])
        MAX_OVERLAP = max(MAX_OVERLAP, o_)
        break
MAX_OVERLAP = max(0.0, MAX_OVERLAP)
assert MAX_OVERLAP <= 1.0, MAX_OVERLAP

# largest centre-to-centre hanger spacing along the busway
_spans = []
for s_ in BUS:
    ax_ = run_axis(s_["box"])
    cs_ = sorted((h["box"][ax_] + h["box"][ax_ + 3]) / 2 for h in HANGERS if h["host"] == s_["name"])
    _spans += [b - a for a, b in zip(cs_, cs_[1:])]
    _spans.append(2 * (cs_[0] - s_["box"][ax_]))
    _spans.append(2 * (s_["box"][ax_ + 3] - cs_[-1]))
MAX_HANGER_SPACING = round(max(_spans), 1)
ROW_COV_FRACTION = {rn: round(min(COVERAGE[(svc, rn)] for svc in ("CT-1", "BW-1", "CHW-1")) / 20400.0, 4) for rn in ROWS}

# reconciliation log next to the IFC
recon = {
    "project": "MDC-2026-014 hall_seed005_d100",
    "entries": [
        {"sheet": "A-301", "note": "minimum clear height 2600 mm (ANSI/TIA-942)", "applied": "enforced as headroom rule: no service, riser or drop occupies 0..2600; all routes under the floor"},
        {"sheet": "A-301", "note": "soffit +3050, deflector 25.4 below soffit (+3024.6)", "applied": "superseded by A-602 datum schedule (note 2): ceiling heads modelled with deflector +3025, top +3050"},
        {"sheet": "A-602", "note": "deflector +3025, 460 standoff -> 2565 < 2600: no overhead pathway zone", "applied": "tray, busway and CHW routed in the under-floor plenum (slab -600 to panel underside -35)"},
        {"sheet": "A-301/F-101", "note": "460 mm clear below every deflector", "applied": "met: nothing above +0 except fit-out; services top <= -35"},
        {"sheet": "A-301", "note": "under-floor tray top 20 mm min below panel underside (<= -55)", "applied": "tray z -598..-471"},
        {"sheet": "A-301", "note": "access floor 35 mm panel, plenum 565/600", "applied": "access floor panels z -35..0 over the L-shaped outline"},
        {"sheet": "A-301", "note": "in-aisle head +1890, 110 below roof underside +2000", "applied": "10 in-aisle heads modelled deflector +1890 under CAC-BC roof"},
        {"sheet": "A-602", "note": "containment roof 1530 wide, 55.5 thick, underside +2000; 4 roof panels, 4 doors 60 thk x 2055.5", "applied": "roof y 6370..7900 z 2000..2055.5 split at columns A1/B1/C1 and the cross aisle; doors at x 1740, 11200, 12540, 21090"},
        {"sheet": "A-101", "note": "room 27000 x 24000, NE cut-out 8400 x 8400", "applied": "L-shaped access floor and walls"},
        {"sheet": "A-101", "note": "grid 7050/14250/21450 both ways, 600 columns, C3 in cut-out", "applied": "8 columns 0..3050; routes keep clear of their plenum extension to -600"},
        {"sheet": "A-101", "note": "tile grid 600, cold aisle 1200, hot aisle 1800, cross-aisle east edge common", "applied": "bays accumulated from x 1800, cross aisle east edge 12600"},
        {"sheet": "A-601", "note": "C1 600x1200, C2 600x1070, N1 800x1200, N2 800x1070, height 2000, 42 RU", "applied": "94 racks modelled per bay sequence"},
        {"sheet": "A-601", "note": "perimeter CRAH 1200 x 900 x 2000 at B01/P01/AC01/AQ01, front north", "applied": "CRAH-01..04 modelled"},
        {"sheet": "A-601", "note": "PDU 762 x 813 x 1959, 900 working space", "applied": "PDU-01..04 front flush with row front; working space kept clear"},
        {"sheet": "E-101", "note": "busway 128 x 147", "applied": "BW-1 modelled 128 W x 147 H"},
        {"sheet": "E-101", "note": "busway support 1500 mm max (NFPA 70 Art. 368)", "applied": "hangers at <= %.0f mm centres, max distance of busway centreline to a hanger %.0f mm" % (HANGER_PITCH_MAX, MAX_UNSUPPORTED)},
        {"sheet": "E-101", "note": "telecom tray 683 x 127 (610 nominal)", "applied": "CT-1 modelled 683 W x 127 H"},
        {"sheet": "E-101", "note": "300 mm tray-busway separation on one axis", "applied": "min plan separation %.1f mm, routes never cross" % TB_MIN_SEP},
        {"sheet": "E-101/M-101", "note": "1800 dedicated space above PDU: no piping", "applied": "no CHW above floor; PDU top to nearest CHW clearances %s" % json.dumps(PDU_CLEAR)},
        {"sheet": "E-101", "note": "900 working space in front of PDU", "applied": "kept clear"},
        {"sheet": "M-101", "note": "CHW DN100 OD 114.3, insulation 25 min, jacket 168.3", "applied": "pipe OD 114.3 modelled, clash envelope 168.3"},
        {"sheet": "M-101", "note": "in-row CRAH service clearance 914", "applied": "no service above floor; not affected"},
        {"sheet": "M-101/E-101", "note": "service entry west wall y 12470", "applied": "CT-1 entry y 12150, CHW-1 y 12470, BW-1 y 12860 (all within 500 mm)"},
        {"sheet": "F-101", "note": "94 ceiling heads on 2500 grid, 1250 from walls, 7 relocated; 10 in-aisle", "applied": "104 heads modelled"},
        {"sheet": "F-101", "note": "max spacing 4600, 20.9 m2 per head, column keep-out 1500", "applied": "heads as drawn (2500 grid satisfies limits)"},
        {"sheet": "F-101", "note": "coverage table 'this plan' 1100/600/0.7 m2/2300", "applied": "not applied: contradicts the drawn grid"},
        {"sheet": "task", "note": "80 % row coverage within 2500", "applied": json.dumps({"%s/%s" % k: round(v, 1) for k, v in COVERAGE.items()})},
        {"sheet": "task", "note": "CHW within 2500 of every CRAH", "applied": json.dumps({k: round(v, 1) for k, v in CRAH_REACH.items()})},
        {"sheet": "task", "note": "length split (below floor, overhead)", "applied": json.dumps(LENGTH)},
        {"sheet": "task", "note": "drops/terminations", "applied": "not modelled: any drop would occupy the 0..2600 band; services reach their rows/CRAHs within the coverage/reach distances"},
    ],
}
recon["design_values"] = {
    "underfloor_tray_top_mm": TRAY_Z[1],
    "busway_top_mm": BUS_Z[1],
    "service_top_max_mm": max(s_["box"][5] for s_ in SERVICES),
    "overhead_service_count": sum(1 for s_ in SERVICES if s_["box"][5] > 0.5),
    "tray_busway_min_axis_gap_mm": round(TB_MIN_SEP, 1),
    "busway_max_hanger_spacing_mm": MAX_HANGER_SPACING,
    "busway_max_distance_to_hanger_mm": round(MAX_UNSUPPORTED, 1),
    "max_solid_overlap_mm": round(MAX_OVERLAP, 1),
    "chw_max_distance_to_crah_mm": round(max(CRAH_REACH.values()), 1),
    "row_coverage_fraction_min_of_three_services": ROW_COV_FRACTION,
    "script_runtime_s": round(time.time() - _T0, 1),
}
with open(os.path.join(os.path.dirname(os.path.abspath(OUT_PATH)), "reconciliation.json"), "w") as fh:
    json.dump(recon, fh, indent=1)

model.write(OUT_PATH)
