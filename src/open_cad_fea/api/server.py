"""Zero-dependency HTTP evaluation server for W7 multi-LLM benchmarking (e.g. n8n orchestrators).

Endpoints:
- GET  /health    -> service readiness & benchmark catalog count
- GET  /materials -> available engineering material constants
- GET  /tasks     -> full cad-fea-bench v1.0 tasks with parameter schemas & guardrail system prompt
                     (supports ?task_ids=CFB-001,CFB-002&category=l_bracket&difficulty=medium)
- POST /evaluate  -> guarded GPL-isolated CAD+Gmsh+CalculiX evaluation returning structured diagnostics
- POST /build     -> guarded parametric template build + 4 B-Rep hard checks

Every response returns JSON with consistent structure:
{"ok": bool, "error_code": str | None, "error_message": str | None, "data": dict | None}
"""

from __future__ import annotations

import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from open_cad_fea import __version__
from open_cad_fea.bench.grader import load_tasks_jsonl
from open_cad_fea.cad.templates.cantilever_fixture import CantileverFixtureParams
from open_cad_fea.cad.templates.l_bracket import LBracketParams
from open_cad_fea.cad.templates.reducer_flange import ReducerFlangeParams
from open_cad_fea.mcp.tools import (
    tool_build_template,
    tool_evaluate_benchmark_candidate,
    tool_list_materials,
)
from open_cad_fea.schemas import get_project_root

_TEMPLATE_PARAM_MODELS = {
    "l_bracket": LBracketParams,
    "cantilever_fixture": CantileverFixtureParams,
    "reducer_flange": ReducerFlangeParams,
}

_SAFE_SEGMENT_RE = re.compile(r"[^a-zA-Z0-9._-]+")


def _safe_segment(value: str, fallback: str) -> str:
    cleaned = _SAFE_SEGMENT_RE.sub("_", value.strip()).strip("._")
    return cleaned[:64] if cleaned else fallback


def _load_system_prompt() -> str:
    skill_path = get_project_root() / "skills" / "open-cad-fea" / "SKILL.md"
    if skill_path.exists():
        return skill_path.read_text(encoding="utf-8")
    return (
        "You are an expert structural FEA engineer. "
        'Return ONLY a valid JSON object with keys "params" and "rationale".'
    )


def _category_param_schema(category: str) -> dict[str, Any]:
    model_cls = _TEMPLATE_PARAM_MODELS.get(category)
    if model_cls is None:
        return {}
    raw = model_cls.model_json_schema()
    props = raw.get("properties", {})
    compact: dict[str, dict[str, Any]] = {}
    for key, spec in props.items():
        compact[key] = {
            k: spec[k]
            for k in ("type", "default", "minimum", "maximum")
            if k in spec
        }
    return compact


def _compact_surface_rule(rule: Any) -> dict[str, Any]:
    data = rule.model_dump(mode="json")
    return {
        k: v
        for k, v in data.items()
        if v is not None
        and k in ("name", "axis", "coord_mm", "coord_tol_mm", "bbox_min_mm", "bbox_max_mm")
    }


