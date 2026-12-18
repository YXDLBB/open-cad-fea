"""End-to-end L-bracket CAD -> isolated Gmsh worker -> CalculiX static solve test."""

from __future__ import annotations

import sys
from pathlib import Path

import build123d as b3d
import pytest

from open_cad_fea.cad.templates.l_bracket import (
    LBracketParams,
    build_l_bracket,
    l_bracket_surface_rules,
)
from open_cad_fea.cae.calculix import solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.schemas import (
    BoundaryCondition,
    DistributedForceLoad,
    VolumeSpec,
    load_compute_profile,
    load_materials,
)
from open_cad_fea.viz.renderer import render_static_stress

pytestmark = [pytest.mark.slow, pytest.mark.fea]


def test_l_bracket_static_fea_end_to_end(tmp_path: Path) -> None:
    mats = load_materials()
    prof = load_compute_profile("low_mem")
    params = LBracketParams()

    part = build_l_bracket(params)
    step_path = tmp_path / "l_bracket.step"
    b3d.export_step(part, str(step_path))

    mesh = mesh_step_assembly_isolated(
        volumes=[VolumeSpec(name="L_BRACKET", step_path=step_path, material_key="AL_6061_T6")],
        surface_rules=l_bracket_surface_rules(params),
        global_size_mm=prof.fast_mesh.global_size_mm,
        min_size_mm=prof.fast_mesh.local_size_mm,
        element_order=1,
        work_dir=tmp_path / "mesh_worker",
        timeout_sec=prof.solver_timeout_sec,
    )
    assert "gmsh" not in sys.modules
    assert mesh.num_elements > 500
    assert len(mesh.surface_node_sets["BASE_BOTTOM"]) > 20
    assert len(mesh.surface_node_sets["MOTOR_FACE"]) > 20

    res = solve_static(
        work_dir=tmp_path / "fea",
        job_name="l_bracket_static",
        mesh=mesh,
        materials=mats,
        bcs=[BoundaryCondition(node_set="BASE_BOTTOM", dof_start=1, dof_end=3, value=0.0)],
        loads=[DistributedForceLoad(node_set="MOTOR_FACE", fx=500.0, fy=0.0, fz=-250.0)],
        num_threads=prof.ccx_threads,
        timeout_sec=prof.solver_timeout_sec,
    )

    rm = res.region_metrics["L_BRACKET"]
    assert 0.005 < res.max_disp_mm < 2.0
    assert rm.safety_factor_p995 > 2.0
    assert len(res.hotspots) >= 1

    stress_png = render_static_stress(
        mesh,
        res,
        tmp_path / "l_bracket_stress.png",
        warp_scale=20.0,
        title="L-Bracket Static 250N Test",
    )
    assert stress_png.stat().st_size > 10_000
