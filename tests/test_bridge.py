"""Invented preflight and calibration records for the archive boundary."""

import hashlib
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from harness_score.bridge import (CURRENT, CURRENT_PANELS, FLASH_AMOUNTS, FLASH_COUNTERS, HOOKS, MEMBERS, PANELS, PI,
                                  PRODUCTS, aggregate_check, bridge, historical_systems, preflight)
from harness_score.core import Invalid, canonical, digest, read


def mock_rules():
    """Create declarative settings with no authorization or operating budget."""
    return {
        "version": "toy", "status": "proposed_before_outcome_collection", "scoring_unit": "toy",
        "rollup": "toy", "activation_gates": ["check"], "planned_budget": {"approved_usd": 0},
        "primary": {"panel": "R", "reference": "P", "candidate": "TF", "reverse": "FT",
                    "comparisons": ["P", "T", "F"], "formal_requires_frozen_held_out_tasks": True,
                    "quality_margin_pp": 4, "min_saving_fraction": 0.2, "one_sided_family_error": 0.03,
                    "family_size": 3},
        "uncertainty": {"paired": True, "guard_against_degenerate_intervals": True,
                        "primary_undefined_draws_allowed": 0, "seed": 1, "diagnostic_resamples": 20,
                        "confirmatory_resamples": 50}, "objectives": {}, "red_lines": [],
        "preflight_only_exclusions": [], "unknown_policy": "toy", "launch_template": "inert",
    }


def mock_slot(panel, arm, cache, repeat, position, order):
    """Define one new toy task on a tiny, counterbalanced panel."""
    native = panel == "N"
    block = f"{panel}/toy/{cache}"
    pair = f"{block}/{repeat}"
    product = PRODUCTS[arm][1] if arm in PRODUCTS else {"S": "piSol", "C": "piClm"}.get(panel, "pi")
    code = "" if arm in PRODUCTS or arm.startswith("P") else arm.removesuffix("-local").replace("+", "")
    return {
        "slot_id": pair + "/" + arm, "study_id": "toy-proposal",
        "track": "native" if native else "fixed_model", "scenario": panel, "block_id": block,
        "task_id": "toy", "cluster_id": "toy-group", "variant": "blue", "repeat": repeat,
        "pair_id": pair, "arm": arm, "run_order": order,
        "harness": PRODUCTS[arm][0] if arm in PRODUCTS else "pi", "harness_version": "toy-v1",
        "plugins": [{"name": HOOKS[k], "version": "toy-v1", "revision": digest(k)[:40]} for k in code],
        "model": None if native else "toy", "route": None if native else "toy/offline",
        "effort": None if native else "tiny", "cache": cache, "input_sha256": digest("toy-input"),
        "grader_id": "toy-grade", "config": {
            "profile": arm, "product": product, "tools": "stock-safe" if native else "controlled",
            "entry": "product-interactive" if native else (
                "controlled-native-client" if arm in PRODUCTS else "bound-interactive-sdk"),
            "trimmer_codex_sse": panel == "A" and "T" in arm,
            "dsh_provider": "llm-pi-ai" if arm == "DSH" and not native else None,
            "manual_checkpoint": False, "prewarm": cache == "warm",
        },
        "block_position": position, "modality": "text", "primary_pi_panel": panel == "R" and arm in PI,
        "allocation": "conditional_preflight", "authorized": False,
    }


def mock_panels():
    """Return all seven shapes with a single invented workload."""
    rows = []
    for panel, arms in PANELS.items():
        for position, cache in enumerate(("cold", "warm", "warm", "cold"), 1):
            repeat = 1 if position <= 2 else 2
            for order, arm in enumerate(sorted(arms, reverse=repeat == 2), 1):
                rows.append(mock_slot(panel, arm, cache, repeat, position, order))
    return rows


