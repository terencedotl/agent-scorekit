"""Explicit macOS integration checks for the two installed, scripted hosts."""

import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

from harness_score.core import Invalid, lines, read
from .codex import FixtureHandler
from .contract import public_case
from .hosts import pi, run, summarize, verify


class HostChecks(unittest.TestCase):
    """Exercise real host processes without credentials, real providers or agent plugins."""

    def setUp(self):
        """Keep host scratch space and all outputs inside this checkout."""
        temp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "result"

    def test_closed_loop(self):
        """Prove independent host writes, matching inputs and offline reimport with no launches."""
        records, report = run(self.out, public_case())
        proof = summarize(records, report)
        self.assertEqual(proof["new_launches"], 2)
        self.assertEqual(report["isolation"]["counts"]["clean_verified"], 2)
        self.assertEqual(read(self.out / "snapshot.json")["comparisons"]["Codex"]["clean_pairs"], 1)
        self.assertFalse(proof["live_ranking"])
        for key in ("workspace_before_sha256", "workspace_after_sha256", "prompt_sha256", "artifact_sha256"):
            self.assertEqual(len({record[key] for record in records}), 1)
        self.assertEqual(len({record["session_sha256"] for record in records}), 2)
        self.assertEqual(sorted(record["local_http_requests"] for record in records), [0, 2])
        for record, attempt in zip(records, report["attempts"], strict=True):
            self.assertTrue(record["isolation_checked"] and record["artifact_changed"])
            self.assertTrue(attempt["strict"] and not attempt["issues"])
            self.assertEqual(attempt["resources"]["requests"], 2)
            self.assertIsNone(attempt["resources"]["tokens"])
            self.assertIsNone(attempt["resources"]["billed_usd"])
        self.assertEqual(read(self.out / "report.json"), report)
        self.assertEqual(lines(self.out / "attempts.jsonl"), report["attempts"])
        with patch("subprocess.Popen", side_effect=AssertionError("Unexpected launch")):
            self.assertEqual(verify(self.out), {**proof, "new_launches": 0})
        records[0]["process_exit"] = 1
        self.assertRaises(Invalid, summarize, records, report)

    def test_deadline(self):
        """Interrupt both real hosts after consumption when the script withholds its reply."""
        def stalled(handler):
            """Hold a bounded synthetic request until the host closes its connection."""
            handler.server.calls += 1
            handler.connection.settimeout(5)
            handler.rfile.read()

        with (patch.object(FixtureHandler, "do_POST", stalled), patch("runners.hosts.DEADLINE", 2),
              patch("runners.contract.DEADLINE", 2),
              patch("runners.hosts.pi", partial(pi, stall=True))):
            records, result = run(self.out, public_case())
        pi_trace = next(item for item in records if item["host"] == "Pi")
        self.assertTrue(pi_trace["started"])
        self.assertEqual(pi_trace["status"], "timeout")
        self.assertFalse(pi_trace["artifact_changed"])
        self.assertEqual(pi_trace["local_http_requests"], 0)
        self.assertNotIn("agent_settled", pi_trace["events"])
        row = next(item for item in result["attempts"] if item["arm"] == "Codex")
        trace = next(item for item in records if item["host"] == "Codex")
        self.assertTrue(trace["started"])
        self.assertFalse(trace["artifact_changed"])
        self.assertEqual(trace["local_http_requests"], 1)
        self.assertLess(trace["process_exit"], 0)
        self.assertEqual(row["status"], "timeout")
        self.assertFalse(row["strict"])
        self.assertNotIn("turn/completed", trace["events"])
        self.assertIsNone(row["resources"]["tokens"])
        self.assertFalse(verify(self.out)["live_ranking"])
