"""LogoCAD 3D kernel: 3D turtle state machine, NURBS smooth thru-sections, resilient booleans, and B-Rep/STEP/DXF/STL exporters."""

from __future__ import annotations

import colorsys
import copy
import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import ezdxf
import numpy as np
from shapely.geometry import MultiPolygon, Polygon

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge,
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakePolygon,
    BRepBuilderAPI_MakeVertex,
    BRepBuilderAPI_MakeWire,
    BRepBuilderAPI_Transform,
)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepLib import BRepLib
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid, BRepOffsetAPI_ThruSections
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCone,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism,
    BRepPrimAPI_MakeRevol,
    BRepPrimAPI_MakeSphere,
    BRepPrimAPI_MakeTorus,
    BRepPrimAPI_MakeWedge,
)
from OCP.GC import GC_MakeArcOfCircle
from OCP.GCPnts import GCPnts_TangentialDeflection
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
from OCP.gp import gp_Ax1, gp_Ax2, gp_Circ, gp_Dir, gp_Elips, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.ShapeFix import ShapeFix_Shape, ShapeFix_Solid
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.StlAPI import StlAPI_Writer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Shape, TopoDS_Wire
from OCP.BRep import BRep_Builder
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_ListOfShape

from .lexer_parser import (
    BinaryExpr,
    BlockCmdStmt,
    CallExpr,
    CmdStmt,
    Expr,
    FuncDefStmt,
    IfStmt,
    ListExpr,
    LiteralExpr,
    RepeatStmt,
    ReturnStmt,
    Stmt,
    SymbolicArg,
    SyntaxParseError,
    UnaryExpr,
    VarDeclStmt,
    VarExpr,
    parse_source,
)
from .sketch2d import (
    ArcSeg,
    DrawPathBuilder,
    ExactLoop,
    FullCircle,
    FullEllipse,
    LineSeg,
    SketchState,
    make_arc_slot,
    make_circle,
    make_cross,
    make_d_shaft,
    make_ellipse,
    make_gear2d,
    make_hex,
    make_i_sect,
    make_key_hole,
    make_l_sect,
    make_poly,
    make_rect,
    make_ring,
    make_slot,
    make_t_sect,
    make_trapezoid,
    make_u_sect,
)


class ExecutionError(Exception):
    def __init__(self, message: str, line: int = 1):
        super().__init__(f"第 {line} 行执行错误: {message}")
        self.message = message
        self.line = line


class _ReturnSignal(Exception):
    def __init__(self, value: Any):
        self.value = value


# Standard ISO metric clearance + socket cap counterbore / 90-deg countersink table (mm)
METRIC_FASTENERS: Dict[str, Dict[str, float]] = {
    "M2":   {"d_hole": 2.4,  "d_head": 4.0,  "h_head": 2.2,  "cs_head": 4.4},
    "M2.5": {"d_hole": 2.9,  "d_head": 5.0,  "h_head": 2.7,  "cs_head": 5.5},
    "M3":   {"d_hole": 3.4,  "d_head": 6.0,  "h_head": 3.4,  "cs_head": 6.6},
    "M4":   {"d_hole": 4.5,  "d_head": 8.0,  "h_head": 4.4,  "cs_head": 8.8},
    "M5":   {"d_hole": 5.5,  "d_head": 9.5,  "h_head": 5.4,  "cs_head": 10.6},
    "M6":   {"d_hole": 6.6,  "d_head": 11.0, "h_head": 6.4,  "cs_head": 12.6},
    "M8":   {"d_hole": 9.0,  "d_head": 14.5, "h_head": 8.5,  "cs_head": 16.5},
    "M10":  {"d_hole": 11.0, "d_head": 17.5, "h_head": 10.5, "cs_head": 20.5},
    "M12":  {"d_hole": 13.5, "d_head": 20.0, "h_head": 12.5, "cs_head": 24.5},
}


# ---------------- Rotation & Transform Helpers ----------------

def _rot_x(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=float)


def _rot_y(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=float)


def _rot_z(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=float)


@dataclass
class CursorPose:
    pos: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=float))
    rot: np.ndarray = field(default_factory=lambda: np.eye(3, dtype=float))

    def clone(self) -> "CursorPose":
        return CursorPose(self.pos.copy(), self.rot.copy())

    def to_trsf(self) -> gp_Trsf:
        """Convert cursor frame (local -> world) to OpenCASCADE gp_Trsf."""
        trsf = gp_Trsf()
        r = self.rot
        p = self.pos
        trsf.SetValues(
            float(r[0, 0]), float(r[0, 1]), float(r[0, 2]), float(p[0]),
            float(r[1, 0]), float(r[1, 1]), float(r[1, 2]), float(p[1]),
            float(r[2, 0]), float(r[2, 1]), float(r[2, 2]), float(p[2]),
        )
        return trsf

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pos": [round(float(v), 4) for v in self.pos],
            "x": [round(float(v), 5) for v in self.rot[:, 0]],
            "y": [round(float(v), 5) for v in self.rot[:, 1]],
            "z": [round(float(v), 5) for v in self.rot[:, 2]],
        }


def _transform_shape(shape: TopoDS_Shape, pose: CursorPose) -> TopoDS_Shape:
    return BRepBuilderAPI_Transform(shape, pose.to_trsf(), True).Shape()


# ---------------- OpenCASCADE Wire / Face / Solid Helpers ----------------

def _pt_on_pose(pose: CursorPose, x: float, y: float) -> gp_Pnt:
    w = pose.pos + pose.rot[:, 0] * x + pose.rot[:, 1] * y
    return gp_Pnt(float(w[0]), float(w[1]), float(w[2]))


def _exact_loop_to_wire(loop: ExactLoop, pose: CursorPose, sx: float, sy: float, reverse_winding: bool = False) -> Optional[TopoDS_Wire]:
    if loop.kind == "circle":
        c: FullCircle = loop.data  # type: ignore
        if abs(sx - sy) < 1e-6:
            center = _pt_on_pose(pose, c.cx * sx, c.cy * sy)
            normal = gp_Dir(float(pose.rot[0, 2]), float(pose.rot[1, 2]), float(pose.rot[2, 2]))
            x_dir = gp_Dir(float(pose.rot[0, 0]), float(pose.rot[1, 0]), float(pose.rot[2, 0]))
            ax2 = gp_Ax2(center, normal, x_dir)
            r = max(1e-4, c.r * abs(sx))
            edge = BRepBuilderAPI_MakeEdge(gp_Circ(ax2, r)).Edge()
            w = BRepBuilderAPI_MakeWire(edge).Wire()
            if reverse_winding:
                w.Reverse()
            return w
        # Non-uniform scale turns circle into ellipse
        rx, ry = max(1e-4, c.r * abs(sx)), max(1e-4, c.r * abs(sy))
        loop = ExactLoop("ellipse", FullEllipse(c.cx, c.cy, c.r, c.r), loop.is_hole)

    if loop.kind == "ellipse":
        e: FullEllipse = loop.data  # type: ignore
        rx = max(1e-4, e.rx * abs(sx))
        ry = max(1e-4, e.ry * abs(sy))
        center = _pt_on_pose(pose, e.cx * sx, e.cy * sy)
        normal = gp_Dir(float(pose.rot[0, 2]), float(pose.rot[1, 2]), float(pose.rot[2, 2]))
        if rx >= ry:
            x_dir = gp_Dir(float(pose.rot[0, 0]), float(pose.rot[1, 0]), float(pose.rot[2, 0]))
            el = gp_Elips(gp_Ax2(center, normal, x_dir), rx, ry)
        else:
            x_dir = gp_Dir(float(pose.rot[0, 1]), float(pose.rot[1, 1]), float(pose.rot[2, 1]))
            el = gp_Elips(gp_Ax2(center, normal, x_dir), ry, rx)
        w = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(el).Edge()).Wire()
        if reverse_winding:
            w.Reverse()
        return w

    if loop.kind == "segments" and abs(sx - sy) < 1e-6:
        segs = loop.data
        wb = BRepBuilderAPI_MakeWire()
        s = sx
        has_edge = False
        for seg in segs:  # type: ignore
            if isinstance(seg, LineSeg):
                p1 = _pt_on_pose(pose, seg.x1 * s, seg.y1 * s)
                p2 = _pt_on_pose(pose, seg.x2 * s, seg.y2 * s)
                if p1.Distance(p2) > 1e-5:
                    wb.Add(BRepBuilderAPI_MakeEdge(p1, p2).Edge())
                    has_edge = True
            elif isinstance(seg, ArcSeg):
                r_scaled = seg.r * abs(s)
                if r_scaled < 1e-5 or abs(seg.sweep_deg) < 1e-4:
                    continue
                a0 = math.radians(seg.start_deg)
                amid = math.radians(seg.start_deg + seg.sweep_deg * 0.5)
                a1 = math.radians(seg.start_deg + seg.sweep_deg)
                p0 = _pt_on_pose(pose, (seg.cx + seg.r * math.cos(a0)) * s, (seg.cy + seg.r * math.sin(a0)) * s)
                pm = _pt_on_pose(pose, (seg.cx + seg.r * math.cos(amid)) * s, (seg.cy + seg.r * math.sin(amid)) * s)
                p1 = _pt_on_pose(pose, (seg.cx + seg.r * math.cos(a1)) * s, (seg.cy + seg.r * math.sin(a1)) * s)
                if p0.Distance(p1) > 1e-5 and p0.Distance(pm) > 1e-5:
                    arc_geom = GC_MakeArcOfCircle(p0, pm, p1).Value()
                    wb.Add(BRepBuilderAPI_MakeEdge(arc_geom).Edge())
                    has_edge = True
        if has_edge and wb.IsDone():
            w = wb.Wire()
            if reverse_winding:
                w.Reverse()
            return w
    return None


def _coords_to_wire(coords: List[Tuple[float, float]], pose: CursorPose, reverse_winding: bool = False) -> Optional[TopoDS_Wire]:
    if len(coords) < 3:
        return None
    # Remove consecutive duplicates
    cleaned: List[Tuple[float, float]] = []
    for x, y in coords:
        if not cleaned or math.hypot(x - cleaned[-1][0], y - cleaned[-1][1]) > 1e-5:
            cleaned.append((x, y))
    if len(cleaned) >= 2 and math.hypot(cleaned[0][0] - cleaned[-1][0], cleaned[0][1] - cleaned[-1][1]) <= 1e-5:
        cleaned.pop()
    if len(cleaned) < 3:
        return None

    # Ensure CCW signed area in 2D local plane before optional reversal
    area2 = 0.0
    n = len(cleaned)
    for i in range(n):
        x1, y1 = cleaned[i]
        x2, y2 = cleaned[(i + 1) % n]
        area2 += x1 * y2 - x2 * y1
    if (area2 < 0 and not reverse_winding) or (area2 > 0 and reverse_winding):
        cleaned.reverse()

    poly_builder = BRepBuilderAPI_MakePolygon()
    for x, y in cleaned:
        poly_builder.Add(_pt_on_pose(pose, x, y))
    poly_builder.Close()
    if poly_builder.IsDone():
        return poly_builder.Wire()
    return None


