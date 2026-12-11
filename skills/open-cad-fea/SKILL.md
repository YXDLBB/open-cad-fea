---
name: open-cad-fea
description: Deterministic headless CAD + FEA + closed-loop structural self-healing guardrails for the open-cad-fea MCP Server and CLI.
---

# `open-cad-fea` Engineering Agent Guardrails

Use this skill whenever designing, auditing, or repairing mechanical structures via the `open-cad-fea` MCP server (`ocf-mcp`) or CLI (`ocf`).

## 1. Mandatory Unit System (SI-mm)
All geometry, loads, material properties, and diagnostics strictly follow:
- Length: **`mm`** (never meters — 1000x unit mismatch triggers `FATAL_UNIT_MISMATCH`)
- Force: **`N`**
- Moment / Torque: **`N·mm`** (`1 N·m = 1000 N·mm`)
- Stress / Young's Modulus: **`MPa`** (`N/mm²`)
- Mass: **`g`** | Frequency: **`Hz`**

## 2. Hard Operational Guardrails
1. **Never ingest raw solver logs**: Always consume the structured JSON returned by MCP tools (`evaluate_benchmark_candidate`, `build_template`, `check_step_geometry`). Never read raw `.frd`, `.inp`, or multi-thousand-line `ccx`/`gmsh` logs into LLM context.
2. **Pre-FEA B-Rep Gate**: Before running FEA on any custom STEP file, verify all 4 `hard_checks` (`watertight_manifold`, `valid_no_self_intersection`, `envelope_ok`, `volume_ok`).
3. **Max-Iteration Circuit Breaker**: Stop closed-loop self-healing after **at most 4 iterations** per task. If a task still fails after 4 iterations, escalate with the structured diagnostic summary instead of looping indefinitely.
4. **Structured Error Code Handling**:
   - `ERR_INVALID_PARAMS`: Parameter violated physical consistency bounds (e.g., gusset hits bolt holes). Fix the violating parameter using the Pydantic error message before retrying.
   - `FATAL_KEEPIN_COLLISION`: Retract protruding gussets/flanges outside the keep-in box coordinates immediately.
   - `FATAL_WRONG_SURFACE`: Verify coordinate system conventions (`BASE_BOTTOM` at `Z=0`, `MOTOR_FACE` at `X=0`, `MOUNT_BACK` at `X=0`, `FLANGE_BOTTOM` at `Z=0`) and strictly respect task `coordinate_constraints.locked_params`:
     - **`cantilever_fixture`**: Distal pad top face `TIP_PAD_TOP` lies at `Z = arm_tip_height_mm / 2` and `X ∈ [total_len_mm - tip_len_mm, total_len_mm]`. Keep `arm_tip_height_mm = 20.0 mm` (when `TIP_PAD_TOP` expects `Z = 10.0 ± 0.05 mm`) and keep `total_len_mm` at the required span (`140.0 mm` or `180.0 mm`) so the pad stays inside `bbox_min_mm`.
     - **`reducer_flange`**: Top output face `BOSS_TOP` lies at `Z = total_height_mm`. Keep `total_height_mm` locked to the exact `load_surface.coord_mm` (`22.0 mm` for standard Ø92×22 flanges, `17.0 mm` for compact `CFB-014`).
     - **`l_bracket`**: `BASE_BOTTOM` is at `Z = 0`, `MOTOR_FACE` is at `X = 0`; when a Keep-In clearance box exists, ensure `flange_thick_mm + gusset_len_mm <= keep_in.xmin` and `base_thick_mm <= keep_in.zmin`.
   - `FATAL_FLOATING_SOLID`: Ensure all ribs/bosses overlap main bodies by ≥ `0.5 mm` before boolean union.

## 3. Closed-Loop Physics Self-Healing Protocol
For each iteration `k = 0 .. 3`:
1. Call `evaluate_benchmark_candidate(task_id, params)` and inspect `data.passed`, `data.fatal_flaws`, `data.failing_checks`, `data.metrics`, `data.hotspots`, and `data.repair_hints`.
2. If `passed == true`, terminate immediately and report final metrics.
3. Prioritize fixes in strict engineering order:
   - **Priority 1 (Fatal/Geometry)**: Fix `FATAL_KEEPIN_COLLISION` and `envelope_ok` first.
   - **Priority 2 (Structural Safety & Stiffness)**: If `sf_ok`, `disp_ok`, or `modal_ok` failed, reinforce the specific `feature_zone` listed in `hotspots` (stretch `gusset_height_mm` / `arm_root_height_mm` before blindly thickening heavy plates!).
   - **Priority 3 (Mass Budget)**: If `mass_ok` failed while `sf_p995` has margin, trim low-stress thickness (`base_thick_mm`, `web_thick_mm`, `mount_thick_mm`, `base_len_mm`).
