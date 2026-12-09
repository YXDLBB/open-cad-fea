"""Process-isolated client interface for Gmsh meshing (zero in-process GPL import)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from open_cad_fea.cae.mesh_data import MeshData, load_mesh_data
from open_cad_fea.schemas import BoxRefinement, SurfaceRule, VolumeSpec


def mesh_step_assembly_isolated(
    volumes: list[VolumeSpec],
    surface_rules: list[SurfaceRule],
    *,
    global_size_mm: float = 5.0,
    min_size_mm: float | None = None,
    element_order: int = 2,
    refinements: list[BoxRefinement] | None = None,
    conformal_fragment: bool = True,
    msh_output_path: Path | None = None,
    work_dir: Path | None = None,
    timeout_sec: int = 180,
) -> MeshData:
    """Invoke Gmsh strictly in an isolated child process using JSON/NPZ/STEP file contracts.

    This guarantees the caller process never imports `gmsh` in-process, preserving a clean
    GPLv2 process boundary and protecting the host against Gmsh segfaults or hangs.
    """
    tmp_ctx = tempfile.TemporaryDirectory(prefix="ocf_mesh_") if work_dir is None else None
    try:
        run_dir = Path(tmp_ctx.name) if tmp_ctx is not None else work_dir
        assert run_dir is not None
        run_dir.mkdir(parents=True, exist_ok=True)

        job_json = run_dir / "mesh_job.json"
        out_prefix = run_dir / "mesh_out"

        payload = {
            "volumes": [
                {
                    "name": v.name,
                    "step_path": str(v.step_path.resolve()),
                    "material_key": v.material_key,
                }
                for v in volumes
            ],
            "surface_rules": [r.model_dump(mode="json") for r in surface_rules],
            "global_size_mm": global_size_mm,
            "min_size_mm": min_size_mm,
            "element_order": element_order,
            "refinements": [b.model_dump(mode="json") for b in refinements] if refinements else None,
            "conformal_fragment": conformal_fragment,
            "msh_output_path": str(msh_output_path.resolve()) if msh_output_path else None,
        }
        job_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "open_cad_fea.cae.mesher_worker",
                str(job_json),
                str(out_prefix),
            ],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Isolated Gmsh worker failed (exit={proc.returncode}).\n"
                f"STDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
            )
        return load_mesh_data(out_prefix)
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()
