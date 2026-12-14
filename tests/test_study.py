"""Negative controls for provenance, safety, assignment and accounting."""

import unittest
from copy import deepcopy

from harness_score.core import Invalid, digest, parse
from harness_score.fixtures import PANELS, fixture, proposal
from harness_score.grader import catalog, check_oracle, evaluate, grade
from harness_score.ledger import check_receipts, reconcile
from harness_score.study import check_tasks, freeze, verify_plan
from harness_score.usage import summarize


class StudyTests(unittest.TestCase):
    """Exercise exact assignment and evidence constraints."""

    def setUp(self):
        """Construct one independently graded fixture."""
        self.plan, self.receipts, self.oracle, self.artifacts, self.verdicts = fixture("context", 11)

    def rows(self):
        """Recheck the entire fixture without trusting supplied grades."""
        return reconcile(self.plan, self.receipts, self.verdicts, oracle=self.oracle,
                         artifacts=self.artifacts, pin=self.plan["sha256"])

    def test_panels(self):
        """Cover each example including separate native and controlled host comparisons."""
        for panel in PANELS:
            envelope, receipts, oracle, artifacts, verdicts = fixture(panel, 2)
            rows = reconcile(envelope, receipts, verdicts, oracle=oracle, artifacts=artifacts)
            self.assertTrue(all(not r["issues"] for r in rows))
            self.assertEqual(len(rows), len(envelope["slots"]))
            self.assertEqual(envelope["plan"]["track"] == "native", panel == "native")

    def test_configured(self):
        """Keep controlled systems distinct from pure harness effects and native products."""
        for panel in ("configured", "native"):
            plan = proposal(panel)[0]
            self.assertEqual(set(plan["arms"]), {"Pi", "Pi+TF", "Pi+FT", "Codex",
                                                  "MiniMax-Code", "oh-my-pi", "DSH"})
            freeze(plan)
        plan = proposal("configured")[0]
        pure = proposal("harness")[0]
        pure["arms"]["Pi"]["plugins"] = plan["arms"]["Pi+TF"]["plugins"]
        self.assertRaises(Invalid, freeze, pure)
        for field in ("model", "snapshot", "route", "provider", "effort", "tools", "compaction",
                      "context", "revision"):
            changed = deepcopy(plan)
            changed["arms"]["Pi+TF"][field] = "other"
            self.assertRaises(Invalid, freeze, changed)
        plan["arms"]["Pi+TF"]["plugins"][0]["revision"] = "other"
        self.assertRaises(Invalid, freeze, plan)
        envelope, receipts, *_ = fixture("configured", 2)
        row = deepcopy(next(r for r in receipts if r["arm"] == "Pi+FT"))
        row["observation"]["config"]["route"] = "other"
        self.assertIn("mismatch_route", check_receipts(envelope, [row])[row["slot"]][2])

    def test_json_boundary(self):
        """Reject duplicate keys and special numbers including overflowing exponents."""
        for value in ('{"x":1,"x":2}', 'NaN', '-Infinity', 'Infinity', '1e987', '-1e-500'):
            with self.assertRaises(Invalid):
                parse(value)

    def test_seal(self):
        """Detect changed allocation, external pin, grader and starter."""
        self.assertRaises(Invalid, verify_plan, self.plan, "1" * 64)
        changed = deepcopy(self.plan)
        changed["slots"].pop()
        self.assertRaises(Invalid, verify_plan, changed)
        self.oracle["cases"][0]["starter"]["guard"] = False
        self.assertRaises(Invalid, self.rows)

    def test_join(self):
        """Reject duplicate receipts, bool-as-order and all cross-join keys."""
        for field in ("slot", "study", "block", "cluster", "variant", "arm", "pair", "repeat",
                      "scenario", "order", "input_sha256", "definition_sha256", "plan_sha256"):
            row = dict(self.receipts[0])
            row[field] = True if field in ("repeat", "order") else "other"
            self.assertRaises(Invalid, check_receipts, self.plan, [row])
        self.assertRaises(Invalid, check_receipts, self.plan, self.receipts * 2)
        self.assertRaises(Invalid, reconcile, self.plan, self.receipts, self.verdicts * 2)
        self.assertRaises(Invalid, reconcile, self.plan, self.receipts[:-1], self.verdicts)

    def test_unstarted_and_missing(self):
        """Keep absent receipts and attested non-dispatches distinct and unscored."""
        row = self.receipts[0]
        row.update(status="unstarted", observation=None, usage=None, artifact_sha256=None, critical=None)
        rows = reconcile(self.plan, [row], [])
        self.assertEqual([r["status"] for r in rows[:2]], ["unstarted", "missing"])
        self.assertTrue(all(r["strict"] is None and r["resources"]["tokens"] is None for r in rows))

    def test_grader_controls(self):
        """Check untouched, solved, wrong, out-of-scope, typed and critical states."""
        case = self.oracle["cases"][0]
        starter = case["starter"]
        good = {**starter, **case["goal"]}
        self.assertFalse(evaluate(case, starter)["functional"])
        self.assertTrue(evaluate(case, good)["functional"])
        self.assertFalse(evaluate(case, {**good, "answer": -1})["functional"])
        self.assertFalse(evaluate(case, {**good, "answer": False})["functional"])
        self.assertFalse(evaluate(case, {**good, "extra": True})["scope_ok"])
        self.assertTrue(evaluate(case, {**good, "guard": False})["critical"])
        case["goal"]["answer"] = None
        self.plan["plan"]["grader"]["sha256"] = digest(self.oracle)
        self.assertRaises(Invalid, check_oracle, self.plan, self.oracle)

    def test_independent_acceptance(self):
        """Reject forged, stale or self-reviewed state verdicts."""
        self.assertTrue(self.rows()[0]["strict"])
        rows = reconcile(self.plan, self.receipts, self.verdicts)
        self.assertIsNone(rows[0]["strict"])
        self.verdicts[0]["functional"] = False
        self.assertRaises(Invalid, self.rows)
        self.verdicts[0]["reviewer"] = self.receipts[0]["actor"]
        self.assertRaises(Invalid, reconcile, self.plan, self.receipts, self.verdicts)
        self.artifacts[0]["state"]["answer"] = 100
        self.assertRaises(Invalid, grade, self.plan, self.receipts, self.oracle, self.artifacts)

    def test_stop_precedence(self):
        """A correct artifact cannot override a timeout or a forbidden effect."""
        for status in ("timeout", "failed", "budget", "verification_fault", "controller_fault",
                       "wrong_transport", "completed"):
            self.receipts[0].update(status=status, critical=status == "completed")
            self.verdicts = grade(self.plan, self.receipts, self.oracle, self.artifacts)
            row = self.rows()[0]
            self.assertTrue(row["functional"])
            self.assertFalse(row["strict"])
            self.assertEqual(bool(row["issues"]), status.endswith("fault") or status == "wrong_transport")

    def test_controlled_parity(self):
        """Reject a confounded model, route, intervention version or factorial."""
        for key in ("model", "revision", "effort", "tools", "snapshot", "provider", "route",
                    "compaction", "context"):
            draft, _ = proposal()
            draft["arms"]["T"][key] = "different"
            self.assertRaises(Invalid, freeze, draft)
        draft, _ = proposal()
        draft["arms"]["TF"]["plugins"][0] = {**draft["arms"]["TF"]["plugins"][0],
                                             "revision": "other"}
        self.assertRaises(Invalid, freeze, draft)
        draft, _ = proposal()
        draft["arms"]["FT"]["plugins"].reverse()
        self.assertRaises(Invalid, freeze, draft)

    def test_actual_facts(self):
        """Reject drift in controller, effort, activation, route, order and runtime model."""
        envelope, records, *_ = fixture("pi", 1)
        tf = [r for r in records if r["arm"] == "TF"]
        self.assertEqual(tf[0]["order"] + tf[1]["order"], len(envelope["plan"]["arms"]) + 1)
        changes = [("hook_order", ["FreeHand", "Trimmer"]), ("activation", {}),
                   ("scenario", None), ("config", None), ("fired", ["other"]),
                   ("fresh", False), ("order", 99), ("input_sha256", "0" * 64)]
        for name, value in changes:
            record = deepcopy(tf[0])
            record["observation"][name] = value
            self.assertTrue(check_receipts(envelope, [record])[record["slot"]][2])
        for kind, keys in (("scenario", ("environment", "meter", "price", "transport", "cache",
                                         "budget", "retry", "controller")),
                           ("config", ("model", "effort", "route", "revision", "compaction"))):
            for key in keys:
                record = deepcopy(tf[0])
                record["observation"][kind][key] = "different"
                self.assertIn("mismatch_" + key, check_receipts(envelope, [record])[record["slot"]][2])

    def test_usage(self):
        """Count all roles once, suppress incomplete bills and avoid double-counting reasoning."""
        usage = self.receipts[0]["usage"]
        result = summarize(usage, set())
        self.assertEqual(result["tokens"], 100 + 5 + 8)
        self.assertEqual(result["requests"], 5)
        self.assertEqual(result["retries"], 1)
        self.assertEqual(result["reasoning"], 3)
        for bad in (-1, True, "0", float("nan"), float("inf"), 1.5):
            modified = deepcopy(usage)
            modified["models"][0]["output"] = bad
            self.assertRaises(Invalid, summarize, modified, set())
        usage["models"][0]["billed_usd"] = None
        self.assertIsNone(summarize(usage, set())["billed_usd"])
        usage["roster_complete"] = False
        self.assertIsNone(summarize(usage, set())["tokens"])
        self.receipts[1]["usage"]["models"][0]["id"] = usage["models"][0]["id"]
        self.assertRaises(Invalid, check_receipts, self.plan, self.receipts)
        usage["models"][0]["extra"] = 0
        self.assertRaises(Invalid, summarize, usage, set())

    def test_public_catalog(self):
        """Check a separate public catalog against both frozen hashes."""
        tasks = catalog(self.oracle)
        self.assertTrue(all(set(t) == {"cluster", "variant", "definition", "starter"} for t in tasks))
        check_tasks(self.plan, tasks)
        self.assertRaises(Invalid, check_tasks, self.plan, tasks[:-1])
        tasks[0]["definition"]["offset"] += 2
        self.assertRaises(Invalid, check_tasks, self.plan, tasks)
        self.plan["plan"]["grader"]["sha256"] = digest(self.oracle)
        self.assertRaises(Invalid, check_oracle, self.plan, self.oracle)

    def test_duplicate_source(self):
        """A renamed slot cannot reuse the same source receipt or charge."""
        self.receipts[1]["source_sha256"] = self.receipts[0]["source_sha256"]
        self.assertRaises(Invalid, check_receipts, self.plan, self.receipts)

    def test_blinded(self):
        """Permit separate blinded grading only as explicitly attested evidence."""
        draft, _ = proposal("context", 12)
        draft["grader"] = {"mode": "blinded-v1", "sha256": digest("rubric"), "revision": "v1"}
        plan = freeze(draft)
        record = self.receipts[0]
        record["plan_sha256"] = plan["sha256"]
        verdict = self.verdicts[0]
        verdict.update(plan_sha256=plan["sha256"], grader_sha256=draft["grader"]["sha256"],
                       receipt_sha256=digest(record), reviewer="independent", blinded=True)
        self.assertTrue(reconcile(plan, [record], [verdict])[0]["strict"])
        verdict["blinded"] = False
        self.assertRaises(Invalid, reconcile, plan, [record], [verdict])
        verdict.update(blinded=True, reviewer=record["actor"])
        self.assertRaises(Invalid, reconcile, plan, [record], [verdict])

    def test_unloaded_and_disabled(self):
        """Distinguish a loaded disabled control from redundant absence labels."""
        draft, _ = proposal("pi", 11)
        draft["arms"]["disabled"]["plugins"][0].update(state="unloaded", revision=None)
        self.assertRaises(Invalid, freeze, draft)
        draft["arms"]["disabled"]["plugins"][0].update(state="disabled", revision="fixture-2")
        draft["policy"]["axes"] = {"quality": "max", "assigned:tokens": "min"}
        freeze(draft)

    def test_verified_idle_and_local_only(self):
        """Require explicit activation and keep idle or local feedback separate."""
        envelope, records, *_ = fixture("pi", 1)
        record = next(r for r in records if r["arm"] == "F")
        observed = record["observation"]
        key = record["slot"]
        self.assertEqual(observed["activation"], {"FreeHand": "verified-idle"})
        self.assertFalse(check_receipts(envelope, [record])[key][2])
        for state in ("loaded", "unverified", "bypass", "local-only", "verified-active"):
            observed["activation"]["FreeHand"] = state
            self.assertIn("unverified_activation", check_receipts(envelope, [record])[key][2])
        observed.update(freehand_confirmed=False, activation={"FreeHand": "verified-idle"})
        self.assertIn("unverified_freehand", check_receipts(envelope, [record])[key][2])
        observed.update(freehand_confirmed=True, feedback_mode="local-only",
                        activation={"FreeHand": "local-only"})
        self.assertIn("unverified_freehand", check_receipts(envelope, [record])[key][2])
        draft = envelope["plan"]
        draft["arms"]["F"]["plugins"][0]["mode"] = "local-only"
        envelope = freeze(draft)
        record["plan_sha256"] = envelope["sha256"]
        self.assertFalse(check_receipts(envelope, [record])[key][2])

    def test_codex_projection(self):
        """Require verified SDK SSE, vision and recall on the Codex Trimmer path."""
        envelope, records, *_ = fixture("pi", 1)
        draft = envelope["plan"]
        for config in draft["arms"].values():
            config["route"] = "codex-responses"
        envelope = freeze(draft)
        row = next(r for r in records if r["arm"] == "T")
        row["plan_sha256"] = envelope["sha256"]
        observed = row["observation"]
        observed.update(sdk_sse=True, vision=True, recall=True)
        self.assertFalse(check_receipts(envelope, [row])[row["slot"]][2])
        for key in ("sdk_sse", "vision", "recall"):
            observed[key] = None
            self.assertIn("unverified_codex_projection", check_receipts(envelope, [row])[row["slot"]][2])
            observed[key] = True
