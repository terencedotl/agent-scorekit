"""Directory imports and cross-trial attribution tests using generated evidence."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.receipts import runner_files
from harness_score.__main__ import execute, parser
from harness_score.adapters import adapt
from harness_score.core import Invalid, digest, lines, write
from harness_score.harbor import history
from harness_score.ledger import reconcile
from harness_score.study import freeze


class HistoryTests(unittest.TestCase):
    """Check raw receipts without executing a tool, host configuration or trajectory."""

    def setUp(self):
        """Prepare a partial map with one available trial and no inferred evidence."""
        Path("out").mkdir(exist_ok=True)
        scratch = tempfile.TemporaryDirectory(dir="out")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.history = self.root / "job"
        self.plan, self.mapping, self.records, *_ = runner_files("harbor")
        self.first = self.records[0]
        self.entry = self.mapping["entries"][0]
        for entry in self.mapping["entries"][1:]:
            entry.update(evidence=None, result_sha256=None)
        self.first.update(started_at="2026-04-01T00:00:00Z", finished_at="2026-04-01T00:00:02.50Z",
                          task_checksum=digest("task"), reward_valid=True, trial_uri="ignore-me")
        self.first["config"]["job_id"] = self.mapping["run_id"]
        self.first["config"]["agent"]["model_name"] = "fixture/toy"
        self.trial = self.history / self.first["trial_name"]
        self.entry.update(config_sha256=digest(self.first["config"]), result_sha256=digest(self.first))
        write(self.trial / "result.json", self.first)
        write(self.trial / "config.json", self.first["config"])
        write(self.history / "result.json", {"aggregate": True})

    @patch("subprocess.run", side_effect=AssertionError)
    def test_cli_again_without_harbor(self, call):
        """Retain valid raw evidence and missing slots with no implicit trial launches."""
        write(self.trial / "verifier/reward.txt", "1.0\n")
        write(self.root / "plan.json", self.plan)
        write(self.root / "mapping.json", self.mapping)
        args = parser().parse_args(["adapt", "harbor", str(self.root / "plan.json"),
                                    str(self.root / "mapping.json"), str(self.history), "--out", str(self.root)])
        with patch.dict(sys.modules, {"harbor": None}), patch("socket.socket", side_effect=AssertionError):
            result = execute(args)
            self.assertEqual(result, execute(args))
        call.assert_not_called()
        self.assertEqual((result["adapted"], result["new_launches"]), (1, 0))
        detail = lines(self.root / "diagnostics.jsonl")[0]
        self.assertEqual((detail["attachments"], detail["reward_file"]), ("observed-only", "matched"))
        rows = reconcile(self.plan, lines(self.root / "receipts.jsonl"), [])
        self.assertEqual(rows[0]["resources"]["elapsed_seconds"], 2.5)
        self.assertIsNone(rows[0]["resources"]["billed_usd"])
        self.assertEqual(rows[-1]["status"], "missing")
        self.assertIsNone(rows[-1]["resources"]["tokens"])
        self.assertIsNone(rows[-1]["strict"])

    def test_reward_conflicts(self):
        """Reject conflicting JSON or scalar rewards even when result.json is unchanged."""
        verifier = self.trial / "verifier"
        for name, value in (("reward.json", {"reward": 0}), ("reward.json", {"reward": True}),
                            ("reward.txt", "0\n"), ("reward.txt", "nan")):
            with self.subTest(name=name, value=value):
                write(verifier / name, value)
                with self.assertRaises(Invalid):
                    history(self.history, self.mapping)
                (verifier / name).unlink()
        write(verifier / "reward.json", {"reward": 1})
        write(verifier / "reward.txt", "0")
        with self.assertRaises(Invalid):
            history(self.history, self.mapping)

    def test_directory_binding(self):
        """Reject unplanned names, linked files, edited settings and a missing pinned result."""
        for name in ("agent", "verifier", "lock.json"):
            (self.trial / name).symlink_to(self.root.resolve())
            with self.subTest(name=name), self.assertRaises(Invalid):
                history(self.history, self.mapping)
            (self.trial / name).unlink()
        (self.history / "extra").mkdir()
        with self.assertRaises(Invalid):
            history(self.history, self.mapping)
        (self.history / "extra").rmdir()
        (self.trial / "config.json").write_text("{}")
        with self.assertRaises(Invalid):
            history(self.history, self.mapping)
        (self.trial / "result.json").unlink()
        with self.assertRaises(Invalid):
            history(self.history, self.mapping)

    def test_mixed_attribution(self):
        """Reject job, model and timing conflicts even after the result hash is recomputed."""
        for edit in ({"job_id": "different"}, {"config": {**self.first["config"], "job_id": "different"}},
                     {"config": {**self.first["config"], "trial_name": "other-slot"}},
                     {"config": {**self.first["config"], "schema_version": True}},
                     {"config": {"agent": {"name": "Pi", "kwargs": {"version": "other"}}}},
                     {"config": {"task": {"path": "other"}}, "task_id": {"path": "expected"}},
                     {"config": {"task": {"name": "org/test", "ref": "a"}},
                      "task_id": {"org": "org", "name": "test", "ref": "b"}},
                     {"config": {"agent": {"name": "Pi", "model_name": "other/toy"}}},
                     {"finished_at": "2026-03-01T00:00:00Z"}, {"task_checksum": "unverified"},
                     {"agent_result": {"n_input_tokens": 1, "n_output_tokens": 0, "model_usage":
                                       {"toy": {"n_input_tokens": 1, "n_output_tokens": 0, "provider": "other"}}}}):
            row = {**self.first, **edit}
            self.entry.update(result_sha256=digest(row), config_sha256=digest(row["config"]))
            with self.subTest(keys=edit.keys()), self.assertRaises(Invalid):
                adapt("harbor", self.plan, self.mapping, [row])

    def test_grant_is_separate_from_activation(self):
        """Require actual release, grant, provider and hook evidence for a Pi treatment."""
        plugin = {"name": "FreeHand", "revision": "0.2.0", "state": "enabled", "mode": "normal"}
        for config in self.plan["plan"]["arms"].values():
            config["plugins"] = [plugin]
        plan = freeze(self.plan["plan"])
        self.mapping["plan_sha256"] = plan["sha256"]
        observation = self.entry["evidence"]["observation"]
        observation.update(config=plan["plan"]["arms"][plan["slots"][0]["arm"]],
                           activation={"FreeHand": "verified-active"}, hook_order=["FreeHand"],
                           fired=["FreeHand"], freehand_confirmed=True, feedback_mode="eligible")
        grant = {"trial_id": self.first["id"], "requested": "feedback:fixture/toy",
                 "observed": "feedback:fixture/toy", "evidence_sha256": digest("independent grant")}
        for supplied, status in ((None, "unverified"), ({**grant, "observed": "on"}, "mismatch"),
                                 ({**grant, "observed": "feedback:other/toy"}, "mismatch"), (grant, "matched")):
            self.entry["freehand_grant"] = supplied
            receipts, details = adapt("harbor", plan, self.mapping, [self.first])
            self.assertEqual(details[0]["grant_status"], status)
            issues = reconcile(plan, receipts, [])[0]["issues"]
            self.assertEqual("unverified_activation" in issues, status != "matched")
        original = digest(receipts)
        self.entry["freehand_grant"] = {**grant, "evidence_sha256": digest("other source")}
        changed, _ = adapt("harbor", plan, self.mapping, [self.first])
        self.assertNotEqual(original, digest(changed))
        observation["hook_order"] = []
        receipts, _ = adapt("harbor", plan, self.mapping, [self.first])
        self.assertIn("unverified_hook_order", reconcile(plan, receipts, [])[0]["issues"])
        self.entry["freehand_grant"] = {**grant, "evidence_sha256": observation["evidence_sha256"]}
        with self.assertRaises(Invalid):
            adapt("harbor", plan, self.mapping, [self.first])
        self.entry["freehand_grant"] = grant
        plugin["revision"] = "0.1.0"
        plan = freeze(self.plan["plan"])
        self.mapping["plan_sha256"] = plan["sha256"]
        _, details = adapt("harbor", plan, self.mapping, [self.first])
        self.assertEqual(details[0]["grant_status"], "unsupported_release")

    def test_failure_status(self):
        """Keep incomplete, invalid, timeout and infrastructure outcomes distinct."""
        for kind, expected in ((None, "verification_fault"), ("RewardFileNotFoundError", "verification_fault"),
                               ("AgentTimeoutError", "timeout"), ("AgentError", "failed"),
                               ("EnvironmentStartTimeoutError", "controller_fault")):
            row = {**self.first, "reward_valid": False, "exception_info": {"exception_type": kind} if kind else None}
            self.entry["result_sha256"] = digest(row)
            receipts, details = adapt("harbor", self.plan, self.mapping, [row])
            self.assertEqual(receipts[0]["status"], expected)
            self.assertFalse(details[0]["reward_valid"])
            self.assertEqual(details[0]["rewards"], {"reward": 1})
