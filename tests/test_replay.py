"""No external experiments are required to test the replay join."""

import hashlib
import tempfile
import unittest
from pathlib import Path

from examples.pi_replay import bundle, records
from harness_score.core import Invalid
from harness_score.replay import replay, save_replay


class ReplayTests(unittest.TestCase):
    """Check a synthetic archived projection with two observer variants."""

    def setUp(self):
        """Create a temporary archive inside the checkout."""
        workspace = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "toy.zip"

    def analyze(self, data):
        """Pin each modified archive independently of structural validation."""
        raw = bundle(data)
        self.path.write_bytes(raw)
        return replay(self.path, hashlib.sha256(raw).hexdigest())

    def test_mechanism_only(self):
        """Preserve order, intensity and null outcomes while reporting interactions."""
        data = records()
        data["attempts"].reverse()
        data["checks"].reverse()
        result = self.analyze(data)
        self.assertEqual(result["variants"]["order-trace"]["measured_order"], 5)
        self.assertEqual(result["variants"]["observer-off"]["measured_order"], 0)
        self.assertEqual(result["variants"]["observer-off"]["feedback"]["local-only"], 3)
        self.assertEqual(result["scenarios"], 1)
        self.assertEqual(result["clusters"], 1)
        contrasts = result["order_trace_contrasts"]["toy"]["json_bytes"]
        self.assertEqual(contrasts["TF-FT"], -contrasts["FT-TF"])
        self.assertEqual((contrasts["TF-T-F+P"], contrasts["FT-T-F+P"], contrasts["FT-TF"]), (-3, 6, 9))
        self.assertEqual((result["mechanism_checks"], result["mechanism_passes"],
                          result["outcome_eligible"]), (10, 10, 0))
        for metric in ("quality", "cost", "noninferiority", "outcome_frontier", "recommendation"):
            self.assertIsNone(result[metric])
        self.assertTrue(all(r["quality"] is None for r in result["attempts"]))
        save_replay(self.path.parent, result)
        report = (self.path.parent / "report.json").read_text()
        self.assertNotIn("synthetic marker", report)
        self.assertNotIn(".jsonl#L", report)
        self.assertRaises(Invalid, replay, self.path, "0" * 64)

    def test_bad_bindings(self):
        """Reject duplication, missing evidence, wrong phases, mismatched controls and byte drift."""
        for key in ("attempts", "plan", "checks", "observed", "no-observer", "replay-inputs"):
            data = records()
            data[key].append(data[key][0])
            self.assertRaises(Invalid, self.analyze, data)
            data[key] = data[key][:-2]
            self.assertRaises(Invalid, self.analyze, data)
        for table, idx, path, value in [
            ("checks", 0, "decision_eligible", True),
            ("checks", 3, "strict_success", True),
            ("checks", 2, "checks.activation", False),
            ("checks", 2, "expected_image_counts", "1"),
            ("plan", 1, "run_order", True),
            ("plan", 2, "input_sha256", "b" * 64),
            ("plan", 2, "config.handler_observer", False),
            ("attempts", 2, "actual.freehand_confirmed", False),
            ("attempts", 1, "actual.loaded_plugins", []),
            ("attempts", 8, "actual.effective_context_order", []),
            ("attempts", 3, "actual.effective_context_order", []),
            ("attempts", 0, "actual.served_model", "fake"),
            ("attempts", 0, "actual.route", "other"),
            ("attempts", 1, "resources.network_dispatches", 1),
            ("attempts", 1, "resources.actual_bill_usd", 0),
            ("attempts", 1, "resources.json_bytes", 0),
            ("attempts", 2, "source", "observed.jsonl#L2"),
            ("attempts", 0, "source", "../outside"),
            ("observed", 3, "ctx", "FT"),
            ("no-observer", 3, "ctx", "TF"),
            ("replay-inputs", 0, "procedure", "mutated"),
        ]:
            with self.subTest(field=path):
                data = records()
                target = data[table][idx]
                keys = path.split(".")
                for key in keys[:-1]:
                    target = target[key]
                target[keys[-1]] = value
                self.assertRaises(Invalid, self.analyze, data)


class LocatorTests(unittest.TestCase):
    """Protect independent locator recovery from externally scripted lookups."""

    def test_missing_locator(self):
        """A forced successful lookup cannot repair the missing autonomous opportunity."""
        from harness_score.replay import recovery
        result = recovery(True, False, True, True)
        self.assertTrue(result["source_readable"] and result["reference_lost"])
        self.assertFalse(result["reference_discoverable"] or result["end_to_end_proof"])
        self.assertIsNone(result["autonomous_recall"])
        self.assertTrue(recovery(True, True, False, True)["end_to_end_proof"])
        self.assertIsNone(recovery(None, None, None, None)["source_readable"])
