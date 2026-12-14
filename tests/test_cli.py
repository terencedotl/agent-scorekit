"""Offline CLI smoke tests and deterministic round trips."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.receipts import runner_files
from harness_score.__main__ import main
from harness_score.core import read, write


class CliTests(unittest.TestCase):
    """Exercise serialized files rather than relying on fixture object identities."""

    def setUp(self):
        """Keep all test files in a disposable directory in the checkout."""
        workspace = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(workspace.cleanup)
        self.out = Path(workspace.name)

    def run_command(self, *args, code=0):
        """Run the offline entry point and assert its result status."""
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = main([str(value) for value in args])
        self.assertEqual(result, code, output.getvalue())
        return json.loads(output.getvalue()) if not code else output.getvalue()

    @patch("socket.socket", side_effect=AssertionError("Outbound call"))
    @patch("subprocess.Popen", side_effect=AssertionError("Input execution"))
    def test_reproduction(self, _process, _socket):
        """Freeze and reproduce all report bytes without network or execution.

        Args:
            _process: Guard against launching executable inputs.
            _socket: Guard against outbound connections.
        """
        d = self.out
        receipt = self.run_command("demo", d, "--draws", 25)
        self.assertEqual(Path(receipt["report"]), d / "report.html")
        self.run_command("demo", d, "--draws", 25)
        plan, receipts = d / "plan.json", d / "receipts.jsonl"
        verdicts = d / "verdicts.jsonl"
        pin = self.run_command("freeze", d / "draft.json", "--out", plan)["plan"]
        self.assertEqual(self.run_command("validate", plan, "--pin", pin, "--tasks", d / "tasks.jsonl")["scheduled"], 128)
        control = ("--oracle", d / "oracle.json", "--artifacts", d / "artifacts.jsonl")
        self.run_command("grade", plan, receipts, *control, "--out", verdicts)
        validation = self.run_command("validate", plan, receipts, verdicts, *control)
        self.assertEqual(validation["slots_with_issues"], 0)
        audit = validation["hashes"]["audit"]
        self.run_command("score", plan, receipts, verdicts, *control, "--out", d / "again")
        for name in ("report.json", "report.md", "attempts.jsonl", "scorecard.json", "report.html"):
            self.assertEqual((d / name).read_bytes(), (d / "again" / name).read_bytes())
        result = self.run_command("score", plan, receipts, verdicts, *control,
                                  "--pin", pin, "--audit-pin", audit, "--out", d / "pinned")
        self.assertEqual(set(result["actions"].values()), {"no_recommendation"})
        self.run_command("score", plan, receipts, verdicts, *control,
                         "--audit-pin", "0" * 64, "--out", d / "bad", code=2)
        self.run_command("demo", d, "--draws", 26, code=2)
        self.assertEqual(read(plan)["sha256"], pin)
        self.assertFalse((d / "bad").exists())

    def test_missing_slot_report(self):
        """Expose weighted bounds and partial witnesses while suppressing joint inference."""
        from harness_score.fixtures import fixture
        from harness_score.report import markdown, score
        plan, receipts, oracle, artifacts, verdicts = fixture("pi", 5)
        slot = next(row["slot"] for row in receipts if row["arm"] == "FT")
        for rows in (receipts, artifacts, verdicts):
            rows[:] = [row for row in rows if row["slot"] != slot]
        result = score(plan, receipts, verdicts, oracle=oracle, artifacts=artifacts)
        analysis = result["analysis"]
        self.assertIsNone(analysis["frontier"]["members"])
        self.assertEqual(analysis["frontier"]["partial"]["incomparable"], ["FT"])
        self.assertIsNone(analysis["effects"]["order:TF-FT"]["quality_pp"])
        lo, hi = analysis["comparisons"]["FT"]["possible_delta_pp"]
        self.assertEqual(hi - lo, 6.25)
        text = markdown(result)
        self.assertIn("Partial observed subset", text)
        self.assertIn("fixed-weight bounds", text)
        self.assertIn('"$D/plan.json"', text)
        self.assertNotIn("out/run", text)

    def test_external_files(self):
        """Read each runner from files and feed it to the separate state checker."""
        for kind in ("g-harness", "harbor"):
            envelope, mapping, records, manifest, oracle, states = runner_files(kind)
            d = self.out / kind
            plan, receipts, verdicts = d / "plan.json", d / "receipts.jsonl", d / "verdicts.jsonl"
            write(plan, envelope)
            write(d / "mapping.json", mapping)
            write(d / "trials.jsonl", records, jsonl=True)
            write(d / "oracle.json", oracle)
            write(d / "artifacts.jsonl", states, jsonl=True)
            extra = []
            if manifest:
                write(d / "manifest.json", manifest)
                extra = ["--manifest", d / "manifest.json"]
            self.run_command("adapt", kind, plan, d / "mapping.json", d / "trials.jsonl",
                             *extra, "--out", d)
            control = ("--oracle", d / "oracle.json", "--artifacts", d / "artifacts.jsonl")
            self.run_command("grade", plan, receipts, *control, "--out", verdicts)
            self.run_command("score", plan, receipts, verdicts, *control, "--out", d)
            result = read(d / "report.json")
            self.assertTrue(any(r["strict"] is False for r in result["attempts"]))
            self.assertTrue(all(not r["issues"] for r in result["attempts"]))

    def test_invalid_input(self):
        """Reject hostile or malformed files without reflecting payloads in errors."""
        path = self.out / "bad.json"
        write(path, '{"payload":"do-not-echo","private":true}')
        message = self.run_command("freeze", path, "--out", self.out / "out", code=2)
        self.assertNotIn("do-not-echo", message)
        self.assertFalse((self.out / "out").exists())
