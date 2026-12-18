---
summary: Navigation map, quick commands, Open-Core boundary, GPLv2 isolation, and physics guardrails for open-cad-fea.
---
# open-cad-fea Workspace Map & Rules

## 1. Quick Commands (Run Before Commit / Push)
- Full fast gate: `bash scripts/verify.sh` (ruff + pyright + architecture invariants + fast unit/API tests)
- Full physics & render suite: `xvfb-run -a -s "-screen 0 1280x1024x24" uv run pytest -v`
- Fast-only pytest loop: `uv run pytest -m "not slow and not fea and not render"`
- CLI environment & GPLv2 check: `uv run ocf env-check`

## 2. Directory & Architecture Map (Unidirectional Layers)
Dependency flow: `schemas` -> `cad` / `cae` -> `viz` / `optim` / `bench` / `benchmarks` -> `agent` / `api` / `mcp` -> `cli`
- `src/open_cad_fea/schemas.py` — Core Pydantic contracts (`GeometryCheckReport`, `VolumeSpec`, `SurfaceRule`)
- `src/open_cad_fea/cad/` — Parametric `build123d` templates (`templates/`) & 4-item B-Rep `hard_checks` (`checks.py`)
- `src/open_cad_fea/cae/` — Isolated Gmsh worker (`mesher_worker.py`, **ONLY file allowed to `import gmsh`**) + `CalculiX` (`calculix.py`)
- `src/open_cad_fea/optim/` — Two-stage Optuna constrained optimization (`two_stage.py`, `problems/`)
- `src/open_cad_fea/bench/` — W5–W7 benchmark schema, catalog, grader (`bench/tasks_v1.jsonl`)
- `src/open_cad_fea/agent/` — Closed-loop self-healing policies (`loop.py`, `policies.py`)
- `src/open_cad_fea/api/` & `mcp/` — W7 HTTP eval server (`api/server.py`) & MCP server (`mcp/server.py`)
- `docs/` — Read on demand: [STATUS.md](docs/STATUS.md) | [specs/](docs/specs/) | [solutions/](docs/solutions/) | [TECH_DEBT_GC.md](docs/TECH_DEBT_GC.md) | `W*_REPORT.md`

## 3. Hard Red Lines (Mechanically Enforced in `tests/test_architecture_invariants.py`)
1. **Open-Core & Privacy Boundary**: Public (`Apache-2.0`). Never commit proprietary client templates, client HTML/PDF delivery packagers, BOM quoting logic, GTM landing pages, or customer leads here — those belong strictly in private sibling repo `YXDLBB/open-cad-fea-pro`.
2. **GPLv2 Process Isolation**: `Gmsh` and `CalculiX (ccx)` are GPLv2. Orchestration SDK, MCP/HTTP servers, benchmarks, and tests MUST NEVER import `gmsh` in the host process (`assert "gmsh" not in sys.modules`). Only `cae/mesher_worker.py` may import `gmsh`; invoke meshing via `mesh_step_assembly_isolated` and solving via `ccx` subprocesses over file contracts (`.step`, `.json`, `.npz`, `.inp`, `.frd`).
3. **Physics Verification & Reporting Integrity**:
   - Never fabricate simulation, optimization, or benchmark numbers; report only measured `ccx` / `Optuna` / `pytest` outputs.
   - Keep `p99.5` von Mises stress strictly **tetrahedral-volume-weighted** (`_volume_weighted_p995`), never unweighted nodal percentiles.
   - New/modified parametric CAD templates MUST pass all 4 B-Rep `hard_checks`, exact bbox/through-bore assertions, and visual multi-view inspection (`render_cad_multiview`).
   - Any benchmark task or HTTP `/tasks` schema change MUST explicitly expose `coordinate_constraints.locked_params` for load/BC faces to prevent `FATAL_WRONG_SURFACE`.
4. **Scope Stop-Loss**: Keep the stack strictly **Python + Docker + static HTML** (no Rust/Tauri, heavy multi-agent frameworks, or RAG/Homelab side-quests unless requested).
5. **Spec & Compound Discipline**: For changes touching 3+ files or public schemas, write a brief spec in `docs/specs/` before coding. After fixing a non-trivial bug, add a regression/invariant test and a short card in `docs/solutions/`.
