import json
import unittest

from daw import matchtools

SUB = {"submission_id": "SUB-1", "owner_name": "Hudson Yards Realty",
       "street_address": "550 W 34th St", "city": "New York", "state": "NY", "zip": "10001"}
CANDS = [{"entity_id": "ENT-1", "owner_name": "Hudson Yards Realty LLC",
          "street_address": "550 West 34th Street", "city": "New York",
          "state": "NY", "zip": "10001", "parcel_id": "P-1"}]


def rpc(method, params=None, mid=1):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return matchtools.handle_message(msg)


def call(name, args):
    resp = rpc("tools/call", {"name": name, "arguments": args})
    return json.loads(resp["result"]["content"][0]["text"])


class McpTests(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        resp = rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                  "clientInfo": {"name": "t", "version": "0"}})
        self.assertEqual(resp["result"]["serverInfo"]["name"],
                         "durable-agent-workflows/entity-resolution")
        names = [t["name"] for t in rpc("tools/list")["result"]["tools"]]
        self.assertEqual(names, ["entity_lookup", "match_entities", "propose_write_back"])

    def test_notification_gets_no_response(self):
        self.assertIsNone(matchtools.handle_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_unknown_method_is_an_error(self):
        resp = rpc("nope/nope")
        self.assertEqual(resp["error"]["code"], -32601)

    def test_lookup_and_match_tools_agree_with_the_workflow(self):
        kept = call("entity_lookup", {"submission": SUB, "candidates": CANDS})
        self.assertEqual([c["entity_id"] for c in kept["candidates"]], ["ENT-1"])
        matched = call("match_entities", {"submission": SUB, "candidates": CANDS})
        self.assertEqual(matched["decision"]["decision"], "auto_resolved")
        self.assertEqual(matched["decision"]["matched_entity_id"], "ENT-1")

    def test_write_back_tool_refuses_review_without_approval(self):
        decision = {"decision": "review", "matched_entity_id": "ENT-1", "confidence": 0.6}
        plan = call("propose_write_back", {"submission_id": "SUB-1", "decision": decision})
        self.assertEqual(plan["status"], "pending_approval")
        plan = call("propose_write_back",
                    {"submission_id": "SUB-1", "decision": decision,
                     "approvals": {"SUB-1": {"approved": True, "approver": "j.chen"}}})
        self.assertEqual(plan["status"], "written")

    def test_unknown_tool_is_an_error_not_a_crash(self):
        resp = rpc("tools/call", {"name": "nope", "arguments": {}})
        self.assertIn("error", resp)


if __name__ == "__main__":
    unittest.main()
