"""Independent controls for strict, simultaneous TF versus base, T and F decisions."""

import unittest
from copy import deepcopy

from harness_score.core import Invalid, digest
from harness_score.fixtures import fixture
from harness_score.inference import interval, joint_decision
from harness_score.ledger import check_receipts
from harness_score.report import markdown, score
from harness_score.study import freeze
from harness_score.usage import OPERATING, summarize


class CombinationTests(unittest.TestCase):
    """Test operating coverage, paired resampling and all three mandatory comparisons."""

    def setUp(self):
        """Set up an explicitly hypothetical, otherwise eligible set of simultaneous bounds."""
        self.plan = {"factorial": {"T": "T", "F": "F", "TF": "TF", "FT": "FT"}, "base": "P",
                     "stage": "held-out", "synthetic": False, "draws": 100000,
                     "policy": {"primary": OPERATING, "family": ["TF"], "guardrails": {},
                                "min_clusters": 40, "min_discordant": 8, "margin_pp": 5,
                                "minimum_saving": 0.1, "confidence": 0.95,
                                "axes": {"quality": "max", OPERATING: "min"},
                                "joint_tf": {"candidate": "TF", "planned_power": 0.84,
                                             "power_sha256": digest("power"),
                                             "protocol_sha256": digest("protocol"),
                                             "operating_boundary_sha256": digest("boundary")}}}
        self.arms = {arm: {"planned": 60, "complete_rosters": 60, "critical_slots": [],
                           "unknown_safety": 0, "point": {"quality": 0.8, OPERATING: 1}}
                     for arm in ("P", "T", "F", "TF", "FT")}
        self.checks = {}
        common = {"valid": 100000, "undefined": 0, "tail": 0.05 / 6}
        for name, lower, upper in (("base", -3, 0.78), ("T", -4, 0.89), ("F", -2, 0.87)):
            self.checks["TF:" + name] = {
                "pairs": {"comparable": True, "discordant_clusters": 10, "protected_losses": []},
                "simultaneous": {"quality_pp": {**common, "lower": lower, "upper": 1},
                                 OPERATING: {**common, "lower": 0.5, "upper": upper}}}

    def assess(self):
        """Apply only the pure gate to the supplied hypothetical endpoint bounds."""
        return joint_decision(self.plan, self.checks, self.arms, [30, 30], True, calibrated=True)

    def test_joint_rule(self):
        """Require three simultaneous benefits and decline reverse or universal claims."""
        result = self.assess()
        self.assertEqual(result["endpoints"], 6)
        self.assertAlmostEqual(interval([1, 2], 2, 0.95, 6, one_sided=True)["tail"], 0.05 / 6)
        self.assertEqual(result["action"], "eligible_in_tested_block")
        self.assertFalse(result["universal_default"])
        self.assertIsNone(result["ft_equivalence"])
        diagnostic = joint_decision(self.plan, self.checks, self.arms, [30, 30], True)
        self.assertIn("uncalibrated_percentile_bootstrap", diagnostic["reasons"])
        self.assertEqual(diagnostic["action"], "no_recommendation")
        self.checks["TF:T"]["simultaneous"][OPERATING]["upper"] = 0.93
        self.assertEqual(self.assess()["reasons"], ["not_cleared_against_T"])

    def test_strict_thresholds(self):
        """Reject equality at either limit independently and both together."""
        ci = self.checks["TF:base"]["simultaneous"]
        for lower, upper in ((-5, 0.89), (-4.99, 0.9), (-5, 0.9)):
            ci["quality_pp"]["lower"], ci[OPERATING]["upper"] = lower, upper
            self.assertEqual(self.assess()["action"], "no_recommendation")

    def test_joint_vetoes(self):
        """Keep insufficient planning, safety, cost coverage or evidence from clearing TF."""
        policy = self.plan["policy"]
        for obj, key, bad in ((self.plan, "stage", "diagnostic"), (self.plan, "draws", 10000),
                              (self.plan, "synthetic", True), (policy, "family", ["FT"]),
                              (policy, "minimum_saving", None), (policy, "margin_pp", None),
                              (policy["joint_tf"], "planned_power", 0.79),
                              (policy["joint_tf"], "power_sha256", None),
                              (policy["joint_tf"], "operating_boundary_sha256", None),
                              (policy["joint_tf"], "protocol_sha256", None),
                              (self.arms["F"], "complete_rosters", 59),
                              (self.arms["TF"], "critical_slots", ["violation"]),
                              (self.checks["TF:T"]["pairs"], "protected_losses", ["lost"]),
                              (self.checks["TF:F"]["pairs"], "comparable", False),
                              (self.checks["TF:base"]["simultaneous"][OPERATING], "undefined", 1)):
            previous, obj[key] = obj[key], bad
            self.assertEqual(self.assess()["action"], "no_recommendation", key)
            obj[key] = previous
        self.assertEqual(joint_decision(self.plan, self.checks, self.arms, [30, 30], False)["action"],
                         "no_recommendation")

    def test_cost_boundary(self):
        """Include only complete invoices and separately attested nonmodel deployment charges."""
        envelope, receipts, *_ = fixture("pi", 5)
        raw = deepcopy(receipts[0]["usage"])
        totals = summarize(raw, set())
        self.assertAlmostEqual(totals[OPERATING], totals["billed_usd"] + raw["operating"]["nonmodel_usd"])
        for obj, key, bad in ((raw["models"][1], "billed_usd", None),
                              (raw["operating"], "nonmodel_usd", None),
                              (raw["operating"], "complete", False), (raw, "roster_complete", False)):
            previous, obj[key] = obj[key], bad
            self.assertIsNone(summarize(raw, set())[OPERATING])
            obj[key] = previous
        raw["operating"]["id"] = raw["models"][0]["id"]
        self.assertRaises(Invalid, summarize, raw, set())
        receipts[0]["usage"]["operating"]["boundary_sha256"] = digest("different")
        self.assertRaises(Invalid, check_receipts, envelope, receipts)
        draft = deepcopy(envelope["plan"])
        draft["policy"]["joint_tf"]["candidate"] = "FT"
        self.assertRaises(Invalid, freeze, draft)

    def test_cross_pairs(self):
        """Carry every matched assignment through both orders in the same cluster draws."""
        envelope, receipts, oracle, artifacts, verdicts = fixture("pi", 29)
        result = score(envelope, receipts, verdicts, oracle=oracle, artifacts=artifacts)
        analysis = result["analysis"]
        block = analysis["combination"]
        self.assertEqual(block["joint_tf"]["action"], "no_recommendation")
        self.assertIn("Joint TF action", markdown(result))
        expected = {"TF:base": 37.5, "TF:T": 25, "TF:F": 12.5,
                    "FT:base": 18.75, "FT:T": 6.25, "FT:F": -6.25}
        for name, delta in expected.items():
            check = block["checks"][name]
            self.assertEqual(check["quality_and_cost_ratios"]["quality_pp"], delta)
            self.assertEqual(sum(check["pairs"]["counts"]["strict"].values()), 16)
            self.assertEqual(analysis["intervals"]["combination"][name]["quality_pp"]["valid"], 29)
            self.assertEqual("simultaneous" in check, name.startswith("TF:"))
        for row in receipts:
            if row["arm"] == "T":
                row["usage"]["operating"] = None
        from harness_score.grader import grade
        result = score(envelope, receipts, grade(envelope, receipts, oracle, artifacts),
                       oracle=oracle, artifacts=artifacts)
        checks = result["analysis"]["combination"]["checks"]
        self.assertEqual(checks["TF:T"]["simultaneous"][OPERATING]["undefined"], 29)
        self.assertEqual(checks["TF:T"]["quality_and_cost_ratios"]["quality_pp"], 25)
