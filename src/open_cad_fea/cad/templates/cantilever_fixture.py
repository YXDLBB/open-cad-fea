"""Parametric cantilever gripper / sensor mounting bracket template (Template #2).

Coordinate convention:
- Rear mounting flange lies at X in [0, mount_thick_mm], Y in [-mount_width/2, +mount_width/2],
  Z in [-mount_height/2, +mount_height/2], with 4 through mounting holes along X.
- Tapered pocketed I-beam cantilever arm extends from X = mount_thick_mm to X = total_len_mm - tip_len_mm.
- Distal payload pad sits at X in [total_len_mm - tip_len_mm, total_len_mm],
  Y in [-tip_width/2, +tip_width/2], Z in [-tip_height/2, +tip_height/2], with 4 bolt holes + center bore.
"""

from __future__ import annotations

import build123d as b3d
from pydantic import BaseModel, Field, model_validator

from open_cad_fea.schemas import SurfaceRule


class CantileverFixtureParams(BaseModel):
    """Parameter vector for a CNC / 3D-printed non-standard cantilever sensor/gripper arm."""

    total_len_mm: float = Field(default=140.0, ge=70.0, le=300.0)
    mount_thick_mm: float = Field(default=10.0, ge=5.0, le=25.0)
    mount_width_mm: float = Field(default=56.0, ge=36.0, le=140.0)
    mount_height_mm: float = Field(default=56.0, ge=36.0, le=140.0)
    arm_width_mm: float = Field(default=22.0, ge=10.0, le=60.0)
    arm_root_height_mm: float = Field(default=38.0, ge=16.0, le=90.0)
    arm_tip_height_mm: float = Field(default=20.0, ge=10.0, le=60.0)
    web_thick_mm: float = Field(default=5.0, ge=2.5, le=20.0)
    flange_wall_mm: float = Field(default=4.5, ge=2.5, le=15.0)
    tip_len_mm: float = Field(default=32.0, ge=18.0, le=80.0)
    tip_width_mm: float = Field(default=36.0, ge=22.0, le=100.0)
    mount_bolt_dia_mm: float = Field(default=6.6, ge=3.0, le=12.0)
    tip_bolt_dia_mm: float = Field(default=4.5, ge=2.5, le=10.0)
    tip_center_bore_mm: float = Field(default=10.0, ge=4.0, le=24.0)

    @model_validator(mode="after")
    def _validate_consistency(self) -> CantileverFixtureParams:
        if self.mount_thick_mm + self.tip_len_mm >= self.total_len_mm - 20.0:
            raise ValueError("Arm span between mount flange and tip pad must be >= 20 mm")
        if self.arm_root_height_mm > self.mount_height_mm:
            raise ValueError("arm_root_height_mm cannot exceed mount_height_mm")
        if self.arm_tip_height_mm > self.arm_root_height_mm:
            raise ValueError("arm_tip_height_mm should not exceed arm_root_height_mm")
        if self.web_thick_mm >= self.arm_width_mm - 2.0:
            raise ValueError("web_thick_mm must be smaller than arm_width_mm - 2.0 mm")
        if self.flange_wall_mm * 2.0 >= self.arm_tip_height_mm - 4.0:
            raise ValueError("flange_wall_mm leaves insufficient pocket height at arm tip")
        return self


