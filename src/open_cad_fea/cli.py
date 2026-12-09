"""Command-line interface (`ocf`) for open-cad-fea headless CAD/CAE kernel."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Annotated

import build123d as b3d
import typer
from rich.console import Console
from rich.table import Table

from open_cad_fea.benchmarks.cantilever import run_analytical_cantilever_benchmark
from open_cad_fea.cad.checks import check_brep_shape, check_step_file
from open_cad_fea.cad.templates.l_bracket import (
    LBracketParams,
    build_l_bracket,
    l_bracket_surface_rules,
)
from open_cad_fea.cae.calculix import solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.schemas import (
    BoundaryCondition,
    DistributedForceLoad,
    VolumeSpec,
    get_project_root,
    load_compute_profile,
    load_materials,
)
from open_cad_fea.viz.renderer import render_cad_multiview, render_static_stress

app = typer.Typer(
    name="ocf",
    help="open-cad-fea: Deterministic headless CAD + FEA + optimization kernel.",
    no_args_is_help=True,
)
console = Console()


@app.command("env-check")
def env_check() -> None:
    """Verify required headless CAD/CAE libraries, isolated Gmsh worker, and CalculiX binary."""
    import optuna
    import pyvista

    ccx_bin = shutil.which("ccx")
    xvfb_bin = shutil.which("Xvfb")

    ccx_ver = "NOT FOUND"
    if ccx_bin:
        res = subprocess.run([ccx_bin, "-v"], capture_output=True, text=True, check=False)
        lines = (res.stdout + res.stderr).strip().splitlines()
        ccx_ver = lines[-1] if lines else "installed"

    # Query Gmsh version via isolated child process to maintain GPL boundary in main process
    gmsh_proc = subprocess.run(
        [sys.executable, "-c", "import gmsh; print(gmsh.__version__)"],
        capture_output=True,
        text=True,
        check=False,
    )
    gmsh_ver = gmsh_proc.stdout.strip() if gmsh_proc.returncode == 0 else "NOT FOUND"

    table = Table(title="open-cad-fea Headless Toolchain Status")
    table.add_column("Component", style="cyan")
    table.add_column("Version / Path", style="green")
    table.add_row("build123d (OCCT)", getattr(b3d, "__version__", "installed"))
    table.add_row("gmsh (isolated worker)", gmsh_ver)
    table.add_row("CalculiX (ccx)", f"{ccx_ver} ({ccx_bin})")
    table.add_row("PyVista", pyvista.__version__)
    table.add_row("Optuna", optuna.__version__)
    table.add_row("Xvfb", xvfb_bin or "NOT FOUND")
    table.add_row("gmsh in host sys.modules", str("gmsh" in sys.modules))
    console.print(table)

    if not ccx_bin or gmsh_ver == "NOT FOUND":
        raise typer.Exit(code=1)


@app.command("build-example")
def build_example(
    template: Annotated[str, typer.Argument(help="Template name: l-bracket")] = "l-bracket",
    out: Annotated[
        Path | None, typer.Option("--out", "-o", help="Output directory")
    ] = None,
    material: Annotated[
        str, typer.Option("--material", "-m", help="Material key from configs/materials.yaml")
    ] = "AL_6061_T6",
    solve: Annotated[
        bool, typer.Option("--solve/--no-solve", help="Also run isolated Gmsh + CalculiX static solve")
    ] = False,
    render: Annotated[
        bool, typer.Option("--render/--no-render", help="Render CAD multiview / stress PNG")
    ] = True,
    profile: Annotated[
        str, typer.Option("--profile", "-p", help="Compute profile: low_mem | high_perf")
    ] = "low_mem",
) -> None:
    """Build a parameterized structural template, export STEP/STL, and run 4 B-Rep hard checks."""
    if template != "l-bracket":
        console.print(f"[bold red]Unknown template '{template}'. Supported: l-bracket[/bold red]")
        raise typer.Exit(code=2)

    materials = load_materials()
    if material not in materials:
        console.print(f"[bold red]Unknown material '{material}'. Available: {list(materials)}[/bold red]")
        raise typer.Exit(code=2)
    mat_spec = materials[material]

    out_dir = out or (get_project_root() / "runs" / "l_bracket")
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    params = LBracketParams()
    part = build_l_bracket(params)
    report = check_brep_shape(
        part,
        part_name="l_bracket",
        material=mat_spec,
        max_dims_mm=(250.0, 250.0, 250.0),
    )

    step_path = out_dir / "l_bracket.step"
    stl_path = out_dir / "l_bracket.stl"
    json_path = out_dir / "geometry_check.json"

    b3d.export_step(part, str(step_path))
    b3d.export_stl(part, str(stl_path), tolerance=0.025, angular_tolerance=0.09)
    total_build_sec = time.perf_counter() - t0

    report_dict = report.model_dump(mode="json")
    report_dict["total_build_and_export_sec"] = round(total_build_sec, 4)
    json_path.write_text(json.dumps(report_dict, indent=2), encoding="utf-8")

    t = Table(title=f"B-Rep Hard Checks — {template} ({material})")
    t.add_column("Check")
    t.add_column("Result")
    t.add_row("Overall PASS", "[green]PASS[/green]" if report.passed else "[red]FAIL[/red]")
    t.add_row("Watertight & Manifold", f"{report.watertight_manifold} (free={report.free_edge_count}, non_manifold={report.non_manifold_edge_count})")
    t.add_row("Valid & Zero Self-Intersection", str(report.valid_no_self_intersection))
    t.add_row("Envelope (X×Y×Z mm)", f"{report.dimensions_mm[0]:.1f} × {report.dimensions_mm[1]:.1f} × {report.dimensions_mm[2]:.1f} ({report.envelope_ok})")
    t.add_row("Volume / Mass", f"{report.volume_mm3:.1f} mm³ / {report.mass_g:.1f} g ({report.volume_ok})")
    t.add_row("Build + Check + Export Time", f"{total_build_sec:.3f} s")
    t.add_row("Artifacts", f"{step_path.name}, {stl_path.name}, {json_path.name}")
    console.print(t)

    if not report.passed:
        console.print(f"[bold red]Violations:[/bold red] {report.violations}")
        raise typer.Exit(code=1)

    if render:
        png = render_cad_multiview(
            [("L_BRACKET", stl_path, "#4f81bd")],
            out_dir / "l_bracket_multiview.png",
            title=f"L-Bracket ({material}, {report.mass_g:.1f}g)",
        )
        console.print(f"Rendered CAD multiview -> {png}")

    if solve:
        prof = load_compute_profile(profile)
        rules = l_bracket_surface_rules(params)
        mesh = mesh_step_assembly_isolated(
            volumes=[VolumeSpec(name="L_BRACKET", step_path=step_path, material_key=material)],
            surface_rules=rules,
            global_size_mm=prof.fast_mesh.global_size_mm,
            min_size_mm=prof.fast_mesh.local_size_mm,
            element_order=prof.fast_mesh.element_order,
            work_dir=out_dir / "mesh_worker",
            timeout_sec=prof.solver_timeout_sec,
        )
        res = solve_static(
            work_dir=out_dir / "fea",
            job_name="l_bracket_static",
            mesh=mesh,
            materials=materials,
            bcs=[BoundaryCondition(node_set="BASE_BOTTOM", dof_start=1, dof_end=3, value=0.0)],
            loads=[DistributedForceLoad(node_set="MOTOR_FACE", fx=500.0, fy=0.0, fz=-250.0)],
            num_threads=prof.ccx_threads,
            timeout_sec=prof.solver_timeout_sec,
        )
        rm = res.region_metrics["L_BRACKET"]
        console.print(
            f"[bold green]Static FEA Solved ({res.element_type}, {res.num_elements} elems, {res.solve_time_sec:.2f}s):[/bold green] "
            f"max_disp={res.max_disp_mm:.4f} mm | p99.5_vm={rm.p995_von_mises_mpa:.2f} MPa | SF={rm.safety_factor_p995:.2f}"
        )
        if render:
            stress_png = render_static_stress(
                mesh,
                res,
                out_dir / "l_bracket_stress.png",
                warp_scale=25.0,
                title=f"L-Bracket Static 500N+250N ({material})",
            )
            console.print(f"Rendered FEA stress contour -> {stress_png}")


@app.command("check-step")
def check_step_cmd(
    step_path: Annotated[Path, typer.Argument(help="Path to input .step/.stp file")],
    out_json: Annotated[Path | None, typer.Option("--out", "-o", help="Optional JSON output path")] = None,
) -> None:
    """Run deterministic 4-point B-Rep hard checks on any STEP file."""
    report = check_step_file(step_path)
    payload = report.model_dump_json(indent=2)
    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(payload, encoding="utf-8")
    console.print(payload)
    if not report.passed:
        raise typer.Exit(code=1)


@app.command("benchmark")
def benchmark_cmd(
    profile: Annotated[
        str, typer.Option("--profile", "-p", help="Compute profile: low_mem | high_perf")
    ] = "low_mem",
    out: Annotated[
        Path | None, typer.Option("--out", "-o", help="Output directory")
    ] = None,
    render: Annotated[
        bool, typer.Option("--render/--no-render", help="Render stress and buckling PNGs")
    ] = True,
) -> None:
    """Run analytical Timoshenko cantilever bending + Euler buckling verification (C3D10)."""
    out_dir = out or (get_project_root() / "runs" / "benchmark_cantilever")
    console.print(f"[bold cyan]Running Analytical Cantilever Benchmark (C3D10)[/bold cyan] -> {out_dir}")
    rep = run_analytical_cantilever_benchmark(out_dir, profile_name=profile, render_visuals=render)

    t = Table(title="Analytical Verification (6061-T6 Ø24×1.5 L=500mm, Isolated Worker)")
    t.add_column("Metric")
    t.add_column("Analytical")
    t.add_column("CalculiX FEA")
    t.add_column("Error %")
    t.add_row(
        "Tip Deflection (200N)",
        f"{rep.analytical_tip_disp_mm:.3f} mm",
        f"{rep.fea_tip_disp_mm:.3f} mm",
        f"{rep.disp_error_pct:.2f}%",
    )
    t.add_row(
        "Euler Buckling Factor (1000N ref)",
        f"{rep.analytical_buckling_factor:.3f}",
        f"{rep.fea_buckling_factor:.3f}",
        f"{rep.buckling_error_pct:.2f}%",
    )
    t.add_row(
        "Root Bending Stress (ref)",
        f"{rep.analytical_root_stress_mpa:.1f} MPa",
        f"{rep.fea_p995_stress_mpa:.1f} MPa (p99.5)",
        "-",
    )
    console.print(t)

    if not rep.passed:
        console.print("[bold red]BENCHMARK FAILED (>5% error or geometry invalid)![/bold red]")
        raise typer.Exit(code=1)
    console.print("[bold green]BENCHMARK PASSED ALL ACCURACY CHECKS (<5% error)![/bold green]")


if __name__ == "__main__":
    app()