def mock_history():
    """Generate four historical-shaped rows with a deliberately stopped good patch."""
    plans, attempts, checks = [], [], []
    for repeat, order in enumerate((("MCode", "F"), ("F", "MCode")), 1):
        for position, arm in enumerate(order, 1):
            f = arm == "F"
            budget = f and repeat == 2
            row = mock_slot("R", arm, "cold", repeat, repeat, position)
            for key in ("authorized", "block_position", "primary_pi_panel", "modality"):
                del row[key]
            row.update(study_id="toy-history", block_id="toy", cluster_id="toy", scenario="earlier",
                       allocation="historical-frozen", cache="observed-uncontrolled",
                       eligible_for_outcome_ranking=False, config={
                           "starter_sha256": digest("starter"), "declared_tools": ["toy"],
                           "system_bytes": 10, "schema_bytes": 8, "max_posts": 1,
                           "max_output_total": 10, "max_catalog_usd": 1,
                           "thinking": "explicit-enabled" if f else "provider-default"})
            plans.append(row)
            actual = {k: row[k] for k in ("harness", "harness_version", "model", "route", "effort", "cache")}
            actual.update(served_model=None, loaded_plugins=row["plugins"], effective_context_order=None,
                          order_evidence=None, freehand_confirmed=True if f else None,
                          docs_shortened=True if f else None, feedback_mode="local_only" if f else "absent",
                          usage_notes_prepared=0 if f else None, usage_note_copies=0 if f else None,
                          thinking_wire="enabled" if f else "default", declared_max_tokens=[10])
            measured = {**dict.fromkeys(FLASH_COUNTERS, 0), **dict.fromkeys(FLASH_AMOUNTS),
                        "posts": 1, "sse_completed": 1, "network_dispatches": 1,
                        "input": 7, "uncached": 5, "cache_read": 2, "output": 3, "tokens": 10,
                        "reasoning": 1, "elapsed_seconds": 3, "catalog_usd": 0.01}
            attempts.append({"slot_id": row["slot_id"], "actual": actual, "resources": measured,
                             "source": digest(row), "started": True, "status": "budget" if budget else "completed",
                             "stop_reason": "budget" if budget else "stop"})
            checks.append({"slot_id": row["slot_id"], "grader_id": "toy-grade", "independent_of_agent": True,
                           "verified_patch": True, "all_tests": True, "primary_passed": 2,
                           "primary_total": 2, "strict_success": not budget, "decision_eligible": False})
    return plans, attempts, checks


def mock_oracle():
    """Supply synthetic aggregates with a known negative reverse interaction."""
    return {"id": "factorial", "n_per_arm": 10, "arm_fields": ["accepted", "spent_usd", "elapsed_seconds"],
            "arms": {"P": [4, 8, 40], "T": [6, 6, 30], "F": [5, 7.5, 40],
                     "TF": [7, 7, 35], "FT": [6, 3, 24]},
            "expected": {"observed_frontier": ["TF", "FT"], "TF_index_over_P": 200,
                         "order_TF_minus_FT_pp": 10, "formal_choice": None,
                         "quality_interaction_pp": {"TF": 0, "FT": -10},
                         "spend_per_assignment_interaction_usd": {"TF": 0.15, "FT": -0.25},
                         "cost_per_acceptance": {"P": 2, "T": 1, "F": 1.5, "TF": 1, "FT": 0.5},
                         "seconds_per_acceptance": {"P": 10, "T": 5, "F": 8, "TF": 5, "FT": 4}}}


