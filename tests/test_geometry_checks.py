"""Tests for deterministic B-Rep hard checks and L-bracket template performance."""

from __future__ import annotations

import time
from pathlib import Path

import build123d as b3d

from open_cad_fea.cad.checks import check_brep_shape, check_step_file
from open_cad_fea.cad.templates.l_bracket import LBracketParams, build_l_bracket
from open_cad_fea.schemas import load_materials


def test_l_bracket_passes_all_hard_checks_under_5s(tmp_path: Path) -> None:
    mats = load_materials()
    al = mats["AL_6061_T6"]

    t0 = time.perf_counter()
    params = LBracketParams()
    part = build_l_bracket(params)
    report = check_brep_shape(
        part,
        part_name="l_bracket_test",
        material=al,
        min_dims_mm=(50.0, 40.0, 50.0),
        max_dims_mm=(100.0, 100.0, 100.0),
    )
    step_path = tmp_path / "l_bracket.step"
    b3d.export_step(part, str(step_path))
    elapsed = time.perf_counter() - t0

    assert elapsed < 5.0, f"Build + hard_checks took {elapsed:.2f}s (limit < 5.0s)"
    assert report.passed, f"Unexpected violations: {report.violations}"
    assert report.watertight_manifold
    assert report.valid_no_self_intersection
    assert report.envelope_ok
    assert report.volume_ok
    assert report.solid_count == 1
    assert report.free_edge_count == 0
    assert report.non_manifold_edge_count == 0
    assert abs(report.bbox_min_mm[0] - 0.0) < 1e-3
    assert abs(report.bbox_min_mm[2] - 0.0) < 1e-3
    assert abs(report.dimensions_mm[0] - params.base_len_mm) < 1e-3
    assert abs(report.dimensions_mm[1] - params.width_mm) < 1e-3
    assert abs(report.dimensions_mm[2] - params.flange_height_mm) < 1e-3
    assert report.mass_g is not None and 50.0 < report.mass_g < 400.0

    # Round-trip STEP check must also pass all 4 hard checks
    rt_report = check_step_file(step_path, material=al)
    assert rt_report.passed, f"STEP round-trip failed: {rt_report.violations}"
    assert abs(rt_report.volume_mm3 - report.volume_mm3) / report.volume_mm3 < 1e-4


def test_open_shell_fails_watertight_check() -> None:
    box = b3d.Box(20.0, 20.0, 20.0)
    open_faces = list(box.faces())[:-1]  # Remove one face to break watertightness
    open_shell = b3d.Shell(open_faces)

    report = check_brep_shape(open_shell, part_name="open_box")
    assert not report.passed
    assert not report.watertight_manifold
    assert report.free_edge_count > 0


def test_envelope_and_volume_bounds_enforced() -> None:
    box = b3d.Box(50.0, 50.0, 50.0)
    rep_env = check_brep_shape(box, max_dims_mm=(30.0, 100.0, 100.0))
    assert not rep_env.passed
    assert not rep_env.envelope_ok

    rep_vol = check_brep_shape(box, max_volume_mm3=1000.0)
    assert not rep_vol.passed
    assert not rep_vol.volume_ok