def _sketch_to_wires(sketch: SketchState, pose: CursorPose) -> List[Tuple[TopoDS_Wire, List[TopoDS_Wire]]]:
    """Convert SketchState to list of (outer_wire, [inner_hole_wires]) in world 3D space."""
    sketch_geom = sketch.active_geom
    if sketch_geom is None or sketch_geom.is_empty:
        return []

    # Try exact analytical loops first when available
    if sketch.active_exact is not None:
        outers = [lp for lp in sketch.active_exact if not lp.is_hole]
        holes = [lp for lp in sketch.active_exact if lp.is_hole]
        if len(outers) == 1:
            ow = _exact_loop_to_wire(outers[0], pose, 1.0, 1.0, reverse_winding=False)
            if ow is not None:
                hws: List[TopoDS_Wire] = []
                all_ok = True
                for h in holes:
                    hw = _exact_loop_to_wire(h, pose, 1.0, 1.0, reverse_winding=True)
                    if hw is None:
                        all_ok = False
                        break
                    hws.append(hw)
                if all_ok:
                    return [(ow, hws)]

    polys = [sketch_geom] if isinstance(sketch_geom, Polygon) else list(getattr(sketch_geom, "geoms", []))
    res: List[Tuple[TopoDS_Wire, List[TopoDS_Wire]]] = []
    for p in polys:
        if not isinstance(p, Polygon) or p.area <= 1e-8:
            continue
        ow = _coords_to_wire(list(p.exterior.coords)[:-1], pose, reverse_winding=False)
        if ow is None:
            continue
        hws = []
        for interior in p.interiors:
            hw = _coords_to_wire(list(interior.coords)[:-1], pose, reverse_winding=True)
            if hw is not None:
                hws.append(hw)
        res.append((ow, hws))
    return res


def _sketch_to_pending_wires(sketch: SketchState, pose: CursorPose) -> List[TopoDS_Wire]:
    """Convert unfilled 2D pending closed or open wire contours into OpenCASCADE TopoDS_Wire."""
    if sketch.pending_exact is not None:
        w = _exact_loop_to_wire(sketch.pending_exact, pose, 1.0, 1.0, reverse_winding=False)
        if w is not None:
            return [w]

    if sketch.pending_geom is not None and not sketch.pending_geom.is_empty:
        polys = [sketch.pending_geom] if isinstance(sketch.pending_geom, Polygon) else list(getattr(sketch.pending_geom, "geoms", []))
        wires: List[TopoDS_Wire] = []
        for p in polys:
            if not isinstance(p, Polygon):
                continue
            ow = _coords_to_wire(list(p.exterior.coords)[:-1], pose, reverse_winding=False)
            if ow is not None:
                wires.append(ow)
            for interior in p.interiors:
                hw = _coords_to_wire(list(interior.coords)[:-1], pose, reverse_winding=False)
                if hw is not None:
                    wires.append(hw)
        if wires:
            return wires

    if sketch.pending_open_segs:
        wb = BRepBuilderAPI_MakeWire()
        has_edge = False
        for seg in sketch.pending_open_segs:
            if isinstance(seg, LineSeg):
                p1 = _pt_on_pose(pose, seg.x1, seg.y1)
                p2 = _pt_on_pose(pose, seg.x2, seg.y2)
                if p1.Distance(p2) > 1e-5:
                    wb.Add(BRepBuilderAPI_MakeEdge(p1, p2).Edge())
                    has_edge = True
            elif isinstance(seg, ArcSeg):
                if seg.r < 1e-5 or abs(seg.sweep_deg) < 1e-4:
                    continue
                a0 = math.radians(seg.start_deg)
                amid = math.radians(seg.start_deg + seg.sweep_deg * 0.5)
                a1 = math.radians(seg.start_deg + seg.sweep_deg)
                p0 = _pt_on_pose(pose, seg.cx + seg.r * math.cos(a0), seg.cy + seg.r * math.sin(a0))
                pm = _pt_on_pose(pose, seg.cx + seg.r * math.cos(amid), seg.cy + seg.r * math.sin(amid))
                p1 = _pt_on_pose(pose, seg.cx + seg.r * math.cos(a1), seg.cy + seg.r * math.sin(a1))
                if p0.Distance(p1) > 1e-5 and p0.Distance(pm) > 1e-5:
                    arc_geom = GC_MakeArcOfCircle(p0, pm, p1).Value()
                    wb.Add(BRepBuilderAPI_MakeEdge(arc_geom).Edge())
                    has_edge = True
        if has_edge and wb.IsDone():
            return [wb.Wire()]

    if sketch.pending_open_pts and len(sketch.pending_open_pts) >= 2:
        wb = BRepBuilderAPI_MakeWire()
        has_edge = False
        pts = sketch.pending_open_pts
        for idx in range(len(pts) - 1):
            p1 = _pt_on_pose(pose, pts[idx][0], pts[idx][1])
            p2 = _pt_on_pose(pose, pts[idx + 1][0], pts[idx + 1][1])
            if p1.Distance(p2) > 1e-5:
                wb.Add(BRepBuilderAPI_MakeEdge(p1, p2).Edge())
                has_edge = True
        if has_edge and wb.IsDone():
            return [wb.Wire()]

    return []


def _shape_has_solid(shape: Optional[TopoDS_Shape]) -> bool:
    if shape is None or shape.IsNull():
        return False
    return TopExp_Explorer(shape, TopAbs_SOLID).More()


def _fix_solid(shape: TopoDS_Shape) -> TopoDS_Shape:
    try:
        BRepLib.OrientClosedSolid_s(TopoDS.Solid_s(shape))
    except Exception:
        pass
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    if props.Mass() < 0:
        shape.Reverse()
    return shape


def _safe_fuse(a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    op = BRepAlgoAPI_Fuse(a, b)
    op.SetRunParallel(True)
    op.SetFuzzyValue(1e-4)
    op.Build()
    if op.IsDone():
        s = op.Shape()
        if not s.IsNull():
            return s
    # Fallback compound if degenerate fuse
    comp = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(comp)
    builder.Add(comp, a)
    builder.Add(comp, b)
    return comp


def _safe_cut(a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    op = BRepAlgoAPI_Cut(a, b)
    op.SetRunParallel(True)
    op.SetFuzzyValue(1e-4)
    op.Build()
    if op.IsDone():
        s = op.Shape()
        if not s.IsNull():
            return s
    raise RuntimeError("布尔差集计算失败，请检查相交几何是否退化")


def _safe_common(a: TopoDS_Shape, b: TopoDS_Shape) -> TopoDS_Shape:
    op = BRepAlgoAPI_Common(a, b)
    op.SetRunParallel(True)
    op.SetFuzzyValue(1e-4)
    op.Build()
    if op.IsDone():
        s = op.Shape()
        if not s.IsNull():
            return s
    raise RuntimeError("布尔交集计算失败")


def _compound_of(shapes: List[TopoDS_Shape]) -> TopoDS_Shape:
    if len(shapes) == 1:
        return shapes[0]
    comp = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(comp)
    for s in shapes:
        builder.Add(comp, s)
    return comp


def _wire_to_face(outer_wire: TopoDS_Wire, hole_wires: List[TopoDS_Wire], pose: CursorPose) -> TopoDS_Shape:
    pln = gp_Pln(
        gp_Pnt(float(pose.pos[0]), float(pose.pos[1]), float(pose.pos[2])),
        gp_Dir(float(pose.rot[0, 2]), float(pose.rot[1, 2]), float(pose.rot[2, 2])),
    )
    fb = BRepBuilderAPI_MakeFace(pln, outer_wire, True)
    for hw in hole_wires:
        fb.Add(hw)
    if fb.IsDone():
        return fb.Face()
    fb2 = BRepBuilderAPI_MakeFace(outer_wire)
    for hw in hole_wires:
        fb2.Add(hw)
    return fb2.Face()


# ---------------- BODY Lofting & NURBS Anti-Staircase Engine ----------------

@dataclass
class LoftStation:
    pose: CursorPose
    sketch: SketchState
    sharp: bool = False
    is_point: bool = False


def _slerp_rot(r0: np.ndarray, r1: np.ndarray, t: float) -> np.ndarray:
    """Smooth orthonormal rotation interpolation between two 3x3 frames."""
    rel = r0.T @ r1
    trace = np.clip((np.trace(rel) - 1.0) * 0.5, -1.0, 1.0)
    angle = math.acos(trace)
    if angle < 1e-6:
        return r0.copy()
    axis_vec = np.array([rel[2, 1] - rel[1, 2], rel[0, 2] - rel[2, 0], rel[1, 0] - rel[0, 1]], dtype=float)
    norm = np.linalg.norm(axis_vec)
    if norm < 1e-8:
        # 180 deg fallback
        return r0.copy() if t < 0.5 else r1.copy()
    k = axis_vec / norm
    K = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]], dtype=float)
    a = angle * t
    R_t = np.eye(3) + math.sin(a) * K + (1.0 - math.cos(a)) * (K @ K)
    return r0 @ R_t


def _sketch_same_shape(a: SketchState, b: SketchState) -> bool:
    if a.has_face() != b.has_face():
        return False
    if a.has_face():
        return a.active_geom is not None and b.active_geom is not None and a.active_geom.equals_exact(b.active_geom, 1e-5)
    if a.pending_geom is not None or b.pending_geom is not None:
        return a.pending_geom is not None and b.pending_geom is not None and a.pending_geom.equals_exact(b.pending_geom, 1e-5)
    return a.pending_open_pts == b.pending_open_pts


