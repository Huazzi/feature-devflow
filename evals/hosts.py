"""Host CLI adapters and atomic LLM rubric judge for feature-devflow evals.

v1.1.1 ships the Claude Code adapter (`claude -p`). Codex (`codex exec`) and
Antigravity (`agy -p`) share the same HostAdapter contract for later expansion.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from cases import EvalCase, RubricItem


@dataclass
class CellRunResult:
    reply: str
    is_error: bool
    subtype: str
    exit_code: int
    duration_ms: int
    num_turns: int
    cost_usd: float
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    permission_denials: int
    timed_out: bool
    stderr: str
    raw: Dict[str, Any]


def _run_process_with_group_timeout(
    cmd: Sequence[str],
    cwd: Path,
    timeout_s: int,
    env: Optional[Dict[str, str]] = None,
) -> tuple[int, str, str, bool, int]:
    """Run a command in its own session and kill the entire process group on timeout."""
    t0 = time.monotonic()
    proc = subprocess.Popen(
        list(cmd),
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        env=env,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return proc.returncode, stdout, stderr, False, elapsed_ms
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = proc.communicate()
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return -9, stdout or "", (stderr or "") + f"\n[eval] timed out after {timeout_s}s", True, elapsed_ms


def _parse_json_payload(text: str) -> Dict[str, Any]:
    """Extract a JSON object from CLI stdout even if non-JSON lines precede it."""
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        obj = json.loads(stripped)
        return obj if isinstance(obj, dict) else {"value": obj}
    except json.JSONDecodeError:
        pass
    for line in reversed(stripped.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    return {}


class HostAdapter:
    name: str = "base"

    def run_cell(
        self,
        workspace: Path,
        prompt: str,
        plugin_dir: Optional[Path],
        model: str,
        timeout_s: int,
        online: bool,
        slice_only: bool = False,
        cell_budget_usd: Optional[float] = None,
    ) -> CellRunResult:
        raise NotImplementedError


class ClaudeAdapter(HostAdapter):
    name = "claude"

    def run_cell(
        self,
        workspace: Path,
        prompt: str,
        plugin_dir: Optional[Path],
        model: str,
        timeout_s: int,
        online: bool,
        slice_only: bool = False,
        cell_budget_usd: Optional[float] = None,
    ) -> CellRunResult:
        cmd: List[str] = [
            "claude",
            "-p",
            "--model",
            model,
            "--output-format",
            "json",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--settings",
            '{"enabledPlugins":{}}',
            "--dangerously-skip-permissions",
        ]
        if plugin_dir is not None:
            cmd.extend(["--plugin-dir", str(plugin_dir)])
        disallowed: List[str] = []
        if not online:
            disallowed.extend(["WebSearch", "WebFetch"])
        if slice_only:
            disallowed.append("Agent")
        if disallowed:
            cmd.append("--disallowedTools")
            cmd.extend(disallowed)
        if cell_budget_usd is not None and cell_budget_usd > 0:
            cmd.extend(["--max-budget-usd", f"{cell_budget_usd:.4f}"])
        cmd.extend(["--", prompt])

        exit_code, stdout, stderr, timed_out, elapsed_ms = _run_process_with_group_timeout(
            cmd, cwd=workspace, timeout_s=timeout_s
        )
        payload = _parse_json_payload(stdout)
        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        denials = payload.get("permission_denials")
        denial_count = len(denials) if isinstance(denials, list) else 0

        reply = str(payload.get("result") or "")
        is_error = bool(payload.get("is_error", False)) or timed_out or (exit_code != 0 and not reply)
        subtype = "timeout" if timed_out else str(payload.get("subtype") or ("error" if is_error else "success"))

        return CellRunResult(
            reply=reply,
            is_error=is_error,
            subtype=subtype,
            exit_code=exit_code,
            duration_ms=int(payload.get("duration_ms") or elapsed_ms),
            num_turns=int(payload.get("num_turns") or 0),
            cost_usd=float(payload.get("total_cost_usd") or 0.0),
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            cache_read_tokens=int(usage.get("cache_read_input_tokens") or 0),
            cache_creation_tokens=int(usage.get("cache_creation_input_tokens") or 0),
            permission_denials=denial_count,
            timed_out=timed_out,
            stderr=stderr.strip(),
            raw=payload,
        )


class CodexAdapter(HostAdapter):
    name = "codex"

    def run_cell(self, *args: Any, **kwargs: Any) -> CellRunResult:
        raise NotImplementedError(
            "Codex CLI adapter (`codex exec`) is reserved for a follow-up release; v1.1.1 ships `--host claude`."
        )


class AntigravityAdapter(HostAdapter):
    name = "agy"

    def run_cell(self, *args: Any, **kwargs: Any) -> CellRunResult:
        raise NotImplementedError(
            "Antigravity CLI adapter (`agy -p`) is reserved for a follow-up release; v1.1.1 ships `--host claude`."
        )


ADAPTERS: Dict[str, HostAdapter] = {
    "claude": ClaudeAdapter(),
    "codex": CodexAdapter(),
    "agy": AntigravityAdapter(),
}


def get_adapter(name: str) -> HostAdapter:
    if name not in ADAPTERS:
        raise ValueError(f"Unknown host '{name}'; available: {', '.join(sorted(ADAPTERS))}")
    return ADAPTERS[name]


# ---------------- Atomic LLM Rubric Judge ----------------


def _extract_json_array(text: str) -> List[Dict[str, Any]]:
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", stripped, flags=re.DOTALL)
    candidate = fence.group(1) if fence else stripped
    start = candidate.find("[")
    end = candidate.rfind("]")
    if start == -1 or end == -1 or end <= start:
        return []
    try:
        parsed = json.loads(candidate[start : end + 1])
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _collect_judge_bundle(workspace: Path, reply: str, max_chars: int = 24000) -> str:
    sections: List[str] = [f"=== AGENT FINAL REPLY ===\n{reply.strip()}"]
    planning_dir = workspace / ".planning"
    if planning_dir.is_dir():
        for p in sorted(planning_dir.rglob("*.md")):
            rel = p.relative_to(workspace)
            content = p.read_text(encoding="utf-8").strip()
            sections.append(f"=== FILE: {rel} ===\n{content}")
    bundle = "\n\n".join(sections)
    if len(bundle) > max_chars:
        bundle = bundle[:max_chars] + "\n\n[truncated for judge context]"
    return bundle


def judge_rubric_claude(
    case: EvalCase,
    workspace: Path,
    reply: str,
    judge_model: str = "haiku",
    timeout_s: int = 120,
) -> Dict[str, Any]:
    """Score atomic binary rubric items via a tool-less Claude judge call."""
    if not case.rubric:
        return {"skipped": True, "passed": True, "pass_rate": 1.0, "items": [], "cost_usd": 0.0}

    criteria_lines = "\n".join(
        f"- id: `{item.id}` — {item.criterion}" for item in case.rubric
    )
    bundle = _collect_judge_bundle(workspace, reply)
    judge_prompt = (
        "You are a strict, evidence-based grading judge for an AI coding workflow evaluation.\n"
        "Evaluate ONLY the candidate output below against each binary criterion.\n"
        "A criterion passes ONLY when concrete reasoning or explicit statements in the output support it.\n"
        "Do not give credit for vague boilerplate or unstated assumptions.\n\n"
        f"Case: {case.id} ({case.title})\n\n"
        f"Criteria:\n{criteria_lines}\n\n"
        "Output ONLY a valid JSON array with one object per criterion, preserving each `id`:\n"
        '[{"id": "<criterion id>", "passed": true, "evidence": "<short quote or concrete reason>"}]\n\n'
        f"{bundle}\n"
    )

    cmd = [
        "claude",
        "-p",
        "--model",
        judge_model,
        "--output-format",
        "json",
        "--no-session-persistence",
        "--strict-mcp-config",
        "--settings",
        '{"enabledPlugins":{}}',
        "--disallowedTools",
        "Bash",
        "Edit",
        "Write",
        "Read",
        "Glob",
        "Grep",
        "WebSearch",
        "WebFetch",
        "Agent",
        "Skill",
        "--",
        judge_prompt,
    ]
    exit_code, stdout, stderr, timed_out, elapsed_ms = _run_process_with_group_timeout(
        cmd, cwd=workspace, timeout_s=timeout_s
    )
    payload = _parse_json_payload(stdout)
    raw_text = str(payload.get("result") or "")
    parsed_items = _extract_json_array(raw_text)
    by_id = {str(x.get("id")): x for x in parsed_items if isinstance(x, dict) and "id" in x}

    items_out: List[Dict[str, Any]] = []
    for item in case.rubric:
        verdict = by_id.get(item.id)
        if verdict is None:
            items_out.append(
                {
                    "id": item.id,
                    "passed": False,
                    "evidence": f"judge missing verdict (exit={exit_code}, timed_out={timed_out})",
                }
            )
        else:
            items_out.append(
                {
                    "id": item.id,
                    "passed": bool(verdict.get("passed", False)),
                    "evidence": str(verdict.get("evidence") or "")[:300],
                }
            )

    pass_count = sum(1 for x in items_out if x["passed"])
    pass_rate = pass_count / len(items_out) if items_out else 1.0
    return {
        "skipped": False,
        "judge_model": judge_model,
        "passed": pass_count == len(items_out),
        "pass_rate": round(pass_rate, 4),
        "items": items_out,
        "cost_usd": float(payload.get("total_cost_usd") or 0.0),
        "duration_ms": int(payload.get("duration_ms") or elapsed_ms),
        "error": stderr.strip() if (exit_code != 0 or timed_out) else "",
    }