def build_cantilever_fixture(params: CantileverFixtureParams | None = None) -> b3d.Part:
    """Build a watertight CNC-machinable tapered I-beam cantilever sensor/gripper fixture."""
    p = params or CantileverFixtureParams()

    # 1. Rear mounting flange: X in [0, mount_thick]
    rear_flange = b3d.Pos(p.mount_thick_mm / 2.0, 0.0, 0.0) * b3d.Box(
        p.mount_thick_mm, p.mount_width_mm, p.mount_height_mm
    )

    # 2. Tapered solid arm prism (in XZ plane, extruded along Y by ±arm_width/2)
    x_arm_start = p.mount_thick_mm - 1.0
    x_arm_end = p.total_len_mm - p.tip_len_mm + 1.0
    arm_pts = [
        b3d.Vector(x_arm_start, 0.0, -p.arm_root_height_mm / 2.0),
        b3d.Vector(x_arm_end, 0.0, -p.arm_tip_height_mm / 2.0),
        b3d.Vector(x_arm_end, 0.0, p.arm_tip_height_mm / 2.0),
        b3d.Vector(x_arm_start, 0.0, p.arm_root_height_mm / 2.0),
    ]
    arm_face = b3d.Face(b3d.Wire.make_polygon(arm_pts))
    arm_solid = b3d.extrude(arm_face, amount=p.arm_width_mm / 2.0, dir=(0.0, 1.0, 0.0), both=True)

    # 3. Distal payload mounting pad: X in [total_len - tip_len, total_len]
    tip_cx = p.total_len_mm - p.tip_len_mm / 2.0
    tip_pad = b3d.Pos(tip_cx, 0.0, 0.0) * b3d.Box(
        p.tip_len_mm, p.tip_width_mm, p.arm_tip_height_mm
    )

    body = rear_flange + arm_solid + tip_pad

    # 4. Symmetric CNC side lightening pockets on ±Y leaving central web_thick_mm & top/bottom flanges
    x_p0 = p.mount_thick_mm + 6.0
    x_p1 = p.total_len_mm - p.tip_len_mm - 6.0
    if x_p1 - x_p0 > 12.0:
        span = (p.total_len_mm - p.tip_len_mm) - p.mount_thick_mm
        t0 = (x_p0 - p.mount_thick_mm) / span
        t1 = (x_p1 - p.mount_thick_mm) / span
        h0 = (p.arm_root_height_mm * (1.0 - t0) + p.arm_tip_height_mm * t0) / 2.0 - p.flange_wall_mm
        h1 = (p.arm_root_height_mm * (1.0 - t1) + p.arm_tip_height_mm * t1) / 2.0 - p.flange_wall_mm
        if h0 > 2.5 and h1 > 2.5:
            pocket_pts = [
                b3d.Vector(x_p0, 0.0, -h0),
                b3d.Vector(x_p1, 0.0, -h1),
                b3d.Vector(x_p1, 0.0, h1),
                b3d.Vector(x_p0, 0.0, h0),
            ]
            pocket_face = b3d.Face(b3d.Wire.make_polygon(pocket_pts))
            pocket_depth = (p.arm_width_mm - p.web_thick_mm) / 2.0 + 2.0
            pos_pocket = b3d.Pos(0.0, p.web_thick_mm / 2.0, 0.0) * b3d.extrude(
                pocket_face, amount=pocket_depth, dir=(0.0, 1.0, 0.0)
            )
            neg_pocket = b3d.Pos(0.0, -p.web_thick_mm / 2.0, 0.0) * b3d.extrude(
                pocket_face, amount=pocket_depth, dir=(0.0, -1.0, 0.0)
            )
            body = body - pos_pocket - neg_pocket

    # 5. Four mounting bolt holes through rear flange (clear of arm root)
    by = p.mount_width_mm / 2.0 - 9.0
    bz = p.mount_height_mm / 2.0 - 9.0
    for sy in (-by, by):
        for sz in (-bz, bz):
            hole = (
                b3d.Pos(p.mount_thick_mm / 2.0, sy, sz)
                * b3d.Rot(0.0, 90.0, 0.0)
                * b3d.Cylinder(radius=p.mount_bolt_dia_mm / 2.0, height=p.mount_thick_mm + 4.0)
            )
            body = body - hole

    # 6. Distal payload pad vertical through holes (4× bolts + central alignment bore)
    cut_z = p.arm_tip_height_mm + 4.0
    body = body - (
        b3d.Pos(tip_cx, 0.0, 0.0) * b3d.Cylinder(radius=p.tip_center_bore_mm / 2.0, height=cut_z)
    )
    tx_off = p.tip_len_mm / 2.0 - 6.0
    ty_off = p.tip_width_mm / 2.0 - 6.0
    for sx in (-tx_off, tx_off):
        for sy in (-ty_off, ty_off):
            thole = b3d.Pos(tip_cx + sx, sy, 0.0) * b3d.Cylinder(
                radius=p.tip_bolt_dia_mm / 2.0, height=cut_z
            )
            body = body - thole

    return b3d.Part(children=[body.solids()[0]])


def cantilever_fixture_surface_rules(
    params: CantileverFixtureParams | None = None,
) -> list[SurfaceRule]:
    """Declarative SurfaceRules for fixed rear mounting plane and distal payload pad top face."""
    p = params or CantileverFixtureParams()
    return [
        SurfaceRule(name="MOUNT_BACK", axis="x", coord_mm=0.0, coord_tol_mm=0.05),
        SurfaceRule(
            name="TIP_PAD_TOP",
            axis="z",
            coord_mm=p.arm_tip_height_mm / 2.0,
            coord_tol_mm=0.05,
            bbox_min_mm=(p.total_len_mm - p.tip_len_mm - 0.5, None, None),
        ),
    ]
