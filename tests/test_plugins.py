"""Synthetic contract checks for an explicit SDK release diagnostic."""

import hashlib
import unittest
from copy import deepcopy
from unittest.mock import patch

from harness_score.core import Invalid, canonical, digest
from runners.plugins import GRANT, challenge, classify, controls, feedback_delta
from runners.snapshots import snapshot


def example(order="FT", active=True):
    """Build an invented native trace with a serialized note and two settled turns."""
    loaded = [{"F": "freehand", "T": "trimmer"}[item] for item in order]
    trimmed = "T" in order
    steps = ["read"] + (["recall_context_image"] if trimmed else []) + ["write"]
    calls = [{"image": i == 0, "reference": trimmed and i > 1, "restored": trimmed and i > 2,
              "usage_markers": 0, "copies": 0} for i in range(len(steps) + 2)]
    modes, runs = [], []
    if active:
        modes.append({"action": "on", "source": "flag", "target": GRANT.split(":")[1],
                      "feedback": "eligible", "reason": None})
        for i in range(2):
            runs.append({"aborted": False, "usage_recorded": True, "feedback": "eligible",
                         "shortened": True, "prepared": i, "payloadNotes": i})
        calls[-1].update(copies=1, usage_markers=1)
    hooks = [k for k in loaded if active or k != "freehand"]
    return {"version": "1.10.0", "effort": "high", "mode": "json", "requested_grant": GRANT if active else None,
            "api": "openai-responses", "provider": "openai", "model": "gpt-6.2-sol", "transport": "sse",
            "loaded": loaded, "events": ["agent_settled"] * 2, "modes": modes, "runs": runs, "calls": calls,
            "requests": len(calls), "actions": steps, "hook_calls": hooks * len(calls),
            "tools": ["read", "write"] + steps[1:-1], "boundary": "in-memory-responses"}