def _build_loft_segment(stations: List[LoftStation], ruled: bool = False) -> Optional[TopoDS_Shape]:
    if len(stations) < 2:
        return None

    is_solid_mode = stations[0].sketch.has_face()

    # Fast analytical prism check: 2 stations, identical rotation, identical sketch shape, pure normal offset
    if len(stations) == 2 and not stations[0].is_point and not stations[1].is_point:
        s0, s1 = stations[0], stations[1]
        rot_diff = np.linalg.norm(s0.pose.rot - s1.pose.rot)
        scale_diff = abs(s0.sketch.scale_x - s1.sketch.scale_x) + abs(s0.sketch.scale_y - s1.sketch.scale_y)
        delta = s1.pose.pos - s0.pose.pos
        normal_len = float(np.dot(delta, s0.pose.rot[:, 2]))
        in_plane = float(np.linalg.norm(delta - s0.pose.rot[:, 2] * normal_len))
        if rot_diff < 1e-5 and scale_diff < 1e-5 and abs(normal_len) > 1e-5 and in_plane < 1e-5 and _sketch_same_shape(s0.sketch, s1.sketch):
            vec = gp_Vec(float(delta[0]), float(delta[1]), float(delta[2]))
            if is_solid_mode:
                wire_groups = _sketch_to_wires(s0.sketch, s0.pose)
                solids: List[TopoDS_Shape] = []
                for ow, hws in wire_groups:
                    face = _wire_to_face(ow, hws, s0.pose)
                    prism = BRepPrimAPI_MakePrism(face, vec)
                    prism.Build()
                    if prism.IsDone():
                        solids.append(_fix_solid(prism.Shape()))
                if solids:
                    out = solids[0]
                    for extra in solids[1:]:
                        out = _safe_fuse(out, extra)
                    return out
            else:
                # Pure Wire -> thin open surface shell (zero thickness, no end caps)
                wire_list = _sketch_to_pending_wires(s0.sketch, s0.pose)
                shells: List[TopoDS_Shape] = []
                for w in wire_list:
                    prism = BRepPrimAPI_MakePrism(w, vec)
                    prism.Build()
                    if prism.IsDone():
                        shells.append(prism.Shape())
                if shells:
                    return _compound_of(shells)

    # Subdivide consecutive stations with large rotation delta (> 8 deg) to prevent hourglass pinch
    refined: List[LoftStation] = [stations[0]]
    for idx in range(1, len(stations)):
        prev = stations[idx - 1]
        curr = stations[idx]
        if not prev.is_point and not curr.is_point:
            rel = prev.pose.rot.T @ curr.pose.rot
            ang_deg = math.degrees(math.acos(np.clip((np.trace(rel) - 1.0) * 0.5, -1.0, 1.0)))
            if ang_deg > 8.0:
                steps = max(2, int(math.ceil(ang_deg / 6.0)))
                for k in range(1, steps):
                    t = k / steps
                    interp_pose = CursorPose(
                        pos=prev.pose.pos * (1.0 - t) + curr.pose.pos * t,
                        rot=_slerp_rot(prev.pose.rot, curr.pose.rot, t),
                    )
                    interp_sketch = prev.sketch.clone()
                    sx = prev.sketch.scale_x * (1.0 - t) + curr.sketch.scale_x * t
                    sy = prev.sketch.scale_y * (1.0 - t) + curr.sketch.scale_y * t
                    if prev.sketch.base_geom is not None or prev.sketch.pending_geom is not None or prev.sketch.pending_open_pts is not None:
                        interp_sketch.apply_scale(sx, sy, absolute=True)
                    refined.append(LoftStation(interp_pose, interp_sketch, sharp=False, is_point=False))
        refined.append(curr)

    use_ruled = ruled or (len(refined) == 2)

    if not is_solid_mode:
        # Thin open surface loft (isSolid=False) for unfilled 2D wires
        first_wires = _sketch_to_pending_wires(refined[0].sketch, refined[0].pose)
        if not first_wires:
            return None
        built_shells: List[TopoDS_Shape] = []
        for w_idx in range(len(first_wires)):
            shell_loft = BRepOffsetAPI_ThruSections(False, use_ruled, 1e-6)
            valid_count = 0
            for st in refined:
                if st.is_point:
                    pt = st.pose.pos
                    shell_loft.AddVertex(BRepBuilderAPI_MakeVertex(gp_Pnt(float(pt[0]), float(pt[1]), float(pt[2]))).Vertex())
                    valid_count += 1
                    continue
                wl = _sketch_to_pending_wires(st.sketch, st.pose)
                if w_idx < len(wl):
                    shell_loft.AddWire(wl[w_idx])
                    valid_count += 1
            if valid_count >= 2:
                shell_loft.CheckCompatibility(False)
                shell_loft.Build()
                if shell_loft.IsDone():
                    built_shells.append(shell_loft.Shape())
        return _compound_of(built_shells) if built_shells else None

    # Solid loft mode (Face -> Solid)
    first_wires = _sketch_to_wires(refined[0].sketch, refined[0].pose)
    if not first_wires:
        return None

    built_solids: List[TopoDS_Shape] = []
    num_islands = len(first_wires)

    for island_idx in range(num_islands):
        outer_loft = BRepOffsetAPI_ThruSections(True, use_ruled, 1e-6)
        hole_lofts: List[BRepOffsetAPI_ThruSections] = []
        hole_count = len(first_wires[island_idx][1])
        for _ in range(hole_count):
            hl = BRepOffsetAPI_ThruSections(True, use_ruled, 1e-6)
            hole_lofts.append(hl)

        valid_count = 0
        for st_idx, st in enumerate(refined):
            if st.is_point:
                pt = st.pose.pos
                outer_loft.AddVertex(BRepBuilderAPI_MakeVertex(gp_Pnt(float(pt[0]), float(pt[1]), float(pt[2]))).Vertex())
                for hl in hole_lofts:
                    hl.AddVertex(BRepBuilderAPI_MakeVertex(gp_Pnt(float(pt[0]), float(pt[1]), float(pt[2]))).Vertex())
                valid_count += 1
                continue

            w_list = _sketch_to_wires(st.sketch, st.pose)
            if island_idx >= len(w_list):
                continue
            ow, hws = w_list[island_idx]
            outer_loft.AddWire(ow)
            valid_count += 1
            for h_i, hl in enumerate(hole_lofts):
                if h_i < len(hws):
                    hw_use = hws[h_i]
                    if st_idx == 0 or st_idx == len(refined) - 1:
                        dir_sign = -1.0 if st_idx == 0 else 1.0
                        if st_idx == len(refined) - 1 and len(refined) >= 2:
                            dz_sign = float(np.dot(st.pose.pos - refined[st_idx - 1].pose.pos, st.pose.rot[:, 2]))
                            dir_sign = 1.0 if dz_sign >= 0 else -1.0
                        elif st_idx == 0 and len(refined) >= 2:
                            dz_sign = float(np.dot(refined[1].pose.pos - st.pose.pos, st.pose.rot[:, 2]))
                            dir_sign = -1.0 if dz_sign >= 0 else 1.0
                        ext_pose = st.pose.clone()
                        ext_pose.pos = ext_pose.pos + ext_pose.rot[:, 2] * (0.03 * dir_sign)
                        w_ext = _sketch_to_wires(st.sketch, ext_pose)
                        if island_idx < len(w_ext) and h_i < len(w_ext[island_idx][1]):
                            hw_use = w_ext[island_idx][1][h_i]
                    hl.AddWire(hw_use)

        if valid_count < 2:
            continue

        outer_loft.CheckCompatibility(False)
        outer_loft.Build()
        if not outer_loft.IsDone():
            continue
        outer_solid = _fix_solid(outer_loft.Shape())

        # Subtract inner hole cores
        hole_solids: List[TopoDS_Shape] = []
        for hl in hole_lofts:
            try:
                hl.CheckCompatibility(False)
                hl.Build()
                if hl.IsDone():
                    hole_solids.append(_fix_solid(hl.Shape()))
            except Exception:
                pass
        if hole_solids:
            outer_solid = _safe_cut(outer_solid, _compound_of(hole_solids))

        built_solids.append(outer_solid)

    if not built_solids:
        return None
    res = built_solids[0]
    for extra in built_solids[1:]:
        res = _safe_fuse(res, extra)
    return res


# ---------------- Mesh & Topology Edge Extraction ----------------

def extract_render_data(parts: List["PartItem"], linear_deflection: float = 0.08, angular_deflection: float = 0.22) -> Dict[str, Any]:
    render_parts: List[Dict[str, Any]] = []
    total_volume = 0.0
    total_area = 0.0
    solid_count = 0
    shell_count = 0
    g_xmin, g_ymin, g_zmin = float("inf"), float("inf"), float("inf")
    g_xmax, g_ymax, g_zmax = float("-inf"), float("-inf"), float("-inf")
    has_geom = False

    for part_idx, part in enumerate(parts):
        shape = part.shape
        if shape is None or shape.IsNull():
            continue
        has_geom = True

        is_solid = _shape_has_solid(shape)
        if is_solid:
            solid_count += 1
            vprops = GProp_GProps()
            BRepGProp.VolumeProperties_s(shape, vprops)
            total_volume += max(0.0, float(vprops.Mass()))
        else:
            shell_count += 1

        sprops = GProp_GProps()
        BRepGProp.SurfaceProperties_s(shape, sprops)
        total_area += max(0.0, float(sprops.Mass()))

        # Bounding box
        bbox = Bnd_Box()
        BRepBndLib.Add_s(shape, bbox)
        xmin, ymin, zmin, xmax, ymax, zmax = bbox.Get()
        g_xmin, g_ymin, g_zmin = min(g_xmin, xmin), min(g_ymin, ymin), min(g_zmin, zmin)
        g_xmax, g_ymax, g_zmax = max(g_xmax, xmax), max(g_ymax, ymax), max(g_zmax, zmax)

        diag = math.sqrt((xmax - xmin) ** 2 + (ymax - ymin) ** 2 + (zmax - zmin) ** 2)
        defl = max(0.03, min(linear_deflection, diag / 280.0)) if diag > 0 else linear_deflection

        BRepMesh_IncrementalMesh(shape, defl, False, angular_deflection, True)

        positions: List[float] = []
        normals: List[float] = []
        indices: List[int] = []
        face_meta: List[Dict[str, Any]] = []
        vert_offset = 0

        fexp = TopExp_Explorer(shape, TopAbs_FACE)
        face_id = 0
        while fexp.More():
            face = TopoDS.Face_s(fexp.Current())
            loc = TopLoc_Location()
            tri = BRep_Tool.Triangulation_s(face, loc)
            if tri is not None and tri.NbNodes() >= 3 and tri.NbTriangles() >= 1:
                trsf = loc.Transformation()
                has_trsf = not loc.IsIdentity()
                is_rev = face.Orientation() == TopAbs_REVERSED
                has_uv = tri.HasUVNodes()
                bf = BRepGProp_Face(face) if has_uv else None
                nb_nodes = tri.NbNodes()

                start_tri_idx = len(indices) // 3
                face_pts: List[Tuple[float, float, float]] = []
                for k in range(1, nb_nodes + 1):
                    p = tri.Node(k)
                    if has_trsf:
                        p = p.Transformed(trsf)
                    positions.extend([round(p.X(), 5), round(p.Y(), 5), round(p.Z(), 5)])
                    face_pts.append((p.X(), p.Y(), p.Z()))

                    nx, ny, nz = 0.0, 0.0, 1.0
                    if bf is not None:
                        uv = tri.UVNode(k)
                        gp_p, gp_n = gp_Pnt(), gp_Vec()
                        bf.Normal(uv.X(), uv.Y(), gp_p, gp_n)
                        if has_trsf:
                            gp_n.Transform(trsf)
                        mag = gp_n.Magnitude()
                        if mag > 1e-9:
                            nx, ny, nz = gp_n.X() / mag, gp_n.Y() / mag, gp_n.Z() / mag
                    normals.extend([round(nx, 5), round(ny, 5), round(nz, 5)])

                for t_idx in range(1, tri.NbTriangles() + 1):
                    n1, n2, n3 = tri.Triangle(t_idx).Get()
                    if is_rev:
                        n2, n3 = n3, n2
                    i1 = vert_offset + n1 - 1
                    i2 = vert_offset + n2 - 1
                    i3 = vert_offset + n3 - 1
                    indices.extend([i1, i2, i3])
                    # Fallback flat normal if UV normal degenerated
                    if bf is None:
                        p1, p2, p3 = face_pts[n1 - 1], face_pts[n2 - 1], face_pts[n3 - 1]
                        ux, uy, uz = p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]
                        vx, vy, vz = p3[0] - p1[0], p3[1] - p1[1], p3[2] - p1[2]
                        cx, cy, cz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                        cm = math.sqrt(cx * cx + cy * cy + cz * cz)
                        if cm > 1e-9:
                            cx, cy, cz = cx / cm, cy / cm, cz / cm
                            for ii in (i1, i2, i3):
                                normals[ii * 3] = round(cx, 5)
                                normals[ii * 3 + 1] = round(cy, 5)
                                normals[ii * 3 + 2] = round(cz, 5)

                end_tri_idx = len(indices) // 3
                face_meta.append({
                    "id": face_id,
                    "triStart": start_tri_idx,
                    "triEnd": end_tri_idx,
                })
                vert_offset += nb_nodes
                face_id += 1
            fexp.Next()

        # Extract true B-Rep topology edges (lines, circular arcs, B-spline edges)
        edge_segments: List[float] = []
        edge_info: List[Dict[str, Any]] = []
        seen_edges = set()
        eexp = TopExp_Explorer(shape, TopAbs_EDGE)
        while eexp.More():
            ed = TopoDS.Edge_s(eexp.Current())
            if BRep_Tool.Degenerated_s(ed):
                eexp.Next()
                continue
            ehash = ed.HashCode(2147483647) if hasattr(ed, "HashCode") else id(ed)
            if ehash in seen_edges:
                eexp.Next()
                continue
            seen_edges.add(ehash)

            try:
                ac = BRepAdaptor_Curve(ed)
                ctype = ac.GetType()
                td = GCPnts_TangentialDeflection(ac, max(0.03, defl * 0.7), 0.12)
                npts = td.NbPoints()
                if npts >= 2:
                    pts_edge: List[List[float]] = []
                    for pi in range(1, npts + 1):
                        gp_p = td.Value(pi)
                        pts_edge.append([round(gp_p.X(), 4), round(gp_p.Y(), 4), round(gp_p.Z(), 4)])
                    for pi in range(len(pts_edge) - 1):
                        edge_segments.extend(pts_edge[pi])
                        edge_segments.extend(pts_edge[pi + 1])

                    meta: Dict[str, Any] = {"kind": "curve"}
                    if ctype == GeomAbs_Circle:
                        circ = ac.Circle()
                        c_loc = circ.Location()
                        meta = {
                            "kind": "circle",
                            "diameter": round(circ.Radius() * 2.0, 4),
                            "radius": round(circ.Radius(), 4),
                            "center": [round(c_loc.X(), 3), round(c_loc.Y(), 3), round(c_loc.Z(), 3)],
                        }
                    elif ctype == GeomAbs_Line:
                        p_a, p_b = td.Value(1), td.Value(npts)
                        meta = {
                            "kind": "line",
                            "length": round(p_a.Distance(p_b), 4),
                        }
                    meta["pts"] = pts_edge
                    edge_info.append(meta)
            except Exception:
                pass
            eexp.Next()

        render_parts.append({
            "index": part_idx,
            "color": part.color,
            "isShell": not is_solid,
            "positions": positions,
            "normals": normals,
            "indices": indices,
            "edgeSegments": edge_segments,
            "edgeInfo": edge_info,
            "faces": face_meta,
            "triCount": len(indices) // 3,
        })

    if not has_geom:
        bbox_dict = {"min": [0, 0, 0], "max": [0, 0, 0], "size": [0, 0, 0], "center": [0, 0, 0]}
    else:
        sx, sy, sz = g_xmax - g_xmin, g_ymax - g_ymin, g_zmax - g_zmin
        bbox_dict = {
            "min": [round(g_xmin, 3), round(g_ymin, 3), round(g_zmin, 3)],
            "max": [round(g_xmax, 3), round(g_ymax, 3), round(g_zmax, 3)],
            "size": [round(sx, 3), round(sy, 3), round(sz, 3)],
            "center": [round((g_xmin + g_xmax) / 2, 3), round((g_ymin + g_ymax) / 2, 3), round((g_zmin + g_zmax) / 2, 3)],
        }

    return {
        "parts": render_parts,
        "bbox": bbox_dict,
        "solid_count": solid_count,
        "shell_count": shell_count,
        "volume_mm3": round(total_volume, 3),
        "volume_cm3": round(total_volume / 1000.0, 4),
        "area_mm2": round(total_area, 3),
        "mass_alu_g": round((total_volume / 1000.0) * 2.70, 2),
    }


