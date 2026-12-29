"""Verify pinned model costs are estimated without exposing request text."""

import unittest

from telemetry import estimate_llm_cost


class TelemetryTests(unittest.TestCase):
    def test_cost_requires_resolved_priced_model_and_usage(self):
        self.assertEqual(
            estimate_llm_cost(
                {
                    "resolved_models": ["gemini-3.5-flash-lite"],
                    "input_tokens": 1000,
                    "output_tokens": 1000,
                }
            ),
            0.0028,
        )
        self.assertIsNone(
            estimate_llm_cost(
                {"resolved_models": ["unknown"], "input_tokens": 1000, "output_tokens": 1000}
            )
        )


if __name__ == "__main__":
    unittest.main()