def _build_coordinate_constraints(task: Any) -> dict[str, Any]:
    """Derive explicit surface-coordinate and parameter-lock guardrails for LLM prompts."""
    fixed = _compact_surface_rule(task.fixed_surface)
    load = _compact_surface_rule(task.load_surface)
    locked_params: dict[str, float] = {}
    rules: list[str] = []

    if task.category == "cantilever_fixture":
        if load.get("axis") == "z" and load.get("coord_mm") is not None:
            locked_tip_h = round(float(load["coord_mm"]) * 2.0, 4)
            locked_params["arm_tip_height_mm"] = locked_tip_h
            rules.append(
                f"TIP_PAD_TOP sits at Z = arm_tip_height_mm / 2; MUST keep arm_tip_height_mm = {locked_tip_h} mm "
                f"(so Z = {load['coord_mm']} ± {load.get('coord_tol_mm', 0.05)} mm) to avoid FATAL_WRONG_SURFACE."
            )
        bbox_min = load.get("bbox_min_mm") or []
        if len(bbox_min) >= 1 and bbox_min[0] is not None:
            x_min_req = float(bbox_min[0])
            rules.append(
                f"TIP_PAD_TOP requires X >= {x_min_req} mm (pad starts at total_len_mm - tip_len_mm, "
                f"default tip_len_mm=32.0; keep total_len_mm >= {round(x_min_req + 32.0, 1)} mm)."
            )
    elif task.category == "reducer_flange":
        if load.get("axis") == "z" and load.get("coord_mm") is not None:
            locked_h = round(float(load["coord_mm"]), 4)
            locked_params["total_height_mm"] = locked_h
            rules.append(
                f"BOSS_TOP sits at Z = total_height_mm; MUST keep total_height_mm = {locked_h} mm "
                f"(± {load.get('coord_tol_mm', 0.05)} mm) to avoid FATAL_WRONG_SURFACE."
            )
    elif task.category == "l_bracket":
        rules.append("BASE_BOTTOM is fixed at Z = 0.0 mm and MOTOR_FACE is at X = 0.0 mm.")
        for box in task.keep_in_boxes or []:
            rules.append(
                f"Keep-in box {box.name} occupies X in [{box.xmin}, {box.xmax}], Y in [{box.ymin}, {box.ymax}], "
                f"Z in [{box.zmin}, {box.zmax}] mm; ensure flange_thick_mm + gusset_len_mm <= {box.xmin} mm "
                f"and base_thick_mm <= {box.zmin} mm so no solid enters the clearance zone."
            )

    return {
        "fixed_surface": fixed,
        "load_surface": load,
        "locked_params": locked_params,
        "rules": rules,
    }


def build_tasks_payload(
    *,
    task_ids: list[str] | None = None,
    category: str | None = None,
    difficulty: str | None = None,
    include_reference: bool = False,
) -> dict[str, Any]:
    """Build full task catalog payload with parameter bounds and system prompt for LLM evaluation."""
    tasks = load_tasks_jsonl()
    id_filter = {tid.strip() for tid in (task_ids or []) if tid.strip()}
    filtered = []
    for task in tasks:
        if id_filter and task.task_id not in id_filter:
            continue
        if category and task.category != category:
            continue
        if difficulty and task.difficulty != difficulty:
            continue
        item: dict[str, Any] = {
            "task_id": task.task_id,
            "category": task.category,
            "difficulty": task.difficulty,
            "title": task.title,
            "prompt": task.prompt,
            "material_key": task.material_key,
            "envelope_min_mm": task.envelope_min_mm,
            "envelope_max_mm": task.envelope_max_mm,
            "max_mass_g": task.max_mass_g,
            "min_sf_p995": task.min_sf_p995,
            "max_disp_mm": task.max_disp_mm,
            "min_f1_hz": task.min_f1_hz,
            "fixed_surface": _compact_surface_rule(task.fixed_surface),
            "load_surface": _compact_surface_rule(task.load_surface),
            "remote_load": task.remote_load.model_dump(mode="json"),
            "coordinate_constraints": _build_coordinate_constraints(task),
            "keep_in_boxes": [b.model_dump(mode="json") for b in task.keep_in_boxes],
            "tunable_param_keys": list(task.naive_pass1_params.keys()),
            "param_schema": _category_param_schema(task.category),
            "naive_pass1_params": task.naive_pass1_params,
        }
        if include_reference:
            item["reference_params"] = task.reference_params
        filtered.append(item)

    return {
        "ok": True,
        "error_code": None,
        "error_message": None,
        "data": {
            "count": len(filtered),
            "system_prompt": _load_system_prompt(),
            "tasks": filtered,
        },
    }


