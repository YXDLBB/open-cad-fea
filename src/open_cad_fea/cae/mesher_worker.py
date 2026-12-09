"""GPL-isolated Gmsh worker for multi-material conformal 3D tetrahedral meshing.

Architecture note (GPLv2 boundary):
- `gmsh` is imported ONLY inside `_run_gmsh_meshing()` and the CLI entrypoint
  `python -m open_cad_fea.cae.mesher_worker <job.json> <out_prefix>`.
- Callers that must avoid in-process GPL linking should call
  `mesh_step_assembly_isolated(...)` (via `open_cad_fea.cae.mesher`), which spawns
  this module in a separate subprocess and exchanges strictly JSON/NPZ/STEP files.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from open_cad_fea.cae.mesh_data import MeshData, save_mesh_data
from open_cad_fea.schemas import BoxRefinement, SurfaceRule, VolumeSpec

# Gmsh 10-node tetrahedron (elem_type=11) -> CalculiX C3D10 node index permutation.
# Gmsh puts node 8 on edge (2,3) and node 9 on edge (1,3); CalculiX/Abaqus swaps them.
GMSH_TET10_TO_CCX_C3D10 = [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]


@dataclass
class SurfaceSelector:
    """In-process Python callable predicate identifying a boundary surface."""

    name: str
    predicate: Callable[
        [tuple[float, float, float, float, float, float], tuple[float, float, float], float],
        bool,
    ]


def _bbox_overlap_volume(
    a: tuple[float, float, float, float, float, float],
    b: tuple[float, float, float, float, float, float],
) -> float:
    dx = max(0.0, min(a[3], b[3]) - max(a[0], b[0]))
    dy = max(0.0, min(a[4], b[4]) - max(a[1], b[1]))
    dz = max(0.0, min(a[5], b[5]) - max(a[2], b[2]))
    return dx * dy * dz


def mesh_step_assembly(
    volumes: list[VolumeSpec],
    surface_selectors: list[SurfaceSelector | SurfaceRule],
    *,
    global_size_mm: float = 5.0,
    min_size_mm: float | None = None,
    element_order: int = 2,
    refinements: list[BoxRefinement] | None = None,
    conformal_fragment: bool = True,
    msh_output_path: Path | None = None,
) -> MeshData:
    """Import one or more STEP solids, conformally fragment interfaces, and mesh in 3D."""
    import gmsh

    if element_order not in (1, 2):
        raise ValueError("element_order must be 1 (C3D4) or 2 (C3D10)")

    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.Verbosity", 2)

    try:
        gmsh.model.add("ocf_assembly")

        # 1. Import each volume STEP and record original tag mapping
        orig_volume_tags: list[tuple[VolumeSpec, list[int]]] = []
        all_dimtags: list[tuple[int, int]] = []
        orig_info: dict[str, tuple[tuple[float, ...], float]] = {}

        for spec in volumes:
            imported = gmsh.model.occ.importShapes(str(spec.step_path))
            vol_tags = [tag for dim, tag in imported if dim == 3]
            if not vol_tags:
                raise RuntimeError(f"No 3D solids found in STEP file: {spec.step_path}")
            gmsh.model.occ.synchronize()
            bboxes = [gmsh.model.getBoundingBox(3, t) for t in vol_tags]
            union_bbox = (
                min(b[0] for b in bboxes),
                min(b[1] for b in bboxes),
                min(b[2] for b in bboxes),
                max(b[3] for b in bboxes),
                max(b[4] for b in bboxes),
                max(b[5] for b in bboxes),
            )
            total_vol = sum(gmsh.model.occ.getMass(3, t) for t in vol_tags)
            orig_info[spec.name] = (union_bbox, total_vol)
            orig_volume_tags.append((spec, vol_tags))
            all_dimtags.extend([(3, t) for t in vol_tags])

        # 2. Conformally fragment touching solids
        volume_tag_groups: dict[str, list[int]] = {}
        if conformal_fragment and len(all_dimtags) > 1:
            out_dimtags, out_map = gmsh.model.occ.fragment(all_dimtags[:1], all_dimtags[1:])
            gmsh.model.occ.synchronize()

            idx = 0
            for spec, vol_tags in orig_volume_tags:
                mapped_tags: list[int] = []
                for _ in vol_tags:
                    for dim, tag in out_map[idx]:
                        if dim == 3 and tag not in mapped_tags:
                            mapped_tags.append(tag)
                    idx += 1
                if not mapped_tags:
                    target_bbox, _ = orig_info[spec.name]
                    best_tag = None
                    best_overlap = -1.0
                    for dim, tag in out_dimtags:
                        if dim == 3:
                            ov = _bbox_overlap_volume(
                                target_bbox, gmsh.model.getBoundingBox(3, tag)
                            )
                            if ov > best_overlap:
                                best_overlap = ov
                                best_tag = tag
                    if best_tag is not None:
                        mapped_tags.append(best_tag)
                volume_tag_groups[spec.name] = mapped_tags
        else:
            gmsh.model.occ.synchronize()
            for spec, vol_tags in orig_volume_tags:
                volume_tag_groups[spec.name] = list(vol_tags)

        # Ensure every fragmented 3D volume belongs to at most one material group
        assigned_tags: set[int] = set()
        for spec, _ in orig_volume_tags:
            unique_tags = [t for t in volume_tag_groups[spec.name] if t not in assigned_tags]
            volume_tag_groups[spec.name] = unique_tags
            assigned_tags.update(unique_tags)
            if not unique_tags:
                raise RuntimeError(
                    f"Volume '{spec.name}' lost all 3D entities after fragmentation"
                )

        # 3. Assign Physical Volumes
        for spec, _ in orig_volume_tags:
            pg = gmsh.model.addPhysicalGroup(3, volume_tag_groups[spec.name])
            gmsh.model.setPhysicalName(3, pg, spec.name)

        # 4. Identify and tag Boundary Surfaces via geometric predicates / SurfaceRules
        all_surfaces = gmsh.model.getEntities(dim=2)
        surf_phys_ids: dict[str, int] = {}
        surface_areas: dict[str, float] = {}

        for selector in surface_selectors:
            matched_tags: list[int] = []
            matched_area = 0.0
            for _, stag in all_surfaces:
                bbox = gmsh.model.getBoundingBox(2, stag)
                com = gmsh.model.occ.getCenterOfMass(2, stag)
                area = gmsh.model.occ.getMass(2, stag)
                is_match = (
                    selector.matches(bbox, com, area)
                    if isinstance(selector, SurfaceRule)
                    else selector.predicate(bbox, com, area)
                )
                if is_match:
                    matched_tags.append(stag)
                    matched_area += area
            if not matched_tags:
                raise RuntimeError(f"Surface selector '{selector.name}' matched 0 surfaces")
            pg = gmsh.model.addPhysicalGroup(2, matched_tags)
            gmsh.model.setPhysicalName(2, pg, selector.name)
            surf_phys_ids[selector.name] = pg
            surface_areas[selector.name] = float(matched_area)

        # 5. Mesh sizing options & local refinements
        if min_size_mm is not None:
            clamped_min = float(min_size_mm)
        else:
            default_min = max(0.8, min(1.0, global_size_mm * 0.25))
            clamped_min = min(default_min, 2.2) if element_order == 2 else min(default_min, 1.0)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", clamped_min)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", global_size_mm)
        gmsh.option.setNumber(
            "Mesh.MeshSizeFromCurvature", 16 if element_order == 2 and clamped_min >= 2.5 else (18 if element_order == 2 and clamped_min >= 1.5 else 20)
        )
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.option.setNumber("Mesh.Algorithm3D", 1)
        gmsh.option.setNumber("Mesh.Optimize", 1)
        gmsh.option.setNumber("Mesh.OptimizeNetgen", 1)

        if refinements:
            field_ids: list[int] = []
            for box in refinements:
                fid = gmsh.model.mesh.field.add("Box")
                gmsh.model.mesh.field.setNumber(fid, "VIn", box.size_in_mm)
                gmsh.model.mesh.field.setNumber(fid, "VOut", box.size_out_mm)
                gmsh.model.mesh.field.setNumber(fid, "XMin", box.xmin)
                gmsh.model.mesh.field.setNumber(fid, "YMin", box.ymin)
                gmsh.model.mesh.field.setNumber(fid, "ZMin", box.zmin)
                gmsh.model.mesh.field.setNumber(fid, "XMax", box.xmax)
                gmsh.model.mesh.field.setNumber(fid, "YMax", box.ymax)
                gmsh.model.mesh.field.setNumber(fid, "ZMax", box.zmax)
                gmsh.model.mesh.field.setNumber(fid, "Thickness", box.thickness_mm)
                field_ids.append(fid)
            min_field = gmsh.model.mesh.field.add("Min")
            gmsh.model.mesh.field.setNumbers(min_field, "FieldsList", field_ids)
            gmsh.model.mesh.field.setAsBackgroundMesh(min_field)

        # 6. Generate 3D mesh with deterministic fallback presets, then elevate order
        all_vol_tags = [vt for vtags in volume_tag_groups.values() for vt in vtags]
        mesh_ok = False
        last_err: Exception | None = None
        first_curv = 18 if (element_order == 2 and clamped_min >= 1.5) else 20
        for curv_pts, alg3d, lc_min in [
            (first_curv, 1, clamped_min),
            (20, 1, min(clamped_min, 1.4)),
            (24, 10, min(clamped_min, 1.0)),
            (24, 1, 0.8),
        ]:
            gmsh.model.mesh.clear()
            gmsh.option.setNumber("Mesh.CharacteristicLengthMin", lc_min)
            gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curv_pts)
            gmsh.option.setNumber("Mesh.Algorithm3D", alg3d)
            try:
                gmsh.model.mesh.generate(3)
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                continue
            populated = True
            for vt in all_vol_tags:
                _, etags_chk, _ = gmsh.model.mesh.getElements(dim=3, tag=vt)
                if sum(len(t) for t in etags_chk) == 0:
                    populated = False
                    break
            if populated:
                mesh_ok = True
                break

        if not mesh_ok:
            raise RuntimeError(f"Gmsh 3D meshing failed across all fallback presets: {last_err}")

        if element_order == 2:
            gmsh.model.mesh.setOrder(2)
            gmsh.model.mesh.optimize("HighOrder")

        if msh_output_path is not None:
            msh_output_path.parent.mkdir(parents=True, exist_ok=True)
            gmsh.write(str(msh_output_path))

        # 7. Extract 1-indexed CalculiX-ready structures
        node_tags, node_coords, _ = gmsh.model.mesh.getNodes()
        coords_arr = np.asarray(node_coords, dtype=float).reshape(-1, 3)
        raw_nodes: dict[int, tuple[float, float, float]] = {
            int(tag): (float(c[0]), float(c[1]), float(c[2]))
            for tag, c in zip(node_tags, coords_arr)
        }

        target_gmsh_type = 4 if element_order == 1 else 11
        ccx_elem_type = "C3D4" if element_order == 1 else "C3D10"
        nodes_per_elem = 4 if element_order == 1 else 10

        elements: dict[int, list[int]] = {}
        volume_element_sets: dict[str, list[int]] = {}
        volume_materials: dict[str, str] = {spec.name: spec.material_key for spec in volumes}
        used_node_ids: set[int] = set()

        for spec in volumes:
            el_set: list[int] = []
            for vtag in volume_tag_groups[spec.name]:
                etypes, etags_list, enodes_list = gmsh.model.mesh.getElements(dim=3, tag=vtag)
                for etype, etags, enodes in zip(etypes, etags_list, enodes_list):
                    if int(etype) != target_gmsh_type:
                        continue
                    conn = np.asarray(enodes, dtype=int).reshape(-1, nodes_per_elem)
                    for eid, row in zip(etags, conn):
                        eid_int = int(eid)
                        if element_order == 2:
                            ordered = [int(row[i]) for i in GMSH_TET10_TO_CCX_C3D10]
                        else:
                            ordered = [int(n) for n in row]
                        elements[eid_int] = ordered
                        el_set.append(eid_int)
                        used_node_ids.update(ordered)
            if not el_set:
                raise RuntimeError(
                    f"No {ccx_elem_type} elements generated for volume '{spec.name}'"
                )
            volume_element_sets[spec.name] = el_set

        nodes = {nid: raw_nodes[nid] for nid in sorted(used_node_ids)}

        surface_node_sets: dict[str, list[int]] = {}
        for selector in surface_selectors:
            pg = surf_phys_ids[selector.name]
            s_node_tags, _ = gmsh.model.mesh.getNodesForPhysicalGroup(2, pg)
            filtered = sorted({int(t) for t in s_node_tags if int(t) in used_node_ids})
            if not filtered:
                raise RuntimeError(f"Surface node set '{selector.name}' has 0 nodes")
            surface_node_sets[selector.name] = filtered

        return MeshData(
            nodes=nodes,
            elements=elements,
            element_type=ccx_elem_type,
            volume_element_sets=volume_element_sets,
            volume_materials=volume_materials,
            surface_node_sets=surface_node_sets,
            surface_areas=surface_areas,
        )
    finally:
        gmsh.finalize()


def _main(argv: list[str]) -> int:
    if len(argv) != 3:
        sys.stderr.write("Usage: python -m open_cad_fea.cae.mesher_worker <job.json> <out_prefix>\n")
        return 2
    job_path = Path(argv[1])
    out_prefix = Path(argv[2])
    payload: dict[str, Any] = json.loads(job_path.read_text(encoding="utf-8"))

    volumes = [VolumeSpec(**v) for v in payload["volumes"]]
    surface_rules = [SurfaceRule(**r) for r in payload["surface_rules"]]
    refinements = (
        [BoxRefinement(**b) for b in payload["refinements"]]
        if payload.get("refinements")
        else None
    )
    msh_out = Path(payload["msh_output_path"]) if payload.get("msh_output_path") else None

    mesh = mesh_step_assembly(
        volumes=volumes,
        surface_selectors=surface_rules,
        global_size_mm=float(payload.get("global_size_mm", 5.0)),
        min_size_mm=float(payload["min_size_mm"]) if payload.get("min_size_mm") is not None else None,
        element_order=int(payload.get("element_order", 2)),
        refinements=refinements,
        conformal_fragment=bool(payload.get("conformal_fragment", True)),
        msh_output_path=msh_out,
    )
    save_mesh_data(mesh, out_prefix)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
