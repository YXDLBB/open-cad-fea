"""W4 verification tests for all 3 industrial templates (CAD hard checks + isolated RBE3 + modal)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import build123d as b3d
import pytest

from open_cad_fea.cad.checks import check_brep_shape
from open_cad_fea.cad.templates.cantilever_fixture import (
    CantileverFixtureParams,
    build_cantilever_fixture,
    cantilever_fixture_surface_rules,
)
from open_cad_fea.cad.templates.reducer_flange import (
    ReducerFlangeParams,
    build_reducer_flange,
    reducer_flange_surface_rules,
)
from open_cad_fea.cae.calculix import solve_modal, solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.schemas import (
    BoundaryCondition,
    RemoteForceTorqueLoad,
    VolumeSpec,
    load_compute_profile,
    load_materials,
)
from open_cad_fea.viz.renderer import (
    render_cad_multiview,
    render_modal_mode,
    render_static_stress,
)

pytestmark = [pytest.mark.slow, pytest.mark.fea, pytest.mark.render]


def test_cantilever_fixture_template_end_to_end(tmp_path: Path) -> None:
    mats = load_materials()
    prof = load_compute_profile("low_mem")
    params = CantileverFixtureParams()

    t0 = time.perf_counter()
    part = build_cantilever_fixture(params)
    rep = check_brep_shape(part, part_name="cantilever_fixture", material=mats["AL_6061_T6"])
    step_path = tmp_path / "cantilever_fixture.step"
    stl_path = tmp_path / "cantilever_fixture.stl"
    b3d.export_step(part, str(step_path))
    b3d.export_stl(part, str(stl_path), tolerance=0.025, angular_tolerance=0.09)
    assert time.perf_counter() - t0 < 5.0
    assert rep.passed, f"Violations: {rep.violations}"
    assert abs(rep.dimensions_mm[0] - params.total_len_mm) < 1e-3

    mesh = mesh_step_assembly_isolated(
        volumes=[VolumeSpec(name="FIXTURE", step_path=step_path, material_key="AL_6061_T6")],
        surface_rules=cantilever_fixture_surface_rules(params),
        global_size_mm=6.5,
        min_size_mm=2.5,
        element_order=2,
        work_dir=tmp_path / "mesh",
    )
    assert "gmsh" not in sys.modules
    bcs = [BoundaryCondition(node_set="MOUNT_BACK", dof_start=1, dof_end=3, value=0.0)]
    res = solve_static(
        work_dir=tmp_path / "static",
        job_name="fixture_static",
        mesh=mesh,
        materials=mats,
        bcs=bcs,
        remote_loads=[
            RemoteForceTorqueLoad(
                node_set="TIP_PAD_TOP",
                ref_point_mm=(params.total_len_mm - params.tip_len_mm / 2.0, 0.0, 35.0),
                fz=-300.0,
                fy=100.0,
                mz_nmm=12000.0,
                coupling_type="distributing",
            )
        ],
        num_threads=prof.ccx_threads,
    )
    modal = solve_modal(
        work_dir=tmp_path / "modal",
        job_name="fixture_modal",
        mesh=mesh,
        materials=mats,
        bcs=bcs,
        num_modes=3,
        num_threads=prof.ccx_threads,
    )
    assert 0.005 < res.max_disp_mm < 5.0
    assert res.region_metrics["FIXTURE"].safety_factor_p995 > 2.0
    assert 200.0 < modal.first_frequency_hz < 5000.0

    assert render_cad_multiview([("FIXTURE", stl_path, "#4f81bd")], tmp_path / "cad.png").stat().st_size > 10_000
    assert render_static_stress(mesh, res, tmp_path / "vm.png", warp_scale=20.0).stat().st_size > 10_000
    assert render_modal_mode(mesh, modal, tmp_path / "m1.png", warp_scale=15.0).stat().st_size > 10_000


def test_reducer_flange_template_end_to_end(tmp_path: Path) -> None:
    mats = load_materials()
    prof = load_compute_profile("low_mem")
    params = ReducerFlangeParams()

    t0 = time.perf_counter()
    part = build_reducer_flange(params)
    rep = check_brep_shape(part, part_name="reducer_flange", material=mats["AL_7075_T6"])
    step_path = tmp_path / "reducer_flange.step"
    stl_path = tmp_path / "reducer_flange.stl"
    b3d.export_step(part, str(step_path))
    b3d.export_stl(part, str(stl_path), tolerance=0.025, angular_tolerance=0.09)
    assert time.perf_counter() - t0 < 5.0
    assert rep.passed, f"Violations: {rep.violations}"
    assert abs(rep.dimensions_mm[2] - params.total_height_mm) < 1e-3
    # Verify pilot bore cuts cleanly all the way through Z = [0, total_height_mm]
    probe = b3d.Pos(0.0, 0.0, params.total_height_mm / 2.0) * b3d.Cylinder(
        radius=params.pilot_bore_dia_mm / 2.0 - 1.0, height=params.total_height_mm
    )
    assert (part & probe).volume < 1e-3, "Central pilot bore is not cut through!"

    mesh = mesh_step_assembly_isolated(
        volumes=[VolumeSpec(name="FLANGE", step_path=step_path, material_key="AL_7075_T6")],
        surface_rules=reducer_flange_surface_rules(params),
        global_size_mm=6.0,
        min_size_mm=2.2,
        element_order=2,
        work_dir=tmp_path / "mesh",
    )
    assert "gmsh" not in sys.modules
    bcs = [BoundaryCondition(node_set="FLANGE_BOTTOM", dof_start=1, dof_end=3, value=0.0)]
    res = solve_static(
        work_dir=tmp_path / "static",
        job_name="flange_static",
        mesh=mesh,
        materials=mats,
        bcs=bcs,
        remote_loads=[
            RemoteForceTorqueLoad(
                node_set="BOSS_TOP",
                ref_point_mm=(0.0, 0.0, params.total_height_mm + 20.0),
                fx=600.0,
                fz=-1500.0,
                mz_nmm=80000.0,  # 80 N*m peak robotic joint output torque
                coupling_type="distributing",
            )
        ],
        num_threads=prof.ccx_threads,
    )
    modal = solve_modal(
        work_dir=tmp_path / "modal",
        job_name="flange_modal",
        mesh=mesh,
        materials=mats,
        bcs=bcs,
        num_modes=3,
        num_threads=prof.ccx_threads,
    )
    assert 0.001 < res.max_disp_mm < 2.0
    assert res.region_metrics["FLANGE"].safety_factor_p995 > 2.0
    assert 500.0 < modal.first_frequency_hz < 50000.0

    assert render_cad_multiview([("FLANGE", stl_path, "#64748b")], tmp_path / "cad.png").stat().st_size > 10_000
    assert render_static_stress(mesh, res, tmp_path / "vm.png", warp_scale=30.0).stat().st_size > 10_000
    assert render_modal_mode(mesh, modal, tmp_path / "m1.png", warp_scale=10.0).stat().st_size > 10_000