def _make_handler(runs_root: Path) -> type[BaseHTTPRequestHandler]:
    class EvalRequestHandler(BaseHTTPRequestHandler):
        server_version = f"open-cad-fea/{__version__}"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep stdout clean for Docker / service logs
            super().log_message(format, *args)

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
            try:
                content_len = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None, "Invalid Content-Length header"
            if content_len <= 0:
                return None, "Request body is required"
            if content_len > 2 * 1024 * 1024:
                return None, "Request body exceeds 2 MB limit"
            raw = self.rfile.read(content_len)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                return None, f"Invalid JSON body: {exc}"
            if not isinstance(parsed, dict):
                return None, "Request JSON body must be an object"
            return parsed, None

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)

            if path == "/health":
                tasks = load_tasks_jsonl()
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "error_code": None,
                        "error_message": None,
                        "data": {
                            "service": "open-cad-fea-eval",
                            "version": __version__,
                            "task_count": len(tasks),
                        },
                    },
                )
                return

            if path == "/materials":
                self._send_json(HTTPStatus.OK, tool_list_materials())
                return

            if path == "/tasks":
                raw_ids = query.get("task_ids", [])
                task_ids: list[str] = []
                for chunk in raw_ids:
                    task_ids.extend(p.strip() for p in chunk.split(",") if p.strip())
                category = query.get("category", [None])[0]
                difficulty = query.get("difficulty", [None])[0]
                include_ref = (query.get("include_reference", ["false"])[0] or "false").lower() in {
                    "1",
                    "true",
                    "yes",
                }
                payload = build_tasks_payload(
                    task_ids=task_ids or None,
                    category=category,
                    difficulty=difficulty,
                    include_reference=include_ref,
                )
                self._send_json(HTTPStatus.OK, payload)
                return

            self._send_json(
                HTTPStatus.NOT_FOUND,
                {
                    "ok": False,
                    "error_code": "ERR_NOT_FOUND",
                    "error_message": f"Unknown GET endpoint: {path}",
                    "data": None,
                },
            )

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"

            body, err = self._read_json_body()
            if err is not None or body is None:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {
                        "ok": False,
                        "error_code": "ERR_BAD_REQUEST",
                        "error_message": err or "Invalid request",
                        "data": None,
                    },
                )
                return

            if path == "/evaluate":
                task_id = body.get("task_id")
                params = body.get("params")
                if not isinstance(task_id, str) or not task_id.strip():
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {
                            "ok": False,
                            "error_code": "ERR_BAD_REQUEST",
                            "error_message": "Field 'task_id' (non-empty string) is required",
                            "data": None,
                        },
                    )
                    return
                if not isinstance(params, dict):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {
                            "ok": False,
                            "error_code": "ERR_BAD_REQUEST",
                            "error_message": "Field 'params' (JSON object) is required",
                            "data": None,
                        },
                    )
                    return

                timeout_sec = int(body.get("timeout_sec", 120))
                timeout_sec = max(15, min(600, timeout_sec))

                run_seg = _safe_segment(str(body.get("run_id", "adhoc")), "adhoc")
                model_seg = _safe_segment(str(body.get("model", "unknown")), "unknown")
                task_seg = _safe_segment(task_id, "task")
                iter_num = body.get("iteration", 0)
                iter_seg = f"iter_{int(iter_num):02d}" if isinstance(iter_num, int) else "iter_00"
                out_dir = runs_root / run_seg / model_seg / task_seg / iter_seg

                resp = tool_evaluate_benchmark_candidate(
                    task_id.strip(),
                    params,
                    out_dir=str(out_dir),
                    timeout_sec=timeout_sec,
                )
                # Keep HTTP 200 for structured domain diagnostics (including ERR_INVALID_PARAMS / ERR_UNKNOWN_TASK)
                # so n8n can inspect resp.ok and resp.error_code without triggering unhandled transport retries.
                self._send_json(HTTPStatus.OK, resp)
                return

            if path == "/build":
                category = body.get("category")
                params = body.get("params")
                material_key = str(body.get("material_key", "AL_6061_T6"))
                if not isinstance(category, str) or not isinstance(params, dict):
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {
                            "ok": False,
                            "error_code": "ERR_BAD_REQUEST",
                            "error_message": "Fields 'category' (string) and 'params' (object) are required",
                            "data": None,
                        },
                    )
                    return
                resp = tool_build_template(category, params, material_key=material_key)
                self._send_json(HTTPStatus.OK, resp)
                return

            self._send_json(
                HTTPStatus.NOT_FOUND,
                {
                    "ok": False,
                    "error_code": "ERR_NOT_FOUND",
                    "error_message": f"Unknown POST endpoint: {path}",
                    "data": None,
                },
            )

    return EvalRequestHandler


def create_eval_server(
    host: str = "0.0.0.0",
    port: int = 8765,
    runs_root: Path | None = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer without blocking."""
    root = runs_root or (get_project_root() / "runs" / "w7_eval_api")
    root.mkdir(parents=True, exist_ok=True)
    return ThreadingHTTPServer((host, port), _make_handler(root))


def run_eval_server(
    host: str = "0.0.0.0",
    port: int = 8765,
    runs_root: Path | None = None,
) -> None:
    """Start the open-cad-fea HTTP evaluation server and serve forever."""
    server = create_eval_server(host=host, port=port, runs_root=runs_root)
    try:
        server.serve_forever()
    finally:
        server.server_close()
