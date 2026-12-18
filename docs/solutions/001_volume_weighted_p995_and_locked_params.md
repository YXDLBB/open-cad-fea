---
id: SOL-001
tags: [fea, mesh-invariance, surface-bc, benchmark]
date: 2026-12-18
---
# Volume-Weighted p99.5 Stress & Locked Load/BC Coordinates

- **Symptom**:
  1. Unweighted nodal `p99.5` von Mises stress drifted significantly under curvature-adaptive mesh refinement.
  2. LLM agents optimizing benchmark tasks shifted load/BC face coordinates, causing `FATAL_WRONG_SURFACE`.
- **Root Cause**:
  1. High node density around fillets biased unweighted nodal percentiles.
  2. Task schemas omitted explicit `coordinate_constraints.locked_params` metadata.
- **Permanent Fix & Mechanical Guardrail**:
  1. Switched to tetrahedral-volume-weighted `_volume_weighted_p995` (`0.40%-0.64%` drift under 2x refinement).
  2. Added `coordinate_constraints.locked_params` to `bench/tasks_v1.jsonl` and enforced presence in `tests/test_architecture_invariants.py`.
