"""Check that local alert records contain only operational fields."""

import json
import tempfile
import unittest
from pathlib import Path

from monitor import record_alerts


class MonitorAlertTests(unittest.TestCase):
    def test_persists_alert_without_question_text(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alerts.jsonl"
            record_alerts(
                {
                    "alerts": ["index_stale"],
                    "queries": 2,
                    "index_complete": True,
                    "question": "private question",
                },
                path,
            )
            event = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(event["alerts"], ["index_stale"])
            self.assertNotIn("question", event)


if __name__ == "__main__":
    unittest.main()
