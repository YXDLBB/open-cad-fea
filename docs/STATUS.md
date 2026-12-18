# open-cad-fea Project Status

> Updated: 2026-12-18 | Current Version: `v0.6.0` | Branch: `main`

## Current Milestone & Verified Capabilities
- **Physics Kernel (`v0.6.0`)**: 6/6 closed-form analytical benchmarks passing (`C3D10` quadratic tets, max error `0.209%`), tetrahedral-volume-weighted `p99.5` von Mises stress (`< 0.7%` refinement drift).
- **Optimization & Self-Heal**: Two-stage Optuna TPE (`-42.05%` servo L-bracket mass), MCP server + W7 HTTP eval server (`api/server.py`), 8-model LLM benchmark report (`docs/W7_LLM_BENCHMARK_REPORT.md`).
- **Engineering Harness (P0–P2)**: `GEMINI.md` navigation map, `scripts/verify.sh` one-command gate, `tests/test_architecture_invariants.py` (AST GPLv2 + layer DAG + `locked_params`), Ruff + Pyright static checks, `pytest` fast/slow markers, `docs/specs/`, `docs/solutions/`, `docs/TECH_DEBT_GC.md`.

## Active Priorities
1. Keep PR feedback loop fast via `pytest -m "not slow"` while preserving full physics & render verification in CI.
2. Maintain strict Open-Core boundary with sibling private repo `YXDLBB/open-cad-fea-pro`.
3. Expand benchmark tasks & parametric templates using Spec-Driven workflow (`docs/specs/`).

## Known Tech Debt
- Full `pytest` suite runs heavy FEA + PyVista rendering (~10–20 min); keep new unit tests tagged `fast` / `unit` and heavy FEA/Optuna tests tagged `slow` / `fea`.
- `pyright` runs in `basic` mode initially; tighten gradually to `standard` on `schemas.py` and `api/`.

## Session Recovery Commands
```bash
bash scripts/verify.sh
uv run ocf env-check
```
