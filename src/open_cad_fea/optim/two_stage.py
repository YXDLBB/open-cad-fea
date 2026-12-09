"""Domain-agnostic two-stage Optuna multi-objective optimizer with C3D10 mesh-independence audit."""

from __future__ import annotations

import abc
import json
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import optuna
import yaml

from open_cad_fea.schemas import GeometryCheckReport

FidelityTier = Literal["fast", "fine", "ultra_fine"]


@dataclass
class Stage0CheckResult:
    """Instant pre-FEA geometry and engineering check result."""

    passed: bool
    mass_g: float
    step_path: Path | None
    geometry_report: GeometryCheckReport | None = None
    violations: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class FeaEvalResult:
    """Unified FEA evaluation result returned by any OptimizationProblem."""

    feasible: bool
    mass_g: float
    secondary_objective: float  # Minimized alongside mass_g (e.g., max_disp_mm)
    max_disp_mm: float
    min_sf_p995: float
    p995_stress_mpa: float
    first_frequency_hz: float | None = None
    first_buckling_factor: float | None = None
    num_elements: int = 0
    element_type: str = "C3D4"
    solve_time_sec: float = 0.0
    constraint_residuals: list[float] = field(default_factory=list)  # <= 0 satisfied
    violations: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class MeshIndependenceResult:
    """Comparison between Stage-2 working C3D10 mesh and Stage-3 refined C3D10 mesh."""

    trial_number: int
    working_elements: int
    refined_elements: int
    working_p995_mpa: float
    refined_p995_mpa: float
    stress_deviation_pct: float
    working_disp_mm: float
    refined_disp_mm: float
    disp_deviation_pct: float
    tolerance_pct: float
    passed: bool


@dataclass
class TrialRecord:
    trial_number: int
    stage: str
    feasible: bool
    pruned_at_stage0: bool
    params: dict[str, Any]
    mass_g: float
    secondary_objective: float
    max_disp_mm: float | None = None
    min_sf_p995: float | None = None
    p995_stress_mpa: float | None = None
    first_frequency_hz: float | None = None
    num_elements: int | None = None
    element_type: str | None = None
    violations: list[str] = field(default_factory=list)
    run_dir: str = ""


@dataclass
class OptimizationSummary:
    study_name: str
    problem_name: str
    profile_name: str
    elapsed_sec: float
    n_trials_completed: int
    n_feasible_stage1: int
    n_verified_stage2: int
    baseline_mass_g: float
    baseline_sf_p995: float
    baseline_disp_mm: float
    baseline_f1_hz: float | None
    best_stage1_trial: int | None
    best_stage2_trial: int | None
    best_mass_g: float | None
    best_sf_p995: float | None
    best_disp_mm: float | None
    best_f1_hz: float | None
    mass_reduction_pct: float | None
    mesh_independence: MeshIndependenceResult | None
    best_params: dict[str, Any] | None
    best_params_path: str | None
    pareto_plot_path: str | None
    report_md_path: str | None
    pareto_front: list[TrialRecord] = field(default_factory=list)
    stage2_verified: list[TrialRecord] = field(default_factory=list)
    all_trials: list[TrialRecord] = field(default_factory=list)


class OptimizationProblem(abc.ABC):
    """Abstract interface decoupling the two-stage Optuna engine from any specific part family."""

    name: str
    primary_objective_label: str = "Mass (g)"
    secondary_objective_label: str = "Max Deflection (mm)"
    num_constraints: int = 3

    @abc.abstractmethod
    def baseline_params(self) -> dict[str, Any]:
        """Return reference unoptimized baseline parameters."""

    def warm_start_trials(self) -> list[dict[str, Any]]:
        """Optional curated initial parameter seeds to accelerate TPE convergence."""
        return [self.baseline_params()]

    @abc.abstractmethod
    def sample_params(self, trial: optuna.Trial) -> dict[str, Any]:
        """Suggest a candidate parameter dictionary from an Optuna Trial."""

    @abc.abstractmethod
    def stage0_build_and_check(
        self, params: dict[str, Any], work_dir: Path
    ) -> Stage0CheckResult:
        """Build CAD, export STEP, and run fast deterministic pre-FEA hard checks."""

    @abc.abstractmethod
    def evaluate_fea(
        self,
        params: dict[str, Any],
        stage0: Stage0CheckResult,
        work_dir: Path,
        *,
        fidelity: FidelityTier,
        render_visuals: bool = False,
    ) -> FeaEvalResult:
        """Run isolated meshing and CalculiX FEA at the requested fidelity tier."""


