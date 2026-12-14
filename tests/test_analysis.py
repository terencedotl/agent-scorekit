"""Numerical controls for paired analysis, decisions and frontier coverage."""

import unittest
from copy import deepcopy

from harness_score.analysis import analyze, mix, tables
from harness_score.core import Invalid, digest
from harness_score.fixtures import fixture
from harness_score.inference import decision, frontier, interval, pair_metrics, quality_rule
from harness_score.ledger import reconcile


class AnalysisTests(unittest.TestCase):
    """Prove known effects and conservative decision boundaries."""

    @classmethod
    def setUpClass(cls):
        """Prepare one fully matched ordered-plugin experiment."""
        envelope, receipts, oracle, states, verdicts = fixture("pi", 41)
        cls.plan = envelope["plan"]
        cls.rows = reconcile(envelope, receipts, verdicts, oracle=oracle, artifacts=states)
        cls.result = analyze(cls.plan, cls.rows)

    def test_known_contrasts(self):
        """Recover both interactions, main effects and direct order differences."""
        expected = {"T": (12.5, -10), "F": (25, -20), "TF": (37.5, -40),
                    "FT": (18.75, -25), "interaction:TF": (0, -10),
                    "interaction:FT": (-18.75, 5), "order:TF-FT": (18.75, -15),
                    "main:T:TF": (12.5, -15), "main:F:FT": (15.625, -17.5)}
        for name, values in expected.items():
            effect = self.result["effects"][name]
            self.assertEqual((effect["quality_pp"], effect["assigned:tokens"]), values)
            self.assertEqual(self.result["intervals"]["effects"][name]["quality_pp"]["valid"], 41)
        paired = self.result["comparisons"]["TF"]
        self.assertEqual(paired["counts"]["strict"],
                         {"both": 8, "A_only": 0, "B_only": 6, "neither": 2, "unknown": 0})
        self.assertEqual(sum(x["contribution_pp"] for x in paired["per_cluster"].values()), 37.5)
        self.assertEqual(paired["decision"]["action"], "no_recommendation")
        self.assertEqual(self.result["inference"]["bonferroni_tests"], 21)

    def test_accounting(self):
        """Keep failed work, auxiliary and shared charges in both numerator totals."""
        base = self.result["arms"]["base"]
        expected = 16 * (100 + 5) + 8
        self.assertEqual(base["resources"]["tokens"]["total"], expected)
        self.assertEqual(base["complete_rosters"], 16)
        helper = base["by_model"]["helper"]
        self.assertEqual(helper["shared"]["charges"], 1)
        self.assertEqual(helper["auxiliary"]["measurements"]["tokens"]["observed_subtotal"], 80)
        contributions = self.result["comparisons"]["TF"]["per_cluster"]
        self.assertEqual(sum(v["assigned_delta"]["tokens"] for v in contributions.values()), -40)
        self.assertEqual(base["resources"]["tokens"]["per_acceptance"], expected / 8)
        self.assertAlmostEqual(self.result["ratios"]["TF"]["index:tokens"],
                               100 * (expected / 8) / ((16 * 65 + 8) / 14))
        self.assertIsNone(pair_metrics({"x": 0}, {"x": 1}, ["x"])["index:x"])
        self.assertIsNone(pair_metrics({"x": 1}, {"x": None}, ["x"])["saving:x"])

    def test_weighted_clusters(self):
        """Preserve fixed strata, leave out whole clusters and retain matched variants."""
        self.assertEqual(mix({"a": ["a", "b"], "b": ["c"]}, {"a": 0.8, "b": 0.2}),
                         [0.4, 0.4, 0.2])
        self.assertEqual(mix({"a": ["a", "b"], "b": ["c"]}, {"a": 0.8, "b": 0.2}, omit="b"),
                         [0.8, 0, 0.2])
        self.assertEqual(len(self.result["sensitivity"]), 5)
        self.assertEqual(self.result["clusters"], 4)
        self.assertEqual(digest(analyze(self.plan, self.rows)), digest(self.result))
        self.assertRaises(Invalid, tables, self.plan, self.rows[:-1])
        rows = deepcopy(self.rows)
        rows[0]["variant"] = "other"
        self.assertRaises(Invalid, tables, self.plan, rows)

    def test_incomplete(self):
        """Prevent partial frontier promotion or cherry-picking a complete-case subset."""
        rows = deepcopy(self.rows)
        next(r for r in rows if r["arm"] == "T")["issues"] = ["wrong_transport"]
        next(r for r in rows if r["arm"] == "F")["resources"]["tokens"] = None
        result = analyze(self.plan, rows)
        self.assertIsNone(result["frontier"]["members"])
        self.assertEqual(result["frontier"]["stability"]["undefined"], 41)
        self.assertIsNone(result["effects"]["interaction:TF"]["quality_pp"])
        self.assertIsNone(result["effects"]["interaction:FT"]["tokens"])
        self.assertEqual(result["effects"]["order:TF-FT"]["quality_pp"], 18.75)
        self.assertEqual(result["arms"]["F"]["resources"]["tokens"]["known"], 15)
        self.assertIsNone(result["arms"]["F"]["resources"]["tokens"]["total"])
        self.assertEqual(result["intervals"]["ratios"]["F"]["index:tokens"]["undefined"], 41)
        self.assertEqual(result["comparisons"]["T"]["counts"]["strict"]["unknown"], 1)
        self.assertIsNone(result["comparisons"]["T"]["possible_delta_pp"])
        self.assertEqual(result["frontier"]["partial"]["incomparable"], ["F", "T"])

    def test_zero_and_sparse(self):
        """Suppress no-success ratios and count bootstrap draws without a denominator."""
        rows = deepcopy(self.rows)
        for row in rows:
            if row["arm"] == "T":
                row["strict"] = False
            if row["arm"] == "F":
                row["strict"] = row["cluster"] == "toy0"
        result = analyze(self.plan, rows)
        self.assertIsNone(result["arms"]["T"]["point"]["tokens"])
        self.assertIsNone(result["ratios"]["T"]["index:tokens"])
        ci = result["intervals"]["ratios"]["F"]["index:tokens"]
        self.assertGreater(ci["undefined"], 0)
        self.assertGreater(ci["valid"], 0)

    def test_direction_and_ties(self):
        """Name exact ties, incomparable alternatives and objective witnesses."""
        points = {"a": {"q": 1, "c": 2}, "b": {"q": 1, "c": 2},
                  "c": {"q": 1, "c": 3}, "d": {"q": 0.9, "c": 1}}
        axes = {"q": "max", "c": "min"}
        result = frontier(points, axes)
        self.assertEqual(result["members"], ["a", "b", "d"])
        self.assertEqual(result["ties"], [["a", "b"]])
        self.assertEqual(result["dominated"]["c"][0], {"by": "a", "better_on": ["c"]})
        points["d"]["c"] = None
        self.assertIsNone(frontier(points, axes)["members"])
        stability = self.result["frontier"]["stability"]
        self.assertEqual(stability["valid"] + stability["undefined"], 41)
        self.assertTrue(all(sum(p["counts"].values()) == 41 for p in stability["relations"]))

    def test_quality_boundary(self):
        """Treat either boundary touching the margin as inconclusive under the study protocol."""
        for lo, hi, margin, answer in [(-5, 0, 5, "inconclusive"), (-8, -5, 5, "inconclusive"),
                                       (-8, -5.001, 5, "loss"),
                                       (-4.99, 0, 5, "noninferior"), (1, 2, None, "insufficient"),
                                       (None, 0, 5, "insufficient")]:
            self.assertEqual(quality_rule(lo, hi, margin), answer)
        ci = interval([0, 1, 2, 3, 4], 7, 0.8)
        self.assertAlmostEqual(ci["lower"], 0.4)
        self.assertAlmostEqual(ci["upper"], 3.6)
        self.assertEqual(ci["undefined"], 2)
        self.assertLess(interval([0, 1, 2], 3, 0.95, 4)["lower"],
                        interval([0, 1, 2], 3, 0.95)["lower"])

    def test_partial_frontier(self):
        """Show measured ties and witnesses separately from the unavailable full set."""
        points = {"X": {"q": 0.8, "c": 2}, "Y": {"q": 0.8, "c": 2},
                  "W": {"q": 0.7, "c": 3}, "Z": {"q": 0.9, "c": None}}
        result = frontier(points, {"q": "max", "c": "min"})
        self.assertIsNone(result["members"])
        self.assertFalse(result["complete"])
        partial = result["partial"]
        self.assertEqual(partial["members"], ["X", "Y"])
        self.assertEqual(partial["ties"], [["X", "Y"]])
        self.assertEqual(partial["incomparable"], ["Z"])
        self.assertEqual([w["by"] for w in partial["dominated"]["W"]], ["X", "Y"])

    def test_decision(self):
        """Exercise success and each material veto on an otherwise eligible comparison."""
        plan = deepcopy(self.plan)
        plan.update(synthetic=False, stage="held-out")
        arms = deepcopy(self.result["arms"])
        paired = deepcopy(self.result["comparisons"]["T"])
        paired["discordant_clusters"] = 10
        ci = {"valid": 10000, "undefined": 0, "lower": 0.11, "upper": 0.2, "tail": 0.01}
        bounds = {k: dict(ci) for k in ("tokens", "quality_pp", "elapsed_seconds")}
        args = (plan, "T", paired, bounds, arms, [25, 25], True, False)
        self.assertEqual(decision(*args)["action"], "eligible")
        self.assertEqual(decision(plan, "TF", *args[2:])["action"], "no_recommendation")
        self.assertEqual(decision(plan, "FT", *args[2:])["action"], "no_recommendation")
        for obj, key, value in [
            (plan, "synthetic", True), (plan["policy"], "margin_pp", None),
            (plan["policy"], "minimum_saving", 0.25), (paired, "discordant_clusters", 0),
            (paired, "comparable", False), (bounds["quality_pp"], "lower", 0.2),
            (bounds["tokens"], "undefined", 1), (arms["T"], "unknown_safety", 1), (arms["T"], "complete_rosters", 15),
            (bounds["elapsed_seconds"], "lower", -0.11), (plan["policy"], "family", [])]:
            before = obj[key]
            obj[key] = value
            self.assertEqual(decision(*args)["action"], "no_recommendation")
            obj[key] = before
        paired["protected_losses"] = ["p"]
        self.assertEqual(decision(*args)["action"], "blocked")
        paired["protected_losses"] = []
        arms["T"]["critical_slots"] = ["s"]
        self.assertEqual(decision(*args)["action"], "blocked")

    def test_reference_calibration(self):
        """Keep missing price, reference subtotal and independent quality distinct."""
        from examples.calibration import calibration
        result = calibration()
        self.assertEqual(result["reference_rows"], 16)
        self.assertEqual(result["priced_rows"], 15)
        self.assertEqual(result["independent_acceptances"], 8)
        self.assertEqual(result["quality"], 0.5)
        self.assertEqual(result["upstream_reference_subtotal_usd"], 0.3)
        self.assertEqual(result["local_observed_subtotal_usd"], 0.1575)
        self.assertIsNone(result["local_complete_estimate_usd"])
        self.assertIsNone(result["local_index"])
        self.assertIsNone(result["outcome_frontier"])

    def test_missing_outcome_bounds(self):
        """Bound a planned estimand under missing outcomes without fitting a reduced panel."""
        from harness_score.analysis import pairs
        a, b, weights = {}, {}, {}
        for i in range(10):
            weights[i] = 0.1
            common = {"cluster": i, "issues": [], "slot": str(i), "functional": False, "protected": False}
            a[i] = {**common, "strict": i < 8}
            b[i] = {**common, "strict": i < 7 if i < 8 else None}
        paired = pairs(a, b, weights)
        self.assertFalse(paired["comparable"])
        self.assertEqual(paired["possible_delta_pp"], [-10, 10])
        self.assertEqual(paired["counts"]["strict"]["unknown"], 2)

    def test_reverse_exclusion(self):
        """Preserve the forward quartet but suppress the order claim when FT is invalid."""
        for problem in ("unverified_hook_order", "missing_receipt"):
            rows = deepcopy(self.rows)
            row = next(r for r in rows if r["arm"] == "FT")
            row["issues"].append(problem)
            if problem == "missing_receipt":
                row.update(strict=None, status="missing")
            report = analyze(self.plan, rows)
            self.assertEqual(report["effects"]["interaction:TF"]["quality_pp"], 0)
            self.assertIsNone(report["effects"]["order:TF-FT"]["quality_pp"])
            self.assertIsNone(report["effects"]["interaction:FT"]["quality_pp"])
            self.assertIsNone(report["frontier"]["members"])
            self.assertIn(row["pair"], report["comparisons"]["FT"]["excluded"])
            self.assertEqual(report["combination"]["joint_tf"]["action"], "no_recommendation")

    def test_eligible_frontier(self):
        """Keep a raw leader visible while withholding eligibility after a critical incident."""
        from harness_score.inference import frontier_views
        axes = {"quality": "max", "operating_usd": "min", "elapsed_seconds": "min"}
        points = {"a": dict(zip(axes, (0.9, 4, 8), strict=True)), "b": dict(zip(axes, (0.8, 6, 9), strict=True))}
        arms = {"a": {"critical_slots": ["bad"], "unknown_safety": 0},
                "b": {"critical_slots": [], "unknown_safety": 0}}
        self.assertEqual(frontier(points, axes)["members"], ["a"])
        result = frontier_views(points, axes, arms, {}, qualified=True)
        self.assertIn("critical_violation", result["excluded"]["a"])
        self.assertEqual(result["eligible"]["members"], ["b"])
        points["a"]["operating_usd"] = None
        result = frontier_views(points, axes, arms, {}, qualified=True)
        self.assertIsNone(result["eligible"])
        self.assertEqual(len(result["projections"]), 3)
        visible = [p for p in result["projections"] if p["complete"]]
        self.assertEqual([p["members"] for p in visible], [["a"]])
