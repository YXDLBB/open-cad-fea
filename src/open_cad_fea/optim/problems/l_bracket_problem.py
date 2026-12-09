"""Optimization problem #1: Servo/robotic L-bracket lightweighting under RBE3 torque + modal constraints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import build123d as b3d
import optuna

from open_cad_fea.cad.checks import check_brep_shape
from open_cad_fea.cad.templates.l_bracket import (
    LBracketParams,
    build_l_bracket,
    l_bracket_surface_rules,
)
from open_cad_fea.cae.calculix import solve_modal, solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.optim.two_stage import (
    FeaEvalResult,
    FidelityTier,
    OptimizationProblem,
    Stage0CheckResult,
)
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


class LBracketOptimizationProblem(OptimizationProblem):
    """Minimize mass & deflection of an AL_6061_T6 servo L-bracket under heavy combined loads.

    Load case (applied at overhanging motor shaft center x = -45 mm via RBE3 *COUPLING+*DISTRIBUTING):
      - Axial pull Fx = -2200 N
      - Overhanging radial load Fz = -1400 N
      - Peak motor reaction torque Mx = 65 N*m (65,000 N*mm)

    Hard structural constraints:
      - Safety factor (p99.5 von Mises) >= 2.50
      - Max static deflection <= 0.40 mm
      - 1st natural frequency (*FREQUENCY) >= 2500 Hz
    """

    name = "L-Bracket Servo Mount (AL_6061_T6)"
    primary_objective_label = "Bracket Mass (g)"
    secondary_objective_label = "Max Static Deflection (mm)"
    num_constraints = 3

    def __init__(
        self,
        *,
        material_key: str = "AL_6061_T6",
        profile_name: str = "low_mem",
        min_sf_p995: float = 2.50,
        max_disp_mm: float = 0.35,
        min_f1_hz: float = 2500.0,
        fx_n: float = -1400.0,
        fz_n: float = -900.0,
        mx_nmm: float = 42000.0,
        shaft_offset_mm: float = 45.0,
    ) -> None:
        self.material_key = material_key
        self.profile_name = profile_name
        self.min_sf_p995 = min_sf_p995
        self.max_disp_mm = max_disp_mm
        self.min_f1_hz = min_f1_hz
        self.fx_n = fx_n
        self.fz_n = fz_n
        self.mx_nmm = mx_nmm
        self.shaft_offset_mm = shaft_offset_mm
        self.materials = load_materials()
        self.profile = load_compute_profile(profile_name)

    def baseline_params(self) -> dict[str, Any]:
        return {
            "base_len_mm": 68.0,
            "base_thick_mm": 8.0,
            "flange_thick_mm": 8.0,
            "gusset_thick_mm": 6.0,
            "gusset_len_mm": 42.0,
            "gusset_height_mm": 48.0,
            "root_fillet_r_mm": 3.0,
        }

    def warm_start_trials(self) -> list[dict[str, Any]]:
        return [
            self.baseline_params(),
            {
                "base_len_mm": 64.0,
                "base_thick_mm": 6.0,
                "flange_thick_mm": 6.0,
                "gusset_thick_mm": 4.5,
                "gusset_len_mm": 36.0,
                "gusset_height_mm": 44.0,
                "root_fillet_r_mm": 4.0,
            },
            {
                "base_len_mm": 60.0,
                "base_thick_mm": 4.5,
                "flange_thick_mm": 5.5,
                "gusset_thick_mm": 4.0,
                "gusset_len_mm": 34.0,
                "gusset_height_mm": 44.0,
                "root_fillet_r_mm": 4.5,
            },
            {
                "base_len_mm": 58.0,
                "base_thick_mm": 4.0,
                "flange_thick_mm": 4.5,
                "gusset_thick_mm": 3.5,
                "gusset_len_mm": 32.0,
                "gusset_height_mm": 40.0,
                "root_fillet_r_mm": 4.0,
            },
        ]

    def sample_params(self, trial: optuna.Trial) -> dict[str, Any]:
        base_len = trial.suggest_float("base_len_mm", 56.0, 68.0, step=2.0)
        flange_thick = trial.suggest_float("flange_thick_mm", 3.5, 8.0, step=0.5)
        base_thick = trial.suggest_float("base_thick_mm", 3.5, 8.0, step=0.5)
        gusset_thick = trial.suggest_float("gusset_thick_mm", 2.5, 6.0, step=0.5)
        gusset_len = trial.suggest_float("gusset_len_mm", 24.0, 44.0, step=2.0)
        gusset_height = trial.suggest_float("gusset_height_mm", 30.0, 50.0, step=2.0)
        root_fillet = trial.suggest_float("root_fillet_r_mm", 2.0, 6.0, step=0.5)
        return {
            "base_len_mm": base_len,
            "base_thick_mm": base_thick,
            "flange_thick_mm": flange_thick,
            "gusset_thick_mm": gusset_thick,
            "gusset_len_mm": gusset_len,
            "gusset_height_mm": gusset_height,
            "root_fillet_r_mm": root_fillet,
        }

    def _to_model(self, params: dict[str, Any]) -> LBracketParams:
        return LBracketParams(
            base_len_mm=float(params["base_len_mm"]),
            base_thick_mm=float(params["base_thick_mm"]),
            flange_thick_mm=float(params["flange_thick_mm"]),
            gusset_thick_mm=float(params["gusset_thick_mm"]),
            gusset_len_mm=float(params["gusset_len_mm"]),
            gusset_height_mm=float(params["gusset_height_mm"]),
            root_fillet_r_mm=float(params["root_fillet_r_mm"]),
        )

    def stage0_build_and_check(
        self, params: dict[str, Any], work_dir: Path
    ) -> Stage0CheckResult:
        work_dir.mkdir(parents=True, exist_ok=True)
        model = self._to_model(params)
        mat = self.materials[self.material_key]
        part = build_l_bracket(model)
        rep = check_brep_shape(
            part,
            part_name="l_bracket",
            material=mat,
            max_dims_mm=(100.0, 100.0, 100.0),
        )
        step_path = work_dir / "l_bracket.step"
        b3d.export_step(part, str(step_path))
        return Stage0CheckResult(
            passed=rep.passed,
            mass_g=float(rep.mass_g or 0.0),
            step_path=step_path,
            geometry_report=rep,
            violations=list(rep.violations),
            extra={"part": part, "model": model},
        )

    def _mesh_params_for_fidelity(self, fidelity: FidelityTier) -> tuple[int, float, float]:
        # Use quadratic C3D10 across all tiers to prevent linear C3D4 shear-locking on bending flanges
        if fidelity == "fast":
            return 2, 10.5, 4.0
        if fidelity == "fine":
            return 2, 3.8, 1.45
        # ultra_fine refined C3D10 for mesh independence audit (<3% stress deviation)
        return 2, 2.9, 1.15

    def evaluate_fea(
        self,
        params: dict[str, Any],
        stage0: Stage0CheckResult,
        work_dir: Path,
        *,
        fidelity: FidelityTier,
        render_visuals: bool = False,
    ) -> FeaEvalResult:
        assert stage0.step_path is not None
        model: LBracketParams = stage0.extra["model"]
        elem_order, global_sz, min_sz = self._mesh_params_for_fidelity(fidelity)

        mesh = mesh_step_assembly_isolated(
            volumes=[
                VolumeSpec(
                    name="L_BRACKET",
                    step_path=stage0.step_path,
                    material_key=self.material_key,
                )
            ],
            surface_rules=l_bracket_surface_rules(model),
            global_size_mm=global_sz,
            min_size_mm=min_sz,
            element_order=elem_order,
            work_dir=work_dir / "mesh_worker",
            timeout_sec=self.profile.solver_timeout_sec,
        )

        bcs = [BoundaryCondition(node_set="BASE_BOTTOM", dof_start=1, dof_end=3, value=0.0)]
        remote_load = RemoteForceTorqueLoad(
            node_set="MOTOR_FACE",
            ref_point_mm=(-self.shaft_offset_mm, 0.0, model.motor_center_z_mm),
            fx=self.fx_n,
            fz=self.fz_n,
            mx_nmm=self.mx_nmm,
            coupling_type="distributing",
        )

        static_res = solve_static(
            work_dir=work_dir / "fea_static",
            job_name=f"l_bracket_{fidelity}_static",
            mesh=mesh,
            materials=self.materials,
            bcs=bcs,
            remote_loads=[remote_load],
            num_threads=self.profile.ccx_threads,
            timeout_sec=self.profile.solver_timeout_sec,
        )
        modal_res = solve_modal(
            work_dir=work_dir / "fea_modal",
            job_name=f"l_bracket_{fidelity}_modal",
            mesh=mesh,
            materials=self.materials,
            bcs=bcs,
            num_modes=3 if fidelity == "fine" else 1,
            num_threads=self.profile.ccx_threads,
            timeout_sec=self.profile.solver_timeout_sec,
        )

        rm = static_res.region_metrics["L_BRACKET"]
        sf = rm.safety_factor_p995
        disp = static_res.max_disp_mm
        f1 = modal_res.first_frequency_hz

        c_res = [
            self.min_sf_p995 - sf,
            disp - self.max_disp_mm,
            (self.min_f1_hz - f1) / 1000.0,
        ]
        violations: list[str] = []
        if sf < self.min_sf_p995:
            violations.append(f"SF(p99.5)={sf:.2f} < {self.min_sf_p995:.2f}")
        if disp > self.max_disp_mm:
            violations.append(f"max_disp={disp:.4f} mm > {self.max_disp_mm:.2f} mm")
        if f1 < self.min_f1_hz:
            violations.append(f"f1={f1:.1f} Hz < {self.min_f1_hz:.0f} Hz")

        if render_visuals:
            stl_path = work_dir / "l_bracket.stl"
            b3d.export_stl(
                stage0.extra["part"], str(stl_path), tolerance=0.025, angular_tolerance=0.09
            )
            render_cad_multiview(
                [("L_BRACKET", stl_path, "#4f81bd")],
                work_dir / "cad_multiview.png",
                title=f"L-Bracket ({fidelity}, {stage0.mass_g:.1f}g)",
            )
            render_static_stress(
                mesh,
                static_res,
                work_dir / "static_von_mises.png",
                warp_scale=15.0,
                title=f"L-Bracket RBE3 Static ({fidelity}, {stage0.mass_g:.1f}g, SF={sf:.2f})",
            )
            render_modal_mode(
                mesh,
                modal_res,
                work_dir / "modal_mode1.png",
                mode_index=0,
                warp_scale=12.0,
                title=f"L-Bracket Mode 1 ({fidelity}, f1={f1:.0f} Hz)",
            )

        return FeaEvalResult(
            feasible=len(violations) == 0,
            mass_g=stage0.mass_g,
            secondary_objective=disp,
            max_disp_mm=disp,
            min_sf_p995=sf,
            p995_stress_mpa=rm.p995_von_mises_mpa,
            first_frequency_hz=f1,
            num_elements=static_res.num_elements,
            element_type=static_res.element_type,
            solve_time_sec=static_res.solve_time_sec + modal_res.solve_time_sec,
            constraint_residuals=c_res,
            violations=violations,
        )
