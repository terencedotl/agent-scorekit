"""Synthetic Harbor selections and receipt controls without installing Harbor."""

import shutil
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.receipts import runner_files
from harness_score.adapters import adapt
from harness_score.core import Invalid, digest, read, write
from harness_score.report import harbor_table
from runners.harbor_docker import IMAGE_ENTRY, OVERLAY_NAME, local_image, select
from runners.harbor_job import build, execute, interrupted, request_for
from runners.harbor_plan import BENCHMARKS, preflight, prepare, tree

FIXTURES = Path("examples/harbor")
TASK = FIXTURES / "counter"
MANIFEST = FIXTURES / "local.toml"


def docker_task(root, name="warehouse"):
    """Create an inert preflight input with a deliberately nonexistent image digest."""
    task = root / name
    write(task / "instruction.md", f"Update {name}.\n")
    write(task / "task.toml", 'schema_version = "1.4"\n[environment]\n'
          f'docker_image = "local/{name}@sha256:{"0" * 64}"\n')
    for script in ("solution/solve.sh", "tests/test.sh"):
        write(task / script, "exit 64\n")
    return task


class HarborTests(unittest.TestCase):
    """Check default-off execution and reject arbitrary commands, data and mixed trials."""

    def setUp(self):
        """Use a unique checkout-local scratch directory and synthetic task bytes."""
        Path("out").mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir="out")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = tomllib.loads(MANIFEST.read_text())
        self.files = tree(TASK)

    @patch("subprocess.run")
    def test_offline_selections(self, call):
        """Plan locally without Harbor, a runtime probe, imports or network access.

        Args:
            call: Process guard covering the zero-launch preflight.
        """
        with patch.dict(sys.modules, {"harbor": None}), patch("socket.socket", side_effect=AssertionError):
            summary = preflight(MANIFEST, TASK, self.root)
            self.assertEqual(summary["new_launches"], 0)
            self.assertEqual(summary["slots"], 3)
            self.assertFalse(summary["runtime_checked"])
            self.assertEqual(read(self.root / "job.json")["retry"], {"max_retries": 0})
            for name, (_, revision, path, _) in BENCHMARKS.items():
                d = self.root / name
                result = preflight(FIXTURES / (name.split("@")[0] + ".toml"), None, d)
                self.assertEqual(result["execution"], "explicit-public-gate")
                job = read(d / "job.json")
                self.assertEqual(job["schema_version"], 2)
                self.assertEqual(job["tasks"][0]["git_commit_id"], revision)
                self.assertEqual(job["tasks"][0]["path"], path)
                self.assertEqual(job["n_samples"], 1)
                with self.assertRaises(Invalid):
                    execute(d, TASK, result["preflight_sha256"], self.root / "never")
        call.assert_not_called()

    @patch("runners.harbor_job.validate")
    def test_explicit_gate(self, validate):
        """Require exact approval and an unchanged job and local task before runtime access."""
        pin = preflight(MANIFEST, TASK, self.root)["preflight_sha256"]
        with self.assertRaises(Invalid):
            execute(self.root, TASK, digest("other"), self.root / "never")
        (self.root / "job.json").write_text("{}")
        with self.assertRaises(Invalid):
            execute(self.root, TASK, pin, self.root / "never")
        for name in self.files:
            with self.subTest(name=name), self.assertRaises(Invalid):
                prepare(self.data, {**self.files, name: b"changed"})
        validate.assert_not_called()

    def test_staging_rejects_aliases(self):
        """Reject local task symlinks before reading their targets."""
        (self.root / "test.sh").symlink_to((TASK / "tests/test.sh").resolve())
        with self.assertRaises(Invalid):
            tree(self.root)

    @patch("runners.harbor_job.launch", side_effect=AssertionError)
    @patch("runners.harbor_job.require_daemon", side_effect=Invalid("daemon unavailable"))
    @patch("runners.harbor_job.validate", return_value={})
    def test_docker_gates(self, validate, daemon, launch):
        """Keep the two approvals disjoint and fail closed without the selected daemon."""
        task = docker_task(self.root)
        spec = self.root / "selection.toml"
        select(task, spec, "image-agent", "offline-test", "1.0.0", "medium", 2, 30)
        result = preflight(spec, task, self.root)
        self.assertEqual((result["execution"], result["slots"]), ("explicit-docker-gate", 4))
        job = read(self.root / "job.json")
        self.assertEqual(job["agents"][1]["import_path"], IMAGE_ENTRY)
        self.assertEqual(job["agents"][1]["kwargs"], {"effort": "medium", "build": "1.0.0"})
        self.assertEqual(job["environment"]["extra_docker_compose"], [OVERLAY_NAME])
        output = self.root / "never"
        pin = result["preflight_sha256"]
        counter = self.root / "counter"
        counter_pin = preflight(MANIFEST, TASK, counter)["preflight_sha256"]
        with self.assertRaises(Invalid):
            execute(self.root, task, pin, output)
        with self.assertRaises(Invalid):
            execute(counter, TASK, counter_pin, output, docker=True)
        validate.assert_not_called()
        with self.assertRaisesRegex(Invalid, "daemon unavailable"):
            execute(self.root, task, pin, output, docker=True)
        (self.root / OVERLAY_NAME).write_text("{}")
        with self.assertRaises(Invalid):
            execute(self.root, task, pin, output, docker=True)
        validate.assert_called_once()
        daemon.assert_called_once()
        launch.assert_not_called()
        self.assertFalse(output.exists())

    def test_operator_task_state(self):
        """Change an operator's task without editing source or inferring a state contract."""
        spec = self.root / "selection.toml"
        first = docker_task(self.root)
        second = docker_task(self.root, "prices")
        select(first, spec, "oracle", None, None, None, 1, 30)
        selection = tomllib.loads(spec.read_text())
        _, _, plan, oracle = prepare(selection, tree(first))
        self.assertIsNone(oracle)
        self.assertEqual(plan["plan"]["grader"]["mode"], "blinded-v1")
        with self.assertRaises(Invalid):
            prepare(selection, tree(second))
        spec = self.root / "prices.toml"
        select(second, spec, "oracle", None, None, None, 1, 60)
        selection = tomllib.loads(spec.read_text())
        selection["state"] = {"starter": {"cost": 0, "unit": "each"}, "goal": {"cost": 4},
                              "critical_keys": ["unit"]}
        _, job, plan, oracle = prepare(selection, tree(second))
        self.assertEqual(job["tasks"], [{"path": "prices"}])
        self.assertNotIn("state", job)
        self.assertEqual(plan["plan"]["grader"]["sha256"], digest(oracle))
        selection["state"]["goal"]["cost"] = 0
        with self.assertRaises(Invalid):
            prepare(selection, tree(second))

    @patch("subprocess.run", side_effect=AssertionError)
    def test_docker_missing_results(self, call):
        """Keep every slot and unknown charge after a simulated dispatch failure."""
        task = docker_task(self.root)
        spec = self.root / "selection.toml"
        select(task, spec, "oracle", None, None, None, 1, 30)
        pre = preflight(spec, task, self.root)
        data, job, plan = (read(self.root / name) for name in ("preflight.json", "job.json", "plan.json"))
        run_id = "00000000-0000-4000-8000-000000000001"
        shutil.copytree(task, self.root / "source")
        write(self.root / "task-binding.json", {"task_checksum": digest("inert")})
        for slot in plan["slots"]:
            raw = self.root / "raw" / slot["slot"]
            write(raw / "request.json", request_for(data, job, slot, run_id))
            write(raw / "dispatch.json", {"process": "unavailable"})
        report, outputs = build(self.root, pre["preflight_sha256"], run_id)
        self.assertEqual(len(report["attempts"]), 2)
        self.assertEqual(outputs["verdicts.jsonl"], [])
        self.assertNotIn("oracle.json", outputs)
        for row in report["attempts"]:
            self.assertEqual(row["status"], "controller_fault")
            self.assertEqual(row["isolation"]["state"], "unknown")
            self.assertIsNone(row["strict"])
            self.assertIsNone(row["resources"]["billed_usd"])
        call.assert_not_called()

    @patch("subprocess.run", side_effect=AssertionError)
    def test_untrusted_docker_configuration(self, call):
        """Reject arbitrary build instructions, credentials, mounts, commands and paths."""
        task = docker_task(self.root)
        files = tree(task)
        toml = files["task.toml"]
        for extra in ({"environment/Dockerfile": b"FROM scratch"}, {"environment/compose.yaml": b""},
                      {"task.toml": toml.replace(b"@sha256:" + b"0" * 64, b":latest")},
                      {"task.toml": toml + b'network_mode = "public"\n'},
                      {"task.toml": toml + b'[agent.env]\nEXAMPLE = "x"\n'},
                      {"task.toml": toml + b'mounts = ["/private"]\n'}):
            with self.subTest(names=extra.keys()), self.assertRaises(Invalid):
                local_image({**files, **extra})
        for agent, model in (("module:Agent", None), ("oracle", "bad"), ("image-agent", "a;echo")):
            with self.assertRaises(Invalid):
                select(task, self.root / "never", agent, model, "1", "low", 1, 60)
        call.assert_not_called()

    def test_bad_selection(self):
        """Reject unknown fields, dynamic imports, uncontrolled retries and spurious agent args."""
        for edit in ({"n_samples": True}, {"max_retries": 1}, {"tasks": ["../other"]},
                     {"entry": "other:Agent"}, {"harbor": "latest"}, {"timeout_sec": 0},
                     {"environment": "local"}, {"agents": [{"name": "oracle", "version": "1.0.0",
                                                           "args": {"run": "arbitrary"}}]}):
            with self.subTest(edit=edit), self.assertRaises(Invalid):
                prepare({**self.data, **edit}, self.files)

    def test_pi_not_inferred(self):
        """Keep native Pi, declared treatment, legacy flags and actual dispatch separate."""
        pi = {"name": "pi", "version": "1.10.0", "model": "example/offline"}
        selection = {**self.data, "agents": [self.data["agents"][0], pi]}
        result, job, plan, _ = prepare(selection, self.files)
        self.assertEqual(result["blockers"], ["installed_agent_not_authorized"])
        self.assertIsNone(result["observed"])
        self.assertIsNone(plan)
        self.assertEqual(job["agents"][1]["kwargs"], {"version": "1.10.0"})
        plugin = {"name": "freehand", "version": "0.2.0", "grant": "feedback:example/offline"}
        pi.update(plugins=[{"name": "trimmer", "version": "1.2.1", "grant": "omitted"}, plugin])
        result, _, _, _ = prepare(selection, self.files)
        self.assertIn("stock_pi_cannot_bind_plugins", result["blockers"])
        plugin["version"] = "0.1.0"
        self.assertIn("unsupported_legacy_grant", prepare(selection, self.files)[0]["blockers"])
        plugin["grant"] = "feedback:another/model"
        with self.assertRaises(Invalid):
            prepare(selection, self.files)

    def test_unknown_harbor_fields(self):
        """Accept real v1 optional fields, preserve signed rewards and disallow fabricated validity."""
        plan, mapping, records, *_ = runner_files("harbor")
        row = records[0]
        row.update(reward_valid=True, source=None, verifier_result={"rewards": {"penalty": -0.5}})
        row["agent_result"]["rollout_details"] = None
        entry = mapping["entries"][0]
        entry["result_sha256"] = digest(row)
        _, details = adapt("harbor", plan, mapping, records)
        self.assertEqual(details[0]["rewards"]["penalty"], -0.5)
        for change in ({"verifier_result": None}, {"reward_valid": 1}, {"schema_version": 2},
                       {"agent_info": {"name": "other"}}, {"verifier_result": {"rewards": {"reward": True}}}):
            bad = {**row, **change}
            entry["result_sha256"] = digest(bad)
            with self.assertRaises(Invalid):
                adapt("harbor", plan, mapping, [bad, *records[1:]])

    def test_report_and_deadline(self):
        """Keep a positive reward visible even for a critical, rejected candidate."""
        example = {"slot": "s1", "agent": "counter-agent", "status": "completed", "reward": {"reward": 1},
                   "functional": True, "critical": True, "strict": False, "atif": {"schema": "ATIF-v1.8"}}
        self.assertIn("reward=1 | yes | yes | no | ATIF-v1.8", "\n".join(harbor_table([example])))
        for names, expected in (([], "controller_fault"), (["agent-start"], "timeout"),
                                (["agent-start", "agent-end", "verification-start"], "verification_fault")):
            trace = {"process": "deadline", "started": bool(names), "events": names}
            self.assertEqual(interrupted(trace), expected)
