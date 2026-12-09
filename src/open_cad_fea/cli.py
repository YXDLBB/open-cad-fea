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

from open_cad_fea.benchmarks.analytical_suite import run_analytical_verification_suite
from open_cad_fea.benchmarks.cantilever import run_analytical_cantilever_benchmark
from open_cad_fea.cad.checks import check_brep_shape, check_step_file
from open_cad_fea.cad.templates.l_bracket import (
    LBracketParams,
    build_l_bracket,
    l_bracket_surface_rules,
)
from open_cad_fea.cae.calculix import solve_modal, solve_static
from open_cad_fea.cae.mesher import mesh_step_assembly_isolated
from open_cad_fea.optim.problems.l_bracket_problem import LBracketOptimizationProblem
from open_cad_fea.optim.two_stage import run_two_stage_optimization
from open_cad_fea.schemas import (
    BoundaryCondition,
    RemoteForceTorqueLoad,
    VolumeSpec,
    get_project_root,
    load_compute_profile,
    load_materials,
)
from open_cad_fea.viz.renderer import (
    render_cad_multiview,
    render_modal_mode,
    render_static_stress,
)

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
        bool,
        typer.Option(
            "--solve/--no-solve",
            help="Also run isolated Gmsh + CalculiX remote-torque static & modal solve",
        ),
    ] = False,
    render: Annotated[
        bool, typer.Option("--render/--no-render", help="Render CAD multiview / stress / modal PNGs")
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
        console.print(
            f"[bold red]Unknown material '{material}'. Available: {list(materials)}[/bold red]"
        )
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
    t.add_row(
        "Watertight & Manifold",
        f"{report.watertight_manifold} (free={report.free_edge_count}, non_manifold={report.non_manifold_edge_count})",
    )
    t.add_row("Valid & Zero Self-Intersection", str(report.valid_no_self_intersection))
    t.add_row(
        "Envelope (X×Y×Z mm)",
        f"{report.dimensions_mm[0]:.1f} × {report.dimensions_mm[1]:.1f} × {report.dimensions_mm[2]:.1f} ({report.envelope_ok})",
    )
    t.add_row(
        "Volume / Mass",
        f"{report.volume_mm3:.1f} mm³ / {report.mass_g:.1f} g ({report.volume_ok})",
    )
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
        bcs = [BoundaryCondition(node_set="BASE_BOTTOM", dof_start=1, dof_end=3, value=0.0)]
        # Realistic motor shaft load 35mm in front of vertical flange:
        # 250N axial thrust + 150N radial weight + 8 N*m (8000 N*mm) motor reaction torque
        remote_motor_load = RemoteForceTorqueLoad(
            node_set="MOTOR_FACE",
            ref_point_mm=(-35.0, 0.0, params.motor_center_z_mm),
            fx=-250.0,
            fz=-150.0,
            mx_nmm=8000.0,
            coupling_type="distributing",
        )
        res = solve_static(
            work_dir=out_dir / "fea_static",
            job_name="l_bracket_motor_rbe3",
            mesh=mesh,
            materials=materials,
            bcs=bcs,
            remote_loads=[remote_motor_load],
            num_threads=prof.ccx_threads,
            timeout_sec=prof.solver_timeout_sec,
        )
        modal_res = solve_modal(
            work_dir=out_dir / "fea_modal",
            job_name="l_bracket_modal",
            mesh=mesh,
            materials=materials,
            bcs=bcs,
            num_modes=4,
            num_threads=prof.ccx_threads,
            timeout_sec=prof.solver_timeout_sec,
        )
        rm = res.region_metrics["L_BRACKET"]
        console.print(
            f"[bold green]Static RBE3 FEA ({res.element_type}, {res.num_elements} elems, {res.solve_time_sec:.2f}s):[/bold green] "
            f"max_disp={res.max_disp_mm:.4f} mm | p99.5_vm={rm.p995_von_mises_mpa:.2f} MPa | SF={rm.safety_factor_p995:.2f}"
        )
        console.print(
            f"[bold green]Modal FEA ({modal_res.solve_time_sec:.2f}s):[/bold green] "
            f"f1={modal_res.first_frequency_hz:.1f} Hz | modes={[round(f, 1) for f in modal_res.frequencies_hz]}"
        )
        if render:
            stress_png = render_static_stress(
                mesh,
                res,
                out_dir / "l_bracket_stress.png",
                warp_scale=25.0,
                title=f"L-Bracket Motor RBE3 250N/150N/8N*m ({material})",
            )
            mode_png = render_modal_mode(
                mesh,
                modal_res,
                out_dir / "l_bracket_mode1.png",
                mode_index=0,
                warp_scale=12.0,
                title=f"L-Bracket Mode 1 ({material})",
            )
            console.print(f"Rendered FEA stress -> {stress_png} | Modal -> {mode_png}")


@app.command("check-step")
def check_step_cmd(
    step_path: Annotated[Path, typer.Argument(help="Path to input .step/.stp file")],
    out_json: Annotated[
        Path | None, typer.Option("--out", "-o", help="Optional JSON output path")
    ] = None,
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
    suite: Annotated[
        str, typer.Option("--suite", "-s", help="Benchmark suite: full (4-physics) | cantilever")
    ] = "full",
    profile: Annotated[
        str, typer.Option("--profile", "-p", help="Compute profile: low_mem | high_perf")
    ] = "low_mem",
    out: Annotated[
        Path | None, typer.Option("--out", "-o", help="Output directory")
    ] = None,
    render: Annotated[
        bool, typer.Option("--render/--no-render", help="Render FEA contours & error chart PNGs")
    ] = True,
) -> None:
    """Run closed-form analytical verification suite (Bending, Buckling, Torsion/RBE3, Modal)."""
    if suite == "cantilever":
        out_dir = out or (get_project_root() / "runs" / "benchmark_cantilever")
        console.print(
            f"[bold cyan]Running Analytical Cantilever Benchmark (C3D10)[/bold cyan] -> {out_dir}"
        )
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
        console.print(t)
        if not rep.passed:
            raise typer.Exit(code=1)
        return

    out_dir = out or (get_project_root() / "runs" / "benchmark_4physics")
    console.print(
        f"[bold cyan]Running 4-Physics Analytical Verification Suite (C3D10)[/bold cyan] -> {out_dir}"
    )
    suite_rep = run_analytical_verification_suite(
        out_dir, profile_name=profile, render_visuals=render
    )

    t = Table(
        title=f"4-Physics Analytical Benchmark ({suite_rep.element_type}, {suite_rep.num_elements:,} elems)"
    )
    t.add_column("Case")
    t.add_column("CalculiX Card")
    t.add_column("Analytical")
    t.add_column("FEA")
    t.add_column("Error %")
    t.add_column("Status")
    for c in suite_rep.checks:
        t.add_row(
            c.case_id,
            c.physics_card,
            f"{c.analytical_value:.4f} {c.unit}",
            f"{c.fea_value:.4f} {c.unit}",
            f"{c.error_pct:.3f}%",
            "[green]PASS[/green]" if c.passed else "[red]FAIL[/red]",
        )
    console.print(t)
    console.print(f"Markdown report -> {suite_rep.report_md_path}")
    if suite_rep.summary_chart_path:
        console.print(f"Error summary chart -> {suite_rep.summary_chart_path}")

    if not suite_rep.passed:
        console.print("[bold red]4-PHYSICS BENCHMARK FAILED![/bold red]")
        raise typer.Exit(code=1)
    console.print(
        f"[bold green]ALL 4 PHYSICS BENCHMARKS PASSED! (max error = {suite_rep.max_error_pct:.3f}% < 5.0%)[/bold green]"
    )


@app.command("optimize")
def optimize_cmd(
    problem: Annotated[
        str, typer.Argument(help="Optimization problem name: l-bracket")
    ] = "l-bracket",
    n_trials: Annotated[
        int, typer.Option("--n-trials", "-n", help="Stage 1 Optuna screening trials (C3D4)")
    ] = 50,
    top_k_fine: Annotated[
        int, typer.Option("--top-k-fine", "-k", help="Top-K Stage 1 designs verified on C3D10")
    ] = 2,
    profile: Annotated[
        str, typer.Option("--profile", "-p", help="Compute profile: low_mem | high_perf")
    ] = "low_mem",
    out: Annotated[
        Path | None, typer.Option("--out", "-o", help="Output study directory")
    ] = None,
    seed: Annotated[int, typer.Option("--seed", help="Random seed for Optuna TPE")] = 42,
    mesh_indep: Annotated[
        bool,
        typer.Option(
            "--mesh-indep/--no-mesh-indep",
            help="Run Stage 3 refined C3D10 mesh-independence audit on winner",
        ),
    ] = True,
) -> None:
    """Run two-stage Optuna lightweighting + automatic C3D10 mesh-independence verification."""
    if problem != "l-bracket":
        console.print(f"[bold red]Unknown optimization problem '{problem}'. Supported: l-bracket[/bold red]")
        raise typer.Exit(code=2)

    out_dir = out or (get_project_root() / "runs" / f"opt_{problem.replace('-', '_')}")
    prob = LBracketOptimizationProblem(profile_name=profile)
    console.print(
        f"[bold cyan]Starting Two-Stage Optuna Lightweighting ({prob.name})[/bold cyan]\n"
        f"  Trials: {n_trials} | Top-K C3D10: {top_k_fine} | Mesh Indep Audit: {mesh_indep} | Output: {out_dir}"
    )

    summary = run_two_stage_optimization(
        prob,
        out_dir,
        n_trials=n_trials,
        top_k_fine=top_k_fine,
        profile_name=profile,
        run_mesh_independence=mesh_indep,
        seed=seed,
    )

    t = Table(title=f"Two-Stage Optimization Summary — {summary.problem_name}")
    t.add_column("Metric")
    t.add_column("Value")
    t.add_row("Baseline C3D10 Mass / SF / Disp", f"{summary.baseline_mass_g:.1f} g / SF={summary.baseline_sf_p995:.2f} / {summary.baseline_disp_mm:.4f} mm")
    t.add_row("Stage 1 Trials / Feasible", f"{summary.n_trials_completed} / {summary.n_feasible_stage1}")
    t.add_row("Stage 2 C3D10 Verified PASS", str(summary.n_verified_stage2))
    if summary.best_mass_g is not None and summary.mass_reduction_pct is not None:
        t.add_row(
            "Winning C3D10 Mass (Reduction)",
            f"[green]{summary.best_mass_g:.1f} g (-{summary.mass_reduction_pct:.2f}%)[/green]",
        )
        t.add_row(
            "Winning C3D10 SF / Disp / f1",
            f"SF={summary.best_sf_p995:.2f} / {summary.best_disp_mm:.4f} mm / {summary.best_f1_hz:.1f} Hz",
        )
    if summary.mesh_independence is not None:
        mi = summary.mesh_independence
        t.add_row(
            "Stage 3 Mesh Indep (p99.5 stress dev)",
            f"{mi.stress_deviation_pct:.2f}% ({mi.working_elements:,} -> {mi.refined_elements:,} elems, {'PASS' if mi.passed else 'FAIL'})",
        )
    t.add_row("Pareto Plot", summary.pareto_plot_path or "-")
    t.add_row("Report Markdown", summary.report_md_path or "-")
    console.print(t)


if __name__ == "__main__":
    app()
