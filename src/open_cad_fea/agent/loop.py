"""Closed-loop self-healing orchestrator with max-iteration circuit breaker and benchmark charts."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from open_cad_fea.agent.policies import PhysicsDiagnosticPolicy, RepairPolicy
from open_cad_fea.bench.grader import load_tasks_jsonl
from open_cad_fea.bench.schema import BenchmarkTask
from open_cad_fea.mcp.tools import tool_evaluate_benchmark_candidate


@dataclass
class IterationTrace:
    iteration: int
    params: dict[str, Any]
    passed: bool
    mass_g: float | None
    sf_p995: float | None
    max_disp_mm: float | None
    first_frequency_hz: float | None
    keepin_interference_mm3: float
    fatal_flaws: list[str]
    soft_violations: list[str]
    hotspot_zones: list[str]
    rationale: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


@dataclass
class TaskRepairTrajectory:
    task_id: str
    category: str
    difficulty: str
    policy_name: str
    pass_at_1: bool
    closed_loop_passed: bool
    iterations_used: int
    max_iters: int
    total_prompt_tokens: int
    total_completion_tokens: int
    total_cost_usd: float
    elapsed_sec: float
    traces: list[IterationTrace] = field(default_factory=list)


@dataclass
class SelfHealSuiteSummary:
    policy_name: str
    total_tasks: int
    pass_at_1_count: int
    pass_at_1_rate_pct: float
    closed_loop_count: int
    closed_loop_rate_pct: float
    pass_rate_lift_pp: float
    avg_iterations_to_pass: float
    total_cost_usd: float
    elapsed_sec: float
    chart_path: str | None
    report_md_path: str | None
    trajectories: list[TaskRepairTrajectory] = field(default_factory=list)


def run_closed_loop_repair(
    task: BenchmarkTask,
    initial_params: dict[str, Any],
    out_dir: Path,
    *,
    policy: RepairPolicy | None = None,
    max_iters: int = 4,
) -> TaskRepairTrajectory:
    """Run closed-loop evaluate -> diagnose -> repair with a strict max_iters circuit breaker."""
    t0 = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    active_policy = policy or PhysicsDiagnosticPolicy()

    cur_params = dict(initial_params)
    traces: list[IterationTrace] = []
    rationale = "initial Pass@1 draft"
    p_tok = 0
    c_tok = 0
    cost_usd = 0.0

    for it in range(max_iters):
        eval_resp = tool_evaluate_benchmark_candidate(
            task.task_id,
            cur_params,
            out_dir=str(out_dir / f"iter_{it:02d}"),
            timeout_sec=120,
        )
        if not eval_resp["ok"]:
            traces.append(
                IterationTrace(
                    iteration=it,
                    params=dict(cur_params),
                    passed=False,
                    mass_g=None,
                    sf_p995=None,
                    max_disp_mm=None,
                    first_frequency_hz=None,
                    keepin_interference_mm3=0.0,
                    fatal_flaws=[f"{eval_resp['error_code']}: {eval_resp['error_message']}"],
                    soft_violations=[],
                    hotspot_zones=[],
                    rationale=rationale,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    estimated_cost_usd=cost_usd,
                )
            )
            break

        diag = eval_resp["data"]
        metrics = diag["metrics"]
        zones = sorted({h.get("feature_zone", "") for h in diag.get("hotspots", []) if h.get("feature_zone")})
        traces.append(
            IterationTrace(
                iteration=it,
                params=dict(cur_params),
                passed=bool(diag["passed"]),
                mass_g=metrics.get("mass_g"),
                sf_p995=metrics.get("sf_p995"),
                max_disp_mm=metrics.get("max_disp_mm"),
                first_frequency_hz=metrics.get("first_frequency_hz"),
                keepin_interference_mm3=float(metrics.get("keepin_interference_mm3", 0.0)),
                fatal_flaws=list(diag["fatal_flaws"]),
                soft_violations=list(diag["soft_violations"]),
                hotspot_zones=zones,
                rationale=rationale,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                estimated_cost_usd=cost_usd,
            )
        )

        if diag["passed"] or it == max_iters - 1:
            break

        prop = active_policy.propose_repair(task, cur_params, diag, it + 1)
        cur_params = prop.params
        rationale = prop.rationale
        p_tok = prop.prompt_tokens
        c_tok = prop.completion_tokens
        cost_usd = prop.estimated_cost_usd

    pass_at_1 = bool(traces and traces[0].passed)
    final_passed = bool(traces and traces[-1].passed)

    return TaskRepairTrajectory(
        task_id=task.task_id,
        category=task.category,
        difficulty=task.difficulty,
        policy_name=active_policy.name,
        pass_at_1=pass_at_1,
        closed_loop_passed=final_passed,
        iterations_used=len(traces),
        max_iters=max_iters,
        total_prompt_tokens=sum(t.prompt_tokens for t in traces),
        total_completion_tokens=sum(t.completion_tokens for t in traces),
        total_cost_usd=round(sum(t.estimated_cost_usd for t in traces), 6),
        elapsed_sec=round(time.perf_counter() - t0, 2),
        traces=traces,
    )


def _render_selfheal_chart(summary: SelfHealSuiteSummary, output_png: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    output_png.parent.mkdir(parents=True, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.0, 5.2), dpi=160)

    # Panel 1: Overall & By-Category Pass@1 vs Closed-Loop Pass Rate
    groups = ["Overall (15)", "l_bracket", "cantilever_fixture", "reducer_flange"]
    p1_rates: list[float] = []
    cl_rates: list[float] = []
    for g in groups:
        sub = (
            summary.trajectories
            if g.startswith("Overall")
            else [t for t in summary.trajectories if t.category == g]
        )
        n = max(len(sub), 1)
        p1_rates.append(sum(1 for t in sub if t.pass_at_1) / n * 100.0)
        cl_rates.append(sum(1 for t in sub if t.closed_loop_passed) / n * 100.0)

    x = np.arange(len(groups))
    w = 0.35
    b1 = ax1.bar(x - w / 2, p1_rates, w, label="Single-Shot Draft (Pass@1)", color="#94a3b8", edgecolor="#334155")
    b2 = ax1.bar(x + w / 2, cl_rates, w, label="Closed-Loop Self-Healing (<=4 iters)", color="#16a34a", edgecolor="#052e16")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax1.text(bar.get_x() + bar.get_width() / 2, h + 2.0, f"{h:.0f}%", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels(["Overall (15)", "L-Bracket (5)", "Cantilever (5)", "Reducer Flange (5)"], fontsize=9)
    ax1.set_ylim(0, 118)
    ax1.set_ylabel("Pass Rate (%)", fontsize=10)
    ax1.set_title(
        f"Pass@1 vs Closed-Loop Repair (+{summary.pass_rate_lift_pp:.1f} pp Lift)",
        fontsize=11,
        fontweight="bold",
    )
    ax1.grid(axis="y", linestyle=":", alpha=0.5)
    ax1.legend(loc="upper left", fontsize=8.5)

    # Panel 2: Iterations Needed to Converge Across All 15 Tasks
    tids = [t.task_id for t in summary.trajectories]
    iters = [t.iterations_used for t in summary.trajectories]
    colors = ["#16a34a" if t.closed_loop_passed else "#dc2626" for t in summary.trajectories]
    y_pos = np.arange(len(tids))
    ax2.barh(y_pos, iters, color=colors, height=0.62, edgecolor="#1e293b", linewidth=0.6)
    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(tids, fontsize=8.5)
    ax2.invert_yaxis()
    ax2.set_xlabel("Evaluations Used (1 = Pass@1, <=4 = Circuit Breaker)", fontsize=9.5)
    ax2.set_xlim(0, 4.8)
    ax2.set_title("Per-Task Convergence Iterations (Green=PASS, Red=FAIL)", fontsize=10.5, fontweight="bold")
    ax2.grid(axis="x", linestyle=":", alpha=0.5)

    fig.tight_layout()
    fig.savefig(output_png)
    plt.close(fig)
    return output_png


def _write_selfheal_report_md(summary: SelfHealSuiteSummary, out_md: Path) -> Path:
    lines: list[str] = [
        "# W8 物理反馈闭环自愈评测报告（`cad-fea-bench v1.0`，15 题全测）",
        "",
        f"> 策略：`{summary.policy_name}` | 熔断上限：`max_iters = 4` | 总耗时：`{summary.elapsed_sec:.1f} s` | 底层：GPL 隔离 `Gmsh` + `CalculiX C3D10` + 标准 MCP 诊断 JSON。",
        "",
        "## 1. 总体提升对比（验收硬指标：闭环自愈较 Pass@1 提升 `≥ +25 pp`）",
        "",
        "| 指标 | 单次初版 (`Pass@1`) | 闭环自愈 (`≤ 4 轮`) | 提升幅度 |",
        "| :--- | :---: | :---: | :---: |",
        f"| **通过题数 / 总题数** | `{summary.pass_at_1_count} / {summary.total_tasks}` | **`{summary.closed_loop_count} / {summary.total_tasks}`** | **`+{summary.closed_loop_count - summary.pass_at_1_count}` 题** |",
        f"| **基准通过率** | `{summary.pass_at_1_rate_pct:.1f}%` | **`{summary.closed_loop_rate_pct:.1f}%`** | **`+{summary.pass_rate_lift_pp:.1f} pp`**（目标 `≥ +25 pp` **{'PASS' if summary.pass_rate_lift_pp >= 25.0 else 'FAIL'}**） |",
        f"| **达标题平均迭代次数** | `-` | **`{summary.avg_iterations_to_pass:.2f} 轮`** | 快速收敛 |",
        "",
        "## 2. 逐题闭环修复明细",
        "",
        "| 题号 | 类别 | 难度 | 初版 (`Iter 0`) 故障原因 | 终版状态 | 轮次 | 终版指标 (`Mass / SF / Disp / f1`) |",
        "| :--- | :--- | :---: | :--- | :---: | :---: | :--- |",
    ]

    for tr in summary.trajectories:
        t0 = tr.traces[0]
        tf = tr.traces[-1]
        init_issue = "; ".join([*t0.fatal_flaws, *t0.soft_violations])[:60] or "PASS"
        status = "**PASS**" if tr.closed_loop_passed else "**FAIL**"
        m_s = f"{tf.mass_g:.1f}g" if tf.mass_g is not None else "-"
        sf_s = f"SF={tf.sf_p995:.2f}" if tf.sf_p995 is not None else "-"
        d_s = f"{tf.max_disp_mm:.3f}mm" if tf.max_disp_mm is not None else "-"
        f1_s = f"{tf.first_frequency_hz:.0f}Hz" if tf.first_frequency_hz is not None else "-"
        lines.append(
            f"| `{tr.task_id}` | `{tr.category}` | {tr.difficulty} | {init_issue} | {status} | {tr.iterations_used} | `{m_s} / {sf_s} / {d_s} / {f1_s}` |"
        )

    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_md


def run_benchmark_selfheal_suite(
    out_dir: Path,
    *,
    tasks: list[BenchmarkTask] | None = None,
    policy: RepairPolicy | None = None,
    max_iters: int = 4,
) -> SelfHealSuiteSummary:
    """Run closed-loop self-healing across all cad-fea-bench tasks starting from naive Pass@1 drafts."""
    t_start = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    active_tasks = tasks if tasks is not None else load_tasks_jsonl()
    active_policy = policy or PhysicsDiagnosticPolicy()

    traj_jsonl = out_dir / "selfheal_trajectories.jsonl"
    trajectories: list[TaskRepairTrajectory] = []

    with traj_jsonl.open("w", encoding="utf-8") as f:
        for task in active_tasks:
            tr = run_closed_loop_repair(
                task,
                task.naive_pass1_params,
                out_dir / task.task_id,
                policy=active_policy,
                max_iters=max_iters,
            )
            trajectories.append(tr)
            f.write(json.dumps(asdict(tr), ensure_ascii=False) + "\n")
            f.flush()

    n_total = len(trajectories)
    n_p1 = sum(1 for t in trajectories if t.pass_at_1)
    n_cl = sum(1 for t in trajectories if t.closed_loop_passed)
    p1_pct = round(n_p1 / max(n_total, 1) * 100.0, 2)
    cl_pct = round(n_cl / max(n_total, 1) * 100.0, 2)
    lift_pp = round(cl_pct - p1_pct, 2)
    passed_iters = [t.iterations_used for t in trajectories if t.closed_loop_passed]
    avg_it = round(float(np.mean(passed_iters)), 2) if passed_iters else 0.0

    summary = SelfHealSuiteSummary(
        policy_name=active_policy.name,
        total_tasks=n_total,
        pass_at_1_count=n_p1,
        pass_at_1_rate_pct=p1_pct,
        closed_loop_count=n_cl,
        closed_loop_rate_pct=cl_pct,
        pass_rate_lift_pp=lift_pp,
        avg_iterations_to_pass=avg_it,
        total_cost_usd=round(sum(t.total_cost_usd for t in trajectories), 6),
        elapsed_sec=round(time.perf_counter() - t_start, 2),
        chart_path=None,
        report_md_path=None,
        trajectories=trajectories,
    )

    chart = _render_selfheal_chart(summary, out_dir / "selfheal_benchmark_chart.png")
    report = _write_selfheal_report_md(summary, out_dir / "selfheal_report.md")
    summary.chart_path = str(chart)
    summary.report_md_path = str(report)

    (out_dir / "selfheal_summary.json").write_text(
        json.dumps(asdict(summary), indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary
