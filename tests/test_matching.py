import unittest

from daw import matching

CAND = {
    "entity_id": "ENT-1", "owner_name": "Hudson Yards Realty LLC",
    "street_address": "550 West 34th Street", "city": "New York",
    "state": "NY", "zip": "10001", "parcel_id": "P-1", "phone": "212-555-0147",
}


def sub(**over):
    base = {
        "submission_id": "SUB-1", "owner_name": "Hudson Yards Realty LLC",
        "street_address": "550 West 34th Street", "city": "New York",
        "state": "NY", "zip": "10001", "parcel_id": "P-1", "phone": "212-555-0147",
    }
    base.update(over)
    return base


class NormalizeTests(unittest.TestCase):
    def test_name_drops_legal_suffixes(self):
        self.assertEqual(matching.normalize_name("Hudson Yards Realty, LLC"),
                         ["hudson", "yards", "realty"])
        self.assertEqual(matching.normalize_name("The Garden State Logistics LP"),
                         ["garden", "state", "logistics"])

    def test_address_abbreviations_and_ordinals(self):
        a = matching.parse_address("550 W. 34th St, Ste 400")
        self.assertEqual(a["number"], "550")
        self.assertEqual(a["unit"], "400")
        self.assertEqual(a["street"], ["west", "34", "street"])
        c = matching.parse_address("1200 Sixth Avenue")
        self.assertEqual(c["street"], ["6", "avenue"])
        self.assertEqual(matching.parse_address("1200 6th Ave")["street"], ["6", "avenue"])


class ScoreTests(unittest.TestCase):
    def test_identical_records_score_one(self):
        r = matching.score_pair(sub(), CAND)
        self.assertEqual(r["score"], 1.0)
        self.assertEqual(r["signals"]["parcel"], "match")

    def test_suffix_and_abbreviation_variant_auto_resolves(self):
        r = matching.score_pair(
            sub(owner_name="Hudson Yards Realty", street_address="550 W 34th St",
                parcel_id=None, phone=None), CAND)
        self.assertGreaterEqual(r["score"], matching.AUTO_THRESHOLD)

    def test_parcel_conflict_caps_score(self):
        r = matching.score_pair(sub(owner_name="Silverline Properties Inc", parcel_id="P-9"), CAND)
        self.assertEqual(r["signals"]["parcel"], "conflict")
        self.assertLessEqual(r["score"], matching.PARCEL_CONFLICT_CAP)

    def test_unit_conflict_caps_below_auto(self):
        cand = {**CAND, "street_address": "550 West 34th Street, Suite 120"}
        r = matching.score_pair(
            sub(street_address="550 West 34th Street, Suite 900", parcel_id=None), cand)
        self.assertLessEqual(r["score"], matching.UNIT_CONFLICT_CAP)
        self.assertGreaterEqual(r["score"], matching.REVIEW_THRESHOLD)

    def test_evidence_carries_verdicts(self):
        r = matching.score_pair(sub(), CAND)
        fields = {e["field"]: e["verdict"] for e in r["evidence"]}
        self.assertEqual(fields["owner_name"], "match")
        self.assertEqual(fields["parcel_id"], "match")

    def test_blocking_needs_a_shared_key(self):
        stranger = {"entity_id": "ENT-9", "owner_name": "Oceanic Foods Inc",
                    "street_address": "12 Broad Street", "city": "Charleston",
                    "state": "SC", "zip": "29401"}
        self.assertEqual(matching.blocking_candidates(sub(), [stranger]), [])
        self.assertEqual(matching.blocking_candidates(sub(), [CAND]), [CAND])


class EvidenceTests(unittest.TestCase):
    INDEX = {"DOC-1": {"type": "deed", "parcel_id": "P-1"}}

    def test_verified_ref(self):
        v = matching.verify_evidence(sub(evidence_refs=[{"ref": "DOC-1", "type": "deed"}]), self.INDEX)
        self.assertFalse(v["fabricated_flag"])
        self.assertEqual(len(v["verified"]), 1)

    def test_unknown_ref_is_fabricated(self):
        v = matching.verify_evidence(sub(evidence_refs=[{"ref": "DOC-X", "type": "deed"}]), self.INDEX)
        self.assertTrue(v["fabricated_flag"])

    def test_wrong_parcel_ref_is_fabricated(self):
        s = sub(parcel_id="P-2", evidence_refs=[{"ref": "DOC-1", "type": "deed"}])
        self.assertTrue(matching.verify_evidence(s, self.INDEX)["fabricated_flag"])

    def test_type_mismatch_is_fabricated(self):
        s = sub(evidence_refs=[{"ref": "DOC-1", "type": "lease"}])
        self.assertTrue(matching.verify_evidence(s, self.INDEX)["fabricated_flag"])


class DecideTests(unittest.TestCase):
    def _ranked(self, score):
        return [{"entity_id": "ENT-1", "score": score, "evidence": [], "signals": {},
                 "name_sim": 0.0, "address_sim": 0.0}]

    def test_fabricated_evidence_forces_review_even_at_perfect_score(self):
        d = matching.decide(self._ranked(1.0),
                            {"verified": [], "fabricated": [{"ref": "DOC-X"}], "fabricated_flag": True})
        self.assertEqual(d["decision"], "review")
        self.assertEqual(d["matched_entity_id"], "ENT-1")

    def test_close_second_candidate_forces_review(self):
        ranked = self._ranked(0.9) + [{**self._ranked(0.88)[0], "entity_id": "ENT-2"}]
        d = matching.decide(ranked, {"verified": [], "fabricated": [], "fabricated_flag": False})
        self.assertEqual(d["decision"], "review")

    def test_low_score_is_no_match(self):
        d = matching.decide(self._ranked(0.2), {"verified": [], "fabricated": [], "fabricated_flag": False})
        self.assertEqual(d["decision"], "no_match")
        self.assertIsNone(d["matched_entity_id"])


class WriteBackTests(unittest.TestCase):
    AUTO = {"decision": "auto_resolved", "matched_entity_id": "ENT-1", "confidence": 0.97}
    REVIEW = {"decision": "review", "matched_entity_id": "ENT-1", "confidence": 0.6}

    def test_auto_writes(self):
        plan = matching.plan_write_back(self.AUTO, "SUB-1", {})
        self.assertEqual(plan["status"], "written")
        self.assertEqual(plan["writes"][0]["basis"], "auto")

    def test_review_without_approval_writes_nothing(self):
        plan = matching.plan_write_back(self.REVIEW, "SUB-1", {})
        self.assertEqual(plan["status"], "pending_approval")
        self.assertEqual(plan["writes"], [])

    def test_review_with_named_approval_writes(self):
        plan = matching.plan_write_back(
            self.REVIEW, "SUB-1", {"SUB-1": {"approved": True, "approver": "j.chen"}})
        self.assertEqual(plan["status"], "written")
        self.assertEqual(plan["writes"][0]["basis"], "human_approval")
        self.assertEqual(plan["writes"][0]["approver"], "j.chen")

    def test_idempotent_replay_is_not_duplicated(self):
        key = matching.write_idempotency_key("SUB-1", "ENT-1")
        plan = matching.plan_write_back(self.AUTO, "SUB-1", {}, prior_write_keys=[key])
        self.assertEqual(plan["status"], "already_written")
        self.assertEqual(plan["writes"], [])

    def test_no_match_never_writes(self):
        plan = matching.plan_write_back(
            {"decision": "no_match", "matched_entity_id": None, "confidence": 0.1}, "SUB-1", {})
        self.assertEqual(plan["status"], "no_write")


if __name__ == "__main__":
    unittest.main()
