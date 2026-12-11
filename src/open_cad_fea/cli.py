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

from open_cad_fea.agent.loop import run_benchmark_selfheal_suite
from open_cad_fea.agent.policies import OpenAICompatLLMPolicy, PhysicsDiagnosticPolicy
from open_cad_fea.bench.grader import (
    grade_resumable_suite,
    grade_step_submission,
    load_tasks_jsonl,
)
from open_cad_fea.benchmarks.analytical_suite import run_analytical_verification_suite
from open_cad_fea.benchmarks.cantilever import run_analytical_cantilever_benchmark
from open_cad_fea.cad.checks import check_brep_shape, check_step_file
from open_cad_fea.cad.templates.cantilever_fixture import (
    CantileverFixtureParams,
    build_cantilever_fixture,
    cantilever_fixture_surface_rules,
)
from open_cad_fea.cad.templates.l_bracket import (
    LBracketParams,
    build_l_bracket,
    l_bracket_surface_rules,
)
from open_cad_fea.cad.templates.reducer_flange import (
    ReducerFlangeParams,
    build_reducer_flange,
    reducer_flange_surface_rules,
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


def _run_single_template_example(
    template: str,
    out_dir: Path,
    *,
    material: str,
    solve: bool,
    render: bool,
    profile: str,
) -> None:
    materials = load_materials()
    if material not in materials:
        console.print(
            f"[bold red]Unknown material '{material}'. Available: {list(materials)}[/bold red]"
        )
        raise typer.Exit(code=2)
    mat_spec = materials[material]
    out_dir.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    if template == "l-bracket":
        params = LBracketParams()
        part = build_l_bracket(params)
        rules = l_bracket_surface_rules(params)
        fixed_set = "BASE_BOTTOM"
        remote_load = RemoteForceTorqueLoad(
            node_set="MOTOR_FACE",
            ref_point_mm=(-35.0, 0.0, params.motor_center_z_mm),
            fx=-250.0,
            fz=-150.0,
            mx_nmm=8000.0,
            coupling_type="distributing",
        )
        color = "#4f81bd"
    elif template == "cantilever-fixture":
        params = CantileverFixtureParams()
        part = build_cantilever_fixture(params)
        rules = cantilever_fixture_surface_rules(params)
        fixed_set = "MOUNT_BACK"
        remote_load = RemoteForceTorqueLoad(
            node_set="TIP_PAD_TOP",
            ref_point_mm=(params.total_len_mm - params.tip_len_mm / 2.0, 0.0, 35.0),
            fz=-300.0,
            fy=100.0,
            mz_nmm=12000.0,
            coupling_type="distributing",
        )
        color = "#3b82f6"
    elif template == "reducer-flange":
        params = ReducerFlangeParams()
        part = build_reducer_flange(params)
        rules = reducer_flange_surface_rules(params)
        fixed_set = "FLANGE_BOTTOM"
        remote_load = RemoteForceTorqueLoad(
            node_set="BOSS_TOP",
            ref_point_mm=(0.0, 0.0, params.total_height_mm + 20.0),
            fx=600.0,
            fz=-1500.0,
            mz_nmm=80000.0,
            coupling_type="distributing",
        )
        color = "#64748b"
    else:
        console.print(
            f"[bold red]Unknown template '{template}'. Supported: l-bracket | cantilever-fixture | reducer-flange | all[/bold red]"
        )
        raise typer.Exit(code=2)

    slug = template.replace("-", "_")
    vol_name = slug.upper()
    report = check_brep_shape(part, part_name=slug, material=mat_spec, max_dims_mm=(350.0, 350.0, 350.0))

    step_path = out_dir / f"{slug}.step"
    stl_path = out_dir / f"{slug}.stl"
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
    console.print(t)

    if not report.passed:
        console.print(f"[bold red]Violations:[/bold red] {report.violations}")
        raise typer.Exit(code=1)

    if render:
        png = render_cad_multiview(
            [(vol_name, stl_path, color)],
            out_dir / f"{slug}_multiview.png",
            title=f"{template} ({material}, {report.mass_g:.1f}g)",
        )
        console.print(f"Rendered CAD multiview -> {png}")

    if solve:
        prof = load_compute_profile(profile)
        mesh = mesh_step_assembly_isolated(
            volumes=[VolumeSpec(name=vol_name, step_path=step_path, material_key=material)],
            surface_rules=rules,
            global_size_mm=6.0,
            min_size_mm=2.2,
            element_order=2,
            work_dir=out_dir / "mesh_worker",
            timeout_sec=prof.solver_timeout_sec,
        )
        bcs = [BoundaryCondition(node_set=fixed_set, dof_start=1, dof_end=3, value=0.0)]
        res = solve_static(
            work_dir=out_dir / "fea_static",
            job_name=f"{slug}_rbe3",
            mesh=mesh,
            materials=materials,
            bcs=bcs,
            remote_loads=[remote_load],
            num_threads=prof.ccx_threads,
            timeout_sec=prof.solver_timeout_sec,
        )
        modal_res = solve_modal(
            work_dir=out_dir / "fea_modal",
            job_name=f"{slug}_modal",
            mesh=mesh,
            materials=materials,
            bcs=bcs,
            num_modes=4,
            num_threads=prof.ccx_threads,
            timeout_sec=prof.solver_timeout_sec,
        )
        rm = res.region_metrics[vol_name]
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
                out_dir / f"{slug}_stress.png",
                warp_scale=20.0,
                title=f"{template} RBE3 Static ({material}, SF={rm.safety_factor_p995:.1f})",
            )
            mode_png = render_modal_mode(
                mesh,
                modal_res,
                out_dir / f"{slug}_mode1.png",
                mode_index=0,
                warp_scale=12.0,
                title=f"{template} Mode 1 ({material})",
            )
            console.print(f"Rendered FEA stress -> {stress_png} | Modal -> {mode_png}")


