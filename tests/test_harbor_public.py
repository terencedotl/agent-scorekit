"""Offline checks for public native jobs and independent verification."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from harness_score.core import Invalid, parse, read, write
from runners.__main__ import main
from runners.harbor_job import reimport
from runners.harbor_plan import preflight
from runners.harbor_public import approved, collect, execute_public

FIXTURE = Path(__file__).with_name("harbor_public_fixture.py").resolve()
KEYS = ["featbench/modelcontextprotocol__python-sdk-722", "featbench/openai__openai-agents-python-1124",
        "terminal-bench/react-lead-form", "terminal-bench/cumulative-layout-shift", "terminal-bench/session-window-debug",
        "swtbench-verified/pytest-dev__pytest-10356", "swtbench-verified/sympy__sympy-20438",
        "deepsynth/11", "deepsynth/19", "dabstep/dabstep-1274"]


class PublicTests(unittest.TestCase):
    """Exercise the separate public gate without real Docker, credentials or downloads."""

    def setUp(self):
        """Reserve a private path in the checkout."""
        Path("out").mkdir(exist_ok=True)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir="out")))
        self.plan = self.root / "plan"
        self.output = self.root / "run"

    def test_manifest(self):
        """Recheck pinned manifests and refuse edited, mismatched and local approvals."""
        summary = preflight("examples/harbor/terminal-bench.toml", None, self.plan)
        pin = summary["preflight_sha256"]
        data, job = approved(self.plan, pin)
        self.assertEqual(job["verifier"], {"disable": False})
        self.assertNotIn("override_timeout_sec", job["agents"][0])
        self.assertEqual(data["slots"], 1)
        with patch("runners.harbor_public.launch") as launch:
            with self.assertRaises(Invalid):
                execute_public(self.plan, pin, self.output, task_dir="examples/harbor/counter")
            with self.assertRaises(Invalid):
                execute_public(self.plan, "0" * 64, self.output)
            job["tasks"][0]["git_commit_id"] = "0" * 40
            (self.plan / "job.json").write_text(json.dumps(job))
            with self.assertRaises(Invalid):
                execute_public(self.plan, pin, self.output)
            launch.assert_not_called()
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(find_spec("yaml"), "Requires the optional catalog environment")
    def test_exact_selection(self):
        """Bind ten tasks to two stock arms, preserve repeats and seal a failed startup."""
        agents = self.root / "arms.toml"
        write(agents, "".join(f'[[agents]]\nname="{name}"\nversion="{v}"\nmodel="openai/example"\n'
                              'args={reasoning_effort="xhigh"}\n' for name, v in
                              (("codex", "0.177.3"), ("pi", "1.10.0"))))
        result = preflight(None, None, self.plan, agents=agents, tasks=KEYS, samples=2)
        self.assertEqual((result["tasks"], result["slots"], result["new_launches"]), (KEYS, 40, 0))
        self.assertEqual(result["blockers"], [])
        pin = result["preflight_sha256"]
        with (patch("runners.harbor_public.verified_site", return_value="site"),
              patch("runners.harbor_public.require_daemon"),
              patch.dict(os.environ, {"OPENAI_API_KEY": "ambient", "SCOREKIT_OPENAI_API_KEY": "dedicated"}),
              patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1)) as child):
            receipt = execute_public(self.plan, pin, self.output)
        args = child.call_args.kwargs
        self.assertEqual(args["env"]["OPENAI_API_KEY"], "dedicated")
        self.assertNotIn("ANTHROPIC_API_KEY", args["env"])
        self.assertNotIn("timeout", args)
        job = parse(args["input"].decode())["job"]
        self.assertEqual([a["kwargs"]["reasoning_effort"] for a in job["agents"]], ["xhigh", "xhigh"])
        self.assertNotIn("retry", job)
        self.assertFalse(receipt["complete"])
        self.assertEqual(len(read(self.output / "report.json")["trials"]), 40)
        verified = reimport(self.output, receipt["bundle_sha256"])
        self.assertEqual(verified["new_launches"], 0)

    @unittest.skipUnless(find_spec("yaml"), "Requires the optional catalog environment")
    def test_service_blocker_and_local_plan(self):
        """Reject unresolved dependencies and cross-backend approvals before launch."""
        with patch("runners.harbor_public.launch") as launch:
            for key, args in (("judge", (None, None)), ("local", ("examples/harbor/local.toml",
                                                                  "examples/harbor/counter"))):
                options = {"tasks": ["widesearch/widesearch-ws-zh-002"]} if key == "judge" else {}
                prepared = self.root / key
                result = preflight(*args, prepared, **options)
                with self.assertRaisesRegex(Invalid, "approval"):
                    execute_public(prepared, result["preflight_sha256"], self.output)
            launch.assert_not_called()

    @unittest.skipUnless(find_spec("yaml") and Path(".venv/lib/python3.12/site-packages/harbor").is_dir(),
                         "Requires the optional Harbor wheel")
    def test_native_job(self):
        """Run Harbor's queue, Oracle and verifier using an isolated synthetic task."""
        agents = self.root / "oracle.toml"
        write(agents, '[[agents]]\nname="oracle"\nversion="1.0.0"\n')
        plan = preflight(None, None, self.plan, agents=agents, tasks=["deepsynth/11"])
        native = subprocess.run

        def offline(cmd, **kwargs):
            """Replace the Git client and Docker class only in the test process.

            Args:
                cmd: Native launch command.
                **kwargs: Original isolated process settings.

            Returns:
                Status from the full Harbor job.
            """
            return native([*cmd[:2], str(FIXTURE), cmd[3], str(Path.cwd()), cmd[4]], **(kwargs | {"stderr": None}))

        with (patch("runners.harbor_public.require_daemon"), patch("subprocess.run", side_effect=offline),
              redirect_stdout(io.StringIO()) as out):
            code = main(["harbor", "run", str(self.plan), "--execute-public", plan["preflight_sha256"],
                         "--out", str(self.output)])
        self.assertEqual(code, 0, out.getvalue())
        result = parse(out.getvalue())
        self.assertEqual(result["new_launches"], 1)
        trial, = read(self.output / "report.json")["trials"]
        self.assertEqual(trial["reward_file"], "matched")
        self.assertEqual((trial["attempts"], trial["repeat"]), (1, 1))
        self.assertEqual(result["benchmarks"][0]["observed_means"], {"reward": 1})
        self.assertIsNone(trial["usage"]["cost_usd"])
        self.assertEqual(trial["rewards"], {"reward": 1})
        pin = result["bundle_sha256"]
        with patch("subprocess.run", side_effect=AssertionError), patch.dict(sys.modules, {"harbor": None}):
            replay = reimport(self.output, pin, self.root / "verified")
        self.assertEqual(replay["new_launches"], 0)
        self.assertEqual((self.output / "report.json").read_bytes(),
                         (self.root / "verified/report.json").read_bytes())
        reward = next((self.output / "raw").rglob("reward.json"))
        result_path = reward.parents[1] / "result.json"
        events = self.output / "events.jsonl"
        history = [parse(line) for line in events.read_text().splitlines()]
        outcome = history[-1]["result"]
        for valid in (True, False):
            with self.subTest(valid=valid):
                outcome["verifier_result"]["rewards"] = {"reward": 0.375}
                outcome["reward_valid"] = valid
                reward.write_text(json.dumps(outcome["verifier_result"]["rewards"]))
                result_path.write_text(json.dumps(outcome))
                events.write_text("".join(json.dumps(item) + "\n" for item in history))
                report = collect(self.output)
                self.assertEqual(report["complete"], valid)
                benchmark, = report["benchmarks"]
                self.assertEqual(benchmark["graded"], int(valid))
                self.assertEqual(benchmark["observed_means"], {"reward": 0.375} if valid else {})
                with self.assertRaisesRegex(Invalid, "evidence changed"):
                    reimport(self.output, pin)
