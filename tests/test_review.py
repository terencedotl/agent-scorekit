"""Reproducible post-cutoff review without launches, unearned exposure claims or regrading."""

import hashlib
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from examples.review import evidence, generate, handoff
from harness_score.core import Invalid, digest, read, write
from harness_score.report import score
from harness_score.review import review


class ReviewTests(unittest.TestCase):
    """Verify retained spend, independent invocation timing, and sealed report bindings."""

    def setUp(self):
        """Use invented receipt observations and a clean temporary evidence directory."""
        self.data = evidence()
        temp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def analyze(self, data):
        """Seal this exact synthetic observation set before reviewing it."""
        verdicts, seal = handoff(*data)
        plan, receipts, oracle, states = data
        return score(plan, receipts, verdicts, oracle=oracle, artifacts=states, pin=plan["sha256"],
                     audit_pin=seal["audit_sha256"], seal=seal, seal_pin=digest(seal))

    def test_contamination(self):
        """Exclude a pair on pre-cutoff visibility alone and retain both grades and spend."""
        clean = self.analyze(self.data)
        self.assertTrue(clean["isolation"]["complete"])
        prior = clean["analysis"]["arms"]["TF"]["resources"]["operating_usd"]["total"]
        for kind in ("metadata", "reference", "review_skill", "intervention"):
            data = deepcopy(self.data)
            row = next(r for r in data[1] if r["arm"] == "TF")
            record = row["isolation"]
            record["exposures"].append({"kind": kind, "at_ms": record["started_ms"], "invoked": False,
                                        "source_sha256": digest(kind)})
            result = self.analyze(data)
            self.assertEqual(result["isolation"]["counts"]["contaminated"], 1)
            self.assertEqual(len(result["attempts"]), len(clean["attempts"]))
            comparison = result["analysis"]["comparisons"]["TF"]
            self.assertEqual(comparison["excluded"], [row["pair"]])
            self.assertEqual(comparison["clean_pairs"], 15)
            self.assertFalse(comparison["clean_comparable"])
            self.assertEqual(comparison["decision"]["action"], "no_recommendation")
            self.assertEqual(result["analysis"]["arms"]["TF"]["resources"]["operating_usd"]["total"], prior)
            self.assertIsNone(result["analysis"]["effects"]["TF"]["quality_pp"])
            self.assertEqual([r["strict"] for r in result["attempts"]], [r["strict"] for r in clean["attempts"]])

    def test_historical(self):
        """Refuse to certify historical rows, late probes or missing human measurements."""
        for row in self.data[1]:
            row.pop("isolation")
        report = self.analyze(self.data)
        self.assertEqual(report["isolation"]["counts"]["unknown"], len(self.data[1]))
        self.assertEqual(report["analysis"]["comparisons"]["TF"]["clean_pairs"], 0)
        self.assertEqual(report["analysis"]["effects"]["TF"]["quality_pp"], 37.5)
        self.assertIsNone(report["analysis"]["frontier"]["eligible"])

    def test_time_and_grants(self):
        """Do not inherit consent, move a late approval or repair a historical run by preflight."""
        row = next(r for r in self.data[1] if r["arm"] == "F")
        record = row["isolation"]
        for field, value, state in (("grant", "inherited", "contaminated"),
                                    ("grant_ms", record["settled_ms"], "contaminated"),
                                    ("grant_ms", None, "unknown")):
            old = record[field]
            record[field] = value
            self.assertEqual(self.analyze(self.data)["isolation"]["counts"][state], 1)
            record[field] = old
        late = next(r["isolation"] for r in self.data[1] if r["arm"] == "base")
        late["checked_ms"] = late["settled_ms"]
        self.assertEqual(self.analyze(self.data)["isolation"]["counts"]["unknown"], 1)
        late["checked_ms"] = 11000
        self.assertRaises(Invalid, self.analyze, self.data)

    def test_digest_and_cutoff(self):
        """Reject cross-run reuse, swapped witnesses and modified seals or input receipts."""
        plan, receipts, oracle, states = self.data
        verdicts, seal = handoff(*self.data)
        for key, value in (("cutoff_ms", 100), ("audit_sha256", digest("elsewhere")),
                           ("plan_sha256", digest("elsewhere")), ("protocol", "other")):
            changed = {**seal, key: value}
            self.assertRaises(Invalid, score, plan, receipts, verdicts, oracle=oracle, artifacts=states,
                              seal=changed, seal_pin=digest(changed))
        self.assertRaises(Invalid, score, plan, receipts, verdicts, oracle=oracle, artifacts=states,
                          seal=seal, seal_pin=digest("invalid"))
        for field in ("session_sha256", "slot", "source_sha256", "observation_sha256"):
            changed = deepcopy(self.data)
            changed[1][1]["isolation"][field] = receipts[0]["isolation"][field]
            self.assertRaises(Invalid, self.analyze, changed)
        receipts[0]["isolation"]["checks"]["review_hidden"] = False
        self.assertRaises(Invalid, score, plan, receipts, verdicts, oracle=oracle, artifacts=states,
                          seal=seal, seal_pin=digest(seal))

    @patch("subprocess.Popen", side_effect=AssertionError("Unexpected launch"))
    @patch("socket.socket", side_effect=AssertionError("Unexpected connection"))
    def test_rereview(self, _socket, _subprocess):
        """Reopen a redacted snapshot twice with disjoint costs and no measured changes."""
        pin, event_pin = generate(self.out)
        snap, events = self.out / "snapshot.json", self.out / "events.json"
        before = {p: p.read_bytes() for p in self.out.iterdir()}
        self.assertTrue(all(word not in before[snap] for word in (b'"goal"', b'"starter"', b'"receipt"', b'"state"')))
        with patch("harness_score.grader.grade", side_effect=AssertionError("Unexpected regrade")):
            for _ in range(2):
                result = review(snap, pin, self.out / "post", events, event_pin)
                self.assertEqual(result["measured"], read(snap)["measurement"])
                self.assertEqual(result["reviewer"]["tokens"], 80)
                self.assertEqual(result["grading"]["usd"], 0.03)
                for k in ("new_launches", "new_target_messages", "added_measured_tokens", "added_operating_usd"):
                    self.assertEqual(result[k], 0)
        self.assertTrue(all(p.read_bytes() == raw for p, raw in before.items()))
        self.assertRaises(Invalid, review, snap, "a" * 64, self.out / "bad")
        self.assertRaises(Invalid, review, snap, pin, self.out / "bad", events, "0" * 64)
        altered = self.out / "other.json"
        for key, value in (("id", "grader-example"), ("at_ms", 10000), ("at_ms", 9000), ("role", "grader")):
            obj = read(events)
            obj["events"][0][key] = value
            write(altered, obj)
            self.assertRaises(Invalid, review, snap, pin, self.out / "bad", altered,
                              hashlib.sha256(altered.read_bytes()).hexdigest())
            altered.unlink()
