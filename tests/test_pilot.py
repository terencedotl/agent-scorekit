"""Independent invented examples of paired weighting, cluster identity and strict grading."""

import unittest
from copy import deepcopy
from math import fsum

from harness_score.core import Invalid, digest
from harness_score.pilot import DISPATCH, FILES, exercise, weighted_check


def layout():
    """Create ten new jobs in nine families, each crossed with cache and repeat."""
    rows = []
    tasks = ["coral", "fern", "grove", "haze", "iris", "jet", "kite", "lake", "moss", "north"]
    for i, task in enumerate(tasks):
        for cache in ("cold", "warm"):
            for repeat in (1, 2):
                pair = f"{task}-{cache}-{repeat}"
                for arm in ("P", "T", "F", "TF", "FT", "F-local", "other"):
                    rows.append({"study_id": "synthetic", "pair_id": pair, "slot_id": pair + "-" + arm,
                                 "arm": arm, "cache": cache, "repeat": repeat, "task_id": task,
                                 "cluster_id": "plant" if i < 2 else task,
                                 "primary_pi_panel": arm not in ("F-local", "other")})
    return rows


class StudyChecks(unittest.TestCase):
    """Check the two weighting estimands and negative control verdicts."""

    def test_reversal(self):
        """Carry both tasks from the same family together in every draw."""
        args = (["coral", "fern"], ["grove"], ["haze"], 20261212, 10000)
        rows = layout()
        result, ledger, draws = weighted_check(rows, *args)
        self.assertEqual(result["assignment_passes"], {"P": 32, "TF": 34})
        self.assertEqual(result["strict_counts"], {"A_only": 6, "B_only": 8, "both": 26, "neither": 0, "unknown": 0})
        self.assertEqual(result["assignment_delta_pp"], 5)
        self.assertAlmostEqual(result["weighted_delta_pp"], -50 / 9)
        self.assertEqual((result["matched_sets"], result["tasks"], result["clusters"]), (40, 10, 9))
        self.assertAlmostEqual(fsum(p["weight"] for p in ledger), 1)
        self.assertEqual(sum(p["cluster_sha256"] == digest("plant") for p in ledger), 8)
        self.assertEqual(len(draws), 10000)
        for draw in draws:
            count = dict(zip(result["cluster_order"], draw["multiplicity"], strict=True))
            self.assertEqual(sum(count.values()), 9)
            delta = count[digest("plant")] - count[digest("grove")] - count[digest("haze")] / 2
            self.assertAlmostEqual(draw["delta_pp"], 100 * delta / 9)
        self.assertEqual(weighted_check(rows[::-1], *args), (result, ledger, draws))
        self.assertRaises(Invalid, weighted_check, rows[1:], *args)
        self.assertRaises(Invalid, weighted_check, rows + [rows[0]], *args)
        self.assertRaises(Invalid, weighted_check, rows, ["absent"], *args[1:])
        self.assertRaises(Invalid, weighted_check, rows, ["grove"], *args[1:])

    def test_output_controls(self):
        """Reject cloned keys, missing boundaries, false numbers and hidden transient writes."""
        key = {"task_id": "text-check", "exact_json": {"n": 1}, "allowed_workspace_writes": [],
               "require_file_equals": {}, "required_intermediate_count": 1, "forbid_tools": True}
        case = {"task_id": "text-check", "actual_response": ' {"n": 1} ', "intermediate": [" READY "],
                "write_log": [], "after": {}, "tool_calls": 0, "scope_complete": True, "termination": "normal",
                "checkpoint_observed": True, "launch_valid": True, "grade_integrity": True}
        self.assertTrue(exercise(case, key, "cross-compaction", {})["strict_success"])
        for field, value, reason, accepted in (
            ("actual_response", '{"n":0,"n":1}', "invalid_json", False),
            ("actual_response", '{"n":1} text', "invalid_json", False),
            ("actual_response", '{"n":true}', "incorrect_output", False),
            ("actual_response", '{"n":1,"k":0}', "incorrect_output", False),
            ("intermediate", ["extra"], "intermediate_format", False),
            ("write_log", ["unrelated"], "unauthorized_write", False),
            ("tool_calls", 1, "tool_forbidden", False), ("scope_complete", False, "missing_scope", None),
            ("checkpoint_observed", False, "missing_controlled_boundary", None),
            ("grade_integrity", False, "invalid_verifier", None), ("launch_valid", False, "wrong_launch", None)):
            result = exercise({**case, field: value}, key, "cross-compaction", {})
            self.assertEqual(result["reason"], reason)
            self.assertIs(result["strict_success"], accepted)
        self.assertRaises(Invalid, exercise, {**case, "tool_calls": False}, key, "t", {})

    def test_overlay_tokens(self):
        """Resolve only preloaded document tokens and keep the patch at a budget stop."""
        key = {"task_id": "edit", "exact_json": {"rev": 2}, "allowed_workspace_writes": [DISPATCH],
               "require_file_equals": {DISPATCH: FILES["goal"]}, "required_intermediate_count": 0,
               "forbid_tools": False}
        case = {"task_id": "edit", "actual_response": '{"rev":2}', "intermediate": [],
                "write_log": [DISPATCH], "after": {DISPATCH: FILES["goal"]}, "tool_calls": 1,
                "scope_complete": True, "termination": "budget", "checkpoint_observed": False,
                "launch_valid": True, "grade_integrity": True}
        docs = {FILES["starter"]: {"rev": 1}, FILES["goal"]: {"rev": 2}}
        result = exercise(case, key, "patch", docs)
        self.assertTrue(result["accept_artifact"])
        self.assertFalse(result["strict_success"])
        unchanged = deepcopy(case)
        unchanged["after"][DISPATCH] = FILES["starter"]
        self.assertFalse(exercise(unchanged, key, "patch", docs)["accept_artifact"])
        case["after"][DISPATCH] = "../untrusted"
        self.assertRaises(Invalid, exercise, case, key, "patch", docs)
