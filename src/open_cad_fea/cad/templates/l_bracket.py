"""Parametric L-shaped motor/servo mounting bracket template (Template #1).

Coordinate convention:
- Base plate lies on Z in [0, base_thick_mm], X in [0, base_len_mm], Y in [-width/2, +width/2].
- Vertical motor flange stands at X in [0, flange_thick_mm], Z in [0, flange_height_mm].
- Two triangular side gusset ribs brace the inner L-corner at Y = ±(width/2 - gusset_thick/2).
- Motor pilot bore and 4-bolt pattern are centered at (Y=0, Z=motor_center_z_mm) on the vertical flange.
- Base plate carries 4 through mounting holes.
"""

from __future__ import annotations

import build123d as b3d
from pydantic import BaseModel, Field, model_validator

from open_cad_fea.schemas import SurfaceRule


class LBracketParams(BaseModel):
    """Parameter vector for a CNC / 3D-printed NEMA-17 / 42-servo L-bracket."""

    base_len_mm: float = Field(default=68.0, ge=35.0, le=200.0)
    width_mm: float = Field(default=58.0, ge=42.0, le=180.0)
    flange_height_mm: float = Field(default=72.0, ge=48.0, le=200.0)
    base_thick_mm: float = Field(default=7.0, ge=3.0, le=25.0)
    flange_thick_mm: float = Field(default=7.0, ge=3.0, le=25.0)
    gusset_thick_mm: float = Field(default=5.0, ge=2.0, le=18.0)
    gusset_len_mm: float = Field(default=38.0, ge=10.0, le=150.0)
    gusset_height_mm: float = Field(default=46.0, ge=10.0, le=150.0)
    root_fillet_r_mm: float = Field(default=3.0, ge=0.0, le=12.0)

    # NEMA-17 standard interface on vertical flange
    motor_pilot_dia_mm: float = Field(default=22.2, ge=10.0, le=80.0)
    motor_bolt_spacing_mm: float = Field(default=31.0, ge=16.0, le=100.0)
    motor_bolt_dia_mm: float = Field(default=3.4, ge=2.0, le=12.0)
    motor_center_z_mm: float = Field(default=44.0, ge=20.0, le=160.0)

    # Base plate 4-bolt mounting interface
    base_bolt_dia_mm: float = Field(default=6.6, ge=3.0, le=14.0)
    base_bolt_edge_margin_mm: float = Field(default=12.0, ge=6.0, le=30.0)

    @model_validator(mode="after")
    def _validate_consistency(self) -> LBracketParams:
        if self.flange_thick_mm + self.gusset_len_mm > self.base_len_mm - 1.0:
            raise ValueError("flange_thick_mm + gusset_len_mm must fit inside base_len_mm")
        if self.base_thick_mm + self.gusset_height_mm > self.flange_height_mm - 1.0:
            raise ValueError("base_thick_mm + gusset_height_mm must fit inside flange_height_mm")
        if self.gusset_thick_mm * 2.0 >= self.width_mm - self.motor_bolt_spacing_mm - self.motor_bolt_dia_mm - 2.0:
            raise ValueError("gusset_thick_mm interferes with motor bolt holes")
        if self.motor_center_z_mm + self.motor_bolt_spacing_mm / 2.0 + self.motor_bolt_dia_mm > self.flange_height_mm - 2.0:
            raise ValueError("motor bolt pattern exceeds flange_height_mm")
        if self.motor_center_z_mm - self.motor_bolt_spacing_mm / 2.0 - self.motor_bolt_dia_mm < self.base_thick_mm + 2.0:
            raise ValueError("motor bolt pattern intersects base plate")
        return self


