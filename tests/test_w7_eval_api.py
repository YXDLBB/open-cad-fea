"""W7 HTTP evaluation API tests for n8n multi-LLM benchmarking integration."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import requests

from open_cad_fea.api.server import create_eval_server


def _start_test_server(tmp_path: Path) -> tuple[Any, str]:
    server = create_eval_server(host="127.0.0.1", port=0, runs_root=tmp_path / "api_runs")
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def test_w7_eval_api_health_tasks_and_guardrails(tmp_path: Path) -> None:
    server, base = _start_test_server(tmp_path)
    try:
        # 1. GET /health
        r_health = requests.get(f"{base}/health", timeout=10)
        assert r_health.status_code == 200
        j_health = r_health.json()
        assert j_health["ok"] is True
        assert j_health["data"]["task_count"] == 15

        # 2. GET /materials
        r_mat = requests.get(f"{base}/materials", timeout=10)
        assert r_mat.status_code == 200
        assert "AL_6061_T6" in r_mat.json()["data"]["materials"]

        # 3. GET /tasks with filter & schema + coordinate_constraints presence
        r_tasks = requests.get(
            f"{base}/tasks",
            params={"task_ids": "CFB-001,CFB-005,CFB-007,CFB-014"},
            timeout=10,
        )
        assert r_tasks.status_code == 200
        j_tasks = r_tasks.json()
        assert j_tasks["ok"] is True
        assert j_tasks["data"]["count"] == 4
        assert "SI-mm" in j_tasks["data"]["system_prompt"]
        assert "arm_tip_height_mm = 20.0" in j_tasks["data"]["system_prompt"]
        by_id = {t["task_id"]: t for t in j_tasks["data"]["tasks"]}
        first_task = by_id["CFB-001"]
        assert "base_len_mm" in first_task["param_schema"]
        assert "reference_params" not in first_task
        assert first_task["fixed_surface"]["name"] == "BASE_BOTTOM"
        assert first_task["load_surface"]["name"] == "MOTOR_FACE"
        assert by_id["CFB-007"]["coordinate_constraints"]["locked_params"]["arm_tip_height_mm"] == 20.0
        assert by_id["CFB-014"]["coordinate_constraints"]["locked_params"]["total_height_mm"] == 17.0

        # 4. POST /evaluate validation error -> HTTP 400
        r_bad = requests.post(f"{base}/evaluate", json={"task_id": ""}, timeout=10)
        assert r_bad.status_code == 400
        assert r_bad.json()["error_code"] == "ERR_BAD_REQUEST"

        # 5. POST /evaluate unknown task -> HTTP 200 with structured ERR_UNKNOWN_TASK
        r_unk = requests.post(
            f"{base}/evaluate",
            json={"task_id": "CFB-999", "params": {}, "run_id": "test-run", "model": "gpt-4o"},
            timeout=10,
        )
        assert r_unk.status_code == 200
        assert r_unk.json()["ok"] is False
        assert r_unk.json()["error_code"] == "ERR_UNKNOWN_TASK"

        # 6. POST /build with invalid params -> structured ERR_INVALID_PARAMS
        r_inv = requests.post(
            f"{base}/build",
            json={
                "category": "l_bracket",
                "params": {"base_len_mm": 9999.0},
                "material_key": "AL_6061_T6",
            },
            timeout=10,
        )
        assert r_inv.status_code == 200
        assert r_inv.json()["ok"] is False
        assert r_inv.json()["error_code"] == "ERR_INVALID_PARAMS"
    finally:
        server.shutdown()
        server.server_close()
