#!/usr/bin/env python3
"""Paired arm comparison over feature-devflow eval runs, with an exact sign test.

Zero API calls. Merge one or more run directories so a reference arm (baseline
or previous release) can be compared against new candidate runs without paying
for the reference arm twice.

Usage:
  python3 evals/compare.py evals/runs/<stamp> --a baseline --b plugin
  python3 evals/compare.py evals/runs/<v110> evals/runs/<v111> --a v1.1.0 --b v1.1.1
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

EVALS_DIR = Path(__file__).resolve().parent
RUNS_DIR = EVALS_DIR / "runs"

# metric -> (extractor, aggregator, higher_is_better: True | False | None)
MetricSpec = Tuple[Callable[[Dict[str, Any]], Optional[float]], Callable[[List[float]], float], Optional[bool]]


def _cell_all_pass(cell: Dict[str, Any]) -> Optional[float]:
    det = cell.get("deterministic", {})
    if "passed" not in det:
        return None
    det_ok = bool(det["passed"])
    judge = cell.get("judge", {})
    if judge and not judge.get("skipped", True):
        return 1.0 if (det_ok and bool(judge.get("passed", False))) else 0.0
    return 1.0 if det_ok else 0.0


def _cell_rubric_rate(cell: Dict[str, Any]) -> Optional[float]:
    judge = cell.get("judge", {})
    if not judge or judge.get("skipped", True):
        return None
    rate = judge.get("pass_rate")
    return float(rate) if rate is not None else None


def _cell_review_chars(cell: Dict[str, Any]) -> Optional[float]:
    metrics = cell.get("deterministic", {}).get("metrics", {})
    val = metrics.get("design_review_body_chars")
    return float(val) if val is not None else None


METRICS: Dict[str, MetricSpec] = {
    "det_pass": (
        lambda c: 1.0 if c.get("deterministic", {}).get("passed") else 0.0,
        statistics.mean,
        True,
    ),
    "rubric": (_cell_rubric_rate, statistics.mean, True),
    "all_pass": (_cell_all_pass, statistics.mean, True),
    "cost_usd": (lambda c: float(c["cost_usd"]) if c.get("cost_usd") is not None else None, statistics.median, False),
    "out_tok": (
        lambda c: float(c["output_tokens"]) if c.get("output_tokens") is not None else None,
        statistics.median,
        False,
    ),
    "time_s": (
        lambda c: float(c["duration_ms"]) / 1000.0 if c.get("duration_ms") is not None else None,
        statistics.median,
        False,
    ),
    "turns": (lambda c: float(c["num_turns"]) if c.get("num_turns") is not None else None, statistics.median, False),
    "review_ch": (_cell_review_chars, statistics.median, None),
}


def sign_test_p(wins: int, losses: int) -> float:
    """Exact two-sided binomial sign test p-value (dropping ties)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def load_cells(run_paths: List[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for raw in run_paths:
        p = Path(raw)
        if not p.exists():
            p = RUNS_DIR / p.name
        results_file = p / "results.json" if p.is_dir() else p
        data = json.loads(results_file.read_text(encoding="utf-8"))
        for cell in data.get("results", []):
            if "case_id" in cell and "arm" in cell:
                rows.append(cell)
    return rows


def summarize_comparison(
    rows: List[Dict[str, Any]],
    arm_a: str,
    arm_b: str,
    only_cases: Optional[List[str]] = None,
) -> Dict[str, Any]:
    by_pair: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for cell in rows:
        by_pair[(cell["case_id"], cell["arm"])].append(cell)

    shared_cases = sorted(
        {cid for cid, arm in by_pair if arm == arm_a}
        & {cid for cid, arm in by_pair if arm == arm_b}
    )
    if only_cases:
        allowed = set(only_cases)
        shared_cases = [c for c in shared_cases if c in allowed]

    def agg(cid: str, arm: str, metric: str) -> Optional[float]:
        extract, fn, _ = METRICS[metric]
        vals = [v for v in (extract(cell) for cell in by_pair[(cid, arm)]) if v is not None]
        return fn(vals) if vals else None

    per_case: List[Dict[str, Any]] = []
    for cid in shared_cases:
        entry: Dict[str, Any] = {"case_id": cid}
        for m in METRICS:
            entry[m] = {"a": agg(cid, arm_a, m), "b": agg(cid, arm_b, m)}
        per_case.append(entry)

    metric_summary: Dict[str, Dict[str, Any]] = {}
    for m, (_, _, higher) in METRICS.items():
        wins = losses = ties = 0
        ratios: List[float] = []
        for entry in per_case:
            a = entry[m]["a"]
            b = entry[m]["b"]
            if a is None or b is None:
                continue
            if a > 0:
                ratios.append(b / a)
            if higher is None or a == b:
                ties += 1
                continue
            b_better = (b > a) if higher else (b < a)
            if b_better:
                wins += 1
            else:
                losses += 1
        metric_summary[m] = {
            "b_wins": wins,
            "b_losses": losses,
            "ties": ties,
            "p_value": round(sign_test_p(wins, losses), 4) if higher is not None else None,
            "median_ratio_b_over_a": round(statistics.median(ratios), 3) if ratios else None,
        }

    return {
        "arm_a": arm_a,
        "arm_b": arm_b,
        "case_count": len(shared_cases),
        "per_case": per_case,
        "summary": metric_summary,
    }


def _fmt(v: Optional[float]) -> str:
    if v is None:
        return "-"
    return f"{v:.3g}"


def print_report(comp: Dict[str, Any]) -> None:
    cols = ("det_pass", "rubric", "cost_usd", "out_tok", "time_s", "review_ch")
    print(f"{comp['arm_a']} (A) vs {comp['arm_b']} (B) across {comp['case_count']} paired case(s)\n")
    if comp["case_count"] == 0:
        print("No overlapping cases found between the two arms.")
        return

    header = f"  {'case':26} " + " ".join(f"{c:>15}" for c in cols)
    print(header)
    print("  " + "-" * (len(header) - 2))
    for row in comp["per_case"]:
        cells = []
        for c in cols:
            a, b = row[c]["a"], row[c]["b"]
            cells.append(f"{_fmt(a):>7}>{_fmt(b):<7}")
        print(f"  {row['case_id']:26} " + " ".join(cells))

    print(f"\n  {'metric':10} {'B wins':>7} {'B loses':>8} {'ties':>5} {'p (sign)':>9} {'median B/A':>11}")
    print("  " + "-" * 55)
    for m, stats in comp["summary"].items():
        p_str = f"{stats['p_value']:.3f}" if stats["p_value"] is not None else "-"
        r_str = f"{stats['median_ratio_b_over_a']:.2f}" if stats["median_ratio_b_over_a"] is not None else "-"
        print(
            f"  {m:10} {stats['b_wins']:>7} {stats['b_losses']:>8} "
            f"{stats['ties']:>5} {p_str:>9} {r_str:>11}"
        )


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Paired comparison of feature-devflow eval arms.")
    ap.add_argument("runs", nargs="+", help="One or more eval run directories or results.json files.")
    ap.add_argument("--a", default="baseline", help="Reference arm name (default: baseline).")
    ap.add_argument("--b", default="plugin", help="Candidate arm name (default: plugin).")
    ap.add_argument("--cases", help="Optional comma-separated list of case IDs to include.")
    ap.add_argument("--json", action="store_true", help="Emit comparison summary as JSON.")
    args = ap.parse_args(argv)

    rows = load_cells(args.runs)
    only_cases = [x.strip() for x in args.cases.split(",") if x.strip()] if args.cases else None
    comp = summarize_comparison(rows, args.a, args.b, only_cases=only_cases)
    if args.json:
        print(json.dumps(comp, indent=2, ensure_ascii=False))
    else:
        print_report(comp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
