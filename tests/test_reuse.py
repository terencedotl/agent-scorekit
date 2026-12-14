"""Independent use and idle-exposure boundary checks."""

import unittest

from harness_score.core import Invalid, digest
from harness_score.reuse import reuse


class ReuseTests(unittest.TestCase):
    """Check same-unit arithmetic and conservative missingness."""

    def setUp(self):
        """Define two measured, independent uses."""
        self.window = {"schema": "reuse/v1", "unit": "estimate_usd", "source_sha256": digest("toy"),
                       "build": 0.1, "upkeep": 0.1, "idle": 0.05, "idle_included": False,
                       "uses": [{"id": f"usage-{i}", "independent": True, "quality_preserved": True,
                                 "reference": 0.3, "candidate": 0.2} for i in range(2)]}

    def test_economics(self):
        """Compute gross savings, net payback and a fixed-window threshold."""
        result = reuse(self.window)
        self.assertEqual(result["gross_saved"], 0.2)
        self.assertEqual(result["net_saved"], -0.05)
        self.assertEqual(result["leverage"], 0.75)
        self.assertEqual(result["break_even_uses"], 3)
        self.assertFalse(result["paid_back"])
        self.window.update(idle=None, idle_included=True)
        self.assertTrue(reuse(self.window)["paid_back"])
        self.assertEqual(reuse(self.window)["break_even_uses"], 2)
        self.window["uses"][0]["candidate"] = 1
        self.assertIsNone(reuse(self.window)["break_even_uses"])

    def test_unpriced(self):
        """Do not infer independent use or missing upkeep, quality or deployment costs."""
        for key in ("build", "upkeep", "idle", "idle_included", "uses"):
            self.assertEqual(reuse({**self.window, key: None})["status"], "unpriced")
        for key in ("independent", "quality_preserved", "candidate", "reference"):
            row = {**self.window["uses"][0], key: None}
            self.assertIsNone(reuse({**self.window, "uses": [row]})["net_saved"])
        self.assertRaises(Invalid, reuse, {**self.window, "idle_included": True})
        self.assertRaises(Invalid, reuse, {**self.window, "uses": self.window["uses"] * 2})
        self.assertRaises(Invalid, reuse, {**self.window, "unit": "mixed"})

    def test_exact_parity(self):
        """Require another acceptance to save anything at exact break-even."""
        self.window.update(build=2, upkeep=0, idle=0)
        report = reuse(self.window)
        self.assertEqual(report["break_even_uses"], 20)
        self.assertEqual(report["first_strict_saving"], 21)
        self.assertEqual(report["net_at_acceptances"]["10"], -1)

    def test_human_clock(self):
        """Keep explicit overlapping attention separate from the wall clock and unknown time."""
        from harness_score.usage import RUN, active_time, summarize
        spans = [[16, 19], [5, 10], [0, 8], [6, 7]]
        raw = {"models": [], "roster_complete": False, "source_sha256": digest("clock"),
               "metrics": {**dict.fromkeys(RUN), "elapsed_seconds": 19}}
        self.assertIsNone(summarize(raw, set())["active_seconds"])
        raw["active_intervals_seconds"] = spans
        self.assertEqual(summarize(raw, set())["active_seconds"], 13)
        raw["metrics"]["active_seconds"] = 19
        self.assertRaises(Invalid, summarize, raw, set())
        for wrong in ([[True, 1]], [[0, 20]], [[2, 1]], [[1]]):
            self.assertRaises(Invalid, active_time, wrong, 19)
