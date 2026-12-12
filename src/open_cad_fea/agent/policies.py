"""Pluggable repair policies: deterministic physics-diagnostic policy + OpenAI-compatible LLM policy."""

from __future__ import annotations

import abc
import json
import os
from dataclasses import dataclass
from typing import Any

import requests

from open_cad_fea.bench.schema import BenchmarkTask
from open_cad_fea.schemas import get_project_root


@dataclass
class PolicyProposal:
    """Next candidate parameter proposal plus optional LLM token/cost accounting."""

    params: dict[str, Any]
    rationale: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


class RepairPolicy(abc.ABC):
    """Interface for any deterministic or LLM-based closed-loop structural repair policy."""

    name: str

    @abc.abstractmethod
    def propose_repair(
        self,
        task: BenchmarkTask,
        current_params: dict[str, Any],
        diagnostic: dict[str, Any],
        iteration: int,
    ) -> PolicyProposal:
        """Consume compact MCP diagnostic JSON and emit repaired parametric CAD values."""


def _clamp(val: float, lo: float, hi: float, step: float = 0.5) -> float:
    clamped = max(lo, min(hi, val))
    return round(round(clamped / step) * step, 4)


class PhysicsDiagnosticPolicy(RepairPolicy):
    """Deterministic engineering repair policy consuming exact MCP diagnostic JSON & hotspot zones.

    Implements the strict priority order in skills/open-cad-fea/SKILL.md:
      1. Resolve keep-in collisions and envelope bounds.
      2. Reinforce failing stress / deflection / modal zones guided by hotspot coordinates.
      3. Trim non-critical thickness when mass exceeds budget.
    """

    name = "physics_diagnostic_v1"

    def propose_repair(
        self,
        task: BenchmarkTask,
        current_params: dict[str, Any],
        diagnostic: dict[str, Any],
        iteration: int,
    ) -> PolicyProposal:
        p = dict(current_params)
        checks = diagnostic["hard_checks"]
        metrics = diagnostic["metrics"]
        flaws = diagnostic["fatal_flaws"]
        zones = {h.get("feature_zone", "") for h in diagnostic.get("hotspots", [])}
        actions: list[str] = []

        if task.category == "l_bracket":
            # 1. Envelope constraint on X (base_len_mm)
            max_x = task.envelope_max_mm[0]
            if float(p.get("base_len_mm", 68.0)) > max_x:
                p["base_len_mm"] = _clamp(max_x - 2.0, 52.0, max_x, step=1.0)
                actions.append(f"clamp base_len_mm={p['base_len_mm']}")

            # 2. Keep-In clearance avoidance (retract gusset_len_mm behind keep-in xmin)
            if any(f.startswith("FATAL_KEEPIN_COLLISION") for f in flaws):
                for box in task.keep_in_boxes:
                    flange_t = float(p.get("flange_thick_mm", 6.0))
                    safe_glen = _clamp(box.xmin - flange_t - 4.0, 18.0, 44.0, step=1.0)
                    p["gusset_len_mm"] = safe_glen
                    actions.append(f"retract gusset_len_mm={safe_glen} to clear {box.name}")

            # 3. Structural strength / stiffness / modal reinforcement
            sf = metrics.get("sf_p995")
            disp = metrics.get("max_disp_mm")
            f1 = metrics.get("first_frequency_hz")
            need_stiff = (
                (not checks.get("sf_ok", True))
                or (not checks.get("disp_ok", True))
                or (not checks.get("modal_ok", True))
            )
            if need_stiff:
                ratio = 1.0
                if sf is not None and sf > 0:
                    ratio = max(ratio, task.min_sf_p995 / sf)
                if disp is not None and disp > 0:
                    ratio = max(ratio, disp / task.max_disp_mm)
                if f1 is not None and task.min_f1_hz is not None and f1 > 0:
                    ratio = max(ratio, (task.min_f1_hz / f1) ** 1.5)
                gain = min(max(ratio**0.55, 1.15), 1.75)

                p["gusset_height_mm"] = _clamp(
                    float(p.get("gusset_height_mm", 40.0)) * gain, 32.0, 50.0, step=2.0
                )
                p["flange_thick_mm"] = _clamp(
                    float(p.get("flange_thick_mm", 5.0)) * gain, 4.0, 8.5, step=0.5
                )
                p["gusset_thick_mm"] = _clamp(
                    float(p.get("gusset_thick_mm", 3.5)) * gain, 3.0, 5.5, step=0.5
                )
                if "root_fillet" in zones or not checks.get("sf_ok", True):
                    p["root_fillet_r_mm"] = _clamp(
                        float(p.get("root_fillet_r_mm", 3.0)) + 1.0, 2.5, 5.0, step=0.5
                    )
                if not any(f.startswith("FATAL_KEEPIN_COLLISION") for f in flaws):
                    max_allowed_glen = float(p.get("base_len_mm", 64.0)) - float(p["flange_thick_mm"]) - 4.0
                    if task.keep_in_boxes:
                        max_allowed_glen = min(
                            max_allowed_glen,
                            min(b.xmin for b in task.keep_in_boxes) - float(p["flange_thick_mm"]) - 4.0,
                        )
                    p["gusset_len_mm"] = _clamp(
                        float(p.get("gusset_len_mm", 32.0)) * min(gain, 1.35),
                        24.0,
                        max(24.0, max_allowed_glen),
                        step=2.0,
                    )
                if disp is not None and disp > task.max_disp_mm * 1.2:
                    p["base_thick_mm"] = _clamp(
                        float(p.get("base_thick_mm", 5.0)) * min(gain, 1.3), 4.0, 7.5, step=0.5
                    )
                actions.append(f"reinforce l_bracket (gain={gain:.2f}, zones={sorted(zones)})")

            # 4. Mass reduction when overweight
            elif not checks.get("mass_ok", True) and metrics.get("mass_g"):
                m_ratio = task.max_mass_g / float(metrics["mass_g"])
                trim = max(0.68, min(0.92, m_ratio * 0.94))
                p["base_thick_mm"] = _clamp(float(p.get("base_thick_mm", 7.0)) * trim, 3.5, 8.0, step=0.5)
                p["flange_thick_mm"] = _clamp(float(p.get("flange_thick_mm", 7.0)) * max(trim, 0.78), 4.0, 8.0, step=0.5)
                p["gusset_thick_mm"] = _clamp(float(p.get("gusset_thick_mm", 5.0)) * trim, 3.0, 6.0, step=0.5)
                p["base_len_mm"] = _clamp(float(p.get("base_len_mm", 66.0)) - 2.0, 56.0, max_x, step=2.0)
                actions.append(f"trim l_bracket mass (trim={trim:.2f})")

            # Ensure internal geometric consistency before returning
            flange_t = float(p.get("flange_thick_mm", 6.0))
            base_l = float(p.get("base_len_mm", 64.0))
            max_glen_geom = base_l - flange_t - 3.0
            if task.keep_in_boxes:
                max_glen_geom = min(
                    max_glen_geom, min(b.xmin for b in task.keep_in_boxes) - flange_t - 3.5
                )
            p["gusset_len_mm"] = _clamp(float(p.get("gusset_len_mm", 34.0)), 18.0, max(18.0, max_glen_geom), step=1.0)
            p["gusset_height_mm"] = _clamp(
                float(p.get("gusset_height_mm", 44.0)), 24.0, 72.0 - float(p.get("base_thick_mm", 6.0)) - 3.0, step=1.0
            )

        elif task.category == "cantilever_fixture":
            sf = metrics.get("sf_p995")
            disp = metrics.get("max_disp_mm")
            f1 = metrics.get("first_frequency_hz")
            need_stiff = (
                (not checks.get("sf_ok", True))
                or (not checks.get("disp_ok", True))
                or (not checks.get("modal_ok", True))
            )
            if need_stiff:
                ratio = 1.0
                if sf is not None and sf > 0:
                    ratio = max(ratio, task.min_sf_p995 / sf)
                if disp is not None and disp > 0:
                    ratio = max(ratio, disp / task.max_disp_mm)
                if f1 is not None and task.min_f1_hz is not None and f1 > 0:
                    ratio = max(ratio, (task.min_f1_hz / f1) ** 1.6)
                gain = min(max(ratio**0.5, 1.15), 1.65)
                p["arm_root_height_mm"] = _clamp(
                    float(p.get("arm_root_height_mm", 36.0)) * gain, 28.0, 50.0, step=2.0
                )
                p["flange_wall_mm"] = _clamp(
                    float(p.get("flange_wall_mm", 4.0)) * gain, 3.5, 6.5, step=0.5
                )
                p["arm_width_mm"] = _clamp(
                    float(p.get("arm_width_mm", 18.0)) * min(gain, 1.35), 16.0, 26.0, step=2.0
                )
                p["mount_thick_mm"] = _clamp(
                    float(p.get("mount_thick_mm", 9.0)) + 1.0, 8.0, 11.0, step=1.0
                )
                actions.append(f"stiffen cantilever I-beam (gain={gain:.2f})")

            elif not checks.get("mass_ok", True) and metrics.get("mass_g"):
                m_ratio = task.max_mass_g / float(metrics["mass_g"])
                trim = max(0.65, min(0.90, m_ratio * 0.94))
                p["web_thick_mm"] = _clamp(float(p.get("web_thick_mm", 6.0)) * trim, 3.5, 8.0, step=0.5)
                p["arm_width_mm"] = _clamp(float(p.get("arm_width_mm", 24.0)) * max(trim, 0.78), 16.0, 26.0, step=2.0)
                p["mount_thick_mm"] = _clamp(float(p.get("mount_thick_mm", 11.0)) * max(trim, 0.80), 8.0, 12.0, step=1.0)
                p["flange_wall_mm"] = _clamp(float(p.get("flange_wall_mm", 5.5)) * max(trim, 0.80), 3.5, 6.0, step=0.5)
                actions.append(f"trim cantilever fixture mass (trim={trim:.2f})")

        elif task.category == "reducer_flange":
            max_z = task.envelope_max_mm[2]
            if float(p.get("total_height_mm", 22.0)) > max_z:
                p["total_height_mm"] = _clamp(max_z - 1.0, 14.0, max_z, step=1.0)
                actions.append(f"clamp total_height_mm={p['total_height_mm']}")

            sf = metrics.get("sf_p995")
            disp = metrics.get("max_disp_mm")
            f1 = metrics.get("first_frequency_hz")
            need_stiff = (
                (not checks.get("sf_ok", True))
                or (not checks.get("disp_ok", True))
                or (not checks.get("modal_ok", True))
            )
            if need_stiff:
                ratio = 1.0
                if sf is not None and sf > 0:
                    ratio = max(ratio, task.min_sf_p995 / sf)
                if disp is not None and disp > 0:
                    ratio = max(ratio, disp / task.max_disp_mm)
                if f1 is not None and task.min_f1_hz is not None and f1 > 0:
                    ratio = max(ratio, (task.min_f1_hz / f1) ** 1.5)
                gain = min(max(ratio**0.55, 1.20), 1.75)
                p["base_thick_mm"] = _clamp(float(p.get("base_thick_mm", 5.0)) * gain, 5.0, 9.0, step=0.5)
                p["rib_thick_mm"] = _clamp(float(p.get("rib_thick_mm", 3.5)) * gain, 3.5, 6.5, step=0.5)
                p["boss_od_mm"] = _clamp(float(p.get("boss_od_mm", 52.0)) + 4.0, 50.0, 58.0, step=2.0)
                actions.append(f"reinforce reducer flange (gain={gain:.2f})")

            elif not checks.get("mass_ok", True) and metrics.get("mass_g"):
                m_ratio = task.max_mass_g / float(metrics["mass_g"])
                trim = max(0.55, min(0.88, m_ratio * 0.92))
                p["base_thick_mm"] = _clamp(float(p.get("base_thick_mm", 9.0)) * trim, 4.5, 9.0, step=0.5)
                p["rib_thick_mm"] = _clamp(float(p.get("rib_thick_mm", 6.0)) * trim, 3.5, 6.5, step=0.5)
                p["boss_od_mm"] = _clamp(float(p.get("boss_od_mm", 56.0)) - 2.0, 52.0, 56.0, step=2.0)
                actions.append(f"trim reducer flange mass (trim={trim:.2f})")

            # Ensure base_thick stays cleanly below total_height - 5 mm
            th = float(p.get("total_height_mm", 22.0))
            p["base_thick_mm"] = _clamp(float(p.get("base_thick_mm", 6.5)), 4.0, th - 5.0, step=0.5)

        if not actions:
            actions.append(f"iteration {iteration} minor tuning")

        return PolicyProposal(params=p, rationale="; ".join(actions))