class BridgeTests(unittest.TestCase):
    """Test the bounded preflight and descriptive calibration adapter."""

    def test_separation(self):
        """Read an explicit archive and keep proposed and observed slots disjoint."""
        plans, attempts, checks = mock_history()
        content = {"slots": mock_panels(), "rules": mock_rules(), "oracle": [mock_oracle()],
                   "plan": plans, "attempts": attempts[::-1], "checks": checks[::-1]}
        with tempfile.TemporaryDirectory(dir=".") as directory:
            root = Path(directory)
            archive = root / "fixture.zip"
            with zipfile.ZipFile(archive, "w") as z:
                for key, path in MEMBERS.items():
                    data = content[key]
                    payload = b"\n".join(map(canonical, data)) if path.endswith(".jsonl") else canonical(data)
                    z.writestr(path, payload)
                z.writestr("ignored.py", "never execute this")
            receipt = bridge(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), root)
            self.assertFalse(receipt["authorized"])
            self.assertIsNone(receipt["prospective_results"])
            self.assertEqual(receipt["historical_slots"], 4)
            self.assertFalse((root / "ignored.py").exists())
            report = read(root / "report.json")
            self.assertIsNone(report["preflight"]["panels"]["N"]["route"])
            self.assertFalse(report["preflight"]["rules"]["applied"])
            self.assertEqual(len((root / "attempts.jsonl").read_text().splitlines()), 4)
            self.assertEqual(len((root / "slots.jsonl").read_text().splitlines()), len(content["slots"]))
            arm = report["historical"]["arms"]["F"]
            self.assertEqual((arm["accepted"], arm["functional"]), (1, 2))
            self.assertEqual(arm["resources"]["tokens"]["per_acceptance"], 20)
            self.assertIsNone(arm["resources"]["actual_bill_usd"]["total"])
            self.assertIsNone(report["synthetic_reference"]["paired_inference"])
            self.assertEqual(report["synthetic_reference"]["interaction_pp"]["FT"], -10)

    def test_preflight_mismatch(self):
        """Reject fabricated approval, missing pairs, binding drift or incorrect order."""
        rows = mock_panels()
        for bad in (rows[:-1], rows + [rows[0]]):
            self.assertRaises(Invalid, preflight, bad, mock_rules())
        for key, value in (("authorized", True), ("block_position", 9), ("run_order", True),
                           ("cluster_id", "other"), ("cache", "warm"), ("input_sha256", "0" * 64),
                           ("route", "other/route"), ("harness_version", "new")):
            modified = deepcopy(rows)
            next(r for r in modified if r["arm"] == "TF")[key] = value
            self.assertRaises(Invalid, preflight, modified, mock_rules())
        next(r for r in rows if r["arm"] == "TF")["plugins"].reverse()
        self.assertRaises(Invalid, preflight, rows, mock_rules())

    def test_bad_calibration(self):
        """Reject changed starters, crossed orders, self-grading and duplicate usage."""
        for part, key, value in ((0, "run_order", 2), (1, "started", False), (2, "independent_of_agent", False)):
            data = mock_history()
            data[part][0][key] = value
            self.assertRaises(Invalid, historical_systems, *data)
        plans, attempts, checks = mock_history()
        plans[0]["config"]["starter_sha256"] = digest("unmatched")
        self.assertRaises(Invalid, historical_systems, plans, attempts, checks)
        case = mock_oracle()
        case["expected"]["TF_index_over_P"] = 1
        self.assertRaises(Invalid, aggregate_check, case)


def release_fixture():
    """Create an independent one-task design with toy release hashes and RPC grants."""
    plugins = {k: {"name": v, "version": "0.2.0" if k == "F" else "toy-v1",
                   "revision": digest(k)[:40]} for k, v in HOOKS.items()}
    panels, treatments, products, rows = {}, {}, {}, []
    for group, arms in CURRENT_PANELS.items():
        for position, cache in enumerate(("cold", "warm", "warm", "cold"), 1):
            repeat = 1 if position <= 2 else 2
            for order, arm in enumerate(sorted(arms, reverse=repeat == 2), 1):
                row = mock_slot(group, arm, cache, repeat, position, order)
                for key in ("slot_id", "block_id", "pair_id"):
                    row[key] = "fh020/" + row[key]
                cfg = row["config"]
                host = cfg["product"]
                products[host] = {"harness": row["harness"], "version": row["harness_version"],
                                  "revision": digest(host)[:40], "distribution": "sample"}
                if group in ("R", "A", "D", "X") and host == "pi":
                    cfg["entry"] = "sdk-rpc-binding"
                if host.startswith("pi"):
                    panels[group] = {**{k: row[k] for k in ("track", "route", "model", "effort")},
                                     "condition": group, "scope": ["toy"] if group == "X" else "all",
                                     "entry": cfg["entry"], "tools": cfg["tools"],
                                     "arms": sorted(arms), "question": "sample"}
                codes = [next(k for k in HOOKS if HOOKS[k] == p["name"]) for p in row["plugins"]]
                row["plugins"] = [deepcopy(plugins[k]) for k in codes]
                settings = treatments.setdefault(arm, {"host": host, "plugin_ids": codes, "config": {}})["config"]
                for code in codes:
                    if code == "T":
                        settings["trimmer"] = {"trimTextResults": "+" in arm}
                    elif code == "F":
                        if group == "N":
                            flag, feedback = None, "tui-confirm-and-observe"
                            grant = {"mode": "tui", "has_ui": True, "confirm": True,
                                     "command": "/freehand-mode on", "require_builtin_prompt": True}
                        else:
                            flag = "on" if group == "D" or "-" in arm else "feedback:toy/toy"
                            feedback = "local" if flag == "on" else "eligible"
                            grant = {"mode": "rpc", "has_ui": False, "flag_before_first_binding": flag,
                                     "expected_feedback": feedback, "require_builtin_prompt": True}
                        settings.setdefault("freehand_by_panel", {})[group] = grant
                        cfg.update(freehand_mode=grant["mode"], freehand_launch_flag=flag,
                                   freehand_expectation=feedback)
                    else:
                        settings["sol" if code == "S" else "clm"] = {}
                rows.append(row)
    return rows, {"study_id": "toy-proposal", "cutoff_utc": "sample", "stage": "conditional_pilot",
                  "execution_authorized": False, "authorized_incremental_spend_usd": 0,
                  "products": products, "arms": treatments, "plugins": plugins, "panels": panels,
                  "randomization": {"seed": 5, "method": "example", "cache_levels": ["cold", "warm"],
                                    "repeats": [1, 2]}, "restrictions": {}}