@app.command("build-example")
def build_example(
    template: Annotated[
        str,
        typer.Argument(
            help="Template name: l-bracket | cantilever-fixture | reducer-flange | all"
        ),
    ] = "l-bracket",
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
    """Build one or all parameterized industrial templates, export STEP/STL, and run hard checks."""
    if template == "all":
        root_out = out or (get_project_root() / "runs" / "all_templates")
        for tpl in ("l-bracket", "cantilever-fixture", "reducer-flange"):
            _run_single_template_example(
                tpl,
                root_out / tpl.replace("-", "_"),
                material=material,
                solve=solve,
                render=render,
                profile=profile,
            )
        return

    out_dir = out or (get_project_root() / "runs" / template.replace("-", "_"))
    _run_single_template_example(
        template, out_dir, material=material, solve=solve, render=render, profile=profile
    )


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


@app.command("bench-list")
def bench_list_cmd(
    tasks_file: Annotated[
        Path | None, typer.Option("--tasks", help="Path to tasks JSONL (defaults to bench/tasks_v1.jsonl)")
    ] = None,
) -> None:
    """List all tasks in cad-fea-bench JSONL with materials, mass, and physics constraints."""
    tasks = load_tasks_jsonl(tasks_file)
    t = Table(title=f"cad-fea-bench v1.0 Task Catalog ({len(tasks)} Tasks)")
    t.add_column("ID", style="cyan")
    t.add_column("Category")
    t.add_column("Diff")
    t.add_column("Material")
    t.add_column("Max Mass")
    t.add_column("Constraints (SF / Disp / f1)")
    for task in tasks:
        f1_s = f"{task.min_f1_hz:.0f}Hz" if task.min_f1_hz else "-"
        t.add_row(
            task.task_id,
            task.category,
            task.difficulty,
            task.material_key,
            f"<= {task.max_mass_g:.0f} g",
            f"SF>={task.min_sf_p995:.1f} | d<={task.max_disp_mm:.2f}mm | f1>={f1_s}",
        )
    console.print(t)


@app.command("bench-grade")
def bench_grade_cmd(
    mode: Annotated[
        str, typer.Option("--mode", "-m", help="Grading mode: reference | naive | step")
    ] = "reference",
    task_id: Annotated[
        str | None, typer.Option("--task-id", help="Specific task ID (required for --mode step)")
    ] = None,
    step_path: Annotated[
        Path | None, typer.Option("--step", help="Candidate STEP path (for --mode step)")
    ] = None,
    out: Annotated[
        Path | None, typer.Option("--out", "-o", help="Output directory for JSONL grading logs")
    ] = None,
    profile: Annotated[str, typer.Option("--profile", "-p")] = "low_mem",
) -> None:
    """Run automated physics-verifiable cad-fea-bench grading with JSONL resumability."""
    tasks = load_tasks_jsonl()
    if mode == "step":
        if not task_id or step_path is None:
            console.print("[bold red]--task-id and --step are required for --mode step[/bold red]")
            raise typer.Exit(code=2)
        tmap = {t.task_id: t for t in tasks}
        if task_id not in tmap:
            console.print(f"[bold red]Unknown task_id '{task_id}'[/bold red]")
            raise typer.Exit(code=2)
        res = grade_step_submission(
            tmap[task_id],
            step_path,
            out or (get_project_root() / "runs" / f"grade_{task_id}"),
            profile_name=profile,
        )
        console.print(json.dumps(res.__dict__, indent=2, ensure_ascii=False))
        if not res.passed:
            raise typer.Exit(code=1)
        return

    out_dir = out or (get_project_root() / "runs" / f"bench_grade_{mode}")
    params_map = {
        t.task_id: (t.reference_params if mode == "reference" else t.naive_pass1_params)
        for t in tasks
    }
    summary = grade_resumable_suite(tasks, params_map, out_dir, profile_name=profile)

    t = Table(title=f"cad-fea-bench Grading Summary ({mode}): {summary.passed_tasks}/{summary.total_tasks} ({summary.pass_rate_pct:.1f}%)")
    t.add_column("Task")
    t.add_column("Status")
    t.add_column("Mass")
    t.add_column("SF")
    t.add_column("Disp")
    t.add_column("f1")
    t.add_column("Flaws / Violations")
    for r in summary.results:
        issues = "; ".join([*r.fatal_flaws, *r.soft_violations])[:80]
        t.add_row(
            r.task_id,
            "[green]PASS[/green]" if r.passed else "[red]FAIL[/red]",
            f"{r.mass_g:.1f}g" if r.mass_g else "-",
            f"{r.sf_p995:.2f}" if r.sf_p995 else "-",
            f"{r.max_disp_mm:.4f}" if r.max_disp_mm else "-",
            f"{r.first_frequency_hz:.0f}" if r.first_frequency_hz else "-",
            issues or "-",
        )
    console.print(t)


@app.command("mcp-serve")
def mcp_serve_cmd() -> None:
    """Start the standard open-cad-fea MCP Server over stdio transport."""
    from open_cad_fea.mcp.server import main as mcp_main

    mcp_main()


@app.command("eval-serve")
def eval_serve_cmd(
    host: Annotated[str, typer.Option("--host", help="Bind address (default 0.0.0.0)")] = "0.0.0.0",
    port: Annotated[int, typer.Option("--port", help="HTTP listen port (default 8765)")] = 8765,
    runs_dir: Annotated[
        Path | None, typer.Option("--runs-dir", help="Root directory for evaluation artifacts")
    ] = None,
) -> None:
    """Start the lightweight HTTP evaluation API (/health, /tasks, /evaluate) for n8n W7 benchmarking."""
    from open_cad_fea.api.server import run_eval_server

    console.print(
        f"[bold cyan]Starting open-cad-fea HTTP Eval API[/bold cyan] on http://{host}:{port} "
        f"(GET /health, GET /tasks, POST /evaluate, POST /build)"
    )
    run_eval_server(host=host, port=port, runs_root=runs_dir)


@app.command("bench-selfheal")
def bench_selfheal_cmd(
    policy: Annotated[
        str, typer.Option("--policy", help="Repair policy: physics | openai-compat")
    ] = "physics",
    model: Annotated[
        str, typer.Option("--model", help="Model name when --policy openai-compat")
    ] = "gpt-4o-mini",
    api_base: Annotated[
        str | None, typer.Option("--api-base", help="OpenAI-compatible base URL")
    ] = None,
    max_iters: Annotated[
        int, typer.Option("--max-iters", help="Circuit breaker max iterations per task")
    ] = 4,
    out: Annotated[
        Path | None, typer.Option("--out", "-o", help="Output directory")
    ] = None,
) -> None:
    """Run closed-loop self-healing evaluation across all 15 cad-fea-bench v1.0 tasks."""
    out_dir = out or (get_project_root() / "runs" / f"selfheal_{policy}")
    active_policy = (
        PhysicsDiagnosticPolicy()
        if policy == "physics"
        else OpenAICompatLLMPolicy(model=model, api_base=api_base)
    )
    console.print(
        f"[bold cyan]Running Closed-Loop Self-Healing Benchmark ({active_policy.name})[/bold cyan] "
        f"-> {out_dir} (max_iters={max_iters})"
    )
    summary = run_benchmark_selfheal_suite(out_dir, policy=active_policy, max_iters=max_iters)

    t = Table(
        title=(
            f"Closed-Loop Self-Healing Result — Pass@1: {summary.pass_at_1_rate_pct:.1f}% "
            f"-> Closed-Loop: {summary.closed_loop_rate_pct:.1f}% (+{summary.pass_rate_lift_pp:.1f} pp)"
        )
    )
    t.add_column("Task")
    t.add_column("Pass@1")
    t.add_column("Final")
    t.add_column("Iters")
    t.add_column("Iter 0 Issue -> Final Status")
    for tr in summary.trajectories:
        t0_issue = "; ".join([*tr.traces[0].fatal_flaws, *tr.traces[0].soft_violations])[:55] or "PASS"
        tf = tr.traces[-1]
        final_s = f"{tf.mass_g:.1f}g SF={tf.sf_p995:.2f}" if (tf.mass_g and tf.sf_p995) else "ERR"
        t.add_row(
            tr.task_id,
            "[green]PASS[/green]" if tr.pass_at_1 else "[red]FAIL[/red]",
            "[green]PASS[/green]" if tr.closed_loop_passed else "[red]FAIL[/red]",
            str(tr.iterations_used),
            f"{t0_issue} -> {final_s}",
        )
    console.print(t)
    console.print(f"Report -> {summary.report_md_path} | Chart -> {summary.chart_path}")


if __name__ == "__main__":
    app()
