"""MCP server for the entity-resolution tools, over stdio.

Standard-library only, like the rest of this repo: newline-delimited
JSON-RPC 2.0 implementing the MCP handshake (initialize, tools/list,
tools/call). Run it with `python3 -m daw.matchtools` (or `daw mcp`) and
point any MCP client at it.

The three tools are the ones an agent doing data workflows needs:

  entity_lookup       blocking pre-filter over a candidate registry
  match_entities      scored, evidence-carrying match ranking
  propose_write_back  the safe write-back: refuses unless the decision
                      auto-resolved or a named human approved the review

The tools are stateless; the registry is passed per call. All scoring is
daw/matching.py, shared with the durable workflow in daw/matchsteps.py, so
an agent calling these tools and the workflow reach identical decisions.
"""

from __future__ import annotations

import json
import sys

from daw import matching

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "durable-agent-workflows/entity-resolution", "version": "0.1.0"}

_RECORD = {
    "type": "object",
    "properties": {
        "owner_name": {"type": "string"},
        "street_address": {"type": "string"},
        "city": {"type": "string"},
        "state": {"type": "string"},
        "zip": {"type": "string"},
        "parcel_id": {"type": "string"},
        "phone": {"type": "string"},
    },
}
_SUBMISSION = {**_RECORD, "properties": {**_RECORD["properties"],
               "submission_id": {"type": "string"},
               "evidence_refs": {"type": "array", "items": {"type": "object"}}},
               "required": ["submission_id"]}
_CANDIDATE = {**_RECORD, "properties": {**_RECORD["properties"],
              "entity_id": {"type": "string"}}, "required": ["entity_id"]}

TOOLS = [
    {
        "name": "entity_lookup",
        "description": "Blocking pre-filter: return the candidates that share any "
                       "blocking key (ZIP, parcel, phone, city + street number, name "
                       "token) with the submission.",
        "inputSchema": {"type": "object", "required": ["submission", "candidates"],
                        "properties": {"submission": _SUBMISSION,
                                       "candidates": {"type": "array", "items": _CANDIDATE}}},
    },
    {
        "name": "match_entities",
        "description": "Score a submission against candidates and return the ranking "
                       "with per-field evidence, the routing decision, and the "
                       "evidence-verification result.",
        "inputSchema": {"type": "object", "required": ["submission", "candidates"],
                        "properties": {"submission": _SUBMISSION,
                                       "candidates": {"type": "array", "items": _CANDIDATE},
                                       "evidence_index": {"type": "object"}}},
    },
    {
        "name": "propose_write_back",
        "description": "Propose linking a submission to the entity a decision matched. "
                       "Writes only if the decision auto-resolved or a named human "
                       "approved the review; otherwise returns pending_approval or "
                       "no_write and records nothing.",
        "inputSchema": {"type": "object",
                        "required": ["submission_id", "decision"],
                        "properties": {
                            "submission_id": {"type": "string"},
                            "decision": {"type": "object"},
                            "approvals": {"type": "object"},
                            "prior_write_keys": {"type": "array", "items": {"type": "string"}},
                        }},
    },
]


def call_tool(name: str, args: dict) -> dict:
    """Dispatch one tool call. Pure: same args, same result."""
    if name == "entity_lookup":
        kept = matching.blocking_candidates(args["submission"], args["candidates"])
        return {"candidates": kept, "blocked_out": len(args["candidates"]) - len(kept)}
    if name == "match_entities":
        sub = args["submission"]
        kept = matching.blocking_candidates(sub, args["candidates"])
        ranked = matching.rank_pairs(sub, kept)
        verification = matching.verify_evidence(sub, args.get("evidence_index") or {})
        return {"ranked": ranked, "verification": verification,
                "decision": matching.decide(ranked, verification)}
    if name == "propose_write_back":
        return matching.plan_write_back(args["decision"], args["submission_id"],
                                        args.get("approvals") or {},
                                        args.get("prior_write_keys") or [])
    raise KeyError(f"unknown tool {name!r}")


# --- JSON-RPC / MCP plumbing -------------------------------------------------

def handle_message(msg: dict) -> dict | None:
    """One JSON-RPC message in, one response out (None for notifications)."""
    method = msg.get("method")
    if method is None or "id" not in msg:
        return None  # notification or response: nothing to answer
    mid = msg["id"]
    try:
        if method == "initialize":
            result = {"protocolVersion": PROTOCOL_VERSION,
                      "capabilities": {"tools": {}},
                      "serverInfo": SERVER_INFO}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = msg.get("params") or {}
            payload = call_tool(params.get("name"), params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}],
                      "isError": False}
        else:
            return _error(mid, -32601, f"method not found: {method}")
    except KeyError as e:
        return _error(mid, -32602, f"invalid params: {e}")
    except Exception as e:  # a tool failure is reported, never a crash of the server
        return {"jsonrpc": "2.0", "id": mid,
                "result": {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}],
                           "isError": True}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
