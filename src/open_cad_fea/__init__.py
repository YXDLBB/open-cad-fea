"""open-cad-fea: Headless deterministic CAD + FEA + optimization kernel."""

from open_cad_fea.schemas import (
    BoundaryCondition,
    BoxRefinement,
    ComputeProfile,
    DistributedForceLoad,
    GeometryCheckReport,
    MaterialSpec,
    MeshPreset,
    RemoteForceTorqueLoad,
    SurfaceRule,
    VolumeSpec,
    load_compute_profile,
    load_materials,
)

__version__ = "0.5.0"

__all__ = [
    "BoundaryCondition",
    "BoxRefinement",
    "ComputeProfile",
    "DistributedForceLoad",
    "GeometryCheckReport",
    "MaterialSpec",
    "MeshPreset",
    "RemoteForceTorqueLoad",
    "SurfaceRule",
    "VolumeSpec",
    "__version__",
    "load_compute_profile",
    "load_materials",
]