class OpenAICompatLLMPolicy(RepairPolicy):
    """Thin native Python OpenAI-compatible HTTP LLM policy (zero heavy Agent frameworks).

    Works with OpenAI, DeepSeek, Qwen, Gemini OpenAI-compat, Claude proxy, Magpie, or local Ollama.
    Includes resilience for reasoning models (`<think>` stripping, markdown fence cleanup,
    empty/placeholder response detection such as `"(The model..."`, and bounded retry with backoff).
    """

    _PLACEHOLDER_PREFIXES = ("(the model", "[empty", "error:", "sorry, i cannot")

    def __init__(
        self,
        *,
        model: str,
        api_base: str | None = None,
        api_key: str | None = None,
        input_cost_per_1m: float = 0.50,
        output_cost_per_1m: float = 1.50,
        timeout_sec: int = 120,
        max_tokens: int = 4096,
        max_retries: int = 3,
        retry_backoff_sec: float = 2.0,
    ) -> None:
        self.model = model
        self.name = f"llm:{model}"
        self.api_base = (api_base or os.environ.get("OPENAI_API_BASE", "https://api.openai.com/v1")).rstrip("/")
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.input_cost_per_1m = input_cost_per_1m
        self.output_cost_per_1m = output_cost_per_1m
        self.timeout_sec = timeout_sec
        self.max_tokens = max_tokens
        self.max_retries = max(1, int(max_retries))
        self.retry_backoff_sec = max(0.0, float(retry_backoff_sec))

        skill_path = get_project_root() / "skills" / "open-cad-fea" / "SKILL.md"
        self.system_prompt = (
            skill_path.read_text(encoding="utf-8")
            if skill_path.exists()
            else "You are an expert structural FEA engineer. Return ONLY a JSON object with keys 'params' and 'rationale'."
        )

    @classmethod
    def _extract_json_payload(cls, raw_content: str) -> dict[str, Any]:
        """Sanitize reasoning tags / markdown fences and parse JSON object from LLM output."""
        import re

        text = (raw_content or "").strip()
        if not text:
            raise ValueError("LLM_EMPTY_CONTENT: upstream returned empty message content")
        lowered = text.lower()
        if any(lowered.startswith(prefix) for prefix in cls._PLACEHOLDER_PREFIXES):
            raise ValueError(f"LLM_UPSTREAM_PLACEHOLDER: upstream returned non-JSON placeholder: {text[:120]!r}")

        cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()

        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace >= 0 and last_brace > first_brace:
            cleaned = cleaned[first_brace : last_brace + 1]

        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise TypeError("LLM_JSON_NOT_OBJECT: expected top-level JSON object")
        params = parsed.get("params")
        if not isinstance(params, dict) or len(params) == 0:
            raise ValueError("LLM_MISSING_PARAMS: JSON response missing non-empty 'params' object")
        return parsed

    def propose_repair(
        self,
        task: BenchmarkTask,
        current_params: dict[str, Any],
        diagnostic: dict[str, Any],
        iteration: int,
    ) -> PolicyProposal:
        import time

        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is not set for OpenAICompatLLMPolicy")

        user_msg = json.dumps(
            {
                "task_id": task.task_id,
                "category": task.category,
                "prompt": task.prompt,
                "iteration": iteration,
                "current_params": current_params,
                "mcp_diagnostic": diagnostic,
                "instruction": (
                    'Return strictly valid JSON: {"params": {...}, "rationale": "..."} '
                    "fixing all failing_checks and fatal_flaws while respecting parameter keys."
                ),
            },
            ensure_ascii=False,
        )

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = requests.post(
                    f"{self.api_base}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "temperature": 0.1,
                        "max_tokens": self.max_tokens,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": self.system_prompt},
                            {"role": "user", "content": user_msg},
                        ],
                    },
                    timeout=self.timeout_sec,
                )
                resp.raise_for_status()
                body = resp.json()
                choices = body.get("choices") or []
                if not choices:
                    raise ValueError("LLM_NO_CHOICES: upstream response contained empty choices")
                content = str((choices[0].get("message") or {}).get("content") or "")
                parsed = self._extract_json_payload(content)

                usage = body.get("usage", {})
                p_tok = int(usage.get("prompt_tokens", 0))
                c_tok = int(usage.get("completion_tokens", 0))
                cost = (p_tok * self.input_cost_per_1m + c_tok * self.output_cost_per_1m) / 1_000_000.0

                merged = {**current_params, **parsed.get("params", {})}
                return PolicyProposal(
                    params=merged,
                    rationale=str(parsed.get("rationale", f"LLM repair iter {iteration}")),
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    estimated_cost_usd=round(cost, 6),
                )
            except (requests.RequestException, TypeError, ValueError, json.JSONDecodeError) as exc:
                last_err = exc
                if attempt < self.max_retries and self.retry_backoff_sec > 0:
                    time.sleep(self.retry_backoff_sec * attempt)

        raise RuntimeError(
            f"OpenAICompatLLMPolicy failed after {self.max_retries} attempts: {last_err}"
        ) from last_err