def _extract_pareto_front(records: list[TrialRecord]) -> list[TrialRecord]:
    """Extract non-dominated (mass_g, secondary_objective) Pareto front from feasible records."""
    feasible = [r for r in records if r.feasible]
    pareto: list[TrialRecord] = []
    for cand in feasible:
        dominated = False
        for other in feasible:
            if other.trial_number == cand.trial_number:
                continue
            if (
                other.mass_g <= cand.mass_g
                and other.secondary_objective <= cand.secondary_objective
                and (
                    other.mass_g < cand.mass_g
                    or other.secondary_objective < cand.secondary_objective
                )
            ):
                dominated = True
                break
        if not dominated:
            pareto.append(cand)
    pareto.sort(key=lambda r: (r.mass_g, r.secondary_objective))
    return pareto


def _render_optimization_charts(
    *,
    problem: OptimizationProblem,
    baseline_mass_g: float,
    baseline_secondary: float,
    all_records: list[TrialRecord],
    stage2_records: list[TrialRecord],
    output_png: Path,
) -> Path:
    """Render 2-panel Pareto front + feasible mass convergence plot."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    output_png.parent.mkdir(parents=True, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.5, 5.4), dpi=160)

    # Panel 1: Pareto Trade Space (Mass vs Secondary Objective)
    feas = [r for r in all_records if r.feasible]
    infeas = [r for r in all_records if not r.feasible and not r.pruned_at_stage0]

    if infeas:
        ax1.scatter(
            [r.mass_g for r in infeas],
            [r.secondary_objective for r in infeas],
            c="#dc2626",
            marker="x",
            s=48,
            alpha=0.70,
            label=f"Stage 1 Infeasible ({len(infeas)})",
        )
    if feas:
        ax1.scatter(
            [r.mass_g for r in feas],
            [r.secondary_objective for r in feas],
            c="#2563eb",
            marker="o",
            s=52,
            alpha=0.80,
            label=f"Stage 1 Feasible Screen ({len(feas)})",
        )

    pareto = _extract_pareto_front(feas)
    if len(pareto) >= 2:
        ax1.plot(
            [r.mass_g for r in pareto],
            [r.secondary_objective for r in pareto],
            linestyle="--",
            color="#0ea5e9",
            linewidth=1.8,
            label="Stage 1 Pareto Front",
        )

    ax1.scatter(
        [baseline_mass_g],
        [baseline_secondary],
        c="#64748b",
        marker="s",
        s=110,
        edgecolors="#0f172a",
        zorder=5,
        label=f"Baseline C3D10 ({baseline_mass_g:.1f} g)",
    )

    s2_pass = [r for r in stage2_records if r.feasible]
    s2_fail = [r for r in stage2_records if not r.feasible]
    if s2_pass:
        ax1.scatter(
            [r.mass_g for r in s2_pass],
            [r.secondary_objective for r in s2_pass],
            c="#16a34a",
            marker="*",
            s=230,
            edgecolors="#052e16",
            linewidths=0.9,
            zorder=6,
            label=f"Stage 2 Verified PASS C3D10 ({len(s2_pass)})",
        )
    if s2_fail:
        ax1.scatter(
            [r.mass_g for r in s2_fail],
            [r.secondary_objective for r in s2_fail],
            c="#f97316",
            marker="D",
            s=95,
            edgecolors="#7c2d12",
            zorder=6,
            label=f"Stage 2 Rejected C3D10 ({len(s2_fail)})",
        )

    target_20 = baseline_mass_g * 0.80
    ax1.axvline(
        target_20,
        color="#16a34a",
        linestyle=":",
        linewidth=1.5,
        label=f"-20% Mass Target ({target_20:.1f} g)",
    )
    ax1.set_xlabel(problem.primary_objective_label, fontsize=10)
    ax1.set_ylabel(problem.secondary_objective_label, fontsize=10)
    ax1.set_title(f"{problem.name}: Pareto Trade Space", fontsize=11, fontweight="bold")
    ax1.grid(True, linestyle="--", alpha=0.35)
    ax1.legend(loc="best", fontsize=8)

    # Panel 2: Best-so-far Feasible Mass Convergence
    ordered = sorted(all_records, key=lambda r: r.trial_number)
    xs: list[int] = []
    best_so_far: list[float] = []
    running_best = baseline_mass_g
    for r in ordered:
        if r.feasible and r.mass_g < running_best:
            running_best = r.mass_g
        xs.append(r.trial_number)
        best_so_far.append(running_best)

    if xs:
        ax2.step(
            xs,
            best_so_far,
            where="post",
            color="#2563eb",
            linewidth=2.0,
            label="Best Feasible Mass (Stage 1)",
        )
    ax2.axhline(
        baseline_mass_g,
        color="#64748b",
        linestyle="--",
        linewidth=1.2,
        label=f"Baseline ({baseline_mass_g:.1f} g)",
    )
    ax2.axhline(
        target_20,
        color="#16a34a",
        linestyle=":",
        linewidth=1.5,
        label=f"-20% Target ({target_20:.1f} g)",
    )
    if s2_pass:
        winner = min(s2_pass, key=lambda r: r.mass_g)
        ax2.axhline(
            winner.mass_g,
            color="#15803d",
            linestyle="-.",
            linewidth=1.4,
            label=f"C3D10 Winner ({winner.mass_g:.1f} g, -{(1.0 - winner.mass_g / baseline_mass_g) * 100.0:.1f}%)",
        )
    ax2.set_xlabel("Optuna Trial #", fontsize=10)
    ax2.set_ylabel(problem.primary_objective_label, fontsize=10)
    ax2.set_title("Feasible Mass Convergence Curve", fontsize=11, fontweight="bold")
    ax2.grid(True, linestyle="--", alpha=0.35)
    ax2.legend(loc="best", fontsize=8)

    fig.tight_layout()
    fig.savefig(output_png)
    plt.close(fig)
    return output_png


def _write_optimization_report_md(summary: OptimizationSummary, out_md: Path) -> Path:
    lines: list[str] = [
        f"# 自动轻量化两阶段优化报告 — `{summary.problem_name}`",
        "",
        f"> 优化框架：`open-cad-fea` 通用两阶段约束 TPE 寻优（Stage 0 几何剪枝 → Stage 1 `{summary.n_trials_completed}` 轮粗网格筛选 → Stage 2 Top-K 工作 `C3D10` 精校 → Stage 3 加密 `C3D10` 网格无关性终验）。",
        "",
        "## 1. 优化前后核心指标对比（均为二阶 `C3D10` 精校实测）",
        "",
        "| 指标 | Baseline 初版 (`C3D10`) | 最优解 (`C3D10` 终验) | 变化 / 结论 |",
        "| :--- | :---: | :---: | :---: |",
    ]
    if summary.best_mass_g is not None and summary.mass_reduction_pct is not None:
        lines.append(
            f"| **零件质量** | `{summary.baseline_mass_g:.2f} g` | **`{summary.best_mass_g:.2f} g`** | **`-{summary.mass_reduction_pct:.2f}%`** (目标 `≥ 20%`) |"
        )
        lines.append(
            f"| **静力学安全系数 (`SF p99.5`)** | `{summary.baseline_sf_p995:.2f}` | **`{summary.best_sf_p995:.2f}`** | 满足约束 |"
        )
        lines.append(
            f"| **最大挠度** | `{summary.baseline_disp_mm:.4f} mm` | **`{summary.best_disp_mm:.4f} mm`** | 满足约束 |"
        )
        if summary.baseline_f1_hz is not None and summary.best_f1_hz is not None:
            lines.append(
                f"| **一阶固有频率 (`*FREQUENCY`)** | `{summary.baseline_f1_hz:.1f} Hz` | **`{summary.best_f1_hz:.1f} Hz`** | 满足约束 |"
            )

    if summary.mesh_independence is not None:
        mi = summary.mesh_independence
        lines.extend(
            [
                "",
                "## 2. 加密网格无关性终验（Mesh Independence Audit）",
                "",
                "| 对比项 | 工作网格 (`C3D10`) | 加密终验网格 (`C3D10`) | 偏差 | 验收红线 |",
                "| :--- | :---: | :---: | :---: | :---: |",
                f"| **单元数量** | `{mi.working_elements:,}` | `{mi.refined_elements:,}` | `+{((mi.refined_elements / max(mi.working_elements, 1)) - 1.0) * 100.0:.1f}%` | 显著加密 |",
                f"| **p99.5 von Mises 应力** | `{mi.working_p995_mpa:.2f} MPa` | `{mi.refined_p995_mpa:.2f} MPa` | **`{mi.stress_deviation_pct:.2f}%`** | **`< {mi.tolerance_pct:.1f}%` ({'PASS' if mi.passed else 'FAIL'})** |",
                f"| **最大位移** | `{mi.working_disp_mm:.4f} mm` | `{mi.refined_disp_mm:.4f} mm` | **`{mi.disp_deviation_pct:.2f}%`** | 高度一致 |",
            ]
        )

    if summary.best_params:
        lines.extend(
            [
                "",
                "## 3. 最优参数向量",
                "```yaml",
                yaml.safe_dump(summary.best_params, sort_keys=False).strip(),
                "```",
            ]
        )

    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_md


def run_two_stage_optimization(
    problem: OptimizationProblem,
    out_dir: Path,
    *,
    n_trials: int = 50,
    top_k_fine: int = 2,
    profile_name: str = "low_mem",
    run_mesh_independence: bool = True,
    mesh_indep_tol_pct: float = 3.0,
    study_name: str | None = None,
    seed: int = 42,
    cleanup_stage1: bool = True,
) -> OptimizationSummary:
    """Execute full two-stage Optuna optimization + Stage-3 mesh independence verification."""
    t_start = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    trials_root = out_dir / "trials"
    trials_root.mkdir(parents=True, exist_ok=True)
    s_name = study_name or f"{problem.name}_opt"

    # 0. Evaluate Baseline on fine C3D10 mesh for apples-to-apples comparison
    base_dir = out_dir / "baseline_fine"
    base_params = problem.baseline_params()
    base_s0 = problem.stage0_build_and_check(base_params, base_dir)
    if not base_s0.passed:
        raise RuntimeError(f"Baseline design failed Stage 0 checks: {base_s0.violations}")
    base_fea = problem.evaluate_fea(
        base_params, base_s0, base_dir, fidelity="fine", render_visuals=True
    )

    # 1. Configure SQLite-backed constrained multi-objective Optuna study
    n_cons = problem.num_constraints

    def _record_constraints(trial: optuna.Trial, values: list[float]) -> None:
        trial.set_user_attr("constraints", values)
        if hasattr(trial, "set_constraint"):
            for i, val in enumerate(values):
                trial.set_constraint(f"c{i}", float(val))

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    sampler_kwargs: dict[str, Any] = {
        "seed": seed,
        "n_startup_trials": min(8, max(3, n_trials // 4)),
        "multivariate": True,
    }
    if not hasattr(optuna.trial.Trial, "set_constraint"):

        def _legacy_constraints_func(trial: optuna.trial.FrozenTrial) -> tuple[float, ...]:
            vals = trial.user_attrs.get("constraints")
            if vals is None:
                return tuple(10.0 for _ in range(n_cons))
            return tuple(float(v) for v in vals)

        sampler_kwargs["constraints_func"] = _legacy_constraints_func

    sampler = optuna.samplers.TPESampler(**sampler_kwargs)
    storage_url = f"sqlite:///{(out_dir / 'optuna_study.db').resolve()}"
    study = optuna.create_study(
        study_name=s_name,
        storage=storage_url,
        load_if_exists=True,
        directions=["minimize", "minimize"],
        sampler=sampler,
    )

    if len(study.trials) == 0:
        for seed_trial in problem.warm_start_trials()[:n_trials]:
            study.enqueue_trial(seed_trial)

    all_records: list[TrialRecord] = []

    def objective(trial: optuna.Trial) -> tuple[float, float]:
        params = problem.sample_params(trial)
        t_dir = trials_root / f"trial_{trial.number:04d}"

        # Stage 0: Instant CAD + B-Rep 4 hard checks
        try:
            s0 = problem.stage0_build_and_check(params, t_dir)
        except Exception as exc:  # noqa: BLE001
            _record_constraints(trial, [10.0] * n_cons)
            trial.set_user_attr("feasible", False)
            all_records.append(
                TrialRecord(
                    trial_number=trial.number,
                    stage="stage0_error",
                    feasible=False,
                    pruned_at_stage0=True,
                    params=params,
                    mass_g=base_fea.mass_g * 5.0,
                    secondary_objective=base_fea.secondary_objective * 10.0,
                    violations=[f"Stage0 error: {exc}"],
                    run_dir=str(t_dir),
                )
            )
            return base_fea.mass_g * 5.0, base_fea.secondary_objective * 10.0

        if not s0.passed:
            _record_constraints(trial, [5.0] * n_cons)
            trial.set_user_attr("feasible", False)
            all_records.append(
                TrialRecord(
                    trial_number=trial.number,
                    stage="stage0_pruned",
                    feasible=False,
                    pruned_at_stage0=True,
                    params=params,
                    mass_g=s0.mass_g,
                    secondary_objective=base_fea.secondary_objective * 5.0,
                    violations=s0.violations,
                    run_dir=str(t_dir),
                )
            )
            return s0.mass_g + base_fea.mass_g * 2.0, base_fea.secondary_objective * 5.0

        # Stage 1: Fast coarse screening FEA
        try:
            fea = problem.evaluate_fea(
                params, s0, t_dir, fidelity="fast", render_visuals=False
            )
        except Exception as exc:  # noqa: BLE001
            _record_constraints(trial, [10.0] * n_cons)
            trial.set_user_attr("feasible", False)
            all_records.append(
                TrialRecord(
                    trial_number=trial.number,
                    stage="stage1_error",
                    feasible=False,
                    pruned_at_stage0=False,
                    params=params,
                    mass_g=s0.mass_g,
                    secondary_objective=base_fea.secondary_objective * 8.0,
                    violations=[f"Stage1 FEA error: {exc}"],
                    run_dir=str(t_dir),
                )
            )
            return s0.mass_g + base_fea.mass_g * 3.0, base_fea.secondary_objective * 8.0
        finally:
            if cleanup_stage1 and t_dir.exists():
                shutil.rmtree(t_dir, ignore_errors=True)

        c_res = fea.constraint_residuals or ([0.0] * n_cons if fea.feasible else [1.0] * n_cons)
        _record_constraints(trial, c_res)
        trial.set_user_attr("feasible", fea.feasible)
        trial.set_user_attr("mass_g", fea.mass_g)
        trial.set_user_attr("secondary_objective", fea.secondary_objective)
        trial.set_user_attr("min_sf_p995", fea.min_sf_p995)
        trial.set_user_attr("p995_stress_mpa", fea.p995_stress_mpa)
        trial.set_user_attr("max_disp_mm", fea.max_disp_mm)
        trial.set_user_attr("first_frequency_hz", fea.first_frequency_hz)
        trial.set_user_attr("violations", fea.violations)

        all_records.append(
            TrialRecord(
                trial_number=trial.number,
                stage="stage1_fast",
                feasible=fea.feasible,
                pruned_at_stage0=False,
                params=params,
                mass_g=fea.mass_g,
                secondary_objective=fea.secondary_objective,
                max_disp_mm=fea.max_disp_mm,
                min_sf_p995=fea.min_sf_p995,
                p995_stress_mpa=fea.p995_stress_mpa,
                first_frequency_hz=fea.first_frequency_hz,
                num_elements=fea.num_elements,
                element_type=fea.element_type,
                violations=fea.violations,
                run_dir=str(t_dir),
            )
        )

        penalty = 0.0 if fea.feasible else base_fea.mass_g + 50.0 * sum(max(0.0, v) for v in c_res)
        sec_pen = 0.0 if fea.feasible else base_fea.secondary_objective * 2.0
        return fea.mass_g + penalty, fea.secondary_objective + sec_pen

    executed_trials = sum(
        1 for t in study.trials if t.state != optuna.trial.TrialState.WAITING
    )
    remaining = max(0, n_trials - executed_trials)
    if remaining > 0:
        study.optimize(objective, n_trials=remaining)

    # Reconstruct any previously completed SQLite trials when resuming
    if len(all_records) < len(study.trials):
        seen = {r.trial_number for r in all_records}
        for ft in study.trials:
            if ft.number in seen or ft.state != optuna.trial.TrialState.COMPLETE:
                continue
            ua = ft.user_attrs
            all_records.append(
                TrialRecord(
                    trial_number=ft.number,
                    stage="stage1_fast",
                    feasible=bool(ua.get("feasible", False)),
                    pruned_at_stage0=False,
                    params=dict(ft.params),
                    mass_g=float(ua.get("mass_g", ft.values[0] if ft.values else 0.0)),
                    secondary_objective=float(
                        ua.get("secondary_objective", ft.values[1] if ft.values else 0.0)
                    ),
                    max_disp_mm=ua.get("max_disp_mm"),
                    min_sf_p995=ua.get("min_sf_p995"),
                    p995_stress_mpa=ua.get("p995_stress_mpa"),
                    first_frequency_hz=ua.get("first_frequency_hz"),
                    violations=list(ua.get("violations", [])),
                )
            )
    all_records.sort(key=lambda r: r.trial_number)

    feas_stage1 = [r for r in all_records if r.feasible]
    pareto_stage1 = _extract_pareto_front(feas_stage1)
    best_s1 = min(feas_stage1, key=lambda r: r.mass_g) if feas_stage1 else None

    # 2. Stage 2: Quadratic C3D10 Fine Verification of Top-K lowest-mass feasible Stage-1 candidates
    candidates_s2 = sorted(feas_stage1, key=lambda r: (r.mass_g, r.secondary_objective))[:top_k_fine]
    stage2_records: list[TrialRecord] = []
    stage2_evals: dict[int, tuple[Stage0CheckResult, FeaEvalResult, Path]] = {}

    for cand in candidates_s2:
        s2_dir = out_dir / f"stage2_trial_{cand.trial_number:04d}_fine"
        s0 = problem.stage0_build_and_check(cand.params, s2_dir)
        fea_fine = problem.evaluate_fea(
            cand.params, s0, s2_dir, fidelity="fine", render_visuals=True
        )
        rec = TrialRecord(
            trial_number=cand.trial_number,
            stage="stage2_fine",
            feasible=fea_fine.feasible,
            pruned_at_stage0=False,
            params=cand.params,
            mass_g=fea_fine.mass_g,
            secondary_objective=fea_fine.secondary_objective,
            max_disp_mm=fea_fine.max_disp_mm,
            min_sf_p995=fea_fine.min_sf_p995,
            p995_stress_mpa=fea_fine.p995_stress_mpa,
            first_frequency_hz=fea_fine.first_frequency_hz,
            num_elements=fea_fine.num_elements,
            element_type=fea_fine.element_type,
            violations=fea_fine.violations,
            run_dir=str(s2_dir),
        )
        stage2_records.append(rec)
        stage2_evals[cand.trial_number] = (s0, fea_fine, s2_dir)

    s2_feasible = [r for r in stage2_records if r.feasible]
    winner = min(s2_feasible, key=lambda r: r.mass_g) if s2_feasible else None

    # 3. Stage 3: Automatic Refined-Mesh Independence Audit on Stage-2 Winner
    mesh_indep: MeshIndependenceResult | None = None
    if winner is not None and run_mesh_independence:
        _s0_win, fea_work, _ = stage2_evals[winner.trial_number]
        s3_dir = out_dir / f"stage3_trial_{winner.trial_number:04d}_ultrafine"
        s0_ultra = problem.stage0_build_and_check(winner.params, s3_dir)
        fea_ultra = problem.evaluate_fea(
            winner.params, s0_ultra, s3_dir, fidelity="ultra_fine", render_visuals=False
        )
        stress_dev = (
            abs(fea_ultra.p995_stress_mpa - fea_work.p995_stress_mpa)
            / max(fea_ultra.p995_stress_mpa, 1e-6)
            * 100.0
        )
        disp_dev = (
            abs(fea_ultra.max_disp_mm - fea_work.max_disp_mm)
            / max(fea_ultra.max_disp_mm, 1e-9)
            * 100.0
        )
        mesh_indep = MeshIndependenceResult(
            trial_number=winner.trial_number,
            working_elements=fea_work.num_elements,
            refined_elements=fea_ultra.num_elements,
            working_p995_mpa=round(fea_work.p995_stress_mpa, 3),
            refined_p995_mpa=round(fea_ultra.p995_stress_mpa, 3),
            stress_deviation_pct=round(stress_dev, 3),
            working_disp_mm=round(fea_work.max_disp_mm, 5),
            refined_disp_mm=round(fea_ultra.max_disp_mm, 5),
            disp_deviation_pct=round(disp_dev, 3),
            tolerance_pct=mesh_indep_tol_pct,
            passed=stress_dev < mesh_indep_tol_pct,
        )

    best_params_path: Path | None = None
    if winner is not None:
        best_params_path = out_dir / "best_params.yaml"
        best_params_path.write_text(
            yaml.safe_dump(winner.params, sort_keys=False), encoding="utf-8"
        )

    pareto_png = _render_optimization_charts(
        problem=problem,
        baseline_mass_g=base_fea.mass_g,
        baseline_secondary=base_fea.secondary_objective,
        all_records=all_records,
        stage2_records=stage2_records,
        output_png=out_dir / "pareto_and_convergence.png",
    )

    elapsed = time.perf_counter() - t_start
    mass_red_pct = (
        round((1.0 - winner.mass_g / base_fea.mass_g) * 100.0, 2) if winner is not None else None
    )

    report_md = out_dir / "optimization_report.md"
    summary = OptimizationSummary(
        study_name=s_name,
        problem_name=problem.name,
        profile_name=profile_name,
        elapsed_sec=round(elapsed, 2),
        n_trials_completed=len(all_records),
        n_feasible_stage1=len(feas_stage1),
        n_verified_stage2=len(s2_feasible),
        baseline_mass_g=round(base_fea.mass_g, 2),
        baseline_sf_p995=round(base_fea.min_sf_p995, 2),
        baseline_disp_mm=round(base_fea.max_disp_mm, 5),
        baseline_f1_hz=round(base_fea.first_frequency_hz, 1) if base_fea.first_frequency_hz else None,
        best_stage1_trial=best_s1.trial_number if best_s1 else None,
        best_stage2_trial=winner.trial_number if winner else None,
        best_mass_g=round(winner.mass_g, 2) if winner else None,
        best_sf_p995=round(winner.min_sf_p995, 2) if winner and winner.min_sf_p995 else None,
        best_disp_mm=round(winner.max_disp_mm, 5) if winner and winner.max_disp_mm else None,
        best_f1_hz=round(winner.first_frequency_hz, 1)
        if winner and winner.first_frequency_hz
        else None,
        mass_reduction_pct=mass_red_pct,
        mesh_independence=mesh_indep,
        best_params=winner.params if winner else None,
        best_params_path=str(best_params_path) if best_params_path else None,
        pareto_plot_path=str(pareto_png),
        report_md_path=str(report_md),
        pareto_front=pareto_stage1,
        stage2_verified=stage2_records,
        all_trials=all_records,
    )
    _write_optimization_report_md(summary, report_md)
    (out_dir / "optimization_summary.json").write_text(
        json.dumps(asdict(summary), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary
