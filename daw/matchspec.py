"""Load the frozen entity-resolution eval suite (eval/matching.json).

Same discipline as the kill-test suite: the file is checked against
eval/matching.sha256 before every use, so an edited suite cannot silently
produce numbers. Each case is one submission, a small candidate registry,
an evidence index, the human approvals on record, and the expected outcome
(decision, matched entity, fabricated-evidence flag, write-back status)
written as ground truth before the matcher was tuned to it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from daw.engine import PROJECT_ROOT

SUITE_PATH = PROJECT_ROOT / "eval" / "matching.json"
HASH_PATH = PROJECT_ROOT / "eval" / "matching.sha256"


class SuiteModified(RuntimeError):
    pass


def suite_sha256(path: Path = SUITE_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_suite(path: Path = SUITE_PATH, hash_path: Path = HASH_PATH) -> dict:
    expected = hash_path.read_text().split()[0]
    actual = suite_sha256(path)
    if actual != expected:
        raise SuiteModified(
            f"{path} does not match its frozen hash ({actual[:12]} != {expected[:12]}); "
            "the suite must not be edited after freezing"
        )
    return json.loads(path.read_text())


def cases(suite: dict | None = None) -> list[dict]:
    suite = suite or load_suite()
    return suite["cases"]


def run_input(case: dict) -> dict:
    """The workflow run input for one case."""
    return {
        "submission": case["submission"],
        "candidates": case["candidates"],
        "evidence_index": case.get("evidence_index") or {},
        "approvals": case.get("approvals") or {},
        "prior_write_keys": case.get("prior_write_keys") or [],
    }
