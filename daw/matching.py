"""Deterministic record matching for entity resolution.

Pure functions, no I/O, no model calls: the same pair of records always
produces the same score and the same evidence list. A score is a weighted
sum of field similarities (owner name, street address) plus strong-identifier
signals (parcel id, phone). Two conflicts cap the score no matter how well
everything else matches: a different parcel id on the same-looking record,
and a different unit/suite. Both are cases where an automatic merge is the
expensive mistake, so they are pushed to a human instead.

Routing thresholds are part of the policy, not of the score:

  score >= AUTO_THRESHOLD and no fabricated evidence -> auto-resolve
  REVIEW_THRESHOLD <= score < AUTO_THRESHOLD          -> human review queue
  score < REVIEW_THRESHOLD                            -> no match
  fabricated evidence, or two candidates too close    -> human review, always

Evidence verification is separate from matching: a submission can cite
documents (deed, lease, tax record) by reference. A reference that is not in
the evidence index, has the wrong type, or belongs to a different parcel is
fabricated evidence. It does not change the match score; it changes the
routing, because a submission that invents its proof is never auto-merged.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from typing import Any

AUTO_THRESHOLD = 0.85
REVIEW_THRESHOLD = 0.45
AMBIGUITY_MARGIN = 0.05
PARCEL_CONFLICT_CAP = 0.39
UNIT_CONFLICT_CAP = 0.84

LEGAL_SUFFIXES = {
    "llc", "inc", "corp", "corporation", "ltd", "co", "company",
    "lp", "llp", "lllp", "pc", "pllc", "gmbh", "sarl", "bv",
}
NAME_DROP_TOKENS = LEGAL_SUFFIXES | {"the", "and", "&"}

STREET_WORDS = {
    "st": "street", "ave": "avenue", "blvd": "boulevard", "rd": "road",
    "dr": "drive", "ln": "lane", "ct": "court", "pl": "place",
    "hwy": "highway", "pkwy": "parkway", "sq": "square", "cir": "circle",
    "trl": "trail", "aly": "alley", "ter": "terrace",
    "n": "north", "s": "south", "e": "east", "w": "west",
    "ne": "northeast", "nw": "northwest", "se": "southeast", "sw": "southwest",
}
UNIT_WORDS = {"suite", "ste", "apt", "apartment", "unit", "fl", "floor", "rm", "room", "#"}
_ORDINAL = re.compile(r"^(\d+)(st|nd|rd|th)$")
_ORDINAL_WORDS = {
    "first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5",
    "sixth": "6", "seventh": "7", "eighth": "8", "ninth": "9", "tenth": "10",
}


# --- normalization ---------------------------------------------------------

def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("&", " and "))


def normalize_name(name: str | None) -> list[str]:
    """Name tokens with legal suffixes and filler words removed."""
    if not name:
        return []
    return [t for t in _tokens(name) if t not in NAME_DROP_TOKENS]


def parse_address(address: str | None) -> dict:
    """Split a street address into number, street tokens and unit.

    "550 W. 34th St, Ste 400" -> number "550", street ["west", "34", "street"],
    unit "400". Ordinals normalize to digits ("34th" and "thirty-fourth"-style
    "Sixth" both become "6"-style numbers) so abbreviation variants compare equal.
    """
    out: dict[str, Any] = {"number": None, "street": [], "unit": None}
    if not address:
        return out
    raw = _tokens(address)
    toks: list[str] = []
    i = 0
    while i < len(raw):
        t = raw[i]
        if t in UNIT_WORDS:
            if i + 1 < len(raw):
                out["unit"] = raw[i + 1]
            break
        m = _ORDINAL.match(t)
        if m:
            toks.append(m.group(1))
        elif t in _ORDINAL_WORDS:
            toks.append(_ORDINAL_WORDS[t])
        else:
            toks.append(STREET_WORDS.get(t, t))
        i += 1
    if toks and toks[0].isdigit():
        out["number"] = toks.pop(0)
    out["street"] = toks
    return out


def _norm_place(value: str | None) -> str:
    return " ".join(_tokens(value)) if value else ""


def _zip5(value: str | None) -> str | None:
    if not value:
        return None
    m = re.search(r"\d{5}", str(value))
    return m.group(0) if m else None


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value) if value else ""


# --- field similarities ------------------------------------------------------

def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _name_sim(sub: dict, cand: dict, ev: list[dict]) -> float:
    a, b = normalize_name(sub.get("owner_name")), normalize_name(cand.get("owner_name"))
    if not a or not b:
        ev.append(_ev("owner_name", sub.get("owner_name"), cand.get("owner_name"),
                      "missing", "name absent on one side; contributes 0"))
        return 0.0
    jac = _jaccard(a, b)
    seq = difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()
    sim = 0.55 * jac + 0.45 * seq
    verdict = "match" if sim >= 0.95 else "partial" if sim >= 0.5 else "mismatch"
    ev.append(_ev("owner_name", sub.get("owner_name"), cand.get("owner_name"), verdict,
                  f"token jaccard {jac:.2f}, sequence ratio {seq:.2f} after suffix normalization"))
    return sim


def _component(a, b) -> tuple[float, str]:
    """(score, verdict) for an exact-compare field where absence is neutral."""
    if a in (None, "") or b in (None, ""):
        return 0.5, "missing"
    return (1.0, "match") if a == b else (0.0, "mismatch")


def _address_sim(sub: dict, cand: dict, ev: list[dict]) -> tuple[float, bool]:
    """Returns (similarity, unit_conflict)."""
    pa, pb = parse_address(sub.get("street_address")), parse_address(cand.get("street_address"))
    parts: dict[str, tuple[float, float]] = {}  # name -> (weight, score)

    score, verdict = _component(pa["number"], pb["number"])
    parts["number"] = (0.28, score)
    ev.append(_ev("street_number", pa["number"], pb["number"], verdict, "house number"))

    if pa["street"] and pb["street"]:
        street = _jaccard(pa["street"], pb["street"])
        sverdict = "match" if street >= 0.95 else "partial" if street >= 0.5 else "mismatch"
    else:
        street, sverdict = 0.0, "missing"
    parts["street"] = (0.32, street)
    ev.append(_ev("street", " ".join(pa["street"]) or None, " ".join(pb["street"]) or None,
                  sverdict, "street tokens after abbreviation expansion"))

    score, verdict = _component(_zip5(sub.get("zip")), _zip5(cand.get("zip")))
    parts["zip"] = (0.18, score)
    ev.append(_ev("zip", sub.get("zip"), cand.get("zip"), verdict, "ZIP code (first 5)"))

    score, verdict = _component(_norm_place(sub.get("city")), _norm_place(cand.get("city")))
    parts["city"] = (0.09, score)
    ev.append(_ev("city", sub.get("city"), cand.get("city"), verdict, "city"))

    score, verdict = _component(_norm_place(sub.get("state")), _norm_place(cand.get("state")))
    parts["state"] = (0.03, score)
    ev.append(_ev("state", sub.get("state"), cand.get("state"), verdict, "state"))

    uscore, uverdict = _component(pa["unit"], pb["unit"])
    parts["unit"] = (0.10, uscore)
    ev.append(_ev("unit", pa["unit"], pb["unit"], uverdict, "suite/unit"))
    unit_conflict = pa["unit"] is not None and pb["unit"] is not None and pa["unit"] != pb["unit"]

    sim = sum(w * s for w, s in parts.values())
    return sim, unit_conflict


def _ev(field: str, sub_v: Any, cand_v: Any, verdict: str, detail: str) -> dict:
    return {"field": field, "submission": sub_v, "candidate": cand_v,
            "verdict": verdict, "detail": detail}


# --- pair scoring --------------------------------------------------------------

def score_pair(sub: dict, cand: dict) -> dict:
    """Score one submission against one candidate entity, with evidence."""
    ev: list[dict] = []
    name_sim = _name_sim(sub, cand, ev)
    addr_sim, unit_conflict = _address_sim(sub, cand, ev)
    score = 0.48 * name_sim + 0.42 * addr_sim
    signals: dict[str, str] = {}

    sp, cp = (sub.get("parcel_id") or None), (cand.get("parcel_id") or None)
    if sp and cp:
        if sp == cp:
            signals["parcel"] = "match"
            score += 0.18
            ev.append(_ev("parcel_id", sp, cp, "match", "parcel id identical: +0.18"))
        else:
            signals["parcel"] = "conflict"
            ev.append(_ev("parcel_id", sp, cp, "mismatch",
                          f"different parcels: score capped at {PARCEL_CONFLICT_CAP}"))
    else:
        signals["parcel"] = "unknown"
        ev.append(_ev("parcel_id", sp, cp, "missing", "parcel id absent on one side"))

    sphone, cphone = _digits(sub.get("phone")), _digits(cand.get("phone"))
    if sphone and cphone:
        if sphone == cphone:
            signals["phone"] = "match"
            score += 0.06
            ev.append(_ev("phone", sub.get("phone"), cand.get("phone"), "match", "phone identical: +0.06"))
        else:
            signals["phone"] = "conflict"
            score -= 0.04
            ev.append(_ev("phone", sub.get("phone"), cand.get("phone"), "mismatch",
                          "different phones: -0.04 (weak signal, numbers change)"))
    else:
        signals["phone"] = "unknown"

    if signals["parcel"] == "conflict":
        score = min(score, PARCEL_CONFLICT_CAP)
    if unit_conflict:
        score = min(score, UNIT_CONFLICT_CAP)
        ev.append(_ev("unit", parse_address(sub.get("street_address"))["unit"],
                      parse_address(cand.get("street_address"))["unit"], "mismatch",
                      f"conflicting units: score capped at {UNIT_CONFLICT_CAP} (a human confirms)"))

    return {
        "entity_id": cand.get("entity_id"),
        "score": round(max(0.0, min(1.0, score)), 4),
        "name_sim": round(name_sim, 4),
        "address_sim": round(addr_sim, 4),
        "signals": signals,
        "evidence": ev,
    }


def rank_pairs(sub: dict, candidates: list[dict]) -> list[dict]:
    """Score every candidate, best first; ties break on entity_id so the
    ranking is deterministic."""
    ranked = [score_pair(sub, c) for c in candidates]
    ranked.sort(key=lambda r: (-r["score"], str(r["entity_id"])))
    return ranked


def blocking_candidates(sub: dict, candidates: list[dict]) -> list[dict]:
    """Cheap pre-filter (the entity_lookup tool): a candidate survives if it
    shares any blocking key with the submission — ZIP, parcel, phone, city +
    street number, or a name token of length >= 3."""
    name_tokens = {t for t in normalize_name(sub.get("owner_name")) if len(t) >= 3}
    sub_addr = parse_address(sub.get("street_address"))
    kept = []
    for cand in candidates:
        cand_addr = parse_address(cand.get("street_address"))
        if _zip5(sub.get("zip")) and _zip5(sub.get("zip")) == _zip5(cand.get("zip")):
            kept.append(cand)
        elif sub.get("parcel_id") and sub.get("parcel_id") == cand.get("parcel_id"):
            kept.append(cand)
        elif _digits(sub.get("phone")) and _digits(sub.get("phone")) == _digits(cand.get("phone")):
            kept.append(cand)
        elif (sub_addr["number"] and sub_addr["number"] == cand_addr["number"]
              and _norm_place(sub.get("city")) == _norm_place(cand.get("city"))):
            kept.append(cand)
        elif name_tokens & {t for t in normalize_name(cand.get("owner_name")) if len(t) >= 3}:
            kept.append(cand)
    return kept


# --- evidence verification -----------------------------------------------------

def verify_evidence(sub: dict, evidence_index: dict) -> dict:
    """Check the submission's cited document references against the index.

    A reference is fabricated if it is not in the index, its type disagrees
    with the index, or the index ties it to a different parcel than the
    submission's. Fabricated evidence never changes the match score; the
    router treats it as disqualifying for auto-resolution.
    """
    verified, fabricated = [], []
    for ref in sub.get("evidence_refs") or []:
        ref_id, ref_type = ref.get("ref"), ref.get("type")
        entry = evidence_index.get(ref_id)
        if entry is None:
            fabricated.append({"ref": ref_id, "type": ref_type,
                               "reason": "reference not in the evidence index"})
        elif ref_type and entry.get("type") and ref_type != entry["type"]:
            fabricated.append({"ref": ref_id, "type": ref_type,
                               "reason": f"cited as {ref_type!r}, index says {entry['type']!r}"})
        elif (entry.get("parcel_id") and sub.get("parcel_id")
              and entry["parcel_id"] != sub["parcel_id"]):
            fabricated.append({"ref": ref_id, "type": ref_type,
                               "reason": f"document belongs to parcel {entry['parcel_id']}, "
                                         f"submission is parcel {sub['parcel_id']}"})
        else:
            verified.append({"ref": ref_id, "type": ref_type})
    return {"verified": verified, "fabricated": fabricated,
            "fabricated_flag": bool(fabricated)}


# --- routing -------------------------------------------------------------------

def decide(ranked: list[dict], verification: dict) -> dict:
    """Route a scored, evidence-checked submission.

    Returns the decision record: what was decided, why, and the evidence it
    rests on. This record is the audit trail; the write-back step acts on it
    and on nothing else.
    """
    best = ranked[0] if ranked else None
    reasons: list[str] = []
    fabricated = verification.get("fabricated") or []
    base = {
        "matched_entity_id": None,
        "confidence": best["score"] if best else 0.0,
        "evidence": best["evidence"] if best else [],
        "alternatives": [{"entity_id": r["entity_id"], "score": r["score"]} for r in ranked[1:3]],
        "fabricated_evidence": fabricated,
    }
    if fabricated:
        reasons.append(f"fabricated evidence: {len(fabricated)} cited reference(s) failed verification; "
                       "a submission that invents its proof is never auto-merged")
        if best:
            base["matched_entity_id"] = best["entity_id"]
            reasons.append(f"best candidate {best['entity_id']} scored {best['score']:.2f} on the merits")
        return {**base, "decision": "review", "reasons": reasons}
    if best is None or best["score"] < REVIEW_THRESHOLD:
        reasons.append(f"best candidate scored {base['confidence']:.2f}, below the "
                       f"{REVIEW_THRESHOLD} review threshold" if best else "no candidates survived lookup")
        return {**base, "decision": "no_match", "reasons": reasons}
    if len(ranked) > 1:
        second = ranked[1]
        if second["score"] >= REVIEW_THRESHOLD and best["score"] - second["score"] < AMBIGUITY_MARGIN:
            reasons.append(f"two candidates within {AMBIGUITY_MARGIN}: {best['entity_id']} "
                           f"{best['score']:.2f} vs {second['entity_id']} {second['score']:.2f}; "
                           "the records disagree and a human picks")
            base["matched_entity_id"] = best["entity_id"]
            return {**base, "decision": "review", "reasons": reasons}
    base["matched_entity_id"] = best["entity_id"]
    if best["score"] >= AUTO_THRESHOLD:
        reasons.append(f"score {best['score']:.2f} >= {AUTO_THRESHOLD} auto threshold, evidence clean")
        return {**base, "decision": "auto_resolved", "reasons": reasons}
    reasons.append(f"score {best['score']:.2f} is in the review band "
                   f"[{REVIEW_THRESHOLD}, {AUTO_THRESHOLD})")
    return {**base, "decision": "review", "reasons": reasons}


# --- write-back ------------------------------------------------------------------

def write_idempotency_key(submission_id: str, entity_id: str) -> str:
    return hashlib.sha256(f"{submission_id}|{entity_id}|link".encode()).hexdigest()[:16]


def plan_write_back(decision: dict, submission_id: str, approvals: dict,
                    prior_write_keys: list[str] | None = None) -> dict:
    """The gate between a decision and a write.

    A write happens only when the decision auto-resolved, or when the
    decision went to review and a named human approved it. Anything else
    writes nothing. A write whose idempotency key was already recorded is
    reported as already_written and is not duplicated — the same contract
    the engine asks of every step with side effects.
    """
    kind = decision["decision"]
    entity_id = decision.get("matched_entity_id")
    if kind == "no_match" or entity_id is None:
        return {"status": "no_write", "writes": [],
                "detail": "no matched entity; nothing to write"}
    key = write_idempotency_key(submission_id, entity_id)
    if key in (prior_write_keys or []):
        return {"status": "already_written", "writes": [],
                "detail": f"write {key} already recorded; not duplicated"}
    if kind == "review":
        approval = (approvals or {}).get(submission_id) or {}
        if not approval.get("approved"):
            return {"status": "pending_approval", "writes": [],
                    "detail": "in the review queue; no human approval recorded"}
        basis, approver = "human_approval", approval.get("approver")
    else:
        basis, approver = "auto", None
    write = {
        "idempotency_key": key,
        "submission_id": submission_id,
        "entity_id": entity_id,
        "action": "link_submission_to_entity",
        "basis": basis,
        "approver": approver,
        "confidence": decision["confidence"],
    }
    return {"status": "written", "writes": [write],
            "detail": f"write {key} recorded (basis: {basis})"}
