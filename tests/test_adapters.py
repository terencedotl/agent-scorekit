"""Synthetic runner projections, independent sidecars and adverse combinations."""

import unittest

from harness_score.adapters import adapt
from harness_score.core import Invalid, digest
from examples.receipts import runner_files
from harness_score.grader import grade
from harness_score.ledger import reconcile


class AdapterTests(unittest.TestCase):
    """Validate both upstream subsets through the same planned-slot workflow."""

    def test_g_harness(self):
        """Retain ambiguous input and reservations without using them as bills."""
        envelope, mapping, records, manifest, oracle, states = runner_files("g-harness")
        first, second = records[:2]
        first.update(consent_violation=True)
        second.update(usage=None, cap_stop=True)
        for entry, record in zip(mapping["entries"], records, strict=True):
            entry["result_sha256"] = digest(record)
        receipts, diagnostics = adapt("g-harness", envelope, mapping, records, manifest)
        verdicts = grade(envelope, receipts, oracle, states)
        rows = reconcile(envelope, receipts, verdicts, oracle=oracle, artifacts=states)
        self.assertTrue(rows[0]["critical"])
        self.assertFalse(rows[0]["strict"])
        self.assertEqual(rows[1]["status"], "budget")
        self.assertIsNone(rows[1]["resources"]["requests"])
        measurements = rows[0]["resources"]
        self.assertEqual(measurements["elapsed_seconds"], 1.5)
        self.assertEqual(measurements["estimate_usd"], 0.04)
        self.assertIsNone(measurements["billed_usd"])
        self.assertEqual(measurements["tokens"], 14)
        self.assertEqual(diagnostics[0]["usage"]["usd_reserved"], 9.9)
        self.assertTrue(any(not r["strict"] for r in rows[2:]))
        self.assertTrue(all(d["grade"] == "pass" for d in diagnostics))

    def test_harbor(self):
        """Check inclusive input, missing reward, exception handling and step suppression."""
        envelope, mapping, records, _, oracle, states = runner_files("harbor")
        records[0]["verifier_result"] = None
        records[1]["step_results"] = [{}, {}]
        records[2]["exception_info"] = {"exception_type": "VerifierError"}
        records[3]["exception_info"] = {"exception_type": "AgentTimeoutError"}
        records[4]["agent_result"] = None
        for entry, record in zip(mapping["entries"], records, strict=True):
            entry["result_sha256"] = digest(record)
        receipts, diagnostics = adapt("harbor", envelope, mapping, records)
        verdicts = grade(envelope, receipts, oracle, states)
        rows = reconcile(envelope, receipts, verdicts, oracle=oracle, artifacts=states)
        self.assertEqual(rows[0]["resources"]["tokens"], 105)
        self.assertEqual(rows[0]["resources"]["cache_read"], 70)
        self.assertIsNone(rows[0]["resources"]["billed_usd"])
        self.assertIsNone(diagnostics[0]["rewards"])
        self.assertTrue(diagnostics[1]["multistep_suppressed"])
        self.assertIsNone(rows[1]["resources"]["tokens"])
        self.assertIsNone(rows[1]["resources"]["estimate_usd"])
        self.assertEqual(rows[2]["status"], "verification_fault")
        self.assertEqual(rows[3]["status"], "timeout")
        self.assertIsNone(rows[4]["resources"]["tokens"])

    def test_no_inferred_evidence(self):
        """Keep missing assignments, configuration and verdicts explicit."""
        for kind in ("g-harness", "harbor"):
            envelope, mapping, records, manifest, *_ = runner_files(kind)
            mapping["entries"][0]["evidence"] = None
            mapping["entries"][-1].update(evidence=None, result_sha256=None)
            mapping["entries"][-1].pop("sidecars", None)
            receipts, _ = adapt(kind, envelope, mapping, records[:-1], manifest)
            rows = reconcile(envelope, receipts, [])
            self.assertIn("missing_observation", rows[0]["issues"])
            self.assertIn("missing_verdict", rows[0]["issues"])
            self.assertIsNone(rows[0]["strict"])
            self.assertEqual(rows[-1]["status"], "missing")

    def test_unsupported_and_mismatched(self):
        """Reject wrong versions, broken bindings, bad model totals and unsupported grades."""
        for kind in ("g-harness", "harbor"):
            args = runner_files(kind)[:4]
            envelope, mapping, records, manifest = args
            self.assertRaises(Invalid, adapt, kind, envelope, mapping, records * 2, manifest)
            records[0]["extra"] = True
            self.assertRaises(Invalid, adapt, kind, *args)
            mapping["entries"][0]["result_sha256"] = digest(records[0])
            self.assertRaises(Invalid, adapt, kind, *args)
            del records[0]["extra"]
            changes = ({"grade": True, "termination": "unknown", "task": "other", "model": "other"}
                       if manifest else {"schema_version": True, "task_name": "other",
                                         "agent_result": {"n_input_tokens": 1, "n_cache_tokens": 2,
                                                          "n_output_tokens": 1}})
            for key, value in changes.items():
                before = records[0][key]
                records[0][key] = value
                mapping["entries"][0]["result_sha256"] = digest(records[0])
                self.assertRaises(Invalid, adapt, kind, *args)
                records[0][key] = before
            if manifest:
                records[0]["usage"]["requests"] += 1
                mapping["entries"][0]["result_sha256"] = digest(records[0])
                self.assertRaises(Invalid, adapt, kind, *args)
            mapping["entries"].pop()
            self.assertRaises(Invalid, adapt, kind, *args)

    def test_meter_and_cache_boundaries(self):
        """Distinguish the full meter, inclusive harness counts and independently metered helpers."""
        from harness_score.fixtures import charge
        envelope, mapping, records, manifest, *_ = runner_files("g-harness")
        for i, entry in enumerate(mapping["entries"][:3]):
            counts = records[i]["usage"]
            for row in (counts, counts["by_model"]["toy"]):
                row.update(input_tokens=100, cached_tokens=60, cache_write_tokens=10, output_tokens=20)
            if i == 1:
                counts["usd"] = 0.06
                entry.pop("sidecars")
            if i == 2:
                counts["usd"] = 0.06
                helper = charge("extra", "toy", 200, "auxiliary")
                helper.update(billed_usd=None)
                entry["sidecars"]["models"] = [helper]
            entry["result_sha256"] = digest(records[i])
        receipts, diagnostics = adapt("g-harness", envelope, mapping, records, manifest)
        rows = reconcile(envelope, receipts, [])
        self.assertEqual(rows[0]["resources"]["tokens"], 120)
        self.assertEqual(rows[0]["resources"]["uncached"], 30)
        self.assertEqual(diagnostics[1]["harness_tokens"], 120)
        self.assertIsNone(rows[1]["resources"]["tokens"])
        self.assertEqual(rows[1]["resources"]["estimate_usd"], 0.06)
        self.assertEqual(rows[2]["resources"]["tokens"], 320)
        self.assertEqual(rows[2]["resources"]["estimate_usd"], 0.06)
        self.assertIsNone(rows[2]["resources"]["billed_usd"])

    def test_exact_terminations(self):
        """Map the eight upstream stop values including infrastructure and exam faults."""
        envelope, mapping, records, manifest, *_ = runner_files("g-harness")
        expected = {"completed": "completed", "timeout": "timeout", "approval_stop": "failed",
                    "harness_error": "failed", "model_error": "failed", "infra_error": "controller_fault",
                    "exam_fault": "verification_fault", "request_cap": "budget"}
        for i, status in enumerate(expected):
            records[i]["termination"] = status
            mapping["entries"][i]["result_sha256"] = digest(records[i])
        receipts, _ = adapt("g-harness", envelope, mapping, records, manifest)
        self.assertEqual([r["status"] for r in receipts[:8]], list(expected.values()))

    def test_harbor_breakdown(self):
        """Accept the omitted v1 default and prevent subagent double-charging."""
        envelope, mapping, records, *_ = runner_files("harbor")
        record = records[0]
        del record["schema_version"]
        record.update(task_checksum="a" * 64, verifier_environment_mode="separate")
        record["agent_result"]["model_usage"] = {
            "toy": {"n_input_tokens": 80, "n_cache_tokens": 60, "n_output_tokens": 4, "cost_usd": 0.2},
            "helper": {"n_input_tokens": 20, "n_cache_tokens": 10, "n_output_tokens": 1, "cost_usd": 0.1},
        }
        mapping["entries"][0]["result_sha256"] = digest(record)
        receipts, _ = adapt("harbor", envelope, mapping, records)
        row = reconcile(envelope, receipts, [])[0]
        self.assertEqual(row["resources"]["tokens"], 105)
        self.assertEqual(row["resources"]["estimate_usd"], 0.3)
        self.assertIn("unplanned_model", row["issues"])
        record["agent_result"]["model_usage"]["helper"]["n_input_tokens"] = 50
        mapping["entries"][0]["result_sha256"] = digest(record)
        self.assertRaises(Invalid, adapt, "harbor", envelope, mapping, records)

    def test_unpriced_component(self):
        """Never promote a nominal meter amount with a known unpriced component."""
        envelope, mapping, records, manifest, *_ = runner_files("g-harness")
        records[0]["usage"]["by_model"]["toy"]["unpriced"] = 1
        mapping["entries"][0]["result_sha256"] = digest(records[0])
        receipts, _ = adapt("g-harness", envelope, mapping, records, manifest)
        row = reconcile(envelope, receipts, [])[0]
        self.assertIsNone(row["resources"]["estimate_usd"])
        self.assertEqual(row["resources"]["tokens"], 14)
