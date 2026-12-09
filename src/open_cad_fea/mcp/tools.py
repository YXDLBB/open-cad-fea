"""Guarded, structured-JSON CAD/CAE tool implementations for MCP Server and AI Agents.

Design guardrails:
- NEVER return raw Gmsh / CalculiX multi-thousand-line logs to LLM context.
- Every response follows the strict envelope:
  {"ok": bool, "error_code": str | None, "error_message": str | None, "data": dict | None}
- All solver executions run inside GPL-isolated child processes with hard timeouts.
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Any

import build123d as b3d
from pydantic import ValidationError

from open_cad_fea.bench.grader import GradeResult, grade_template_params, load_tasks_jsonl
from open_cad_fea.bench.schema import BenchmarkTask
from open_cad_fea.cad.checks import check_brep_shape, check_step_file
from open_cad_fea.cad.templates.cantilever_fixture import (
    CantileverFixtureParams,
    build_cantilever_fixture,
)
from open_cad_fea.cad.templates.l_bracket import LBracketParams, build_l_bracket
from open_cad_fea.cad.templates.reducer_flange import (
    ReducerFlangeParams,
    build_reducer_flange,
)
from open_cad_fea.schemas import load_materials


def _ok(data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "error_code": None, "error_message": None, "data": data}


def _err(code: str, message: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "error_message": message[:500], "data": data}


def map_hotspots_to_features(
    category: str,
    params: dict[str, Any],
    hotspots: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Map 3D (x, y, z) stress hotspot coordinates to named parametric geometric zones."""
    mapped: list[dict[str, Any]] = []
    for h in hotspots:
        x, y, z = h["coords_mm"]
        zone = "general_body"
        if category == "l_bracket":
            p = LBracketParams(**params)
            if x <= p.flange_thick_mm + p.root_fillet_r_mm + 2.0 and z <= p.base_thick_mm + p.root_fillet_r_mm + 2.5:
                zone = "root_fillet"
            elif abs(y) >= (p.width_mm / 2.0 - p.gusset_thick_mm - 2.5) and x > p.flange_thick_mm - 1.0 and z > p.base_thick_mm:
                zone = "gusset_ribs"
            elif x <= p.flange_thick_mm + 2.0 and z > p.base_thick_mm:
                zone = "motor_flange"
            elif z <= p.base_thick_mm + 1.5:
                zone = "base_plate"
        elif category == "cantilever_fixture":
            p = CantileverFixtureParams(**params)
            if x <= p.mount_thick_mm + 8.0:
                zone = "arm_root_junction"
            elif x >= p.total_len_mm - p.tip_len_mm - 2.0:
                zone = "tip_pad"
            elif abs(y) <= p.web_thick_mm / 2.0 + 1.5:
                zone = "arm_web"
            else:
                zone = "arm_flanges"
        elif category == "reducer_flange":
            p = ReducerFlangeParams(**params)
            r = math.hypot(x, y)
            if z <= p.base_thick_mm + 1.5 and r > p.boss_od_mm / 2.0 + 1.0:
                zone = "flange_base"
            elif r > p.boss_od_mm / 2.0 - 1.0 and z > p.base_thick_mm:
                zone = "radial_ribs"
            else:
                zone = "boss_wall"

        mapped.append({**h, "feature_zone": zone})
    return mapped


