"""Frozen entity-resolution eval.

Every case in eval/matching.json runs through the real engine (SQLite
checkpoints, sandboxed subprocess steps) and the run's final output is
compared field by field with the frozen expectation: decision, matched
entity, fabricated-evidence flag and write-back status. Each case runs
twice and the two runs must agree exactly — the workflow is deterministic,
so any disagreement is a bug, not weather.

Categories cover the ways record matching actually goes wrong: exact
matches, name/address variants, true non-matches that look similar,
records with missing fields, and submissions citing fabricated evidence.
"""

from __future__ import annotations

import json
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path

from daw import matchspec, matchsteps
from daw.engine import PROJECT_ROOT, Engine
from daw.store import Store

CHECKED_FIELDS = ("decision", "matched_entity_id", "write_status")


def run_case(engine: Engine, case: dict, run_id: str) -> dict:
    return engine.run(matchsteps.build_workflow(), matchspec.run_input(case), run_id).result


def check_case(case: dict, result: dict) -> list[str]:
    """Problems found in one run's output; empty means the case passed."""
    expect = case["expect"]
    problems = []
    for field in CHECKED_FIELDS:
        if result[field] != expect[field]:
            problems.append(f"{field}: got {result[field]!r}, expected {expect[field]!r}")
    fabricated = bool(result["fabricated_evidence"])
    if fabricated != expect["fabricated"]:
        problems.append(f"fabricated: got {fabricated}, expected {expect['fabricated']}")
    return problems


def run_suite(out: Path | None = None) -> tuple[list[dict], dict]:
    suite = matchspec.load_suite()
    tmp = Path(tempfile.mkdtemp(prefix="daw-match-eval-"))
    records = []
    try:
        store = Store(str(tmp / "eval.db"))
        engine = Engine(store, tmp / "ws", log=lambda _m: None)
        for case in suite["cases"]:
            first = run_case(engine, case, f"match-{case['name']}-a")
            second = run_case(engine, case, f"match-{case['name']}-b")
            problems = check_case(case, first)
            if first != second:
                problems.append("nondeterministic: two runs of the same case disagree")
            records.append({"case": case, "result": first, "problems": problems,
                            "passed": not problems})
        store.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    by_category: dict[str, list[int]] = {}
    for rec in records:
        slot = by_category.setdefault(rec["case"]["category"], [0, 0])
        slot[1] += 1
        slot[0] += 1 if rec["passed"] else 0
    summary = {
        "passed": sum(1 for r in records if r["passed"]),
        "total": len(records),
        "by_category": {k: {"passed": v[0], "total": v[1]} for k, v in sorted(by_category.items())},
    }
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        meta = {"suite": suite["suite"], "suite_sha256": matchspec.suite_sha256(),
                "when": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
                "platform": f"{platform.system()} {platform.machine()}, "
                            f"Python {platform.python_version()}",
                "model_calls": 0}
        (out / "results.json").write_text(json.dumps(
            {"meta": meta, "summary": summary,
             "cases": [{"name": r["case"]["name"], "category": r["case"]["category"],
                        "passed": r["passed"], "problems": r["problems"],
                        "result": r["result"]} for r in records]},
            indent=2, sort_keys=True))
        (out / "report.md").write_text(build_report(records, summary, meta) + "\n")
    return records, summary


def build_report(records: list[dict], summary: dict, meta: dict) -> str:
    L = [f"Suite `{meta['suite']}` (sha256 `{meta['suite_sha256'][:16]}…`), "
         f"{summary['total']} cases, {meta['when']}, {meta['platform']}. "
         "Each case ran twice through the engine; both runs must agree and match "
         "the frozen expectation.", ""]
    L.append("| Category | Passed |")
    L.append("|---|---|")
    for cat, counts in summary["by_category"].items():
        L.append(f"| {cat} | {counts['passed']}/{counts['total']} |")
    L.append(f"| **Total** | **{summary['passed']}/{summary['total']}** |")
    L.append("")
    L.append("| Case | Category | Decision | Matched | Confidence | Write-back | Result |")
    L.append("|---|---|---|---|---|---|---|")
    for rec in records:
        r = rec["result"]
        L.append(f"| {rec['case']['name']} | {rec['case']['category']} | {r['decision']} | "
                 f"{r['matched_entity_id'] or '-'} | {r['confidence']:.2f} | {r['write_status']} | "
                 f"{'pass' if rec['passed'] else 'FAIL: ' + '; '.join(rec['problems'])} |")
    return "\n".join(L)


def demo_data(records: list[dict], summary: dict) -> dict:
    """The frozen snapshot the GitHub Pages demo renders."""
    return {
        "suite": matchspec.load_suite()["suite"],
        "suite_sha256": matchspec.suite_sha256(),
        "summary": summary,
        "cases": [
            {
                "name": rec["case"]["name"],
                "category": rec["case"]["category"],
                "submission": rec["case"]["submission"],
                "candidates": rec["case"]["candidates"],
                "result": rec["result"],
            }
            for rec in records
        ],
    }


def main(out: str | None = None, emit_demo_data: str | None = None) -> int:
    out_dir = (Path(out) if out else
               PROJECT_ROOT / "eval" / "results" / f"matching-{time.strftime('%Y%m%d-%H%M%S')}")
    records, summary = run_suite(out_dir)
    if emit_demo_data:
        path = Path(emit_demo_data)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(demo_data(records, summary), indent=2, sort_keys=True))
        print(f"demo data: {path}", file=sys.stderr)
    print(build_report(records, summary,
                       {"suite": matchspec.load_suite()["suite"],
                        "suite_sha256": matchspec.suite_sha256(),
                        "when": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
                        "platform": f"{platform.system()} {platform.machine()}, "
                                    f"Python {platform.python_version()}"}))
    print(f"\nresults: {out_dir}", file=sys.stderr)
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