# ---------------- Interpreter / Runtime ----------------

@dataclass
class PartItem:
    shape: TopoDS_Shape
    color: str


class LogoCADRuntime:
    def __init__(self, max_ops: int = 25000):
        self.cursor = CursorPose()
        self.sketch = SketchState()
        self.parts: List[PartItem] = []
        self.current_color: str = "#CFC6B4"

        self.default_anchor: CursorPose = self.cursor.clone()
        self.named_anchors: Dict[str, CursorPose] = {}
        self.pose_stack: List[CursorPose] = []

        self.functions: Dict[str, FuncDefStmt] = {}
        self.env_stack: List[Dict[str, Any]] = [{}]

        self.line_snapshots: Dict[int, Dict[str, Any]] = {}
        self.op_count = 0
        self.max_ops = max_ops

        # Active mode contexts
        self.in_body = False
        self.body_ruled = False
        self.body_segments: List[List[LoftStation]] = []
        self.body_current_seg: List[LoftStation] = []
        self.body_moved = False

        self.in_draw = False
        self.draw_builder: Optional[DrawPathBuilder] = None

        self.cut_collect_stack: List[List[TopoDS_Shape]] = []

    def _tick(self, line: int) -> None:
        self.op_count += 1
        if self.op_count > self.max_ops:
            raise ExecutionError(f"指令执行次数超过上限 ({self.max_ops})，请检查是否存在死循环", line)

    def _get_var(self, name: str, line: int) -> Any:
        key = name
        key_lower = name.lower()
        for scope in reversed(self.env_stack):
            if key in scope:
                return scope[key]
            for sk, sv in scope.items():
                if sk.lower() == key_lower:
                    return sv
        # Built-in math constants
        builtins = {"pi": math.pi, "tau": math.tau, "e": math.e}
        if key_lower in builtins:
            return builtins[key_lower]
        raise ExecutionError(f"未定义的变量 '{name}'", line)

    def _set_var(self, name: str, value: Any, declare: bool = False) -> None:
        if declare:
            self.env_stack[-1][name] = value
            return
        key_lower = name.lower()
        for scope in reversed(self.env_stack):
            for sk in list(scope.keys()):
                if sk.lower() == key_lower:
                    scope[sk] = value
                    return
        self.env_stack[-1][name] = value

    def _eval_expr(self, expr: Expr) -> Any:
        if isinstance(expr, LiteralExpr):
            return expr.value
        if isinstance(expr, VarExpr):
            return self._get_var(expr.name, expr.line)
        if isinstance(expr, ListExpr):
            return [self._eval_expr(item) for item in expr.items]
        if isinstance(expr, UnaryExpr):
            v = self._eval_expr(expr.operand)
            if expr.op == "-":
                return -v
            if expr.op == "+":
                return +v
            if expr.op == "NOT":
                return 0 if v else 1
        if isinstance(expr, BinaryExpr):
            l = self._eval_expr(expr.left)
            if expr.op == "AND":
                return 1 if (l and self._eval_expr(expr.right)) else 0
            if expr.op == "OR":
                return 1 if (l or self._eval_expr(expr.right)) else 0
            r = self._eval_expr(expr.right)
            if expr.op == "+":
                return l + r
            if expr.op == "-":
                return l - r
            if expr.op == "*":
                return l * r
            if expr.op == "/":
                if r == 0:
                    raise ExecutionError("除数不能为零", expr.line)
                return l / r
            if expr.op == "%":
                return l % r
            if expr.op == "**":
                return l ** r
            if expr.op == "==":
                return 1 if l == r else 0
            if expr.op == "!=":
                return 1 if l != r else 0
            if expr.op == "<":
                return 1 if l < r else 0
            if expr.op == ">":
                return 1 if l > r else 0
            if expr.op == "<=":
                return 1 if l <= r else 0
            if expr.op == ">=":
                return 1 if l >= r else 0
        if isinstance(expr, CallExpr):
            return self._eval_call(expr)
        raise ExecutionError("未知表达式节点", getattr(expr, "line", 1))

    def _eval_call(self, call: CallExpr) -> Any:
        uname = call.name.upper()
        args = [self._eval_expr(a) for a in call.args]
        # Built-in math & color & coordinate constructors
        math_funcs = {
            "SIN": lambda x: math.sin(math.radians(x)),
            "COS": lambda x: math.cos(math.radians(x)),
            "TAN": lambda x: math.tan(math.radians(x)),
            "SIN_RAD": math.sin,
            "COS_RAD": math.cos,
            "ASIN": lambda x: math.degrees(math.asin(max(-1.0, min(1.0, x)))),
            "ACOS": lambda x: math.degrees(math.acos(max(-1.0, min(1.0, x)))),
            "ATAN": lambda x: math.degrees(math.atan(x)),
            "ATAN2": lambda y, x: math.degrees(math.atan2(y, x)),
            "SQRT": lambda x: math.sqrt(max(0.0, x)),
            "ABS": abs,
            "MIN": min,
            "MAX": max,
            "FLOOR": math.floor,
            "CEIL": math.ceil,
            "ROUND": round,
            "POW": pow,
            "LOG": math.log,
            "EXP": math.exp,
            "RAD": math.radians,
            "DEG": math.degrees,
            "CLAMP": lambda v, lo, hi: max(lo, min(hi, v)),
            "LERP": lambda a, b, t: a + (b - a) * t,
        }
        if uname in math_funcs:
            try:
                return math_funcs[uname](*args)
            except Exception as ex:
                raise ExecutionError(f"数学函数 {uname} 参数错误: {ex}", call.line)

        if uname == "RGB":
            r = int(max(0, min(255, args[0])))
            g = int(max(0, min(255, args[1])))
            b = int(max(0, min(255, args[2])))
            return f"#{r:02X}{g:02X}{b:02X}"

        if uname == "HSV":
            h = (float(args[0]) % 360.0) / 360.0
            s = max(0.0, min(1.0, float(args[1]) / 100.0 if float(args[1]) > 1.0 else float(args[1])))
            v = max(0.0, min(1.0, float(args[2]) / 100.0 if float(args[2]) > 1.0 else float(args[2])))
            rr, gg, bb = colorsys.hsv_to_rgb(h, s, v)
            return f"#{int(rr*255):02X}{int(gg*255):02X}{int(bb*255):02X}"

        if uname == "AT":
            return {"__type__": "AT", "coords": [float(v) for v in args]}

        # User-defined function call returning value
        return self._call_user_func(call.name, args, call.kwargs, call.line)

    def _call_user_func(self, name: str, pos_args: List[Any], raw_kwargs: List[Tuple[str, Any]], line: int) -> Any:
        fn = None
        for k, v in self.functions.items():
            if k.lower() == name.lower():
                fn = v
                break
        if fn is None:
            raise ExecutionError(f"未知指令或未定义函数 '{name}'", line)
        if len(self.env_stack) > 48:
            raise ExecutionError("函数递归调用深度超过限制 (48)", line)

        local_scope: Dict[str, Any] = {}
        for idx, pname in enumerate(fn.params):
            if idx < len(pos_args):
                local_scope[pname] = pos_args[idx]
        for k, v_node in raw_kwargs:
            val = self._eval_expr(v_node) if isinstance(v_node, Expr) else v_node
            local_scope[k] = val

        self.env_stack.append(local_scope)
        ret_val = None
        try:
            for st in fn.body:
                self.exec_stmt(st)
        except _ReturnSignal as sig:
            ret_val = sig.value
        finally:
            self.env_stack.pop()
        return ret_val

    def _eval_arg(self, item: Any) -> Any:
        if isinstance(item, SymbolicArg):
            return item
        if isinstance(item, Expr):
            return self._eval_expr(item)
        return item

    def _parse_args_and_kwargs(self, stmt_args: List[Any], stmt_kwargs: List[Tuple[str, Any]]) -> Tuple[List[Any], Dict[str, Any]]:
        args = [self._eval_arg(a) for a in stmt_args]
        kw: Dict[str, Any] = {}
        for k, v in stmt_kwargs:
            kw[k.lower()] = self._eval_arg(v)
        return args, kw

    def _record_snapshot(self, line: int) -> None:
        if line <= 0:
            return
        self.line_snapshots[line] = {
            "cursor": self.cursor.to_dict(),
            "sketch": self.sketch.to_preview_dict(),
        }

    def _add_solid(self, solid: Optional[TopoDS_Shape], line: int) -> None:
        if solid is None or solid.IsNull():
            return
        if self.cut_collect_stack:
            self.cut_collect_stack[-1].append(solid)
            return
        is_solid = _shape_has_solid(solid)
        if not self.parts:
            self.parts.append(PartItem(solid, self.current_color))
        elif self.parts[-1].shape.IsNull():
            self.parts[-1] = PartItem(solid, self.current_color)
        elif self.parts[-1].color == self.current_color and is_solid and _shape_has_solid(self.parts[-1].shape):
            self.parts[-1].shape = _safe_fuse(self.parts[-1].shape, solid)
        else:
            self.parts.append(PartItem(solid, self.current_color))

    def _subtract_from_all(self, tool_shape: TopoDS_Shape, line: int) -> None:
        if not self.parts:
            return
        new_parts: List[PartItem] = []
        for p in self.parts:
            if p.shape is None or p.shape.IsNull():
                continue
            if not _shape_has_solid(p.shape):
                new_parts.append(p)
                continue
            cut_res = _safe_cut(p.shape, tool_shape)
            # Only keep if still has positive volume
            props = GProp_GProps()
            BRepGProp.VolumeProperties_s(cut_res, props)
            if props.Mass() > 1e-6:
                new_parts.append(PartItem(cut_res, p.color))
        self.parts = new_parts

    def _commit_body_station(self, sharp: bool = False, force_zero_scale_point: bool = False) -> None:
        is_pt = force_zero_scale_point or (self.sketch.scale_x < 1e-4 and self.sketch.scale_y < 1e-4)
        self.body_current_seg.append(
            LoftStation(self.cursor.clone(), self.sketch.clone(), sharp=sharp, is_point=is_pt)
        )
        self.body_moved = False

    def _before_motion_in_body(self) -> None:
        if self.in_body and self.body_moved:
            self._commit_body_station(sharp=False)

    def _after_motion_in_body(self) -> None:
        if self.in_body:
            self.body_moved = True

    def execute_program(self, stmts: List[Stmt]) -> None:
        for st in stmts:
            self.exec_stmt(st)

    def exec_stmt(self, stmt: Stmt) -> None:
        self._tick(stmt.line)

        if isinstance(stmt, VarDeclStmt):
            val = self._eval_expr(stmt.expr)
            self._set_var(stmt.name, val, declare=stmt.is_declaration)
            self._record_snapshot(stmt.line)
            return

        if isinstance(stmt, FuncDefStmt):
            self.functions[stmt.name] = stmt
            self._record_snapshot(stmt.line)
            return

        if isinstance(stmt, ReturnStmt):
            val = self._eval_expr(stmt.expr) if stmt.expr is not None else None
            raise _ReturnSignal(val)

        if isinstance(stmt, RepeatStmt):
            count = int(round(float(self._eval_expr(stmt.count))))
            if count < 0 or count > 2000:
                raise ExecutionError(f"REPEAT 次数必须在 0 ~ 2000 之间（当前 {count}）", stmt.line)
            for idx in range(count):
                if stmt.index_var:
                    self._set_var(stmt.index_var, idx, declare=False)
                for inner in stmt.body:
                    self.exec_stmt(inner)
            self._record_snapshot(stmt.end_line or stmt.line)
            return

        if isinstance(stmt, IfStmt):
            for cond_expr, branch_body in stmt.branches:
                take = True if cond_expr is None else bool(self._eval_expr(cond_expr))
                if take:
                    for inner in branch_body:
                        self.exec_stmt(inner)
                    break
            self._record_snapshot(stmt.end_line or stmt.line)
            return

        if isinstance(stmt, BlockCmdStmt):
            self._exec_block_cmd(stmt)
            return

        if isinstance(stmt, CmdStmt):
            self._exec_cmd(stmt)
            self._record_snapshot(stmt.line)
            return

    def _exec_block_cmd(self, stmt: BlockCmdStmt) -> None:
        name = stmt.name.upper()
        args, kw = self._parse_args_and_kwargs(stmt.args, stmt.kwargs)

        if name == "SAVE":
            saved = self.cursor.clone()
            for inner in stmt.body:
                self.exec_stmt(inner)
            self.cursor = saved
            self._record_snapshot(stmt.end_line or stmt.line)
            return

        if name == "AT2D":
            ox = float(args[0]) if len(args) >= 1 else float(kw.get("x", 0.0))
            oy = float(args[1]) if len(args) >= 2 else float(kw.get("y", 0.0))
            prev_ox, prev_oy = self.sketch.offset_x, self.sketch.offset_y
            self.sketch.offset_x += ox
            self.sketch.offset_y += oy
            try:
                for inner in stmt.body:
                    self.exec_stmt(inner)
            finally:
                self.sketch.offset_x, self.sketch.offset_y = prev_ox, prev_oy
            self._record_snapshot(stmt.end_line or stmt.line)
            return

        if name == "DRAW":
            if self.in_draw:
                raise ExecutionError("DRAW 块不能嵌套", stmt.line)
            self.in_draw = True
            self.draw_builder = DrawPathBuilder(self.sketch.offset_x, self.sketch.offset_y, self.sketch.pen_width)
            try:
                for inner in stmt.body:
                    self.exec_stmt(inner)
                geom, exact, open_segs, open_pts = self.draw_builder.finish()
                if geom is not None:
                    self.sketch.set_pending(geom, exact)
                elif open_pts is not None:
                    self.sketch.set_pending_open(open_segs or [], open_pts)
            finally:
                self.in_draw = False
                self.draw_builder = None
            self._record_snapshot(stmt.end_line or stmt.line)
            return

        if name == "BODY":
            if self.in_body:
                raise ExecutionError("BODY 块不能嵌套", stmt.line)
            if not self.sketch.has_face() and not self.sketch.has_wire():
                raise ExecutionError("进入 BODY 前请先绘制 2D 轮廓线或 FILL 填充成面", stmt.line)
            ruled = any(isinstance(a, SymbolicArg) and a.symbol == "RULED" for a in args)
            self.in_body = True
            self.body_ruled = ruled
            self.body_segments = []
            self.body_current_seg = [LoftStation(self.cursor.clone(), self.sketch.clone(), sharp=True)]
            self.body_moved = False
            self._record_snapshot(stmt.line)
            try:
                for inner in stmt.body:
                    self.exec_stmt(inner)
                if self.body_moved:
                    self._commit_body_station(sharp=False)
                if len(self.body_current_seg) >= 2:
                    self.body_segments.append(self.body_current_seg)

                built_pieces: List[TopoDS_Shape] = []
                for seg in self.body_segments:
                    piece = _build_loft_segment(seg, ruled=self.body_ruled)
                    if piece is not None:
                        built_pieces.append(piece)
                if built_pieces:
                    if all(_shape_has_solid(pc) for pc in built_pieces):
                        out_shape = built_pieces[0]
                        for extra in built_pieces[1:]:
                            out_shape = _safe_fuse(out_shape, extra)
                    else:
                        out_shape = _compound_of(built_pieces)
                    self._add_solid(out_shape, stmt.end_line or stmt.line)
            finally:
                self.in_body = False
                self.body_segments = []
                self.body_current_seg = []
                self.body_moved = False
            self._record_snapshot(stmt.end_line or stmt.line)
            return

        if name in ("CUT", "DIFFERENCE"):
            self.cut_collect_stack.append([])
            try:
                for inner in stmt.body:
                    self.exec_stmt(inner)
                tools = self.cut_collect_stack.pop()
            except Exception:
                self.cut_collect_stack.pop()
                raise
            if tools:
                self._subtract_from_all(_compound_of(tools), stmt.end_line or stmt.line)
            self._record_snapshot(stmt.end_line or stmt.line)
            return

        if name == "INTERSECT":
            self.cut_collect_stack.append([])
            try:
                for inner in stmt.body:
                    self.exec_stmt(inner)
                tools = self.cut_collect_stack.pop()
            except Exception:
                self.cut_collect_stack.pop()
                raise
            if tools and self.parts:
                mask = _compound_of(tools)
                new_parts = []
                for p in self.parts:
                    res = _safe_common(p.shape, mask)
                    props = GProp_GProps()
                    BRepGProp.VolumeProperties_s(res, props)
                    if props.Mass() > 1e-6:
                        new_parts.append(PartItem(res, p.color))
                self.parts = new_parts
            self._record_snapshot(stmt.end_line or stmt.line)
            return

    def _resolve_2d_center(self, kw: Dict[str, Any]) -> Tuple[float, float]:
        cx, cy = self.sketch.offset_x, self.sketch.offset_y
        if "at" in kw and isinstance(kw["at"], dict) and kw["at"].get("__type__") == "AT":
            coords = kw["at"]["coords"]
            if len(coords) >= 2:
                cx += float(coords[0])
                cy += float(coords[1])
        if "x" in kw:
            cx += float(kw["x"])
        if "y" in kw:
            cy += float(kw["y"])
        return cx, cy

    def _exec_cmd(self, stmt: CmdStmt) -> None:
        name = stmt.name.upper()
        args, kw = self._parse_args_and_kwargs(stmt.args, stmt.kwargs)

        # -------- Inside DRAW 2D turtle block --------
        if self.in_draw and self.draw_builder is not None:
            db = self.draw_builder
            if name in ("GO", "FD", "FORWARD"):
                db.go(float(args[0]))
                return
            if name in ("BACK", "BK"):
                db.back(float(args[0]))
                return
            if name in ("TURN", "RIGHT_TURN", "RT"):
                db.turn_cw(float(args[0]))
                return
            if name in ("LEFT_TURN", "LT"):
                db.turn_ccw(float(args[0]))
                return
            if name == "ARC":
                r = float(kw.get("r", args[0]))
                ang = float(kw.get("angle", kw.get("deg", args[1] if len(args) > 1 else 90.0)))
                db.arc(r, ang)
                return
            if name == "MOVE":
                db.move_to(float(args[0]), float(args[1]))
                return
            if name == "CLOSE":
                db.close()
                return
            if name == "WIDTH":
                db.pen_width = float(args[0])
                self.sketch.pen_width = db.pen_width
                return

        # -------- 3D Cursor & Sketch Commands --------
        if name == "HOME":
            self._before_motion_in_body()
            self.cursor = CursorPose()
            self._after_motion_in_body()
            return

        if name == "SET":
            if args and isinstance(args[0], str):
                self.named_anchors[args[0]] = self.cursor.clone()
            else:
                self.default_anchor = self.cursor.clone()
            return

        if name == "RESET":
            self._before_motion_in_body()
            if args and isinstance(args[0], str):
                key = args[0]
                if key not in self.named_anchors:
                    raise ExecutionError(f"未找到游标存档点 '{key}'", stmt.line)
                self.cursor = self.named_anchors[key].clone()
            else:
                self.cursor = self.default_anchor.clone()
            self._after_motion_in_body()
            return

        if name == "PUSH":
            self.pose_stack.append(self.cursor.clone())
            return

        if name == "POP":
            if not self.pose_stack:
                raise ExecutionError("游标栈为空，无法 POP", stmt.line)
            self._before_motion_in_body()
            self.cursor = self.pose_stack.pop()
            self._after_motion_in_body()
            return

        if name == "UP":
            self._before_motion_in_body()
            self.cursor.pos += self.cursor.rot[:, 2] * float(args[0])
            self._after_motion_in_body()
            return

        if name == "DOWN":
            self._before_motion_in_body()
            self.cursor.pos -= self.cursor.rot[:, 2] * float(args[0])
            self._after_motion_in_body()
            return

        if name in ("GO", "FD", "FORWARD"):
            self._before_motion_in_body()
            self.cursor.pos += self.cursor.rot[:, 1] * float(args[0])
            self._after_motion_in_body()
            return

        if name in ("BACK", "BK"):
            self._before_motion_in_body()
            self.cursor.pos -= self.cursor.rot[:, 1] * float(args[0])
            self._after_motion_in_body()
            return

        if name in ("RIGHT", "RT"):
            self._before_motion_in_body()
            self.cursor.pos += self.cursor.rot[:, 0] * float(args[0])
            self._after_motion_in_body()
            return

        if name in ("LEFT", "LT"):
            self._before_motion_in_body()
            self.cursor.pos -= self.cursor.rot[:, 0] * float(args[0])
            self._after_motion_in_body()
            return

        if name == "JUMP":
            self._before_motion_in_body()
            if len(args) == 1:
                self.cursor.pos += self.cursor.rot[:, 1] * float(args[0])
            elif len(args) >= 3:
                delta = self.cursor.rot @ np.array([float(args[0]), float(args[1]), float(args[2])], dtype=float)
                self.cursor.pos += delta
            self._after_motion_in_body()
            return

        if name == "MOVE":
            self._before_motion_in_body()
            x = float(kw.get("x", args[0] if len(args) > 0 else self.cursor.pos[0]))
            y = float(kw.get("y", args[1] if len(args) > 1 else self.cursor.pos[1]))
            z = float(kw.get("z", args[2] if len(args) > 2 else self.cursor.pos[2]))
            self.cursor.pos = np.array([x, y, z], dtype=float)
            self._after_motion_in_body()
            return

        if name in ("ROTATE", "ROT"):
            # Supports: ROTATE deg | ROTATE X 90 | ROTATE rx ry rz | ROTATE x=90 y=0 z=45
            if kw:
                if "x" in kw:
                    self.cursor.rot = self.cursor.rot @ _rot_x(float(kw["x"]))
                if "y" in kw:
                    self.cursor.rot = self.cursor.rot @ _rot_y(float(kw["y"]))
                if "z" in kw:
                    self.cursor.rot = self.cursor.rot @ _rot_z(float(kw["z"]))
            elif len(args) == 2 and (isinstance(args[0], SymbolicArg) or isinstance(args[0], str)):
                axis = args[0].symbol if isinstance(args[0], SymbolicArg) else args[0].upper()
                ang = float(args[1])
                if axis == "X":
                    self.cursor.rot = self.cursor.rot @ _rot_x(ang)
                elif axis == "Y":
                    self.cursor.rot = self.cursor.rot @ _rot_y(ang)
                elif axis == "Z":
                    self.cursor.rot = self.cursor.rot @ _rot_z(ang)
                else:
                    raise ExecutionError(f"未知旋转轴 '{axis}'", stmt.line)
            elif len(args) == 3:
                # If user passed variables named x, y, z, resolve SymbolicArgs back to variable lookup
                vals = []
                for a in args:
                    if isinstance(a, SymbolicArg):
                        vals.append(float(self._get_var(a.symbol, stmt.line)))
                    else:
                        vals.append(float(a))
                self.cursor.rot = self.cursor.rot @ _rot_x(vals[0]) @ _rot_y(vals[1]) @ _rot_z(vals[2])
            elif len(args) == 1:
                self.cursor.rot = self.cursor.rot @ _rot_z(float(args[0]))
            return

        if name == "PITCH":
            self.cursor.rot = self.cursor.rot @ _rot_x(float(args[0]))
            return
        if name == "ROLL":
            self.cursor.rot = self.cursor.rot @ _rot_y(float(args[0]))
            return
        if name in ("YAW", "TWIST"):
            self.cursor.rot = self.cursor.rot @ _rot_z(float(args[0]))
            return

        # -------- BODY explicit station markers --------
        if name == "LINK":
            if not self.in_body:
                raise ExecutionError("LINK 必须在 BODY ... DONE 内部使用", stmt.line)
            self._commit_body_station(sharp=False)
            return

        if name in ("STEP", "SHARP"):
            if not self.in_body:
                raise ExecutionError("STEP 必须在 BODY ... DONE 内部使用", stmt.line)
            self._commit_body_station(sharp=True)
            if len(self.body_current_seg) >= 2:
                self.body_segments.append(self.body_current_seg)
            # Start new hard-step segment from current cursor/sketch
            self.body_current_seg = [LoftStation(self.cursor.clone(), self.sketch.clone(), sharp=True)]
            self.body_moved = False
            return

        # -------- 2D Sketch State & Booleans --------
        if name == "WIDTH":
            self.sketch.pen_width = float(args[0])
            return
        if name == "SHIFT2D":
            self.sketch.offset_x += float(args[0])
            self.sketch.offset_y += float(args[1] if len(args) > 1 else 0.0)
            return
        if name == "CLEAR":
            self.sketch.clear()
            self.sketch.offset_x = 0.0
            self.sketch.offset_y = 0.0
            return
        if name == "FILL":
            self.sketch.fill()
            return
        if name == "ERASE":
            self.sketch.erase()
            return
        if name == "CLIP":
            self.sketch.clip()
            return
        if name == "SCALE":
            sx = float(args[0])
            sy = float(args[1]) if len(args) > 1 else None
            self.sketch.apply_scale(sx, sy, absolute=False)
            # If right after STEP before moving in BODY, update segment start station
            if self.in_body and not self.body_moved and len(self.body_current_seg) == 1:
                self.body_current_seg[0] = LoftStation(self.cursor.clone(), self.sketch.clone(), sharp=True)
            return
        if name == "SCALE_TO":
            sx = float(args[0])
            sy = float(args[1]) if len(args) > 1 else None
            if sx <= 1e-4 and (sy is None or sy <= 1e-4) and self.in_body:
                self._commit_body_station(sharp=False, force_zero_scale_point=True)
                return
            self.sketch.apply_scale(sx, sy, absolute=True)
            if self.in_body and not self.body_moved and len(self.body_current_seg) == 1:
                self.body_current_seg[0] = LoftStation(self.cursor.clone(), self.sketch.clone(), sharp=True)
            return
        if name == "OFFSET":
            self.sketch.offset(float(args[0]))
            return
        if name == "SHELL2D":
            self.sketch.shell2d(float(args[0]))
            return
        if name == "FILLET2D":
            self.sketch.fillet2d(float(args[0]))
            return
        if name == "CHAMFER2D":
            self.sketch.chamfer2d(float(args[0]))
            return
        if name == "HULL2D":
            self.sketch.hull2d()
            return

        # -------- 2D Industrial Primitives --------
        cx, cy = self._resolve_2d_center(kw)
        if name == "CIRCLE":
            d = float(kw.get("d", args[0]))
            self.sketch.set_pending(*make_circle(d, cx, cy))
            return
        if name == "RING":
            od = float(kw.get("od", args[0]))
            id_ = float(kw.get("id", args[1]))
            self.sketch.set_pending(*make_ring(od, id_, cx, cy))
            return
        if name == "ELLIPSE":
            dx = float(kw.get("dx", args[0]))
            dy = float(kw.get("dy", args[1]))
            self.sketch.set_pending(*make_ellipse(dx, dy, cx, cy))
            return
        if name == "RECT":
            w = float(kw.get("w", args[0]))
            h = float(kw.get("h", args[1] if len(args) > 1 else args[0]))
            r = float(kw.get("r", args[2] if len(args) > 2 else 0.0))
            self.sketch.set_pending(*make_rect(w, h, r, cx, cy))
            return
        if name == "POLY":
            n = int(kw.get("n", args[0]))
            d = float(kw.get("d", args[1]))
            self.sketch.set_pending(*make_poly(n, d, cx, cy))
            return
        if name == "HEX":
            s = float(kw.get("s", args[0]))
            self.sketch.set_pending(*make_hex(s, cx, cy))
            return
        if name == "TRAPEZOID":
            wb = float(args[0])
            wt = float(args[1])
            h = float(args[2])
            self.sketch.set_pending(*make_trapezoid(wb, wt, h, cx, cy))
            return
        if name == "SLOT":
            length = float(kw.get("l", kw.get("len", args[0])))
            width = float(kw.get("w", args[1]))
            self.sketch.set_pending(*make_slot(length, width, cx, cy))
            return
        if name == "ARC_SLOT":
            rad = float(kw.get("r", args[0]))
            ang = float(kw.get("angle", args[1]))
            width = float(kw.get("w", args[2]))
            self.sketch.set_pending(*make_arc_slot(rad, ang, width, cx, cy))
            return
        if name == "D_SHAFT":
            d = float(kw.get("d", args[0]))
            flat = float(kw.get("flat", args[1]))
            self.sketch.set_pending(*make_d_shaft(d, flat, cx, cy))
            return
        if name == "KEY_HOLE":
            d = float(kw.get("d", args[0]))
            kw_w = float(kw.get("w", args[1]))
            kd = float(kw.get("depth", args[2]))
            self.sketch.set_pending(*make_key_hole(d, kw_w, kd, cx, cy))
            return
        if name == "L_SECT":
            self.sketch.set_pending(*make_l_sect(float(args[0]), float(args[1]), float(args[2]), cx, cy))
            return
        if name == "U_SECT":
            self.sketch.set_pending(*make_u_sect(float(args[0]), float(args[1]), float(args[2]), cx, cy))
            return
        if name == "T_SECT":
            self.sketch.set_pending(*make_t_sect(float(args[0]), float(args[1]), float(args[2]), cx, cy))
            return
        if name == "I_SECT":
            self.sketch.set_pending(*make_i_sect(float(args[0]), float(args[1]), float(args[2]), float(args[3]), cx, cy))
            return
        if name == "CROSS":
            self.sketch.set_pending(*make_cross(float(args[0]), float(args[1]), float(args[2]), cx, cy))
            return
        if name == "GEAR2D":
            m = float(kw.get("m", args[0]))
            z = int(kw.get("z", args[1]))
            pa = float(kw.get("angle", args[2] if len(args) > 2 else 20.0))
            self.sketch.set_pending(*make_gear2d(m, z, pa, cx, cy))
            return

        # -------- 3D Direct Extrude & Revolve --------
        if name == "EXTRUDE":
            h = float(args[0])
            if not self.sketch.has_face() and not self.sketch.has_wire():
                raise ExecutionError("EXTRUDE 前请先绘制 2D 线框或 FILL 填充成面", stmt.line)
            s0 = LoftStation(self.cursor.clone(), self.sketch.clone(), sharp=True)
            self.cursor.pos += self.cursor.rot[:, 2] * h
            s1 = LoftStation(self.cursor.clone(), self.sketch.clone(), sharp=True)
            piece = _build_loft_segment([s0, s1], ruled=True)
            self._add_solid(piece, stmt.line)
            return

        if name == "REVOLVE":
            deg = float(kw.get("angle", args[0] if args else 360.0))
            offset_x = float(kw.get("offset", args[1] if len(args) > 1 else 0.0))
            if not self.sketch.has_face() and not self.sketch.has_wire():
                raise ExecutionError("REVOLVE 前请先绘制 2D 线框或 FILL 填充成面", stmt.line)
            rev_pose = self.cursor.clone()
            rev_pose.pos = rev_pose.pos + rev_pose.rot[:, 0] * offset_x
            axis_origin = gp_Pnt(float(self.cursor.pos[0]), float(self.cursor.pos[1]), float(self.cursor.pos[2]))
            axis_dir = gp_Dir(float(self.cursor.rot[0, 1]), float(self.cursor.rot[1, 1]), float(self.cursor.rot[2, 1]))
            ax1 = gp_Ax1(axis_origin, axis_dir)
            if self.sketch.has_face():
                w_groups = _sketch_to_wires(self.sketch, rev_pose)
                solids: List[TopoDS_Shape] = []
                for ow, hws in w_groups:
                    face = _wire_to_face(ow, hws, rev_pose)
                    rev = BRepPrimAPI_MakeRevol(face, ax1, math.radians(deg))
                    rev.Build()
                    if rev.IsDone():
                        solids.append(_fix_solid(rev.Shape()))
                if solids:
                    out = solids[0]
                    for ex in solids[1:]:
                        out = _safe_fuse(out, ex)
                    self._add_solid(out, stmt.line)
            else:
                wire_list = _sketch_to_pending_wires(self.sketch, rev_pose)
                shells: List[TopoDS_Shape] = []
                for w in wire_list:
                    rev = BRepPrimAPI_MakeRevol(w, ax1, math.radians(deg))
                    rev.Build()
                    if rev.IsDone():
                        shells.append(rev.Shape())
                if shells:
                    self._add_solid(_compound_of(shells), stmt.line)
            return

        # -------- 3D Industrial Voxels (positioned at cursor, extending +Z) --------
        if name == "BOX":
            lx = float(args[0])
            ly = float(args[1] if len(args) > 1 else args[0])
            lz = float(args[2] if len(args) > 2 else args[0])
            b = BRepPrimAPI_MakeBox(gp_Pnt(-lx / 2.0, -ly / 2.0, 0.0), lx, ly, lz).Shape()
            self._add_solid(_transform_shape(b, self.cursor), stmt.line)
            return

        if name == "CYLINDER":
            d = float(kw.get("d", args[0]))
            h = float(kw.get("h", args[1]))
            c = BRepPrimAPI_MakeCylinder(d / 2.0, h).Shape()
            self._add_solid(_transform_shape(c, self.cursor), stmt.line)
            return

        if name == "SPHERE":
            d = float(kw.get("d", args[0]))
            sp = BRepPrimAPI_MakeSphere(d / 2.0).Shape()
            self._add_solid(_transform_shape(sp, self.cursor), stmt.line)
            return

        if name == "CONE":
            d1 = float(args[0])
            d2 = float(args[1])
            h = float(args[2])
            co = BRepPrimAPI_MakeCone(max(0.0, d1 / 2.0), max(0.0, d2 / 2.0), h).Shape()
            self._add_solid(_transform_shape(co, self.cursor), stmt.line)
            return

        if name == "TUBE":
            od = float(args[0])
            id_ = float(args[1])
            h = float(args[2])
            outer = BRepPrimAPI_MakeCylinder(od / 2.0, h).Shape()
            if id_ > 0:
                inner = BRepPrimAPI_MakeCylinder(id_ / 2.0, h + 0.06)
                tr = gp_Trsf()
                tr.SetTranslation(gp_Vec(0, 0, -0.03))
                inner_s = BRepBuilderAPI_Transform(inner.Shape(), tr, True).Shape()
                tube = _safe_cut(outer, inner_s)
            else:
                tube = outer
            self._add_solid(_transform_shape(tube, self.cursor), stmt.line)
            return

        if name == "TORUS":
            major_d = float(args[0])
            minor_d = float(args[1])
            tor = BRepPrimAPI_MakeTorus(major_d / 2.0, minor_d / 2.0).Shape()
            self._add_solid(_transform_shape(tor, self.cursor), stmt.line)
            return

        if name == "PRISM":
            n = int(args[0])
            s = float(args[1])
            h = float(args[2])
            # s = across-flats if even n, else circumdiameter
            d = (s / math.cos(math.pi / n)) if (n % 2 == 0) else s
            poly, exact = make_poly(n, d)
            tmp_sketch = SketchState()
            tmp_sketch.set_pending(poly, exact)
            tmp_sketch.fill()
            s0 = LoftStation(self.cursor.clone(), tmp_sketch, sharp=True)
            end_pose = self.cursor.clone()
            end_pose.pos = end_pose.pos + end_pose.rot[:, 2] * h
            s1 = LoftStation(end_pose, tmp_sketch, sharp=True)
            self._add_solid(_build_loft_segment([s0, s1], ruled=True), stmt.line)
            return

        if name == "WEDGE":
            lx = float(args[0])
            ly = float(args[1])
            lz = float(args[2])
            pts = [gp_Pnt(-lx / 2.0, -ly / 2.0, 0.0), gp_Pnt(lx / 2.0, -ly / 2.0, 0.0), gp_Pnt(-lx / 2.0, -ly / 2.0, lz)]
            pb = BRepBuilderAPI_MakePolygon(pts[0], pts[1], pts[2], True)
            face = BRepBuilderAPI_MakeFace(pb.Wire()).Face()
            wedge_s = _fix_solid(BRepPrimAPI_MakePrism(face, gp_Vec(0.0, ly, 0.0)).Shape())
            self._add_solid(_transform_shape(wedge_s, self.cursor), stmt.line)
            return

        if name == "LOFT_BOX":
            w1, d1, w2, d2, h = float(args[0]), float(args[1]), float(args[2]), float(args[3]), float(args[4])
            sk0 = SketchState()
            sk0.set_pending(*make_rect(w1, d1))
            sk0.fill()
            sk1 = SketchState()
            sk1.set_pending(*make_rect(w2, d2))
            sk1.fill()
            p1 = self.cursor.clone()
            p1.pos = p1.pos + p1.rot[:, 2] * h
            piece = _build_loft_segment([LoftStation(self.cursor.clone(), sk0, True), LoftStation(p1, sk1, True)], ruled=True)
            self._add_solid(piece, stmt.line)
            return

        if name == "DOME":
            d = float(args[0])
            h = float(args[1])
            steps = 12
            loft = BRepOffsetAPI_ThruSections(True, False, 1e-6)
            for idx in range(steps):
                t = idx / float(steps)
                z = h * math.sin(t * math.pi / 2.0)
                r = (d / 2.0) * math.cos(t * math.pi / 2.0)
                c = gp_Circ(gp_Ax2(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1)), max(0.05, r))
                loft.AddWire(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(c).Edge()).Wire())
            loft.AddVertex(BRepBuilderAPI_MakeVertex(gp_Pnt(0, 0, h)).Vertex())
            loft.CheckCompatibility(False)
            loft.Build()
            if loft.IsDone():
                self._add_solid(_transform_shape(_fix_solid(loft.Shape()), self.cursor), stmt.line)
            return

        if name == "THREAD":
            d = float(args[0])
            pitch = float(args[1])
            h = float(args[2])
            internal = any(isinstance(a, SymbolicArg) and a.symbol in ("INTERNAL", "IN") for a in args[3:])
            # Construct precision metric V-profile annular thread form (fast, valid B-Rep for STEP/CNC representation)
            h_tri = 0.8660254 * pitch
            r_maj = d / 2.0
            r_min = max(0.2, r_maj - 0.6134 * pitch)
            turns = min(30, max(1, int(math.floor(h / pitch))))
            # Core cylinder + crisp thread ridges revolved
            core = BRepPrimAPI_MakeCylinder(r_min if not internal else r_maj + 0.15, h).Shape()
            ridges: List[TopoDS_Shape] = []
            for ti in range(turns):
                z0 = ti * pitch
                if z0 + pitch > h + 1e-4:
                    break
                zc = z0 + pitch * 0.5
                p_bot = gp_Pnt(r_min - 0.02, 0.0, z0 + pitch * 0.08)
                p_tip1 = gp_Pnt(r_maj, 0.0, zc - pitch * 0.06)
                p_tip2 = gp_Pnt(r_maj, 0.0, zc + pitch * 0.06)
                p_top = gp_Pnt(r_min - 0.02, 0.0, z0 + pitch * 0.92)
                pb = BRepBuilderAPI_MakePolygon()
                for pt in (p_bot, p_tip1, p_tip2, p_top):
                    pb.Add(pt)
                pb.Close()
                f = BRepBuilderAPI_MakeFace(pb.Wire()).Face()
                rev = BRepPrimAPI_MakeRevol(f, gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 2.0 * math.pi)
                rev.Build()
                if rev.IsDone():
                    ridges.append(_fix_solid(rev.Shape()))
            if ridges:
                res_thread = _safe_fuse(core, _compound_of(ridges))
            else:
                res_thread = core
            self._add_solid(_transform_shape(res_thread, self.cursor), stmt.line)
            return

        # -------- Fast Anti-Hang Hole & Cut Operations (with +0.04mm clearance pad!) --------
        if name == "PUNCH":
            self.sketch.ensure_active()
            if self.sketch.active_geom is None:
                raise ExecutionError("PUNCH 前请先绘制或 FILL 2D 草图", stmt.line)
            is_thru = any(isinstance(a, SymbolicArg) and a.symbol == "THROUGH" for a in args)
            depth = 1200.0 if is_thru else float(args[0])
            pad = 0.05
            start_pose = self.cursor.clone()
            start_pose.pos = start_pose.pos + start_pose.rot[:, 2] * (600.0 if is_thru else pad)
            end_pose = self.cursor.clone()
            end_pose.pos = end_pose.pos - end_pose.rot[:, 2] * (600.0 if is_thru else depth)
            tool = _build_loft_segment(
                [LoftStation(start_pose, self.sketch.clone(), True), LoftStation(end_pose, self.sketch.clone(), True)],
                ruled=True,
            )
            if tool is not None:
                if self.cut_collect_stack:
                    self._add_solid(tool, stmt.line)
                else:
                    self._subtract_from_all(tool, stmt.line)
            return

        if name == "DRILL":
            d = float(kw.get("d", args[0]))
            is_thru = any(isinstance(a, SymbolicArg) and a.symbol == "THROUGH" for a in args)
            depth = 1200.0 if is_thru else float(args[1] if len(args) > 1 and not isinstance(args[1], SymbolicArg) else 1200.0)
            tip_angle = float(kw.get("tip", 0.0))
            pad = 0.05
            if is_thru:
                tool = BRepPrimAPI_MakeCylinder(d / 2.0, 1200.0).Shape()
                p = self.cursor.clone()
                p.pos = p.pos - p.rot[:, 2] * 600.0
                tool = _transform_shape(tool, p)
            else:
                tool = BRepPrimAPI_MakeCylinder(d / 2.0, depth + pad).Shape()
                if tip_angle > 10.0 and tip_angle < 179.0:
                    cone_h = (d / 2.0) / math.tan(math.radians(tip_angle / 2.0))
                    tip_cone = BRepPrimAPI_MakeCone(0.0, d / 2.0, cone_h).Shape()
                    tr = gp_Trsf()
                    tr.SetTranslation(gp_Vec(0, 0, -cone_h + 0.005))
                    tip_cone = BRepBuilderAPI_Transform(tip_cone, tr, True).Shape()
                    tool = _safe_fuse(tool, tip_cone)
                p = self.cursor.clone()
                p.pos = p.pos - p.rot[:, 2] * depth
                tool = _transform_shape(tool, p)
            if self.cut_collect_stack:
                self._add_solid(tool, stmt.line)
            else:
                self._subtract_from_all(tool, stmt.line)
            return

        if name in ("CBORE", "CSINK"):
            # Resolve metric spec string or custom numeric dimensions
            spec = None
            if args and isinstance(args[0], str):
                spec = args[0].upper()
            if spec and spec in METRIC_FASTENERS:
                info = METRIC_FASTENERS[spec]
                d_hole = info["d_hole"]
                d_head = info["d_head"] if name == "CBORE" else info["cs_head"]
                h_head = info["h_head"]
                rest = args[1:]
            else:
                if len(args) < 3:
                    raise ExecutionError(f"{name} 需传入规格字符串(如 \"M4\")或 (孔径, 沉头径, 沉头深)", stmt.line)
                d_hole, d_head, h_head = float(args[0]), float(args[1]), float(args[2])
                rest = args[3:]

            is_thru = any(isinstance(a, SymbolicArg) and a.symbol == "THROUGH" for a in rest) or not rest
            depth = 1200.0 if is_thru else float(rest[0])
            pad = 0.06
            # Head recess starts at +pad above cursor plane down to -h_head
            if name == "CBORE":
                head_cyl = BRepPrimAPI_MakeCylinder(d_head / 2.0, h_head + pad).Shape()
                tr_h = gp_Trsf()
                tr_h.SetTranslation(gp_Vec(0, 0, -h_head))
                head_s = BRepBuilderAPI_Transform(head_cyl, tr_h, True).Shape()
            else:
                cs_h = max(0.5, (d_head - d_hole) / 2.0)
                cone_s = BRepPrimAPI_MakeCone(d_hole / 2.0, d_head / 2.0, cs_h).Shape()
                tr_c = gp_Trsf()
                tr_c.SetTranslation(gp_Vec(0, 0, -cs_h))
                cone_s = BRepBuilderAPI_Transform(cone_s, tr_c, True).Shape()
                cap_s = BRepPrimAPI_MakeCylinder(d_head / 2.0, pad).Shape()
                head_s = _safe_fuse(cone_s, cap_s)

            # Shaft hole
            if is_thru:
                shaft = BRepPrimAPI_MakeCylinder(d_hole / 2.0, 1200.0).Shape()
                tr_s = gp_Trsf()
                tr_s.SetTranslation(gp_Vec(0, 0, -600.0))
                shaft = BRepBuilderAPI_Transform(shaft, tr_s, True).Shape()
            else:
                shaft = BRepPrimAPI_MakeCylinder(d_hole / 2.0, depth + pad).Shape()
                tr_s = gp_Trsf()
                tr_s.SetTranslation(gp_Vec(0, 0, -depth))
                shaft = BRepBuilderAPI_Transform(shaft, tr_s, True).Shape()

            tool = _safe_fuse(head_s, shaft)
            tool_w = _transform_shape(tool, self.cursor)
            if self.cut_collect_stack:
                self._add_solid(tool_w, stmt.line)
            else:
                self._subtract_from_all(tool_w, stmt.line)
            return

        # -------- 3D Industrial Finishing Operations --------
        if name == "FILLET":
            r = float(args[0])
            if not self.parts or r <= 0:
                return
            sel_flag = "ALL"
            at_pt = kw.get("at")
            for a in args[1:]:
                if isinstance(a, SymbolicArg):
                    sel_flag = a.symbol
                elif isinstance(a, dict) and a.get("__type__") == "AT":
                    at_pt = a
            self.parts[-1].shape = self._apply_fillet_or_chamfer(self.parts[-1].shape, r, False, sel_flag, at_pt, stmt.line)
            return

        if name == "CHAMFER":
            c = float(args[0])
            if not self.parts or c <= 0:
                return
            sel_flag = "ALL"
            at_pt = kw.get("at")
            for a in args[1:]:
                if isinstance(a, SymbolicArg):
                    sel_flag = a.symbol
                elif isinstance(a, dict) and a.get("__type__") == "AT":
                    at_pt = a
            self.parts[-1].shape = self._apply_fillet_or_chamfer(self.parts[-1].shape, c, True, sel_flag, at_pt, stmt.line)
            return

        if name == "SHELL":
            t = float(args[0])
            face_flag = "TOP"
            if len(args) > 1 and isinstance(args[1], SymbolicArg):
                face_flag = args[1].symbol
            if not self.parts:
                return
            self.parts[-1].shape = self._apply_shell(self.parts[-1].shape, t, face_flag, stmt.line)
            return

        if name == "THICKEN":
            t = float(args[0])
            if not self.parts or abs(t) < 1e-5:
                return
            target_shape = self.parts[-1].shape
            ts = BRepOffsetAPI_MakeThickSolid()
            ts.MakeThickSolidBySimple(target_shape, float(t))
            if ts.IsDone():
                res_s = ts.Shape()
                if _shape_has_solid(res_s):
                    res_s = _fix_solid(res_s)
                self.parts[-1].shape = res_s
            else:
                raise ExecutionError("THICKEN 加厚失败，请检查曲面是否存在自交或厚度过大", stmt.line)
            return

        if name == "PAINT":
            if not self.parts:
                return
            val = args[0]
            if isinstance(val, str):
                self.parts[-1].color = val
                self.current_color = val
            return

        if name == "MIRROR":
            axis = "X"
            if args:
                axis = args[0].symbol if isinstance(args[0], SymbolicArg) else str(args[0]).upper()
            if not self.parts:
                return
            tr = gp_Trsf()
            plane_n = {"X": gp_Dir(1, 0, 0), "Y": gp_Dir(0, 1, 0), "Z": gp_Dir(0, 0, 1)}.get(axis, gp_Dir(1, 0, 0))
            tr.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), plane_n))
            for p in self.parts:
                mir = BRepBuilderAPI_Transform(p.shape, tr, True).Shape()
                p.shape = _safe_fuse(p.shape, mir)
            return

        if name == "MERGE_PARTS":
            if len(self.parts) > 1:
                fused = self.parts[0].shape
                for p in self.parts[1:]:
                    fused = _safe_fuse(fused, p.shape)
                self.parts = [PartItem(fused, self.parts[0].color)]
            return

        if name == "COLOR":
            val = args[0]
            if isinstance(val, str):
                self.current_color = val
            elif len(args) >= 3:
                r, g, b = int(args[0]), int(args[1]), int(args[2])
                self.current_color = f"#{r:02X}{g:02X}{b:02X}"
            return

        if name == "NEW_PART":
            if args and isinstance(args[0], str):
                self.current_color = args[0]
            # Force next solid into separate part slot even if same color by slightly toggling or marking
            self.parts.append(PartItem(TopoDS_Shape(), self.current_color))
            # Clean empty placeholders on compile end
            return

        # -------- User Function Invocation --------
        self._call_user_func(stmt.name, args, stmt.kwargs, stmt.line)

    def _apply_fillet_or_chamfer(
        self, shape: TopoDS_Shape, radius: float, is_chamfer: bool, sel_flag: str, at_pt: Optional[Dict[str, Any]], line: int
    ) -> TopoDS_Shape:
        bb = Bnd_Box()
        BRepBndLib.Add_s(shape, bb)
        xmin, ymin, zmin, xmax, ymax, zmax = bb.Get()

        ef_map = TopTools_IndexedDataMapOfShapeListOfShape()
        TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, ef_map)

        selected: List[Tuple[Any, Any]] = []
        target_pt = None
        if at_pt and isinstance(at_pt, dict) and "coords" in at_pt:
            c = at_pt["coords"]
            target_pt = np.array([float(c[0]), float(c[1]), float(c[2] if len(c) > 2 else 0.0)], dtype=float)

        best_dist = float("inf")
        best_pair = None

        for idx in range(1, ef_map.Extent() + 1):
            ed = TopoDS.Edge_s(ef_map.FindKey(idx))
            flist = ef_map.FindFromIndex(idx)
            if flist.Extent() == 0:
                continue
            f1 = TopoDS.Face_s(flist.First())
            ac = BRepAdaptor_Curve(ed)
            t0, t1 = ac.FirstParameter(), ac.LastParameter()
            p0, pm, p1 = ac.Value(t0), ac.Value(0.5 * (t0 + t1)), ac.Value(t1)
            mid = np.array([pm.X(), pm.Y(), pm.Z()])

            if target_pt is not None:
                d = float(np.linalg.norm(mid - target_pt))
                if d < best_dist:
                    best_dist = d
                    best_pair = (ed, f1)
                continue

            if sel_flag == "TOP":
                if abs(p0.Z() - zmax) < 1e-3 and abs(p1.Z() - zmax) < 1e-3:
                    selected.append((ed, f1))
            elif sel_flag == "BOTTOM":
                if abs(p0.Z() - zmin) < 1e-3 and abs(p1.Z() - zmin) < 1e-3:
                    selected.append((ed, f1))
            elif sel_flag in ("Z", "VERT"):
                if abs(p0.X() - p1.X()) < 1e-3 and abs(p0.Y() - p1.Y()) < 1e-3 and abs(p0.Z() - p1.Z()) > 1e-3:
                    selected.append((ed, f1))
            else:
                selected.append((ed, f1))

        if target_pt is not None and best_pair is not None:
            selected = [best_pair]

        if not selected:
            return shape

        try:
            if is_chamfer:
                op = BRepFilletAPI_MakeChamfer(shape)
                for ed, f1 in selected:
                    op.Add(radius, radius, ed, f1)
            else:
                op = BRepFilletAPI_MakeFillet(shape)
                for ed, _ in selected:
                    op.Add(radius, ed)
            op.Build()
            if op.IsDone():
                return op.Shape()
        except Exception as ex:
            raise ExecutionError(f"{'CHAMFER' if is_chamfer else 'FILLET'} 半径过大或几何不可倒角: {ex}", line)
        raise ExecutionError(f"{'CHAMFER' if is_chamfer else 'FILLET'} 半径过大或几何不可倒角", line)

    def _apply_shell(self, shape: TopoDS_Shape, thickness: float, face_flag: str, line: int) -> TopoDS_Shape:
        bb = Bnd_Box()
        BRepBndLib.Add_s(shape, bb)
        xmin, ymin, zmin, xmax, ymax, zmax = bb.Get()

        faces_to_remove = TopTools_ListOfShape()
        if face_flag != "NONE":
            fexp = TopExp_Explorer(shape, TopAbs_FACE)
            while fexp.More():
                f = TopoDS.Face_s(fexp.Current())
                fbb = Bnd_Box()
                BRepBndLib.Add_s(f, fbb)
                fx0, fy0, fz0, fx1, fy1, fz1 = fbb.Get()
                match = (
                    (face_flag == "TOP" and abs(fz0 - zmax) < 1e-3 and abs(fz1 - zmax) < 1e-3)
                    or (face_flag == "BOTTOM" and abs(fz0 - zmin) < 1e-3 and abs(fz1 - zmin) < 1e-3)
                    or (face_flag == "FRONT" and abs(fy0 - ymin) < 1e-3 and abs(fy1 - ymin) < 1e-3)
                    or (face_flag == "BACK" and abs(fy0 - ymax) < 1e-3 and abs(fy1 - ymax) < 1e-3)
                    or (face_flag == "LEFT" and abs(fx0 - xmin) < 1e-3 and abs(fx1 - xmin) < 1e-3)
                    or (face_flag == "RIGHT" and abs(fx0 - xmax) < 1e-3 and abs(fx1 - xmax) < 1e-3)
                )
                if match:
                    faces_to_remove.Append(f)
                fexp.Next()

        sh = BRepOffsetAPI_MakeThickSolid()
        sh.MakeThickSolidByJoin(shape, faces_to_remove, -abs(thickness), 1e-3)
        sh.Build()
        if sh.IsDone():
            return sh.Shape()
        raise ExecutionError("SHELL 抽壳失败，壁厚可能大于局部最小尺寸", line)


