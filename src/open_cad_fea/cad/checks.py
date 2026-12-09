"""Deterministic OpenCASCADE B-Rep hard checks (watertight, self-intersection, envelope, volume)."""

from __future__ import annotations

import math
import time
from pathlib import Path

import build123d as b3d
from OCP.BOPAlgo import BOPAlgo_ArgumentAnalyzer
from OCP.BRep import BRep_Tool
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopoDS import TopoDS

try:
    from OCP.collections import (
        IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as _EdgeFaceMap,
    )
except ImportError:  # pragma: no cover - OCCT 7.x fallback
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape as _EdgeFaceMap

from open_cad_fea.schemas import GeometryCheckReport, MaterialSpec


def _to_edge(shape: object) -> object:
    if hasattr(TopoDS, "Edge"):
        return TopoDS.Edge(shape)
    return TopoDS.Edge_s(shape)  # pragma: no cover - OCCT 7.x fallback


def _count_edge_manifold_defects(ocp_shape: object) -> tuple[int, int]:
    """Count free (open boundary) edges and non-manifold (>2 adjacent faces) edges."""
    edge_face_map = _EdgeFaceMap()
    TopExp.MapShapesAndAncestors_s(ocp_shape, TopAbs_EDGE, TopAbs_FACE, edge_face_map)

    free_edges = 0
    non_manifold_edges = 0
    for idx in range(1, edge_face_map.Extent() + 1):
        edge = _to_edge(edge_face_map.FindKey(idx))
        if BRep_Tool.Degenerated_s(edge):
            continue
        face_list = edge_face_map.FindFromIndex(idx)
        n_faces = face_list.Extent()
        if n_faces < 2:
            free_edges += 1
        elif n_faces > 2:
            non_manifold_edges += 1
    return free_edges, non_manifold_edges


def _count_topology(ocp_shape: object) -> tuple[int, int]:
    """Count solids and shells in an OCCT TopoDS_Shape."""
    solids = 0
    exp_s = TopExp_Explorer(ocp_shape, TopAbs_SOLID)
    while exp_s.More():
        solids += 1
        exp_s.Next()

    shells = 0
    exp_sh = TopExp_Explorer(ocp_shape, TopAbs_SHELL)
    while exp_sh.More():
        shells += 1
        exp_sh.Next()
    return solids, shells


def _has_self_intersection(ocp_shape: object) -> bool:
    """Run OpenCASCADE BOPAlgo_ArgumentAnalyzer self-intersection check."""
    analyzer = BOPAlgo_ArgumentAnalyzer()
    analyzer.SetShape1(ocp_shape)
    analyzer.ArgumentTypeMode = False
    analyzer.SelfInterMode = True
    analyzer.SmallEdgeMode = False
    analyzer.RebuildFaceMode = False
    analyzer.TangentMode = False
    analyzer.MergeVertexMode = False
    analyzer.MergeEdgeMode = False
    analyzer.ContinuityMode = False
    analyzer.CurveOnSurfaceMode = False
    analyzer.Perform()
    return bool(analyzer.HasFaulty())


