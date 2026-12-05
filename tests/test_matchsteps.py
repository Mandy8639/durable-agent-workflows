import tempfile
import unittest
from pathlib import Path

from daw import matchspec, matchsteps
from daw.engine import Engine
from daw.store import Store


class WorkflowCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="daw-match-test-"))
        self.store = Store(str(self.tmp / "daw.db"))
        self.engine = Engine(self.store, self.tmp / "ws", log=lambda _m: None)

    def tearDown(self):
        self.store.close()

    def case(self, name):
        for c in matchspec.cases():
            if c["name"] == name:
                return c
        raise KeyError(name)

    def run_case(self, name, run_id=None):
        case = self.case(name)
        return self.engine.run(matchsteps.build_workflow(), matchspec.run_input(case), run_id)


class WorkflowTests(WorkflowCase):
    def test_exact_case_auto_resolves_and_writes(self):
        res = self.run_case("exact-parcel-evidence")
        self.assertEqual(res.status, "completed")
        out = res.result
        self.assertEqual(out["decision"], "auto_resolved")
        self.assertEqual(out["matched_entity_id"], "ENT-1001")
        self.assertEqual(out["write_status"], "written")
        self.assertEqual(len(out["writes"]), 1)
        self.assertTrue(out["evidence"])  # the decision carries its evidence

    def test_fabricated_case_reaches_review_and_writes_nothing(self):
        res = self.run_case("fabricated-unknown-ref")
        out = res.result
        self.assertEqual(out["decision"], "review")
        self.assertEqual(len(out["fabricated_evidence"]), 1)
        self.assertEqual(out["write_status"], "pending_approval")
        self.assertEqual(out["writes"], [])

    def test_resume_after_completion_reuses_checkpoints_no_duplicate_write(self):
        case = self.case("review-approved")
        run_id = self.engine.start(matchsteps.build_workflow(), matchspec.run_input(case))
        first = self.engine.execute(run_id)
        second = self.engine.execute(run_id)  # resume a finished run: nothing re-runs
        self.assertEqual(first.result, second.result)
        self.assertEqual(second.result["write_status"], "written")
        steps = self.store.get_steps(run_id)
        self.assertTrue(all(s["attempts"] == 1 for s in steps))
        self.assertTrue(all(s["status"] == "completed" for s in steps))

    def test_every_frozen_case_matches_its_expectation(self):
        # The full suite through the engine, one run each (matcheval runs it
        # twice per case plus the determinism check; this is the test-suite
        # gate that the frozen expectations and the workflow agree).
        from daw.matcheval import check_case

        for case in matchspec.cases():
            with self.subTest(case=case["name"]):
                res = self.run_case(case["name"])
                self.assertEqual(res.status, "completed")
                self.assertEqual(check_case(case, res.result), [])


if __name__ == "__main__":
    unittest.main()
