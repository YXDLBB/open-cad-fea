# open-cad-fea

Deterministic, headless open-source **Code-CAD + FEA + Optimization** kernel engineered for automated structural verification, multi-objective lightweighting, and AI-in-the-loop mechanical engineering.

## Physics-Verified Accuracy (`v0.1.5`, `C3D10` Quadratic Tets)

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

## Two-Stage Lightweighting Optimization (`v0.2.0`)

On the heavy-load servo L-bracket (`-1400 N` pull + `-900 N` overhung load + `42 N·m` RBE3 torque, `SF ≥ 2.50`, `disp ≤ 0.35 mm`, `f1 ≥ 2500 Hz`), 50 Optuna constrained TPE trials + automatic `C3D10` mesh-independence verification achieved **-42.05% mass reduction** (`189.0 g → 109.5 g`, `SF = 3.17`, `disp = 0.321 mm`, `f1 = 3035.9 Hz`, refined `C3D10` stress deviation **`2.98% < 3.0%`**). Full report: [`docs/W3_L_BRACKET_OPTIMIZATION_REPORT.md`](docs/W3_L_BRACKET_OPTIMIZATION_REPORT.md).

![W3 Pareto Front and Convergence](docs/assets/w3_pareto_and_convergence.png)

## Key Design Principles
- **Deterministic B-Rep Geometry + Hard Checks**: Parametric `build123d` (OpenCASCADE) solid modeling gated by 4 mandatory B-Rep `hard_checks` (watertight/manifold, zero self-intersection, envelope limits, volume sanity).
- **Clean GPLv2 Worker Isolation**: `Gmsh` (`open_cad_fea.cae.mesher_worker`) and `CalculiX` (`ccx`) execute strictly in isolated child processes exchanging JSON/NPZ/STEP/INP/FRD contracts. Host orchestration code never imports `gmsh` in-process (see `THIRD_PARTY_NOTICES.md`).
- **Four Core Structural Solvers**: Multi-material linear static (`*STATIC`), eigenvalue buckling (`*BUCKLE`), natural frequency modal (`*FREQUENCY`), and remote force/torque coupling (`*COUPLING + *DISTRIBUTING` RBE3 & `*RIGID BODY` RBE2).
- **Declarative Surface Matching**: JSON-serializable `SurfaceRule` selectors match planar and cylindrical BC/load faces reliably across process boundaries and parametric edits.

## Quick Start

### 1. Local Linux / WSL2 (`uv`)
```bash
sudo apt-get update && sudo apt-get install -y --no-install-recommends \
  calculix-ccx xvfb libgl1 libglu1-mesa libosmesa6 libxrender1 libxcursor1 \
  libxinerama1 libxft2 libxi6 libfontconfig1 libgomp1

uv sync --all-extras
source .venv/bin/activate

# Verify toolchain and GPL worker isolation
ocf env-check

# Build Template #1 (NEMA-17 / servo L-bracket) -> STEP + STL + geometry_check.json + PNG (< 1s)
ocf build-example l-bracket --out runs/l_bracket_demo

# Build + run isolated Gmsh + CalculiX RBE3 motor torque static & modal solve
ocf build-example l-bracket --solve --out runs/l_bracket_fea

# Run full 4-physics analytical verification suite (< 5% error) + Markdown report + charts
ocf benchmark --suite full --out runs/benchmark_4physics
```

### 2. Docker Compose (Single-Command Reproducible Build)
```bash
docker compose run --rm ocf
```

## License
Orchestration SDK, templates, and schemas are licensed under **Apache-2.0**. Third-party GPLv2/LGPLv2.1 solver tools (`Gmsh`, `CalculiX`, `OCCT`) are isolated at process boundaries — see `THIRD_PARTY_NOTICES.md`.
