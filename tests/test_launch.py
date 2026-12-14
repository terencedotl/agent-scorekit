"""Host boundary and transcript tests that require no installed host or listener."""

import io
import json
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from harness_score.core import Invalid, canonical
from harness_score.fixtures import fixture
from harness_score.grader import evaluate
from harness_score.ledger import check_receipts
from harness_score.study import freeze
from runners.codex import CATALOG_ALIAS, exchange, response
from runners.__main__ import main
from runners.contract import BINDINGS, EVENTS, bindings, public_case, raw_hash, schedule, supported, task
from runners.hosts import check_trace, run, snapshot, summarize, verify


class LaunchTests(unittest.TestCase):
    """Separate contract-only results from real host operation and independent acceptance."""

    def setUp(self):
        """Use an empty checkout-local directory and a wholly synthetic task."""
        temp = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.files, self.prompt, self.oracle = task(public_case())
        self.plan = schedule(self.oracle)

    def test_bindings(self):
        """Reject installed or disabled targets before staging unsupported Pi combinations."""
        settings = bindings()
        self.assertEqual(settings["new_launches"], 0)
        self.assertFalse(settings["live_authorized"])
        self.assertIsNone(BINDINGS["DSH"]["harbor"])
        self.assertEqual(BINDINGS["DSH"]["harbor_main"], "deepseek-harness")
        self.assertIsNone(BINDINGS["oh-my-pi"]["harbor"])
        for host in BINDINGS:
            self.assertEqual(supported(host, []), host in ("Pi", "Codex"))
        for order in (["Trimmer"], ["FreeHand"], ["FreeHand", "Trimmer"],
                      ["Trimmer", "FreeHand"], [{"name": "FreeHand", "state": "disabled"}], None):
            self.assertFalse(supported("Pi", order))

    @patch("subprocess.Popen", side_effect=AssertionError("Unexpected process"))
    @patch("socket.socket", side_effect=AssertionError("Unexpected connection"))
    def test_inert_agents(self, _socket, _process):
        """Require pinned native and CommandAgent shapes without jobs, prompts or credentials."""
        with patch("sys.stdout", io.StringIO()):
            self.assertEqual(main(["bindings", "--out", str(self.root)]), 0)
        names = bindings()["configuration_only"]
        self.assertEqual(names, ["frontier-agents.json", "harbor-agents.json"])
        frontier, harbor = [json.loads((self.root / n).read_text()) for n in names]
        self.assertEqual(harbor, {"agents": [{"name": "pi", "kwargs": {"version": "1.10.0"}},
                                             {"name": "codex", "kwargs": {"version": "0.177.3"}},
                                             {"name": "mcode", "kwargs": {"version": "0.8.8"}}]})
        for row in harbor["agents"] + frontier["agents"]:
            self.assertNotIn("version", row)
            self.assertTrue(row["kwargs"]["version"])
        self.assertEqual(set(frontier), {"agents"})
        expected = [("oh-my-pi", "19.5.1", "omp --print --mode json"),
                    ("deepseek-harness", "0.2.2-rc.5", "dsh --profile headless --json")]
        for row, (name, pin, run_command) in zip(frontier["agents"], expected, strict=True):
            self.assertEqual(set(row), {"import_path", "kwargs"})
            options = row["kwargs"]
            self.assertEqual(set(options), {"version", "harness", "install", "run"})
            self.assertEqual(options["version"], pin)
            self.assertEqual(options["harness"], name)
            self.assertEqual(row["import_path"], "adapters.command_agent:CommandAgent")
            for key in ("install", "run"):
                self.assertIsInstance(options[key], list)
                self.assertTrue(all(isinstance(x, str) and x for x in options[key]))
            self.assertEqual(options["install"], ["command -v " + run_command.split()[0] + " >/dev/null"])
            run = options["run"]
            self.assertEqual(run[0], 'test "${HARNESS_OFFLINE_ONLY:-}" = "1" || exit 78')
            self.assertEqual(run[1], 'test -r "$INSTRUCTION_FILE" || exit 66')
            if name == "oh-my-pi":
                self.assertEqual(run[2:], ['prompt=$(cat -- "$INSTRUCTION_FILE" && printf .) || exit 66',
                                           'omp --print --mode json -- "${prompt%.}"'])
            else:
                self.assertEqual(run[2:], ['dsh --profile headless --json -- - <"$INSTRUCTION_FILE"'])

    @patch("subprocess.Popen", side_effect=AssertionError("Unexpected launch"))
    @patch("runners.isolation.shutil.which", return_value=None)
    def test_absent_hosts(self, _path, _process):
        """Reconcile two unstarted slots without substitution or guessed usage."""
        directory = self.root / "absent"
        records, report = run(directory, public_case())
        self.assertEqual(summarize(records, report)["new_launches"], 0)
        self.assertTrue(all(r["status"] == "unstarted" and r["resources"]["requests"] is None
                            for r in report["attempts"]))
        self.assertEqual(verify(directory)["new_launches"], 0)
        self.assertRaises(Invalid, summarize, [records[0], records[0]], report)
        records[0]["started"] = True
        self.assertRaises(Invalid, summarize, records, report)
        self.assertRaises(FileExistsError, run, directory, public_case())

    def test_no_forged_real_receipt(self):
        """Reject the synthetic actor even after rebinding it to a different plan."""
        for key, value in (("synthetic", False), ("stage", "held-out")):
            draft = deepcopy(self.plan["plan"])
            draft[key] = value
            self.assertRaises(Invalid, freeze, draft)
        envelope, receipts, *_ = fixture("harness", 2)
        draft = deepcopy(envelope["plan"])
        draft.update(synthetic=False, stage="held-out")
        for arm in draft["arms"].values():
            arm["provider"] = "other"
        bound = freeze(draft)
        for actor in ("offline-host-Pi", "offline-host-Codex", "toy-runner"):
            row = {**receipts[0], "plan_sha256": bound["sha256"], "actor": actor}
            self.assertRaises(Invalid, check_receipts, bound, [row])

    def test_contaminated_starter(self):
        """Stop before runtime detection when staging already contains a completed answer."""
        def replaced(*args):
            """Return the correct state with the original claimed workspace identifier."""
            case = self.oracle["cases"][0]
            return {**case["starter"], **case["goal"]}, case["definition"]["workspace_sha256"]

        with (patch("runners.hosts.snapshot", replaced),
              patch("runners.hosts.runtime", side_effect=AssertionError("Unexpected launch"))):
            self.assertRaises(Invalid, run, self.root / "contaminated", public_case())

    def test_scope_and_revision(self):
        """Catch extra writes, wrong revision, unchanged state and a symlink substitution."""
        case = self.oracle["cases"][0]
        for name, contents in self.files.items():
            (self.root / name).write_text(contents)
        state, _ = snapshot(self.root, self.files, None)
        self.assertFalse(evaluate(case, state)["functional"])
        target = self.root / "dispatch.json"
        reply = case["goal"]["reply"]
        for rev, correct in [(9, False), (10, True)]:
            target.write_text(json.dumps({**case["goal"]["dispatch"], "rev": rev}))
            state, _ = snapshot(self.root, self.files, reply)
            self.assertEqual(evaluate(case, state)["functional"], correct)
        (self.root / "other").write_text("not allowed")
        state, _ = snapshot(self.root, self.files, reply)
        self.assertTrue(evaluate(case, state)["critical"])
        target.unlink()
        target.symlink_to(self.root / "other")
        self.assertRaises(Invalid, snapshot, self.root, self.files, reply)

    def test_terminal_and_identity(self):
        """Disallow a missing terminal, false task input or unexpected plugin despite exit zero."""
        for host, events in EVENTS.items():
            good = {"session_sha256": "0" * 64, "turn_sha256": "1" * 64, "plugins": [],
                    "events": events, "process_exit": 0, "requests": 2, "reply": public_case()[-1],
                    "prompt_sha256": raw_hash(self.prompt.encode())}
            check_trace(host, good, self.prompt)
            for key, value in (("events", events[:-1]), ("events", []), ("process_exit", 1),
                               ("prompt_sha256", "2" * 64), ("plugins", ["reviewer"])):
                self.assertRaises(Invalid, check_trace, host, {**good, key: value}, self.prompt)

    def test_rpc_continuity(self):
        """Match the real protocol projection and fail closed on thread and turn substitutions."""
        flags = dict.fromkeys(("plugins", "apps", "shell_tool", "multi_agent", "shell_snapshot"), False)
        events = [
            {"id": 1, "result": {}},
            {"id": 4, "result": {"config": {"model_provider": "offline", "features": flags}}},
            {"id": 2, "result": {"thread": {"id": "a"}, "model": CATALOG_ALIAS,
                                 "modelProvider": "offline", "cwd": str(self.root), "instructionSources": []}},
            {"method": "thread/started", "params": {"thread": {"id": "a"}}},
            {"id": 3, "result": {"turn": {"id": "b", "status": "inProgress"}}},
            {"method": "turn/started", "params": {"threadId": "a", "turn": {"id": "b"}}},
            {"method": "turn/completed", "params": {"threadId": "a", "turn": {
                "id": "b", "status": "completed", "error": None}}}]
        for failure in ("thread", "turn", "failure", "missing", "leak", "plugin"):
            messages = deepcopy(events)
            if failure == "thread":
                messages[-1]["params"]["threadId"] = "other"
            elif failure == "turn":
                messages[-1]["params"]["turn"]["id"] = "other"
            elif failure == "failure":
                messages[-1]["params"]["turn"]["status"] = "failed"
            elif failure == "missing":
                messages.pop()
            elif failure == "leak":
                messages[2]["result"]["instructionSources"] = ["reviewer"]
            else:
                messages[1]["result"]["config"]["features"]["plugins"] = True
            proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(
                b"".join(canonical(row) + b"\n" for row in messages)))
            self.assertRaises(Invalid, exchange, proc, self.root, self.prompt, {})

    def test_local_provider(self):
        """Prescribe an edit without writing an answer or accessing any oracle."""
        self.assertIn(b"apply_patch", response(self.prompt, True))
        self.assertNotIn(b"apply_patch", response(self.prompt, False))
        self.assertNotIn("goal", self.prompt)
        self.assertFalse(list(self.root.iterdir()))
        changed = list(public_case())
        changed[1] += "*** Delete File: other\n"
        self.assertRaises(ValueError, task, changed)
        self.assertEqual(len({s["input_sha256"] for s in self.plan["slots"]}), 1)

    @patch("runners.hosts.runtime", return_value=(None, None, {}))
    @patch("runners.hosts.codex", side_effect=Invalid("Bad transcript"))
    @patch("runners.hosts.pi", side_effect=subprocess.TimeoutExpired("pi", 1))
    def test_attempted_failures(self, _pi, _codex, _runtime):
        """Retain a timeout and an evidence fault without inventing successful launches."""
        records, report = run(self.root / "stops", public_case())
        rows = {row["arm"]: row for row in report["attempts"]}
        self.assertEqual(rows["Pi"]["status"], "timeout")
        self.assertFalse(rows["Pi"]["strict"])
        self.assertIsNone(rows["Pi"]["resources"]["tokens"])
        self.assertIsNone(rows["Codex"]["strict"])
        self.assertEqual(summarize(records, report)["new_launches"], 0)
