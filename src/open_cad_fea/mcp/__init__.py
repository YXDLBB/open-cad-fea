"""Standard MCP Server and guarded structured-JSON CAD/CAE tools."""

from open_cad_fea.mcp.tools import (
    diagnose_grade_result,
    map_hotspots_to_features,
    tool_build_template,
    tool_check_step_geometry,
    tool_evaluate_benchmark_candidate,
    tool_list_benchmark_tasks,
    tool_list_materials,
)

__all__ = [
    "diagnose_grade_result",
    "map_hotspots_to_features",
    "tool_build_template",
    "tool_check_step_geometry",
    "tool_evaluate_benchmark_candidate",
    "tool_list_benchmark_tasks",
    "tool_list_materials",
]
