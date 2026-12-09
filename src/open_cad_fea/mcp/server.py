"""Standard MCP Server exposing guarded headless CAD/CAE verification tools over stdio."""

from __future__ import annotations

import json
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # pragma: no cover - mcp 1.x fallback
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]

from open_cad_fea.mcp.tools import (
    tool_build_template,
    tool_check_step_geometry,
    tool_evaluate_benchmark_candidate,
    tool_list_benchmark_tasks,
    tool_list_materials,
)

mcp = _MCPServer(
    "open-cad-fea",
    instructions=(
        "Deterministic headless CAD+FEA server. All tools return compact structured JSON. "
        "Units are strictly mm, N, MPa, N*mm, g, Hz. Never exceed parameter bounds or request raw logs."
    ),
)


@mcp.tool()
def list_materials() -> str:
    """List available engineering materials (E, nu, density, allowable stress, target SF)."""
    return json.dumps(tool_list_materials(), ensure_ascii=False)


@mcp.tool()
def list_benchmark_tasks() -> str:
    """List all 15 cad-fea-bench v1.0 mechanical engineering benchmark tasks."""
    return json.dumps(tool_list_benchmark_tasks(), ensure_ascii=False)


@mcp.tool()
def check_step_geometry(step_path: str, material_key: str | None = None) -> str:
    """Run deterministic 4-point B-Rep hard checks (watertight, zero self-intersection, envelope, volume)."""
    return json.dumps(tool_check_step_geometry(step_path, material_key=material_key), ensure_ascii=False)


@mcp.tool()
def build_template(
    category: str,
    params: dict[str, Any],
    material_key: str = "AL_6061_T6",
    out_dir: str | None = None,
) -> str:
    """Build a parametric template (l_bracket | cantilever_fixture | reducer_flange), export STEP, and run 4 hard checks."""
    return json.dumps(
        tool_build_template(category, params, material_key=material_key, out_dir=out_dir),
        ensure_ascii=False,
    )


@mcp.tool()
def evaluate_benchmark_candidate(
    task_id: str,
    params: dict[str, Any],
    out_dir: str | None = None,
    timeout_sec: int = 120,
) -> str:
    """Run GPL-isolated Gmsh + CalculiX evaluation for a cad-fea-bench task and return structured diagnostics + hotspots."""
    return json.dumps(
        tool_evaluate_benchmark_candidate(
            task_id, params, out_dir=out_dir, timeout_sec=timeout_sec
        ),
        ensure_ascii=False,
    )


def main() -> None:
    """Run the open-cad-fea MCP server on stdio transport."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
