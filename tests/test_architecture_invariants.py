"""Mechanical architecture & compliance invariants for open-cad-fea.

Enforces GEMINI.md hard red lines via AST inspection and contract checks:
1. GPLv2 process isolation: ONLY `cae/mesher_worker.py` may import `gmsh`.
2. Unidirectional package layering (prevents circular / upward coupling).
3. Open-Core boundary: public repo never imports `ocf_pro`.
4. Physics integrity: tetrahedral-volume-weighted `_volume_weighted_p995` exists.
5. Benchmark `/tasks` guardrail: `coordinate_constraints.locked_params` exposed.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src" / "open_cad_fea"
TESTS_ROOT = REPO_ROOT / "tests"

ALLOWED_GMSH_IMPORTERS = {
    SRC_ROOT / "cae" / "mesher_worker.py",
}

FORBIDDEN_UPWARD_IMPORTS: dict[str, set[str]] = {
    "schemas": {"cad", "cae", "viz", "optim", "bench", "benchmarks", "agent", "api", "mcp", "cli"},
    "cad": {"optim", "bench", "benchmarks", "agent", "api", "mcp", "cli"},
    "cae": {"optim", "bench", "benchmarks", "agent", "api", "mcp", "cli"},
    "viz": {"optim", "bench", "benchmarks", "agent", "api", "mcp", "cli"},
    "optim": {"agent", "api", "mcp", "cli"},
    "bench": {"agent", "api", "mcp", "cli"},
}


def _iter_python_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def _extract_imported_modules(py_file: Path) -> list[tuple[int, str]]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imports: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.append((node.lineno, node.module))
    return imports


@pytest.mark.unit
def test_gplv2_gmsh_import_strictly_isolated_to_mesher_worker() -> None:
    violations: list[str] = []
    for py_file in _iter_python_files(SRC_ROOT) + _iter_python_files(TESTS_ROOT):
        if py_file in ALLOWED_GMSH_IMPORTERS:
            continue
        for lineno, mod in _extract_imported_modules(py_file):
            if mod == "gmsh" or mod.startswith("gmsh."):
                rel = py_file.relative_to(REPO_ROOT)
                violations.append(f"{rel}:{lineno} imports `{mod}`")
    assert not violations, "GPLv2 isolation violation:\n" + "\n".join(violations)


@pytest.mark.unit
def test_gplv2_host_process_does_not_load_gmsh() -> None:
    import open_cad_fea  # noqa: F401
    import open_cad_fea.api.server  # noqa: F401
    import open_cad_fea.bench.grader  # noqa: F401
    import open_cad_fea.mcp.tools  # noqa: F401

    assert "gmsh" not in sys.modules, "Host process unexpectedly imported gmsh"


@pytest.mark.unit
def test_unidirectional_layer_dependencies() -> None:
    violations: list[str] = []
    for py_file in _iter_python_files(SRC_ROOT):
        rel = py_file.relative_to(SRC_ROOT)
        layer = rel.parts[0].removesuffix(".py")
        forbidden = FORBIDDEN_UPWARD_IMPORTS.get(layer)
        if not forbidden:
            continue
        for lineno, mod in _extract_imported_modules(py_file):
            if not mod.startswith("open_cad_fea."):
                continue
            target_layer = mod.split(".")[1]
            if target_layer in forbidden:
                violations.append(
                    f"{py_file.relative_to(REPO_ROOT)}:{lineno} "
                    f"layer `{layer}` must not import `{target_layer}` ({mod})"
                )
    assert not violations, "Architecture layer violation:\n" + "\n".join(violations)


@pytest.mark.unit
def test_open_core_boundary_no_proprietary_imports() -> None:
    violations: list[str] = []
    for py_file in _iter_python_files(SRC_ROOT) + _iter_python_files(TESTS_ROOT):
        for lineno, mod in _extract_imported_modules(py_file):
            if mod == "ocf_pro" or mod.startswith("ocf_pro."):
                violations.append(f"{py_file.relative_to(REPO_ROOT)}:{lineno} imports `{mod}`")
    assert not violations, "Open-Core boundary violation:\n" + "\n".join(violations)


@pytest.mark.unit
def test_volume_weighted_p995_exists_and_tasks_expose_locked_params() -> None:
    from open_cad_fea.api.server import build_tasks_payload
    from open_cad_fea.cae import calculix

    assert hasattr(calculix, "_volume_weighted_p995"), (
        "Physics invariant violated: _volume_weighted_p995 missing from calculix.py"
    )

    payload = build_tasks_payload()
    assert payload.get("ok") is True
    tasks = payload["data"]["tasks"]
    assert len(tasks) >= 15
    for task in tasks:
        cc = task.get("coordinate_constraints")
        assert isinstance(cc, dict), f"{task.get('task_id')} missing coordinate_constraints"
        assert "locked_params" in cc, f"{task.get('task_id')} missing locked_params"
        if task.get("category") in {"cantilever_fixture", "reducer_flange"}:
            assert cc["locked_params"], (
                f"{task.get('task_id')} ({task.get('category')}) has empty locked_params"
            )
