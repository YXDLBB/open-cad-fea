"""W6-W8 tests: live MCP stdio protocol session + guarded error codes + closed-loop self-healing."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from open_cad_fea.agent.loop import run_closed_loop_repair
from open_cad_fea.bench.grader import load_tasks_jsonl


async def _exercise_mcp_stdio(tmp_dir: Path) -> None:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "open_cad_fea.mcp.server"],
    )
    async with stdio_client(server_params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()

        tools_resp = await session.list_tools()
        tool_names = {t.name for t in tools_resp.tools}
        assert {
            "list_materials",
            "list_benchmark_tasks",
            "check_step_geometry",
            "build_template",
            "evaluate_benchmark_candidate",
        }.issubset(tool_names)

        # 1. Valid tool call: list_benchmark_tasks
        tasks_res = await session.call_tool("list_benchmark_tasks", {})
        tasks_json = json.loads(getattr(tasks_res.content[0], "text", ""))
        assert tasks_json["ok"] is True
        assert tasks_json["data"]["count"] == 15

        # 2. Invalid parameter boundary guardrail -> structured ERR_INVALID_PARAMS (no crash)
        bad_res = await session.call_tool(
            "build_template",
            {
                "category": "l_bracket",
                "params": {"base_len_mm": 9999.0, "gusset_thick_mm": 50.0},
                "material_key": "AL_6061_T6",
            },
        )
        bad_json = json.loads(getattr(bad_res.content[0], "text", ""))
        assert bad_json["ok"] is False
        assert bad_json["error_code"] == "ERR_INVALID_PARAMS"

        # 3. Unknown task guardrail -> structured ERR_UNKNOWN_TASK
        unk_res = await session.call_tool(
            "evaluate_benchmark_candidate",
            {"task_id": "CFB-999", "params": {}},
        )
        unk_json = json.loads(getattr(unk_res.content[0], "text", ""))
        assert unk_json["ok"] is False
        assert unk_json["error_code"] == "ERR_UNKNOWN_TASK"

        # 4. Valid build_template -> STEP exported + 4 B-Rep hard checks PASS
        ok_res = await session.call_tool(
            "build_template",
            {
                "category": "l_bracket",
                "params": {"base_len_mm": 64.0, "base_thick_mm": 5.5, "flange_thick_mm": 6.0},
                "material_key": "AL_6061_T6",
                "out_dir": str(tmp_dir / "mcp_cad"),
            },
        )
        ok_json = json.loads(getattr(ok_res.content[0], "text", ""))
        assert ok_json["ok"] is True
        assert ok_json["data"]["geometry_check"]["passed"] is True
        assert Path(ok_json["data"]["step_path"]).exists()


@pytest.mark.slow
def test_mcp_stdio_server_end_to_end(tmp_path: Path) -> None:
    asyncio.run(_exercise_mcp_stdio(tmp_path))


@pytest.mark.slow
@pytest.mark.fea
def test_closed_loop_self_healing_recovers_stress_and_keepin_failures(tmp_path: Path) -> None:
    tasks = {t.task_id: t for t in load_tasks_jsonl()}

    # CFB-002: naive draft is under-strength / too flexible -> must fail Pass@1 and heal <= 4 iters
    tr2 = run_closed_loop_repair(
        tasks["CFB-002"],
        tasks["CFB-002"].naive_pass1_params,
        tmp_path / "cfb002",
        max_iters=4,
    )
    assert tr2.pass_at_1 is False
    assert tr2.closed_loop_passed is True
    assert 2 <= tr2.iterations_used <= 4

    # CFB-005: naive draft collides with Keep-In cable corridor -> must fail Pass@1 and heal <= 4 iters
    tr5 = run_closed_loop_repair(
        tasks["CFB-005"],
        tasks["CFB-005"].naive_pass1_params,
        tmp_path / "cfb005",
        max_iters=4,
    )
    assert tr5.pass_at_1 is False
    assert any(f.startswith("FATAL_KEEPIN_COLLISION") for f in tr5.traces[0].fatal_flaws)
    assert tr5.closed_loop_passed is True
    assert tr5.traces[-1].keepin_interference_mm3 <= 1e-3


def test_openai_compat_policy_extracts_fenced_and_think_json() -> None:
    """OpenAICompatLLMPolicy must strip <think> blocks and markdown fences, and reject placeholders."""
    from open_cad_fea.agent.policies import OpenAICompatLLMPolicy

    raw = '<think>Let me analyze the stress.</think>\n```json\n{"params": {"flange_thick_mm": 7.0}, "rationale": "stiffen"}\n```'
    parsed = OpenAICompatLLMPolicy._extract_json_payload(raw)
    assert parsed["params"]["flange_thick_mm"] == 7.0
    assert parsed["rationale"] == "stiffen"

    for bad in ("", "(The model did not produce output)", "   ", '{"rationale": "no params"}'):
        try:
            OpenAICompatLLMPolicy._extract_json_payload(bad)
            raise AssertionError(f"Expected ValueError for {bad!r}")
        except ValueError:
            pass


def test_openai_compat_policy_retries_on_upstream_placeholder(monkeypatch) -> None:
    """Upstream placeholder like '(The model...' must trigger bounded retry and recover."""
    from open_cad_fea.agent.policies import OpenAICompatLLMPolicy

    tasks = {t.task_id: t for t in load_tasks_jsonl()}
    calls = {"n": 0}

    class _FakeResp:
        def __init__(self, content: str) -> None:
            self._content = content

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [{"message": {"content": self._content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 40},
            }

    def _fake_post(*args, **kwargs):
        calls["n"] += 1
        assert kwargs["json"]["max_tokens"] == 4096
        if calls["n"] == 1:
            return _FakeResp("(The model returned empty content)")
        return _FakeResp('{"params": {"base_thick_mm": 6.5}, "rationale": "recovered"}')

    import requests

    monkeypatch.setattr(requests, "post", _fake_post)
    policy = OpenAICompatLLMPolicy(
        model="auto/deepseek-v4.1-flash",
        api_base="http://magpie.local/v1",
        api_key="test-key",
        max_retries=3,
        retry_backoff_sec=0.0,
    )
    prop = policy.propose_repair(tasks["CFB-001"], {"base_thick_mm": 5.0}, {}, 1)
    assert calls["n"] == 2
    assert prop.params["base_thick_mm"] == 6.5
    assert prop.rationale == "recovered"
    assert "gmsh" not in sys.modules

