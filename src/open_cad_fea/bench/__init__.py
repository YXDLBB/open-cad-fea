"""cad-fea-bench v1.0: Physics-verifiable benchmark schema, task catalog, and automated grader."""

from open_cad_fea.bench.grader import (
    GradeResult,
    SuiteGradeSummary,
    grade_script_submission,
    grade_step_submission,
    grade_template_params,
    load_tasks_jsonl,
)
from open_cad_fea.bench.schema import BenchmarkTask, KeepInBoxSpec

__all__ = [
    "BenchmarkTask",
    "GradeResult",
    "KeepInBoxSpec",
    "SuiteGradeSummary",
    "grade_script_submission",
    "grade_step_submission",
    "grade_template_params",
    "load_tasks_jsonl",
]