class ReleaseBridgeTests(unittest.TestCase):
    """Check a version-separated conditional release with local controls."""

    def test_no_pooling(self):
        """Read only the requested members and return neither calibration nor actual exposures."""
        rows, profiles = release_fixture()
        with tempfile.TemporaryDirectory(dir=".") as d:
            root = Path(d)
            archive = root / "sample.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr(CURRENT["slots"], b"\n".join(map(canonical, rows)))
                z.writestr(CURRENT["profiles"], canonical(profiles))
                z.writestr(MEMBERS["slots"], b"unrelated")
            pin = hashlib.sha256(archive.read_bytes()).hexdigest()
            result = bridge(archive, pin, root, "freehand-0.2")
            self.assertEqual(result["matched_sets"], 28)
            self.assertEqual((result["primary_core"], result["primary_with_local"]), (20, 32))
            self.assertEqual(result["panels"]["X"], 40)
            self.assertFalse(result["authorized"])
            self.assertIsNone(read(root / "report.json")["historical"])
            self.assertFalse((root / "attempts.jsonl").exists())
            self.assertRaises(Invalid, bridge, archive, "0" * 64, root, "freehand-0.2")
            self.assertRaises(Invalid, bridge, archive, pin, root, "design")

    def test_profile_conflicts(self):
        """Reject swapped builds, grants, grant sources, cohorts, budget and profile order."""
        for mutation in ("order", "version", "approval", "budget", "rpc", "local", "grant",
                         "projection", "revision", "product", "panel", "route", "ui", "mixed"):
            rows, profiles = release_fixture()
            tf = next(r for r in rows if r["scenario"] == "R" and r["arm"] == "TF")
            settings = profiles["arms"]["TF"]["config"]
            if mutation == "order":
                profiles["arms"]["TF"]["plugin_ids"].reverse()
            elif mutation == "version":
                profiles["plugins"]["F"]["version"] = "0.1.0"
            elif mutation == "approval":
                profiles["execution_authorized"] = True
            elif mutation == "budget":
                profiles["authorized_incremental_spend_usd"] = False
            elif mutation == "rpc":
                tf["config"]["freehand_mode"] = "tui"
            elif mutation == "local":
                next(r for r in rows if r["arm"] == "F-local")["config"]["freehand_launch_flag"] = "off"
            elif mutation == "grant":
                settings["freehand_by_panel"]["R"]["flag_before_first_binding"] = "feedback:toy/other"
            elif mutation == "projection":
                settings["trimmer"]["trimTextResults"] = True
            elif mutation == "revision":
                profiles["plugins"]["T"]["revision"] = digest("newer")[:40]
            elif mutation == "product":
                profiles["products"]["pi"]["version"] = "newer"
            elif mutation == "panel":
                profiles["panels"]["R"]["arms"].remove("F-local")
            elif mutation == "route":
                profiles["panels"]["A"]["route"] = "alternate/path"
            elif mutation == "ui":
                settings["freehand_by_panel"]["N"]["confirm"] = 1
            else:
                self.assertRaises(Invalid, preflight, rows, mock_rules(), profiles=profiles)
                continue
            with self.subTest(mutation=mutation):
                self.assertRaises(Invalid, preflight, rows, profiles=profiles)