def diagnose_grade_result(
    task: BenchmarkTask,
    params: dict[str, Any],
    grade: GradeResult,
) -> dict[str, Any]:
    """Generate compact, actionable physics diagnostics suitable for LLM/Agent repair loops."""
    mapped_hotspots = (
        map_hotspots_to_features(task.category, params, grade.hotspots)
        if grade.hotspots
        else []
    )
    failing_checks = [k for k, v in grade.hard_checks.items() if not v]
    hints: list[str] = []

    if any(f.startswith("FATAL_KEEPIN_COLLISION") for f in grade.fatal_flaws):
        boxes_str = ", ".join(
            f"{b.name}(X[{b.xmin},{b.xmax}],Z[{b.zmin},{b.zmax}])" for b in task.keep_in_boxes
        )
        hints.append(
            f"Keep-in collision ({grade.keepin_interference_mm3:.1f} mm^3) with {boxes_str}: "
            "shorten gusset_len_mm or retract protruding features outside keep-in bounds."
        )
    if not grade.hard_checks.get("envelope_ok", True):
        hints.append(
            f"Envelope violation: constrain outer dimensions strictly inside "
            f"min={task.envelope_min_mm}, max={task.envelope_max_mm} mm."
        )
    if not grade.hard_checks.get("sf_ok", True) and grade.sf_p995 is not None:
        zones = sorted({h["feature_zone"] for h in mapped_hotspots}) or ["primary_load_path"]
        hints.append(
            f"Stress limit exceeded (SF={grade.sf_p995:.2f} < {task.min_sf_p995:.2f}) at zones={zones}: "
            "increase local wall/rib thickness, gusset height, or root fillet radius."
        )
    if not grade.hard_checks.get("disp_ok", True) and grade.max_disp_mm is not None:
        hints.append(
            f"Deflection too high ({grade.max_disp_mm:.4f} mm > {task.max_disp_mm:.4f} mm): "
            "increase bending section depth (gusset_height_mm / arm_root_height_mm / flange_wall_mm)."
        )
    if not grade.hard_checks.get("modal_ok", True) and grade.first_frequency_hz is not None and task.min_f1_hz:
        hints.append(
            f"Modal frequency too low (f1={grade.first_frequency_hz:.1f} Hz < {task.min_f1_hz:.1f} Hz): "
            "raise stiffness-to-mass ratio (deeper section height, taller gussets, trim distal mass)."
        )
    if not grade.hard_checks.get("mass_ok", True) and grade.mass_g is not None:
        hints.append(
            f"Mass over budget ({grade.mass_g:.1f} g > {task.max_mass_g:.1f} g): "
            "reduce low-stress thickness (base_thick_mm / web_thick_mm / mount_thick_mm / base_len_mm)."
        )

    return {
        "task_id": task.task_id,
        "category": task.category,
        "passed": grade.passed,
        "hard_checks": grade.hard_checks,
        "failing_checks": failing_checks,
        "fatal_flaws": grade.fatal_flaws,
        "soft_violations": grade.soft_violations,
        "metrics": {
            "mass_g": grade.mass_g,
            "max_mass_g": task.max_mass_g,
            "sf_p995": grade.sf_p995,
            "min_sf_p995": task.min_sf_p995,
            "p995_stress_mpa": grade.p995_stress_mpa,
            "max_disp_mm": grade.max_disp_mm,
            "max_disp_limit_mm": task.max_disp_mm,
            "first_frequency_hz": grade.first_frequency_hz,
            "min_f1_hz": task.min_f1_hz,
            "keepin_interference_mm3": grade.keepin_interference_mm3,
        },
        "hotspots": mapped_hotspots,
        "repair_hints": hints,
        "elapsed_sec": grade.elapsed_sec,
    }


def tool_list_materials() -> dict[str, Any]:
    """Return available engineering materials from configs/materials.yaml."""
    mats = load_materials()
    return _ok(
        {
            "materials": {
                k: {
                    "name": v.name,
                    "E_mpa": v.E_mpa,
                    "nu": v.nu,
                    "density_kg_m3": v.density_kg_m3,
                    "allowable_stress_mpa": v.allowable_stress_mpa,
                    "target_sf_static": v.target_sf_static,
                }
                for k, v in mats.items()
            }
        }
    )


def tool_list_benchmark_tasks() -> dict[str, Any]:
    """Return compact catalog of all cad-fea-bench v1.0 tasks."""
    tasks = load_tasks_jsonl()
    return _ok(
        {
            "count": len(tasks),
            "tasks": [
                {
                    "task_id": t.task_id,
                    "category": t.category,
                    "difficulty": t.difficulty,
                    "title": t.title,
                    "material_key": t.material_key,
                    "max_mass_g": t.max_mass_g,
                    "min_sf_p995": t.min_sf_p995,
                    "max_disp_mm": t.max_disp_mm,
                    "min_f1_hz": t.min_f1_hz,
                    "prompt": t.prompt,
                }
                for t in tasks
            ],
        }
    )


