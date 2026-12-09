"""Parametric planetary / harmonic reducer adapter flange template (Template #3).

Coordinate convention:
- Concentric rotation axis along Z, base bottom rests on Z = 0.
- Outer mounting flange sits at Z in [0, base_thick_mm], radius = outer_dia_mm / 2, with N outer bolts.
- Stepped central output boss rises to Z = total_height_mm, radius = boss_od_mm / 2, with central pilot
  bore and M inner mounting bolt holes.
- Radial stiffening ribs bridge the outer flange and stepped boss between outer bolt stations.
"""

from __future__ import annotations

import math

import build123d as b3d
from pydantic import BaseModel, Field, model_validator

from open_cad_fea.schemas import SurfaceRule


class ReducerFlangeParams(BaseModel):
    """Parameter vector for a robotics planetary/harmonic reducer output adapter flange."""

    outer_dia_mm: float = Field(default=92.0, ge=55.0, le=200.0)
    boss_od_mm: float = Field(default=54.0, ge=30.0, le=140.0)
    pilot_bore_dia_mm: float = Field(default=28.0, ge=10.0, le=90.0)
    base_thick_mm: float = Field(default=7.0, ge=3.5, le=20.0)
    total_height_mm: float = Field(default=22.0, ge=12.0, le=60.0)
    outer_pcd_mm: float = Field(default=76.0, ge=42.0, le=180.0)
    outer_bolt_count: int = Field(default=6, ge=4, le=12)
    outer_bolt_dia_mm: float = Field(default=5.5, ge=3.0, le=12.0)
    inner_pcd_mm: float = Field(default=41.0, ge=20.0, le=120.0)
    inner_bolt_count: int = Field(default=6, ge=4, le=12)
    inner_bolt_dia_mm: float = Field(default=4.5, ge=2.5, le=10.0)
    rib_thick_mm: float = Field(default=4.5, ge=2.5, le=12.0)

    @model_validator(mode="after")
    def _validate_consistency(self) -> ReducerFlangeParams:
        if self.boss_od_mm >= self.outer_pcd_mm - self.outer_bolt_dia_mm - 2.0:
            raise ValueError("boss_od_mm interferes with outer bolt circle")
        if self.pilot_bore_dia_mm >= self.inner_pcd_mm - self.inner_bolt_dia_mm - 2.0:
            raise ValueError("pilot_bore_dia_mm interferes with inner bolt circle")
        if self.inner_pcd_mm + self.inner_bolt_dia_mm + 2.0 >= self.boss_od_mm:
            raise ValueError("inner bolt circle exceeds boss_od_mm")
        if self.base_thick_mm >= self.total_height_mm - 4.0:
            raise ValueError("total_height_mm must exceed base_thick_mm by >= 4 mm")
        return self


def build_reducer_flange(params: ReducerFlangeParams | None = None) -> b3d.Part:
    """Build a watertight robotic reducer adapter flange with radial stiffening ribs."""
    p = params or ReducerFlangeParams()

    # 1. Outer base flange disc (Z in [0, base_thick])
    base = b3d.Cylinder(
        radius=p.outer_dia_mm / 2.0,
        height=p.base_thick_mm,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )

    # 2. Central stepped boss (Z in [0, total_height])
    boss = b3d.Cylinder(
        radius=p.boss_od_mm / 2.0,
        height=p.total_height_mm,
        align=(b3d.Align.CENTER, b3d.Align.CENTER, b3d.Align.MIN),
    )
    body = base + boss

    # 3. Radial triangular stiffening ribs placed mid-way between outer bolt holes
    r_in = p.boss_od_mm / 2.0 - 1.5
    r_out = p.outer_dia_mm / 2.0 - 2.5
    z_base = p.base_thick_mm - 0.5
    z_top = p.total_height_mm - 2.0
    rib_pts = [
        b3d.Vector(r_in, 0.0, z_base),
        b3d.Vector(r_out, 0.0, z_base),
        b3d.Vector(r_out, 0.0, p.base_thick_mm + 1.5),
        b3d.Vector(r_in + 1.5, 0.0, z_top),
        b3d.Vector(r_in, 0.0, z_top),
    ]
    rib_face = b3d.Face(b3d.Wire.make_polygon(rib_pts))
    rib_proto = b3d.extrude(rib_face, amount=p.rib_thick_mm / 2.0, dir=(0.0, 1.0, 0.0), both=True)

    step_deg = 360.0 / p.outer_bolt_count
    for i in range(p.outer_bolt_count):
        ang_deg = (i + 0.5) * step_deg  # Mid-way between outer bolt stations
        body = body + (b3d.Rot(0.0, 0.0, ang_deg) * rib_proto)

    # 4. Central through pilot bore (full Z span through base + boss)
    body = body - (
        b3d.Pos(0.0, 0.0, p.total_height_mm / 2.0)
        * b3d.Cylinder(
            radius=p.pilot_bore_dia_mm / 2.0,
            height=p.total_height_mm + 6.0,
        )
    )

    # 5. Outer bolt circle through base flange
    for i in range(p.outer_bolt_count):
        ang = math.radians(i * step_deg)
        bx = (p.outer_pcd_mm / 2.0) * math.cos(ang)
        by = (p.outer_pcd_mm / 2.0) * math.sin(ang)
        body = body - (
            b3d.Pos(bx, by, p.base_thick_mm / 2.0)
            * b3d.Cylinder(radius=p.outer_bolt_dia_mm / 2.0, height=p.base_thick_mm + 4.0)
        )

    # 6. Inner output bolt circle through central boss
    inner_step = 360.0 / p.inner_bolt_count
    for i in range(p.inner_bolt_count):
        ang = math.radians(i * inner_step)
        bx = (p.inner_pcd_mm / 2.0) * math.cos(ang)
        by = (p.inner_pcd_mm / 2.0) * math.sin(ang)
        body = body - (
            b3d.Pos(bx, by, p.total_height_mm / 2.0)
            * b3d.Cylinder(radius=p.inner_bolt_dia_mm / 2.0, height=p.total_height_mm + 4.0)
        )

    return b3d.Part(children=[body.solids()[0]])


def reducer_flange_surface_rules(params: ReducerFlangeParams | None = None) -> list[SurfaceRule]:
    """Declarative SurfaceRules for fixed flange bottom and top output boss face."""
    p = params or ReducerFlangeParams()
    return [
        SurfaceRule(name="FLANGE_BOTTOM", axis="z", coord_mm=0.0, coord_tol_mm=0.05),
        SurfaceRule(name="BOSS_TOP", axis="z", coord_mm=p.total_height_mm, coord_tol_mm=0.05),
    ]
