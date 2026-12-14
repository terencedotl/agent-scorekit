"""Explicit Harbor 0.28.0 integration tests. Only the audited counter may execute."""

import hashlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness_score.__main__ import execute as offline
from harness_score.__main__ import parser
from harness_score.adapters import adapt
from harness_score.core import Invalid, digest, lines, read, write
from harness_score.harbor import history
from harness_score.review import review
from tests.test_harbor import FIXTURES, MANIFEST, TASK, docker_task
from .harbor_docker import select
from .harbor_job import EVENTS, collect, execute, reimport
from .harbor_plan import BENCHMARKS, SANDBOX, VERSION, preflight


class HarborChecks(unittest.TestCase):
    """Inspect native TrialResults, independent grading and receipts from real sandboxed trials."""

    @classmethod
    def setUpClass(cls):
        """Execute one fresh, explicitly approved three-slot fixture under Seatbelt."""
        Path("out").mkdir(exist_ok=True)
        scratch = tempfile.TemporaryDirectory(dir="out")
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)
        cls.job = cls.root / "job"
        prepared = cls.root / "prepared"
        cls.check = preflight(MANIFEST, TASK, prepared, runtime=True)
        cls.summary = execute(prepared, TASK, cls.check["preflight_sha256"], cls.job)
        cls.pin = cls.summary["bundle_sha256"]
        cls.trials = {row["agent"]: row for row in lines(cls.job / "trials.jsonl")}

    def test_real_verifier(self):
        """Confirm actual launches, verifier scripts, raw outcomes and critical protected edits."""
        self.assertTrue(self.check["runtime_checked"])
        self.assertEqual(self.check["new_launches"], 0)
        self.assertTrue(self.summary["complete"])
        self.assertEqual((self.summary["new_launches"], self.summary["strict"]), (3, 1))
        outcomes = {"oracle": (1, True, False, True), "counter-agent": (1, True, True, False),
                    "nop": (0, False, False, False)}
        verifier = hashlib.sha256((TASK / "tests/test.sh").read_bytes()).hexdigest()
        for name, expected in outcomes.items():
            trial = self.trials[name]
            raw = self.job / "raw" / trial["slot"]
            result = read(raw / "trial/result.json")
            proof = read(raw / "proof.json")
            self.assertEqual(result["schema_version"], 1)
            self.assertEqual((result["agent_info"]["name"], result["id"]), (name, trial["trial_id"]))
            self.assertEqual(result["verifier_environment_mode"], "shared")
            self.assertEqual(proof["scripts"][-1], {"exit": 0, "script_sha256": verifier})
            self.assertEqual(proof["network"], "no-network")
            self.assertEqual(trial["denied"], ["outside_read", "outside_write", "bind", "connect"])
            self.assertEqual(trial["telemetry"], "off")
            self.assertEqual((proof["environment"], proof["version"]), (SANDBOX, VERSION))
            self.assertEqual(trial["events"], EVENTS)
            self.assertEqual(trial["isolation"], "clean_verified")
            self.assertIsNone(result["agent_result"]["cost_usd"])
            self.assertEqual((trial["reward"]["reward"], trial["functional"], trial["critical"],
                              trial["strict"]), expected)
        self.assertEqual(self.trials["counter-agent"]["atif"]["steps"], 2)
        self.assertIsNone(self.trials["nop"]["atif"])
        for row in lines(self.job / "attempts.jsonl"):
            for key in ("tokens", "billed_usd", "active_seconds"):
                self.assertIsNone(row["resources"][key])
            self.assertGreater(row["resources"]["elapsed_seconds"], 0)
        report = (self.job / "report.md").read_text()
        self.assertIn("executed 3 agent trials on a synthetic task", report)
        self.assertNotIn("Simulated measurements", report)
        self.assertIn("reward=1 | yes | yes | no | ATIF-v1.8", report)

    def test_actual_schema_without_docker(self):
        """Check native schemas and separate approval gates without starting Docker."""
        with patch("runners.harbor_sandbox.require_daemon", side_effect=AssertionError):
            for name in BENCHMARKS:
                path = FIXTURES / (name.split("@")[0] + ".toml")
                result = preflight(path, None, self.root / name, runtime=True)
                self.assertEqual((result["blockers"], result["execution"]), ([], "explicit-public-gate"))
                self.assertEqual(result["new_launches"], 0)
            task = docker_task(self.root)
            for name, args in (("oracle", (None,) * 3), ("image-agent", ("offline-test", "1.0.0", "medium"))):
                spec = self.root / (name + ".toml")
                select(task, spec, name, *args, 1, 30)
                result = preflight(spec, task, self.root / name, runtime=True)
                self.assertEqual((result["new_launches"], result["execution"]), (0, "explicit-docker-gate"))

    @patch("subprocess.run", side_effect=AssertionError)
    def test_repeat_regrade_and_review(self, call):
        """Recheck originals and the sealed offline ledgers twice with no optional runtime."""
        export = self.root / "export"
        scores = self.root / "rescore"
        with patch.dict(sys.modules, {"harbor": None}):
            for _ in range(2):
                result = reimport(self.job, self.pin, export)
                self.assertEqual(result, {**self.summary, "new_launches": 0})
            for path in export.iterdir():
                self.assertEqual(path.read_bytes(), (self.job / path.name).read_bytes())
            self.assertEqual(digest(read(export / "seal.json")), result["seal_pin"])
            args = ["score", str(export / "plan.json"), str(export / "receipts.jsonl"),
                    str(export / "verdicts.jsonl"), "--oracle", str(export / "oracle.json"),
                    "--artifacts", str(export / "artifacts.jsonl"), "--seal", str(export / "seal.json"),
                    "--seal-pin", result["seal_pin"], "--out", str(scores)]
            offline(parser().parse_args(args))
            for name in ("report.json", "attempts.jsonl", "snapshot.json"):
                self.assertEqual((export / name).read_bytes(), (scores / name).read_bytes())
            self.assertIn("Offline Harbor rescore", (scores / "report.md").read_text())
            snap = export / "snapshot.json"
            reviewed = review(snap, hashlib.sha256(snap.read_bytes()).hexdigest(), self.root / "review")
            self.assertEqual((reviewed["new_launches"], reviewed["new_target_messages"]), (0, 0))
            self.assertFalse(reviewed["launch_authorized"])
        call.assert_not_called()

    def test_tampered_originals(self):
        """Reject edits to a task, result, proof, trajectory, receipt, plan, seal or bundle."""
        copy = self.root / "changed"
        raw = "raw/" + self.trials["counter-agent"]["slot"]
        shutil.copytree(self.job, copy)
        for name in ("source/task.toml", "plan.json", "seal.json", "receipts.jsonl", "preflight.json",
                     raw + "/trial/agent/trajectory.json", raw + "/trial/config.json",
                     raw + "/trial/result.json", raw + "/proof.json", raw + "/trial/verifier/reward.json"):
            path = copy / name
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            with self.subTest(name=name), self.assertRaises(Invalid):
                reimport(copy, self.pin)
            path.write_bytes(original)
        with self.assertRaises(Invalid):
            reimport(copy, digest("wrong pin"))
        with self.assertRaises(Invalid):
            reimport(self.job, self.pin, self.job / "overwrite")

    def test_history_and_missing(self):
        """Read standard trial folders offline and preserve a missing, timed-out launch."""
        folder = self.root / "history"
        for row in self.trials.values():
            raw = self.job / "raw" / row["slot"]
            shutil.copytree(raw / "trial", folder / row["slot"])
        plan, mapping = read(self.job / "plan.json"), read(self.job / "mapping.json")
        records, details = history(folder, mapping)
        receipts, _ = adapt("harbor", plan, mapping, records)
        self.assertEqual(len(receipts), 3)
        key = self.trials["counter-agent"]["slot"]
        self.assertEqual(details[key]["atif"], self.trials["counter-agent"]["atif"])
        root = self.root / "fault"
        shutil.copytree(self.job / "raw", root / "raw")
        failed = root / "raw" / key
        shutil.rmtree(failed / "trial")
        (failed / "final.txt").unlink()
        events = lines(failed / "events.jsonl")
        for name in ("dispatch.json", "events.jsonl", "proof.json"):
            (failed / name).unlink()
        write(failed / "events.jsonl", events[:3], jsonl=True)
        write(failed / "dispatch.json", {"process": "deadline"})
        _, rows, _, _, _ = collect(root, read(self.job / "preflight.json"), read(self.job / "job.json"),
                                    plan, mapping["run_id"])
        missing = next(row for row in rows if row["slot"] == key)
        self.assertEqual((len(rows), missing["status"], missing["usage"]), (3, "timeout", None))
