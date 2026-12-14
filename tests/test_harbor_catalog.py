"""Offline regression tests for the planner and its Harbor JobConfig handoff."""

import io
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from harness_score.core import Invalid, digest, parse, read, write
from runners.__main__ import main
from runners.harbor_catalog import CATALOG_SHA256, git_task, load_catalog
from runners.harbor_job import execute
from runners.harbor_plan import preflight


class ManifestTests(unittest.TestCase):
    """Protect the existing explicit manifest and standard-library paths."""

    def test_explicit_manifest(self):
        """Reject overrides and never depend on the catalog for existing selections."""
        manifest = Path("examples/harbor/terminal-bench.toml")
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, {"yaml": None}):
            with self.assertRaisesRegex(Invalid, "PyYAML"):
                preflight(None, None, tmp)
            for options in ({"profiles": ["daily"]}, {"tasks": ["deepsynth/11"]}, {"samples": 1}):
                with self.assertRaisesRegex(Invalid, "override"):
                    preflight(manifest, None, tmp, **options)
            self.assertEqual(preflight(manifest, None, tmp)["slots"], 1)
            self.assertEqual(read(Path(tmp) / "job.json")["tasks"][0]["path"], "adaptive-rejection-sampler")


@unittest.skipUnless(find_spec("yaml"), "Use the optional planner environment with PyYAML")
class CatalogTests(unittest.TestCase):
    """Plan without a provider, a registry or a running Harbor installation."""

    def setUp(self):
        """Use fresh scratch space and fail on network or process access."""
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.enterContext(patch("socket.socket", side_effect=AssertionError))
        self.enterContext(patch("subprocess.run", side_effect=AssertionError))

    def cli(self, *options):
        """Run manifest-free preflight outside the source checkout.

        Args:
            *options: Additional CLI arguments.

        Returns:
            The decoded preflight summary.
        """
        with chdir(self.root), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["harbor", "preflight", *options, "--out", "planned"]), 0)
        return parse(output.getvalue())

    def test_daily_handoff(self):
        """Pass exactly twelve Git tasks to the runtime check and deny both launch gates."""
        with patch("runners.harbor_sandbox.validate") as validate:
            summary = self.cli("--check-runtime")
        path = self.root / "planned"
        data, job = read(path / "preflight.json"), read(path / "job.json")
        validate.assert_called_once_with(job, None)
        self.assertEqual(summary["preflight_sha256"], digest(data))
        self.assertEqual(data["jobs"], {"job.json": digest(job)})
        selection = data["selection"]
        self.assertEqual(selection["catalog_sha256"], CATALOG_SHA256)
        self.assertEqual(selection["tasks"], load_catalog()["profiles"]["daily"]["tasks"])
        self.assertEqual((summary["task_count"], summary["slots"], summary["new_launches"]), (12, 24, 0))
        self.assertEqual(job["tasks"], [selection["bindings"][key] for key in summary["tasks"]])
        self.assertEqual(job["tasks"][2], {"source": "terminal-bench", "path": "tasks/react-lead-form",
                         "git_url": "https://github.com/harbor-framework/terminal-bench",
                         "git_commit_id": "4070d6cef56a7d20cb5dc98d5e10ada88a6b9440"})
        self.assertEqual(set(job), {"schema_version", "job_name", "n_samples", "agents", "tasks",
                                    "environment", "verifier"})
        self.assertEqual(job["agents"], [{"name": "nop"}, {"name": "oracle"}])
        self.assertEqual(job["verifier"], {"disable": False})
        self.assertEqual(summary["publisher_limits"]["terminal-bench/live-database-cutover"]["cpus"], 16)
        self.assertIn("judge_not_configured", summary["blockers"])
        self.assertEqual(summary["benchmarks"]["widesearch"]["metric"], "item_f1")
        self.assertEqual(self.cli()["preflight_sha256"], summary["preflight_sha256"])
        with patch("runners.harbor_job.launch", side_effect=AssertionError):
            for docker in (True, False):
                with self.assertRaisesRegex(Invalid, "approval"):
                    execute(path, "examples/harbor/counter", digest(data), self.root / "never", docker=docker)

    def test_research_without_judge(self):
        """Restrict research and retain deterministic partial credit and possible search fees."""
        summary = self.cli("--goal", "research", "--no-model-judge", "--samples", "5")
        self.assertEqual(summary["tasks"], ["deepsynth/11", "deepsynth/19", "dabstep/dabstep-1274"])
        self.assertEqual(summary["slots"], 30)
        self.assertEqual(summary["excluded"], {"widesearch/widesearch-ws-zh-002": ["no_model_judge"]})
        self.assertNotIn("judge", summary["fees_usd"])
        self.assertIsNone(summary["fees_usd"]["search"])
        policy = summary["benchmarks"]["deepsynth"]
        self.assertEqual((policy["metric"], policy["semantic_fallback"]), ("key_value_f1", "disabled"))

    def test_profiles_and_overlap(self):
        """Verify all curated sizes and first occurrence order across overlapping choices."""
        for profile, count in (("development", 8), ("research", 4), ("no_model_judge", 11),
                               ("no_web_research", 8), ("product_research", 3), ("code_investigation", 2),
                               ("interactive_development", 2), ("test_writing", 6), ("paper_work", 2)):
            summary = preflight(None, None, self.root / profile, profiles=[profile])
            self.assertEqual(summary["task_count"], count)
        summary = self.cli("--profile", "development", "--profile", "test_writing", "--task", "deepsynth/19",
                           "--task", "deepsynth/19")
        self.assertEqual(len(set(summary["tasks"])), 13)
        self.assertEqual(summary["tasks"][-1], "deepsynth/19")
        self.assertEqual(summary["slots"], 26)

    def test_explicit_arms_and_task(self):
        """Keep the native task path and its specific browser prerequisite."""
        write(self.root / "arms.toml", '[[agents]]\nname="pi"\nversion="1.10.0"\nmodel="example/offline"\n')
        summary = self.cli("--task", "swe-lancer/12155_1", "--agents", "arms.toml")
        job = read(self.root / "planned/job.json")
        self.assertEqual(summary["slots"], 1)
        self.assertEqual(summary["blockers"], ["x86_64_browser_support_unverified"])
        self.assertEqual(job["tasks"][0]["path"], "datasets/swe-lancer/12155_1")
        self.assertEqual(job["agents"][0]["kwargs"], {"version": "1.10.0"})
        self.assertNotIn("override_timeout_sec", job["agents"][0])

    def test_unsupported_arm(self):
        """Preserve plugin declarations without exporting a substitute plain Pi job."""
        write(self.root / "plugin.toml", '[[agents]]\nname="pi"\nversion="1.10.0"\nmodel="example/offline"\n'
              'plugins=[{name="freehand", version="0.2.0", grant="on"}]\n')
        summary = self.cli("--no-web-research", "--agents", "plugin.toml")
        self.assertIn("stock_pi_cannot_bind_plugins", summary["blockers"])
        self.assertEqual(summary["slots"], 8)
        self.assertNotIn("search", summary["fees_usd"])
        self.assertNotIn("terminal-bench/live-database-cutover", summary["tasks"])
        self.assertEqual(summary["agents"][0]["plugins"][0]["grant"], "on")
        self.assertFalse((self.root / "planned/job.json").exists())

    def test_additional_services(self):
        """Keep remote service requirements and native outcomes separate from agent input."""
        summary = self.cli("--goal", "product_research", "--goal", "interactive_development",
                           "--goal", "code_investigation", "--goal", "paper_work")
        self.assertEqual(summary["slots"], 18)
        for component in ("paid_page_fetch", "judge", "modal", "company_services", "user_simulator"):
            self.assertIsNone(summary["fees_usd"][component])
        self.assertEqual(summary["benchmarks"]["wandr"]["metric"], "soft_recall_full")
        self.assertEqual(summary["benchmarks"]["theagentcompany"]["metric"], "checkpoint_fraction")
        self.assertIn("multi_turn_simulator_not_configured", summary["blockers"])
        for environment, count in (("docker", 5), ("modal", 4)):
            job = read(self.root / f"planned/job-{environment}.json")
            self.assertEqual(job["environment"], {"type": environment})
            self.assertEqual(len(job["tasks"]), count)
            for task in job["tasks"]:
                self.assertEqual(set(task), {"git_url", "git_commit_id", "path", "source"})

    def test_no_fallback(self):
        """Fail before output on unknown, empty, conflicting, review or unpinned inputs."""
        for options in ({"profiles": ["daily", "typo"]}, {"tasks": []}, {"tasks": ["deepsynth"]},
                        {"tasks": ["replicationbench/replicationbench"]}, {"samples": 0},
                        {"tasks": ["devopsgym/end_to_end_pocketbase__memory-leak"]},
                        {"profiles": ["product_research", "no_model_judge"]},
                        {"profiles": ["no_web_research"], "tasks": ["deepsynth/11"]}):
            with self.subTest(options=options), self.assertRaises(Invalid):
                preflight(None, None, self.root, **options)
        self.assertFalse(list(self.root.iterdir()))
        catalog = load_catalog()
        catalog["sources"]["harbor_datasets"]["commit"] = "main"
        with self.assertRaisesRegex(Invalid, "pinned"):
            git_task(catalog, "deepsynth/11")
        with patch("runners.harbor_catalog.files") as resource:
            resource.return_value.joinpath.return_value.read_bytes.return_value = b"catalog_version: 1"
            with self.assertRaisesRegex(Invalid, "digest"):
                load_catalog()
