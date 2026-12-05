import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from daw import matchspec


class SuiteTests(unittest.TestCase):
    def test_frozen_suite_loads_and_covers_the_required_categories(self):
        suite = matchspec.load_suite()
        cats = {c["category"] for c in suite["cases"]}
        self.assertTrue({"exact", "variant", "non_match", "missing_field",
                         "fabricated_evidence"} <= cats)
        self.assertGreaterEqual(len(suite["cases"]), 20)

    def test_edited_suite_is_refused(self):
        tmp = Path(tempfile.mkdtemp(prefix="daw-matchspec-"))
        path, hash_path = tmp / "matching.json", tmp / "matching.sha256"
        path.write_text(json.dumps({"suite": "x", "cases": []}))
        hash_path.write_text(hashlib.sha256(path.read_bytes()).hexdigest())
        loaded = matchspec.load_suite(path, hash_path)
        self.assertEqual(loaded["cases"], [])
        path.write_text(json.dumps({"suite": "x", "cases": [{"name": "tampered"}]}))
        with self.assertRaises(matchspec.SuiteModified):
            matchspec.load_suite(path, hash_path)

    def test_kill_suite_still_loads(self):
        from daw import evalspec

        suite = evalspec.load_suite()
        self.assertEqual(len(suite["workflows"]), 20)


if __name__ == "__main__":
    unittest.main()
