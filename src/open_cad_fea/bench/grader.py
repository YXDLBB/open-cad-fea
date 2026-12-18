"""Automated physics-verifiable grader for cad-fea-bench v1.0 with strict fatal_flaws isolation."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import build123d as b3d

from open_cad_fea.bench.schema import BenchmarkTask
from open_cad_fea.cad.checks import check_brep_shape
from open_cad_fea.cad.templates.cantilever_fixture import (
    CantileverFixtureParams,
    build_cantilever_fixture,
)
from open_cad_fea.cad.templates.l_bracket import LBracketParams, build_l_bracket
from open_cad_fea.cad.templates.reducer_flange import (
    ReducerFlangeParams,
    build_reducer_flange,
)
from open_cad_fea.cae.calculix import solve_modal, solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.schemas import (
    BoundaryCondition,
    VolumeSpec,
    get_project_root,
    load_compute_profile,
    load_materials,
)


@dataclass
class GradeResult:
    """Structured per-task evaluation separating hard_checks from fatal_flaws."""

    task_id: str
    passed: bool
    hard_checks: dict[str, bool]
    fatal_flaws: list[str] = field(default_factory=list)
    soft_violations: list[str] = field(default_factory=list)
    mass_g: float | None = None
    max_disp_mm: float | None = None
    sf_p995: float | None = None
    p995_stress_mpa: float | None = None
    first_frequency_hz: float | None = None
    keepin_interference_mm3: float = 0.0
    fixed_surface_area_mm2: float | None = None
    load_surface_area_mm2: float | None = None
    hotspots: list[dict[str, Any]] = field(default_factory=list)
    elapsed_sec: float = 0.0


@dataclass
class SuiteGradeSummary:
    total_tasks: int
    passed_tasks: int
    pass_rate_pct: float
    fatal_flaw_counts: dict[str, int]
    results: list[GradeResult]


def load_tasks_jsonl(path: Path | None = None) -> list[BenchmarkTask]:
    """Load BenchmarkTask entries from a JSONL file."""
    target = path or (get_project_root() / "bench" / "tasks_v1.jsonl")
    tasks: list[BenchmarkTask] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        tasks.append(BenchmarkTask.model_validate_json(line))
    return tasks


def _check_keepin_interferences(shape: b3d.Shape, task: BenchmarkTask) -> float:
    """Compute exact OCCT boolean intersection volume (mm^3) against all keep-in boxes."""
    total_vol = 0.0
    for box in task.keep_in_boxes:
        dx = box.xmax - box.xmin
        dy = box.ymax - box.ymin
        dz = box.zmax - box.zmin
        cx = 0.5 * (box.xmin + box.xmax)
        cy = 0.5 * (box.ymin + box.ymax)
        cz = 0.5 * (box.zmin + box.zmax)
        keepin_solid = b3d.Pos(cx, cy, cz) * b3d.Box(dx, dy, dz)
        inter = shape & keepin_solid
        if inter is not None and not inter.is_empty:
            total_vol += float(getattr(inter, "volume", 0.0))
    return total_vol


def _detect_unit_mismatch(dims: tuple[float, float, float], task: BenchmarkTask) -> bool:
    """Detect severe unit-scale errors (e.g. meters vs mm -> 1000x too small/large)."""
    for d, lo, hi in zip(dims, task.envelope_min_mm, task.envelope_max_mm):
        if d < lo * 0.05 or d > hi * 10.0:
            return True
    return False


def grade_step_submission(
    task: BenchmarkTask,
    step_path: Path,
    work_dir: Path,
    *,
    profile_name: str = "low_mem",
    mesh_global_mm: float = 6.5,
    mesh_min_mm: float = 2.4,
    element_order: int = 2,
) -> GradeResult:
    """Grade an exported STEP solid against all task hard_checks and fatal_flaws."""
    t0 = time.perf_counter()
    work_dir.mkdir(parents=True, exist_ok=True)
    mats = load_materials()
    mat = mats[task.material_key]
    prof = load_compute_profile(profile_name)

    hard_checks: dict[str, bool] = {
        "step_exists": step_path.exists(),
        "watertight_manifold": False,
        "valid_no_self_intersection": False,
        "envelope_ok": False,
        "volume_ok": False,
        "keepin_clear": False,
        "mesh_converged": False,
        "solver_converged": False,
        "mass_ok": False,
        "sf_ok": False,
        "disp_ok": False,
        "modal_ok": task.min_f1_hz is None,
    }
    fatal_flaws: list[str] = []
    soft_violations: list[str] = []

    if not step_path.exists():
        fatal_flaws.append("FATAL_STEP_MISSING")
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks=hard_checks,
            fatal_flaws=fatal_flaws,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    try:
        shape = b3d.import_step(str(step_path))
    except Exception as exc:  # noqa: BLE001
        fatal_flaws.append(f"FATAL_STEP_CORRUPT: {exc}")
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks=hard_checks,
            fatal_flaws=fatal_flaws,
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    geom = check_brep_shape(
        shape,
        part_name=task.task_id,
        material=mat,
        min_dims_mm=task.envelope_min_mm,
        max_dims_mm=task.envelope_max_mm,
        require_single_solid=True,
    )

    hard_checks["watertight_manifold"] = geom.watertight_manifold
    hard_checks["valid_no_self_intersection"] = geom.valid_no_self_intersection
    hard_checks["envelope_ok"] = geom.envelope_ok
    hard_checks["volume_ok"] = geom.volume_ok

    if _detect_unit_mismatch(geom.dimensions_mm, task):
        fatal_flaws.append(
            f"FATAL_UNIT_MISMATCH: dims={tuple(round(d, 3) for d in geom.dimensions_mm)} vs expected [{task.envelope_min_mm}, {task.envelope_max_mm}]"
        )
    if geom.solid_count != 1:
        fatal_flaws.append(f"FATAL_FLOATING_SOLID: solid_count={geom.solid_count} (expected 1)")
    if geom.free_edge_count > 0 or geom.non_manifold_edge_count > 0:
        fatal_flaws.append(
            f"FATAL_NON_WATERTIGHT: free_edges={geom.free_edge_count}, non_manifold={geom.non_manifold_edge_count}"
        )
    if not geom.valid_no_self_intersection:
        fatal_flaws.append("FATAL_SELF_INTERSECTION")

    if not geom.envelope_ok and not any(f.startswith("FATAL_UNIT_MISMATCH") for f in fatal_flaws):
        soft_violations.extend([v for v in geom.violations if "Envelope" in v])

    mass_g = float(geom.mass_g or 0.0)
    hard_checks["mass_ok"] = mass_g > 0.0 and mass_g <= task.max_mass_g
    if not hard_checks["mass_ok"]:
        soft_violations.append(f"mass={mass_g:.1f}g > max={task.max_mass_g:.1f}g")

    # Keep-In collision check
    keepin_vol = _check_keepin_interferences(shape, task)
    hard_checks["keepin_clear"] = keepin_vol <= 1e-3
    if not hard_checks["keepin_clear"]:
        fatal_flaws.append(f"FATAL_KEEPIN_COLLISION: interference={keepin_vol:.2f} mm^3")

    # Abort FEA immediately if geometry has fatal topological/unit flaws
    if any(
        f.startswith(("FATAL_UNIT_MISMATCH", "FATAL_FLOATING_SOLID", "FATAL_NON_WATERTIGHT", "FATAL_SELF_INTERSECTION"))
        for f in fatal_flaws
    ):
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks=hard_checks,
            fatal_flaws=fatal_flaws,
            soft_violations=soft_violations,
            mass_g=round(mass_g, 2),
            keepin_interference_mm3=round(keepin_vol, 4),
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    # Mesh via GPL-isolated worker using the task's exact fixed & load SurfaceRules
    try:
        mesh = mesh_step_assembly_isolated(
            volumes=[VolumeSpec(name="PART", step_path=step_path, material_key=task.material_key)],
            surface_rules=[task.fixed_surface, task.load_surface],
            global_size_mm=mesh_global_mm,
            min_size_mm=mesh_min_mm,
            element_order=element_order,
            work_dir=work_dir / "mesh_worker",
            timeout_sec=min(prof.solver_timeout_sec, 120),
        )
    except Exception as exc:  # noqa: BLE001
        err_msg = str(exc)
        if "matched 0 surfaces" in err_msg or "has 0 nodes" in err_msg:
            fatal_flaws.append(f"FATAL_WRONG_SURFACE: {err_msg.splitlines()[-1][:200]}")
        else:
            fatal_flaws.append(f"FATAL_MESH_FAILURE: {err_msg.splitlines()[-1][:200]}")
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks=hard_checks,
            fatal_flaws=fatal_flaws,
            soft_violations=soft_violations,
            mass_g=round(mass_g, 2),
            keepin_interference_mm3=round(keepin_vol, 4),
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    fixed_area = mesh.surface_areas.get(task.fixed_surface.name, 0.0)
    load_area = mesh.surface_areas.get(task.load_surface.name, 0.0)
    if fixed_area < task.expected_fixed_min_area_mm2:
        fatal_flaws.append(
            f"FATAL_WRONG_SURFACE: fixed_area={fixed_area:.1f} mm^2 < min={task.expected_fixed_min_area_mm2:.1f} mm^2"
        )
    if load_area < task.expected_load_min_area_mm2:
        fatal_flaws.append(
            f"FATAL_WRONG_SURFACE: load_area={load_area:.1f} mm^2 < min={task.expected_load_min_area_mm2:.1f} mm^2"
        )
    hard_checks["mesh_converged"] = True

    if any(f.startswith("FATAL_WRONG_SURFACE") for f in fatal_flaws):
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks=hard_checks,
            fatal_flaws=fatal_flaws,
            soft_violations=soft_violations,
            mass_g=round(mass_g, 2),
            keepin_interference_mm3=round(keepin_vol, 4),
            fixed_surface_area_mm2=round(fixed_area, 2),
            load_surface_area_mm2=round(load_area, 2),
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    # Solve CalculiX static RBE3 + optional *FREQUENCY modal
    bcs = [
        BoundaryCondition(node_set=task.fixed_surface.name, dof_start=1, dof_end=3, value=0.0)
    ]
    try:
        static_res = solve_static(
            work_dir=work_dir / "fea_static",
            job_name=f"{task.task_id}_static",
            mesh=mesh,
            materials=mats,
            bcs=bcs,
            remote_loads=[task.remote_load],
            num_threads=prof.ccx_threads,
            timeout_sec=min(prof.solver_timeout_sec, 120),
        )
        f1_hz: float | None = None
        if task.min_f1_hz is not None:
            modal_res = solve_modal(
                work_dir=work_dir / "fea_modal",
                job_name=f"{task.task_id}_modal",
                mesh=mesh,
                materials=mats,
                bcs=bcs,
                num_modes=1,
                num_threads=prof.ccx_threads,
                timeout_sec=min(prof.solver_timeout_sec, 120),
            )
            f1_hz = modal_res.first_frequency_hz
    except Exception as exc:  # noqa: BLE001
        fatal_flaws.append(f"FATAL_SOLVER_FAILURE: {str(exc).splitlines()[-1][:200]}")
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks=hard_checks,
            fatal_flaws=fatal_flaws,
            soft_violations=soft_violations,
            mass_g=round(mass_g, 2),
            keepin_interference_mm3=round(keepin_vol, 4),
            fixed_surface_area_mm2=round(fixed_area, 2),
            load_surface_area_mm2=round(load_area, 2),
            elapsed_sec=round(time.perf_counter() - t0, 3),
        )

    if static_res.max_disp_mm > 1e4:
        fatal_flaws.append(f"FATAL_SOLVER_FAILURE: rigid-body blowup disp={static_res.max_disp_mm:.1f} mm")

    hard_checks["solver_converged"] = static_res.max_disp_mm <= 1e4
    rm = static_res.region_metrics["PART"]
    sf = rm.safety_factor_p995
    disp = static_res.max_disp_mm

    hard_checks["sf_ok"] = sf >= task.min_sf_p995
    if not hard_checks["sf_ok"]:
        soft_violations.append(f"SF(p99.5)={sf:.2f} < min={task.min_sf_p995:.2f}")

    hard_checks["disp_ok"] = disp <= task.max_disp_mm
    if not hard_checks["disp_ok"]:
        soft_violations.append(f"max_disp={disp:.4f}mm > max={task.max_disp_mm:.4f}mm")

    if task.min_f1_hz is not None and f1_hz is not None:
        hard_checks["modal_ok"] = f1_hz >= task.min_f1_hz
        if not hard_checks["modal_ok"]:
            soft_violations.append(f"f1={f1_hz:.1f}Hz < min={task.min_f1_hz:.1f}Hz")

    passed = all(hard_checks.values()) and len(fatal_flaws) == 0
    return GradeResult(
        task_id=task.task_id,
        passed=passed,
        hard_checks=hard_checks,
        fatal_flaws=fatal_flaws,
        soft_violations=soft_violations,
        mass_g=round(mass_g, 2),
        max_disp_mm=round(disp, 5),
        sf_p995=round(sf, 2),
        p995_stress_mpa=round(rm.p995_von_mises_mpa, 2),
        first_frequency_hz=round(f1_hz, 1) if f1_hz is not None else None,
        keepin_interference_mm3=round(keepin_vol, 4),
        fixed_surface_area_mm2=round(fixed_area, 2),
        load_surface_area_mm2=round(load_area, 2),
        hotspots=[
            {
                "node_id": h.node_id,
                "von_mises_mpa": round(h.von_mises_mpa, 2),
                "coords_mm": [round(x, 2) for x in h.coords_mm],
            }
            for h in static_res.hotspots[:3]
        ],
        elapsed_sec=round(time.perf_counter() - t0, 3),
    )


def build_part_for_task(task: BenchmarkTask, params: dict[str, Any]) -> b3d.Part:
    """Instantiate the corresponding parametric template solid from a parameter dictionary."""
    if task.category == "l_bracket":
        return build_l_bracket(LBracketParams(**params))
    if task.category == "cantilever_fixture":
        return build_cantilever_fixture(CantileverFixtureParams(**params))
    if task.category == "reducer_flange":
        return build_reducer_flange(ReducerFlangeParams(**params))
    raise ValueError(f"Unsupported task category: {task.category}")


def grade_template_params(
    task: BenchmarkTask,
    params: dict[str, Any],
    work_dir: Path,
    *,
    profile_name: str = "low_mem",
) -> GradeResult:
    """Build a parameterized candidate for a task and grade it end-to-end."""
    work_dir.mkdir(parents=True, exist_ok=True)
    step_path = work_dir / f"{task.task_id}.step"
    try:
        part = build_part_for_task(task, params)
        b3d.export_step(part, str(step_path))
    except Exception as exc:  # noqa: BLE001
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks={"step_exists": False},
            fatal_flaws=[f"FATAL_EXECUTION_ERROR: {exc}"],
        )
    return grade_step_submission(task, step_path, work_dir, profile_name=profile_name)


def grade_script_submission(
    task: BenchmarkTask,
    script_path: Path,
    work_dir: Path,
    *,
    profile_name: str = "low_mem",
    script_timeout_sec: int = 30,
) -> GradeResult:
    """Execute a candidate Python CAD script in a timeout-protected subprocess and grade its STEP output.

    Contract: script receives `<output_step_path>` as `sys.argv[1]` and must export a STEP file there.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    step_path = work_dir / f"{task.task_id}_candidate.step"
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path.resolve()), str(step_path.resolve())],
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            timeout=script_timeout_sec,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks={"script_ran": False},
            fatal_flaws=[f"FATAL_TIMEOUT: script exceeded {script_timeout_sec}s"],
        )

    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout)[-400:]
        return GradeResult(
            task_id=task.task_id,
            passed=False,
            hard_checks={"script_ran": False},
            fatal_flaws=[f"FATAL_EXECUTION_ERROR: exit={proc.returncode} {err_tail.strip()}"],
        )

    res = grade_step_submission(task, step_path, work_dir, profile_name=profile_name)
    res.hard_checks["script_ran"] = True
    return res


