"""End-to-end verification of GPL-isolated Gmsh worker + CalculiX C3D10 analytical benchmark."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from open_cad_fea.benchmarks.cantilever import run_analytical_cantilever_benchmark

pytestmark = [pytest.mark.slow, pytest.mark.fea]


def test_analytical_cantilever_isolated_worker_and_accuracy(tmp_path: Path) -> None:
    assert "gmsh" not in sys.modules

    report = run_analytical_cantilever_benchmark(
        tmp_path / "cantilever",
        profile_name="low_mem",
        render_visuals=True,
    )

    # Host process must NEVER have imported GPLv2 gmsh in-process
    assert "gmsh" not in sys.modules

    assert report.geometry_passed
    assert report.passed
    assert report.disp_error_pct < 5.0
    assert report.buckling_error_pct < 5.0
    assert (tmp_path / "cantilever" / "cantilever_bending_vm.png").stat().st_size > 10_000
    assert (tmp_path / "cantilever" / "cantilever_buckling_mode1.png").stat().st_size > 10_000
