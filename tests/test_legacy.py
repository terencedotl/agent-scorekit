"""Small invented historical export. It contains no experiment records."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from harness_score.core import Invalid, read, write
from harness_score.legacy import (CACHE_COLUMNS, EXP_COLUMNS, freehand, import_export,
                                  sieve, trimmer)
from harness_score.report import save


def synthetic_export():
    """Generate a toy classification, typing and mock transport example."""
    metadata = {"source": "never-read-this", "sha256": {"hidden-name": "a" * 64},
                "measurement": "toy", "evidence_commit": "1" * 40,
                "plugin_commit": "2" * 40, "pi": "toy"}
    entries, events = [], []
    for i, arm in enumerate(("off", "on")):
        entries.append({
            "cohort": "alpha", "model": "toy", "task": "synthetic-typing",
            "id": "sample-" + arm, "arm": arm, "started": 1, "stop": "stop",
            "strict": i, "pair": 1, "repeat": 1, "order": i + 1, "all_tests": 1,
            "verified": i, "outside_scope": 1 - i, "passed": 2, "tests": 2, "seconds": 0.8,
            "posts": 1, "retries": 0, "tool_calls": 2, "uncached": 5, "cache_read": 1,
            "cache_write": 3, "output": 1, "tokens": 10, "missing_usage": 0,
            "catalog_usd": 0.5, "missing_usd": 0, "sent_note_copies": 0, "json_bytes": 55,
            "sent_bytes": 55, "active_seconds": None,
        })
    for i, arm in enumerate(("native", "sieve")):
        for size in ("small", "large"):
            events.append({
                "event": "synthetic-turn", "length": size, "model": "toy", "arm": arm,
                "status": "completed", "finalCorrect": True, "success": i == 0,
                "usageComplete": True, "jevCorrect": None if not i else False, "elapsedMs": 10,
                "mainRequests": 1, "input": 6, "cacheRead": 2, "output": 3, "totalTokens": 11,
                "jevRequests": i, "jevInput": 7 if i and size == "large" else None,
                "jevOutput": 2 if i and size == "large" else None,
            })
    transfers = {
        "measurement": "toy", "source_009": "never-read-this", "source_010": "never-read-this",
        "sha256": metadata["sha256"],
        "EXP_009": {"pi": "toy", "plugin": "toy", "repeats": 2, "columns": EXP_COLUMNS,
                    "rows": [["dummy", 2, 3, 5, 2, 4]]},
        "EXP_010": {"configurations": 1, "requests": 2, "selected_paths_only": [
            {"version": "toy", "path": "choice", "passed": 1, "tested": 2}]},
        "cache_scenarios": {"source": "never-read-this", "pi": "toy", "plugin": "toy",
                            "requests_per_replay": 2, "columns": CACHE_COLUMNS,
                            "rows": [["cold", "unloaded", 2, 2, 200, 1],
                                     ["cold", "default", 2, 2, 150, 1],
                                     ["simulated warm", "unloaded", 2, 2, 200, 1],
                                     ["simulated warm", "default", 2, 2, 250, 1]]},
    }
    return {"title": "toy", "as_of": "synthetic", "scope": "test",
            "freehand": {**metadata, "assignments": entries},
            "sieve": {**metadata, "attempts": events}, "trimmer": transfers}


class HistoricalTests(unittest.TestCase):
    """Verify the descriptive adapter without any local historical data."""

    def test_descriptive(self):
        """Check aggregate sums, non-endorsement, auxiliary coverage and redaction."""
        with tempfile.TemporaryDirectory(dir=".") as workspace:
            root = Path(workspace)
            path = root / "toy.json"
            write(path, synthetic_export())
            self.assertRaises(Invalid, import_export, path, "0" * 64)
            fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
            result = import_export(path, fingerprint, draws=5, cold_share=0.6)
            save(root, result)
            document = read(root / "report.json")
            text = (root / "report.json").read_text()
            for label in ("never-read-this", "hidden-name", "synthetic-typing", "synthetic-turn"):
                self.assertNotIn(label, text)
            free = document["freehand"]["panels"][0]["analysis"]
            self.assertEqual(free["arms"]["on"]["resources"]["tokens"]["total"], 10)
            self.assertIsNone(free["arms"]["off"]["resources"]["tokens"]["per_acceptance"])
            self.assertEqual(free["comparisons"]["on"]["decision"]["action"], "no_recommendation")
            classification = document["sieve"]["panels"][0]["analysis"]
            self.assertEqual(classification["clusters"], 1)
            self.assertEqual(classification["effects"]["sieve"]["quality_pp"], -100)
            self.assertEqual(classification["effects"]["sieve"]["functional_pp"], 0)
            resources = classification["arms"]["sieve"]["resources"]
            self.assertEqual(resources["auxiliary_tokens"]["known"], 1)
            self.assertIsNone(resources["reported_tokens"]["total"])
            self.assertEqual(resources["primary_tokens"]["total"], 22)
            self.assertAlmostEqual(document["trimmer"]["cache_scenarios"]["weighted_delta_json_bytes"], -10)
            self.assertEqual(len((root / "attempts.jsonl").read_text().splitlines()), 6)

    def test_historical_invalid(self):
        """Reject inconsistent usage, controller pairings and unsupported transport shapes."""
        toy = synthetic_export()
        first = toy["freehand"]["assignments"][0]
        for name, value in (("pair", 2), ("repeat", 2), ("tokens", 11), ("order", 2),
                            ("seconds", -1), ("strict", True)):
            old = first[name]
            first[name] = value
            self.assertRaises(Invalid, freehand, toy["freehand"], 3, 1)
            first[name] = old
        toy["sieve"]["attempts"].pop()
        self.assertRaises(Invalid, sieve, toy["sieve"], 3, 1)
        toy["trimmer"]["cache_scenarios"]["rows"].pop()
        self.assertRaises(Invalid, trimmer, toy["trimmer"], 0.5)
