"""Thin native Python closed-loop self-healing orchestrator and pluggable repair policies."""

from open_cad_fea.agent.loop import (
    IterationTrace,
    SelfHealSuiteSummary,
    TaskRepairTrajectory,
    run_benchmark_selfheal_suite,
    run_closed_loop_repair,
)
from open_cad_fea.agent.policies import (
    OpenAICompatLLMPolicy,
    PhysicsDiagnosticPolicy,
    RepairPolicy,
)

__all__ = [
    "IterationTrace",
    "OpenAICompatLLMPolicy",
    "PhysicsDiagnosticPolicy",
    "RepairPolicy",
    "SelfHealSuiteSummary",
    "TaskRepairTrajectory",
    "run_benchmark_selfheal_suite",
    "run_closed_loop_repair",
]