def tool_check_step_geometry(
    step_path: str,
    material_key: str | None = None,
) -> dict[str, Any]:
    """Run deterministic 4-point B-Rep hard checks on an existing STEP file."""
    path = Path(step_path)
    if not path.exists():
        return _err("ERR_FILE_NOT_FOUND", f"STEP file not found: {step_path}")
    mat = None
    if material_key is not None:
        mats = load_materials()
        if material_key not in mats:
            return _err("ERR_UNKNOWN_MATERIAL", f"Unknown material_key: {material_key}")
        mat = mats[material_key]
    try:
        rep = check_step_file(path, material=mat)
        return _ok(rep.model_dump(mode="json"))
    except Exception as exc:  # noqa: BLE001
        return _err("ERR_BREP_CHECK_FAILED", str(exc))


def tool_build_template(
    category: str,
    params: dict[str, Any],
    material_key: str = "AL_6061_T6",
    out_dir: str | None = None,
) -> dict[str, Any]:
    """Validate parameters, build a parametric CAD template, export STEP, and run 4 hard checks."""
    mats = load_materials()
    if material_key not in mats:
        return _err("ERR_UNKNOWN_MATERIAL", f"Unknown material_key: {material_key}")

    try:
        if category == "l_bracket":
            model = LBracketParams(**params)
            part = build_l_bracket(model)
        elif category == "cantilever_fixture":
            model = CantileverFixtureParams(**params)
            part = build_cantilever_fixture(model)
        elif category == "reducer_flange":
            model = ReducerFlangeParams(**params)
            part = build_reducer_flange(model)
        else:
            return _err(
                "ERR_UNKNOWN_TEMPLATE",
                f"Unknown category '{category}'. Use: l_bracket | cantilever_fixture | reducer_flange",
            )
    except (ValidationError, ValueError) as exc:
        return _err("ERR_INVALID_PARAMS", str(exc))

    target_dir = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="ocf_mcp_cad_"))
    target_dir.mkdir(parents=True, exist_ok=True)
    step_path = target_dir / f"{category}.step"
    b3d.export_step(part, str(step_path))
    rep = check_brep_shape(part, part_name=category, material=mats[material_key])

    return _ok(
        {
            "step_path": str(step_path.resolve()),
            "validated_params": model.model_dump(),
            "geometry_check": rep.model_dump(mode="json"),
        }
    )


def tool_evaluate_benchmark_candidate(
    task_id: str,
    params: dict[str, Any],
    out_dir: str | None = None,
    timeout_sec: int = 120,
) -> dict[str, Any]:
    """Evaluate a parametric candidate against a cad-fea-bench task and return structured diagnostics."""
    if not (10 <= timeout_sec <= 180):
        return _err("ERR_INVALID_TIMEOUT", "timeout_sec must be within [10, 180]")

    tasks = {t.task_id: t for t in load_tasks_jsonl()}
    if task_id not in tasks:
        return _err("ERR_UNKNOWN_TASK", f"Unknown task_id '{task_id}'")
    task = tasks[task_id]

    # Validate parameter bounds up front before spawning mesh/solver workers
    try:
        if task.category == "l_bracket":
            validated = LBracketParams(**params).model_dump()
        elif task.category == "cantilever_fixture":
            validated = CantileverFixtureParams(**params).model_dump()
        elif task.category == "reducer_flange":
            validated = ReducerFlangeParams(**params).model_dump()
        else:
            return _err("ERR_UNKNOWN_TEMPLATE", f"Unsupported category: {task.category}")
    except (ValidationError, ValueError) as exc:
        return _err("ERR_INVALID_PARAMS", str(exc))

    work_dir = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix=f"ocf_mcp_{task_id}_"))
    try:
        grade = grade_template_params(task, validated, work_dir, profile_name="low_mem")
        diag = diagnose_grade_result(task, validated, grade)
        return _ok(diag)
    except Exception as exc:  # noqa: BLE001
        return _err("ERR_EVALUATION_FAILED", str(exc))
