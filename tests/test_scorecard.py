"""Checks for panel-relative scores and comparable spending."""

import json
import unittest

from harness_score.core import digest
from harness_score.fixtures import fixture
from harness_score.inference import frontier
from harness_score.report import score
from harness_score.scorecard import cost_detail, pareto_scores, render_html, scorecard


class ScorecardTests(unittest.TestCase):
    """Keep the descriptive panel independent of the adoption rule."""

    def test_ties_and_tradeoffs(self):
        """Count every dominating peer once and withhold incomplete panels."""
        points = {name: {"quality": q, "tokens": cost} for name, q, cost in (
            ("a", 1, 6), ("b", 1, 6), ("c", .9, 3), ("d", .9, 5), ("e", .8, 7))}
        axes = {"quality": "max", "tokens": "min"}
        self.assertEqual(pareto_scores(frontier(points, axes), points),
                         {"a": 100, "b": 100, "c": 100, "d": 75, "e": 0})
        points["b"]["tokens"] = None
        self.assertEqual(pareto_scores(frontier(points, axes), points), dict.fromkeys(points))

    def test_failure_cost_and_shared_passes(self):
        """Include failed work in the primary cost and keep matched savings separate."""
        plan, receipts, oracle, states, verdicts = fixture("pi", 7)
        result = score(plan, receipts, verdicts, oracle=oracle, artifacts=states)
        before = digest(result)
        card = scorecard(result)
        self.assertEqual(before, card["report_sha256"])
        self.assertEqual(before, digest(result))
        base, candidate = (card["arms"][key] for key in ("base", "F"))
        self.assertEqual(candidate["score"], 100)
        self.assertEqual(candidate["decision"]["action"], "no_recommendation")
        self.assertEqual(base["costs"]["tokens"]["by_outcome"],
                         {"passed": 848, "failed": 840, "unresolved": 0})
        cost = candidate["costs"]["tokens"]
        self.assertEqual(cost["per_pass"], 1368 / 12)
        self.assertAlmostEqual(cost["saving"], 1 - 114 / 211)
        shared = cost["shared_passes"]
        self.assertEqual(shared["count"], 8)
        self.assertAlmostEqual(shared["saving"], 1 - 86 / 106)
        self.assertAlmostEqual(candidate["costs"]["operating_usd"]["total"], 1368 / 9000 + 16 * .0001)
        self.assertAlmostEqual(candidate["costs"]["billed_usd"]["total"], 1368 / 9000)
        self.assertAlmostEqual(candidate["costs"]["estimate_usd"]["total"], 1368 / 10000)

    def test_undefined_costs(self):
        """Do not drop unpriced pairs or divide by a zero baseline."""
        arm = {"resources": {"tokens": {"known": 1, "total": None, "observed_subtotal": 4}},
               "point": {"tokens": None, "assigned:tokens": None}}
        free, paid, unknown = ({"strict": True, "resources": {"tokens": n}} for n in (0, 4, None))
        for shared in ([], [(free, paid)], [(paid, paid), (paid, unknown)]):
            detail = cost_detail("tokens", arm, [paid, unknown], shared)
            self.assertIsNone(detail["by_outcome"]["passed"])
            self.assertIsNone(detail["shared_passes"]["saving"])
            self.assertEqual(detail["shared_passes"]["count"], len(shared))
        self.assertIsNone(detail["shared_passes"]["candidate_mean"])

    def test_regressions(self):
        """Preserve paired task outcomes when every candidate makes a trade-off."""
        plan, receipts, oracle, states, verdicts = fixture("configured", 5)
        card = scorecard(score(plan, receipts, verdicts, oracle=oracle, artifacts=states))
        self.assertEqual({a["score"] for a in card["arms"].values()}, {100})
        candidate = card["arms"]["Codex"]
        self.assertIsNone(candidate["costs"]["operating_usd"]["total"])
        self.assertIsNone(candidate["costs"]["operating_usd"]["shared_passes"]["saving"])
        base = {t["pair"]: t for t in card["arms"][card["base"]]["tasks"]}
        losses = [t for t in candidate["tasks"] if base[t["pair"]]["strict"] and not t["strict"]]
        self.assertEqual(len(losses), candidate["outcomes"]["A_only"])
        self.assertEqual(len(losses), 3)
        self.assertTrue(all(t["costs"]["billed_usd"] > 0 for t in losses))

    def test_inert_data(self):
        """Round-trip input containing an HTML closing tag without executing it."""
        payload = {"study": "</script><script>alert(1)</script>"}
        html = render_html(payload)
        self.assertNotIn(payload["study"], html)
        embedded = html.split('id="data">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(embedded), payload)
        self.assertNotIn("<script src", html)
