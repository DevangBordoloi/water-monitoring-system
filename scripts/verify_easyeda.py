#!/usr/bin/env python3
"""
EasyEDA Standard v6.x Schematic & PCB Verifier + Computational-Geometry DRC Engine.

Validates:
1. Top-level EasyEDA Standard v6.x schema (docType "1" schematic, docType "3" PCB,
   CA~ field counts, PCB layers 1..12, BBOX, unique gId values, valid coordinates).
2. Canonical 22-component inventory, package/designator/pin-to-pad parity, and
   retirement of legacy U2/U9/U10 designators.
3. Schematic netlist extraction via geometric Union-Find over P~, W~, J~, N~, F~, O~
   (asserting zero 1-pin nets, zero floating pins, and clean NC markers).
4. All 6 critical circuit fixes verified independently on BOTH schematic and PCB.
5. 100% schematic-to-PCB netlist equivalence.
6. Real computational-geometry PCB DRC:
   - Closed BoardOutLine polygon on layer "10" (single cycle, non-zero area, no self-intersection)
   - Strict containment + edge margin inside BoardOutLine
   - Layer-aware geometric connectivity (zero unconnected multi-pad nets)
   - Exact Euclidean surface-to-surface clearance (>= 0.59u / 0.15 mm / 6 mil)
     across rotated OBBs (RECT), Capsules (TRACK/OVAL), and Circles (ELLIPSE/VIA)
   - Mounting hole copper clearance (>= 1.0u) & screw-head keepout check
   - Zero pairwise component courtyard overlaps
   - Minimum trace width & annular ring checks
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants & Canonical Hardware Spec
# ---------------------------------------------------------------------------

CANONICAL_COMPONENTS: set[str] = {
    "U1", "U3", "U4", "U5", "U6", "U7",
    "H1", "H2", "Q1", "SW1", "D1",
    "R1", "R2", "R3", "R4", "R5", "R6",
    "C1", "C2", "C3", "C4", "C5",
}

FORBIDDEN_DESIGNATORS: set[str] = {"U2", "U9", "U10"}

EXPECTED_NC_PINS: set[tuple[str, str]] = {
    ("U4", "2"),
    ("U6", "5"),
    ("U7", "4"),
    ("U1", "4"), ("U1", "5"), ("U1", "6"), ("U1", "7"), ("U1", "8"),
    ("U1", "11"), ("U1", "12"), ("U1", "13"), ("U1", "16"),
}

MIN_COPPER_CLEARANCE_U = 0.59       # ~0.15 mm (6 mil) in 10-mil units
MIN_HOLE_CLEARANCE_U = 1.0          # ~0.254 mm in 10-mil units
MIN_EDGE_MARGIN_U = 1.5             # ~0.381 mm copper/hole to BoardOutLine
MIN_TRACE_WIDTH_U = 0.95            # ~0.24 mm minimum copper track width
MIN_ANNULAR_RING_U = 0.50           # minimum via/PTH annular ring (radial)
CONNECT_TOL_U = 0.05                # PCB geometric contact tolerance
SCH_SNAP_TOL_U = 0.5                # Schematic geometric snap tolerance
SCREW_HEAD_RADIUS_U = 12.0          # ~6.1 mm diameter M3 screw-head keepout

CANONICAL_RESISTORS_OHMS: dict[str, tuple[float, str]] = {
    "R1": (100.0, "100Ω"),
    "R2": (100_000.0, "100kΩ"),
    "R3": (4_700.0, "4.7kΩ"),
    "R4": (4_700.0, "4.7kΩ"),
    "R5": (1_000.0, "1kΩ"),
    "R6": (0.12, "0.12Ω"),
}

CANONICAL_CAPACITORS_FARADS: dict[str, tuple[float, str]] = {
    "C1": (47e-6, "47µF"),
    "C2": (10e-6, "10µF"),
    "C3": (0.1e-6, "0.1µF"),
    "C4": (0.1e-6, "0.1µF"),
    "C5": (10e-6, "10µF"),
}

CANONICAL_PART_IDENTIFIERS: dict[str, str] = {
    "U1": "ESP32-C3",
    "U6": "MAX17048",
    "U7": "XC6220",
    "D1": "B220A",
    "Q1": "AO3401",
    "H1": "CN3791",
    "H2": "BMS",
}

_SI_OHM_MULT: dict[str, float] = {
    "": 1.0,
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "K": 1e3,
    "M": 1e6,
    "G": 1e9,
}

_SI_FARAD_MULT: dict[str, float] = {
    "": 1.0,
    "p": 1e-12,
    "n": 1e-9,
    "u": 1e-6,
    "m": 1e-3,
    "k": 1e3,
    "K": 1e3,
    "M": 1e6,
}


def parse_resistance_ohms(value: str) -> float | None:
    """Parse resistance strings like '0.12Ω', '0.12 Ohm', '0.12R', '120mΩ', '4.7kΩ', '4k7'."""
    s = value.strip().replace("\u2126", "\u03a9").replace("\u03bc", "u").replace("\u00b5", "u")
    if not s:
        return None
    m_infix = re.fullmatch(r"(\d+)([RrKkMm])(\d+)", s)
    if m_infix:
        whole, sym, frac = m_infix.groups()
        num = float(f"{whole}.{frac}")
        mult = {"R": 1.0, "r": 1.0, "K": 1e3, "k": 1e3, "M": 1e6, "m": 1e-3}[sym]
        return num * mult
    m_std = re.fullmatch(
        r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([pnumkKMG]?)\s*(?:\u03a9|[Oo][Hh][Mm][Ss]?|[Rr])?",
        s,
    )
    if not m_std:
        return None
    num_str, prefix = m_std.groups()
    num = float(num_str)
    if not math.isfinite(num) or num < 0:
        return None
    return num * _SI_OHM_MULT[prefix]


def parse_capacitance_farads(value: str) -> float | None:
    """Parse capacitance strings like '47µF', '10uF', '0.1µF', '100nF'."""
    s = value.strip().replace("\u03bc", "u").replace("\u00b5", "u")
    if not s:
        return None
    m_std = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([pnumkKM]?)\s*[Ff]", s)
    if not m_std:
        return None
    num_str, prefix = m_std.groups()
    num = float(num_str)
    if not math.isfinite(num) or num < 0:
        return None
    return num * _SI_FARAD_MULT[prefix]


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class SchPin:
    component: str
    number: str
    name: str
    elec_type: str
    dot_x: float
    dot_y: float
    gid: str


@dataclass
class SchComponent:
    designator: str
    value: str
    package: str
    x: float
    y: float
    rotation: float
    gid: str
    attributes: dict[str, str]
    pins: dict[str, SchPin] = field(default_factory=dict)


@dataclass
class SchWire:
    points: list[tuple[float, float]]
    gid: str


@dataclass
class SchPointObj:
    x: float
    y: float
    gid: str
    label: str = ""


@dataclass
class SchematicModel:
    head: dict[str, Any]
    canvas_fields: list[str]
    bbox: dict[str, Any]
    components: dict[str, SchComponent]
    wires: list[SchWire]
    junctions: list[SchPointObj]
    net_labels: list[SchPointObj]
    net_flags: list[SchPointObj]
    no_connects: list[SchPointObj]
    gids: list[str]


@dataclass
class PcbPad:
    component: str  # "" for top-level NPTH mounting holes
    shape: str      # ELLIPSE, RECT, OVAL, POLYGON
    cx: float
    cy: float
    w: float
    h: float
    layer: str
    net: str
    number: str
    hole_radius: float
    rotation: float
    plated: str
    gid: str


@dataclass
class PcbTrack:
    stroke_width: float
    layer: str
    net: str
    points: list[tuple[float, float]]
    gid: str
    component: str = ""


@dataclass
class PcbVia:
    cx: float
    cy: float
    diam: float
    net: str
    hole_radius: float
    gid: str


@dataclass
class PcbCircle:
    cx: float
    cy: float
    r: float
    stroke_width: float
    layer: str
    gid: str
    component: str = ""


@dataclass
class PcbComponent:
    designator: str
    value: str
    package: str
    x: float
    y: float
    rotation: float
    gid: str
    attributes: dict[str, str]
    pads: dict[str, PcbPad] = field(default_factory=dict)
    silk_tracks: list[PcbTrack] = field(default_factory=list)
    silk_circles: list[PcbCircle] = field(default_factory=list)


@dataclass
class PcbModel:
    head: dict[str, Any]
    canvas_fields: list[str]
    layers: list[str]
    bbox: dict[str, Any]
    components: dict[str, PcbComponent]
    top_pads: list[PcbPad]
    top_tracks: list[PcbTrack]
    vias: list[PcbVia]
    holes: list[tuple[float, float, float, str]]  # (cx, cy, diam_or_r, gid)
    gids: list[str]


@dataclass
class VerificationResult:
    ok: bool
    errors: list[str]
    warnings: list[str]
    sch_netlist: dict[str, set[tuple[str, str]]]
    pcb_netlist: dict[str, set[tuple[str, str]]]
    summary: str


# ---------------------------------------------------------------------------
# Union-Find & Attribute Parsing Helpers
# ---------------------------------------------------------------------------

class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))
        self.rank = [0] * n

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def _parse_float(val: str, context: str) -> float:
    try:
        f = float(val)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Non-numeric coordinate/dimension '{val}' in {context}") from exc
    if not math.isfinite(f):
        raise ValueError(f"Non-finite number '{val}' in {context}")
    return f


def _parse_attributes(attr_str: str) -> dict[str, str]:
    tokens = attr_str.split("`")
    out: dict[str, str] = {}
    for i in range(0, len(tokens) - 1, 2):
        k = tokens[i].strip()
        v = tokens[i + 1].strip()
        if k:
            out[k] = v
    return out


def _parse_points(pts_str: str, context: str) -> list[tuple[float, float]]:
    parts = [p for p in pts_str.strip().split() if p]
    if len(parts) < 4 or len(parts) % 2 != 0:
        raise ValueError(f"Invalid point list '{pts_str}' in {context}")
    pts: list[tuple[float, float]] = []
    for i in range(0, len(parts), 2):
        pts.append((_parse_float(parts[i], context), _parse_float(parts[i + 1], context)))
    return pts


def _extract_gids_from_fragment(frag: str) -> list[str]:
    return re.findall(r"\bgge\d+\b", frag)


# ---------------------------------------------------------------------------
# Computational Geometry Primitives (2D Exact Euclidean Distance)
# ---------------------------------------------------------------------------

def _dist_pt_pt(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def dist_pt_seg(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    vx, vy = b[0] - a[0], b[1] - a[1]
    wx, wy = p[0] - a[0], p[1] - a[1]
    len_sq = vx * vx + vy * vy
    if len_sq <= 1e-12:
        return math.hypot(wx, wy)
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / len_sq))
    proj_x = a[0] + t * vx
    proj_y = a[1] + t * vy
    return math.hypot(p[0] - proj_x, p[1] - proj_y)


def _orient(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float], eps: float = 1e-9) -> bool:
    return (
        min(a[0], b[0]) - eps <= c[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= c[1] <= max(a[1], b[1]) + eps
    )


def segments_intersect(
    a1: tuple[float, float], a2: tuple[float, float],
    b1: tuple[float, float], b2: tuple[float, float],
) -> bool:
    o1 = _orient(a1, a2, b1)
    o2 = _orient(a1, a2, b2)
    o3 = _orient(b1, b2, a1)
    o4 = _orient(b1, b2, a2)
    eps = 1e-9
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    if abs(o1) <= eps and _on_segment(a1, a2, b1, eps):
        return True
    if abs(o2) <= eps and _on_segment(a1, a2, b2, eps):
        return True
    if abs(o3) <= eps and _on_segment(b1, b2, a1, eps):
        return True
    if abs(o4) <= eps and _on_segment(b1, b2, a2, eps):
        return True
    return False


def dist_seg_seg(
    a1: tuple[float, float], a2: tuple[float, float],
    b1: tuple[float, float], b2: tuple[float, float],
) -> float:
    if segments_intersect(a1, a2, b1, b2):
        return 0.0
    return min(
        dist_pt_seg(a1, b1, b2),
        dist_pt_seg(a2, b1, b2),
        dist_pt_seg(b1, a1, a2),
        dist_pt_seg(b2, a1, a2),
    )


@dataclass(frozen=True)
class OBB:
    cx: float
    cy: float
    hx: float  # half-width along local X
    hy: float  # half-height along local Y
    rot_rad: float

    def corners(self) -> list[tuple[float, float]]:
        c, s = math.cos(self.rot_rad), math.sin(self.rot_rad)
        out: list[tuple[float, float]] = []
        for lx, ly in ((-self.hx, -self.hy), (self.hx, -self.hy), (self.hx, self.hy), (-self.hx, self.hy)):
            out.append((self.cx + lx * c - ly * s, self.cy + lx * s + ly * c))
        return out

    def edges(self) -> list[tuple[tuple[float, float], tuple[float, float]]]:
        pts = self.corners()
        return [(pts[i], pts[(i + 1) % 4]) for i in range(4)]


@dataclass(frozen=True)
class Capsule:
    a: tuple[float, float]
    b: tuple[float, float]
    r: float


@dataclass(frozen=True)
class Circle:
    c: tuple[float, float]
    r: float


def dist_pt_obb(p: tuple[float, float], obb: OBB) -> float:
    dx, dy = p[0] - obb.cx, p[1] - obb.cy
    c, s = math.cos(-obb.rot_rad), math.sin(-obb.rot_rad)
    lx = dx * c - dy * s
    ly = dx * s + dy * c
    qx = max(0.0, abs(lx) - obb.hx)
    qy = max(0.0, abs(ly) - obb.hy)
    return math.hypot(qx, qy)


def dist_seg_obb(a: tuple[float, float], b: tuple[float, float], obb: OBB) -> float:
    if dist_pt_obb(a, obb) == 0.0 or dist_pt_obb(b, obb) == 0.0:
        return 0.0
    best = min(dist_pt_obb(a, obb), dist_pt_obb(b, obb))
    for e1, e2 in obb.edges():
        if segments_intersect(a, b, e1, e2):
            return 0.0
        d = dist_seg_seg(a, b, e1, e2)
        if d < best:
            best = d
    return best


def dist_obb_obb(o1: OBB, o2: OBB) -> float:
    # Check if any corner is inside the other or any edges intersect
    c1 = o1.corners()
    c2 = o2.corners()
    for p in c1:
        if dist_pt_obb(p, o2) == 0.0:
            return 0.0
    for p in c2:
        if dist_pt_obb(p, o1) == 0.0:
            return 0.0
    e1s = o1.edges()
    e2s = o2.edges()
    for a1, a2 in e1s:
        for b1, b2 in e2s:
            if segments_intersect(a1, a2, b1, b2):
                return 0.0
    best = float("inf")
    for p in c1:
        best = min(best, dist_pt_obb(p, o2))
    for p in c2:
        best = min(best, dist_pt_obb(p, o1))
    return best


GeomShape = Circle | Capsule | OBB


def pad_to_geom(pad: PcbPad) -> GeomShape:
    rot_rad = math.radians(pad.rotation)
    if pad.shape == "ELLIPSE":
        if abs(pad.w - pad.h) <= 1e-4:
            return Circle((pad.cx, pad.cy), pad.w / 2.0)
        # Elongated ellipse -> capsule along major axis
        if pad.w > pad.h:
            r = pad.h / 2.0
            half = (pad.w - pad.h) / 2.0
            dx, dy = half * math.cos(rot_rad), half * math.sin(rot_rad)
        else:
            r = pad.w / 2.0
            half = (pad.h - pad.w) / 2.0
            dx, dy = -half * math.sin(rot_rad), half * math.cos(rot_rad)
        return Capsule((pad.cx - dx, pad.cy - dy), (pad.cx + dx, pad.cy + dy), r)
    if pad.shape == "OVAL":
        if pad.w >= pad.h:
            r = pad.h / 2.0
            half = max(0.0, (pad.w - pad.h) / 2.0)
            dx, dy = half * math.cos(rot_rad), half * math.sin(rot_rad)
        else:
            r = pad.w / 2.0
            half = max(0.0, (pad.h - pad.w) / 2.0)
            dx, dy = -half * math.sin(rot_rad), half * math.cos(rot_rad)
        return Capsule((pad.cx - dx, pad.cy - dy), (pad.cx + dx, pad.cy + dy), r)
    # RECT / POLYGON fallback as OBB
    return OBB(pad.cx, pad.cy, pad.w / 2.0, pad.h / 2.0, rot_rad)


def edge_distance(g1: GeomShape, g2: GeomShape) -> float:
    if isinstance(g1, Circle) and isinstance(g2, Circle):
        return _dist_pt_pt(g1.c, g2.c) - g1.r - g2.r
    if isinstance(g1, Circle) and isinstance(g2, Capsule):
        return dist_pt_seg(g1.c, g2.a, g2.b) - g1.r - g2.r
    if isinstance(g1, Capsule) and isinstance(g2, Circle):
        return dist_pt_seg(g2.c, g1.a, g1.b) - g1.r - g2.r
    if isinstance(g1, Circle) and isinstance(g2, OBB):
        return dist_pt_obb(g1.c, g2) - g1.r
    if isinstance(g1, OBB) and isinstance(g2, Circle):
        return dist_pt_obb(g2.c, g1) - g2.r
    if isinstance(g1, Capsule) and isinstance(g2, Capsule):
        return dist_seg_seg(g1.a, g1.b, g2.a, g2.b) - g1.r - g2.r
    if isinstance(g1, Capsule) and isinstance(g2, OBB):
        return dist_seg_obb(g1.a, g1.b, g2) - g1.r
    if isinstance(g1, OBB) and isinstance(g2, Capsule):
        return dist_seg_obb(g2.a, g2.b, g1) - g2.r
    if isinstance(g1, OBB) and isinstance(g2, OBB):
        return dist_obb_obb(g1, g2)
    raise TypeError(f"Unsupported geometry pair: {type(g1)} vs {type(g2)}")


def point_in_polygon(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / ((y2 - y1) + 1e-18) + x1):
            inside = not inside
    return inside


def polygon_area_signed(poly: list[tuple[float, float]]) -> float:
    area = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def layers_intersect(l1: str, l2: str) -> bool:
    if l1 == l2:
        return True
    if l1 == "11" and l2 in {"1", "2", "11"}:
        return True
    if l2 == "11" and l1 in {"1", "2", "11"}:
        return True
    return False


# ---------------------------------------------------------------------------
# EasyEDA Parsers
# ---------------------------------------------------------------------------

def parse_schematic(data: dict[str, Any]) -> SchematicModel:
    if not isinstance(data, dict):
        raise ValueError("Schematic JSON root must be an object")
    head = data.get("head")
    if not isinstance(head, dict):
        raise ValueError("Schematic missing 'head' object")
    canvas = data.get("canvas", "")
    if not isinstance(canvas, str):
        raise ValueError("Schematic 'canvas' must be a string")
    canvas_fields = canvas.split("~")
    bbox = data.get("BBOX")
    if not isinstance(bbox, dict):
        raise ValueError("Schematic missing 'BBOX' object")
    shapes = data.get("shape")
    if not isinstance(shapes, list):
        raise ValueError("Schematic missing 'shape' array")

    components: dict[str, SchComponent] = {}
    wires: list[SchWire] = []
    junctions: list[SchPointObj] = []
    net_labels: list[SchPointObj] = []
    net_flags: list[SchPointObj] = []
    no_connects: list[SchPointObj] = []
    gids: list[str] = []

    for idx, entry in enumerate(shapes):
        if not isinstance(entry, str):
            raise ValueError(f"Schematic shape[{idx}] is not a string")
        gids.extend(_extract_gids_from_fragment(entry))

        if entry.startswith("LIB~"):
            children = entry.split("#@$")
            header = children[0].split("~")
            if len(header) < 7:
                raise ValueError(f"Malformed schematic LIB~ header at shape[{idx}]")
            lx = _parse_float(header[1], f"sch LIB[{idx}].x")
            ly = _parse_float(header[2], f"sch LIB[{idx}].y")
            attrs = _parse_attributes(header[3])
            rot = _parse_float(header[4] or "0", f"sch LIB[{idx}].rot")
            gid = header[6]
            pkg = attrs.get("package", "")
            val = attrs.get("name", "")
            desig = ""
            pins: dict[str, SchPin] = {}
            for ch in children[1:]:
                if ch.startswith("T~"):
                    tf = ch.split("~")
                    if len(tf) >= 15:
                        mark = tf[1]
                        txt = tf[12]
                        if mark == "P":
                            desig = txt.strip()
                        elif mark == "N" and not val:
                            val = txt.strip()
                elif ch.startswith("P~"):
                    segs = ch.split("^^")
                    if len(segs) < 5:
                        raise ValueError(f"Malformed P~ pin inside schematic LIB[{idx}]")
                    p0 = segs[0].split("~")
                    p1 = segs[1].split("~")
                    p3 = segs[3].split("~")
                    elec_type = p0[2]
                    spice_pin = p0[3].strip()
                    dot_x = _parse_float(p1[0], f"sch P~ dotX in {desig or idx}")
                    dot_y = _parse_float(p1[1], f"sch P~ dotY in {desig or idx}")
                    pin_gid = p0[7] if len(p0) > 7 else ""
                    pin_name = p3[4].strip() if len(p3) > 4 else ""
                    if not spice_pin:
                        raise ValueError(f"Empty spicePin in schematic LIB[{idx}]")
                    if spice_pin in pins:
                        raise ValueError(f"Duplicate pin '{spice_pin}' on schematic component '{desig}'")
                    pins[spice_pin] = SchPin(
                        component=desig,
                        number=spice_pin,
                        name=pin_name,
                        elec_type=elec_type,
                        dot_x=dot_x,
                        dot_y=dot_y,
                        gid=pin_gid,
                    )
            if not desig:
                raise ValueError(f"Schematic LIB~ at shape[{idx}] missing T~P~ designator")
            if desig in components:
                raise ValueError(f"Duplicate schematic designator '{desig}'")
            for p in pins.values():
                p.component = desig
            components[desig] = SchComponent(
                designator=desig,
                value=val,
                package=pkg,
                x=lx,
                y=ly,
                rotation=rot,
                gid=gid,
                attributes=attrs,
                pins=pins,
            )

        elif entry.startswith("W~"):
            wf = entry.split("~")
            if len(wf) < 7:
                raise ValueError(f"Malformed W~ at shape[{idx}]")
            pts = _parse_points(wf[1], f"sch W[{idx}]")
            wires.append(SchWire(points=pts, gid=wf[6]))

        elif entry.startswith("J~"):
            jf = entry.split("~")
            if len(jf) < 6:
                raise ValueError(f"Malformed J~ at shape[{idx}]")
            jx = _parse_float(jf[1], f"sch J[{idx}].x")
            jy = _parse_float(jf[2], f"sch J[{idx}].y")
            junctions.append(SchPointObj(x=jx, y=jy, gid=jf[5]))

        elif entry.startswith("N~"):
            nf = entry.split("~")
            if len(nf) < 7:
                raise ValueError(f"Malformed N~ at shape[{idx}]")
            nx = _parse_float(nf[1], f"sch N[{idx}].x")
            ny = _parse_float(nf[2], f"sch N[{idx}].y")
            net_name = nf[5].strip()
            net_labels.append(SchPointObj(x=nx, y=ny, gid=nf[6], label=net_name))

        elif entry.startswith("F~"):
            segs = entry.split("^^")
            if len(segs) < 3:
                raise ValueError(f"Malformed F~ at shape[{idx}]")
            f0 = segs[0].split("~")
            f1 = segs[1].split("~")
            f2 = segs[2].split("~")
            fx = _parse_float(f1[0], f"sch F[{idx}].dotX")
            fy = _parse_float(f1[1], f"sch F[{idx}].dotY")
            net_name = f2[0].strip()
            gid = f0[5] if len(f0) > 5 else ""
            net_flags.append(SchPointObj(x=fx, y=fy, gid=gid, label=net_name))

        elif entry.startswith("O~"):
            of = entry.split("~")
            if len(of) < 4:
                raise ValueError(f"Malformed O~ at shape[{idx}]")
            ox = _parse_float(of[1], f"sch O[{idx}].x")
            oy = _parse_float(of[2], f"sch O[{idx}].y")
            no_connects.append(SchPointObj(x=ox, y=oy, gid=of[3]))

    return SchematicModel(
        head=head,
        canvas_fields=canvas_fields,
        bbox=bbox,
        components=components,
        wires=wires,
        junctions=junctions,
        net_labels=net_labels,
        net_flags=net_flags,
        no_connects=no_connects,
        gids=gids,
    )


def _parse_pcb_pad(pf: list[str], comp: str, context: str) -> PcbPad:
    if len(pf) < 16:
        raise ValueError(f"Malformed PAD~ ({len(pf)} fields) in {context}")
    return PcbPad(
        component=comp,
        shape=pf[1],
        cx=_parse_float(pf[2], f"{context}.cx"),
        cy=_parse_float(pf[3], f"{context}.cy"),
        w=_parse_float(pf[4], f"{context}.w"),
        h=_parse_float(pf[5], f"{context}.h"),
        layer=pf[6],
        net=pf[7].strip(),
        number=pf[8].strip(),
        hole_radius=_parse_float(pf[9] or "0", f"{context}.holeRadius"),
        rotation=_parse_float(pf[11] or "0", f"{context}.rot"),
        gid=pf[12],
        plated=pf[15].strip() or "Y",
    )


def parse_pcb(data: dict[str, Any]) -> PcbModel:
    if not isinstance(data, dict):
        raise ValueError("PCB JSON root must be an object")
    head = data.get("head")
    if not isinstance(head, dict):
        raise ValueError("PCB missing 'head' object")
    canvas = data.get("canvas", "")
    if not isinstance(canvas, str):
        raise ValueError("PCB 'canvas' must be a string")
    canvas_fields = canvas.split("~")
    layers = data.get("layers")
    if not isinstance(layers, list):
        raise ValueError("PCB missing 'layers' array")
    bbox = data.get("BBOX")
    if not isinstance(bbox, dict):
        raise ValueError("PCB missing 'BBOX' object")
    shapes = data.get("shape")
    if not isinstance(shapes, list):
        raise ValueError("PCB missing 'shape' array")

    components: dict[str, PcbComponent] = {}
    top_pads: list[PcbPad] = []
    top_tracks: list[PcbTrack] = []
    vias: list[PcbVia] = []
    holes: list[tuple[float, float, float, str]] = []
    gids: list[str] = []

    for idx, entry in enumerate(shapes):
        if not isinstance(entry, str):
            raise ValueError(f"PCB shape[{idx}] is not a string")
        gids.extend(_extract_gids_from_fragment(entry))

        if entry.startswith("LIB~"):
            children = entry.split("#@$")
            header = children[0].split("~")
            if len(header) < 7:
                raise ValueError(f"Malformed PCB LIB~ header at shape[{idx}]")
            lx = _parse_float(header[1], f"pcb LIB[{idx}].x")
            ly = _parse_float(header[2], f"pcb LIB[{idx}].y")
            attrs = _parse_attributes(header[3])
            rot = _parse_float(header[4] or "0", f"pcb LIB[{idx}].rot")
            gid = header[6]
            pkg = attrs.get("package", "")
            val = attrs.get("name", "")
            desig = ""
            temp_pads: list[PcbPad] = []
            temp_tracks: list[PcbTrack] = []
            temp_circles: list[PcbCircle] = []

            for ch in children[1:]:
                if ch.startswith("TEXT~"):
                    tf = ch.split("~")
                    if len(tf) >= 14:
                        if tf[1] == "P":
                            desig = tf[10].strip()
                        elif tf[1] == "N" and not val:
                            val = tf[10].strip()
                elif ch.startswith("PAD~"):
                    pf = ch.split("~")
                    temp_pads.append(_parse_pcb_pad(pf, "", f"pcb LIB[{idx}] PAD"))
                elif ch.startswith("TRACK~"):
                    tf = ch.split("~")
                    if len(tf) < 6:
                        raise ValueError(f"Malformed child TRACK~ in pcb LIB[{idx}]")
                    sw = _parse_float(tf[1], f"pcb LIB[{idx}] TRACK.w")
                    pts = _parse_points(tf[4], f"pcb LIB[{idx}] TRACK.pts")
                    temp_tracks.append(PcbTrack(stroke_width=sw, layer=tf[2], net=tf[3].strip(), points=pts, gid=tf[5]))
                elif ch.startswith("CIRCLE~"):
                    cf = ch.split("~")
                    if len(cf) < 7:
                        raise ValueError(f"Malformed child CIRCLE~ in pcb LIB[{idx}]")
                    temp_circles.append(
                        PcbCircle(
                            cx=_parse_float(cf[1], f"pcb LIB[{idx}] CIRCLE.cx"),
                            cy=_parse_float(cf[2], f"pcb LIB[{idx}] CIRCLE.cy"),
                            r=_parse_float(cf[3], f"pcb LIB[{idx}] CIRCLE.r"),
                            stroke_width=_parse_float(cf[4], f"pcb LIB[{idx}] CIRCLE.w"),
                            layer=cf[5],
                            gid=cf[6],
                        )
                    )

            if not desig:
                raise ValueError(f"PCB LIB~ at shape[{idx}] missing TEXT~P~ designator")
            if desig in components:
                raise ValueError(f"Duplicate PCB designator '{desig}'")

            pads_dict: dict[str, PcbPad] = {}
            for p in temp_pads:
                p.component = desig
                if p.number in pads_dict:
                    raise ValueError(f"Duplicate pad number '{p.number}' in PCB component '{desig}'")
                pads_dict[p.number] = p
            for tr in temp_tracks:
                tr.component = desig
            for ci in temp_circles:
                ci.component = desig

            components[desig] = PcbComponent(
                designator=desig,
                value=val,
                package=pkg,
                x=lx,
                y=ly,
                rotation=rot,
                gid=gid,
                attributes=attrs,
                pads=pads_dict,
                silk_tracks=temp_tracks,
                silk_circles=temp_circles,
            )

        elif entry.startswith("PAD~"):
            pf = entry.split("~")
            top_pads.append(_parse_pcb_pad(pf, "", f"pcb top PAD[{idx}]"))

        elif entry.startswith("TRACK~"):
            tf = entry.split("~")
            if len(tf) < 6:
                raise ValueError(f"Malformed TRACK~ at shape[{idx}]")
            sw = _parse_float(tf[1], f"pcb TRACK[{idx}].w")
            pts = _parse_points(tf[4], f"pcb TRACK[{idx}].pts")
            top_tracks.append(PcbTrack(stroke_width=sw, layer=tf[2], net=tf[3].strip(), points=pts, gid=tf[5]))

        elif entry.startswith("VIA~"):
            vf = entry.split("~")
            if len(vf) < 7:
                raise ValueError(f"Malformed VIA~ at shape[{idx}]")
            vias.append(
                PcbVia(
                    cx=_parse_float(vf[1], f"pcb VIA[{idx}].cx"),
                    cy=_parse_float(vf[2], f"pcb VIA[{idx}].cy"),
                    diam=_parse_float(vf[3], f"pcb VIA[{idx}].diam"),
                    net=vf[4].strip(),
                    hole_radius=_parse_float(vf[5], f"pcb VIA[{idx}].holeR"),
                    gid=vf[6],
                )
            )

        elif entry.startswith("HOLE~"):
            hf = entry.split("~")
            if len(hf) < 5:
                raise ValueError(f"Malformed HOLE~ at shape[{idx}]")
            holes.append((
                _parse_float(hf[1], f"pcb HOLE[{idx}].cx"),
                _parse_float(hf[2], f"pcb HOLE[{idx}].cy"),
                _parse_float(hf[3], f"pcb HOLE[{idx}].size"),
                hf[4],
            ))

    return PcbModel(
        head=head,
        canvas_fields=canvas_fields,
        layers=layers,
        bbox=bbox,
        components=components,
        top_pads=top_pads,
        top_tracks=top_tracks,
        vias=vias,
        holes=holes,
        gids=gids,
    )


# ---------------------------------------------------------------------------
# Schema & Inventory Verification
# ---------------------------------------------------------------------------

def verify_schema(sch: SchematicModel, pcb: PcbModel) -> list[str]:
    errors: list[str] = []

    # Schematic schema
    if str(sch.head.get("docType")) != "1":
        errors.append(f"Schematic head.docType must be '1', got {sch.head.get('docType')!r}")
    if not sch.head.get("editorVersion"):
        errors.append("Schematic head.editorVersion is missing or empty")
    if len(sch.canvas_fields) != 15 or sch.canvas_fields[0] != "CA":
        errors.append(f"Schematic canvas CA~ must have 15 fields, got {len(sch.canvas_fields)}")
    for k in ("x", "y", "width", "height"):
        if k not in sch.bbox or not isinstance(sch.bbox[k], (int, float)):
            errors.append(f"Schematic BBOX missing numeric '{k}'")
    if sch.bbox.get("width", 0) <= 0 or sch.bbox.get("height", 0) <= 0:
        errors.append("Schematic BBOX width and height must be > 0")

    # PCB schema
    if str(pcb.head.get("docType")) != "3":
        errors.append(f"PCB head.docType must be '3', got {pcb.head.get('docType')!r}")
    if not pcb.head.get("editorVersion"):
        errors.append("PCB head.editorVersion is missing or empty")
    if len(pcb.canvas_fields) not in (18, 19) or pcb.canvas_fields[0] != "CA":
        errors.append(f"PCB canvas CA~ must have 18 or 19 fields, got {len(pcb.canvas_fields)}")
    layer_ids = {l.split("~", 1)[0] for l in pcb.layers if isinstance(l, str) and "~" in l}
    for req_lid in ("1", "2", "3", "10", "11", "12"):
        if req_lid not in layer_ids:
            errors.append(f"PCB layers missing required layerId '{req_lid}'")
    for k in ("x", "y", "width", "height"):
        if k not in pcb.bbox or not isinstance(pcb.bbox[k], (int, float)):
            errors.append(f"PCB BBOX missing numeric '{k}'")
    if pcb.bbox.get("width", 0) <= 0 or pcb.bbox.get("height", 0) <= 0:
        errors.append("PCB BBOX width and height must be > 0")

    # Unique gIds
    if len(sch.gids) != len(set(sch.gids)):
        seen: set[str] = set()
        dups = {g for g in sch.gids if g in seen or seen.add(g)}  # type: ignore[func-returns-value]
        errors.append(f"Duplicate gIds in schematic: {sorted(dups)[:10]}")
    if len(pcb.gids) != len(set(pcb.gids)):
        seen_p: set[str] = set()
        dups_p = {g for g in pcb.gids if g in seen_p or seen_p.add(g)}  # type: ignore[func-returns-value]
        errors.append(f"Duplicate gIds in PCB: {sorted(dups_p)[:10]}")

    return errors


def verify_canonical_component_values(components: dict[str, Any], domain: str) -> list[str]:
    """Verify exact numeric/unit values and canonical part identifiers for components."""
    errors: list[str] = []

    for desig, (expected_ohms, label) in sorted(CANONICAL_RESISTORS_OHMS.items()):
        comp = components.get(desig)
        if comp is None:
            continue
        parsed = parse_resistance_ohms(comp.value)
        if parsed is None or not math.isclose(parsed, expected_ohms, rel_tol=1e-6, abs_tol=0.0):
            errors.append(
                f"[{domain}] Canonical value mismatch for '{desig}': expected {label} ({expected_ohms} Ohm), got {comp.value!r}"
            )

    for desig, (expected_f, label) in sorted(CANONICAL_CAPACITORS_FARADS.items()):
        comp = components.get(desig)
        if comp is None:
            continue
        parsed = parse_capacitance_farads(comp.value)
        if parsed is None or not math.isclose(parsed, expected_f, rel_tol=1e-6, abs_tol=0.0):
            errors.append(
                f"[{domain}] Canonical value mismatch for '{desig}': expected {label} ({expected_f} F), got {comp.value!r}"
            )

    for desig, token in sorted(CANONICAL_PART_IDENTIFIERS.items()):
        comp = components.get(desig)
        if comp is None:
            continue
        if token.upper() not in comp.value.upper():
            errors.append(
                f"[{domain}] Canonical part mismatch for '{desig}': expected reference to '{token}', got {comp.value!r}"
            )

    return errors


def verify_inventory_and_parity(sch: SchematicModel, pcb: PcbModel) -> list[str]:
    errors: list[str] = []

    sch_desigs = set(sch.components.keys())
    pcb_desigs = set(pcb.components.keys())

    for bad in FORBIDDEN_DESIGNATORS:
        if bad in sch_desigs:
            errors.append(f"Legacy designator '{bad}' must not exist in schematic")
        if bad in pcb_desigs:
            errors.append(f"Legacy designator '{bad}' must not exist in PCB")

    if sch_desigs != CANONICAL_COMPONENTS:
        missing = sorted(CANONICAL_COMPONENTS - sch_desigs)
        extra = sorted(sch_desigs - CANONICAL_COMPONENTS)
        errors.append(f"Schematic component set mismatch: missing={missing}, extra={extra}")

    if pcb_desigs != CANONICAL_COMPONENTS:
        missing = sorted(CANONICAL_COMPONENTS - pcb_desigs)
        extra = sorted(pcb_desigs - CANONICAL_COMPONENTS)
        errors.append(f"PCB component set mismatch: missing={missing}, extra={extra}")

    for desig in sorted(sch_desigs & pcb_desigs):
        sc = sch.components[desig]
        pc = pcb.components[desig]
        if not sc.package or not pc.package:
            errors.append(f"Component '{desig}' missing package attribute (sch={sc.package!r}, pcb={pc.package!r})")
        elif sc.package != pc.package:
            errors.append(f"Package mismatch for '{desig}': schematic={sc.package!r} vs PCB={pc.package!r}")

        if not sc.value or not pc.value:
            errors.append(f"Component '{desig}' missing value/name (sch={sc.value!r}, pcb={pc.value!r})")
        elif sc.value != pc.value:
            errors.append(f"Value mismatch for '{desig}': schematic={sc.value!r} vs PCB={pc.value!r}")

        sch_pins = set(sc.pins.keys())
        pcb_pads = set(pc.pads.keys())
        if sch_pins != pcb_pads:
            errors.append(
                f"Pin/pad number mismatch for '{desig}': "
                f"sch_only={sorted(sch_pins - pcb_pads)}, pcb_only={sorted(pcb_pads - sch_pins)}"
            )

    errors.extend(verify_canonical_component_values(sch.components, "Schematic"))
    errors.extend(verify_canonical_component_values(pcb.components, "PCB"))

    return errors


# ---------------------------------------------------------------------------
# Schematic Geometric Netlist Extractor
# ---------------------------------------------------------------------------

def extract_schematic_netlist(sch: SchematicModel) -> tuple[dict[str, set[tuple[str, str]]], list[str]]:
    """Extract electrical netlist via geometric Union-Find over P~, W~, J~, N~, F~, O~."""
    errors: list[str] = []

    # Collect all geometric point nodes:
    # ("pin", (comp, num), (x, y))
    # ("wpt", wire_idx, (x, y))
    # ("j", idx, (x, y))
    # ("n", idx, (x, y), net_name)
    # ("f", idx, (x, y), net_name)
    nodes: list[tuple[str, Any, tuple[float, float]]] = []
    pin_node_idx: dict[tuple[str, str], int] = {}
    wire_vertex_indices: list[list[int]] = []

    for desig, comp in sorted(sch.components.items()):
        for pnum, pin in sorted(comp.pins.items()):
            idx = len(nodes)
            nodes.append(("pin", (desig, pnum), (pin.dot_x, pin.dot_y)))
            pin_node_idx[(desig, pnum)] = idx

    for wi, w in enumerate(sch.wires):
        v_indices: list[int] = []
        for pt in w.points:
            idx = len(nodes)
            nodes.append(("wpt", wi, pt))
            v_indices.append(idx)
        wire_vertex_indices.append(v_indices)

    j_indices: list[int] = []
    for ji, j in enumerate(sch.junctions):
        idx = len(nodes)
        nodes.append(("j", ji, (j.x, j.y)))
        j_indices.append(idx)

    label_indices: list[tuple[int, str]] = []
    for ni, n in enumerate(sch.net_labels):
        idx = len(nodes)
        nodes.append(("n", ni, (n.x, n.y)))
        label_indices.append((idx, n.label))

    for fi, f in enumerate(sch.net_flags):
        idx = len(nodes)
        nodes.append(("f", fi, (f.x, f.y)))
        label_indices.append((idx, f.label))

    uf = UnionFind(len(nodes))

    # 1. Connect consecutive vertices of each W~ polyline
    for v_indices in wire_vertex_indices:
        for i in range(len(v_indices) - 1):
            uf.union(v_indices[i], v_indices[i + 1])

    # 2. Connect coincident points (P~, W~ vertices, J~, N~, F~) within snap tol
    for i in range(len(nodes)):
        pi = nodes[i][2]
        for j in range(i + 1, len(nodes)):
            pj = nodes[j][2]
            if _dist_pt_pt(pi, pj) <= SCH_SNAP_TOL_U:
                uf.union(i, j)

    # 3. Connect P~, J~, N~, F~ onto any W~ segment they lie on (NOT bare W~ crossing W~)
    attachable_indices = [
        i for i, node in enumerate(nodes) if node[0] in {"pin", "j", "n", "f"}
    ]
    for ni in attachable_indices:
        pt = nodes[ni][2]
        for wi, w in enumerate(sch.wires):
            v_indices = wire_vertex_indices[wi]
            for si in range(len(w.points) - 1):
                if dist_pt_seg(pt, w.points[si], w.points[si + 1]) <= SCH_SNAP_TOL_U:
                    uf.union(ni, v_indices[si])

    # 4. Identify NC pins via O~ markers
    nc_pins: set[tuple[str, str]] = set()
    for nc in sch.no_connects:
        matched = False
        for key, pidx in pin_node_idx.items():
            if _dist_pt_pt((nc.x, nc.y), nodes[pidx][2]) <= SCH_SNAP_TOL_U:
                nc_pins.add(key)
                matched = True
        if not matched:
            errors.append(f"Orphan O~ No-Connect marker at ({nc.x}, {nc.y}) not on any pin")

    # Ensure NC pins are not wired to anything else
    root_members: dict[int, list[int]] = defaultdict(list)
    for i in range(len(nodes)):
        root_members[uf.find(i)].append(i)

    for key in sorted(nc_pins):
        pidx = pin_node_idx[key]
        members = root_members[uf.find(pidx)]
        if len(members) > 1:
            errors.append(f"NC pin {key[0]}.{key[1]} is unexpectedly connected to other schematic elements")

    # 5. Merge global net labels / net flags with identical names, check for net-name conflicts
    root_names: dict[int, set[str]] = defaultdict(set)
    for lidx, name in label_indices:
        if not name:
            errors.append(f"Empty net name on label/flag at {nodes[lidx][2]}")
            continue
        root_names[uf.find(lidx)].add(name)

    for root, names in root_names.items():
        if len(names) > 1:
            errors.append(f"Shorted schematic net names on same connected wire graph: {sorted(names)}")

    # Group connected pins by net name (merging disjoint subgraphs sharing identical N~/F~ netName)
    netlist: dict[str, set[tuple[str, str]]] = defaultdict(set)
    unnamed_counter = 0

    # Map each UF root (that has >=1 non-NC pin) to its assigned net name
    seen_roots: set[int] = set()
    for key, pidx in sorted(pin_node_idx.items()):
        if key in nc_pins:
            continue
        r = uf.find(pidx)
        names = root_names.get(r, set())
        if len(names) == 1:
            nname = next(iter(names))
            netlist[nname].add(key)
        elif len(names) == 0:
            if r not in seen_roots:
                unnamed_counter += 1
            seen_roots.add(r)
            # Check if floating single pin or unnamed multi-pin wire
            pins_in_group = [
                nodes[m][1] for m in root_members[r] if nodes[m][0] == "pin"
            ]
            if len(pins_in_group) <= 1 and len(root_members[r]) == 1:
                errors.append(f"Floating unconnected non-NC schematic pin {key[0]}.{key[1]}")
            else:
                netlist[f"__UNNAMED_{r}"].add(key)

    for nname, pins in sorted(netlist.items()):
        if nname.startswith("__UNNAMED_"):
            errors.append(f"Unnamed schematic net containing pins {sorted(pins)}")
        if len(pins) < 2:
            errors.append(f"Single-pin schematic net '{nname}': {sorted(pins)}")

    if nc_pins != EXPECTED_NC_PINS:
        errors.append(
            f"Schematic NC pin set mismatch: missing={sorted(EXPECTED_NC_PINS - nc_pins)}, "
            f"extra={sorted(nc_pins - EXPECTED_NC_PINS)}"
        )

    return dict(netlist), errors


# ---------------------------------------------------------------------------
# PCB Netlist Extraction & Computational Geometry DRC
# ---------------------------------------------------------------------------

def extract_pcb_netlist(pcb: PcbModel) -> tuple[dict[str, set[tuple[str, str]]], list[str]]:
    errors: list[str] = []
    netlist: dict[str, set[tuple[str, str]]] = defaultdict(set)
    nc_pads: set[tuple[str, str]] = set()

    for desig, comp in sorted(pcb.components.items()):
        for pnum, pad in sorted(comp.pads.items()):
            if not pad.net:
                nc_pads.add((desig, pnum))
            else:
                netlist[pad.net].add((desig, pnum))

    if nc_pads != EXPECTED_NC_PINS:
        errors.append(
            f"PCB NC pad set mismatch: missing={sorted(EXPECTED_NC_PINS - nc_pads)}, "
            f"extra={sorted(nc_pads - EXPECTED_NC_PINS)}"
        )

    for nname, pads in sorted(netlist.items()):
        if len(pads) < 2:
            errors.append(f"Single-pad PCB net '{nname}': {sorted(pads)}")

    return dict(netlist), errors


def _extract_closed_board_outline(pcb: PcbModel) -> tuple[list[tuple[float, float]] | None, list[str]]:
    errors: list[str] = []
    outline_tracks = [tr for tr in pcb.top_tracks if tr.layer == "10"]
    if not outline_tracks:
        return None, ["PCB missing BoardOutLine TRACK~ on layerId '10'"]

    # Build vertex adjacency graph from all outline segments (snap within 0.05u)
    vertices: list[tuple[float, float]] = []
    edges: list[tuple[int, int]] = []

    def get_vid(pt: tuple[float, float]) -> int:
        for i, v in enumerate(vertices):
            if _dist_pt_pt(v, pt) <= CONNECT_TOL_U:
                return i
        vertices.append(pt)
        return len(vertices) - 1

    for tr in outline_tracks:
        for i in range(len(tr.points) - 1):
            v1 = get_vid(tr.points[i])
            v2 = get_vid(tr.points[i + 1])
            if v1 != v2:
                edges.append((v1, v2))

    if len(edges) < 3:
        return None, ["BoardOutLine must have at least 3 non-degenerate edges"]

    adj: dict[int, list[int]] = defaultdict(list)
    for u, v in edges:
        adj[u].append(v)
        adj[v].append(u)

    bad_deg = {v: len(nbrs) for v, nbrs in adj.items() if len(nbrs) != 2}
    if bad_deg:
        return None, [f"BoardOutLine is NOT a closed loop (vertices with degree != 2: {bad_deg})"]

    # Walk single cycle
    start = 0
    visited: list[int] = [start]
    prev = -1
    curr = start
    while True:
        nbrs = adj[curr]
        nxt = nbrs[0] if nbrs[0] != prev else nbrs[1]
        if nxt == start:
            break
        if nxt in visited:
            return None, ["BoardOutLine contains a premature/figure-8 cycle"]
        visited.append(nxt)
        prev, curr = curr, nxt

    if len(visited) != len(adj):
        return None, ["BoardOutLine consists of multiple disconnected loops"]

    poly = [vertices[v] for v in visited]
    area = abs(polygon_area_signed(poly))
    if area <= 1.0:
        return None, [f"BoardOutLine polygon area too small: {area}"]

    # Self-intersection check on non-adjacent edges
    n = len(poly)
    for i in range(n):
        a1, a2 = poly[i], poly[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            b1, b2 = poly[j], poly[(j + 1) % n]
            if segments_intersect(a1, a2, b1, b2):
                return None, ["BoardOutLine polygon self-intersects"]

    return poly, errors


def _outline_edge_dist(pt: tuple[float, float], poly: list[tuple[float, float]]) -> float:
    n = len(poly)
    return min(dist_pt_seg(pt, poly[i], poly[(i + 1) % n]) for i in range(n))


def _component_courtyard_obb(comp: PcbComponent) -> OBB:
    xs: list[float] = []
    ys: list[float] = []
    for pad in comp.pads.values():
        g = pad_to_geom(pad)
        if isinstance(g, Circle):
            xs.extend([g.c[0] - g.r, g.c[0] + g.r])
            ys.extend([g.c[1] - g.r, g.c[1] + g.r])
        elif isinstance(g, Capsule):
            xs.extend([min(g.a[0], g.b[0]) - g.r, max(g.a[0], g.b[0]) + g.r])
            ys.extend([min(g.a[1], g.b[1]) - g.r, max(g.a[1], g.b[1]) + g.r])
        else:
            for cx, cy in g.corners():
                xs.append(cx)
                ys.append(cy)
    for tr in comp.silk_tracks:
        for px, py in tr.points:
            xs.append(px)
            ys.append(py)
    for ci in comp.silk_circles:
        xs.extend([ci.cx - ci.r, ci.cx + ci.r])
        ys.extend([ci.cy - ci.r, ci.cy + ci.r])

    if not xs or not ys:
        return OBB(comp.x, comp.y, 1.0, 1.0, 0.0)
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    return OBB(
        cx=0.5 * (min_x + max_x),
        cy=0.5 * (min_y + max_y),
        hx=max(0.5, 0.5 * (max_x - min_x)),
        hy=max(0.5, 0.5 * (max_y - min_y)),
        rot_rad=0.0,
    )


def _capsule_inside_polygon(
    cap: Capsule,
    poly: list[tuple[float, float]],
    margin: float,
) -> tuple[bool, str]:
    if not point_in_polygon(cap.a, poly):
        return False, f"point {cap.a} lies outside BoardOutLine"
    if not point_in_polygon(cap.b, poly):
        return False, f"point {cap.b} lies outside BoardOutLine"
    n = len(poly)
    for i in range(n):
        p1, p2 = poly[i], poly[(i + 1) % n]
        if segments_intersect(cap.a, cap.b, p1, p2):
            return False, f"segment {cap.a}->{cap.b} crosses BoardOutLine edge {p1}->{p2}"
        d = dist_seg_seg(cap.a, cap.b, p1, p2) - cap.r
        if d < margin:
            return False, f"too close to BoardOutLine ({d:.3f}u < {margin}u)"
    return True, ""


def _obb_inside_polygon(
    obb: OBB,
    poly: list[tuple[float, float]],
    margin: float,
    strict: bool = False,
) -> tuple[bool, str]:
    for pt in obb.corners():
        if not point_in_polygon(pt, poly):
            return False, f"corner {pt} lies outside BoardOutLine"
    n = len(poly)
    for e1, e2 in obb.edges():
        for i in range(n):
            p1, p2 = poly[i], poly[(i + 1) % n]
            if segments_intersect(e1, e2, p1, p2):
                return False, f"edge {e1}->{e2} intersects BoardOutLine edge {p1}->{p2}"
            d = dist_seg_seg(e1, e2, p1, p2)
            if strict and d <= margin:
                return False, f"not strictly inside BoardOutLine ({d:.3f}u <= {margin}u)"
            if not strict and d < margin:
                return False, f"too close to BoardOutLine ({d:.3f}u < {margin}u)"
    return True, ""


def _verify_d1_cathode_silkscreen(pcb: PcbModel) -> list[str]:
    errors: list[str] = []
    d1 = pcb.components.get("D1")
    if d1 is None:
        return errors
    pad1 = d1.pads.get("1")
    pad2 = d1.pads.get("2")
    if pad1 is None or pad2 is None:
        return errors

    p1 = (pad1.cx, pad1.cy)
    p2 = (pad2.cx, pad2.cy)
    silk_tracks = [tr for tr in d1.silk_tracks if tr.layer in {"3", "4"} and len(tr.points) >= 2]
    if not silk_tracks:
        errors.append("PCB D1 missing silkscreen tracks for cathode polarity marker")
        return errors

    cathode_bars: list[PcbTrack] = []
    anode_markers: list[PcbTrack] = []
    for tr in silk_tracks:
        d_to_p1 = min(dist_pt_seg(p1, tr.points[i], tr.points[i + 1]) for i in range(len(tr.points) - 1))
        d_to_p2 = min(dist_pt_seg(p2, tr.points[i], tr.points[i + 1]) for i in range(len(tr.points) - 1))
        if d_to_p2 + 0.5 < d_to_p1:
            cathode_bars.append(tr)
        elif d_to_p1 + 0.5 < d_to_p2:
            if _dist_pt_pt(tr.points[0], tr.points[-1]) > CONNECT_TOL_U:
                anode_markers.append(tr)

    if not cathode_bars:
        errors.append(
            "PCB D1 missing silkscreen cathode bar closer to pad 2 (Cathode VIN_LDO) than pad 1 (Anode P+_SW)"
        )
    if anode_markers:
        errors.append(
            f"PCB D1 has flipped silkscreen cathode bar {[tr.gid for tr in anode_markers]} "
            "closer to pad 1 (Anode) than pad 2 (Cathode)"
        )
    return errors


def verify_pcb_drc(pcb: PcbModel) -> list[str]:
    errors: list[str] = []

    # 1. BoardOutLine closed loop
    poly, outline_errs = _extract_closed_board_outline(pcb)
    errors.extend(outline_errs)

    # Gather all copper primitives: (kind, label, layer, net, geom)
    copper: list[tuple[str, str, str, str, GeomShape]] = []
    mounting_holes: list[tuple[str, float, float, float]] = []

    for desig, comp in sorted(pcb.components.items()):
        for pnum, pad in sorted(comp.pads.items()):
            geom = pad_to_geom(pad)
            copper.append(("PAD", f"{desig}.{pnum}", pad.layer, pad.net, geom))
            if pad.hole_radius > 0 and pad.plated == "Y":
                ring = 0.5 * min(pad.w, pad.h) - pad.hole_radius
                if ring < MIN_ANNULAR_RING_U:
                    errors.append(
                        f"PTH pad {desig}.{pnum} annular ring {ring:.3f}u < {MIN_ANNULAR_RING_U}u"
                    )

    for idx, pad in enumerate(pcb.top_pads):
        if pad.plated == "N" and pad.hole_radius > 0:
            mounting_holes.append((pad.number or f"NPTH_{idx}", pad.cx, pad.cy, pad.hole_radius))
        else:
            if not pad.net:
                errors.append(f"Top-level copper PAD~ ({pad.gid}) on layer {pad.layer} has empty net")
            copper.append(("PAD", f"TOP_PAD_{idx}", pad.layer, pad.net, pad_to_geom(pad)))

    for idx, (hx, hy, hsize, _) in enumerate(pcb.holes):
        # Conservative radius estimate if HOLE~ is used
        mounting_holes.append((f"HOLE_{idx}", hx, hy, hsize))

    for tr in pcb.top_tracks:
        if tr.layer in {"1", "2", "11"}:
            if not tr.net:
                errors.append(f"Copper TRACK~ ({tr.gid}) on layer {tr.layer} has empty net")
            if tr.stroke_width < MIN_TRACE_WIDTH_U:
                errors.append(
                    f"Copper TRACK~ ({tr.gid}) net '{tr.net}' width {tr.stroke_width}u < {MIN_TRACE_WIDTH_U}u"
                )
            for si in range(len(tr.points) - 1):
                p1, p2 = tr.points[si], tr.points[si + 1]
                if _dist_pt_pt(p1, p2) > 1e-6:
                    copper.append(("TRACK", f"{tr.gid}[{si}]", tr.layer, tr.net, Capsule(p1, p2, tr.stroke_width / 2.0)))

    for via in pcb.vias:
        if not via.net:
            errors.append(f"VIA~ ({via.gid}) at ({via.cx}, {via.cy}) has empty net")
        ring = via.diam / 2.0 - via.hole_radius
        if ring < MIN_ANNULAR_RING_U:
            errors.append(f"VIA~ ({via.gid}) annular ring {ring:.3f}u < {MIN_ANNULAR_RING_U}u")
        copper.append(("VIA", via.gid, "11", via.net, Circle((via.cx, via.cy), via.diam / 2.0)))

    # 2. Containment inside BoardOutLine (handles convex and concave polygons)
    if poly is not None:
        for kind, lbl, _, _, geom in copper:
            if isinstance(geom, Circle):
                if not point_in_polygon(geom.c, poly):
                    errors.append(f"{kind} {lbl} point {geom.c} lies outside BoardOutLine")
                elif _outline_edge_dist(geom.c, poly) - geom.r < MIN_EDGE_MARGIN_U:
                    errors.append(f"{kind} {lbl} too close to BoardOutLine (< {MIN_EDGE_MARGIN_U}u)")
            elif isinstance(geom, Capsule):
                ok_cap, reason = _capsule_inside_polygon(geom, poly, MIN_EDGE_MARGIN_U)
                if not ok_cap:
                    errors.append(f"{kind} {lbl} {reason}")
            elif isinstance(geom, OBB):
                ok_obb, reason = _obb_inside_polygon(geom, poly, MIN_EDGE_MARGIN_U, strict=False)
                if not ok_obb:
                    errors.append(f"{kind} {lbl} {reason}")

        for mh_name, mx, my, mr in mounting_holes:
            if not point_in_polygon((mx, my), poly):
                errors.append(f"Mounting hole {mh_name} ({mx}, {my}) lies outside BoardOutLine")
            elif _outline_edge_dist((mx, my), poly) - mr < MIN_EDGE_MARGIN_U:
                errors.append(f"Mounting hole {mh_name} too close to BoardOutLine")

    # 3. Cross-net copper short / clearance checks
    n_cop = len(copper)
    for i in range(n_cop):
        k1, l1, lay1, net1, g1 = copper[i]
        for j in range(i + 1, n_cop):
            k2, l2, lay2, net2, g2 = copper[j]
            if net1 and net1 == net2:
                continue
            if not layers_intersect(lay1, lay2):
                continue
            d = edge_distance(g1, g2)
            if d < MIN_COPPER_CLEARANCE_U:
                errors.append(
                    f"Copper clearance violation ({d:.3f}u < {MIN_COPPER_CLEARANCE_U}u): "
                    f"{k1} {l1} (L{lay1}, net={net1!r}) vs {k2} {l2} (L{lay2}, net={net2!r})"
                )

    # 4. Geometric connectivity for EVERY net & copper primitive (rejects stubs & orphan nets)
    copper_by_net: dict[str, list[int]] = defaultdict(list)
    for idx, (_, _, _, net, _) in enumerate(copper):
        if net:
            copper_by_net[net].append(idx)

    for net, indices in sorted(copper_by_net.items()):
        pad_positions = [pos for pos, idx in enumerate(indices) if copper[idx][0] == "PAD"]
        if not pad_positions:
            orphan_labels = [f"{copper[idx][0]} {copper[idx][1]}" for idx in indices]
            errors.append(f"Orphan copper on PCB net '{net}' with 0 pads: {orphan_labels}")
            continue

        local_uf = UnionFind(len(indices))
        for a in range(len(indices)):
            ia = indices[a]
            _, _, lay_a, _, ga = copper[ia]
            for b in range(a + 1, len(indices)):
                ib = indices[b]
                _, _, lay_b, _, gb = copper[ib]
                if not layers_intersect(lay_a, lay_b):
                    continue
                if edge_distance(ga, gb) <= CONNECT_TOL_U:
                    local_uf.union(a, b)

        pad_roots = {local_uf.find(pos) for pos in pad_positions}
        if len(pad_roots) > 1:
            groups: dict[int, list[str]] = defaultdict(list)
            for pos in pad_positions:
                idx = indices[pos]
                groups[local_uf.find(pos)].append(copper[idx][1])
            errors.append(
                f"Unconnected PCB net '{net}': {len(pad_roots)} disconnected islands: {list(groups.values())}"
            )

        floating_labels = [
            f"{copper[indices[pos]][0]} {copper[indices[pos]][1]}"
            for pos in range(len(indices))
            if local_uf.find(pos) not in pad_roots
        ]
        if floating_labels:
            errors.append(
                f"Floating copper stub(s) on PCB net '{net}' disconnected from pads: {floating_labels}"
            )

    # 5. Mounting hole presence, drill clearance + screw-head keepout
    if len(mounting_holes) < 4:
        errors.append(f"Expected 4 M3 mounting holes on PCB, found {len(mounting_holes)}")
    for mh_name, mx, my, mr in mounting_holes:
        if mr < 5.9:
            errors.append(f"Mounting hole {mh_name} drill radius {mr:.3f}u too small for M3 (< 5.9u / 3.0mm)")
        hole_c = Circle((mx, my), mr)
        for kind, lbl, _, net, geom in copper:
            d = edge_distance(hole_c, geom)
            if d < MIN_HOLE_CLEARANCE_U:
                errors.append(
                    f"Mounting hole {mh_name} drill clearance violation ({d:.3f}u < {MIN_HOLE_CLEARANCE_U}u) "
                    f"against {kind} {lbl} (net={net!r})"
                )

    # 6. Component courtyard overlap, BoardOutLine containment & screw-head keepout check
    courtyards: list[tuple[str, OBB]] = [
        (desig, _component_courtyard_obb(comp))
        for desig, comp in sorted(pcb.components.items())
    ]
    for i in range(len(courtyards)):
        d1, obb1 = courtyards[i]
        if poly is not None:
            ok_cy, reason = _obb_inside_polygon(obb1, poly, 0.0, strict=True)
            if not ok_cy:
                errors.append(f"Component '{d1}' courtyard {reason}")
        for j in range(i + 1, len(courtyards)):
            d2, obb2 = courtyards[j]
            gap = dist_obb_obb(obb1, obb2)
            if gap <= 0.0:
                errors.append(f"Component courtyard overlap between '{d1}' and '{d2}'")
        for mh_name, mx, my, _ in mounting_holes:
            d_screw = dist_pt_obb((mx, my), obb1) - SCREW_HEAD_RADIUS_U
            if d_screw < 0.0:
                errors.append(
                    f"Component '{d1}' courtyard overlaps M3 screw-head keepout for '{mh_name}' ({d_screw:.2f}u)"
                )

    # 7. D1 cathode silkscreen bar orientation
    errors.extend(_verify_d1_cathode_silkscreen(pcb))

    return errors


# ---------------------------------------------------------------------------
# Six Critical Circuit Fixes & Equivalence Verification
# ---------------------------------------------------------------------------

def _net_of(netlist: dict[str, set[tuple[str, str]]], comp: str, pin: str) -> str | None:
    target = (comp, pin)
    for nname, pins in netlist.items():
        if target in pins:
            return nname
    return None


def _check_six_fixes_on_netlist(
    nl: dict[str, set[tuple[str, str]]],
    components: dict[str, Any],
    domain: str,
) -> list[str]:
    errors: list[str] = []

    def assert_same_net(pins: list[tuple[str, str]], desc: str, expected_name: str | None = None) -> str | None:
        found: list[tuple[tuple[str, str], str | None]] = [(p, _net_of(nl, p[0], p[1])) for p in pins]
        nets = {n for _, n in found}
        if None in nets or len(nets) != 1:
            errors.append(f"[{domain}] {desc}: expected single shared net, got {found}")
            return None
        n = next(iter(nets))
        if expected_name is not None and n != expected_name:
            errors.append(f"[{domain}] {desc}: expected net '{expected_name}', got '{n}'")
        return n

    # Fix 1: Solar cell U4 polarity
    solar_net = assert_same_net([("U4", "1"), ("H1", "1")], "Fix 1 Solar+ (U4.1 <-> H1.1)", "SOLAR+")
    gnd_net = assert_same_net(
        [("U4", "3"), ("H1", "2"), ("H1", "3"), ("H2", "2"), ("U1", "15"), ("U3", "4"), ("U7", "2")],
        "Fix 1/2 Common GND",
        "GND",
    )
    if solar_net and gnd_net and solar_net == gnd_net:
        errors.append(f"[{domain}] Fix 1 violated: SOLAR+ shorted to GND")
    if _net_of(nl, "U4", "2") is not None:
        errors.append(f"[{domain}] Fix 1: U4.2 should be NC")

    # Fix 3: MAX17048 U6 pin ties, RC filter, I2C pull-ups
    p_plus = assert_same_net([("H2", "1"), ("U6", "2"), ("R5", "1"), ("SW1", "1"), ("R6", "2")], "Fix 3/5/6 P+ bus", "P+")
    assert_same_net(
        [("U6", "1"), ("U6", "4"), ("U6", "6"), ("U6", "9"), ("C4", "2")],
        "Fix 3 MAX17048 GND pins (1,4,6,9) + C4.2",
        "GND",
    )
    u6_vdd = assert_same_net([("R5", "2"), ("C4", "1"), ("U6", "3")], "Fix 3 MAX17048 U6_VDD RC filter", "U6_VDD")
    if u6_vdd and p_plus and u6_vdd == p_plus:
        errors.append(f"[{domain}] Fix 3: R5 bypassed (U6_VDD == P+)")
    if _net_of(nl, "U6", "5") is not None:
        errors.append(f"[{domain}] Fix 3: U6.5 (ALRT#) should be NC")

    assert_same_net([("U1", "2"), ("U6", "8"), ("R3", "1")], "Fix 3 I2C_SDA (GPIO6 <-> U6.8 <-> R3.1)", "I2C_SDA")
    assert_same_net([("U1", "3"), ("U6", "7"), ("R4", "1")], "Fix 3 I2C_SCL (GPIO7 <-> U6.7 <-> R4.1)", "I2C_SCL")

    # Fix 4: High-side P-MOSFET Q1 sensor switch & UART
    assert_same_net([("U1", "1"), ("R1", "1")], "Fix 4 SENSOR_PWR_EN_N (GPIO5 <-> R1.1)", "SENSOR_PWR_EN_N")
    assert_same_net([("R1", "2"), ("R2", "1"), ("Q1", "1")], "Fix 4 Q1_GATE (R1.2 <-> R2.1 <-> Q1.1)", "Q1_GATE")
    assert_same_net([("Q1", "3"), ("U3", "1")], "Fix 4 U3_VCC high-side switched (Q1.3 <-> U3.1)", "U3_VCC")
    assert_same_net([("U1", "9"), ("U3", "3")], "Fix 4 UART_TX_ESP (GPIO0 <-> U3.RX)", "UART_TX_ESP")
    assert_same_net([("U1", "10"), ("U3", "2")], "Fix 4 UART_RX_ESP (GPIO1 <-> U3.TX)", "UART_RX_ESP")
    if "Q1" in components and "AO3401" not in components["Q1"].value.upper():
        errors.append(f"[{domain}] Fix 4: Q1 must be AO3401A P-MOSFET, got {components['Q1'].value!r}")

    # Fix 5: Battery switch SW1, Schottky D1, 3.3V LDO U7, MLCCs C1..C3, C5, U1.16 NC
    p_sw = assert_same_net([("SW1", "2"), ("D1", "1")], "Fix 5 P+_SW (SW1.2 <-> D1.1 Anode)", "P+_SW")
    vin_ldo = assert_same_net([("D1", "2"), ("C5", "1"), ("U7", "1"), ("U7", "3")], "Fix 5 VIN_LDO", "VIN_LDO")
    if len({n for n in (p_plus, p_sw, vin_ldo) if n}) != 3:
        errors.append(f"[{domain}] Fix 5: P+, P+_SW, and VIN_LDO must be 3 distinct nets")
    assert_same_net(
        [
            ("U7", "5"), ("C1", "1"), ("C2", "1"), ("C3", "1"),
            ("U1", "14"), ("Q1", "2"), ("R2", "2"), ("R3", "2"), ("R4", "2"),
        ],
        "Fix 5 3V3 regulated rail",
        "3V3",
    )
    assert_same_net([("C1", "2"), ("C2", "2"), ("C3", "2"), ("C5", "2")], "Fix 5 MLCC grounds", "GND")
    if _net_of(nl, "U1", "16") is not None:
        errors.append(f"[{domain}] Fix 5: U1.16 (5V) must be NC (never tied to P+)")
    if _net_of(nl, "U7", "4") is not None:
        errors.append(f"[{domain}] Fix 5: U7.4 must be NC")

    # Fix 6: CN3791 R_CS R6 (0.12 ohm, 1206) in series + U5 battery
    assert_same_net([("H1", "4"), ("R6", "1")], "Fix 6 CN3791_BAT_OUT (H1.4 <-> R6.1)", "CN3791_BAT_OUT")
    assert_same_net([("U5", "1"), ("H2", "4")], "Battery B+ (U5.1 <-> H2.4)", "B+")
    assert_same_net([("U5", "2"), ("H2", "3")], "Battery B- (U5.2 <-> H2.3)", "B-")
    if "R6" in components:
        r6 = components["R6"]
        if "1206" not in r6.package:
            errors.append(f"[{domain}] Fix 6: R6 package must be 1206, got {r6.package!r}")
        r6_ohms = parse_resistance_ohms(r6.value)
        if r6_ohms is None or not math.isclose(r6_ohms, 0.12, rel_tol=1e-6, abs_tol=0.0):
            errors.append(f"[{domain}] Fix 6: R6 value must be 0.12Ω (120mΩ), got {r6.value!r}")

    errors.extend(verify_canonical_component_values(components, domain))

    return errors


def verify_six_circuit_fixes(
    sch_nets: dict[str, set[tuple[str, str]]],
    sch: SchematicModel,
    pcb_nets: dict[str, set[tuple[str, str]]],
    pcb: PcbModel,
) -> list[str]:
    errs = _check_six_fixes_on_netlist(sch_nets, sch.components, "Schematic")
    errs.extend(_check_six_fixes_on_netlist(pcb_nets, pcb.components, "PCB"))
    return errs


def verify_netlist_equivalence(
    sch_nets: dict[str, set[tuple[str, str]]],
    pcb_nets: dict[str, set[tuple[str, str]]],
) -> list[str]:
    errors: list[str] = []
    if set(sch_nets.keys()) != set(pcb_nets.keys()):
        errors.append(
            f"Net name mismatch: sch_only={sorted(set(sch_nets) - set(pcb_nets))}, "
            f"pcb_only={sorted(set(pcb_nets) - set(sch_nets))}"
        )
    for nname in sorted(set(sch_nets.keys()) & set(pcb_nets.keys())):
        if sch_nets[nname] != pcb_nets[nname]:
            errors.append(
                f"Net '{nname}' pin mismatch: sch_only={sorted(sch_nets[nname] - pcb_nets[nname])}, "
                f"pcb_only={sorted(pcb_nets[nname] - sch_nets[nname])}"
            )
    return errors


# ---------------------------------------------------------------------------
# End-to-End Orchestrator
# ---------------------------------------------------------------------------

def verify_all(sch_data: dict[str, Any], pcb_data: dict[str, Any]) -> VerificationResult:
    errors: list[str] = []
    warnings: list[str] = []
    sch_nets: dict[str, set[tuple[str, str]]] = {}
    pcb_nets: dict[str, set[tuple[str, str]]] = {}

    try:
        sch = parse_schematic(sch_data)
    except Exception as exc:
        return VerificationResult(False, [f"Schematic parse error: {exc}"], [], {}, {}, "FAILED")

    try:
        pcb = parse_pcb(pcb_data)
    except Exception as exc:
        return VerificationResult(False, [f"PCB parse error: {exc}"], [], {}, {}, "FAILED")

    errors.extend(verify_schema(sch, pcb))
    errors.extend(verify_inventory_and_parity(sch, pcb))

    sch_nets, sch_net_errs = extract_schematic_netlist(sch)
    errors.extend(sch_net_errs)

    pcb_nets, pcb_net_errs = extract_pcb_netlist(pcb)
    errors.extend(pcb_net_errs)

    errors.extend(verify_netlist_equivalence(sch_nets, pcb_nets))
    errors.extend(verify_six_circuit_fixes(sch_nets, sch, pcb_nets, pcb))
    errors.extend(verify_pcb_drc(pcb))

    ok = len(errors) == 0
    summary = (
        f"PASS: 22 components, {len(sch_nets)} nets, 0 DRC/netlist/fix errors"
        if ok
        else f"FAIL: {len(errors)} error(s) detected"
    )
    return VerificationResult(ok, errors, warnings, sch_nets, pcb_nets, summary)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify EasyEDA Standard v6.x schematic and PCB JSON files.")
    parser.add_argument("--schematic", required=True, type=Path, help="Path to schematic_updated.json")
    parser.add_argument("--pcb", required=True, type=Path, help="Path to pcb_updated.json")
    args = parser.parse_args()

    try:
        sch_data = json.loads(args.schematic.read_text(encoding="utf-8"))
        pcb_data = json.loads(args.pcb.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"ERROR loading JSON files: {exc}", file=sys.stderr)
        return 2

    res = verify_all(sch_data, pcb_data)
    print(res.summary)
    if res.errors:
        for idx, err in enumerate(res.errors, 1):
            print(f"  [{idx}] {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