def build_l_bracket(params: LBracketParams | None = None) -> b3d.Part:
    """Build a watertight, CNC-manufacturable parametric L-bracket solid."""
    p = params or LBracketParams()

    # 1. Base plate: X in [0, base_len], Y in [-width/2, +width/2], Z in [0, base_thick]
    base = b3d.Pos(p.base_len_mm / 2.0, 0.0, p.base_thick_mm / 2.0) * b3d.Box(
        p.base_len_mm, p.width_mm, p.base_thick_mm
    )

    # 2. Vertical flange: X in [0, flange_thick], Y in [-width/2, +width/2], Z in [0, flange_height]
    flange = b3d.Pos(p.flange_thick_mm / 2.0, 0.0, p.flange_height_mm / 2.0) * b3d.Box(
        p.flange_thick_mm, p.width_mm, p.flange_height_mm
    )

    body = base + flange

    # 3. Inner root fillet along the horizontal bend line (X = flange_thick, Z = base_thick)
    if p.root_fillet_r_mm > 0.0:
        inner_edges = [
            e
            for e in body.edges()
            if abs(e.center().X - p.flange_thick_mm) < 0.1
            and abs(e.center().Z - p.base_thick_mm) < 0.1
            and abs(e.length - p.width_mm) < 0.2
        ]
        if inner_edges:
            body = b3d.fillet(inner_edges, radius=p.root_fillet_r_mm)

    # 4. Pair of side triangular gusset ribs flush with Y = ±width/2 (standing in XZ plane)
    x0 = p.flange_thick_mm
    z0 = p.base_thick_mm
    # Overlap slightly into base & flange (0.5 mm) so boolean union is guaranteed watertight
    gusset_pts_3d = [
        b3d.Vector(x0 - 0.5, 0.0, z0 - 0.5),
        b3d.Vector(x0 + p.gusset_len_mm, 0.0, z0 - 0.5),
        b3d.Vector(x0 + p.gusset_len_mm, 0.0, z0 + 2.0),
        b3d.Vector(x0 + 2.0, 0.0, z0 + p.gusset_height_mm),
        b3d.Vector(x0 - 0.5, 0.0, z0 + p.gusset_height_mm),
    ]
    gusset_wire = b3d.Wire.make_polygon(gusset_pts_3d)
    gusset_face = b3d.Face(gusset_wire)
    gusset_solid = b3d.extrude(
        gusset_face, amount=p.gusset_thick_mm / 2.0, dir=(0.0, 1.0, 0.0), both=True
    )

    y_rib = p.width_mm / 2.0 - p.gusset_thick_mm / 2.0
    body = body + (b3d.Pos(0.0, y_rib, 0.0) * gusset_solid)
    body = body + (b3d.Pos(0.0, -y_rib, 0.0) * gusset_solid)

    # 5. Motor pilot bore + 4 mounting holes through the vertical flange along X
    cut_len = p.flange_thick_mm + 4.0
    pilot_cut = (
        b3d.Pos(p.flange_thick_mm / 2.0, 0.0, p.motor_center_z_mm)
        * b3d.Rot(0.0, 90.0, 0.0)
        * b3d.Cylinder(radius=p.motor_pilot_dia_mm / 2.0, height=cut_len)
    )
    body = body - pilot_cut

    half_s = p.motor_bolt_spacing_mm / 2.0
    for sy in (-half_s, half_s):
        for sz in (-half_s, half_s):
            bolt_cut = (
                b3d.Pos(p.flange_thick_mm / 2.0, sy, p.motor_center_z_mm + sz)
                * b3d.Rot(0.0, 90.0, 0.0)
                * b3d.Cylinder(radius=p.motor_bolt_dia_mm / 2.0, height=cut_len)
            )
            body = body - bolt_cut

    # 6. Base plate 4 mounting holes along Z (clear of flange and side gussets)
    x_front = p.base_len_mm - p.base_bolt_edge_margin_mm
    x_rear = max(p.flange_thick_mm + p.root_fillet_r_mm + p.base_bolt_dia_mm / 2.0 + 5.0, p.base_len_mm * 0.40)
    y_hole = p.width_mm / 2.0 - p.gusset_thick_mm - p.base_bolt_dia_mm / 2.0 - 4.5
    base_cut_h = p.base_thick_mm + 4.0
    for bx in (x_rear, x_front):
        for by in (-y_hole, y_hole):
            hole = b3d.Pos(bx, by, p.base_thick_mm / 2.0) * b3d.Cylinder(
                radius=p.base_bolt_dia_mm / 2.0, height=base_cut_h
            )
            body = body - hole

    return b3d.Part(children=[body.solids()[0]])


def l_bracket_surface_rules(params: LBracketParams | None = None) -> list[SurfaceRule]:
    """Declarative SurfaceRules for fixed base bottom and vertical motor mounting face."""
    p = params or LBracketParams()
    return [
        SurfaceRule(
            name="BASE_BOTTOM",
            axis="z",
            coord_mm=0.0,
            coord_tol_mm=0.05,
        ),
        SurfaceRule(
            name="MOTOR_FACE",
            axis="x",
            coord_mm=0.0,
            coord_tol_mm=0.05,
            bbox_min_mm=(None, None, p.base_thick_mm),
        ),
    ]
