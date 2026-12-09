"""Pydantic schemas for cad-fea-bench v1.0 JSONL tasks and structured grading outputs."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from open_cad_fea.schemas import RemoteForceTorqueLoad, SurfaceRule


class KeepInBoxSpec(BaseModel):
    """Axis-aligned keep-out / clearance corridor that the structural solid must not intersect."""

    name: str
    xmin: float
    ymin: float
    zmin: float
    xmax: float
    ymax: float
    zmax: float


class BenchmarkTask(BaseModel):
    """Single physics-verifiable mechanical design task in cad-fea-bench JSONL format."""

    task_id: str
    category: Literal["l_bracket", "cantilever_fixture", "reducer_flange"]
    difficulty: Literal["easy", "medium", "hard"]
    title: str
    prompt: str
    material_key: str
    envelope_min_mm: tuple[float, float, float]
    envelope_max_mm: tuple[float, float, float]
    max_mass_g: float = Field(..., gt=0)
    min_sf_p995: float = Field(..., gt=0)
    max_disp_mm: float = Field(..., gt=0)
    min_f1_hz: float | None = None
    fixed_surface: SurfaceRule
    load_surface: SurfaceRule
    expected_fixed_min_area_mm2: float = Field(default=50.0, gt=0)
    expected_load_min_area_mm2: float = Field(default=50.0, gt=0)
    remote_load: RemoteForceTorqueLoad
    keep_in_boxes: list[KeepInBoxSpec] = Field(default_factory=list)
    reference_params: dict[str, Any]
    naive_pass1_params: dict[str, Any]
