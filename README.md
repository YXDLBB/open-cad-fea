# open-cad-fea

Deterministic, headless open-source **Code-CAD + FEA + Optimization** kernel engineered for automated structural verification, multi-objective lightweighting, and AI-in-the-loop mechanical engineering.

## Key Design Principles
- **Deterministic B-Rep Geometry + Hard Checks**: Parametric `build123d` (OpenCASCADE) solid modeling gated by 4 mandatory B-Rep `hard_checks` (watertight/manifold, zero self-intersection, envelope limits, volume sanity).
- **Clean GPLv2 Worker Isolation**: `Gmsh` (`open_cad_fea.cae.mesher_worker`) and `CalculiX` (`ccx`) execute strictly in isolated child processes exchanging JSON/NPZ/STEP/INP/FRD contracts. Host orchestration code never imports `gmsh` in-process (see `THIRD_PARTY_NOTICES.md`).
- **Declarative Surface Matching**: JSON-serializable `SurfaceRule` selectors match planar and cylindrical BC/load faces reliably across process boundaries and parametric edits.
- **Physics-Verified Accuracy**: Ships with a closed-form Timoshenko cantilever bending + Euler buckling quadratic `C3D10` benchmark (< 5% error).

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

# Build Template #1 (NEMA-17 / servo L-bracket) -> STEP + STL + geometry_check.json + PNG (< 5s)
ocf build-example l-bracket --out runs/l_bracket_demo

# Build + run isolated Gmsh & CalculiX static solve
ocf build-example l-bracket --solve --out runs/l_bracket_fea

# Run analytical cantilever bending & Euler buckling C3D10 verification (< 5% error)
ocf benchmark --profile low_mem --out runs/benchmark
```

### 2. Docker Compose (Single-Command Reproducible Build)
```bash
docker compose run --rm ocf
```

## License
Orchestration SDK, templates, and schemas are licensed under **Apache-2.0**. Third-party GPLv2/LGPLv2.1 solver tools (`Gmsh`, `CalculiX`, `OCCT`) are isolated at process boundaries — see `THIRD_PARTY_NOTICES.md`.