def compile_source(source: str, include_render: bool = True) -> Dict[str, Any]:
    t0 = time.perf_counter()
    stmts = parse_source(source)
    rt = LogoCADRuntime()
    rt.execute_program(stmts)
    # Remove any empty placeholder parts
    valid_parts = [p for p in rt.parts if p.shape is not None and not p.shape.IsNull()]
    rt.parts = valid_parts

    render_data = extract_render_data(rt.parts) if include_render else {}
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "ok": True,
        "elapsed_ms": elapsed_ms,
        "cursor": rt.cursor.to_dict(),
        "sketch": rt.sketch.to_preview_dict(),
        "line_snapshots": {str(k): v for k, v in rt.line_snapshots.items()},
        "model": render_data,
        "_parts": rt.parts,  # internal use for direct export
    }


def export_model(source: str, fmt: str, out_path: str) -> Dict[str, Any]:
    res = compile_source(source, include_render=False)
    parts: List[PartItem] = res["_parts"]
    fmt = fmt.lower().strip(".")

    if fmt in ("step", "stp"):
        if not parts:
            raise ExecutionError("没有可导出的三维实体")
        writer = STEPControl_Writer()
        comp = _compound_of([p.shape for p in parts])
        writer.Transfer(comp, STEPControl_AsIs)
        status = writer.Write(out_path)
        if status != IFSelect_RetDone:
            raise ExecutionError("STEP 文件写出失败")
        return {"ok": True, "format": "step", "path": out_path}

    if fmt == "stl":
        if not parts:
            raise ExecutionError("没有可导出的三维实体")
        comp = _compound_of([p.shape for p in parts])
        BRepMesh_IncrementalMesh(comp, 0.04, False, 0.15, True)
        stl_writer = StlAPI_Writer()
        stl_writer.ASCIIMode = False
        stl_writer.Write(comp, out_path)
        return {"ok": True, "format": "stl", "path": out_path}

    if fmt == "dxf":
        # Export active 2D sketch (if present) or top/XY projected B-Rep edges into clean CAD DXF
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        render_res = compile_source(source, include_render=True)
        sketch = render_res["sketch"]
        exported_any = False

        if sketch["loops"]:
            for lp in sketch["loops"]:
                pts = lp["outer"]
                if len(pts) >= 3:
                    msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "SKETCH_OUTER"})
                    exported_any = True
                for h in lp["holes"]:
                    if len(h) >= 3:
                        msp.add_lwpolyline(h, close=True, dxfattribs={"layer": "SKETCH_HOLE"})
                        exported_any = True
        elif render_res["model"].get("parts"):
            # Fallback: project 3D edges onto XY plane
            for p in render_res["model"]["parts"]:
                for e in p["edgeInfo"]:
                    pts2d = [(pt[0], pt[1]) for pt in e["pts"]]
                    if len(pts2d) >= 2:
                        msp.add_lwpolyline(pts2d, close=False, dxfattribs={"layer": "PROJ_XY"})
                        exported_any = True

        if not exported_any:
            raise ExecutionError("当前既无 2D 草图也无 3D 实体可导出 DXF")
        doc.saveas(out_path)
        return {"ok": True, "format": "dxf", "path": out_path}

    raise ExecutionError(f"不支持的导出格式 '{fmt}'")
