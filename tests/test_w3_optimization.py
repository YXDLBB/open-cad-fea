"""W3 unit/integration test for generic two-stage Optuna optimization + mesh independence audit."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from open_cad_fea.optim.problems.l_bracket_problem import LBracketOptimizationProblem
from open_cad_fea.optim.two_stage import run_two_stage_optimization

pytestmark = [pytest.mark.slow, pytest.mark.fea]


def test_two_stage_l_bracket_optimization_mini_run(tmp_path: Path) -> None:
    assert "gmsh" not in sys.modules
    prob = LBracketOptimizationProblem(profile_name="low_mem")

    summary = run_two_stage_optimization(
        prob,
        tmp_path / "l_bracket_mini_opt",
        n_trials=6,
        top_k_fine=1,
        profile_name="low_mem",
        run_mesh_independence=True,
        mesh_indep_tol_pct=3.0,
        seed=42,
    )

    assert "gmsh" not in sys.modules
    assert summary.n_trials_completed == 6
    assert summary.n_feasible_stage1 >= 2
    assert summary.n_verified_stage2 >= 1
    assert summary.best_mass_g is not None
    assert summary.mass_reduction_pct is not None and summary.mass_reduction_pct >= 20.0
    assert summary.mesh_independence is not None
    assert summary.mesh_independence.refined_elements > summary.mesh_independence.working_elements
    assert summary.mesh_independence.stress_deviation_pct < 3.0
    assert summary.pareto_plot_path is not None and Path(summary.pareto_plot_path).stat().st_size > 10_000
    assert summary.report_md_path is not None and Path(summary.report_md_path).exists()
