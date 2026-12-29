"""Deterministic checks for opt-in screenshot evaluation."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from board_state import evaluate


class BoardStateTests(unittest.TestCase):
    def test_metrics_include_ambiguous_abstention_and_review(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            screenshot = root / "sample.png"
            screenshot.write_bytes(b"fixture")
            dataset = {
                "cases": [
                    {
                        "id": "one",
                        "screenshot": "sample.png",
                        "sha256": hashlib.sha256(b"fixture").hexdigest(),
                        "label_method": "human",
                        "labeled_by": "reviewer",
                        "state": {"attacker": "unknown"},
                        "expect_abstention": True,
                        "expected_rule_numbers": [],
                    }
                ]
            }
            prediction = {
                "one": {
                    "state": {"attacker": "unknown"},
                    "abstained": True,
                    "citations": [],
                    "review": {
                        "review_method": "human",
                        "reviewer": "reviewer",
                        "reviewed_at": "2026-12-22",
                        "ruling_correct": True,
                        "citations_supported": True,
                    },
                }
            }
            report = evaluate(dataset, prediction, root)
            self.assertEqual(report["state_field_accuracy"], 1)
            self.assertEqual(report["abstention_accuracy"], 1)
            dataset["cases"][0]["label_method"] = "ai_draft"
            with self.assertRaisesRegex(ValueError, "Human screenshot label"):
                evaluate(dataset, prediction, root)
            dataset["cases"][0]["label_method"] = "human"
            prediction["one"]["abstained"] = False
            self.assertEqual(evaluate(dataset, prediction, root)["abstention_accuracy"], 0)

    def test_rejects_missing_review_and_changed_screenshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sample.png").write_bytes(b"fixture")
            dataset = {
                "cases": [
                    {
                        "id": "one",
                        "screenshot": "sample.png",
                        "sha256": hashlib.sha256(b"fixture").hexdigest(),
                        "label_method": "human",
                        "labeled_by": "reviewer",
                        "state": {},
                        "expect_abstention": False,
                        "expected_rule_numbers": ["117.1"],
                    }
                ]
            }
            prediction = {"one": {"state": {}, "abstained": False, "citations": ["117.1"]}}
            with self.assertRaisesRegex(ValueError, "review"):
                evaluate(dataset, prediction, root)
            (root / "sample.png").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed"):
                evaluate(dataset, prediction, root)


if __name__ == "__main__":
    unittest.main()
