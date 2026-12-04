"""Pure Python 3.11 stdlib EasyEDA Standard (docType '1' & '3') Inspector & DRC Engine.

Independent opaque-box verifier for:
- EasyEDA Standard v6.x JSON schema (docType '1' schematic & docType '3' PCB)
- Schematic electrical netlist reconstruction (Union-Find + J~ junction rules + N~/F~/O~ checks)
- Physical PCB copper-contact connectivity, clearance, short, pad/footprint overlap, and BoardOutLine DRC
- SI value parsing (ohms, farads) and circuit-fix evaluation for Features F1-F6

Zero external geometry libraries (no shapely) and zero imports from scripts/ or test/eda/.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
from typing import Any

UNIT_TO_MM = 0.254  # 1 EasyEDA unit = 10 mil = 0.254 mm
SCH_EPS = 0.05      # 0.5 mil snap tolerance on schematic
PCB_TOUCH_EPS = 0.05
MIN_COPPER_CLEARANCE = 0.5   # 5 mil = 0.127 mm
MIN_TRACE_WIDTH = 0.6        # 6 mil
MIN_POWER_TRACE_WIDTH = 1.5  # 15 mil
MIN_VIA_DIAM = 1.6           # 16 mil
MIN_VIA_HOLE_R = 0.4         # 8 mil drill diameter -> radius >= 4 mil
MIN_BOARD_MARGIN = 1.0       # 10 mil = 0.254 mm

CANONICAL_DESIGNATORS = {
    "U1", "U3", "U4", "U5", "U6", "U7",
    "H1", "H2", "Q1", "SW1", "D1",
    "R1", "R2", "R3", "R4", "R5", "R6",
    "C1", "C2", "C3", "C4", "C5",
}
LEGACY_FORBIDDEN_DESIGNATORS = {"U2", "U9", "U10"}


# ---------------------------------------------------------------------------
# Numeric & SI Value Parsing
# ---------------------------------------------------------------------------

def _to_float(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        f = float(val)
        return f if math.isfinite(f) else None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            f = float(s)
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None


def _parse_xy_stream(raw: str) -> list[tuple[float, float]]:
    tokens = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", raw or "")
    if len(tokens) < 4 or len(tokens) % 2 != 0:
        return []
    pts: list[tuple[float, float]] = []
    for i in range(0, len(tokens), 2):
        x = float(tokens[i])
        y = float(tokens[i + 1])
        pts.append((x, y))
    return pts


def _parse_attrs(attr_str: str) -> dict[str, str]:
    parts = (attr_str or "").split("`")
    attrs: dict[str, str] = {}
    for i in range(0, len(parts) - 1, 2):
        k = parts[i].strip()
        v = parts[i + 1].strip()
        if k:
            attrs[k] = v
    return attrs


def parse_resistance_ohms(text: str) -> float | None:
    """Parse resistance strings like 100Ω, 100R, 4.7k, 4k7, 0.12Ω, 0R12 into ohms."""
    if not text:
        return None
    cleaned = re.sub(r"\b(?:R|C|U|H|Q|D|SW)\d+\b", " ", text, flags=re.IGNORECASE)
    s = re.sub(r"(?<=[kKmMrR])\s*(?:Ω|ohms?)", "", cleaned, flags=re.IGNORECASE)
    s = re.sub(r"(?<=[0-9.])\s*(?:Ω|ohms?)", "R", s, flags=re.IGNORECASE)
    s = s.strip().replace(" ", "")
    # Handle European notation like 4k7, 0R12, 1M5
    m_infix = re.search(r"(?<![A-Za-z0-9.])(\d+)([RrKkMm])(\d+)(?![A-Za-z0-9.])", s)
    if m_infix:
        whole, mult_ch, frac = m_infix.group(1), m_infix.group(2).upper(), m_infix.group(3)
        val = float(f"{whole}.{frac}")
        mult = {"R": 1.0, "K": 1e3, "M": 1e6}[mult_ch]
        return val * mult
    m_unit = re.search(r"(\d+(?:\.\d+)?)\s*([RrKkMm])(?![A-Za-z])", s)
    if m_unit:
        val = float(m_unit.group(1))
        mult_ch = m_unit.group(2).upper()
        mult = {"R": 1.0, "K": 1e3, "M": 1e6}.get(mult_ch, 1.0)
        return val * mult
    m_bare = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", cleaned)
    if m_bare:
        return float(m_bare.group(1))
    return None


def parse_capacitance_farads(text: str) -> float | None:
    """Parse capacitance strings like 47µF, 47uF, 0.1µF, 100nF, 100pF into farads."""
    if not text:
        return None
    cleaned = re.sub(r"\b(?:R|C|U|H|Q|D|SW)\d+\b", " ", text, flags=re.IGNORECASE)
    s = cleaned.strip().replace("µ", "u").replace("μ", "u")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(p|n|u|m)\s*f?\b", s, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    prefix = m.group(2).lower()
    scale = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3}.get(prefix)
    if scale is None:
        return None
    return val * scale


# ---------------------------------------------------------------------------
# Union-Find Helper
# ---------------------------------------------------------------------------

class UnionFind:
    def __init__(self, n: int = 0) -> None:
        self.parent = list(range(n))
        self.rank = [0] * n

    def add(self) -> int:
        idx = len(self.parent)
        self.parent.append(idx)
        self.rank.append(0)
        return idx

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


# ---------------------------------------------------------------------------
# Pure Python 2D Geometry Primitives
# ---------------------------------------------------------------------------

Point = tuple[float, float]


def _dist_pt_pt(a: Point, b: Point) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _dist_pt_seg(p: Point, a: Point, b: Point) -> float:
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-18:
        return _dist_pt_pt(p, a)
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len_sq
    t = max(0.0, min(1.0, t))
    proj = (a[0] + t * dx, a[1] + t * dy)
    return _dist_pt_pt(p, proj)


def _orient(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Point, b: Point, p: Point, eps: float = 1e-9) -> bool:
    return (
        min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps
        and abs(_orient(a, b, p)) <= eps * max(1.0, _dist_pt_pt(a, b))
    )


def _segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    o1 = _orient(a, b, c)
    o2 = _orient(a, b, d)
    o3 = _orient(c, d, a)
    o4 = _orient(c, d, b)
    if (o1 > 1e-9 and o2 < -1e-9 or o1 < -1e-9 and o2 > 1e-9) and (
        o3 > 1e-9 and o4 < -1e-9 or o3 < -1e-9 and o4 > 1e-9
    ):
        return True
    if abs(o1) <= 1e-9 and _on_segment(a, b, c):
        return True
    if abs(o2) <= 1e-9 and _on_segment(a, b, d):
        return True
    if abs(o3) <= 1e-9 and _on_segment(c, d, a):
        return True
    if abs(o4) <= 1e-9 and _on_segment(c, d, b):
        return True
    return False


def _strict_interior_intersection(a: Point, b: Point, c: Point, d: Point, eps: float = 1e-6) -> Point | None:
    """Return intersection point if (a,b) and (c,d) cross strictly in their interiors."""
    x1, y1 = a
    x2, y2 = b
    x3, y3 = c
    x4, y4 = d
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) <= 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / denom
    if eps < t < 1.0 - eps and eps < u < 1.0 - eps:
        ix = x1 + t * (x2 - x1)
        iy = y1 + t * (y2 - y1)
        # Ensure not near endpoints
        if (
            _dist_pt_pt((ix, iy), a) > SCH_EPS
            and _dist_pt_pt((ix, iy), b) > SCH_EPS
            and _dist_pt_pt((ix, iy), c) > SCH_EPS
            and _dist_pt_pt((ix, iy), d) > SCH_EPS
        ):
            return (ix, iy)
    return None


def _dist_seg_seg(a1: Point, a2: Point, b1: Point, b2: Point) -> float:
    if _segments_intersect(a1, a2, b1, b2):
        return 0.0
    return min(
        _dist_pt_seg(a1, b1, b2),
        _dist_pt_seg(a2, b1, b2),
        _dist_pt_seg(b1, a1, a2),
        _dist_pt_seg(b2, a1, a2),
    )


def _point_in_polygon(pt: Point, poly: list[Point]) -> bool:
    if len(poly) < 3:
        return False
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        a = poly[i]
        b = poly[(i + 1) % n]
        if _dist_pt_seg(pt, a, b) <= 1e-9:
            return True
        if (a[1] > y) != (b[1] > y):
            x_inter = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x <= x_inter:
                inside = not inside
    return inside


def _polygon_area_signed(poly: list[Point]) -> float:
    if len(poly) < 3:
        return 0.0
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def _dist_pt_poly(pt: Point, poly: list[Point]) -> float:
    if _point_in_polygon(pt, poly):
        return 0.0
    n = len(poly)
    return min(_dist_pt_seg(pt, poly[i], poly[(i + 1) % n]) for i in range(n))


def _dist_seg_poly(a: Point, b: Point, poly: list[Point]) -> float:
    if _point_in_polygon(a, poly) or _point_in_polygon(b, poly):
        return 0.0
    n = len(poly)
    best = float("inf")
    for i in range(n):
        c = poly[i]
        d = poly[(i + 1) % n]
        d_ss = _dist_seg_seg(a, b, c, d)
        if d_ss == 0.0:
            return 0.0
        if d_ss < best:
            best = d_ss
    return best


def _dist_poly_poly(pa: list[Point], pb: list[Point]) -> float:
    for p in pa:
        if _point_in_polygon(p, pb):
            return 0.0
    for p in pb:
        if _point_in_polygon(p, pa):
            return 0.0
    na, nb = len(pa), len(pb)
    best = float("inf")
    for i in range(na):
        a1, a2 = pa[i], pa[(i + 1) % na]
        for j in range(nb):
            b1, b2 = pb[j], pb[(j + 1) % nb]
            d = _dist_seg_seg(a1, a2, b1, b2)
            if d == 0.0:
                return 0.0
            if d < best:
                best = d
    return best


def _rotate_pt(dx: float, dy: float, deg: float) -> Point:
    rad = math.radians(deg)
    c = math.cos(rad)
    s = math.sin(rad)
    return (dx * c - dy * s, dx * s + dy * c)


def _pad_to_geom(pad: "PcbPad") -> tuple[str, Any]:
    """Return ('circle', (cx, cy, r)) or ('poly', list[Point])."""
    if pad.shape == "POLYGON" and len(pad.polygon_pts) >= 3:
        return ("poly", pad.polygon_pts)
    if pad.shape == "ELLIPSE" and abs(pad.w - pad.h) <= 1e-6:
        return ("circle", (pad.cx, pad.cy, pad.w / 2.0))
    hw = pad.w / 2.0
    hh = pad.h / 2.0
    if pad.shape == "RECT":
        local = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
        pts = []
        for lx, ly in local:
            rx, ry = _rotate_pt(lx, ly, pad.rot)
            pts.append((pad.cx + rx, pad.cy + ry))
        return ("poly", pts)
    # OVAL or non-circular ELLIPSE -> 16-vertex rotated approximation
    pts = []
    steps = 16
    if pad.shape == "OVAL":
        # Stadium along longer axis
        if pad.w >= pad.h:
            r = hh
            straight = max(0.0, hw - r)
            for i in range(steps // 2 + 1):
                ang = -math.pi / 2 + math.pi * i / (steps // 2)
                lx = straight + r * math.cos(ang)
                ly = r * math.sin(ang)
                rx, ry = _rotate_pt(lx, ly, pad.rot)
                pts.append((pad.cx + rx, pad.cy + ry))
            for i in range(steps // 2 + 1):
                ang = math.pi / 2 + math.pi * i / (steps // 2)
                lx = -straight + r * math.cos(ang)
                ly = r * math.sin(ang)
                rx, ry = _rotate_pt(lx, ly, pad.rot)
                pts.append((pad.cx + rx, pad.cy + ry))
        else:
            r = hw
            straight = max(0.0, hh - r)
            for i in range(steps // 2 + 1):
                ang = 0.0 + math.pi * i / (steps // 2)
                lx = r * math.cos(ang)
                ly = straight + r * math.sin(ang)
                rx, ry = _rotate_pt(lx, ly, pad.rot)
                pts.append((pad.cx + rx, pad.cy + ry))
            for i in range(steps // 2 + 1):
                ang = math.pi + math.pi * i / (steps // 2)
                lx = r * math.cos(ang)
                ly = -straight + r * math.sin(ang)
                rx, ry = _rotate_pt(lx, ly, pad.rot)
                pts.append((pad.cx + rx, pad.cy + ry))
        return ("poly", pts)
    for i in range(steps):
        ang = 2.0 * math.pi * i / steps
        lx = hw * math.cos(ang)
        ly = hh * math.sin(ang)
        rx, ry = _rotate_pt(lx, ly, pad.rot)
        pts.append((pad.cx + rx, pad.cy + ry))
    return ("poly", pts)


def _geom_distance(g1: tuple[str, Any], g2: tuple[str, Any]) -> float:
    k1, v1 = g1
    k2, v2 = g2
    if k1 == "circle" and k2 == "circle":
        c1, r1 = (v1[0], v1[1]), v1[2]
        c2, r2 = (v2[0], v2[1]), v2[2]
        return max(0.0, _dist_pt_pt(c1, c2) - r1 - r2)
    if k1 == "capsule" and k2 == "capsule":
        a1, a2, r1 = v1
        b1, b2, r2 = v2
        return max(0.0, _dist_seg_seg(a1, a2, b1, b2) - r1 - r2)
    if k1 == "circle" and k2 == "capsule":
        c, rc = (v1[0], v1[1]), v1[2]
        a, b, rt = v2
        return max(0.0, _dist_pt_seg(c, a, b) - rc - rt)
    if k1 == "capsule" and k2 == "circle":
        return _geom_distance(g2, g1)
    if k1 == "circle" and k2 == "poly":
        c, rc = (v1[0], v1[1]), v1[2]
        return max(0.0, _dist_pt_poly(c, v2) - rc)
    if k1 == "poly" and k2 == "circle":
        return _geom_distance(g2, g1)
    if k1 == "capsule" and k2 == "poly":
        a, b, rt = v1
        return max(0.0, _dist_seg_poly(a, b, v2) - rt)
    if k1 == "poly" and k2 == "capsule":
        return _geom_distance(g2, g1)
    if k1 == "poly" and k2 == "poly":
        return _dist_poly_poly(v1, v2)
    raise TypeError(f"Unsupported geom kinds: {k1}, {k2}")


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class SchPin:
    designator: str
    spice_pin: str
    x: float
    y: float
    pin_num: str = ""
    pin_name: str = ""


@dataclass
class SchComponent:
    designator: str
    value: str
    package: str
    attrs: dict[str, str]
    pins: list[SchPin] = field(default_factory=list)


@dataclass
class SchWire:
    pts: list[Point]


@dataclass
class SchJunction:
    x: float
    y: float
    r: float


@dataclass
class SchNetLabel:
    x: float
    y: float
    net_name: str
    kind: str  # "N" or "F"


@dataclass
class SchNoConnect:
    x: float
    y: float


@dataclass
class SchematicAnalysis:
    schema_errors: list[str]
    drc_errors: list[str]
    components: dict[str, SchComponent]
    all_designators: list[str]
    pin_to_net: dict[tuple[str, str], str]
    net_to_pins: dict[str, set[tuple[str, str]]]
    pin_components: dict[tuple[str, str], int]  # connected component ID
    no_connect_pins: set[tuple[str, str]]
    wires: list[SchWire]
    junctions: list[SchJunction]
    labels: list[SchNetLabel]


@dataclass
class PcbPad:
    designator: str
    shape: str
    cx: float
    cy: float
    w: float
    h: float
    layer_id: str
    net: str
    number: str
    hole_radius: float
    rot: float
    plated: str
    polygon_pts: list[Point] = field(default_factory=list)

    @property
    def layers(self) -> set[str]:
        if self.layer_id == "11":
            return {"1", "2"}
        return {self.layer_id}


@dataclass
class PcbTrack:
    stroke_width: float
    layer_id: str
    net: str
    pts: list[Point]


@dataclass
class PcbVia:
    x: float
    y: float
    diam: float
    net: str
    hole_r: float

    @property
    def layers(self) -> set[str]:
        return {"1", "2"}


@dataclass
class PcbCopperArea:
    stroke_width: float
    layer_id: str
    net: str
    boundary_pts: list[Point]
    clearance: float
    fill_polys: list[list[Point]] = field(default_factory=list)


@dataclass
class PcbSolidRegion:
    layer_id: str
    net: str
    pts: list[Point]
    region_type: str


@dataclass
class PcbHole:
    x: float
    y: float
    hole_r: float


@dataclass
class PcbFootprint:
    designator: str
    package: str
    pads: list[PcbPad] = field(default_factory=list)


@dataclass
class PcbAnalysis:
    schema_errors: list[str]
    drc_errors: list[str]
    footprints: dict[str, PcbFootprint]
    all_designators: list[str]
    pads: list[PcbPad]
    tracks: list[PcbTrack]
    vias: list[PcbVia]
    copper_areas: list[PcbCopperArea]
    solid_regions: list[PcbSolidRegion]
    holes: list[PcbHole]
    board_outline_poly: list[Point]
    board_outline_area: float
    unconnected_nets: dict[str, list[str]]
    pad_to_component: dict[int, int]  # pad index -> copper UF component


# ---------------------------------------------------------------------------
# Top-Level Document Validation
# ---------------------------------------------------------------------------

def _validate_top_level(doc: Any, expected_doc_type: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(doc, dict):
        return [f"Root JSON must be a dict, got {type(doc).__name__}"]
    head = doc.get("head")
    if not isinstance(head, dict):
        errors.append("Missing or non-dict 'head'")
    else:
        dt = str(head.get("docType", ""))
        if dt != expected_doc_type:
            errors.append(f"Expected head.docType == '{expected_doc_type}', got '{dt}'")
        ev = str(head.get("editorVersion", "")).strip()
        if not ev:
            errors.append("Missing head.editorVersion")
        if "x" in head and _to_float(head.get("x")) is None:
            errors.append(f"Non-numeric head.x: {head.get('x')!r}")
        if "y" in head and _to_float(head.get("y")) is None:
            errors.append(f"Non-numeric head.y: {head.get('y')!r}")

    canvas = doc.get("canvas")
    if not isinstance(canvas, str) or not canvas.startswith("CA~"):
        errors.append("Missing or invalid 'canvas' (must start with 'CA~')")
    else:
        cparts = canvas.split("~")
        if len(cparts) < 15:
            errors.append(f"Canvas must have >= 15 tilde fields, got {len(cparts)}")
        else:
            vw = _to_float(cparts[1])
            vh = _to_float(cparts[2])
            if vw is None or vw <= 0 or vh is None or vh <= 0:
                errors.append(f"Canvas viewW/viewH must be positive, got {cparts[1]!r}, {cparts[2]!r}")
            if not any(f in {"pixel", "mil", "mm", "inch"} for f in cparts):
                errors.append("Canvas missing valid unit in {'pixel','mil','mm','inch'}")

    bbox = doc.get("BBOX") if "BBOX" in doc else doc.get("BBox")
    if not isinstance(bbox, dict):
        errors.append("Missing or non-dict BBOX/BBox")
    else:
        bx = _to_float(bbox.get("x"))
        by = _to_float(bbox.get("y"))
        bw = _to_float(bbox.get("width"))
        bh = _to_float(bbox.get("height"))
        if bx is None or by is None or bw is None or bh is None or bw <= 0 or bh <= 0:
            errors.append(f"Invalid BBOX/BBox dimensions: {bbox!r}")

    if expected_doc_type == "3":
        layers = doc.get("layers")
        if not isinstance(layers, list) or not layers:
            errors.append("PCB missing non-empty 'layers' list")
        else:
            layer_ids: set[str] = set()
            for lstr in layers:
                if not isinstance(lstr, str) or len(lstr.split("~")) < 6:
                    errors.append(f"Invalid PCB layer entry: {lstr!r}")
                else:
                    layer_ids.add(lstr.split("~")[0].strip())
            required = {"1", "2", "3", "10", "11"}
            missing = required - layer_ids
            if missing:
                errors.append(f"PCB missing required layer IDs: {sorted(missing)}")

    shape = doc.get("shape")
    if not isinstance(shape, list) or not shape:
        errors.append("Missing or empty 'shape' list")
    elif not all(isinstance(s, str) for s in shape):
        errors.append("All entries in 'shape' must be strings")

    return errors


# ---------------------------------------------------------------------------
# Schematic Parsing & Net Reconstruction
# ---------------------------------------------------------------------------

def _parse_sch_pin(child_str: str, designator: str, schema_errors: list[str]) -> SchPin | None:
    segs = child_str.split("^^")
    if len(segs) < 2:
        schema_errors.append(f"Malformed P~ in {designator}: {child_str!r}")
        return None
    hdr = segs[0].split("~")
    if len(hdr) < 4:
        schema_errors.append(f"Malformed P~ header in {designator}: {segs[0]!r}")
        return None
    spice_pin = hdr[3].strip()
    dot = segs[1].split("~")
    if len(dot) < 2:
        schema_errors.append(f"Malformed P~ dot in {designator}: {segs[1]!r}")
        return None
    dx = _to_float(dot[0])
    dy = _to_float(dot[1])
    if dx is None or dy is None:
        schema_errors.append(f"Non-numeric P~ dot in {designator}: {segs[1]!r}")
        return None
    pin_name = ""
    pin_num = ""
    if len(segs) >= 4:
        num_parts = segs[3].split("~")
        if len(num_parts) >= 5:
            pin_num = num_parts[4].strip()
    if len(segs) >= 5:
        name_parts = segs[4].split("~")
        if len(name_parts) >= 5:
            pin_name = name_parts[4].strip()
    if not spice_pin:
        spice_pin = pin_num
    return SchPin(
        designator=designator,
        spice_pin=spice_pin,
        x=dx,
        y=dy,
        pin_num=pin_num,
        pin_name=pin_name,
    )


def analyze_schematic(doc: Any) -> SchematicAnalysis:
    schema_errors = _validate_top_level(doc, "1")
    drc_errors: list[str] = []
    components: dict[str, SchComponent] = {}
    all_designators: list[str] = []
    wires: list[SchWire] = []
    junctions: list[SchJunction] = []
    labels: list[SchNetLabel] = []
    no_connects: list[SchNoConnect] = []

    shapes = doc.get("shape", []) if isinstance(doc, dict) and isinstance(doc.get("shape"), list) else []
    for entry in shapes:
        if not isinstance(entry, str):
            continue
        if entry.startswith("LIB~"):
            chunks = entry.split("#@$")
            hdr = chunks[0].split("~")
            if len(hdr) < 4:
                schema_errors.append(f"Malformed schematic LIB~ header: {chunks[0]!r}")
                continue
            attrs = _parse_attrs(hdr[3])
            designator = ""
            value = ""
            raw_pins: list[str] = []
            for child in chunks[1:]:
                if child.startswith("T~"):
                    tf = child.split("~")
                    if len(tf) >= 12:
                        ttype = tf[1].strip()
                        if len(tf) >= 13 and tf[11].strip().lower() == "comment":
                            ttext = tf[12].strip()
                        else:
                            ttext = tf[11].strip()
                        if ttype == "P" and ttext:
                            designator = ttext
                        elif ttype == "N" and ttext and not value:
                            value = ttext
                elif child.startswith("P~"):
                    raw_pins.append(child)
            if not designator:
                designator = attrs.get("pre", "").strip()
                schema_errors.append(f"Schematic LIB~ missing T~P~ designator (attrs={attrs!r})")
            if designator:
                all_designators.append(designator)
                if designator in components:
                    schema_errors.append(f"Duplicate schematic designator: {designator}")
            if not value:
                value = attrs.get("name", attrs.get("comment", ""))
            comp = SchComponent(
                designator=designator or f"__MISSING_{len(all_designators)}",
                value=value,
                package=attrs.get("package", ""),
                attrs=attrs,
            )
            for rp in raw_pins:
                p = _parse_sch_pin(rp, comp.designator, schema_errors)
                if p is not None:
                    comp.pins.append(p)
            components[comp.designator] = comp
        elif entry.startswith("W~"):
            wf = entry.split("~")
            pts = _parse_xy_stream(wf[1] if len(wf) > 1 else "")
            if len(pts) < 2:
                schema_errors.append(f"Malformed W~ wire points: {entry!r}")
            else:
                wires.append(SchWire(pts=pts))
        elif entry.startswith("J~"):
            jf = entry.split("~")
            jx = _to_float(jf[1]) if len(jf) > 1 else None
            jy = _to_float(jf[2]) if len(jf) > 2 else None
            jr = _to_float(jf[3]) if len(jf) > 3 else None
            if jx is None or jy is None or jr is None or jr <= 0:
                schema_errors.append(f"Malformed J~ junction: {entry!r}")
            else:
                junctions.append(SchJunction(x=jx, y=jy, r=jr))
        elif entry.startswith("N~"):
            nf = entry.split("~")
            nx = _to_float(nf[1]) if len(nf) > 1 else None
            ny = _to_float(nf[2]) if len(nf) > 2 else None
            nname = nf[5].strip() if len(nf) > 5 else ""
            if nx is None or ny is None or not nname:
                schema_errors.append(f"Malformed N~ net label: {entry!r}")
            else:
                labels.append(SchNetLabel(x=nx, y=ny, net_name=nname, kind="N"))
        elif entry.startswith("F~"):
            segs = entry.split("^^")
            if len(segs) < 3:
                schema_errors.append(f"Malformed F~ power flag: {entry!r}")
                continue
            dot = segs[1].split("~")
            lbl = segs[2].split("~")
            fx = _to_float(dot[0]) if len(dot) > 0 else None
            fy = _to_float(dot[1]) if len(dot) > 1 else None
            fname = lbl[0].strip() if len(lbl) > 0 else ""
            if fx is None or fy is None or not fname:
                schema_errors.append(f"Malformed F~ flag dot/label: {entry!r}")
            else:
                labels.append(SchNetLabel(x=fx, y=fy, net_name=fname, kind="F"))
        elif entry.startswith("O~"):
            of = entry.split("~")
            ox = _to_float(of[1]) if len(of) > 1 else None
            oy = _to_float(of[2]) if len(of) > 2 else None
            if ox is None or oy is None:
                schema_errors.append(f"Malformed O~ no-connect: {entry!r}")
            else:
                no_connects.append(SchNoConnect(x=ox, y=oy))

    # Build Union-Find electrical connectivity graph
    uf = UnionFind()
    pin_node: dict[tuple[str, str], int] = {}
    pin_list: list[SchPin] = []
    for comp in components.values():
        for pin in comp.pins:
            nid = uf.add()
            pin_node[(comp.designator, pin.spice_pin)] = nid
            pin_list.append(pin)

    wire_v_node: dict[tuple[int, int], int] = {}
    for w_idx, w in enumerate(wires):
        for v_idx in range(len(w.pts)):
            nid = uf.add()
            wire_v_node[(w_idx, v_idx)] = nid
            if v_idx > 0:
                uf.union(wire_v_node[(w_idx, v_idx - 1)], nid)

    j_nodes = [uf.add() for _ in junctions]
    lbl_nodes = [uf.add() for _ in labels]

    # Collect point nodes for coincidence merging (wire endpoints, pins, labels, flags, junctions)
    coincident_items: list[tuple[Point, int]] = []
    for p in pin_list:
        coincident_items.append(((p.x, p.y), pin_node[(p.designator, p.spice_pin)]))
    for w_idx, w in enumerate(wires):
        coincident_items.append((w.pts[0], wire_v_node[(w_idx, 0)]))
        coincident_items.append((w.pts[-1], wire_v_node[(w_idx, len(w.pts) - 1)]))
    for j, jn in zip(junctions, j_nodes):
        coincident_items.append(((j.x, j.y), jn))
    for l, ln in zip(labels, lbl_nodes):
        coincident_items.append(((l.x, l.y), ln))

    for i in range(len(coincident_items)):
        pi, ni = coincident_items[i]
        for k in range(i + 1, len(coincident_items)):
            pk, nk = coincident_items[k]
            if _dist_pt_pt(pi, pk) <= SCH_EPS:
                uf.union(ni, nk)

    # Pin / Label / Flag / Junction landing on a wire segment
    point_attachables: list[tuple[Point, int]] = []
    for p in pin_list:
        point_attachables.append(((p.x, p.y), pin_node[(p.designator, p.spice_pin)]))
    for l, ln in zip(labels, lbl_nodes):
        point_attachables.append(((l.x, l.y), ln))
    for j, jn in zip(junctions, j_nodes):
        point_attachables.append(((j.x, j.y), jn))

    for pt, nid in point_attachables:
        for w_idx, w in enumerate(wires):
            for v_idx in range(len(w.pts) - 1):
                a, b = w.pts[v_idx], w.pts[v_idx + 1]
                if _dist_pt_seg(pt, a, b) <= SCH_EPS:
                    uf.union(nid, wire_v_node[(w_idx, v_idx)])

    def _has_junction_near(pt: Point) -> int | None:
        for idx, j in enumerate(junctions):
            if _dist_pt_pt(pt, (j.x, j.y)) <= SCH_EPS:
                return j_nodes[idx]
        return None

    # T-Junction enforcement: wire endpoint landing strictly interior on another wire segment or interior vertex
    for w1_idx, w1 in enumerate(wires):
        for ep_idx in (0, len(w1.pts) - 1):
            ep = w1.pts[ep_idx]
            ep_nid = wire_v_node[(w1_idx, ep_idx)]
            for w2_idx, w2 in enumerate(wires):
                if w1_idx == w2_idx:
                    continue
                # Interior vertex hit
                for k in range(1, len(w2.pts) - 1):
                    if _dist_pt_pt(ep, w2.pts[k]) <= SCH_EPS:
                        jn = _has_junction_near(ep)
                        if jn is not None:
                            uf.union(ep_nid, wire_v_node[(w2_idx, k)])
                            uf.union(ep_nid, jn)
                        else:
                            drc_errors.append(f"Missing J~ junction at T-junction near {ep}")
                # Strict interior segment hit
                for v_idx in range(len(w2.pts) - 1):
                    a, b = w2.pts[v_idx], w2.pts[v_idx + 1]
                    if (
                        _dist_pt_seg(ep, a, b) <= SCH_EPS
                        and _dist_pt_pt(ep, a) > SCH_EPS
                        and _dist_pt_pt(ep, b) > SCH_EPS
                    ):
                        jn = _has_junction_near(ep)
                        if jn is not None:
                            uf.union(ep_nid, wire_v_node[(w2_idx, v_idx)])
                            uf.union(ep_nid, jn)
                        else:
                            drc_errors.append(f"Missing J~ junction at T-junction near {ep}")

    # X-Crossing enforcement: crossing wires connect ONLY if J~ exists at intersection
    for w1_idx in range(len(wires)):
        w1 = wires[w1_idx]
        for i in range(len(w1.pts) - 1):
            a, b = w1.pts[i], w1.pts[i + 1]
            for w2_idx in range(w1_idx + 1, len(wires)):
                w2 = wires[w2_idx]
                for k in range(len(w2.pts) - 1):
                    c, d = w2.pts[k], w2.pts[k + 1]
                    ix = _strict_interior_intersection(a, b, c, d)
                    if ix is not None:
                        jn = _has_junction_near(ix)
                        if jn is not None:
                            uf.union(wire_v_node[(w1_idx, i)], jn)
                            uf.union(wire_v_node[(w2_idx, k)], jn)
                            uf.union(wire_v_node[(w1_idx, i)], wire_v_node[(w2_idx, k)])

    # Global net name merging (case-sensitive)
    first_lbl_by_name: dict[str, int] = {}
    for l, ln in zip(labels, lbl_nodes):
        if l.net_name not in first_lbl_by_name:
            first_lbl_by_name[l.net_name] = ln
        else:
            uf.union(first_lbl_by_name[l.net_name], ln)

    # Map connected components -> labels and nodes
    comp_labels: dict[int, set[str]] = defaultdict(set)
    comp_size: dict[int, int] = defaultdict(int)
    for nid in range(len(uf.parent)):
        comp_size[uf.find(nid)] += 1
    for l, ln in zip(labels, lbl_nodes):
        comp_labels[uf.find(ln)].add(l.net_name)

    for root, names in comp_labels.items():
        if len(names) >= 2:
            drc_errors.append(f"Net name conflict / short: {sorted(names)}")

    pin_to_net: dict[tuple[str, str], str] = {}
    net_to_pins: dict[str, set[tuple[str, str]]] = defaultdict(set)
    pin_components: dict[tuple[str, str], int] = {}
    no_connect_pins: set[tuple[str, str]] = set()

    for p in pin_list:
        key = (p.designator, p.spice_pin)
        root = uf.find(pin_node[key])
        pin_components[key] = root
        has_o = any(_dist_pt_pt((p.x, p.y), (nc.x, nc.y)) <= SCH_EPS for nc in no_connects)
        if has_o:
            no_connect_pins.add(key)
        names = sorted(comp_labels.get(root, set()))
        if names:
            net_name = names[0]
        else:
            net_name = f"__ANON_NET_{root}"
        pin_to_net[key] = net_name
        net_to_pins[net_name].add(key)

        is_isolated = comp_size[root] == 1 and not names
        if has_o and not is_isolated:
            drc_errors.append(f"O~ No-Connect on connected pin {key[0]}.{key[1]}")
        elif is_isolated and not has_o:
            drc_errors.append(f"Floating/dangling pin without O~: {key[0]}.{key[1]}")

    return SchematicAnalysis(
        schema_errors=schema_errors,
        drc_errors=drc_errors,
        components=components,
        all_designators=all_designators,
        pin_to_net=pin_to_net,
        net_to_pins=dict(net_to_pins),
        pin_components=pin_components,
        no_connect_pins=no_connect_pins,
        wires=wires,
        junctions=junctions,
        labels=labels,
    )


# ---------------------------------------------------------------------------
# PCB Parsing & Physical Copper / Geometry DRC
# ---------------------------------------------------------------------------

def _parse_pad(entry: str, designator: str, schema_errors: list[str]) -> PcbPad | None:
    pf = entry.split("~")
    if len(pf) < 10:
        schema_errors.append(f"Malformed PAD~ in {designator}: {entry!r}")
        return None
    shape = pf[1].strip().upper()
    cx = _to_float(pf[2])
    cy = _to_float(pf[3])
    w = _to_float(pf[4])
    h = _to_float(pf[5])
    layer_id = pf[6].strip()
    net = pf[7].strip()
    number = pf[8].strip()
    hole_r = _to_float(pf[9])
    rot = _to_float(pf[11]) if len(pf) > 11 and pf[11].strip() else 0.0
    plated = pf[15].strip().upper() if len(pf) > 15 and pf[15].strip() else "Y"
    poly_pts = _parse_xy_stream(pf[10]) if len(pf) > 10 and shape == "POLYGON" else []

    if shape not in {"ELLIPSE", "RECT", "OVAL", "POLYGON"}:
        schema_errors.append(f"Invalid PAD~ shape '{shape}' in {designator}.{number}")
        return None
    if cx is None or cy is None or w is None or h is None or w <= 0 or h <= 0:
        schema_errors.append(f"Invalid PAD~ coords/dims in {designator}.{number}: {entry!r}")
        return None
    if layer_id not in {"1", "2", "11"}:
        schema_errors.append(f"Invalid PAD~ layerId '{layer_id}' in {designator}.{number}")
    if not number:
        schema_errors.append(f"Empty PAD~ number in {designator}")
    if hole_r is None or hole_r < 0:
        schema_errors.append(f"Invalid PAD~ holeRadius in {designator}.{number}")
        hole_r = 0.0
    is_npth_mounting = (plated == "N" and not net and hole_r > 0 and (2.0 * hole_r) <= min(w, h) + 1e-6)
    if (layer_id == "11" or hole_r > 0) and not is_npth_mounting:
        if hole_r <= 0 or (2.0 * hole_r) >= min(w, h):
            schema_errors.append(
                f"THT PAD~ {designator}.{number} lacks valid hole/annular ring: holeR={hole_r}, w={w}, h={h}"
            )
        if plated != "Y":
            schema_errors.append(f"THT electrical PAD~ {designator}.{number} must be plated='Y', got {plated!r}")
    return PcbPad(
        designator=designator,
        shape=shape,
        cx=cx,
        cy=cy,
        w=w,
        h=h,
        layer_id=layer_id,
        net=net,
        number=number,
        hole_radius=hole_r,
        rot=rot if rot is not None else 0.0,
        plated=plated,
        polygon_pts=poly_pts,
    )


def _extract_svg_arc_endpoints(svg_path: str) -> list[Point]:
    nums = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", svg_path or "")
    vals = [float(n) for n in nums]
    if len(vals) >= 4:
        return [(vals[0], vals[1]), (vals[-2], vals[-1])]
    return []


def _parse_fill_polys(fill_data: str) -> list[list[Point]]:
    if not fill_data or not fill_data.strip():
        return []
    polys: list[list[Point]] = []
    # Support SVG path segments ("M x y L x y ... Z") or semicolon-separated coordinate lists
    if "M" in fill_data or "m" in fill_data:
        for chunk in re.split(r"[Zz]", fill_data):
            pts = _parse_xy_stream(chunk)
            if len(pts) >= 3:
                polys.append(pts)
    else:
        for chunk in fill_data.split(";"):
            pts = _parse_xy_stream(chunk)
            if len(pts) >= 3:
                polys.append(pts)
    return polys


def analyze_pcb(doc: Any) -> PcbAnalysis:
    schema_errors = _validate_top_level(doc, "3")
    drc_errors: list[str] = []
    footprints: dict[str, PcbFootprint] = {}
    all_designators: list[str] = []
    pads: list[PcbPad] = []
    tracks: list[PcbTrack] = []
    vias: list[PcbVia] = []
    copper_areas: list[PcbCopperArea] = []
    solid_regions: list[PcbSolidRegion] = []
    holes: list[PcbHole] = []

    shapes = doc.get("shape", []) if isinstance(doc, dict) and isinstance(doc.get("shape"), list) else []
    for entry in shapes:
        if not isinstance(entry, str):
            continue
        if entry.startswith("LIB~"):
            chunks = entry.split("#@$")
            hdr = chunks[0].split("~")
            if len(hdr) < 4:
                schema_errors.append(f"Malformed PCB LIB~ header: {chunks[0]!r}")
                continue
            attrs = _parse_attrs(hdr[3])
            designator = ""
            raw_pads: list[str] = []
            for child in chunks[1:]:
                if child.startswith("TEXT~"):
                    tf = child.split("~")
                    if len(tf) >= 11 and tf[1].strip() == "P":
                        cand = tf[10].strip()
                        if not cand:
                            for extra in tf[11:]:
                                if extra.strip() and re.match(r"^[A-Za-z]+\d+$", extra.strip()):
                                    cand = extra.strip()
                                    break
                        if cand:
                            designator = cand
                elif child.startswith("PAD~"):
                    raw_pads.append(child)
            if not designator:
                designator = attrs.get("pre", "").strip()
                schema_errors.append(f"PCB LIB~ missing TEXT~P~ designator (attrs={attrs!r})")
            if designator:
                all_designators.append(designator)
                if designator in footprints:
                    schema_errors.append(f"Duplicate PCB designator: {designator}")
            fp = PcbFootprint(
                designator=designator or f"__MISSING_{len(all_designators)}",
                package=attrs.get("package", ""),
            )
            for rp in raw_pads:
                pad = _parse_pad(rp, fp.designator, schema_errors)
                if pad is not None:
                    fp.pads.append(pad)
                    pads.append(pad)
            footprints[fp.designator] = fp
        elif entry.startswith("PAD~"):
            pad = _parse_pad(entry, "", schema_errors)
            if pad is not None:
                pads.append(pad)
        elif entry.startswith("TRACK~"):
            tf = entry.split("~")
            sw = _to_float(tf[1]) if len(tf) > 1 else None
            layer_id = tf[2].strip() if len(tf) > 2 else ""
            net = tf[3].strip() if len(tf) > 3 else ""
            pts = _parse_xy_stream(tf[4] if len(tf) > 4 else "")
            if sw is None or sw <= 0 or not layer_id or len(pts) < 2:
                schema_errors.append(f"Malformed TRACK~: {entry!r}")
                continue
            if layer_id in {"1", "2"}:
                if not net:
                    schema_errors.append(f"Copper TRACK~ missing net on layer {layer_id}")
                if sw < MIN_TRACE_WIDTH:
                    drc_errors.append(f"Copper TRACK~ width {sw} < {MIN_TRACE_WIDTH} units on net '{net}'")
            tracks.append(PcbTrack(stroke_width=sw, layer_id=layer_id, net=net, pts=pts))
        elif entry.startswith("ARC~"):
            af = entry.split("~")
            sw = _to_float(af[1]) if len(af) > 1 else None
            layer_id = af[2].strip() if len(af) > 2 else ""
            net = af[3].strip() if len(af) > 3 else ""
            svg = af[4] if len(af) > 4 else ""
            pts = _extract_svg_arc_endpoints(svg)
            if sw is None or sw <= 0 or not layer_id or len(pts) < 2:
                schema_errors.append(f"Malformed ARC~: {entry!r}")
            else:
                tracks.append(PcbTrack(stroke_width=sw, layer_id=layer_id, net=net, pts=pts))
        elif entry.startswith("VIA~"):
            vf = entry.split("~")
            vx = _to_float(vf[1]) if len(vf) > 1 else None
            vy = _to_float(vf[2]) if len(vf) > 2 else None
            diam = _to_float(vf[3]) if len(vf) > 3 else None
            net = vf[4].strip() if len(vf) > 4 else ""
            hole_r = _to_float(vf[5]) if len(vf) > 5 else None
            if (
                vx is None or vy is None or diam is None or hole_r is None
                or diam <= 2.0 * hole_r or hole_r <= 0 or not net
            ):
                schema_errors.append(f"Malformed VIA~: {entry!r}")
                continue
            if diam < MIN_VIA_DIAM or hole_r < MIN_VIA_HOLE_R:
                drc_errors.append(f"VIA~ below min size: diam={diam}, holeR={hole_r} on net '{net}'")
            vias.append(PcbVia(x=vx, y=vy, diam=diam, net=net, hole_r=hole_r))
        elif entry.startswith("COPPERAREA~"):
            cf = entry.split("~")
            sw = _to_float(cf[1]) if len(cf) > 1 else None
            layer_id = cf[2].strip() if len(cf) > 2 else ""
            net = cf[3].strip() if len(cf) > 3 else ""
            pts = _parse_xy_stream(cf[4] if len(cf) > 4 else "")
            clearance = _to_float(cf[5]) if len(cf) > 5 else None
            fill_data = cf[10] if len(cf) > 10 else ""
            if sw is None or layer_id not in {"1", "2"} or not net or len(pts) < 3:
                schema_errors.append(f"Malformed COPPERAREA~: {entry!r}")
                continue
            if clearance is not None and clearance < MIN_COPPER_CLEARANCE:
                drc_errors.append(
                    f"COPPERAREA~ clearance {clearance} < {MIN_COPPER_CLEARANCE} units on net '{net}'"
                )
            copper_areas.append(
                PcbCopperArea(
                    stroke_width=sw,
                    layer_id=layer_id,
                    net=net,
                    boundary_pts=pts,
                    clearance=clearance if clearance is not None else MIN_COPPER_CLEARANCE,
                    fill_polys=_parse_fill_polys(fill_data),
                )
            )
        elif entry.startswith("SOLIDREGION~"):
            sf = entry.split("~")
            layer_id = sf[1].strip() if len(sf) > 1 else ""
            net = sf[2].strip() if len(sf) > 2 else ""
            pts = _parse_xy_stream(sf[3] if len(sf) > 3 else "")
            rtype = sf[4].strip().lower() if len(sf) > 4 else ""
            if not layer_id or len(pts) < 3 or rtype not in {"solid", "cutout", "npth"}:
                schema_errors.append(f"Malformed SOLIDREGION~: {entry!r}")
            else:
                solid_regions.append(PcbSolidRegion(layer_id=layer_id, net=net, pts=pts, region_type=rtype))
        elif entry.startswith("HOLE~"):
            hf = entry.split("~")
            hx = _to_float(hf[1]) if len(hf) > 1 else None
            hy = _to_float(hf[2]) if len(hf) > 2 else None
            hr = _to_float(hf[3]) if len(hf) > 3 else None
            if hx is not None and hy is not None and hr is not None:
                holes.append(PcbHole(x=hx, y=hy, hole_r=hr))

    # 1. BoardOutLine (layer 10) closed simple polygon & containment DRC
    outline_segs: list[tuple[Point, Point]] = []
    for tr in tracks:
        if tr.layer_id == "10":
            for i in range(len(tr.pts) - 1):
                outline_segs.append((tr.pts[i], tr.pts[i + 1]))

    board_poly: list[Point] = []
    board_area = 0.0
    self_cross = False
    if not outline_segs:
        drc_errors.append("Missing BoardOutLine (layer 10) segments")
    else:
        # Snap endpoints within 0.05 units
        rep_pts: list[Point] = []

        def _snap_idx(pt: Point) -> int:
            for idx, rp in enumerate(rep_pts):
                if _dist_pt_pt(pt, rp) <= PCB_TOUCH_EPS:
                    return idx
            rep_pts.append(pt)
            return len(rep_pts) - 1

        adj: dict[int, list[int]] = defaultdict(list)
        edges: list[tuple[int, int]] = []
        for a, b in outline_segs:
            ia = _snap_idx(a)
            ib = _snap_idx(b)
            if ia != ib:
                adj[ia].append(ib)
                adj[ib].append(ia)
                edges.append((ia, ib))

        if len(rep_pts) < 3:
            drc_errors.append("BoardOutLine has fewer than 3 vertices")
        elif any(len(adj[idx]) != 2 for idx in range(len(rep_pts))):
            bad = [idx for idx in range(len(rep_pts)) if len(adj[idx]) != 2]
            drc_errors.append(f"BoardOutLine is open or non-manifold at vertices {bad}")
        else:
            # Walk single loop
            visited: list[int] = [0]
            curr = adj[0][0]
            prev = 0
            while curr != 0 and len(visited) <= len(rep_pts) + 1:
                visited.append(curr)
                nxt_opts = [n for n in adj[curr] if n != prev]
                if not nxt_opts:
                    break
                prev, curr = curr, nxt_opts[0]
            if curr != 0 or len(visited) != len(rep_pts):
                drc_errors.append("BoardOutLine does not form a single closed loop")
            else:
                board_poly = [rep_pts[i] for i in visited]
                # Check zero non-adjacent edge self-intersections
                n_b = len(board_poly)
                self_cross = False
                for i in range(n_b):
                    a1, a2 = board_poly[i], board_poly[(i + 1) % n_b]
                    for j in range(i + 2, n_b):
                        if i == 0 and j == n_b - 1:
                            continue
                        b1, b2 = board_poly[j], board_poly[(j + 1) % n_b]
                        if _segments_intersect(a1, a2, b1, b2):
                            self_cross = True
                            break
                    if self_cross:
                        break
                if self_cross:
                    drc_errors.append("BoardOutLine polygon is self-intersecting")
                else:
                    board_area = abs(_polygon_area_signed(board_poly))
                    if board_area <= 0.0:
                        drc_errors.append("BoardOutLine has zero area")

    # Containment check against BoardOutLine
    if board_poly and not self_cross if board_poly else False:
        n_b = len(board_poly)

        def _min_dist_to_outline_edges(pt: Point) -> float:
            return min(_dist_pt_seg(pt, board_poly[i], board_poly[(i + 1) % n_b]) for i in range(n_b))

        for pad in pads:
            if not _point_in_polygon((pad.cx, pad.cy), board_poly):
                drc_errors.append(f"PAD~ {pad.designator}.{pad.number} outside BoardOutLine")
            elif _min_dist_to_outline_edges((pad.cx, pad.cy)) < MIN_BOARD_MARGIN:
                drc_errors.append(
                    f"PAD~ {pad.designator}.{pad.number} violates {MIN_BOARD_MARGIN}-unit board edge margin"
                )
        for via in vias:
            if not _point_in_polygon((via.x, via.y), board_poly):
                drc_errors.append(f"VIA~ ({via.x},{via.y}) outside BoardOutLine")
            elif _min_dist_to_outline_edges((via.x, via.y)) < MIN_BOARD_MARGIN:
                drc_errors.append(f"VIA~ ({via.x},{via.y}) violates {MIN_BOARD_MARGIN}-unit board edge margin")
        for hole in holes:
            if not _point_in_polygon((hole.x, hole.y), board_poly):
                drc_errors.append(f"HOLE~ ({hole.x},{hole.y}) outside BoardOutLine")
        for tr in tracks:
            if tr.layer_id in {"1", "2"}:
                for pt in tr.pts:
                    if not _point_in_polygon(pt, board_poly):
                        drc_errors.append(f"Copper TRACK~ on net '{tr.net}' exits BoardOutLine at {pt}")
                        break

    # 2. Build Copper Primitives List
    @dataclass
    class _CopperPrim:
        kind: str  # "PAD", "TRACK", "VIA", "SOLID"
        net: str
        layers: set[str]
        geom: tuple[str, Any]
        label: str
        pad_idx: int | None = None

    copper_prims: list[_CopperPrim] = []
    for idx, pad in enumerate(pads):
        copper_prims.append(
            _CopperPrim(
                kind="PAD",
                net=pad.net,
                layers=pad.layers,
                geom=_pad_to_geom(pad),
                label=f"PAD {pad.designator}.{pad.number}",
                pad_idx=idx,
            )
        )
    for tr in tracks:
        if tr.layer_id in {"1", "2"}:
            r = tr.stroke_width / 2.0
            for i in range(len(tr.pts) - 1):
                copper_prims.append(
                    _CopperPrim(
                        kind="TRACK",
                        net=tr.net,
                        layers={tr.layer_id},
                        geom=("capsule", (tr.pts[i], tr.pts[i + 1], r)),
                        label=f"TRACK({tr.net})",
                    )
                )
    for via in vias:
        copper_prims.append(
            _CopperPrim(
                kind="VIA",
                net=via.net,
                layers=via.layers,
                geom=("circle", (via.x, via.y, via.diam / 2.0)),
                label=f"VIA({via.net})",
            )
        )
    for sr in solid_regions:
        if sr.layer_id in {"1", "2"} and sr.region_type == "solid":
            copper_prims.append(
                _CopperPrim(
                    kind="SOLID",
                    net=sr.net,
                    layers={sr.layer_id},
                    geom=("poly", sr.pts),
                    label=f"SOLID({sr.net})",
                )
            )

    # 3. Physical Copper Connectivity per Net
    uf_copper = UnionFind(len(copper_prims) + len(copper_areas))
    prims_by_net: dict[str, list[int]] = defaultdict(list)
    for idx, cp in enumerate(copper_prims):
        if cp.net:
            prims_by_net[cp.net].append(idx)

    cutout_by_layer: dict[str, list[list[Point]]] = defaultdict(list)
    for sr in solid_regions:
        if sr.region_type == "cutout" and sr.layer_id in {"1", "2"}:
            cutout_by_layer[sr.layer_id].append(sr.pts)

    for net, idxs in prims_by_net.items():
        for a_pos in range(len(idxs)):
            ia = idxs[a_pos]
            pa = copper_prims[ia]
            for b_pos in range(a_pos + 1, len(idxs)):
                ib = idxs[b_pos]
                pb = copper_prims[ib]
                if not (pa.layers & pb.layers):
                    continue
                if _geom_distance(pa.geom, pb.geom) <= PCB_TOUCH_EPS:
                    uf_copper.union(ia, ib)

    # Bridge via COPPERAREA~
    for ca_i, ca in enumerate(copper_areas):
        ca_node = len(copper_prims) + ca_i
        polys = ca.fill_polys if ca.fill_polys else [ca.boundary_pts]
        for idx in prims_by_net.get(ca.net, []):
            cp = copper_prims[idx]
            if ca.layer_id not in cp.layers:
                continue
            # Representative test points for cp
            test_pts: list[Point] = []
            gk, gv = cp.geom
            if gk == "circle":
                test_pts.append((gv[0], gv[1]))
            elif gk == "capsule":
                test_pts.extend([gv[0], gv[1]])
            elif gk == "poly" and gv:
                cx = sum(p[0] for p in gv) / len(gv)
                cy = sum(p[1] for p in gv) / len(gv)
                test_pts.append((cx, cy))
            for pt in test_pts:
                in_pour = any(_point_in_polygon(pt, poly) for poly in polys)
                if in_pour and not any(_point_in_polygon(pt, cut) for cut in cutout_by_layer.get(ca.layer_id, [])):
                    uf_copper.union(idx, ca_node)
                    break

    pad_to_component: dict[int, int] = {}
    pads_by_net: dict[str, list[tuple[int, PcbPad]]] = defaultdict(list)
    for idx, cp in enumerate(copper_prims):
        if cp.pad_idx is not None:
            comp_id = uf_copper.find(idx)
            pad_to_component[cp.pad_idx] = comp_id
            if pads[cp.pad_idx].net:
                pads_by_net[pads[cp.pad_idx].net].append((cp.pad_idx, pads[cp.pad_idx]))

    unconnected_nets: dict[str, list[str]] = {}
    for net, net_pads in pads_by_net.items():
        if len(net_pads) < 2:
            continue
        roots = {uf_copper.find(i) for i, _ in net_pads}
        if len(roots) > 1:
            desc = [f"{p.designator}.{p.number}@({p.cx},{p.cy})" for _, p in net_pads]
            unconnected_nets[net] = desc
            drc_errors.append(f"Unconnected net / open ratline '{net}' across {len(roots)} islands: {desc}")

    # 4. Copper Clearance, Shorts & Pad Overlaps
    for i in range(len(copper_prims)):
        pa = copper_prims[i]
        for j in range(i + 1, len(copper_prims)):
            pb = copper_prims[j]
            if not (pa.layers & pb.layers):
                continue
            same_net = bool(pa.net) and (pa.net == pb.net)
            if pa.kind == "PAD" and pb.kind == "PAD":
                d = _geom_distance(pa.geom, pb.geom)
                if d <= 0.0:
                    drc_errors.append(f"Overlapping pads: {pa.label} and {pb.label}")
                elif not same_net and d < MIN_COPPER_CLEARANCE:
                    drc_errors.append(
                        f"Copper clearance violation ({d:.3f} < {MIN_COPPER_CLEARANCE}): {pa.label} ({pa.net}) vs {pb.label} ({pb.net})"
                    )
            elif not same_net:
                d = _geom_distance(pa.geom, pb.geom)
                if d <= 0.0:
                    drc_errors.append(f"Copper short circuit: {pa.label} ({pa.net}) vs {pb.label} ({pb.net})")
                elif d < MIN_COPPER_CLEARANCE:
                    drc_errors.append(
                        f"Copper clearance violation ({d:.3f} < {MIN_COPPER_CLEARANCE}): {pa.label} ({pa.net}) vs {pb.label} ({pb.net})"
                    )

    # Check COPPERAREA~ fillData polygons against foreign copper if fillData is populated
    for ca in copper_areas:
        if not ca.fill_polys:
            continue
        for fpoly in ca.fill_polys:
            for cp in copper_prims:
                if ca.layer_id not in cp.layers or (cp.net == ca.net and cp.net):
                    continue
                d = _geom_distance(("poly", fpoly), cp.geom)
                if d <= 0.0:
                    drc_errors.append(f"Copper pour short: COPPERAREA({ca.net}) vs {cp.label} ({cp.net})")
                elif d < MIN_COPPER_CLEARANCE:
                    drc_errors.append(
                        f"Copper pour clearance ({d:.3f} < {MIN_COPPER_CLEARANCE}): COPPERAREA({ca.net}) vs {cp.label}"
                    )

    # 5. Footprint Courtyard Overlap (per board side: top={1,11}, bot={2,11})
    def _fp_bbox(fp: PcbFootprint, side_layers: set[str]) -> tuple[float, float, float, float] | None:
        side_pads = [p for p in fp.pads if p.layers & side_layers]
        if not side_pads:
            return None
        xs: list[float] = []
        ys: list[float] = []
        for p in side_pads:
            gk, gv = _pad_to_geom(p)
            if gk == "circle":
                cx, cy, r = gv
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
            else:
                for px, py in gv:
                    xs.append(px)
                    ys.append(py)
        pad_margin = 0.1
        return (min(xs) - pad_margin, min(ys) - pad_margin, max(xs) + pad_margin, max(ys) + pad_margin)

    fp_list = list(footprints.values())
    for side_name, side_layers in (("top", {"1"}), ("bottom", {"2"})):
        boxes: list[tuple[str, tuple[float, float, float, float]]] = []
        for fp in fp_list:
            bb = _fp_bbox(fp, side_layers)
            if bb is not None:
                boxes.append((fp.designator, bb))
        for i in range(len(boxes)):
            d1, b1 = boxes[i]
            for j in range(i + 1, len(boxes)):
                d2, b2 = boxes[j]
                if b1[0] < b2[2] and b1[2] > b2[0] and b1[1] < b2[3] and b1[3] > b2[1]:
                    drc_errors.append(f"Footprint courtyard overlap on {side_name} side: {d1} vs {d2}")

    return PcbAnalysis(
        schema_errors=schema_errors,
        drc_errors=drc_errors,
        footprints=footprints,
        all_designators=all_designators,
        pads=pads,
        tracks=tracks,
        vias=vias,
        copper_areas=copper_areas,
        solid_regions=solid_regions,
        holes=holes,
        board_outline_poly=board_poly,
        board_outline_area=board_area,
        unconnected_nets=unconnected_nets,
        pad_to_component=pad_to_component,
    )


# ---------------------------------------------------------------------------
# High-Level Circuit & Cross-Check Queries (F1-F6)
# ---------------------------------------------------------------------------

def pin_net(sch: SchematicAnalysis, designator: str, spice_pin: str) -> str | None:
    return sch.pin_to_net.get((designator, str(spice_pin)))


def pins_connected(sch: SchematicAnalysis, pin_a: tuple[str, str], pin_b: tuple[str, str]) -> bool:
    ca = sch.pin_components.get((pin_a[0], str(pin_a[1])))
    cb = sch.pin_components.get((pin_b[0], str(pin_b[1])))
    return ca is not None and cb is not None and ca == cb


def find_two_pin_bridging(
    sch: SchematicAnalysis,
    prefix: str,
    net_a: str,
    net_b: str,
) -> list[SchComponent]:
    """Return all components starting with prefix whose two pins bridge net_a and net_b."""
    matches: list[SchComponent] = []
    for des, comp in sch.components.items():
        if not des.startswith(prefix) or len(comp.pins) < 2:
            continue
        nets = [pin_net(sch, des, p.spice_pin) for p in comp.pins]
        if net_a in nets and net_b in nets:
            matches.append(comp)
    return matches


def verify_schematic_pcb_sync(sch: SchematicAnalysis, pcb: PcbAnalysis) -> list[str]:
    errs: list[str] = []
    sch_set = set(sch.components.keys())
    pcb_set = set(pcb.footprints.keys())
    if sch_set != pcb_set:
        errs.append(
            f"Designator mismatch: only_in_sch={sorted(sch_set - pcb_set)}, only_in_pcb={sorted(pcb_set - sch_set)}"
        )
    # Pad numbers & multi-pin net equivalence
    pcb_pads_by_key: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, pad in enumerate(pcb.pads):
        if pad.designator:
            pcb_pads_by_key[(pad.designator, str(pad.number))].append(idx)

    for des, comp in sch.components.items():
        if des not in pcb.footprints:
            continue
        fp = pcb.footprints[des]
        sch_pins = {str(p.spice_pin) for p in comp.pins}
        pcb_nums = {str(p.number) for p in fp.pads}
        if sch_pins != pcb_nums:
            errs.append(f"Pad mismatch on {des}: sch={sorted(sch_pins)}, pcb={sorted(pcb_nums)}")

    for net_name, pin_keys in sch.net_to_pins.items():
        if len(pin_keys) < 2:
            continue
        pcb_comp_ids: set[int] = set()
        pcb_net_names: set[str] = set()
        for des, pnum in pin_keys:
            pidxs = pcb_pads_by_key.get((des, str(pnum)), [])
            if not pidxs:
                errs.append(f"Missing PCB pad for {des}.{pnum} (sch net '{net_name}')")
                continue
            for pi in pidxs:
                pcb_comp_ids.add(pcb.pad_to_component[pi])
                pcb_net_names.add(pcb.pads[pi].net)
        if len(pcb_comp_ids) > 1:
            errs.append(f"Schematic net '{net_name}' is split across {len(pcb_comp_ids)} PCB copper components")
        if "" in pcb_net_names:
            errs.append(f"Schematic net '{net_name}' has PCB pad with empty net string")
    return errs


def min_copper_track_width_on_net(pcb: PcbAnalysis, net: str) -> float | None:
    widths = [tr.stroke_width for tr in pcb.tracks if tr.layer_id in {"1", "2"} and tr.net == net]
    return min(widths) if widths else None


def pcb_pads_connected(pcb: PcbAnalysis, pad_a: tuple[str, str], pad_b: tuple[str, str]) -> bool:
    idx_a = [i for i, p in enumerate(pcb.pads) if p.designator == pad_a[0] and str(p.number) == str(pad_a[1])]
    idx_b = [i for i, p in enumerate(pcb.pads) if p.designator == pad_b[0] and str(p.number) == str(pad_b[1])]
    if not idx_a or not idx_b:
        return False
    comps_a = {pcb.pad_to_component[i] for i in idx_a}
    comps_b = {pcb.pad_to_component[i] for i in idx_b}
    return bool(comps_a & comps_b)


def load_json_file(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
