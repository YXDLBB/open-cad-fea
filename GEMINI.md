---
summary: Open-Core boundary, GPLv2 isolation, physics verification, and scope guardrails for open-cad-fea.
---
# open-cad-fea Workspace Rules

## 1. Open-Core & Privacy Boundary
- This repository (`YXDLBB/open-cad-fea`) is **public (Apache-2.0)**. Never commit proprietary client templates, client HTML/PDF delivery packagers, BOM quoting logic, GTM landing pages, or customer leads here — those belong strictly in the private sibling repo `YXDLBB/open-cad-fea-pro`.

## 2. GPLv2 Process Isolation Red Line
- `Gmsh` and `CalculiX (ccx)` are GPLv2. Orchestration SDK, MCP/HTTP servers, benchmarks, and tests MUST NEVER import `gmsh` in the host process (`assert "gmsh" not in sys.modules`).
- Always invoke meshing via the isolated worker subprocess (`mesh_step_assembly_isolated` / `open_cad_fea.cae.mesher_worker`) and solving via `ccx` subprocesses exchanging strictly file contracts (`.step`, `.json`, `.npz`, `.inp`, `.frd`).

## 3. Physics Verification & Reporting Integrity
- Never fabricate simulation, optimization, or benchmark numbers; report only values measured from actual `ccx`, `Optuna`, or `pytest` runs.
- Keep `p99.5` von Mises stress strictly **tetrahedral-volume-weighted** (`_volume_weighted_p995`), never unweighted nodal percentiles.
- Any new or modified parametric CAD template MUST pass all 4 B-Rep `hard_checks`, exact bounding-box / through-bore assertions, and visual multi-view inspection (`render_cad_multiview`).
- Any benchmark task or HTTP `/tasks` schema change MUST explicitly expose `coordinate_constraints.locked_params` for load/BC faces to prevent `FATAL_WRONG_SURFACE`.

## 4. Scope Stop-Loss Guardrails
- Keep the stack strictly **Python + Docker + static HTML**. Do not introduce Rust/Tauri desktop apps, heavy multi-agent frameworks, or RAG/Homelab side-quests unless explicitly requested.
- Verify `ruff check src tests` (0 warnings) and targeted/full `pytest` (under `xvfb-run` when rendering) before pushing.
