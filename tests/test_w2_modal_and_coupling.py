"""W2 verification tests: *FREQUENCY modal analysis, RBE3/RBE2 remote torque, and 4-physics suite."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import build123d as b3d
import numpy as np
import pytest

from open_cad_fea.benchmarks.analytical_suite import run_analytical_verification_suite
from open_cad_fea.cad.templates.l_bracket import (
    LBracketParams,
    build_l_bracket,
    l_bracket_surface_rules,
)
from open_cad_fea.cae.calculix import solve_modal, solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.schemas import (
    BoundaryCondition,
    RemoteForceTorqueLoad,
    SurfaceRule,
    VolumeSpec,
    load_compute_profile,
    load_materials,
)
from open_cad_fea.viz.renderer import render_modal_mode

pytestmark = [pytest.mark.slow, pytest.mark.fea]


def test_four_physics_analytical_suite_all_under_5pct(tmp_path: Path) -> None:
    assert "gmsh" not in sys.modules
    report = run_analytical_verification_suite(
        tmp_path / "suite_4physics",
        profile_name="low_mem",
        render_visuals=True,
    )
    assert "gmsh" not in sys.modules

    assert report.geometry_passed
    assert report.passed
    assert len(report.checks) == 6
    assert report.max_error_pct < 5.0
    for c in report.checks:
        assert c.passed, f"{c.case_id} exceeded 5%: {c.error_pct}%"

    assert Path(report.report_md_path).exists()
    assert report.summary_chart_path is not None
    assert Path(report.summary_chart_path).stat().st_size > 10_000
    assert (tmp_path / "suite_4physics" / "case3_torsion_vm.png").stat().st_size > 10_000
    assert (tmp_path / "suite_4physics" / "case4_modal_mode1.png").stat().st_size > 10_000


def test_kinematic_rbe2_remote_torque_matches_analytical(tmp_path: Path) -> None:
    mats = load_materials()
    al = mats["AL_6061_T6"]
    prof = load_compute_profile("low_mem")

    r_o, r_i, length = 12.0, 10.5, 300.0
    J = (math.pi / 2.0) * (r_o**4 - r_i**4)
    G = al.E_mpa / (2.0 * (1.0 + al.nu))
    t_nmm = 30000.0
    theta_theory = t_nmm * length / (G * J)

    tube = b3d.Cylinder(
        radius=r_o, height=length, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    ) - b3d.Cylinder(
        radius=r_i, height=length, align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN)
    )
    step_path = tmp_path / "shaft.step"
    b3d.export_step(tube, str(step_path))

    mesh = mesh_step_assembly_isolated(
        volumes=[VolumeSpec(name="SHAFT", step_path=step_path, material_key="AL_6061_T6")],
        surface_rules=[
            SurfaceRule(name="BASE", axis="z", coord_mm=0.0, coord_tol_mm=0.05),
            SurfaceRule(name="TIP", axis="z", coord_mm=length, coord_tol_mm=0.05),
        ],
        global_size_mm=6.5,
        min_size_mm=2.0,
        element_order=2,
        work_dir=tmp_path / "mesh",
    )
    res = solve_static(
        work_dir=tmp_path / "rbe2",
        job_name="shaft_rbe2",
        mesh=mesh,
        materials=mats,
        bcs=[BoundaryCondition(node_set="BASE", dof_start=1, dof_end=3, value=0.0)],
        remote_loads=[
            RemoteForceTorqueLoad(
                node_set="TIP",
                mz_nmm=t_nmm,
                coupling_type="kinematic",
            )
        ],
        num_threads=prof.ccx_threads,
    )
    thetas = [
        (mesh.nodes[nid][0] * res.displacements[nid][1] - mesh.nodes[nid][1] * res.displacements[nid][0])
        / (mesh.nodes[nid][0] ** 2 + mesh.nodes[nid][1] ** 2)
        for nid in mesh.surface_node_sets["TIP"]
        if mesh.nodes[nid][0] ** 2 + mesh.nodes[nid][1] ** 2 > 1.0
    ]
    theta_fea = float(np.mean(thetas))
    err_pct = abs(theta_fea - theta_theory) / theta_theory * 100.0
    assert err_pct < 2.0, f"RBE2 torsion error {err_pct:.2f}% >= 2.0%"


def test_l_bracket_remote_motor_torque_and_modal(tmp_path: Path) -> None:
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
        work_dir=tmp_path / "mesh",
    )
    bcs = [BoundaryCondition(node_set="BASE_BOTTOM", dof_start=1, dof_end=3, value=0.0)]

    static_res = solve_static(
        work_dir=tmp_path / "static",
        job_name="l_bracket_motor_torque",
        mesh=mesh,
        materials=mats,
        bcs=bcs,
        remote_loads=[
            RemoteForceTorqueLoad(
                node_set="MOTOR_FACE",
                ref_point_mm=(-35.0, 0.0, params.motor_center_z_mm),
                fx=-250.0,
                fz=-150.0,
                mx_nmm=8000.0,
                coupling_type="distributing",
            )
        ],
        num_threads=prof.ccx_threads,
    )
    assert 0.001 < static_res.max_disp_mm < 2.0
    assert static_res.region_metrics["L_BRACKET"].safety_factor_p995 > 2.0

    modal_res = solve_modal(
        work_dir=tmp_path / "modal",
        job_name="l_bracket_modal",
        mesh=mesh,
        materials=mats,
        bcs=bcs,
        num_modes=4,
        num_threads=prof.ccx_threads,
    )
    assert len(modal_res.frequencies_hz) == 4
    assert 200.0 < modal_res.first_frequency_hz < 5000.0
    assert modal_res.frequencies_hz == sorted(modal_res.frequencies_hz)

    mode_png = render_modal_mode(
        mesh,
        modal_res,
        tmp_path / "l_bracket_mode1.png",
        mode_index=0,
        warp_scale=12.0,
    )
    assert mode_png.stat().st_size > 10_000
