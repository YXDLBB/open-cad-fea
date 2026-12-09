"""Headless off-screen PyVista & Matplotlib visualization helpers."""

from open_cad_fea.viz.renderer import (
    ensure_headless_display,
    mesh_to_pyvista_grid,
    render_analytical_error_chart,
    render_buckling_mode,
    render_cad_multiview,
    render_modal_mode,
    render_section_cutaway,
    render_static_stress,
)

__all__ = [
    "ensure_headless_display",
    "mesh_to_pyvista_grid",
    "render_analytical_error_chart",
    "render_buckling_mode",
    "render_cad_multiview",
    "render_modal_mode",
    "render_section_cutaway",
    "render_static_stress",
]
