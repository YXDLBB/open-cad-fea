"""Domain-agnostic Pydantic schemas and YAML configuration loaders for open-cad-fea."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class MaterialSpec(BaseModel):
    """Isotropic linear-elastic material definition (SI-mm unit system)."""

    name: str
    E_mpa: float = Field(..., gt=0)
    nu: float = Field(..., gt=0, lt=0.5)
    density_kg_m3: float = Field(..., gt=0)
    allowable_stress_mpa: float = Field(..., gt=0)
    target_sf_static: float = Field(default=2.0, gt=0)
    unit_cost_rmb_per_kg: float = Field(default=0.0, ge=0)

    @property
    def density_tonne_mm3(self) -> float:
        """Convert kg/m^3 to CalculiX mm-N-tonne consistent units (tonne/mm^3)."""
        return self.density_kg_m3 * 1e-12


class MeshPreset(BaseModel):
    """Mesh density and element-order preset."""

    element_order: Literal[1, 2] = 2
    global_size_mm: float = Field(..., gt=0)
    local_size_mm: float = Field(..., gt=0)
    max_elements: int = Field(..., gt=100)


class ComputeProfile(BaseModel):
    """Compute resource limits for low-memory cloud VMs or multi-core workstations."""

    description: str
    ccx_threads: int = Field(..., ge=1)
    optuna_n_jobs: int = Field(..., ge=1)
    fast_mesh: MeshPreset
    fine_mesh: MeshPreset
    solver_timeout_sec: int = Field(default=300, ge=10)


class VolumeSpec(BaseModel):
    """Named solid STEP input to be meshed and assigned a material."""

    name: str
    step_path: Path
    material_key: str


class SurfaceRule(BaseModel):
    """JSON-serializable geometric rule for selecting boundary surfaces across worker boundaries.

    All specified clauses are combined with logical AND.
    """

    name: str
    axis: Literal["x", "y", "z"] | None = None
    coord_mm: float | None = None
    coord_tol_mm: float = Field(default=0.05, gt=0)
    bbox_min_mm: tuple[float | None, float | None, float | None] | None = None
    bbox_max_mm: tuple[float | None, float | None, float | None] | None = None
    min_area_mm2: float | None = None
    max_area_mm2: float | None = None
    cylindrical_axis: Literal["x", "y", "z"] | None = None
    axis_center_mm: tuple[float, float] | None = None
    axis_tol_mm: float = Field(default=0.25, gt=0)
    radius_mm: float | None = None
    radius_tol_mm: float = Field(default=0.25, gt=0)

    def matches(
        self,
        bbox: tuple[float, float, float, float, float, float],
        com: tuple[float, float, float],
        area: float,
    ) -> bool:
        """Evaluate whether a surface with (bbox, center_of_mass, area) matches this rule."""
        if self.min_area_mm2 is not None and area < self.min_area_mm2:
            return False
        if self.max_area_mm2 is not None and area > self.max_area_mm2:
            return False

        if self.axis is not None and self.coord_mm is not None:
            idx = {"x": 0, "y": 1, "z": 2}[self.axis]
            thickness = abs(bbox[idx + 3] - bbox[idx])
            if thickness > self.coord_tol_mm:
                return False
            if abs(com[idx] - self.coord_mm) > self.coord_tol_mm:
                return False

        if self.bbox_min_mm is not None:
            for i, bound in enumerate(self.bbox_min_mm):
                if bound is not None and com[i] < bound:
                    return False

        if self.bbox_max_mm is not None:
            for i, bound in enumerate(self.bbox_max_mm):
                if bound is not None and com[i] > bound:
                    return False

        if self.cylindrical_axis is not None:
            ax_idx = {"x": 0, "y": 1, "z": 2}[self.cylindrical_axis]
            other_idxs = [i for i in (0, 1, 2) if i != ax_idx]
            # Face must have non-trivial span along the cylinder axis
            if abs(bbox[ax_idx + 3] - bbox[ax_idx]) <= self.coord_tol_mm:
                return False
            c0 = 0.5 * (bbox[other_idxs[0]] + bbox[other_idxs[0] + 3])
            c1 = 0.5 * (bbox[other_idxs[1]] + bbox[other_idxs[1] + 3])
            if self.axis_center_mm is not None and (
                abs(c0 - self.axis_center_mm[0]) > self.axis_tol_mm
                or abs(c1 - self.axis_center_mm[1]) > self.axis_tol_mm
            ):
                return False
            if self.radius_mm is not None:
                r0 = 0.5 * (bbox[other_idxs[0] + 3] - bbox[other_idxs[0]])
                r1 = 0.5 * (bbox[other_idxs[1] + 3] - bbox[other_idxs[1]])
                if (
                    abs(r0 - self.radius_mm) > self.radius_tol_mm
                    or abs(r1 - self.radius_mm) > self.radius_tol_mm
                ):
                    return False

        return True


class BoxRefinement(BaseModel):
    """Local 3D mesh refinement box."""

    xmin: float
    ymin: float
    zmin: float
    xmax: float
    ymax: float
    zmax: float
    size_in_mm: float = Field(..., gt=0)
    size_out_mm: float = Field(..., gt=0)
    thickness_mm: float = Field(default=15.0, gt=0)


class BoundaryCondition(BaseModel):
    """Dirichlet nodal displacement constraint."""

    node_set: str
    dof_start: int = Field(..., ge=1, le=6)
    dof_end: int = Field(..., ge=1, le=6)
    value: float = 0.0


class DistributedForceLoad(BaseModel):
    """Total force vector (N) distributed equally across a surface node set."""

    node_set: str
    fx: float = 0.0
    fy: float = 0.0
    fz: float = 0.0


class RemoteForceTorqueLoad(BaseModel):
    """Remote force (N) and torque/moment (N*mm) applied via a reference node coupled to a surface.

    - `coupling_type="distributing"` (RBE3): Uses CalculiX `*COUPLING` + `*DISTRIBUTING` on
      automatically extracted element faces (`*SURFACE, TYPE=ELEMENT`). Transfers eccentric
      forces and torques accurately without artificially stiffening the coupled surface.
    - `coupling_type="kinematic"` (RBE2): Uses CalculiX `*RIGID BODY` with dedicated REF and
      ROT nodes, modeling a rigid bolted flange or shaft collar.
    """

    node_set: str
    ref_point_mm: tuple[float, float, float] | None = None
    fx: float = 0.0
    fy: float = 0.0
    fz: float = 0.0
    mx_nmm: float = 0.0
    my_nmm: float = 0.0
    mz_nmm: float = 0.0
    coupling_type: Literal["distributing", "kinematic"] = "distributing"


class GeometryCheckReport(BaseModel):
    """Structured B-Rep hard-check report (watertight, zero self-intersection, envelope, volume)."""

    part_name: str
    passed: bool
    watertight_manifold: bool
    valid_no_self_intersection: bool
    envelope_ok: bool
    volume_ok: bool
    solid_count: int
    shell_count: int
    free_edge_count: int
    non_manifold_edge_count: int
    bbox_min_mm: tuple[float, float, float]
    bbox_max_mm: tuple[float, float, float]
    dimensions_mm: tuple[float, float, float]
    volume_mm3: float
    surface_area_mm2: float
    mass_g: float | None = None
    elapsed_sec: float = 0.0
    violations: list[str] = Field(default_factory=list)


def get_project_root() -> Path:
    """Resolve repository root directory (works for editable installs and containerized /workspace)."""
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "configs").exists():
        return candidate
    cwd = Path.cwd()
    if (cwd / "configs").exists():
        return cwd
    return candidate


def load_materials(path: Path | None = None) -> dict[str, MaterialSpec]:
    """Load material definitions from YAML."""
    cfg_path = path or (get_project_root() / "configs" / "materials.yaml")
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    return {k: MaterialSpec(**v) for k, v in data["materials"].items()}


def load_compute_profile(
    profile_name: str = "low_mem", path: Path | None = None
) -> ComputeProfile:
    """Load a named compute profile from YAML."""
    cfg_path = path or (get_project_root() / "configs" / "compute_profiles.yaml")
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if profile_name not in data["profiles"]:
        raise ValueError(
            f"Unknown compute profile '{profile_name}'. Available: {list(data['profiles'])}"
        )
    return ComputeProfile(**data["profiles"][profile_name])
