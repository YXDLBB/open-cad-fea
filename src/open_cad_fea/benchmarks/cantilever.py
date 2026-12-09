"""Analytical cantilever Timoshenko bending + Euler buckling verification benchmark."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import build123d as b3d

from open_cad_fea.cad.checks import check_brep_shape
from open_cad_fea.cae.calculix import solve_buckling, solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.schemas import (
    BoundaryCondition,
    DistributedForceLoad,
    SurfaceRule,
    VolumeSpec,
    load_compute_profile,
    load_materials,
)
from open_cad_fea.viz.renderer import render_buckling_mode, render_static_stress


@dataclass
class AnalyticalCantileverReport:
    od_mm: float
    wall_mm: float
    length_mm: float
    force_bending_n: float
    force_buckling_ref_n: float
    analytical_tip_disp_mm: float
    fea_tip_disp_mm: float
    disp_error_pct: float
    analytical_root_stress_mpa: float
    fea_p995_stress_mpa: float
    analytical_buckling_factor: float
    fea_buckling_factor: float
    buckling_error_pct: float
    geometry_passed: bool
    passed: bool


def run_analytical_cantilever_benchmark(
    out_dir: Path,
    *,
    profile_name: str = "low_mem",
    render_visuals: bool = True,
) -> AnalyticalCantileverReport:
    """Validate build123d -> isolated Gmsh (C3D10) -> CalculiX against analytical formulas."""
    out_dir.mkdir(parents=True, exist_ok=True)
    materials = load_materials()
    profile = load_compute_profile(profile_name)
    al = materials["AL_6061_T6"]

    od = 24.0
    wall = 1.5
    id_mm = od - 2.0 * wall
    length = 500.0
    f_bend = 200.0
    f_buckle_ref = 1000.0

    r_out = od / 2.0
    r_in = id_mm / 2.0
    I_mm4 = (math.pi / 4.0) * (r_out**4 - r_in**4)
    A_mm2 = math.pi * (r_out**2 - r_in**2)
    G_mpa = al.E_mpa / (2.0 * (1.0 + al.nu))
    kappa = 0.53  # Timoshenko shear factor for thin hollow circle
    delta_euler = (f_bend * length**3) / (3.0 * al.E_mpa * I_mm4)
    delta_shear = (f_bend * length) / (kappa * G_mpa * A_mm2)
    delta_analytical = delta_euler + delta_shear
    sigma_analytical = (f_bend * length * r_out) / I_mm4
    p_cr_analytical = (math.pi**2 * al.E_mpa * I_mm4) / (4.0 * length**2)
    lambda_analytical = p_cr_analytical / f_buckle_ref

    outer_cyl = b3d.Cylinder(
        radius=r_out,
        height=length,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    inner_cyl = b3d.Cylinder(
        radius=r_in,
        height=length,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    tube = outer_cyl - inner_cyl

    geom_report = check_brep_shape(tube, part_name="cantilever_tube", material=al)
    step_path = out_dir / "cantilever_tube.step"
    b3d.export_step(tube, str(step_path))

    # Mesh via GPL-isolated subprocess worker (using pure JSON SurfaceRules)
    mesh = mesh_step_assembly_isolated(
        volumes=[VolumeSpec(name="AL_TUBE", step_path=step_path, material_key="AL_6061_T6")],
        surface_rules=[
            SurfaceRule(name="BASE_FIXED", axis="z", coord_mm=0.0, coord_tol_mm=0.05),
            SurfaceRule(name="TIP_LOAD", axis="z", coord_mm=length, coord_tol_mm=0.05),
        ],
        global_size_mm=6.5,
        min_size_mm=2.0,
        element_order=2,
        work_dir=out_dir / "mesh_worker",
        timeout_sec=profile.solver_timeout_sec,
    )

    static_res = solve_static(
        work_dir=out_dir / "static",
        job_name="cantilever_bend",
        mesh=mesh,
        materials=materials,
        bcs=[BoundaryCondition(node_set="BASE_FIXED", dof_start=1, dof_end=3, value=0.0)],
        loads=[DistributedForceLoad(node_set="TIP_LOAD", fx=f_bend, fy=0.0, fz=0.0)],
        num_threads=profile.ccx_threads,
        timeout_sec=profile.solver_timeout_sec,
    )

    buckle_res = solve_buckling(
        work_dir=out_dir / "buckle",
        job_name="cantilever_buckle",
        mesh=mesh,
        materials=materials,
        bcs=[BoundaryCondition(node_set="BASE_FIXED", dof_start=1, dof_end=3, value=0.0)],
        loads=[DistributedForceLoad(node_set="TIP_LOAD", fx=0.0, fy=0.0, fz=-f_buckle_ref)],
        num_modes=3,
        num_threads=profile.ccx_threads,
        timeout_sec=profile.solver_timeout_sec,
    )

    disp_err_pct = abs(static_res.max_disp_mm - delta_analytical) / delta_analytical * 100.0
    buck_err_pct = abs(buckle_res.first_buckling_factor - lambda_analytical) / lambda_analytical * 100.0
    fea_p995 = static_res.region_metrics["AL_TUBE"].p995_von_mises_mpa

    if render_visuals:
        render_static_stress(
            mesh,
            static_res,
            out_dir / "cantilever_bending_vm.png",
            warp_scale=3.0,
            title="Analytical Cantilever Bending (200N, C3D10)",
        )
        render_buckling_mode(
            mesh,
            buckle_res,
            out_dir / "cantilever_buckling_mode1.png",
            warp_scale=30.0,
            title="Analytical Euler Buckling Mode 1 (C3D10)",
        )

    passed = geom_report.passed and disp_err_pct < 5.0 and buck_err_pct < 5.0
    report = AnalyticalCantileverReport(
        od_mm=od,
        wall_mm=wall,
        length_mm=length,
        force_bending_n=f_bend,
        force_buckling_ref_n=f_buckle_ref,
        analytical_tip_disp_mm=round(delta_analytical, 4),
        fea_tip_disp_mm=round(static_res.max_disp_mm, 4),
        disp_error_pct=round(disp_err_pct, 3),
        analytical_root_stress_mpa=round(sigma_analytical, 2),
        fea_p995_stress_mpa=round(fea_p995, 2),
        analytical_buckling_factor=round(lambda_analytical, 3),
        fea_buckling_factor=round(buckle_res.first_buckling_factor, 3),
        buckling_error_pct=round(buck_err_pct, 3),
        geometry_passed=geom_report.passed,
        passed=passed,
    )
    (out_dir / "benchmark_report.json").write_text(
        json.dumps(asdict(report), indent=2), encoding="utf-8"
    )
    return report
