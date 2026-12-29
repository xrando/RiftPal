"""Ensure the advisory baseline catches newly introduced findings."""

import unittest

from check_audit import unexpected_findings


class AuditTests(unittest.TestCase):
    def test_known_advisory_is_allowed_and_new_one_fails(self):
        baseline = {"chromadb": ["PYSEC-2026-311"]}
        report = {
            "dependencies": [
                {
                    "name": "chromadb",
                    "vulns": [{"id": "PYSEC-2026-311"}, {"id": "NEW-1"}],
                }
            ]
        }
        self.assertEqual(unexpected_findings(report, baseline), {("chromadb", "NEW-1")})


if __name__ == "__main__":
    unittest.main()
