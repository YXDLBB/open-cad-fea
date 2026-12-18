# Spec: <Feature / Refactor Title>

- **Date**: YYYY-MM-DD
- **Scope**: `<modules / files touched>`
- **Risk Level**: Low / Medium / High (cross-repo or schema change)

## 1. Objective & Non-Goals
- **Goal**: What user or engineering capability is being added/changed?
- **Non-Goals**: What is explicitly out of scope?

## 2. Interface / Schema / File Contract Changes
- Public schemas, CLI flags, HTTP endpoints, or CAD template parameters affected.
- Any `coordinate_constraints.locked_params` updates (mandatory for load/BC faces).

## 3. Locked Invariants
- GPLv2 isolation (`gmsh` only in `cae/mesher_worker.py`).
- Volume-weighted `p99.5` stress invariance & 4 B-Rep `hard_checks`.
- Backward compatibility for sibling repo `open-cad-fea-pro`.

## 4. Acceptance Criteria & TDD Plan (Write Failing Tests First)
- [ ] Unit / invariant test: `...`
- [ ] Physics / render verification (if applicable): `...`
- [ ] Gate command: `bash scripts/verify.sh`
