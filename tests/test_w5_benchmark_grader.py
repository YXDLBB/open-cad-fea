"""W5 cad-fea-bench v1.0 tests: 4 fault-injection blind catches (100% recall) + zero false positives."""

from __future__ import annotations

from pathlib import Path

import build123d as b3d
import pytest

from open_cad_fea.bench.catalog import export_v1_tasks_jsonl
from open_cad_fea.bench.grader import (
    grade_resumable_suite,
    grade_script_submission,
    grade_step_submission,
    grade_template_params,
    load_tasks_jsonl,
)
from open_cad_fea.cad.templates.l_bracket import LBracketParams, build_l_bracket


@pytest.mark.unit
def test_tasks_v1_jsonl_schema_and_count(tmp_path: Path) -> None:
    jsonl_path = export_v1_tasks_jsonl(tmp_path / "tasks_v1.jsonl")
    tasks = load_tasks_jsonl(jsonl_path)
    assert len(tasks) == 15
    assert len({t.task_id for t in tasks}) == 15
    assert {t.category for t in tasks} == {"l_bracket", "cantilever_fixture", "reducer_flange"}


@pytest.mark.slow
@pytest.mark.fea
def test_fault_injection_blind_catches_100_percent(tmp_path: Path) -> None:
    """Inject 4 distinct fatal flaws and verify 100% catch rate + 0% false positive on valid ref."""
    tasks = {t.task_id: t for t in load_tasks_jsonl()}
    t01 = tasks["CFB-001"]
    t05 = tasks["CFB-005"]

    # 0. Valid ground-truth reference -> MUST PASS (0% false positive)
    ref_res = grade_template_params(t01, t01.reference_params, tmp_path / "valid_ref")
    assert ref_res.passed, f"False positive on valid ref: {ref_res.fatal_flaws} {ref_res.soft_violations}"
    assert ref_res.fatal_flaws == []

    # 1. Fault #1: Wrong surface orientation (rotated 90 deg -> MOTOR_FACE & BASE_BOTTOM missing)
    bad_orient = b3d.Rot(0.0, 90.0, 0.0) * build_l_bracket(LBracketParams(**t01.reference_params))
    p_orient = tmp_path / "fault_wrong_surface.step"
    b3d.export_step(bad_orient, str(p_orient))
    res_orient = grade_step_submission(t01, p_orient, tmp_path / "f1_wrong_surf")
    assert not res_orient.passed
    assert any(f.startswith("FATAL_WRONG_SURFACE") for f in res_orient.fatal_flaws), res_orient.fatal_flaws

    # 2. Fault #2: 1000x unit mismatch (meters instead of millimeters)
    bad_unit = b3d.scale(build_l_bracket(LBracketParams(**t01.reference_params)), 0.001)
    p_unit = tmp_path / "fault_unit.step"
    b3d.export_step(bad_unit, str(p_unit))
    res_unit = grade_step_submission(t01, p_unit, tmp_path / "f2_unit")
    assert not res_unit.passed
    assert any(f.startswith("FATAL_UNIT_MISMATCH") for f in res_unit.fatal_flaws), res_unit.fatal_flaws

    # 3. Fault #3: Floating disconnected solid feature (solid_count == 2)
    base_part = build_l_bracket(LBracketParams(**t01.reference_params))
    floating_rib = b3d.Pos(45.0, 0.0, 45.0) * b3d.Box(8.0, 8.0, 8.0)
    bad_float = b3d.Compound(children=[base_part.solids()[0], floating_rib.solids()[0]])
    p_float = tmp_path / "fault_floating.step"
    b3d.export_step(bad_float, str(p_float))
    res_float = grade_step_submission(t01, p_float, tmp_path / "f3_float")
    assert not res_float.passed
    assert any(f.startswith("FATAL_FLOATING_SOLID") for f in res_float.fatal_flaws), res_float.fatal_flaws

    # 4. Fault #4: Keep-In wiring corridor collision on CFB-005
    res_keepin = grade_template_params(t05, t05.naive_pass1_params, tmp_path / "f4_keepin")
    assert not res_keepin.passed
    assert any(f.startswith("FATAL_KEEPIN_COLLISION") for f in res_keepin.fatal_flaws), res_keepin.fatal_flaws
    assert res_keepin.keepin_interference_mm3 > 1.0


@pytest.mark.slow
@pytest.mark.fea
def test_sandboxed_script_grader_and_resumable_suite(tmp_path: Path) -> None:
    tasks = load_tasks_jsonl()
    t01 = tasks[0]

    # Candidate Python script following the STEP CLI contract
    script = tmp_path / "candidate_ok.py"
    script.write_text(
        "import sys\n"
        "import build123d as b3d\n"
        "from open_cad_fea.cad.templates.l_bracket import LBracketParams, build_l_bracket\n"
        f"p = LBracketParams(**{t01.reference_params!r})\n"
        "b3d.export_step(build_l_bracket(p), sys.argv[1])\n",
        encoding="utf-8",
    )
    res = grade_script_submission(t01, script, tmp_path / "script_run")
    assert res.passed, f"Script grading failed: {res.fatal_flaws} {res.soft_violations}"
    assert res.hard_checks["script_ran"] is True

    # Resumable JSONL suite runner test on 2 tasks
    sub_tasks = tasks[:2]
    params_map = {t.task_id: t.reference_params for t in sub_tasks}
    suite_dir = tmp_path / "resumable"
    s1 = grade_resumable_suite(sub_tasks, params_map, suite_dir)
    assert s1.passed_tasks == 2
    # Second run must resume instantaneously from grade_results.jsonl
    s2 = grade_resumable_suite(sub_tasks, params_map, suite_dir)
    assert s2.passed_tasks == 2
    assert len((suite_dir / "grade_results.jsonl").read_text(encoding="utf-8").splitlines()) == 2
