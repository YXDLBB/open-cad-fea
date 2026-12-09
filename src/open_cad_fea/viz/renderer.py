"""Headless PyVista 3D renderer for CAD assemblies, von Mises contours, and buckling modes."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pyvista as pv

from open_cad_fea.cae.calculix import BucklingFeaResult, ModalFeaResult, StaticFeaResult
from open_cad_fea.cae.mesh_data import MeshData

_XVFB_STARTED = False


def ensure_headless_display() -> None:
    """Configure PyVista for off-screen rendering and start Xvfb if needed."""
    global _XVFB_STARTED
    pv.OFF_SCREEN = True
    if not os.environ.get("DISPLAY") and not _XVFB_STARTED:
        try:
            pv.start_xvfb(wait=0.5)
            _XVFB_STARTED = True
        except OSError:
            pass


def mesh_to_pyvista_grid(
    mesh: MeshData,
    displacements: dict[int, tuple[float, float, float]] | None = None,
    von_mises: dict[int, float] | None = None,
    warp_scale: float = 0.0,
) -> pv.UnstructuredGrid:
    """Convert MeshData and optional FEA nodal fields into a PyVista UnstructuredGrid."""
    sorted_nids = sorted(mesh.nodes.keys())
    nid_to_idx = {nid: idx for idx, nid in enumerate(sorted_nids)}

    pts = np.array([mesh.nodes[nid] for nid in sorted_nids], dtype=float)
    disp_arr = np.zeros_like(pts)
    if displacements:
        for nid, (dx, dy, dz) in displacements.items():
            idx = nid_to_idx.get(nid)
            if idx is not None:
                disp_arr[idx] = (dx, dy, dz)

    pts_warped = pts + warp_scale * disp_arr if (warp_scale != 0.0 and displacements) else pts

    is_quad = mesh.element_type == "C3D10"
    n_per_cell = 10 if is_quad else 4
    vtk_cell_type = pv.CellType.QUADRATIC_TETRA if is_quad else pv.CellType.TETRA

    sorted_eids = sorted(mesh.elements.keys())
    cells_list: list[int] = []
    for eid in sorted_eids:
        conn = mesh.elements[eid]
        cells_list.append(n_per_cell)
        cells_list.extend(nid_to_idx[nid] for nid in conn)

    cells = np.asarray(cells_list, dtype=np.int64)
    cell_types = np.full(len(sorted_eids), vtk_cell_type, dtype=np.uint8)
    grid = pv.UnstructuredGrid(cells, cell_types, pts_warped)

    if displacements:
        grid.point_data["disp_vec_mm"] = disp_arr
        grid.point_data["disp_mag_mm"] = np.linalg.norm(disp_arr, axis=1)

    if von_mises:
        vm_arr = np.array([von_mises.get(nid, 0.0) for nid in sorted_nids], dtype=float)
        grid.point_data["von_mises_mpa"] = vm_arr

    eid_to_mat_idx: dict[int, int] = {}
    for mat_i, (_, eids) in enumerate(mesh.volume_element_sets.items()):
        for eid in eids:
            eid_to_mat_idx[eid] = mat_i
    grid.cell_data["region_id"] = np.array(
        [eid_to_mat_idx.get(eid, 0) for eid in sorted_eids], dtype=np.int32
    )
    return grid


def render_cad_multiview(
    stl_parts: list[tuple[str, Path, str]],
    output_png: Path,
    *,
    title: str = "CAD Assembly Multi-View",
    window_size: tuple[int, int] = (1400, 900),
) -> Path:
    """Render a 2x2 multi-view PNG (Isometric, Front, Side, Top) from STL parts."""
    ensure_headless_display()
    output_png.parent.mkdir(parents=True, exist_ok=True)

    plotter = pv.Plotter(shape=(2, 2), off_screen=True, window_size=window_size)
    plotter.set_background("white")

    views = [
        (0, 0, "Isometric", "iso"),
        (0, 1, "Front (XZ)", "xz"),
        (1, 0, "Side (YZ)", "yz"),
        (1, 1, "Top (XY)", "xy"),
    ]

    meshes = [(name, pv.read(str(path)), color) for name, path, color in stl_parts]

    for row, col, label, cam in views:
        plotter.subplot(row, col)
        plotter.add_text(
            f"{title} — {label}" if (row, col) == (0, 0) else label,
            font_size=10,
            color="black",
        )
        for name, m, color in meshes:
            opacity = 0.35 if "keepin" in name.lower() else 1.0
            plotter.add_mesh(
                m,
                color=color,
                opacity=opacity,
                smooth_shading=True,
                split_sharp_edges=True,
                show_edges=False,
                label=name,
            )
        if cam == "iso":
            plotter.view_isometric()
        elif cam == "xz":
            plotter.view_xz()
        elif cam == "yz":
            plotter.view_yz()
        elif cam == "xy":
            plotter.view_xy()
        plotter.add_axes()
        if (row, col) == (0, 0):
            plotter.add_legend(bcolor="white", face="rectangle", size=(0.28, 0.22))

    plotter.screenshot(str(output_png))
    plotter.close()
    return output_png


def render_static_stress(
    mesh: MeshData,
    result: StaticFeaResult,
    output_png: Path,
    *,
    warp_scale: float = 5.0,
    title: str = "Von Mises Stress (MPa)",
    window_size: tuple[int, int] = (1400, 750),
) -> Path:
    """Render side-by-side Isometric and Side views of deformed von Mises stress."""
    ensure_headless_display()
    output_png.parent.mkdir(parents=True, exist_ok=True)

    grid = mesh_to_pyvista_grid(
        mesh,
        displacements=result.displacements,
        von_mises=result.von_mises,
        warp_scale=warp_scale,
    )
    surface = grid.extract_surface(algorithm="dataset_surface")

    all_vm = np.array(list(result.von_mises.values()), dtype=float)
    clim_max = float(max(np.percentile(all_vm, 99.5), 1.0))

    plotter = pv.Plotter(shape=(1, 2), off_screen=True, window_size=window_size)
    plotter.set_background("white")

    summary_lines = [
        f"{title} (warp {warp_scale:.1f}x)",
        f"Max disp: {result.max_disp_mm:.3f} mm | Nodes: {result.num_nodes} | Elems: {result.num_elements} ({result.element_type})",
    ]
    for vname, rm in result.region_metrics.items():
        summary_lines.append(
            f"{vname} ({rm.material_key}): peak={rm.max_von_mises_mpa:.1f} MPa, p99.5={rm.p995_von_mises_mpa:.1f} MPa, SF(p99.5)={rm.safety_factor_p995:.2f}"
        )

    for col, cam in [(0, "iso"), (1, "xz")]:
        plotter.subplot(0, col)
        plotter.add_mesh(
            surface,
            scalars="von_mises_mpa",
            cmap="turbo",
            clim=[0.0, clim_max],
            smooth_shading=True,
            scalar_bar_args={
                "title": "von Mises (MPa)",
                "color": "black",
                "fmt": "%.1f",
            },
        )
        if cam == "iso":
            plotter.add_text("\n".join(summary_lines), font_size=9, color="black")
            plotter.view_isometric()
        else:
            plotter.add_text("Side View (XZ)", font_size=10, color="black")
            plotter.view_xz()
        plotter.add_axes()

    plotter.screenshot(str(output_png))
    plotter.close()
    return output_png


def render_buckling_mode(
    mesh: MeshData,
    result: BucklingFeaResult,
    output_png: Path,
    *,
    warp_scale: float = 25.0,
    title: str = "Buckling Mode 1",
    window_size: tuple[int, int] = (1000, 750),
) -> Path:
    """Render first buckling eigenvalue mode shape overlaid with undeformed wireframe."""
    ensure_headless_display()
    output_png.parent.mkdir(parents=True, exist_ok=True)

    mags = [float(np.linalg.norm(v)) for v in result.mode1_displacements.values()]
    max_m = max(mags) if mags else 1.0
    norm_disp = {
        nid: (v[0] / max_m, v[1] / max_m, v[2] / max_m)
        for nid, v in result.mode1_displacements.items()
    }

    undeformed = mesh_to_pyvista_grid(mesh).extract_surface(algorithm="dataset_surface")
    deformed = mesh_to_pyvista_grid(
        mesh, displacements=norm_disp, warp_scale=warp_scale
    ).extract_surface(algorithm="dataset_surface")

    plotter = pv.Plotter(off_screen=True, window_size=window_size)
    plotter.set_background("white")
    plotter.add_mesh(undeformed, color="lightgray", style="wireframe", opacity=0.25)
    plotter.add_mesh(
        deformed,
        scalars="disp_mag_mm",
        cmap="viridis",
        smooth_shading=True,
        scalar_bar_args={"title": "Normalized Mode Disp", "color": "black"},
    )
    plotter.add_text(
        f"{title} | lambda_1 = {result.first_buckling_factor:.2f} | All: {[round(x, 2) for x in result.buckling_factors]}",
        font_size=10,
        color="black",
    )
    plotter.view_isometric()
    plotter.add_axes()
    plotter.screenshot(str(output_png))
    plotter.close()
    return output_png


def render_section_cutaway(
    stl_parts: list[tuple[str, Path, str]],
    output_png: Path,
    *,
    clip_origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
    clip_normal: tuple[float, float, float] = (0.0, 1.0, 0.0),
    focus_bounds: tuple[float, float, float, float, float, float] | None = None,
    title: str = "Symmetry Plane Cutaway (Y=0)",
    window_size: tuple[int, int] = (1400, 800),
) -> Path:
    """Render a planar cutaway view of an assembly."""
    ensure_headless_display()
    output_png.parent.mkdir(parents=True, exist_ok=True)

    plotter = pv.Plotter(shape=(1, 2), off_screen=True, window_size=window_size)
    plotter.set_background("white")

    loaded = [(name, pv.read(str(path)), color) for name, path, color in stl_parts]

    for col, (label, zoom_focus) in enumerate([("Full Section", False), ("Focus Zoom", True)]):
        plotter.subplot(0, col)
        plotter.add_text(f"{title} — {label}", font_size=10, color="black")
        for name, m, color in loaded:
            is_keepin = "keepin" in name.lower()
            mesh_to_show = m if is_keepin else m.clip(normal=clip_normal, origin=clip_origin, invert=False)
            if mesh_to_show.n_points == 0:
                continue
            plotter.add_mesh(
                mesh_to_show,
                color=color,
                opacity=0.45 if is_keepin else 1.0,
                smooth_shading=True,
                label=name if col == 0 else None,
            )
        plotter.view_xz()
        if zoom_focus and focus_bounds is not None:
            cx = 0.5 * (focus_bounds[0] + focus_bounds[1])
            cz = 0.5 * (focus_bounds[4] + focus_bounds[5])
            span = max(focus_bounds[1] - focus_bounds[0], focus_bounds[5] - focus_bounds[4])
            plotter.camera.focal_point = (cx, 0.0, cz)
            plotter.camera.position = (cx, -span * 1.9, cz)
            plotter.camera.up = (0.0, 0.0, 1.0)
        if col == 0:
            plotter.add_legend(bcolor="white", face="rectangle", size=(0.30, 0.30))
        plotter.add_axes()

    plotter.screenshot(str(output_png))
    plotter.close()
    return output_png


def render_modal_mode(
    mesh: MeshData,
    result: ModalFeaResult,
    output_png: Path,
    *,
    mode_index: int = 0,
    warp_scale: float = 25.0,
    title: str | None = None,
    window_size: tuple[int, int] = (1000, 750),
) -> Path:
    """Render a natural vibration mode shape overlaid with the undeformed wireframe."""
    ensure_headless_display()
    output_png.parent.mkdir(parents=True, exist_ok=True)

    if not result.mode_displacements or mode_index >= len(result.mode_displacements):
        raise IndexError(
            f"mode_index={mode_index} out of range (available={len(result.mode_displacements)})"
        )
    mode_disp = result.mode_displacements[mode_index]
    freq_hz = result.frequencies_hz[mode_index]

    mags = [float(np.linalg.norm(v)) for v in mode_disp.values()]
    max_m = max(mags) if mags else 1.0
    norm_disp = {
        nid: (v[0] / max_m, v[1] / max_m, v[2] / max_m) for nid, v in mode_disp.items()
    }

    undeformed = mesh_to_pyvista_grid(mesh).extract_surface(algorithm="dataset_surface")
    deformed = mesh_to_pyvista_grid(
        mesh, displacements=norm_disp, warp_scale=warp_scale
    ).extract_surface(algorithm="dataset_surface")

    plotter = pv.Plotter(off_screen=True, window_size=window_size)
    plotter.set_background("white")
    plotter.add_mesh(undeformed, color="lightgray", style="wireframe", opacity=0.25)
    plotter.add_mesh(
        deformed,
        scalars="disp_mag_mm",
        cmap="plasma",
        smooth_shading=True,
        scalar_bar_args={"title": "Normalized Modal Disp", "color": "black"},
    )
    heading = title or f"Modal Shape {mode_index + 1}"
    all_freqs = [round(f, 1) for f in result.frequencies_hz[:4]]
    plotter.add_text(
        f"{heading} | f_{mode_index + 1} = {freq_hz:.2f} Hz | Modes (Hz): {all_freqs}",
        font_size=10,
        color="black",
    )
    plotter.view_isometric()
    plotter.add_axes()
    plotter.screenshot(str(output_png))
    plotter.close()
    return output_png


def render_analytical_error_chart(
    metrics: list[tuple[str, float]],
    output_png: Path,
    *,
    threshold_pct: float = 5.0,
    title: str = "open-cad-fea Analytical Verification Errors (C3D10)",
) -> Path:
    """Render a clean horizontal bar chart of FEA vs analytical errors (%) with threshold line."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    output_png.parent.mkdir(parents=True, exist_ok=True)
    labels = [m[0] for m in metrics]
    errors = [m[1] for m in metrics]
    colors = ["#16a34a" if e < threshold_pct else "#dc2626" for e in errors]

    fig, ax = plt.subplots(figsize=(9.5, 4.6), dpi=160)
    y_pos = np.arange(len(labels))
    bars = ax.barh(y_pos, errors, color=colors, height=0.55, edgecolor="#1e293b", linewidth=0.7)
    ax.axvline(
        threshold_pct,
        color="#dc2626",
        linestyle="--",
        linewidth=1.4,
        label=f"Acceptance Threshold ({threshold_pct:.1f}%)",
    )
    ax.set_yticks(y_pos)
    ax.set_yticklabels(labels, fontsize=9.5)
    ax.invert_yaxis()
    ax.set_xlabel("Relative Error vs Closed-Form Analytical Theory (%)", fontsize=10)
    ax.set_title(title, fontsize=11.5, fontweight="bold", pad=12)
    ax.set_xlim(0.0, max(threshold_pct * 1.25, max(errors) * 1.35))
    ax.grid(axis="x", linestyle=":", alpha=0.5)

    for bar, err in zip(bars, errors):
        ax.text(
            err + 0.08,
            bar.get_y() + bar.get_height() / 2.0,
            f"{err:.3f}%",
            va="center",
            ha="left",
            fontsize=9.5,
            fontweight="bold",
            color="#0f172a",
        )

    ax.legend(loc="lower right", frameon=True)
    fig.tight_layout()
    fig.savefig(output_png)
    plt.close(fig)
    return output_png

