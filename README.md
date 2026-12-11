# open-cad-fea (`v0.6.0`)

Deterministic, headless open-source **Code-CAD + FEA + Optimization + MCP / HTTP Eval Self-Healing** kernel engineered for automated structural verification, multi-objective lightweighting, and physics-verifiable AI engineering.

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

## 2. Two-Stage Optuna Lightweighting (`-42.05%` Mass, Volume-Weighted `p99.5` `< 0.7%` Drift)

On the heavy-load servo L-bracket (`-1400 N` pull + `-900 N` overhung load + `42 N·m` RBE3 torque, `SF ≥ 2.50`, `disp ≤ 0.35 mm`, `f1 ≥ 2500 Hz`), 50 Optuna constrained TPE trials + Stage-3 refined `C3D10` mesh-independence verification achieved **-42.05% mass reduction** (`189.0 g → 109.5 g`, `SF = 3.17`, `disp = 0.321 mm`, `f1 = 3035.9 Hz`). Since `v0.5.1`, `p99.5` von Mises stress is **tetrahedral-volume-weighted** (`0.40%–0.64%` drift under 2× curvature-adaptive refinement). Full report: [`docs/W3_L_BRACKET_OPTIMIZATION_REPORT.md`](docs/W3_L_BRACKET_OPTIMIZATION_REPORT.md).

![W3 Pareto Front and Convergence](docs/assets/w3_pareto_and_convergence.png)

## 3. `cad-fea-bench v1.0`: 8-Model Real LLM Leaderboard (`6/8` Hit `100%` Closed-Loop)

Using the `v0.6.0` HTTP Evaluation API (`ocf eval-serve`) + surface coordinate guardrails (`v1.2`, **`0` `FATAL_WRONG_SURFACE` across 203 trajectories**) + `1200 s` timeout, 8 mainstream LLMs were benchmarked end-to-end across all 15 real `C3D10` industrial tasks ([`docs/W7_LLM_BENCHMARK_REPORT.md`](docs/W7_LLM_BENCHMARK_REPORT.md)):

| Rank | Model | Pass@1 | Closed-Loop (`≤ 4 iters`) | Lift | Avg Iters | Avg Mass | Fault Rate | Avg LLM Time |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **#1** | **`auto/glm-5.4`** | **`13/15` (`86.7%`)** | **`15/15` (`100.0%`)** | `+13.3 pp` | **`1.13`** | `219.2 g` | **`0.0%`** | **`23.1 s`** |
| **#2** | **`auto/hy4flash-free`** | `10/15` (`66.7%`) | **`15/15` (`100.0%`)** | `+33.3 pp` | `1.33` | `230.0 g` | `6.7%` | `104.6 s` |
| **#3** | **`workbuddy/kimi-k3.1-pro`** | `10/15` (`66.7%`) | **`15/15` (`100.0%`)** | `+33.3 pp` | `1.33` | `232.9 g` | `6.7%` | `104.8 s` |
| **#4** | **`workbuddy/glm-5.3-flash`** | `9/15` (`60.0%`) | **`15/15` (`100.0%`)** | `+40.0 pp` | `1.53` | `223.8 g` | **`0.0%`** | `53.0 s` |
| **#5** | **`auto/minimax-m4`** | `9/15` (`60.0%`) | **`15/15` (`100.0%`)** | `+40.0 pp` | `1.53` | `234.0 g` | `6.7%` | `82.6 s` |
| **#6** | **`auto/hy4std`** | `8/15` (`53.3%`) | **`15/15` (`100.0%`)** | **`+46.7 pp`** | `1.60` | `226.5 g` | `40.0%` | `894.9 s` |
| **#7** | **`opencode-zen/subq-savant-1.4-free`** | `11/15` (`73.3%`) | `14/15` (`93.3%`) | `+20.0 pp` | `1.21` | **`209.1 g`** | `6.7%` | `104.4 s` |
| **#8** | **`auto/deepseek-v4.1-flash`** | `6/15` (`40.0%`) | `11/15` (`73.3%`) | `+33.3 pp` | `1.82` | `235.8 g` | `60.0%` | `70.1 s` |

- **Diagnostic Baseline (`PhysicsDiagnosticPolicy`)**: Lifted 15-task pass rate from **`13.3%` (Pass@1) → `93.3%` (+80.0 pp)** ([`docs/W8_CLOSED_LOOP_SELFHEAL_REPORT.md`](docs/W8_CLOSED_LOOP_SELFHEAL_REPORT.md)).
- **Flagship Full-Assembly Showcase (`YXDLBB/smart-crutch v1.5.0`)**: Using the same HTTP eval contract on the ISO 11334-1 multi-material forearm crutch (`LC1/LC2/LC3` + 4 Keep-Ins + DFM + 1k-unit BOM), `auto/glm-5.4` achieved **zero-shot Pass@1 in `11.0 s` (`694.63 g`, `¥79.25`, 0 DFM warnings)** and `subq-savant-1.4-free` hit **Pass@1 (`686.18 g`, `¥78.97`)**.

![Pass@1 vs Closed-Loop Self-Healing](docs/assets/w8_selfheal_benchmark_chart.png)

## Key Architectural Guarantees
- **GPLv2 Worker Process Isolation**: `Gmsh` (`open_cad_fea.cae.mesher_worker`) and `CalculiX` (`ccx`) execute strictly in isolated child processes exchanging JSON/NPZ/STEP/INP/FRD contracts (`"gmsh" not in sys.modules` asserted in CI — see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)).
- **Dual Agent Interfaces**: Standard MCP stdio server (`ocf-mcp`) + lightweight HTTP eval API (`ocf eval-serve`, ready for n8n / NAS Docker via [`docker-compose.fnos.yml`](docker-compose.fnos.yml)) + strict [`skills/open-cad-fea/SKILL.md`](skills/open-cad-fea/SKILL.md) guardrails.
- **3 Built-In Parametric Industrial Templates**: `l-bracket`, `cantilever-fixture`, `reducer-flange` (each `< 0.8 s` build + 4 B-Rep `hard_checks` + RBE3 static + modal).
- **Engineering Deep-Dives**:
  - Article #1: [`docs/articles/01_headless_cad_fea_optimization.md`](docs/articles/01_headless_cad_fea_optimization.md)
  - Article #2: [`docs/articles/02_llm_cad_fea_8model_benchmark.md`](docs/articles/02_llm_cad_fea_8model_benchmark.md)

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
# Or plug in any OpenAI-compatible LLM (GPT / Claude / Gemini / DeepSeek / GLM / Ollama):
# OPENAI_API_KEY=... ocf bench-selfheal --policy openai-compat --model glm-5.4

# 6. Start standard MCP Server (stdio) or HTTP Eval API (for n8n / NAS Docker)
ocf-mcp
ocf eval-serve --host 0.0.0.0 --port 8765
# Or deploy via Docker on fnOS / Linux:
# docker compose -f docker-compose.fnos.yml up -d
```

## License
Orchestration SDK, templates, benchmark, HTTP API, and MCP server are licensed under **Apache-2.0**. Third-party GPLv2/LGPLv2.1 solver tools (`Gmsh`, `CalculiX`, `OCCT`) are isolated at process boundaries — see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
