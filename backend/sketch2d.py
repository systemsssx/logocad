"""2D industrial sketch engine with hybrid Shapely boolean ops and exact analytical loops."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union


EPS = 1e-6


# ---------------- Exact Analytical 2D Primitives ----------------

@dataclass
class LineSeg:
    x1: float
    y1: float
    x2: float
    y2: float


@dataclass
class ArcSeg:
    cx: float
    cy: float
    r: float
    start_deg: float
    sweep_deg: float  # positive CCW, negative CW


@dataclass
class FullCircle:
    cx: float
    cy: float
    r: float


@dataclass
class FullEllipse:
    cx: float
    cy: float
    rx: float
    ry: float


ExactLoopItem = Union[FullCircle, FullEllipse, List[Union[LineSeg, ArcSeg]]]


@dataclass
class ExactLoop:
    kind: str  # "circle", "ellipse", "segments"
    data: ExactLoopItem
    is_hole: bool = False  # False = additive outer, True = subtractive inner hole


def _transform_exact_loop(loop: ExactLoop, sx: float, sy: float, dx: float = 0.0, dy: float = 0.0) -> Optional[ExactLoop]:
    if loop.kind == "circle":
        c: FullCircle = loop.data  # type: ignore
        if abs(sx - sy) < 1e-7:
            return ExactLoop("circle", FullCircle(c.cx * sx + dx, c.cy * sy + dy, c.r * abs(sx)), loop.is_hole)
        return ExactLoop("ellipse", FullEllipse(c.cx * sx + dx, c.cy * sy + dy, c.r * abs(sx), c.r * abs(sy)), loop.is_hole)
    if loop.kind == "ellipse":
        e: FullEllipse = loop.data  # type: ignore
        return ExactLoop("ellipse", FullEllipse(e.cx * sx + dx, e.cy * sy + dy, e.rx * abs(sx), e.ry * abs(sy)), loop.is_hole)
    if loop.kind == "segments":
        if abs(sx - sy) > 1e-7:
            # Non-uniform scale distorts circular arcs into elliptic arcs; fall back to sampled wire
            return None
        segs: List[Union[LineSeg, ArcSeg]] = loop.data  # type: ignore
        out: List[Union[LineSeg, ArcSeg]] = []
        s = sx
        for seg in segs:
            if isinstance(seg, LineSeg):
                out.append(LineSeg(seg.x1 * s + dx, seg.y1 * s + dy, seg.x2 * s + dx, seg.y2 * s + dy))
            elif isinstance(seg, ArcSeg):
                out.append(ArcSeg(seg.cx * s + dx, seg.cy * s + dy, seg.r * abs(s), seg.start_deg, seg.sweep_deg))
        return ExactLoop("segments", out, loop.is_hole)
    return None


def _sample_arc(cx: float, cy: float, r: float, start_deg: float, sweep_deg: float, max_step_deg: float = 4.0) -> List[Tuple[float, float]]:
    n = max(4, int(math.ceil(abs(sweep_deg) / max_step_deg)))
    pts: List[Tuple[float, float]] = []
    for i in range(n + 1):
        a = math.radians(start_deg + sweep_deg * (i / n))
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _exact_loop_to_polygon(loop: ExactLoop) -> Polygon:
    if loop.kind == "circle":
        c: FullCircle = loop.data  # type: ignore
        pts = _sample_arc(c.cx, c.cy, c.r, 0.0, 360.0, max_step_deg=3.0)[:-1]
        return Polygon(pts)
    if loop.kind == "ellipse":
        e: FullEllipse = loop.data  # type: ignore
        n = 128
        pts = [(e.cx + e.rx * math.cos(2 * math.pi * i / n), e.cy + e.ry * math.sin(2 * math.pi * i / n)) for i in range(n)]
        return Polygon(pts)
    pts_all: List[Tuple[float, float]] = []
    segs: List[Union[LineSeg, ArcSeg]] = loop.data  # type: ignore
    for seg in segs:
        if isinstance(seg, LineSeg):
            if not pts_all or math.hypot(pts_all[-1][0] - seg.x1, pts_all[-1][1] - seg.y1) > 1e-6:
                pts_all.append((seg.x1, seg.y1))
            pts_all.append((seg.x2, seg.y2))
        elif isinstance(seg, ArcSeg):
            arc_pts = _sample_arc(seg.cx, seg.cy, seg.r, seg.start_deg, seg.sweep_deg, max_step_deg=3.0)
            for pt in arc_pts:
                if not pts_all or math.hypot(pts_all[-1][0] - pt[0], pts_all[-1][1] - pt[1]) > 1e-6:
                    pts_all.append(pt)
    if len(pts_all) >= 3 and math.hypot(pts_all[0][0] - pts_all[-1][0], pts_all[0][1] - pts_all[-1][1]) < 1e-6:
        pts_all.pop()
    poly = Polygon(pts_all)
    if not poly.is_valid:
        poly = poly.buffer(0)
    return poly


def _clean_geom(geom: Optional[BaseGeometry]) -> Optional[BaseGeometry]:
    if geom is None or geom.is_empty:
        return None
    if not geom.is_valid:
        geom = geom.buffer(0)
    if geom.is_empty:
        return None
    if isinstance(geom, Polygon):
        return geom if geom.area > 1e-9 else None
    if isinstance(geom, MultiPolygon):
        polys = [p for p in geom.geoms if p.area > 1e-9]
        if not polys:
            return None
        return polys[0] if len(polys) == 1 else MultiPolygon(polys)
    # Collection containing polygons
    polys = [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon) and g.area > 1e-9]
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else MultiPolygon(polys)


@dataclass
class SketchState:
    """Tracks active 2D filled face geometry, pending wire contours, scaling, and exact analytical loops."""

    active_geom: Optional[BaseGeometry] = None
    pending_geom: Optional[BaseGeometry] = None
    active_exact: Optional[List[ExactLoop]] = None
    pending_exact: Optional[ExactLoop] = None

    # Open 2D wire path (e.g. DRAW GO 30 DONE without CLOSE/FILL)
    pending_open_segs: Optional[List[Union[LineSeg, ArcSeg]]] = None
    pending_open_pts: Optional[List[Tuple[float, float]]] = None

    # Base unscaled snapshots for SCALE_TO (both Face and Wire)
    base_geom: Optional[BaseGeometry] = None
    base_exact: Optional[List[ExactLoop]] = None
    base_pending_geom: Optional[BaseGeometry] = None
    base_pending_exact: Optional[ExactLoop] = None
    base_pending_open_segs: Optional[List[Union[LineSeg, ArcSeg]]] = None
    base_pending_open_pts: Optional[List[Tuple[float, float]]] = None

    scale_x: float = 1.0
    scale_y: float = 1.0

    # Local 2D offset (used by AT2D / SHIFT2D)
    offset_x: float = 0.0
    offset_y: float = 0.0
    pen_width: float = 0.0

    def clone(self) -> "SketchState":
        return copy.deepcopy(self)

    def has_face(self) -> bool:
        return self.active_geom is not None

    def has_wire(self) -> bool:
        return self.active_geom is None and (
            self.pending_geom is not None or self.pending_open_pts is not None
        )

    def clear(self) -> None:
        self.active_geom = None
        self.pending_geom = None
        self.active_exact = None
        self.pending_exact = None
        self.pending_open_segs = None
        self.pending_open_pts = None
        self.base_geom = None
        self.base_exact = None
        self.base_pending_geom = None
        self.base_pending_exact = None
        self.base_pending_open_segs = None
        self.base_pending_open_pts = None
        self.scale_x = 1.0
        self.scale_y = 1.0

    def ensure_active(self) -> None:
        """Promote pending shape automatically when 2D face-only ops (like OFFSET) are invoked."""
        if self.active_geom is None and (self.pending_geom is not None or self.pending_open_pts is not None):
            self.fill()

    def set_pending(self, geom: Optional[BaseGeometry], exact: Optional[ExactLoop] = None) -> None:
        self.pending_geom = _clean_geom(geom)
        self.pending_exact = exact
        self.pending_open_segs = None
        self.pending_open_pts = None
        self._refresh_pending_base()

    def set_pending_open(self, segs: List[Union[LineSeg, ArcSeg]], pts: List[Tuple[float, float]]) -> None:
        self.pending_geom = None
        self.pending_exact = None
        self.pending_open_segs = copy.deepcopy(segs)
        self.pending_open_pts = list(pts)
        self._refresh_pending_base()

    def _refresh_pending_base(self) -> None:
        self.base_pending_geom = copy.deepcopy(self.pending_geom)
        self.base_pending_exact = copy.deepcopy(self.pending_exact)
        self.base_pending_segs = None
        self.base_pending_open_segs = copy.deepcopy(self.pending_open_segs)
        self.base_pending_open_pts = list(self.pending_open_pts) if self.pending_open_pts is not None else None
        if self.active_geom is None:
            self.scale_x = 1.0
            self.scale_y = 1.0

    def fill(self) -> None:
        # If pending is an open polyline with >= 3 points, close it into a polygon on explicit FILL
        if self.pending_geom is None and self.pending_open_pts is not None and len(self.pending_open_pts) >= 3:
            segs = list(self.pending_open_segs or [])
            p0, p1 = self.pending_open_pts[0], self.pending_open_pts[-1]
            if math.hypot(p0[0] - p1[0], p0[1] - p1[1]) > 1e-6:
                segs.append(LineSeg(p1[0], p1[1], p0[0], p0[1]))
            lp = ExactLoop("segments", segs)
            self.pending_geom = _clean_geom(_exact_loop_to_polygon(lp))
            self.pending_exact = lp
            self.pending_open_segs = None
            self.pending_open_pts = None

        if self.pending_geom is None:
            return
        p_geom = self.pending_geom
        p_exact = self.pending_exact

        if self.active_geom is None:
            self.active_geom = p_geom
            self.active_exact = [copy.deepcopy(p_exact)] if p_exact is not None else None
        else:
            # Check disjoint fast-path for exact analytical loops
            new_exact = None
            if self.active_exact is not None and p_exact is not None:
                if self.active_geom.disjoint(p_geom):
                    new_exact = copy.deepcopy(self.active_exact) + [copy.deepcopy(p_exact)]
            self.active_geom = _clean_geom(unary_union([self.active_geom, p_geom]))
            self.active_exact = new_exact

        self.pending_geom = None
        self.pending_exact = None
        self.pending_open_segs = None
        self.pending_open_pts = None
        self._refresh_base()

    def erase(self) -> None:
        if self.pending_geom is None:
            self.pending_open_segs = None
            self.pending_open_pts = None
            return
        if self.active_geom is None:
            self.pending_geom = None
            self.pending_exact = None
            return
        p_geom = self.pending_geom
        p_exact = self.pending_exact

        new_exact = None
        if self.active_exact is not None and p_exact is not None:
            if self.active_geom.contains_properly(p_geom):
                existing_holes = [l for l in self.active_exact if l.is_hole]
                disjoint_holes = True
                for h in existing_holes:
                    if not _exact_loop_to_polygon(h).disjoint(p_geom):
                        disjoint_holes = False
                        break
                if disjoint_holes:
                    hole_copy = copy.deepcopy(p_exact)
                    hole_copy.is_hole = True
                    new_exact = copy.deepcopy(self.active_exact) + [hole_copy]

        self.active_geom = _clean_geom(self.active_geom.difference(p_geom))
        self.active_exact = new_exact
        self.pending_geom = None
        self.pending_exact = None
        self._refresh_base()

    def clip(self) -> None:
        if self.pending_geom is None:
            return
        if self.active_geom is None:
            self.fill()
            return
        self.active_geom = _clean_geom(self.active_geom.intersection(self.pending_geom))
        self.active_exact = None
        self.pending_geom = None
        self.pending_exact = None
        self._refresh_base()

    def _refresh_base(self) -> None:
        self.base_geom = copy.deepcopy(self.active_geom)
        self.base_exact = copy.deepcopy(self.active_exact)
        self.scale_x = 1.0
        self.scale_y = 1.0

    def apply_scale(self, sx: float, sy: Optional[float] = None, absolute: bool = False) -> None:
        sy_val = sx if sy is None else sy
        if sx <= 0 or sy_val <= 0:
            raise ValueError("SCALE 缩放比例必须大于 0")

        # If scaling an unfilled Wire, keep it strictly as a Wire!
        if self.active_geom is None:
            if self.pending_geom is not None:
                if absolute:
                    if self.base_pending_geom is None:
                        self._refresh_pending_base()
                    self.scale_x, self.scale_y = float(sx), float(sy_val)
                    self.pending_geom = _clean_geom(
                        affinity.scale(self.base_pending_geom, xfact=self.scale_x, yfact=self.scale_y, origin=(0.0, 0.0))
                    )
                    self.pending_exact = (
                        _transform_exact_loop(self.base_pending_exact, self.scale_x, self.scale_y)
                        if self.base_pending_exact is not None else None
                    )
                else:
                    self.scale_x *= float(sx)
                    self.scale_y *= float(sy_val)
                    self.pending_geom = _clean_geom(
                        affinity.scale(self.pending_geom, xfact=float(sx), yfact=float(sy_val), origin=(0.0, 0.0))
                    )
                    self.pending_exact = (
                        _transform_exact_loop(self.pending_exact, float(sx), float(sy_val))
                        if self.pending_exact is not None else None
                    )
            elif self.pending_open_pts is not None:
                if absolute:
                    if self.base_pending_open_pts is None:
                        self._refresh_pending_base()
                    self.scale_x, self.scale_y = float(sx), float(sy_val)
                    src_pts = self.base_pending_open_pts or []
                    src_segs = self.base_pending_open_segs or []
                else:
                    self.scale_x *= float(sx)
                    self.scale_y *= float(sy_val)
                    src_pts = self.pending_open_pts or []
                    src_segs = self.pending_open_segs or []
                fx = self.scale_x if absolute else float(sx)
                fy = self.scale_y if absolute else float(sy_val)
                self.pending_open_pts = [(x * fx, y * fy) for x, y in src_pts]
                if abs(fx - fy) < 1e-7:
                    new_segs: List[Union[LineSeg, ArcSeg]] = []
                    for seg in src_segs:
                        if isinstance(seg, LineSeg):
                            new_segs.append(LineSeg(seg.x1 * fx, seg.y1 * fy, seg.x2 * fx, seg.y2 * fy))
                        elif isinstance(seg, ArcSeg):
                            new_segs.append(ArcSeg(seg.cx * fx, seg.cy * fy, seg.r * abs(fx), seg.start_deg, seg.sweep_deg))
                    self.pending_open_segs = new_segs
                else:
                    self.pending_open_segs = None
            return

        if absolute:
            if self.base_geom is None:
                self._refresh_base()
            self.scale_x = float(sx)
            self.scale_y = float(sy_val)
            self.active_geom = _clean_geom(
                affinity.scale(self.base_geom, xfact=self.scale_x, yfact=self.scale_y, origin=(0.0, 0.0))
            )
            if self.base_exact is not None:
                transformed: List[ExactLoop] = []
                ok = True
                for lp in self.base_exact:
                    tl = _transform_exact_loop(lp, self.scale_x, self.scale_y)
                    if tl is None:
                        ok = False
                        break
                    transformed.append(tl)
                self.active_exact = transformed if ok else None
            else:
                self.active_exact = None
        else:
            self.scale_x *= float(sx)
            self.scale_y *= float(sy_val)
            self.active_geom = _clean_geom(
                affinity.scale(self.active_geom, xfact=float(sx), yfact=float(sy_val), origin=(0.0, 0.0))
            )
            if self.active_exact is not None:
                transformed = []
                ok = True
                for lp in self.active_exact:
                    tl = _transform_exact_loop(lp, float(sx), float(sy_val))
                    if tl is None:
                        ok = False
                        break
                    transformed.append(tl)
                self.active_exact = transformed if ok else None

    def offset(self, dist: float) -> None:
        self.ensure_active()
        if self.active_geom is None:
            return
        self.active_geom = _clean_geom(self.active_geom.buffer(dist, join_style="mitre", quad_segs=24))
        self.active_exact = None
        self._refresh_base()

    def shell2d(self, thickness: float) -> None:
        if thickness <= 0:
            raise ValueError("SHELL2D 壁厚必须大于 0")
        self.ensure_active()
        if self.active_geom is None:
            return
        inner = self.active_geom.buffer(-thickness, join_style="mitre", quad_segs=24)
        if inner and not inner.is_empty:
            self.active_geom = _clean_geom(self.active_geom.difference(inner))
            self.active_exact = None
            self._refresh_base()

    def fillet2d(self, r: float) -> None:
        if r <= 0:
            return
        self.ensure_active()
        if self.active_geom is None:
            return
        # Morphological rounding of exterior & interior corners
        g = self.active_geom.buffer(-r, join_style="round", quad_segs=20).buffer(r, join_style="round", quad_segs=20)
        g = g.buffer(r, join_style="round", quad_segs=20).buffer(-r, join_style="round", quad_segs=20)
        cleaned = _clean_geom(g)
        if cleaned is not None:
            self.active_geom = cleaned
            self.active_exact = None
            self._refresh_base()

    def chamfer2d(self, c: float) -> None:
        if c <= 0:
            return
        self.ensure_active()
        if self.active_geom is None:
            return
        g = self.active_geom.buffer(-c, join_style="bevel", quad_segs=4).buffer(c, join_style="bevel", quad_segs=4)
        cleaned = _clean_geom(g)
        if cleaned is not None:
            self.active_geom = cleaned
            self.active_exact = None
            self._refresh_base()

    def hull2d(self) -> None:
        if self.pending_geom is not None:
            self.fill()
        if self.active_geom is None:
            return
        self.active_geom = _clean_geom(self.active_geom.convex_hull)
        self.active_exact = None
        self._refresh_base()

    def to_preview_dict(self) -> Dict[str, Any]:
        """Serialize filled 2D faces (loops) and unfilled 2D wire contours (wires) separately."""
        def extract_polys(geom: Optional[BaseGeometry]) -> List[Dict[str, Any]]:
            if geom is None or geom.is_empty:
                return []
            polys = [geom] if isinstance(geom, Polygon) else list(getattr(geom, "geoms", []))
            res = []
            for p in polys:
                if not isinstance(p, Polygon) or p.area <= 1e-9:
                    continue
                ext = [[round(x, 4), round(y, 4)] for x, y in list(p.exterior.coords)[:-1]]
                holes = [
                    [[round(x, 4), round(y, 4)] for x, y in list(r.coords)[:-1]]
                    for r in p.interiors
                ]
                res.append({"outer": ext, "holes": holes})
            return res

        active_polys = extract_polys(self.active_geom)
        wires: List[Dict[str, Any]] = []
        if self.pending_geom is not None:
            for item in extract_polys(self.pending_geom):
                if len(item["outer"]) >= 2:
                    wires.append({"pts": item["outer"], "closed": True})
                for h in item["holes"]:
                    if len(h) >= 2:
                        wires.append({"pts": h, "closed": True})
        if self.pending_open_pts is not None and len(self.pending_open_pts) >= 2:
            wires.append({
                "pts": [[round(x, 4), round(y, 4)] for x, y in self.pending_open_pts],
                "closed": False,
            })

        bbox = [0.0, 0.0, 0.0, 0.0]
        if self.active_geom is not None:
            bbox = list(self.active_geom.bounds)
        elif self.pending_geom is not None:
            bbox = list(self.pending_geom.bounds)
        elif self.pending_open_pts:
            xs = [pt[0] for pt in self.pending_open_pts]
            ys = [pt[1] for pt in self.pending_open_pts]
            bbox = [min(xs), min(ys), max(xs), max(ys)]

        area = float(self.active_geom.area) if self.active_geom is not None else 0.0
        kind = "face" if active_polys else ("wire" if wires else "empty")
        return {
            "kind": kind,
            "loops": active_polys,
            "wires": wires,
            "bbox": [round(v, 4) for v in bbox],
            "area": round(area, 4),
            "scale": [round(self.scale_x, 4), round(self.scale_y, 4)],
        }


# ---------------- 2D Industrial Shape Builders ----------------

def make_circle(d: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    if d <= 0:
        raise ValueError("CIRCLE 直径必须大于 0")
    r = d / 2.0
    loop = ExactLoop("circle", FullCircle(cx, cy, r))
    return _exact_loop_to_polygon(loop), loop


def make_ring(od: float, id_: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, Optional[ExactLoop]]:
    if od <= 0 or id_ < 0 or id_ >= od:
        raise ValueError("RING 外径必须大于内径且大于 0")
    outer = make_circle(od, cx, cy)[0]
    if id_ == 0:
        return outer, ExactLoop("circle", FullCircle(cx, cy, od / 2.0))
    inner = make_circle(id_, cx, cy)[0]
    return _clean_geom(outer.difference(inner)), None  # type: ignore


def make_ellipse(dx: float, dy: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    if dx <= 0 or dy <= 0:
        raise ValueError("ELLIPSE 长短轴直径必须大于 0")
    loop = ExactLoop("ellipse", FullEllipse(cx, cy, dx / 2.0, dy / 2.0))
    return _exact_loop_to_polygon(loop), loop


def make_rect(w: float, h: float, r: float = 0.0, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    if w <= 0 or h <= 0:
        raise ValueError("RECT 宽高必须大于 0")
    r = max(0.0, min(r, w / 2.0 - 1e-4, h / 2.0 - 1e-4))
    hw, hh = w / 2.0, h / 2.0
    if r <= 1e-5:
        pts = [(cx - hw, cy - hh), (cx + hw, cy - hh), (cx + hw, cy + hh), (cx - hw, cy + hh)]
        segs = [LineSeg(pts[i][0], pts[i][1], pts[(i + 1) % 4][0], pts[(i + 1) % 4][1]) for i in range(4)]
        loop = ExactLoop("segments", segs)
        return Polygon(pts), loop

    segs: List[Union[LineSeg, ArcSeg]] = [
        LineSeg(cx - hw + r, cy - hh, cx + hw - r, cy - hh),
        ArcSeg(cx + hw - r, cy - hh + r, r, -90.0, 90.0),
        LineSeg(cx + hw, cy - hh + r, cx + hw, cy + hh - r),
        ArcSeg(cx + hw - r, cy + hh - r, r, 0.0, 90.0),
        LineSeg(cx + hw - r, cy + hh, cx - hw + r, cy + hh),
        ArcSeg(cx - hw + r, cy + hh - r, r, 90.0, 90.0),
        LineSeg(cx - hw, cy + hh - r, cx - hw, cy - hh + r),
        ArcSeg(cx - hw + r, cy - hh + r, r, 180.0, 90.0),
    ]
    loop = ExactLoop("segments", segs)
    return _exact_loop_to_polygon(loop), loop


def make_poly(n: int, d: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    n = int(n)
    if n < 3 or d <= 0:
        raise ValueError("POLY 边数需 >= 3 且外接圆直径 > 0")
    r = d / 2.0
    pts = [
        (cx + r * math.cos(2 * math.pi * i / n + math.pi / 2), cy + r * math.sin(2 * math.pi * i / n + math.pi / 2))
        for i in range(n)
    ]
    segs = [LineSeg(pts[i][0], pts[i][1], pts[(i + 1) % n][0], pts[(i + 1) % n][1]) for i in range(n)]
    return Polygon(pts), ExactLoop("segments", segs)


def make_hex(s: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    """Hexagon by across-flats distance s (standard nut/bolt wrench size)."""
    if s <= 0:
        raise ValueError("HEX 对边宽度必须大于 0")
    d = s / math.cos(math.pi / 6.0)
    return make_poly(6, d, cx, cy)


def make_trapezoid(w_bottom: float, w_top: float, h: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    if h <= 0 or (w_bottom <= 0 and w_top <= 0):
        raise ValueError("TRAPEZOID 尺寸必须大于 0")
    hb, ht, hh = w_bottom / 2.0, w_top / 2.0, h / 2.0
    pts = [(cx - hb, cy - hh), (cx + hb, cy - hh), (cx + ht, cy + hh), (cx - ht, cy + hh)]
    segs = [LineSeg(pts[i][0], pts[i][1], pts[(i + 1) % 4][0], pts[(i + 1) % 4][1]) for i in range(4)]
    return Polygon(pts), ExactLoop("segments", segs)


def make_slot(length: float, width: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    """Stadium/obround slot along X with total length and width."""
    if width <= 0 or length < width:
        raise ValueError("SLOT 总长必须 >= 槽宽且槽宽 > 0")
    r = width / 2.0
    span = max(0.0, (length - width) / 2.0)
    if span < 1e-6:
        return make_circle(width, cx, cy)
    segs: List[Union[LineSeg, ArcSeg]] = [
        LineSeg(cx - span, cy - r, cx + span, cy - r),
        ArcSeg(cx + span, cy, r, -90.0, 180.0),
        LineSeg(cx + span, cy + r, cx - span, cy + r),
        ArcSeg(cx - span, cy, r, 90.0, 180.0),
    ]
    loop = ExactLoop("segments", segs)
    return _exact_loop_to_polygon(loop), loop


def make_arc_slot(radius: float, angle_deg: float, width: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    """Circular arc adjustment slot centered at (cx, cy), symmetric around +Y axis."""
    if radius <= 0 or width <= 0 or abs(angle_deg) <= 0 or abs(angle_deg) >= 355:
        raise ValueError("ARC_SLOT 参数无效")
    r_tip = width / 2.0
    r_out = radius + r_tip
    r_in = max(0.05, radius - r_tip)
    half = abs(angle_deg) / 2.0
    a1 = 90.0 - half
    a2 = 90.0 + half
    a1_rad = math.radians(a1)
    a2_rad = math.radians(a2)
    c1x, c1y = cx + radius * math.cos(a1_rad), cy + radius * math.sin(a1_rad)
    c2x, c2y = cx + radius * math.cos(a2_rad), cy + radius * math.sin(a2_rad)
    segs: List[Union[LineSeg, ArcSeg]] = [
        ArcSeg(cx, cy, r_out, a1, 2 * half),
        ArcSeg(c2x, c2y, r_tip, a2, 180.0),
        ArcSeg(cx, cy, r_in, a2, -2 * half),
        ArcSeg(c1x, c1y, r_tip, a1 + 180.0, 180.0),
    ]
    loop = ExactLoop("segments", segs)
    return _exact_loop_to_polygon(loop), loop


def make_d_shaft(d: float, flat_thickness: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    """D-shaft profile: circle of diameter d clipped on +Y side at y = flat_thickness - d/2."""
    r = d / 2.0
    if d <= 0 or flat_thickness <= 0 or flat_thickness >= d:
        raise ValueError("D_SHAFT 需满足 0 < 扁位总厚 < 直径")
    y_cut = flat_thickness - r
    x_int = math.sqrt(max(0.0, r * r - y_cut * y_cut))
    ang_right = math.degrees(math.atan2(y_cut, x_int))
    ang_left = 180.0 - ang_right
    sweep = (360.0 + ang_right) - ang_left
    segs: List[Union[LineSeg, ArcSeg]] = [
        LineSeg(cx + x_int, cy + y_cut, cx - x_int, cy + y_cut),
        ArcSeg(cx, cy, r, ang_left, sweep),
    ]
    loop = ExactLoop("segments", segs)
    return _exact_loop_to_polygon(loop), loop


def make_key_hole(d: float, key_w: float, key_depth: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    """Bore of diameter d with top rectangular keyway of width key_w protruding key_depth above circle top."""
    r = d / 2.0
    if d <= 0 or key_w <= 0 or key_w >= d or key_depth <= 0:
        raise ValueError("KEY_HOLE 参数无效")
    hw = key_w / 2.0
    y_base = math.sqrt(max(0.0, r * r - hw * hw))
    y_top = r + key_depth
    ang_right = math.degrees(math.atan2(y_base, hw))
    ang_left = 180.0 - ang_right
    sweep = (360.0 + ang_right) - ang_left
    segs: List[Union[LineSeg, ArcSeg]] = [
        LineSeg(cx + hw, cy + y_base, cx + hw, cy + y_top),
        LineSeg(cx + hw, cy + y_top, cx - hw, cy + y_top),
        LineSeg(cx - hw, cy + y_top, cx - hw, cy + y_base),
        ArcSeg(cx, cy, r, ang_left, sweep),
    ]
    loop = ExactLoop("segments", segs)
    return _exact_loop_to_polygon(loop), loop


def _pts_to_poly_loop(pts: List[Tuple[float, float]]) -> Tuple[Polygon, ExactLoop]:
    segs = [LineSeg(pts[i][0], pts[i][1], pts[(i + 1) % len(pts)][0], pts[(i + 1) % len(pts)][1]) for i in range(len(pts))]
    return Polygon(pts), ExactLoop("segments", segs)


def make_l_sect(w: float, h: float, t: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    hw, hh = w / 2.0, h / 2.0
    pts = [
        (cx - hw, cy - hh),
        (cx + hw, cy - hh),
        (cx + hw, cy - hh + t),
        (cx - hw + t, cy - hh + t),
        (cx - hw + t, cy + hh),
        (cx - hw, cy + hh),
    ]
    return _pts_to_poly_loop(pts)


def make_u_sect(w: float, h: float, t: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    hw, hh = w / 2.0, h / 2.0
    pts = [
        (cx - hw, cy - hh),
        (cx + hw, cy - hh),
        (cx + hw, cy + hh),
        (cx + hw - t, cy + hh),
        (cx + hw - t, cy - hh + t),
        (cx - hw + t, cy - hh + t),
        (cx - hw + t, cy + hh),
        (cx - hw, cy + hh),
    ]
    return _pts_to_poly_loop(pts)


def make_t_sect(w: float, h: float, t: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    hw, hh, ht = w / 2.0, h / 2.0, t / 2.0
    pts = [
        (cx - ht, cy - hh),
        (cx + ht, cy - hh),
        (cx + ht, cy + hh - t),
        (cx + hw, cy + hh - t),
        (cx + hw, cy + hh),
        (cx - hw, cy + hh),
        (cx - hw, cy + hh - t),
        (cx - ht, cy + hh - t),
    ]
    return _pts_to_poly_loop(pts)


def make_i_sect(w: float, h: float, tw: float, tf: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    hw, hh, htw = w / 2.0, h / 2.0, tw / 2.0
    pts = [
        (cx - hw, cy - hh),
        (cx + hw, cy - hh),
        (cx + hw, cy - hh + tf),
        (cx + htw, cy - hh + tf),
        (cx + htw, cy + hh - tf),
        (cx + hw, cy + hh - tf),
        (cx + hw, cy + hh),
        (cx - hw, cy + hh),
        (cx - hw, cy + hh - tf),
        (cx - htw, cy + hh - tf),
        (cx - htw, cy - hh + tf),
        (cx - hw, cy - hh + tf),
    ]
    return _pts_to_poly_loop(pts)


def make_cross(w: float, h: float, t: float, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, ExactLoop]:
    hw, hh, ht = w / 2.0, h / 2.0, t / 2.0
    pts = [
        (cx - ht, cy - hh),
        (cx + ht, cy - hh),
        (cx + ht, cy - ht),
        (cx + hw, cy - ht),
        (cx + hw, cy + ht),
        (cx + ht, cy + ht),
        (cx + ht, cy + hh),
        (cx - ht, cy + hh),
        (cx - ht, cy + ht),
        (cx - hw, cy + ht),
        (cx - hw, cy - ht),
        (cx - ht, cy - ht),
    ]
    return _pts_to_poly_loop(pts)


def make_gear2d(module: float, teeth: int, pressure_deg: float = 20.0, cx: float = 0.0, cy: float = 0.0) -> Tuple[Polygon, None]:
    """Build an accurate involute spur gear 2D profile."""
    z = int(teeth)
    if module <= 0 or z < 5:
        raise ValueError("GEAR2D 模数需 > 0 且齿数需 >= 5")
    alpha = math.radians(pressure_deg)
    rp = module * z / 2.0
    rb = rp * math.cos(alpha)
    ra = rp + module
    rf = max(0.3, rp - 1.25 * module)
    inv_alpha = math.tan(alpha) - alpha
    half_tooth_base = (math.pi / (2.0 * z)) + inv_alpha

    t_max = math.sqrt(max(0.0, (ra / rb) ** 2 - 1.0))
    t_start = math.sqrt(max(0.0, (max(rf, rb) / rb) ** 2 - 1.0))
    samples = 8
    pts: List[Tuple[float, float]] = []

    for k in range(z):
        theta_c = 2.0 * math.pi * k / z
        # Root midpoint before tooth
        theta_root_prev = theta_c - math.pi / z
        if rf < rb:
            pts.append((cx + rf * math.cos(theta_root_prev), cy + rf * math.sin(theta_root_prev)))
            pts.append((cx + rf * math.cos(theta_c - half_tooth_base), cy + rf * math.sin(theta_c - half_tooth_base)))

        # Rising flank (right side of tooth in angle order)
        for s in range(samples + 1):
            t = t_start + (t_max - t_start) * (s / samples)
            r = rb * math.sqrt(1.0 + t * t)
            inv_t = t - math.atan(t)
            ang = min(theta_c, theta_c - half_tooth_base + inv_t)
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))

        # Falling flank (reverse order from addendum down to root)
        for s in range(samples, -1, -1):
            t = t_start + (t_max - t_start) * (s / samples)
            r = rb * math.sqrt(1.0 + t * t)
            inv_t = t - math.atan(t)
            ang = max(theta_c, theta_c + half_tooth_base - inv_t)
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))

        if rf < rb:
            pts.append((cx + rf * math.cos(theta_c + half_tooth_base), cy + rf * math.sin(theta_c + half_tooth_base)))

    poly = Polygon(pts)
    if not poly.is_valid:
        poly = poly.buffer(0)
    return poly, None


class DrawPathBuilder:
    """2D Logo-style turtle builder used inside DRAW ... DONE."""

    def __init__(self, start_x: float = 0.0, start_y: float = 0.0, pen_width: float = 0.0):
        self.x = start_x
        self.y = start_y
        self.heading_deg = 90.0  # Starts facing +Y (GO direction)
        self.pen_width = pen_width
        self.segments: List[Union[LineSeg, ArcSeg]] = []
        self.polyline_pts: List[Tuple[float, float]] = [(start_x, start_y)]
        self.closed = False

    def go(self, dist: float) -> None:
        rad = math.radians(self.heading_deg)
        nx = self.x + dist * math.cos(rad)
        ny = self.y + dist * math.sin(rad)
        if abs(dist) > 1e-8:
            self.segments.append(LineSeg(self.x, self.y, nx, ny))
            self.polyline_pts.append((nx, ny))
        self.x, self.y = nx, ny

    def back(self, dist: float) -> None:
        self.go(-dist)

    def turn_cw(self, deg: float) -> None:
        self.heading_deg = (self.heading_deg - deg) % 360.0

    def turn_ccw(self, deg: float) -> None:
        self.heading_deg = (self.heading_deg + deg) % 360.0

    def arc(self, radius: float, sweep_cw_deg: float) -> None:
        if radius <= 0 or abs(sweep_cw_deg) < 1e-6:
            return
        # Positive sweep_cw_deg turns clockwise (right of heading)
        rad = math.radians(self.heading_deg)
        if sweep_cw_deg > 0:
            # Center is 90 deg right of heading
            nx, ny = math.sin(rad), -math.cos(rad)
            cx, cy = self.x + radius * nx, self.y + radius * ny
            start_deg = math.degrees(math.atan2(self.y - cy, self.x - cx))
            sweep_ccw = -sweep_cw_deg
        else:
            # Center is 90 deg left of heading
            nx, ny = -math.sin(rad), math.cos(rad)
            cx, cy = self.x + radius * nx, self.y + radius * ny
            start_deg = math.degrees(math.atan2(self.y - cy, self.x - cx))
            sweep_ccw = -sweep_cw_deg  # positive CCW

        self.segments.append(ArcSeg(cx, cy, radius, start_deg, sweep_ccw))
        arc_pts = _sample_arc(cx, cy, radius, start_deg, sweep_ccw, max_step_deg=4.0)
        self.polyline_pts.extend(arc_pts[1:])
        end_rad = math.radians(start_deg + sweep_ccw)
        self.x = cx + radius * math.cos(end_rad)
        self.y = cy + radius * math.sin(end_rad)
        self.heading_deg = (self.heading_deg - sweep_cw_deg) % 360.0

    def move_to(self, x: float, y: float) -> None:
        if math.hypot(x - self.x, y - self.y) > 1e-8:
            self.segments.append(LineSeg(self.x, self.y, x, y))
            self.polyline_pts.append((x, y))
        self.x, self.y = x, y

    def close(self) -> None:
        if self.polyline_pts:
            sx, sy = self.polyline_pts[0]
            if math.hypot(sx - self.x, sy - self.y) > 1e-6:
                self.segments.append(LineSeg(self.x, self.y, sx, sy))
                self.polyline_pts.append((sx, sy))
                self.x, self.y = sx, sy
        self.closed = True

    def finish(self) -> Tuple[Optional[BaseGeometry], Optional[ExactLoop], Optional[List[Union[LineSeg, ArcSeg]]], Optional[List[Tuple[float, float]]]]:
        if len(self.polyline_pts) < 2:
            return None, None, None, None
        sx, sy = self.polyline_pts[0]
        is_closed = self.closed or math.hypot(sx - self.x, sy - self.y) <= 1e-4

        if not is_closed and self.pen_width > 0:
            line = LineString(self.polyline_pts)
            poly = line.buffer(self.pen_width / 2.0, cap_style="flat", join_style="mitre")
            # For simple straight stroke, build exact rect loop
            if len(self.segments) == 1 and isinstance(self.segments[0], LineSeg):
                s = self.segments[0]
                dx, dy = s.x2 - s.x1, s.y2 - s.y1
                length = math.hypot(dx, dy)
                if length > 1e-6:
                    ux, uy = dx / length, dy / length
                    px, py = -uy * (self.pen_width / 2.0), ux * (self.pen_width / 2.0)
                    pts = [
                        (s.x1 - px, s.y1 - py),
                        (s.x2 - px, s.y2 - py),
                        (s.x2 + px, s.y2 + py),
                        (s.x1 + px, s.y1 + py),
                    ]
                    p, lp = _pts_to_poly_loop(pts)
                    return p, lp, None, None
            return _clean_geom(poly), None, None, None

        if not is_closed:
            # Keep open wire strictly open (no auto-close, no fill)
            return None, None, list(self.segments), list(self.polyline_pts)

        if len(self.polyline_pts) < 3:
            return None, None, list(self.segments), list(self.polyline_pts)

        loop = ExactLoop("segments", self.segments)
        return _exact_loop_to_polygon(loop), loop, None, None