class PinnedReleaseTests(unittest.TestCase):
    """Validate trust boundaries without using installed agents or local plugin sources."""

    def test_grants(self):
        """Reject commands and misplaced grants before starting a host."""
        for arm, flag in (("P", "off"), ("T", GRANT), ("F", "feedback:x/y;id"), ("F", True),
                          ("F", "feedback:x"), ("FTT", None)):
            self.assertRaises(Invalid, challenge, arm, flag)
        self.assertRaises(Invalid, challenge, "TF", GRANT, route="unsupported")
        self.assertRaises(Invalid, challenge, "F", GRANT, route="chat")
        self.assertIn(challenge("F", GRANT, "json"), controls())
        for mode in ("json", "rpc"):
            for flag in ("off", "on", None):
                self.assertIn(challenge("F", flag, mode), controls())

    def test_dispatch_and_copies(self):
        """Require the actual dispatch, read result and final delivery in both orders."""
        for order in ("TF", "FT", "F"):
            trace = example(order)
            spec = challenge(order, GRANT)
            observation = classify(spec, trace)
            self.assertEqual(observation["delivered_copies"], 1)
            self.assertEqual(observation["effective_order"], trace["loaded"])
            self.assertEqual(observation["restored"], "T" in order)
            if "T" in order:
                self.assertIsNone(observation["scripted_recovery"]["autonomous_recall"])
            for field, value in (("events", []), ("hook_calls", []), ("tools", ["read"]),
                                 ("actions", ["write"]), ("version", "0"), ("effort", "off"),
                                 ("loaded", []), ("requested_grant", "on"), ("boundary", "faux-only")):
                self.assertRaises(Invalid, classify, spec, {**trace, field: value})
            for field in ("copies", "usage_markers"):
                changed = deepcopy(trace)
                changed["calls"][-1][field] = 0
                self.assertRaises(Invalid, classify, spec, changed)
            trace["hook_calls"] = None
            self.assertIsNone(classify(challenge(order, GRANT, trace=False), trace)["effective_order"])

    def test_order_mismatch(self):
        """Reject reversed effective handlers even with a matching load order."""
        trace = example("TF")
        trace["hook_calls"] = example("FT")["hook_calls"]
        self.assertRaises(Invalid, classify, challenge("TF", GRANT), trace)

    def test_feedback_witness(self):
        """Withhold isolated feedback effects when only reconstruction or a different route exists."""
        target = example("TF")
        target["mode"] = "rpc"
        for key in ("binary_sha256", "sdk_entry_sha256", "prompt_sha256", "artifact_sha256"):
            target[key] = digest(key)
        for i, call in enumerate(target["calls"]):
            call.update(body_sha256=digest(i), bytes=150)
        local = deepcopy(target)
        local["requested_grant"] = "on"
        local["modes"][0].update(target=None, feedback="local")
        for run in local["runs"]:
            run.update(feedback="local", prepared=0, payloadNotes=0)
        local["calls"][-1].update(copies=0, usage_markers=0, bytes=135, body_sha256=digest("other"))
        records = []
        for trace in (target, local):
            spec = challenge("TF", trace["requested_grant"], "rpc")
            records.append({"status": "completed", "verified": True, "spec": spec, "trace": trace,
                            "challenges_sha256": digest("suite"), "workspace_before_sha256": digest("input"),
                            "measured": classify(spec, trace)})
        self.assertEqual(feedback_delta(*records)["delta_bytes"], 15)
        local["transport"] = "other"
        self.assertFalse(feedback_delta(*records)["comparable"])
        local["transport"] = "sse"
        target["calls"][-1].pop("body_sha256")
        self.assertFalse(feedback_delta(*records)["comparable"])
        target["calls"] = []
        self.assertFalse(feedback_delta(*records)["comparable"])

    def test_chat_control(self):
        """Require a local grant, shortened prompt and no delivered note on the Chat serializer."""
        spec = challenge("F", "on", "rpc", "chat")
        self.assertIn(spec, controls())
        trace = example("F")
        trace.update(mode="rpc", effort="off", provider="deepseek", model="deepseek-flash", api="openai-completions",
                     requested_grant="on", boundary="in-memory-chat")
        trace["modes"][0].update(target=None, feedback="local")
        for run in trace["runs"]:
            run.update(feedback="local", prepared=0, payloadNotes=0)
        self.assertRaises(Invalid, classify, spec, trace)
        trace["calls"][-1].update(copies=0, usage_markers=0)
        self.assertEqual(classify(spec, trace)["feedback"], "local")

    def test_inactive(self):
        """Prevent a loaded but unauthorized plugin from receiving activation credit."""
        off = example("F", False)
        result = classify(challenge("F"), off)
        self.assertIsNone(result["prepared"])
        self.assertEqual(result["delivered_copies"], 0)
        self.assertEqual(result["effective_order"], [])
        off["calls"][-1].update(copies=1, usage_markers=1)
        self.assertRaises(Invalid, classify, challenge("F"), off)

    @patch("runners.snapshots.git")
    def test_locked_objects(self, git):
        """Check plugin layout and content digests using invented local object bytes."""
        from pathlib import Path
        pin = "a" * 40
        pkg = canonical({"name": "pi-freehand-mode", "version": "0.2.0",
                         "pi": {"extensions": ["./src/index.ts"]}})
        blobs = {"package.json": pkg, "src/index.ts": b"// example"}
        tree = b""
        for name, data in blobs.items():
            oid = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
            tree += f"100644 blob {oid} {len(data)}\t{name}\0".encode()
        expected = digest({k: hashlib.sha256(v).hexdigest() for k, v in blobs.items()})
        args = ("freehand", ".", "0.2.0", pin)
        self.assertRaises(Invalid, snapshot, *args[:2], "0.1.0", pin, expected)
        git.assert_not_called()
        sources = [str(Path.cwd()).encode(), pin.encode(), tree, *blobs.values()]
        git.side_effect = sources
        self.assertEqual(snapshot(*args, expected)[1], blobs)
        git.side_effect = sources
        self.assertRaises(Invalid, snapshot, *args, "b" * 64)
        git.side_effect = [*sources[:2], tree.replace(b"100644", b"120000")]
        self.assertRaises(Invalid, snapshot, *args, expected)
        git.side_effect = [*sources[:4], b"different"]
        self.assertRaises(Invalid, snapshot, *args, expected)