def check_brep_shape(
    shape: b3d.Shape,
    *,
    part_name: str = "part",
    material: MaterialSpec | None = None,
    min_dims_mm: tuple[float, float, float] | None = None,
    max_dims_mm: tuple[float, float, float] | None = None,
    min_volume_mm3: float | None = None,
    max_volume_mm3: float | None = None,
    require_single_solid: bool = True,
) -> GeometryCheckReport:
    """Run four mandatory deterministic B-Rep hard checks on a build123d Shape.

    Checks:
      1. Watertight & manifold: >=1 solid (exactly 1 if require_single_solid), 0 free edges,
         0 non-manifold edges.
      2. Valid & zero self-intersection: BRepCheck_Analyzer valid + BOP self-intersection clean.
      3. Envelope bounds: finite positive (dx, dy, dz) within optional [min_dims_mm, max_dims_mm].
      4. Volume bounds: positive finite volume <= bounding box volume and within optional limits.
    """
    t0 = time.perf_counter()
    violations: list[str] = []

    ocp_shape = shape.wrapped
    solid_count, shell_count = _count_topology(ocp_shape)
    free_edges, non_manifold_edges = _count_edge_manifold_defects(ocp_shape)

    # 1. Watertight / Manifold
    watertight_manifold = (
        solid_count >= 1
        and (not require_single_solid or solid_count == 1)
        and free_edges == 0
        and non_manifold_edges == 0
    )
    if solid_count < 1:
        violations.append(f"Expected closed 3D solid, found solid_count={solid_count}")
    elif require_single_solid and solid_count != 1:
        violations.append(f"Expected single solid, found solid_count={solid_count}")
    if free_edges > 0:
        violations.append(f"Non-watertight geometry: {free_edges} free boundary edge(s)")
    if non_manifold_edges > 0:
        violations.append(f"Non-manifold geometry: {non_manifold_edges} edge(s) shared by >2 faces")

    # 2. B-Rep validity & zero self-intersection
    brep_valid = bool(BRepCheck_Analyzer(ocp_shape).IsValid())
    self_inter = _has_self_intersection(ocp_shape)
    valid_no_self_intersection = brep_valid and (not self_inter)
    if not brep_valid:
        violations.append("BRepCheck_Analyzer reported invalid topology/geometry")
    if self_inter:
        violations.append("BOPAlgo_ArgumentAnalyzer detected self-intersecting B-Rep geometry")

    # 3. Envelope dimensions
    bb = shape.bounding_box()
    bbox_min = (float(bb.min.X), float(bb.min.Y), float(bb.min.Z))
    bbox_max = (float(bb.max.X), float(bb.max.Y), float(bb.max.Z))
    dims = (
        float(bb.max.X - bb.min.X),
        float(bb.max.Y - bb.min.Y),
        float(bb.max.Z - bb.min.Z),
    )

    envelope_ok = all(math.isfinite(d) and d > 1e-6 for d in dims)
    if not envelope_ok:
        violations.append(f"Degenerate or non-finite bounding box dimensions: {dims}")
    if min_dims_mm is not None:
        for ax, d, lo in zip(("X", "Y", "Z"), dims, min_dims_mm):
            if d < lo:
                envelope_ok = False
                violations.append(f"Envelope {ax}={d:.2f} mm below min {lo:.2f} mm")
    if max_dims_mm is not None:
        for ax, d, hi in zip(("X", "Y", "Z"), dims, max_dims_mm):
            if d > hi:
                envelope_ok = False
                violations.append(f"Envelope {ax}={d:.2f} mm exceeds max {hi:.2f} mm")

    # 4. Volume & surface area
    vol = float(shape.volume) if solid_count >= 1 else 0.0
    area = float(shape.area)
    bbox_vol = max(dims[0] * dims[1] * dims[2], 0.0)

    volume_ok = math.isfinite(vol) and vol > 1e-6 and (bbox_vol == 0.0 or vol <= bbox_vol * 1.005)
    if not (math.isfinite(vol) and vol > 1e-6):
        violations.append(f"Non-positive or invalid solid volume: {vol:.6f} mm^3")
    elif bbox_vol > 0.0 and vol > bbox_vol * 1.005:
        violations.append(
            f"Inverted/corrupt solid volume ({vol:.2f} mm^3) exceeds bbox volume ({bbox_vol:.2f} mm^3)"
        )
    if min_volume_mm3 is not None and vol < min_volume_mm3:
        volume_ok = False
        violations.append(f"Volume {vol:.2f} mm^3 below min {min_volume_mm3:.2f} mm^3")
    if max_volume_mm3 is not None and vol > max_volume_mm3:
        volume_ok = False
        violations.append(f"Volume {vol:.2f} mm^3 exceeds max {max_volume_mm3:.2f} mm^3")

    mass_g = None
    if material is not None and vol > 0.0:
        mass_g = vol * material.density_kg_m3 * 1e-6  # mm^3 * kg/m^3 * 1e-9 kg/mm^3 * 1000 g/kg

    elapsed = time.perf_counter() - t0
    passed = watertight_manifold and valid_no_self_intersection and envelope_ok and volume_ok

    return GeometryCheckReport(
        part_name=part_name,
        passed=passed,
        watertight_manifold=watertight_manifold,
        valid_no_self_intersection=valid_no_self_intersection,
        envelope_ok=envelope_ok,
        volume_ok=volume_ok,
        solid_count=solid_count,
        shell_count=shell_count,
        free_edge_count=free_edges,
        non_manifold_edge_count=non_manifold_edges,
        bbox_min_mm=bbox_min,
        bbox_max_mm=bbox_max,
        dimensions_mm=dims,
        volume_mm3=vol,
        surface_area_mm2=area,
        mass_g=mass_g,
        elapsed_sec=elapsed,
        violations=violations,
    )


def check_step_file(
    step_path: Path,
    *,
    part_name: str | None = None,
    material: MaterialSpec | None = None,
    min_dims_mm: tuple[float, float, float] | None = None,
    max_dims_mm: tuple[float, float, float] | None = None,
    min_volume_mm3: float | None = None,
    max_volume_mm3: float | None = None,
    require_single_solid: bool = True,
) -> GeometryCheckReport:
    """Import a STEP file and run all four B-Rep hard checks."""
    shape = b3d.import_step(str(step_path))
    return check_brep_shape(
        shape,
        part_name=part_name or step_path.stem,
        material=material,
        min_dims_mm=min_dims_mm,
        max_dims_mm=max_dims_mm,
        min_volume_mm3=min_volume_mm3,
        max_volume_mm3=max_volume_mm3,
        require_single_solid=require_single_solid,
    )
