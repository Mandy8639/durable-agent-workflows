"""Entity-resolution workflow: steps that run on the durable engine.

    lookup -> score -> verify -> route -> write_back

One run resolves one submission against a candidate registry. Every step's
output is checkpointed by the engine, so the decision record and the write
log survive a crash and are never recomputed differently on resume: the
steps are deterministic functions of the run input (see daw/matching.py).

Run input shape:
    {
      "submission":      {submission_id, owner_name, street_address, city,
                          state, zip, parcel_id?, phone?, evidence_refs?},
      "candidates":      [{entity_id, owner_name, street_address, ...}, ...],
      "evidence_index":  {"DOC-1": {"type": "deed", "parcel_id": "P-1"}, ...},
      "approvals":       {"SUB-1": {"approved": true, "approver": "j.chen"}},
      "prior_write_keys": ["<idempotency key>", ...]        # optional
    }

The final step's output is the run result: the decision, its evidence, and
what (if anything) was written back.
"""

from __future__ import annotations

from daw import matching
from daw.workflow import RUN_INPUT, Step, Workflow

WORKFLOW_NAME = "demo/entity-resolution"

SAMPLE_INPUT = {
    "submission": {
        "submission_id": "SUB-SAMPLE",
        "owner_name": "Hudson Yards Realty",
        "street_address": "550 W 34th St",
        "city": "New York",
        "state": "NY",
        "zip": "10001",
        "evidence_refs": [{"ref": "DOC-1001", "type": "deed"}],
    },
    "candidates": [
        {"entity_id": "ENT-1001", "owner_name": "Hudson Yards Realty LLC",
         "street_address": "550 West 34th Street", "city": "New York", "state": "NY",
         "zip": "10001", "parcel_id": "P-1001", "phone": "212-555-0147"},
        {"entity_id": "ENT-2002", "owner_name": "Garden State Logistics LP",
         "street_address": "88 Harbor Blvd", "city": "Jersey City", "state": "NJ",
         "zip": "07310", "parcel_id": "P-2002", "phone": "201-555-0119"},
    ],
    "evidence_index": {"DOC-1001": {"type": "deed", "parcel_id": "P-1001"}},
    "approvals": {},
}


def build_workflow() -> Workflow:
    mod = "daw.matchsteps"
    return Workflow(
        name=WORKFLOW_NAME,
        description="entity resolution: lookup, score, verify evidence, route, gated write-back",
        steps=(
            Step("lookup", f"{mod}:lookup", inputs=(RUN_INPUT,), timeout=30),
            Step("score", f"{mod}:score", inputs=(RUN_INPUT, "lookup"), timeout=30),
            Step("verify", f"{mod}:verify", inputs=(RUN_INPUT,), timeout=30),
            Step("route", f"{mod}:route", inputs=("score", "verify"), timeout=30),
            Step("write_back", f"{mod}:write_back", inputs=(RUN_INPUT, "route"), timeout=30),
        ),
    )


# --- steps ----------------------------------------------------------------

def lookup(inputs, params, ctx):
    """Blocking pre-filter over the candidate registry (entity_lookup tool)."""
    run_input = inputs[RUN_INPUT]
    candidates = run_input["candidates"]
    kept = matching.blocking_candidates(run_input["submission"], candidates)
    return {
        "candidate_ids": [c["entity_id"] for c in kept],
        "candidates": kept,
        "blocked_out": len(candidates) - len(kept),
    }


def score(inputs, params, ctx):
    """Score the surviving candidates against the submission, best first."""
    ranked = matching.rank_pairs(inputs[RUN_INPUT]["submission"], inputs["lookup"]["candidates"])
    return {"ranked": ranked, "best": ranked[0] if ranked else None}


def verify(inputs, params, ctx):
    """Verify the submission's cited evidence against the evidence index."""
    run_input = inputs[RUN_INPUT]
    return matching.verify_evidence(run_input["submission"], run_input.get("evidence_index") or {})


def route(inputs, params, ctx):
    """Decide: auto-resolve, send to the human review queue, or no match."""
    decision = matching.decide(inputs["score"]["ranked"], inputs["verify"])
    return {"decision": decision}


def write_back(inputs, params, ctx):
    """Approval-gated write-back. Writes only what the gate allows, once."""
    run_input = inputs[RUN_INPUT]
    decision = inputs["route"]["decision"]
    submission_id = run_input["submission"]["submission_id"]
    plan = matching.plan_write_back(
        decision,
        submission_id,
        run_input.get("approvals") or {},
        run_input.get("prior_write_keys") or [],
    )
    return {
        "submission_id": submission_id,
        "decision": decision["decision"],
        "matched_entity_id": decision["matched_entity_id"],
        "confidence": decision["confidence"],
        "reasons": decision["reasons"],
        "fabricated_evidence": decision["fabricated_evidence"],
        "evidence": decision["evidence"],
        "alternatives": decision["alternatives"],
        "write_status": plan["status"],
        "writes": plan["writes"],
        "write_detail": plan["detail"],
    }
