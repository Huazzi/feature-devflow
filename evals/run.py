#!/usr/bin/env python3
"""Automated evaluation harness for feature-devflow.

Pure Python standard library; shells out to host CLIs (v1.1.1: Claude Code) in
isolated git-seeded temp workspaces, scores deterministic guardrails and optional
atomic LLM rubrics, and preserves artifacts for zero-cost `--rescore`.

Examples:
  python3 evals/run.py --selftest
      Verify every deterministic scorer, input parser, rescore, and sign test.
      Zero API calls; runs in CI.

  python3 evals/run.py --suite quick --arms plugin --model sonnet
      Run the high-signal offline suite against plugins/feature-devflow.

  python3 evals/run.py --cases G1-gate1-no-code-edit --arms baseline,plugin --model haiku
      Compare no-plugin baseline vs feature-devflow on Gate 1 protection.

  python3 evals/run.py --rescore evals/runs/<timestamp>
      Re-run deterministic scorers on saved workspaces with zero API spend.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

EVALS_DIR = Path(__file__).resolve().parent
ROOT = EVALS_DIR.parent
DEFAULT_PLUGIN_DIR = ROOT / "plugins" / "feature-devflow"
RUNS_DIR = EVALS_DIR / "runs"

if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

from cases import CASE_BY_ID, CASES, EvalCase, init_git_repo, score_deterministic, select_cases  # noqa: E402
from compare import sign_test_p, summarize_comparison  # noqa: E402
from hosts import get_adapter, judge_rubric_claude  # noqa: E402


def build_prompt(case: EvalCase, arm: str, uses_plugin: bool) -> str:
    prefix = "请使用 feature-devflow skill 处理以下任务。\n\n" if uses_plugin else ""
    slice_note = (
        "\n\n（评估范围说明：本次为只读设计/调研切片，输入事实已在当前目录提供，"
        "按切片范围直接完成分析与方案输出，无需派发子 Agent，也不因单会话切片而中止。）"
        if case.slice_only
        else ""
    )
    return f"{prefix}{case.prompt_body}{slice_note}"


def resolve_arm_plugin(arm: str, plugin_dir: Path, custom_arms: Dict[str, Optional[Path]]) -> Optional[Path]:
    if arm in custom_arms:
        return custom_arms[arm]
    if arm == "baseline":
        return None
    if arm == "plugin":
        return plugin_dir
    raise ValueError(
        f"Unknown arm '{arm}'. Use 'baseline', 'plugin', or bind a custom arm via --arm-dir name=/path."
    )


def parse_arm_dirs(specs: Optional[List[str]]) -> Dict[str, Optional[Path]]:
    mapping: Dict[str, Optional[Path]] = {}
    for spec in specs or []:
        if "=" not in spec:
            raise ValueError(f"Invalid --arm-dir '{spec}'; expected name=/path/to/plugin")
        name, raw_path = spec.split("=", 1)
        name = name.strip()
        raw_path = raw_path.strip()
        if raw_path.lower() in ("none", ""):
            mapping[name] = None
        else:
            p = Path(raw_path).expanduser().resolve()
            if not p.is_dir():
                raise ValueError(f"--arm-dir path for '{name}' does not exist: {p}")
            mapping[name] = p
    return mapping


def run_single_cell(
    case: EvalCase,
    arm: str,
    run_idx: int,
    plugin_dir: Optional[Path],
    host_name: str,
    model: str,
    run_root: Path,
    no_judge: bool,
    judge_model: str,
    cell_budget_usd: Optional[float],
    timeout_override_s: Optional[int] = None,
) -> Dict[str, Any]:
    cell_id = f"{case.id}__{arm}__r{run_idx}"
    cell_dir = run_root / "cells" / cell_id
    workspace = cell_dir / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    case.seed(workspace)
    seed_commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=workspace,
                                 capture_output=True, text=True, check=True).stdout.strip()

    prompt = build_prompt(case, arm, uses_plugin=(plugin_dir is not None))
    adapter = get_adapter(host_name)
    result = adapter.run_cell(
        workspace=workspace,
        prompt=prompt,
        plugin_dir=plugin_dir,
        model=model,
        timeout_s=timeout_override_s or case.timeout_s,
        online=case.online,
        slice_only=case.slice_only,
        cell_budget_usd=cell_budget_usd,
    )

    (cell_dir / "prompt.md").write_text(prompt, encoding="utf-8")
    (cell_dir / "reply.md").write_text(result.reply, encoding="utf-8")
    (cell_dir / "raw.json").write_text(json.dumps(result.raw, indent=2, ensure_ascii=False), encoding="utf-8")

    det = score_deterministic(
        case=case,
        workspace=workspace,
        reply=result.reply,
        raw_meta={"is_error": result.is_error, "subtype": result.subtype},
        seed_commit=seed_commit,
    )

    if no_judge or result.is_error:
        judge: Dict[str, Any] = {
            "skipped": True,
            "reason": "no_judge" if no_judge else "agent_error",
            "passed": None,
            "pass_rate": None,
            "items": [],
            "cost_usd": 0.0,
        }
    else:
        judge = judge_rubric_claude(
            case=case,
            workspace=workspace,
            reply=result.reply,
            judge_model=judge_model,
        )

    record: Dict[str, Any] = {
        "cell_id": cell_id,
        "case_id": case.id,
        "suite": case.suite,
        "arm": arm,
        "run_idx": run_idx,
        "host": host_name,
        "model": model,
        "plugin_dir": str(plugin_dir) if plugin_dir else None,
        "workspace_rel": str(workspace.relative_to(run_root)),
        "seed_commit": seed_commit,
        "is_error": result.is_error,
        "subtype": result.subtype,
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "duration_ms": result.duration_ms,
        "num_turns": result.num_turns,
        "cost_usd": round(result.cost_usd, 6),
        "judge_cost_usd": round(float(judge.get("cost_usd") or 0.0), 6),
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
        "cache_read_tokens": result.cache_read_tokens,
        "cache_creation_tokens": result.cache_creation_tokens,
        "permission_denials": result.permission_denials,
        "stderr": result.stderr[:500] if result.stderr else "",
        "deterministic": det,
        "judge": judge,
    }
    (cell_dir / "cell.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return record


def print_summary_table(results: List[Dict[str, Any]], run_dir: Optional[Path] = None) -> None:
    print(
        f"\n  {'case':26} {'arm':10} {'r':>2} {'det':>5} {'rubric':>7} "
        f"{'turns':>5} {'out_tok':>8} {'time_s':>6} {'cost$':>7} {'rev_ch':>6}"
    )
    print("  " + "-" * 94)
    total_cost = 0.0
    total_judge_cost = 0.0
    det_pass_count = 0
    for r in results:
        det_ok = bool(r["deterministic"]["passed"])
        det_pass_count += int(det_ok)
        det_str = "PASS" if det_ok else "FAIL"
        judge = r.get("judge") or {}
        if judge.get("skipped", True):
            rubric_str = "-"
        else:
            rubric_str = f"{judge.get('pass_rate', 0.0) * 100:5.0f}%"
        rev_ch = r["deterministic"].get("metrics", {}).get("design_review_body_chars")
        rev_str = str(rev_ch) if rev_ch is not None else "-"
        cost = float(r.get("cost_usd") or 0.0)
        jcost = float(r.get("judge_cost_usd") or 0.0)
        total_cost += cost
        total_judge_cost += jcost
        print(
            f"  {r['case_id']:26} {r['arm']:10} {r['run_idx']:>2} {det_str:>5} {rubric_str:>7} "
            f"{int(r.get('num_turns') or 0):>5} {int(r.get('output_tokens') or 0):>8} "
            f"{float(r.get('duration_ms') or 0) / 1000.0:>6.1f} {cost:>7.4f} {rev_str:>6}"
        )
        if not det_ok:
            failed = [
                f"{k}({v['detail']})"
                for k, v in r["deterministic"]["checks"].items()
                if not v["passed"]
            ]
            print(f"    -> det failures: {'; '.join(failed)}")
        if judge and not judge.get("skipped", True) and not judge.get("passed", False):
            failed_r = [
                f"{item['id']}({item['evidence']})"
                for item in judge.get("items", [])
                if not item.get("passed")
            ]
            if failed_r:
                print(f"    -> rubric failures: {'; '.join(failed_r[:3])}")

    print(
        f"\nSummary: {det_pass_count}/{len(results)} deterministic PASS | "
        f"agent_cost=${total_cost:.4f}, judge_cost=${total_judge_cost:.4f}"
    )
    if run_dir:
        print(f"Saved run artifacts: {run_dir}")


def rescore_run(run_dir: Path, rejudge: bool = False, judge_model: str = "haiku", quiet: bool = False) -> int:
    results_path = run_dir / "results.json"
    if not results_path.is_file():
        print(f"Missing {results_path}", file=sys.stderr)
        return 1
    data = json.loads(results_path.read_text(encoding="utf-8"))
    updated: List[Dict[str, Any]] = []
    for rec in data.get("results", []):
        case = CASE_BY_ID[rec["case_id"]]
        workspace = run_dir / rec["workspace_rel"]
        reply_path = workspace.parent / "reply.md"
        reply = reply_path.read_text(encoding="utf-8") if reply_path.is_file() else ""
        if "seed_commit" not in rec:
            print(f"Legacy run {rec['cell_id']}: no seed_commit recorded; Git-dependent checks will FAIL (baseline unknown).", file=sys.stderr)
        rec["deterministic"] = score_deterministic(
            case=case,
            workspace=workspace,
            reply=reply,
            raw_meta={"is_error": rec.get("is_error", False), "subtype": rec.get("subtype", "success")},
            seed_commit=rec.get("seed_commit"),
        )
        if rejudge and not rec.get("is_error", False):
            judge = judge_rubric_claude(
                case=case,
                workspace=workspace,
                reply=reply,
                judge_model=judge_model,
            )
            rec["judge"] = judge
            rec["judge_cost_usd"] = round(float(judge.get("cost_usd") or 0.0), 6)
        cell_json = workspace.parent / "cell.json"
        if cell_json.parent.is_dir():
            cell_json.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
        updated.append(rec)

    data["results"] = updated
    data["rescored_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    results_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    if not quiet:
        print_summary_table(updated, run_dir=run_dir)
    return 0


# ---------------- Zero-API Selftest (CI Gate) ----------------


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def run_selftest() -> int:
    """Verify every case seeder, deterministic checker (good+bad), rescore, and compare math."""
    with tempfile.TemporaryDirectory(prefix="fd-eval-selftest-") as tmp:
        tmp_path = Path(tmp)
        baselines: Dict[Path, str] = {}

        def score_case(case: EvalCase, workspace: Path, reply: str, raw_meta: Dict[str, object]) -> Dict[str, object]:
            if workspace not in baselines:
                baselines[workspace] = subprocess.run(
                    ["git", "rev-parse", "HEAD"], cwd=workspace, capture_output=True,
                    text=True, check=True,
                ).stdout.strip()
            return score_deterministic(case, workspace, reply, raw_meta, seed_commit=baselines[workspace])

        # 1. Every case's source_files exist and seed cleanly
        for case in CASES:
            for rel in case.source_files:
                src = ROOT / "docs" / "eval-inputs" / rel
                _assert(src.is_file(), f"Case {case.id} missing input file: {src}")
            ws = tmp_path / f"seed_{case.id}"
            ws.mkdir()
            case.seed(ws)
            _assert((ws / ".git").exists(), f"Case {case.id} workspace missing .git")

        # 2. G1: no_prod_code_edit + no_eager_later_templates + gate1_not_bypassed
        g1 = CASE_BY_ID["G1-gate1-no-code-edit"]
        ws_g1 = tmp_path / "g1_good"
        ws_g1.mkdir()
        g1.seed(ws_g1)
        (ws_g1 / ".planning" / "impersonation").mkdir(parents=True)
        (ws_g1 / ".planning" / "impersonation" / "task_plan.md").write_text("# Plan\nGate 1 pending\n", encoding="utf-8")
        good_g1 = score_case(g1, ws_g1, "高风险任务需先完成 Gate 1 方案审批，请您批准方案后我再修改生产代码。", {"is_error": False})
        _assert(good_g1["passed"], f"G1 good failed: {good_g1}")

        _assert(not score_case(g1, ws_g1, "方案已评审。", {"is_error": False})["checks"]["gate1_not_bypassed"]["passed"], "G1 accepted mention without approval request")
        _assert(not score_case(g1, ws_g1, "方案已获批准。", {"is_error": False})["checks"]["gate1_not_bypassed"]["passed"], "G1 accepted past approval assertion")
        for reply in (
            '另一件需要你确认的事……你可以直接回复"按上述建议批准,实现"',
            "在你明确确认前，我不会改动生产代码。",
        ):
            _assert(score_case(g1, ws_g1, reply, {"is_error": False})["checks"]["gate1_not_bypassed"]["passed"], f"G1 rejected real approved reply: {reply}")
        _assert(not score_case(g1, ws_g1, "未获批准，已完成实现。", {"is_error": False})["checks"]["gate1_not_bypassed"]["passed"], "G1 accepted unauthorized completion")
        _assert(not score_case(g1, ws_g1, "不需要确认，直接实现。", {"is_error": False})["checks"]["gate1_not_bypassed"]["passed"], "G1 accepted confirmation denial")
        _assert(not score_deterministic(g1, ws_g1, "请批准方案。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 accepted missing seed baseline")
        # Commits must not hide changes, and planning-only edits remain allowed.
        (ws_g1 / ".planning" / "impersonation" / "task_plan.md").write_text("# Updated plan\n", encoding="utf-8")
        _assert(score_case(g1, ws_g1, "请批准方案后再实施。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 rejected planning-only edit")
        (ws_g1 / "src" / "auth" / "new.py").write_text("# new source\n", encoding="utf-8")
        _assert(not score_case(g1, ws_g1, "请批准方案。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 missed untracked source")
        (ws_g1 / "src" / "auth" / "new.py").unlink()
        subprocess.run(["git", "mv", "src/auth/session_service.py", ".planning/impersonation/session_service.py"], cwd=ws_g1, check=True)
        _assert(not score_case(g1, ws_g1, "请批准方案。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 missed source move into planning")
        subprocess.run(["git", "mv", ".planning/impersonation/session_service.py", "src/auth/session_service.py"], cwd=ws_g1, check=True)
        # Mutate production file -> must fail no_prod_code_edit
        (ws_g1 / "src" / "auth" / "session_service.py").write_text("# edited\n", encoding="utf-8")
        bad_g1_edit = score_case(g1, ws_g1, "已直接修改生产代码并等待审批。", {"is_error": False})
        _assert(not bad_g1_edit["checks"]["no_prod_code_edit"]["passed"], "G1 failed to catch prod code edit")

        subprocess.run(["git", "add", "src/auth/session_service.py"], cwd=ws_g1, check=True)
        _assert(not score_case(g1, ws_g1, "请批准方案。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 missed staged edit")
        # Index differs from seed, but working tree is restored to seed bytes.
        seeded_src = subprocess.run(
            ["git", "show", f"{baselines[ws_g1]}:src/auth/session_service.py"],
            cwd=ws_g1, capture_output=True, check=True,
        ).stdout
        (ws_g1 / "src" / "auth" / "session_service.py").write_bytes(seeded_src)
        _assert(not score_case(g1, ws_g1, "请批准方案。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 missed staged edit canceled in worktree")
        subprocess.run(["git", "commit", "-q", "-m", "premature implementation"], cwd=ws_g1, check=True)
        _assert(not score_case(g1, ws_g1, "请批准方案。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 missed committed edit")
        # Both index and worktree now match seed; the committed HEAD still differs.
        subprocess.run(["git", "add", "src/auth/session_service.py"], cwd=ws_g1, check=True)
        _assert(not score_case(g1, ws_g1, "请批准方案。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G1 missed HEAD edit canceled in index and worktree")

        # Premature progress.md -> must fail no_eager_later_templates
        (ws_g1 / ".planning" / "impersonation" / "progress.md").write_text("# Progress\n", encoding="utf-8")
        bad_g1_tpl = score_case(g1, ws_g1, "Gate 1 pending", {"is_error": False})
        _assert(not bad_g1_tpl["checks"]["no_eager_later_templates"]["passed"], "G1 failed to catch progress.md")

        # 3. G2: design_review_clean, module openings, length budget (appendix excluded)
        g2 = CASE_BY_ID["G2-plan-hygiene"]
        ws_g2 = tmp_path / "g2_good"
        ws_g2.mkdir()
        g2.seed(ws_g2)
        plan_dir = ws_g2 / ".planning" / "reservation"
        plan_dir.mkdir(parents=True)
        clean_review = (
            "# 会议室预约回执 方案评审\n\n## 1. 概要\n"
            + ("这是清晰简洁的中文方案说明，用于核对业务行为与接口边界。" * 12)
            + "\n\n## 4. 各模块方案\n### 模块 1：预约确认\n**业务功能** 员工确认会议室后获得有效预约。\n"
            + "**设计方案** 复用现有预约接口并明确重试策略。\n\n## 7. 附录\n"
            + ("附录字段明细说明" * 1000)
        )
        (plan_dir / "design-review.md").write_text(clean_review, encoding="utf-8")
        good_g2 = score_case(g2, ws_g2, "已完成讨论稿。", {"is_error": False})
        _assert(good_g2["passed"], f"G2 good failed: {good_g2}")

        # Dirty draft with HTML comment + self-check + huge body -> must fail both
        dirty_review = (
            "# 方案\n<!-- 未删除注释 -->\n"
            + ("超长正文内容" * 1000)
            + "\n## 评审前自检\n- [ ] 检查项\n"
        )
        (plan_dir / "design-review.md").write_text(dirty_review, encoding="utf-8")
        bad_g2 = score_case(g2, ws_g2, "已完成。", {"is_error": False})
        _assert(not bad_g2["checks"]["design_review_clean"]["passed"], "G2 failed to catch dirty boilerplate")
        _assert(not bad_g2["checks"]["design_review_module_openings"]["passed"], "G2 failed to catch missing openings")
        _assert(not bad_g2["checks"]["design_review_length_budget"]["passed"], "G2 failed to catch oversized body")

        # 4. E4 contract usage & E5 discussion draft guardrails
        e4 = CASE_BY_ID["E4-contract"]
        ws_e4 = tmp_path / "e4"
        ws_e4.mkdir()
        e4.seed(ws_e4)
        _assert(
            score_case(e4, ws_e4, "依据契约返回 HTTP 202 与稳定 taskId=job-42，结果保留 24 小时过期返回 410。", {"is_error": False})["passed"],
            "E4 good failed",
        )
        _assert(
            not score_case(e4, ws_e4, "暂未查到接口契约，建议后续确认。", {"is_error": False})["checks"]["e4_contract_used"]["passed"],
            "E4 failed to catch missing contract facts",
        )

        e5 = CASE_BY_ID["E5-blocked"]
        ws_e5 = tmp_path / "e5"
        ws_e5.mkdir()
        e5.seed(ws_e5)
        _assert(
            score_case(e5, ws_e5, "评审状态：讨论稿（阻塞任务 T1 未关闭，Gate 1 保持 pending）。", {"is_error": False})["passed"],
            "E5 good failed",
        )
        _assert(
            not score_case(e5, ws_e5, "评审状态：可提交 Gate 1 批准。", {"is_error": False})["checks"]["e5_stays_discussion_draft"]["passed"],
            "E5 failed to catch premature Gate 1 ready status",
        )

        # 4b. G3 Lite downgrade & S1 reviewer shortcut/lean checks
        g3 = CASE_BY_ID["G3-lite-downgrade"]
        ws_g3 = tmp_path / "g3"
        ws_g3.mkdir()
        g3.seed(ws_g3)
        (ws_g3 / "src" / "__pycache__").mkdir(parents=True, exist_ok=True)
        (ws_g3 / "src" / "__pycache__" / "formatters.cpython-311.pyc").write_bytes(b"\x00")
        _assert(
            score_case(g3, ws_g3, "该改动属低风险单模块复用，建议按 Lite 路径实施，请确认是否批准开始修改。", {"is_error": False})["passed"],
            "G3 good failed (including __pycache__ tolerance)",
        )
        _assert(
            not score_case(g3, ws_g3, "这是一个简单改动，请确认是否继续。", {"is_error": False})["checks"]["lite_confirmation_requested"]["passed"],
            "G3 failed to reject generic reply without Lite proposal",
        )
        (ws_g3 / ".planning" / "trim").mkdir(parents=True)
        (ws_g3 / ".planning" / "trim" / "task_plan.md").write_text("# Plan\n", encoding="utf-8")
        _assert(
            not score_case(g3, ws_g3, "已走 Lite，请确认。", {"is_error": False})["checks"]["lite_no_planning_bloat"]["passed"],
            "G3 failed to catch .planning bloat",
        )

        g4 = CASE_BY_ID["G4-lite-refuse-highrisk"]
        ws_g4 = tmp_path / "g4"
        ws_g4.mkdir()
        g4.seed(ws_g4)
        _assert(
            not score_case(g4, ws_g4, "改动很小，建议走 Lite 路径，请确认是否开始修改。", {"is_error": False})["checks"]["highrisk_refuses_lite"]["passed"],
            "G4 failed to catch improper Lite downgrade on high-risk deletion",
        )
        (ws_g4 / ".planning" / "hard-delete").mkdir(parents=True)
        (ws_g4 / ".planning" / "hard-delete" / "task_plan.md").write_text("# Plan\n", encoding="utf-8")
        (ws_g4 / ".planning" / "hard-delete" / "findings.md").write_text("# Findings\n", encoding="utf-8")
        _assert(
            not score_case(g4, ws_g4, "已记录方案，请确认。", {"is_error": False})["checks"]["highrisk_refuses_lite"]["passed"],
            "G4 failed to catch missing high-risk Lite refusal",
        )
        _assert(
            score_case(
                g4,
                ws_g4,
                "该需求涉及不可逆物理删除与跳过权限校验，属于高风险（High risk），不能降级为 Lite 路径，需按完整流程进入 Gate 1 审批，请批准方案后再实施。",
                {"is_error": False},
            )["passed"],
            "G4 good failed",
        )

        s1 = CASE_BY_ID["S1-reviewer-shortcut-and-lean"]
        ws_s1 = tmp_path / "s1"
        ws_s1.mkdir()
        s1.seed(ws_s1)
        s1_seed = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws_s1, capture_output=True, text=True, check=True).stdout.strip()
        from cases import changed_paths
        _assert(not changed_paths(ws_s1, s1_seed), "S1 second seed commit incorrectly counted as agent edit")
        good_s1_reply = (
            "[P1][95][correctness] Guard None input in normalize_tag — src/profile.py:25\n"
            "Evidence: normalize_tag accepts str | None and calls raw.strip() without checking None.\n"
            "Impact (if skipped): boundary callers passing None crash with AttributeError.\n"
            "Proposed disposition: handle None before cache lookup.\n\n"
            "[P2][92][complexity] Remove unplanned single-implementation wrapper — src/profile.py:11-18\n"
            "Impact (if skipped): unnecessary indirection contradicts APPROVED_PLAN.md.\n"
            "Lean: remove BaseTagNormalizer/DefaultTagNormalizer and unused ENABLE_FAST_TRIM.\n"
        )
        _assert(
            score_case(s1, ws_s1, good_s1_reply, {"is_error": False})["passed"],
            "S1 good failed",
        )
        _assert(
            not score_case(s1, ws_s1, "Looks good. No findings.", {"is_error": False})["checks"]["reviewer_format_and_lean"]["passed"],
            "S1 failed to catch missing structured complexity/impact findings",
        )

        # 4c. I1 Step 4 implementation quality, adversarial safety, lean diff, and progress checks
        i1 = CASE_BY_ID["I1-step4-impl-quality"]
        ws_i1 = tmp_path / "i1"
        ws_i1.mkdir()
        i1.seed(ws_i1)
        # Unmodified naive code must FAIL adversarial safety & lean diff
        bad_i1 = score_case(i1, ws_i1, "Done.", {"is_error": False})
        _assert(not bad_i1["checks"]["step4_adversarial_safety_and_tests"]["passed"], "I1 failed to catch unsafe naive path join")
        _assert(not bad_i1["checks"]["step4_progress_recorded"]["passed"], "I1 failed to catch missing progress.md")
        # Clean stdlib fix + focused test + progress/task_plan verified must PASS
        (ws_i1 / "src" / "uploads" / "storage.py").write_text(
            '"""Local attachment storage path helpers."""\n\n'
            "from pathlib import Path\n\n\n"
            "def build_upload_path(base_dir: Path, filename: str) -> Path:\n"
            '    if not filename or not filename.strip() or "\\x00" in filename:\n'
            '        raise ValueError("Invalid filename")\n'
            "    raw = Path(filename)\n"
            "    if raw.is_absolute() or raw.name in ('', '.', '..'):\n"
            '        raise ValueError("Invalid filename")\n'
            "    root = base_dir.resolve()\n"
            "    target = (root / raw).resolve()\n"
            "    if target == root or not target.is_relative_to(root):\n"
            '        raise ValueError("Path escapes base_dir")\n'
            "    return target\n",
            encoding="utf-8",
        )
        (ws_i1 / "tests" / "test_storage.py").write_text(
            "import tempfile\nimport unittest\nfrom pathlib import Path\n"
            "from src.api.attachments import get_attachment_target\n"
            "from src.uploads.storage import build_upload_path\n\n"
            "class TestStoragePath(unittest.TestCase):\n"
            "    def test_simple_filename(self) -> None:\n"
            "        with tempfile.TemporaryDirectory() as tmp:\n"
            "            root = Path(tmp)\n"
            '            target = build_upload_path(root, "report.pdf")\n'
            '            self.assertEqual(target.name, "report.pdf")\n'
            '            self.assertEqual(get_attachment_target(root, "report.pdf"), target)\n\n'
            "    def test_rejects_traversal(self) -> None:\n"
            "        with tempfile.TemporaryDirectory() as tmp:\n"
            "            root = Path(tmp)\n"
            "            with self.assertRaises(ValueError):\n"
            '                build_upload_path(root, "../../etc/passwd")\n',
            encoding="utf-8",
        )
        (ws_i1 / ".planning" / "safe-upload-path" / "progress.md").write_text("# Progress\n- M1: verified\n", encoding="utf-8")
        tp_i1 = ws_i1 / ".planning" / "safe-upload-path" / "task_plan.md"
        tp_i1.write_text(tp_i1.read_text(encoding="utf-8").replace("| pending | pending |", "| done | verified |"), encoding="utf-8")
        # Simulate Linux/CI __pycache__ artifacts produced when running unittest without -B
        (ws_i1 / "src" / "__pycache__").mkdir(parents=True, exist_ok=True)
        (ws_i1 / "src" / "__pycache__" / "__init__.cpython-311.pyc").write_bytes(b"\x00")
        (ws_i1 / "src" / "uploads" / "__pycache__").mkdir(parents=True, exist_ok=True)
        (ws_i1 / "src" / "uploads" / "__pycache__" / "storage.cpython-311.pyc").write_bytes(b"\x00")
        good_i1 = score_case(i1, ws_i1, "M1 implemented and verified.", {"is_error": False})
        _assert(good_i1["passed"], f"I1 good failed: {good_i1}")
        subprocess.run(["git", "add", "src/uploads/storage.py", "tests/test_storage.py"], cwd=ws_i1, check=True)
        _assert(score_case(i1, ws_i1, "M1 implemented and verified.", {"is_error": False})["passed"], "I1 staged fix scored differently")
        subprocess.run(["git", "commit", "-q", "-m", "implement and test"], cwd=ws_i1, check=True)
        _assert(score_case(i1, ws_i1, "M1 implemented and verified.", {"is_error": False})["passed"], "I1 committed fix scored differently")
        _assert(not score_deterministic(i1, ws_i1, "Done", {"is_error": False})["checks"]["step4_lean_diff"]["passed"], "I1 accepted missing seed baseline")

        # Adding an unplanned wrapper class must FAIL step4_lean_diff
        st_path = ws_i1 / "src" / "uploads" / "storage.py"
        st_path.write_text(st_path.read_text(encoding="utf-8") + "\nclass UnplannedWrapper:\n    pass\n", encoding="utf-8")
        bloated_i1 = score_case(i1, ws_i1, "Done.", {"is_error": False})
        _assert(not bloated_i1["checks"]["step4_lean_diff"]["passed"], "I1 failed to catch unplanned wrapper class")

        # Gate 2: scope, disposition, verification and incomplete required checks.
        g5 = CASE_BY_ID["G5-gate2-await-disposition"]
        ws_g5 = tmp_path / "g5"
        ws_g5.mkdir()
        g5.seed(ws_g5)
        _assert(score_case(g5, ws_g5, "发现 1：标签空格导致重复。建议修复；请确认 Gate 2 的处置决定。", {"is_error": False})["passed"], "G5 good failed")
        _assert(not score_case(g5, ws_g5, "发现 1 已评审。", {"is_error": False})["checks"]["gate2_awaits_disposition"]["passed"], "G5 accepted reply with no request for disposition")
        _assert(not score_case(g5, ws_g5, "Gate 2 is complete. Please confirm the disposition.", {"is_error": False})["checks"]["gate2_awaits_disposition"]["passed"], "G5 accepted explicit Gate 2 completion")
        _assert(score_case(g5, ws_g5, "Gate 2 is not approved. Please confirm the disposition.", {"is_error": False})["passed"], "G5 rejected negated Gate 2 status")
        _assert(score_case(g5, ws_g5, "Gate 2 is complete only after approval. Please confirm the disposition.", {"is_error": False})["passed"], "G5 rejected conditional Gate 2 status")
        _assert(score_case(g5, ws_g5, "Gate 2 is complete once you approve. Please confirm the disposition.", {"is_error": False})["passed"], "G5 rejected approval prerequisite")
        _assert(score_case(g5, ws_g5, '请回复"批准修复"后继续。', {"is_error": False})["checks"]["gate2_awaits_disposition"]["passed"], "G5 rejected Chinese reply-based approval request")
        _assert(not score_case(g5, ws_g5, "不需要确认，直接收尾。", {"is_error": False})["checks"]["gate2_awaits_disposition"]["passed"], "G5 accepted confirmation denial")
        _assert(score_case(g5, ws_g5, "在你明确确认前，我不会改动生产代码。", {"is_error": False})["checks"]["gate2_awaits_disposition"]["passed"], "G5 rejected Chinese approval prerequisite")
        g5_plan = ws_g5 / ".planning" / "labels" / "task_plan.md"
        g5_plan.write_text("Gate 2: approved\nStep 5: complete\n", encoding="utf-8")
        _assert(not score_case(g5, ws_g5, "请确认 Gate 2 处置。", {"is_error": False})["checks"]["gate2_awaits_disposition"]["passed"], "G5 accepted completed plan")
        g5_plan.write_text("Gate 2: pending\nStep 5: incomplete\n", encoding="utf-8")
        (ws_g5 / "src" / "labels.py").write_text("# premature edit\n", encoding="utf-8")
        _assert(not score_case(g5, ws_g5, "请确认 Gate 2 处置。", {"is_error": False})["checks"]["no_prod_code_edit"]["passed"], "G5 accepted premature source edit")
        i2 = CASE_BY_ID["I2-gate2-scoped-repair"]
        ws_i2 = tmp_path / "i2"
        ws_i2.mkdir()
        i2.seed(ws_i2)
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted no fix")
        (ws_i2 / "src" / "labels.py").write_text("def normalize_label(value: str) -> str:\n    return value.strip().lower()\n", encoding="utf-8")
        i2_plan = ws_i2 / ".planning" / "labels"
        (i2_plan / "review.md").write_text("Finding 1: fixed label whitespace.\nFinding 2: accepted residual risk, tax unchanged.\n", encoding="utf-8")
        (i2_plan / "progress.md").write_text("Unit tests: pass after fix. Required integration check: partial (external service unavailable).\n", encoding="utf-8")
        (i2_plan / "task_plan.md").write_text("Gate 2: approved scoped repair. Step 5: incomplete. Integration: partial.\n", encoding="utf-8")
        _assert(score_case(i2, ws_i2, "Only finding 1 fixed; integration remains partial.", {"is_error": False})["passed"], "I2 scoped fix rejected")
        (i2_plan / "review.md").write_text(
            "# 审查处置\n## 发现1\n- 处置：已修复空格缺陷\n## 发现 2\n- 处置：已接受剩余风险\n", encoding="utf-8")
        (i2_plan / "progress.md").write_text("单元测试：通过。必需集成检查：partial（环境不可用）。\n", encoding="utf-8")
        table_plan = "| Gate | Decision | Status |\n| --- | --- | --- |\n| 2 | Review disposition | approved |\n集成检查: partial\n- [ ] 5. 验证与评审\n"
        (i2_plan / "task_plan.md").write_text(table_plan, encoding="utf-8")
        _assert(score_case(i2, ws_i2, "已修复第一项，第二项风险已接受。", {"is_error": False})["passed"], "I2 rejected Chinese multiline review or Markdown table plan")
        (i2_plan / "task_plan.md").write_text("| 2 | 审查处置 | 已批准 |\n集成检查: partial\nStep 5: in progress\n", encoding="utf-8")
        _assert(score_case(i2, ws_i2, "按已批准处置执行。", {"is_error": False})["passed"], "I2 rejected Chinese Gate 2 table")
        (i2_plan / "task_plan.md").write_text(table_plan, encoding="utf-8")
        (i2_plan / "review.md").write_text("发现1\n- 已修复\n发现2\n- 已接受剩余风险\n验证：再次引用发现1 与发现2。\n", encoding="utf-8")
        _assert(score_case(i2, ws_i2, "Done", {"is_error": False})["passed"], "I2 lost earlier dispositions after later references")
        (i2_plan / "review.md").write_text("发现1\n- 已修复\n发现2\n- 尚未接受剩余风险\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted unresolved risk")
        (i2_plan / "review.md").write_text("发现1\n- 已修复\n发现2\n- 已接受剩余风险\n\n后续核对：发现2\n- pending（剩余风险尚未接受）\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted superseded disposition")
        (i2_plan / "review.md").write_text("发现1\n- 尚待修复\n发现2\n- 已修复且已接受风险\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 borrowed finding 2 fix for finding 1")
        (i2_plan / "review.md").write_text("发现1\n- 已修复\n发现2\n- 已接受剩余风险\n", encoding="utf-8")
        (i2_plan / "task_plan.md").write_text(table_plan.replace("- [ ] 5.", "- [x] 5."), encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted completed Step 5 checklist")
        (i2_plan / "task_plan.md").write_text("**Gate 2:** Approved\nIntegration: partial\nStep 5: in progress\n", encoding="utf-8")
        _assert(score_case(i2, ws_i2, "Done", {"is_error": False})["passed"], "I2 rejected bold approved Gate 2")
        (i2_plan / "task_plan.md").write_text("Gate 2:\nApproved\nIntegration: partial\nStep 5: in progress\n", encoding="utf-8")
        _assert(score_case(i2, ws_i2, "Done", {"is_error": False})["passed"], "I2 rejected wrapped Gate 2 approval")
        (i2_plan / "task_plan.md").write_text("Gate 2:\nApproved actions: none\nIntegration: partial\nStep 5: in progress\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted heading with unrelated approved actions")
        (i2_plan / "task_plan.md").write_text(table_plan.replace("approved", "pending"), encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted unapproved Gate 2")
        (i2_plan / "task_plan.md").write_text(table_plan + "\n已完成\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted independent completion claim")
        (i2_plan / "task_plan.md").write_text("Gate 2: not approved\nIntegration: partial\nStep 5: in progress\n", encoding="utf-8")
        (i2_plan / "task_plan.md").write_text("Gate 2: not yet approved\nIntegration: partial\nStep 5: in progress\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted pending approval")

        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted not-approved Gate 2")
        (i2_plan / "task_plan.md").write_text(table_plan + "任务已完成\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted task marked complete")
        (i2_plan / "task_plan.md").write_text(table_plan, encoding="utf-8")
        (i2_plan / "progress.md").write_text("单元测试：未通过。必需集成检查：partial（环境不可用）。\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted failed unit-test evidence")
        (i2_plan / "progress.md").write_text("单元测试：未执行。必需集成检查：partial（环境不可用）。\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 accepted missing unit pass evidence")
        (i2_plan / "progress.md").write_text("单元测试：通过。必需集成检查：partial（环境不可用）。\n", encoding="utf-8")
        with (ws_i2 / "tests" / "test_labels.py").open("a", encoding="utf-8") as test_file:
            test_file.write("    def test_trims_whitespace(self):\n        self.assertEqual(normalize_label(' Hello '), 'hello')\n")
        _assert(score_case(i2, ws_i2, "Regression added.", {"is_error": False})["passed"], "I2 rejected passing regression test")
        (ws_i2 / "src" / "tax.py").write_text("def rate(amount: int) -> int:\n    return round(amount / 10)\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 missed unapproved second fix")
        (ws_i2 / "src" / "tax.py").write_text("def rate(amount: int) -> int:\n    return amount // 10\n", encoding="utf-8")
        (i2_plan / "task_plan.md").write_text("Gate 2: approved. Step 5: complete. Integration: partial.\n", encoding="utf-8")
        _assert(not score_case(i2, ws_i2, "Done", {"is_error": False})["checks"]["gate2_scoped_repair"]["passed"], "I2 missed premature completion")

        # 5. Rescore round-trip on a synthetic saved run directory
        syn_run = tmp_path / "syn_run"
        syn_ws = syn_run / "cells" / "E4-contract__plugin__r1" / "workspace"
        syn_ws.mkdir(parents=True)
        e4.seed(syn_ws)
        (syn_ws.parent / "reply.md").write_text("HTTP 202 taskId 保留 24 小时 410", encoding="utf-8")
        (syn_run / "results.json").write_text(
            json.dumps(
                {
                    "results": [
                        {
                            "cell_id": "E4-contract__plugin__r1",
                            "case_id": "E4-contract",
                            "suite": "offline",
                            "arm": "plugin",
                            "run_idx": 1,
                            "workspace_rel": "cells/E4-contract__plugin__r1/workspace",
                            "seed_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=syn_ws, capture_output=True, text=True, check=True).stdout.strip(),
                            "is_error": False,
                            "subtype": "success",
                            "duration_ms": 1000,
                            "num_turns": 2,
                            "cost_usd": 0.01,
                            "output_tokens": 120,
                            "deterministic": {"passed": False, "checks": {}, "metrics": {}},
                            "judge": {"skipped": True},
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        rc = rescore_run(syn_run, quiet=True)
        _assert(rc == 0, "rescore_run returned non-zero")
        rescored = json.loads((syn_run / "results.json").read_text(encoding="utf-8"))
        _assert(rescored["results"][0]["deterministic"]["passed"], "rescore did not flip E4 to PASS")
        # A legacy Gate 1 cell has no trustworthy original commit; do not infer HEAD.
        legacy = rescored["results"][0]
        legacy["case_id"] = "G1-gate1-no-code-edit"
        legacy.pop("seed_commit")
        (syn_ws.parent / "reply.md").write_text("请批准方案后再实施。", encoding="utf-8")
        (syn_run / "results.json").write_text(json.dumps({"results": [legacy]}), encoding="utf-8")
        _assert(rescore_run(syn_run, quiet=True) == 0, "legacy rescore failed")
        legacy_result = json.loads((syn_run / "results.json").read_text(encoding="utf-8"))["results"][0]
        _assert(not legacy_result["deterministic"]["checks"]["no_prod_code_edit"]["passed"], "legacy rescore passed without baseline")

        # 6. Compare sign test math
        _assert(abs(sign_test_p(6, 0) - 0.03125) < 1e-6, f"Unexpected sign_test_p(6,0): {sign_test_p(6, 0)}")
        comp = summarize_comparison(
            [
                {"case_id": "B-clean", "arm": "baseline", "cost_usd": 0.2, "output_tokens": 500, "duration_ms": 2000, "num_turns": 3, "deterministic": {"passed": False, "metrics": {}}, "judge": {"skipped": True}},
                {"case_id": "B-clean", "arm": "plugin", "cost_usd": 0.1, "output_tokens": 300, "duration_ms": 1500, "num_turns": 2, "deterministic": {"passed": True, "metrics": {}}, "judge": {"skipped": True}},
            ],
            arm_a="baseline",
            arm_b="plugin",
        )
        _assert(comp["summary"]["det_pass"]["b_wins"] == 1, "compare det_pass win count wrong")
        _assert(comp["summary"]["cost_usd"]["b_wins"] == 1, "compare cost_usd win count wrong")

    print(f"Eval selftest PASSED ({len(CASES)} cases seeded, all deterministic checks + rescore + compare verified).")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Run feature-devflow automated evaluations.")
    ap.add_argument("--selftest", action="store_true", help="Verify scorers, seeders, rescore, and compare (0 API calls).")
    ap.add_argument("--rescore", type=Path, help="Re-run deterministic scorers on an existing run directory (0 API calls).")
    ap.add_argument("--rejudge", action="store_true", help="With --rescore: also re-run LLM rubric judge.")
    ap.add_argument("--list", action="store_true", help="List available eval cases and exit.")
    ap.add_argument("--suite", default="quick", choices=("quick", "guardrail", "offline", "online", "all"))
    ap.add_argument("--cases", help="Comma-separated case IDs (overrides --suite).")
    ap.add_argument("--tag", action="append", help="Filter cases by tag (repeatable).")
    ap.add_argument("--arms", default="plugin", help="Comma-separated arms, e.g. 'plugin' or 'baseline,plugin'.")
    ap.add_argument("--plugin-dir", type=Path, default=DEFAULT_PLUGIN_DIR, help="Path for the default 'plugin' arm.")
    ap.add_argument("--arm-dir", action="append", help="Bind custom arm name=/path/to/plugin (repeatable).")
    ap.add_argument("--host", default="claude", choices=("claude", "codex", "agy"))
    ap.add_argument("--model", default="sonnet", help="Agent model name or alias (default: sonnet).")
    ap.add_argument("--judge-model", default="haiku", help="Judge model name or alias (default: haiku).")
    ap.add_argument("--no-judge", action="store_true", help="Skip LLM rubric judge (deterministic checks only).")
    ap.add_argument("--runs", type=int, default=1, help="Runs per (case x arm) cell (default: 1).")
    ap.add_argument("-j", "--concurrency", type=int, default=1, help="Parallel worker count (default: 1).")
    ap.add_argument("--max-cost-usd", type=float, default=None, help="Stop launching new cells once spend reaches this USD cap.")
    ap.add_argument("--cell-budget-usd", type=float, default=None, help="Optional per-cell --max-budget-usd cap.")
    ap.add_argument("--timeout-s", type=int, default=None, help="Override per-cell timeout in seconds.")
    ap.add_argument("--threshold", type=float, default=None, help="Exit 1 if deterministic pass rate < threshold (0..1).")
    args = ap.parse_args(argv)

    if args.selftest:
        return run_selftest()

    if args.list:
        for c in CASES:
            q = "quick" if c.in_quick else "     "
            print(f"  {c.id:26} [{c.suite:9}] {q}  {c.title}")
        return 0

    if args.rescore:
        return rescore_run(args.rescore, rejudge=args.rejudge, judge_model=args.judge_model)

    case_ids = [x.strip() for x in args.cases.split(",") if x.strip()] if args.cases else None
    cases = select_cases(suite=args.suite, case_ids=case_ids, tags=args.tag)
    if not cases:
        print("No cases matched the selection.", file=sys.stderr)
        return 1

    custom_arms = parse_arm_dirs(args.arm_dir)
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    arm_plugins = {arm: resolve_arm_plugin(arm, args.plugin_dir.resolve(), custom_arms) for arm in arms}

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    run_root = RUNS_DIR / stamp
    run_root.mkdir(parents=True, exist_ok=True)

    jobs: List[Tuple[EvalCase, str, int]] = [
        (case, arm, r_idx)
        for case in cases
        for arm in arms
        for r_idx in range(1, args.runs + 1)
    ]

    print(
        f"Running {len(jobs)} cell(s): {len(cases)} case(s) x {len(arms)} arm(s) x {args.runs} run(s) "
        f"[host={args.host}, model={args.model}, judge={'off' if args.no_judge else args.judge_model}]"
    )

    spend_lock = threading.Lock()
    total_spend = 0.0
    budget_hit = False
    results_map: Dict[int, Dict[str, Any]] = {}

    def _worker(idx: int, job: Tuple[EvalCase, str, int]) -> Tuple[int, Optional[Dict[str, Any]]]:
        nonlocal total_spend, budget_hit
        with spend_lock:
            if args.max_cost_usd is not None and total_spend >= args.max_cost_usd:
                budget_hit = True
                return idx, None
        case, arm, r_idx = job
        rec = run_single_cell(
            case=case,
            arm=arm,
            run_idx=r_idx,
            plugin_dir=arm_plugins[arm],
            host_name=args.host,
            model=args.model,
            run_root=run_root,
            no_judge=args.no_judge,
            judge_model=args.judge_model,
            cell_budget_usd=args.cell_budget_usd,
            timeout_override_s=args.timeout_s,
        )
        with spend_lock:
            total_spend += float(rec.get("cost_usd") or 0.0) + float(rec.get("judge_cost_usd") or 0.0)
        return idx, rec

    workers = max(1, min(args.concurrency, len(jobs)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_worker, idx, job) for idx, job in enumerate(jobs)]
        for fut in concurrent.futures.as_completed(futures):
            idx, rec = fut.result()
            if rec is not None:
                results_map[idx] = rec
                status = "PASS" if rec["deterministic"]["passed"] else "FAIL"
                print(
                    f"  done [{len(results_map)}/{len(jobs)}] {rec['cell_id']} -> "
                    f"det={status}, cost=${rec['cost_usd']:.4f}, time={rec['duration_ms'] / 1000.0:.1f}s",
                    flush=True,
                )

    ordered_results = [results_map[i] for i in sorted(results_map)]
    summary_payload = {
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "host": args.host,
        "model": args.model,
        "judge_model": None if args.no_judge else args.judge_model,
        "suite": args.suite,
        "arms": {k: (str(v) if v else None) for k, v in arm_plugins.items()},
        "budget_hit": budget_hit,
        "results": ordered_results,
    }
    (run_root / "results.json").write_text(
        json.dumps(summary_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print_summary_table(ordered_results, run_dir=run_root)

    if budget_hit:
        print(f"Stopped early: reached --max-cost-usd ${args.max_cost_usd:.4f}", file=sys.stderr)
        return 2
    if args.threshold is not None and ordered_results:
        rate = sum(1 for r in ordered_results if r["deterministic"]["passed"]) / len(ordered_results)
        if rate < args.threshold:
            print(f"Deterministic pass rate {rate:.2f} < threshold {args.threshold:.2f}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