def grade_resumable_suite(
    tasks: list[BenchmarkTask],
    params_by_task_id: dict[str, dict[str, Any]],
    out_dir: Path,
    *,
    profile_name: str = "low_mem",
) -> SuiteGradeSummary:
    """Grade a full benchmark suite with JSONL append-only resumability."""
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "grade_results.jsonl"

    existing: dict[str, GradeResult] = {}
    if log_path.exists():
        for line in log_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            existing[d["task_id"]] = GradeResult(**d)

    ordered_results: list[GradeResult] = []
    with log_path.open("a", encoding="utf-8") as log_f:
        for task in tasks:
            if task.task_id in existing:
                ordered_results.append(existing[task.task_id])
                continue
            cand_params = params_by_task_id[task.task_id]
            res = grade_template_params(
                task, cand_params, out_dir / task.task_id, profile_name=profile_name
            )
            log_f.write(json.dumps(asdict(res), ensure_ascii=False) + "\n")
            log_f.flush()
            ordered_results.append(res)

    flaw_counts: dict[str, int] = {}
    for r in ordered_results:
        for fl in r.fatal_flaws:
            code = fl.split(":")[0].strip()
            flaw_counts[code] = flaw_counts.get(code, 0) + 1

    passed_n = sum(1 for r in ordered_results if r.passed)
    summary = SuiteGradeSummary(
        total_tasks=len(ordered_results),
        passed_tasks=passed_n,
        pass_rate_pct=round(passed_n / max(len(ordered_results), 1) * 100.0, 2),
        fatal_flaw_counts=flaw_counts,
        results=ordered_results,
    )
    (out_dir / "suite_summary.json").write_text(
        json.dumps(asdict(summary), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary
