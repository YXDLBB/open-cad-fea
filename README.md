# open-cad-fea (`v0.5.0`)

Deterministic, headless open-source **Code-CAD + FEA + Optimization + MCP Self-Healing** kernel engineered for automated structural verification, multi-objective lightweighting, and physics-verifiable AI engineering.

## 1. Physics-Verified Accuracy (`C3D10` Quadratic Tets — Max Error `0.209%`)

Every release is automatically verified against closed-form solid mechanics theory via GPL-isolated `Gmsh` & `CalculiX` workers (acceptance gate `< 5.0%`; full report in [`docs/ANALYTICAL_VERIFICATION_REPORT.md`](docs/ANALYTICAL_VERIFICATION_REPORT.md)):

| Case | Verification Physics | CalculiX Card | Analytical | CalculiX FEA | Error | Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `C1_BENDING` | Timoshenko Cantilever Deflection (200 N) | `*STATIC` | 18.0150 mm | 17.9868 mm | **0.157%** | **PASS** |
| `C2_BUCKLING` | Euler Column Buckling Factor (1000 N ref) | `*BUCKLE` | 4.5829 × | 4.5737 × | **0.201%** | **PASS** |
| `C3A_TORSION_ANGLE` | Hollow Shaft Pure Twist Angle (50 N·m) | `*COUPLING+*DISTRIBUTING` | 0.0716 rad | 0.0716 rad | **0.001%** | **PASS** |
| `C3B_TORSION_VM` | Hollow Shaft Pure Torsion Outer von Mises | `*COUPLING+*DISTRIBUTING` | 77.1010 MPa | 77.0800 MPa | **0.027%** | **PASS** |
| `C3C_ECCENTRIC_FORCE` | 100 mm Overhung Remote Force Deflection | `*COUPLING+*DISTRIBUTING` | 23.3989 mm | 23.3499 mm | **0.209%** | **PASS** |
| `C4_MODAL_F1` | Cantilever 1st Natural Frequency | `*FREQUENCY` | 90.1490 Hz | 89.9620 Hz | **0.207%** | **PASS** |

![Analytical Verification Error Summary](docs/assets/analytical_error_summary.png)

## 2. Two-Stage Optuna Lightweighting (`-42.05%` Mass, `2.98%` Mesh-Indep PASS)

On the heavy-load servo L-bracket (`-1400 N` pull + `-900 N` overhung load + `42 N·m` RBE3 torque, `SF ≥ 2.50`, `disp ≤ 0.35 mm`, `f1 ≥ 2500 Hz`), 50 Optuna constrained TPE trials + Stage-3 refined `C3D10` mesh-independence verification achieved **-42.05% mass reduction** (`189.0 g → 109.5 g`, `SF = 3.17`, `disp = 0.321 mm`, `f1 = 3035.9 Hz`, refined `C3D10` stress deviation **`2.98% < 3.0%`**). Full report: [`docs/W3_L_BRACKET_OPTIMIZATION_REPORT.md`](docs/W3_L_BRACKET_OPTIMIZATION_REPORT.md).

![W3 Pareto Front and Convergence](docs/assets/w3_pareto_and_convergence.png)

## 3. `cad-fea-bench v1.0`, MCP Server & Closed-Loop Self-Healing (`+80.0 pp` Lift)

- **15-Task Industrial Benchmark** ([`bench/tasks_v1.jsonl`](bench/tasks_v1.jsonl)): Covers L-brackets, cantilever fixtures, and robotic reducer flanges across 6 engineering materials (`AL_6061_T6`, `AL_7075_T6`, `STEEL_45`, `PA66_GF30_COND`, `PA12_SLS`, `PETG_CF_FDM`), strictly separating `hard_checks` from `fatal_flaws` (100% blind catch rate on wrong surfaces, 1000× unit mismatch, floating solids, and Keep-In collisions).
- **Standard MCP Server (`ocf-mcp`) + Guardrail Skill** ([`skills/open-cad-fea/SKILL.md`](skills/open-cad-fea/SKILL.md)): Exposes guarded, structured-JSON-only CAD/FEA tools over stdio with timeout protection and 3D hotspot-to-feature mapping (zero raw solver log dumps into LLM context).
- **Closed-Loop Physics Self-Healing (`max_iters = 4`)**: Lifted 15-task pass rate from **`13.3%` (Pass@1) → `93.3%` (+80.0 pp)**, including recovering `CFB-002` from catastrophic failure (`SF = 0.46, disp = 4.56 mm`) to verified pass (`SF = 3.31, disp = 0.29 mm, 116.6 g`). Full report: [`docs/W8_CLOSED_LOOP_SELFHEAL_REPORT.md`](docs/W8_CLOSED_LOOP_SELFHEAL_REPORT.md).

![Pass@1 vs Closed-Loop Self-Healing](docs/assets/w8_selfheal_benchmark_chart.png)

## Key Architectural Guarantees
- **GPLv2 Worker Process Isolation**: `Gmsh` (`open_cad_fea.cae.mesher_worker`) and `CalculiX` (`ccx`) execute strictly in isolated child processes exchanging JSON/NPZ/STEP/INP/FRD contracts (`"gmsh" not in sys.modules` asserted in CI — see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)).
- **3 Built-In Parametric Industrial Templates**: `l-bracket`, `cantilever-fixture`, `reducer-flange` (each `< 0.8 s` build + 4 B-Rep `hard_checks` + RBE3 static + modal).
- **Deep-Dive Engineering Write-Up**: [`docs/articles/01_headless_cad_fea_optimization.md`](docs/articles/01_headless_cad_fea_optimization.md).

## Quick Start

```bash
sudo apt-get update && sudo apt-get install -y --no-install-recommends \
  calculix-ccx xvfb libgl1 libglu1-mesa libosmesa6 libxrender1 libxcursor1 \
  libxinerama1 libxft2 libxi6 libfontconfig1 libgomp1

uv sync --all-extras
source .venv/bin/activate

# 1. Verify toolchain and GPL worker isolation
ocf env-check

# 2. Build & solve all 3 industrial templates (B-Rep hard checks + RBE3 static + modal)
ocf build-example all --solve --out runs/all_templates

# 3. Run full 4-physics analytical verification suite (< 0.21% max error)
ocf benchmark --suite full --out runs/benchmark_4physics

# 4. Run 50-trial two-stage Optuna lightweighting + C3D10 mesh-independence audit
ocf optimize l-bracket --n-trials 50 --top-k-fine 2 --out runs/opt_l_bracket

# 5. List / grade / run closed-loop self-healing on cad-fea-bench v1.0 (15 tasks)
ocf bench-list
ocf bench-grade --mode reference --out runs/bench_ref
ocf bench-selfheal --policy physics --max-iters 4 --out runs/selfheal
# Or plug in any OpenAI-compatible LLM (GPT / Claude / Gemini / DeepSeek / Ollama):
# OPENAI_API_KEY=... ocf bench-selfheal --policy openai-compat --model gpt-4o-mini

# 6. Start standard MCP Server over stdio
ocf-mcp
```

## License
Orchestration SDK, templates, benchmark, and MCP server are licensed under **Apache-2.0**. Third-party GPLv2/LGPLv2.1 solver tools (`Gmsh`, `CalculiX`, `OCCT`) are isolated at process boundaries — see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
