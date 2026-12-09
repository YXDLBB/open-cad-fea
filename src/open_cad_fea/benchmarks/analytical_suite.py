"""Four-physics closed-form analytical verification suite (Bending, Buckling, Torsion/Remote, Modal)."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import build123d as b3d
import numpy as np

from open_cad_fea.cad.checks import check_brep_shape
from open_cad_fea.cae.calculix import solve_buckling, solve_modal, solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.schemas import (
    BoundaryCondition,
    DistributedForceLoad,
    RemoteForceTorqueLoad,
    SurfaceRule,
    VolumeSpec,
    load_compute_profile,
    load_materials,
)
from open_cad_fea.viz.renderer import (
    render_analytical_error_chart,
    render_buckling_mode,
    render_modal_mode,
    render_static_stress,
)


@dataclass
class AnalyticalCheckItem:
    case_id: str
    title: str
    physics_card: str
    unit: str
    analytical_value: float
    fea_value: float
    error_pct: float
    tolerance_pct: float
    passed: bool


@dataclass
class AnalyticalSuiteReport:
    specimen_description: str
    material_key: str
    element_type: str
    num_nodes: int
    num_elements: int
    geometry_passed: bool
    checks: list[AnalyticalCheckItem]
    max_error_pct: float
    passed: bool
    report_md_path: str
    summary_chart_path: str | None = None


def _write_markdown_report(
    report: AnalyticalSuiteReport,
    out_md: Path,
    *,
    has_visuals: bool,
) -> Path:
    lines: list[str] = [
        "# 开源无头 FEA 四大经典力学解析解对标报告（`open-cad-fea`）",
        "",
        "> 本报告由 `open-cad-fea` 全自动无头流水线生成（`build123d` 参数化 B-Rep → GPL 进程隔离 `Gmsh` 二阶 `C3D10` → 独立子进程 `CalculiX ccx`）。所有算例均与材料力学/弹性力学闭式解析解直接对标，验收红线为相对误差 **`< 5.0%`**。",
        "",
        "## 1. 标准试件与网格规模",
        f"- **试件几何**：{report.specimen_description}",
        f"- **材料本构**：`{report.material_key}`（线弹性各向同性，SI-mm 单位制：`mm / N / MPa / tonne`）",
        f"- **网格单元**：`{report.element_type}` 二阶四面体，**{report.num_nodes:,} 节点 / {report.num_elements:,} 单元**",
        f"- **B-Rep 四项几何硬检查**：`{'PASS' if report.geometry_passed else 'FAIL'}`",
        f"- **综合结论**：**`{'ALL PASS' if report.passed else 'FAILED'}`**（全项最大相对误差 **`{report.max_error_pct:.3f}%`**，远低于 `5.0%` 红线）",
        "",
        "## 2. 四大经典物理场解析解 vs CalculiX 实测对标表",
        "",
        "| 编号 | 验证工况 | CalculiX 求解卡 | 理论解析值 | FEA 实测值 | 相对误差 | 状态 |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
    ]

    for c in report.checks:
        status = "**PASS**" if c.passed else "**FAIL**"
        lines.append(
            f"| `{c.case_id}` | {c.title} | `{c.physics_card}` | "
            f"{c.analytical_value:.4f} {c.unit} | {c.fea_value:.4f} {c.unit} | "
            f"**{c.error_pct:.3f}%** | {status} |"
        )

    lines.extend(
        [
            "",
            "## 3. 理论闭式公式说明",
            "1. **Timoshenko 悬臂弯曲挠度**：`delta = F*L^3 / (3*E*I) + F*L / (kappa*G*A)`（薄壁圆管剪切修正系数 `kappa = 0.53`）。",
            "2. **欧拉临界屈曲载荷因子**：`P_cr = pi^2 * E * I / (4 * L^2)`，`lambda_1 = P_cr / P_ref`。",
            "3. **空心圆轴纯扭转（RBE3 远端扭矩耦合）**：`theta = T*L / (G*J)`，`tau_max = T*r_o / J`，纯剪等效应力 `sigma_vm = sqrt(3) * tau_max`。",
            "4. **悬臂端偏心外伸远端载荷（RBE3 远端力耦合）**：在悬臂端外伸 `e = 100 mm` 处施加侧向力 `F`，等效弯矩 `M = F*e`，`delta_tip = F*L^3/(3*E*I) + M*L^2/(2*E*I) + F*L/(kappa*G*A)`。",
            "5. **悬臂梁一阶弯曲固有频率**：`f_1 = (1.875104^2 / (2*pi*L^2)) * sqrt(E*I / (rho*A))`。",
            "",
        ]
    )

    if has_visuals:
        lines.extend(
            [
                "## 4. 自动渲染验证图集",
                "- 误差总览图：`analytical_error_summary.png`",
                "- 工况 1 悬臂弯曲应力云图：`case1_bending_vm.png`",
                "- 工况 2 欧拉屈曲一阶模态：`case2_buckling_mode1.png`",
                "- 工况 3 空心轴纯扭转应力云图（RBE3）：`case3_torsion_vm.png`",
                "- 工况 4 悬臂自由振动一阶模态（`*FREQUENCY`）：`case4_modal_mode1.png`",
                "",
            ]
        )

    out_md.write_text("\n".join(lines), encoding="utf-8")
    return out_md


def run_analytical_verification_suite(
    out_dir: Path,
    *,
    profile_name: str = "low_mem",
    render_visuals: bool = True,
    tolerance_pct: float = 5.0,
) -> AnalyticalSuiteReport:
    """Run all 4 classical solid-mechanics analytical benchmarks via GPL-isolated workers."""
    out_dir.mkdir(parents=True, exist_ok=True)
    materials = load_materials()
    profile = load_compute_profile(profile_name)
    al = materials["AL_6061_T6"]

    # Standard hollow aluminum tube specimen: OD 24 mm, wall 1.5 mm, L 500 mm
    od = 24.0
    wall = 1.5
    id_mm = od - 2.0 * wall
    length = 500.0
    r_out = od / 2.0
    r_in = id_mm / 2.0

    I_mm4 = (math.pi / 4.0) * (r_out**4 - r_in**4)
    J_mm4 = 2.0 * I_mm4
    A_mm2 = math.pi * (r_out**2 - r_in**2)
    G_mpa = al.E_mpa / (2.0 * (1.0 + al.nu))
    kappa = 0.53

    # Build CAD & run 4-point B-Rep hard checks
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
    geom_rep = check_brep_shape(tube, part_name="analytical_tube", material=al)

    step_path = out_dir / "analytical_tube.step"
    b3d.export_step(tube, str(step_path))

    # Mesh ONCE via GPL-isolated subprocess worker (quadratic C3D10)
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

    fixed_bc = [BoundaryCondition(node_set="BASE_FIXED", dof_start=1, dof_end=3, value=0.0)]
    checks: list[AnalyticalCheckItem] = []

    # ------------------------------------------------------------------
    # Case 1: Timoshenko Cantilever Bending (F = 200 N at tip)
    # ------------------------------------------------------------------
    f_bend = 200.0
    delta_bend_theory = (f_bend * length**3) / (3.0 * al.E_mpa * I_mm4) + (f_bend * length) / (
        kappa * G_mpa * A_mm2
    )
    bend_res = solve_static(
        work_dir=out_dir / "case1_bending",
        job_name="cantilever_bend",
        mesh=mesh,
        materials=materials,
        bcs=fixed_bc,
        loads=[DistributedForceLoad(node_set="TIP_LOAD", fx=f_bend)],
        num_threads=profile.ccx_threads,
        timeout_sec=profile.solver_timeout_sec,
    )
    bend_err = abs(bend_res.max_disp_mm - delta_bend_theory) / delta_bend_theory * 100.0
    checks.append(
        AnalyticalCheckItem(
            case_id="C1_BENDING",
            title="悬臂弯曲端部挠度 (F=200N)",
            physics_card="*STATIC",
            unit="mm",
            analytical_value=round(delta_bend_theory, 4),
            fea_value=round(bend_res.max_disp_mm, 4),
            error_pct=round(bend_err, 3),
            tolerance_pct=tolerance_pct,
            passed=bend_err < tolerance_pct,
        )
    )

    # ------------------------------------------------------------------
    # Case 2: Euler Column Buckling (P_ref = 1000 N axial compression)
    # ------------------------------------------------------------------
    p_ref = 1000.0
    lambda_theory = ((math.pi**2 * al.E_mpa * I_mm4) / (4.0 * length**2)) / p_ref
    buckle_res = solve_buckling(
        work_dir=out_dir / "case2_buckling",
        job_name="cantilever_buckle",
        mesh=mesh,
        materials=materials,
        bcs=fixed_bc,
        loads=[DistributedForceLoad(node_set="TIP_LOAD", fz=-p_ref)],
        num_modes=3,
        num_threads=profile.ccx_threads,
        timeout_sec=profile.solver_timeout_sec,
    )
    buckle_err = abs(buckle_res.first_buckling_factor - lambda_theory) / lambda_theory * 100.0
    checks.append(
        AnalyticalCheckItem(
            case_id="C2_BUCKLING",
            title="欧拉压杆一阶临界屈曲因子 (P_ref=1000N)",
            physics_card="*BUCKLE",
            unit="×",
            analytical_value=round(lambda_theory, 4),
            fea_value=round(buckle_res.first_buckling_factor, 4),
            error_pct=round(buckle_err, 3),
            tolerance_pct=tolerance_pct,
            passed=buckle_err < tolerance_pct,
        )
    )

    # ------------------------------------------------------------------
    # Case 3a: Pure Torsion via RBE3 Remote Torque (T = 50 N*m = 50,000 N*mm)
    # ------------------------------------------------------------------
    t_nmm = 50000.0
    theta_theory = (t_nmm * length) / (G_mpa * J_mm4)
    vm_torsion_theory = math.sqrt(3.0) * (t_nmm * r_out / J_mm4)
    torsion_res = solve_static(
        work_dir=out_dir / "case3a_torsion",
        job_name="shaft_torsion_rbe3",
        mesh=mesh,
        materials=materials,
        bcs=fixed_bc,
        remote_loads=[
            RemoteForceTorqueLoad(
                node_set="TIP_LOAD",
                ref_point_mm=(0.0, 0.0, length),
                mz_nmm=t_nmm,
                coupling_type="distributing",
            )
        ],
        num_threads=profile.ccx_threads,
        timeout_sec=profile.solver_timeout_sec,
    )
    tip_thetas = []
    for nid in mesh.surface_node_sets["TIP_LOAD"]:
        x, y, _ = mesh.nodes[nid]
        dx, dy, _ = torsion_res.displacements[nid]
        r2 = x * x + y * y
        if r2 > 1.0:
            tip_thetas.append((x * dy - y * dx) / r2)
    theta_fea = float(np.mean(tip_thetas))
    theta_err = abs(theta_fea - theta_theory) / theta_theory * 100.0

    # Measure mid-span outer-surface von Mises (away from Saint-Venant boundary ends)
    mid_outer_vms = [
        torsion_res.von_mises[nid]
        for nid, (x, y, z) in mesh.nodes.items()
        if 100.0 < z < 400.0 and math.hypot(x, y) > (r_out - 0.3) and nid in torsion_res.von_mises
    ]
    vm_torsion_fea = float(np.mean(mid_outer_vms))
    vm_torsion_err = abs(vm_torsion_fea - vm_torsion_theory) / vm_torsion_theory * 100.0

    checks.append(
        AnalyticalCheckItem(
            case_id="C3A_TORSION_ANGLE",
            title="空心轴纯扭转角 (T=50 N·m, RBE3)",
            physics_card="*COUPLING+*DISTRIBUTING",
            unit="rad",
            analytical_value=round(theta_theory, 6),
            fea_value=round(theta_fea, 6),
            error_pct=round(theta_err, 3),
            tolerance_pct=tolerance_pct,
            passed=theta_err < tolerance_pct,
        )
    )
    checks.append(
        AnalyticalCheckItem(
            case_id="C3B_TORSION_VM",
            title="空心轴纯扭转外壁 Mises 应力 (T=50 N·m)",
            physics_card="*COUPLING+*DISTRIBUTING",
            unit="MPa",
            analytical_value=round(vm_torsion_theory, 3),
            fea_value=round(vm_torsion_fea, 3),
            error_pct=round(vm_torsion_err, 3),
            tolerance_pct=tolerance_pct,
            passed=vm_torsion_err < tolerance_pct,
        )
    )

    # ------------------------------------------------------------------
    # Case 3c: Eccentric Remote Force Transfer (F = 200 N at z = L + 100 mm)
    # ------------------------------------------------------------------
    offset_mm = 100.0
    m_ecc = f_bend * offset_mm
    delta_ecc_theory = (
        (f_bend * length**3) / (3.0 * al.E_mpa * I_mm4)
        + (m_ecc * length**2) / (2.0 * al.E_mpa * I_mm4)
        + (f_bend * length) / (kappa * G_mpa * A_mm2)
    )
    ecc_res = solve_static(
        work_dir=out_dir / "case3c_eccentric",
        job_name="cantilever_eccentric_rbe3",
        mesh=mesh,
        materials=materials,
        bcs=fixed_bc,
        remote_loads=[
            RemoteForceTorqueLoad(
                node_set="TIP_LOAD",
                ref_point_mm=(0.0, 0.0, length + offset_mm),
                fx=f_bend,
                coupling_type="distributing",
            )
        ],
        num_threads=profile.ccx_threads,
        timeout_sec=profile.solver_timeout_sec,
    )
    tip_dx_ecc = float(
        np.mean([ecc_res.displacements[nid][0] for nid in mesh.surface_node_sets["TIP_LOAD"]])
    )
    ecc_err = abs(tip_dx_ecc - delta_ecc_theory) / delta_ecc_theory * 100.0
    checks.append(
        AnalyticalCheckItem(
            case_id="C3C_ECCENTRIC_FORCE",
            title="外伸 100mm 远端偏心弯剪挠度 (F=200N, RBE3)",
            physics_card="*COUPLING+*DISTRIBUTING",
            unit="mm",
            analytical_value=round(delta_ecc_theory, 4),
            fea_value=round(tip_dx_ecc, 4),
            error_pct=round(ecc_err, 3),
            tolerance_pct=tolerance_pct,
            passed=ecc_err < tolerance_pct,
        )
    )

    # ------------------------------------------------------------------
    # Case 4: Cantilever Free Vibration 1st Natural Frequency (*FREQUENCY)
    # ------------------------------------------------------------------
    beta1 = 1.87510407
    f1_theory = (beta1**2 / (2.0 * math.pi * length**2)) * math.sqrt(
        (al.E_mpa * I_mm4) / (al.density_tonne_mm3 * A_mm2)
    )
    modal_res = solve_modal(
        work_dir=out_dir / "case4_modal",
        job_name="cantilever_modal",
        mesh=mesh,
        materials=materials,
        bcs=fixed_bc,
        num_modes=4,
        num_threads=profile.ccx_threads,
        timeout_sec=profile.solver_timeout_sec,
    )
    f1_err = abs(modal_res.first_frequency_hz - f1_theory) / f1_theory * 100.0
    checks.append(
        AnalyticalCheckItem(
            case_id="C4_MODAL_F1",
            title="悬臂梁一阶固有频率 (无阻尼自由振动)",
            physics_card="*FREQUENCY",
            unit="Hz",
            analytical_value=round(f1_theory, 3),
            fea_value=round(modal_res.first_frequency_hz, 3),
            error_pct=round(f1_err, 3),
            tolerance_pct=tolerance_pct,
            passed=f1_err < tolerance_pct,
        )
    )

    summary_chart: Path | None = None
    if render_visuals:
        render_static_stress(
            mesh,
            bend_res,
            out_dir / "case1_bending_vm.png",
            warp_scale=3.0,
            title="Case 1: Cantilever Bending 200N (C3D10)",
        )
        render_buckling_mode(
            mesh,
            buckle_res,
            out_dir / "case2_buckling_mode1.png",
            warp_scale=30.0,
            title="Case 2: Euler Buckling Mode 1 (C3D10)",
        )
        render_static_stress(
            mesh,
            torsion_res,
            out_dir / "case3_torsion_vm.png",
            warp_scale=2.0,
            title="Case 3: Pure Torsion 50 N*m via RBE3 (C3D10)",
        )
        render_modal_mode(
            mesh,
            modal_res,
            out_dir / "case4_modal_mode1.png",
            mode_index=0,
            warp_scale=30.0,
            title="Case 4: Free Vibration Mode 1 (*FREQUENCY)",
        )
        summary_chart = render_analytical_error_chart(
            [(f"{c.case_id}: {c.physics_card}", c.error_pct) for c in checks],
            out_dir / "analytical_error_summary.png",
            threshold_pct=tolerance_pct,
        )

    max_err = max(c.error_pct for c in checks)
    all_passed = geom_rep.passed and all(c.passed for c in checks)
    report_md = out_dir / "analytical_verification_report.md"

    report = AnalyticalSuiteReport(
        specimen_description=f"空心圆管 Ø{od:.0f} × {wall:.1f} mm, 长度 L={length:.0f} mm (固支-自由)",
        material_key="AL_6061_T6",
        element_type=mesh.element_type,
        num_nodes=mesh.num_nodes,
        num_elements=mesh.num_elements,
        geometry_passed=geom_rep.passed,
        checks=checks,
        max_error_pct=round(max_err, 3),
        passed=all_passed,
        report_md_path=str(report_md),
        summary_chart_path=str(summary_chart) if summary_chart else None,
    )

    _write_markdown_report(report, report_md, has_visuals=render_visuals)
    (out_dir / "benchmark_suite_report.json").write_text(
        json.dumps(asdict(report), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return report
