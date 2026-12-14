"""Validate a conditional design and a separate historical system calibration."""

import re
from collections import Counter, defaultdict
from math import isclose
from pathlib import Path

from . import VERSION
from .analysis import describe, pairs
from .core import (archive_members, array, boolean, digest, fields, number, parse, require,
                   sha, slot_index, tag, write)
from .inference import contrast, effects, frontier, pair_metrics
from .report import fmt, table

MEMBERS = {"slots": "design/plan.jsonl", "rules": "design/rules.json",
           "plan": "calibration/flash/plan.jsonl", "attempts": "calibration/flash/attempts.jsonl",
           "checks": "calibration/flash/checks.jsonl", "oracle": "oracle/decision-cases.json"}
CURRENT = {"slots": "freehand-0.2/plan.jsonl", "profiles": "freehand-0.2/profiles.json"}
PI = {"P", "T", "F", "TF", "FT"}
PRODUCTS = {"Codex": ("codex", "codex"), "MCode": ("minimax-code", "mcode"),
            "OMP": ("oh-my-pi", "omp"), "DSH": ("deepseek-harness", "dsh")}
PANELS = {"R": PI | PRODUCTS.keys(), "A": PI | {"Codex"}, "D": PI | {"MCode", "OMP", "DSH"},
          "N": PI | PRODUCTS.keys(), "S": {"P13", "S"}, "C": {"P18", "C"},
          "X": {"T", "T+", "TF", "T+F", "FT", "FT+"}}
LOCAL = {"F-local", "TF-local", "FT-local"}
CURRENT_PANELS = {**PANELS, "R": PANELS["R"] | LOCAL,
                  "X": PANELS["X"] | {"TF-local", "FT-local", "T+F-local", "FT+-local"}}
GRANT_FIELDS = ("freehand_mode", "freehand_launch_flag", "freehand_expectation")
HOOKS = {"T": "pi-session-trimmer", "F": "pi-freehand-mode", "S": "sol-pi", "C": "@lolipopshock/pi-clm"}
COMMON = ("slot_id", "study_id", "track", "scenario", "block_id", "task_id", "cluster_id",
          "variant", "repeat", "pair_id", "arm", "run_order", "harness", "harness_version",
          "plugins", "model", "route", "effort", "cache", "input_sha256", "grader_id", "config",
          "allocation")
CONTROLS = ("harness", "harness_version", "model", "route", "effort", "cache")
FLASH_COUNTERS = ("posts", "sse_completed", "retries", "count_probes_blocked", "json_bytes",
                  "response_bytes", "tool_calls", "read", "bash", "edit", "write", "tool_errors",
                  "input", "uncached", "cache_read", "cache_write", "output", "reasoning", "tokens",
                  "missing_usage", "network_dispatches", "compactions")
FLASH_AMOUNTS = ("elapsed_seconds", "tool_seconds", "catalog_usd", "time_band_estimate_usd",
                 "actual_bill_usd", "active_seconds", "all_in_usd")


def check_common(row, versions):
    """Check repeat, input identity, declared bindings and exact plugin permutations."""
    for key in ("study_id", "task_id", "cluster_id", "grader_id", "variant", "harness_version"):
        tag(row[key])
    number(row["repeat"], integer=True, low=1, high=2)
    number(row["run_order"], integer=True, low=1)
    sha(row["input_sha256"])
    arm = tag(row["arm"])
    require(row["harness"] == PRODUCTS.get(arm, ("pi",))[0], "Mismatched harness")
    if row["track"] == "native":
        require(all(row[k] is None for k in ("model", "effort", "route")), "Unexpected native binding")
    else:
        require(row["track"] == "fixed_model", "Unknown study track")
        tag(row["model"])
        tag(row["effort"])
        require(type(row["route"]) is str and re.fullmatch(r"[A-Za-z0-9-]+(/[A-Za-z0-9-]+)+", row["route"]),
                "Unsafe route identifier")
    code = "" if arm in PRODUCTS or arm.startswith("P") else arm.removesuffix("-local").replace("+", "")
    plugins = array(row["plugins"], empty=True)
    require(all(k in HOOKS for k in code) and len(plugins) == len(code), "Invalid plugin count")
    for k, plugin in zip(code, plugins, strict=True):
        fields(plugin, ("name", "version", "revision"))
        tag(plugin["version"])
        require(plugin["name"] == HOOKS[k] and type(plugin["revision"]) is str
                and re.fullmatch("[a-f0-9]{40}", plugin["revision"])
                and versions.setdefault(k, plugin) == plugin, "Wrong plugin order or mixed builds")


def rules_summary(rules):
    """Read prospective thresholds as data without executing or applying another decision rule."""
    fields(rules, ("version", "status", "scoring_unit", "rollup", "activation_gates", "planned_budget",
                   "primary", "uncertainty", "objectives", "red_lines", "preflight_only_exclusions",
                   "unknown_policy", "launch_template"))
    policy, uncertainty, budget = rules["primary"], rules["uncertainty"], rules["planned_budget"]
    require(rules["status"] == "proposed_before_outcome_collection" and number(budget["approved_usd"]) == 0
            and policy["formal_requires_frozen_held_out_tasks"] is True
            and [policy[k] for k in ("panel", "reference", "candidate", "reverse")] == ["R", "P", "TF", "FT"]
            and policy["comparisons"] == ["P", "T", "F"] and uncertainty["paired"] is True
            and uncertainty["guard_against_degenerate_intervals"] is True
            and number(uncertainty["primary_undefined_draws_allowed"], integer=True) == 0,
            "Unsupported design rules or authorization status")
    return {"sha256": digest(rules), "version": tag(rules["version"]), "approved_usd": 0,
            "pending_gates": len(array(rules["activation_gates"])), "applied": False,
            "primary_panel": "R", "comparisons": policy["comparisons"], "candidate": "TF",
            "margin_pp": number(policy["quality_margin_pp"], high=100),
            "min_saving": number(policy["min_saving_fraction"], high=1),
            "one_sided_family_error": number(policy["one_sided_family_error"], high=1),
            "family_size": number(policy["family_size"], integer=True, low=1),
            "guarded": True, "primary_undefined_draws_allowed": 0,
            **{k: number(uncertainty[k], integer=True) for k in
               ("seed", "diagnostic_resamples", "confirmatory_resamples")}}


def profile_summary(profiles):
    """Validate the inactive release roster and its declared treatment and panel coverage."""
    fields(profiles, ("study_id", "cutoff_utc", "stage", "execution_authorized",
                      "authorized_incremental_spend_usd", "products", "plugins", "arms", "panels",
                      "randomization", "restrictions"))
    rand = fields(profiles["randomization"], ("seed", "method", "cache_levels", "repeats"))
    require(profiles["stage"] == "conditional_pilot" and profiles["execution_authorized"] is False
            and number(profiles["authorized_incremental_spend_usd"]) == 0
            and rand["cache_levels"] == ["cold", "warm"]
            and [number(n, integer=True) for n in array(rand["repeats"])] == [1, 2],
            "Unsupported release status or allocation")
    fields(profiles["products"], ("pi", "piSol", "piClm", "codex", "mcode", "omp", "dsh"))
    for product in profiles["products"].values():
        fields(product, ("harness", "version", "revision", "distribution"), ("archive_sha256",))
        if product["revision"] is None:
            sha(product.get("archive_sha256"))
        else:
            require(re.fullmatch("[a-f0-9]{40}", product["revision"]), "Missing host revision")
    fields(profiles["plugins"], HOOKS)
    require(profiles["plugins"]["F"]["version"] == "0.2.0", "Wrong FreeHand cohort")
    fields(profiles["arms"], set.union(*CURRENT_PANELS.values()))
    fields(profiles["panels"], CURRENT_PANELS)
    for key, expected in CURRENT_PANELS.items():
        panel = fields(profiles["panels"][key], ("track", "model", "route", "effort", "condition", "scope",
                                                 "tools", "entry", "arms", "question"))
        require(panel["condition"] == key and set(array(panel["arms"])) == expected
                and len(panel["arms"]) == len(expected), "Incorrect profile arm set")
    return {"sha256": digest(profiles), "seed": number(rand["seed"], integer=True), "applied": False,
            "approved_usd": 0, "stage": profiles["stage"]}


def check_profile(row, profiles, product):
    """Cross-check the actual declaration against panel, ordered versions and intended grant."""
    cfg, arm, panel = row["config"], row["arm"], row["scenario"]
    spec = profiles["panels"][panel]
    treatment = fields(profiles["arms"][arm], ("host", "plugin_ids", "config"))
    host = profiles["products"][product]
    ids = array(treatment["plugin_ids"], empty=True)
    require(row["study_id"] == profiles["study_id"] and treatment["host"] == product
            and host["harness"] == row["harness"] and host["version"] == row["harness_version"]
            and all(row[k] == spec[k] for k in ("track", "model", "route", "effort"))
            and cfg["tools"] == spec["tools"] and (arm in PRODUCTS or cfg["entry"] == spec["entry"])
            and row["plugins"] == [profiles["plugins"][k] for k in ids],
            "Mismatched product, panel or ordered revision")
    settings = fields(treatment["config"], [{"F": "freehand_by_panel", "T": "trimmer",
                                             "S": "sol", "C": "clm"}[k] for k in ids])
    if "T" in ids:
        require(settings["trimmer"]["trimTextResults"] is ("+" in arm), "Incorrect projection control")
    if "F" not in ids:
        return
    grants = settings["freehand_by_panel"]
    fields(grants, [k for k, arms in CURRENT_PANELS.items() if arm in arms])
    if panel == "N":
        mode, flag, feedback = "tui", None, "tui-confirm-and-observe"
        expected = {"mode": mode, "has_ui": True, "confirm": True, "command": "/freehand-mode on",
                    "require_builtin_prompt": True}
    else:
        local = panel == "D" or arm.endswith("-local")
        mode, feedback = "rpc", "local" if local else "eligible"
        flag = "on" if local else f"feedback:{spec['route'].split('/')[0]}/{spec['model']}"
        expected = {"mode": mode, "has_ui": False, "flag_before_first_binding": flag,
                    "expected_feedback": feedback, "require_builtin_prompt": True}
    require(digest(grants[panel]) == digest(expected)
            and tuple(cfg[k] for k in GRANT_FIELDS) == (mode, flag, feedback), "Incorrect FreeHand grant")


def preflight(rows, rules=None, *, profiles=None):
    """Validate complete counterbalanced blocks, same-build controls and missing bindings."""
    current = profiles is not None
    require(current == (rules is None), "Select exactly one preflight design")
    summary = profile_summary(profiles) if current else rules_summary(rules)
    roster = CURRENT_PANELS if current else PANELS
    plans = slot_index(rows)
    groups, tasks, versions, hosts = defaultdict(list), {}, {}, {}
    panels = {}
    require({r["scenario"] for r in rows} == PANELS.keys(), "Missing or unknown design panel")
    require(len({(r["study_id"], r["grader_id"]) for r in rows}) == 1, "Mixed studies or graders")
    for slot, row in sorted(plans.items()):
        fields(row, (*COMMON, "block_position", "modality", "primary_pi_panel", "authorized"))
        check_common(row, versions)
        require(row["authorized"] is False and row["allocation"] == "conditional_preflight",
                "This adapter never authorizes a launch")
        panel, arm, task, cache = (row[k] for k in ("scenario", "arm", "task_id", "cache"))
        native = panel == "N"
        block = ("fh020/" if current else "") + f"{panel}/{task}/{cache}"
        pair = f"{block}/{row['repeat']}"
        require(arm in roster[panel] and row["block_id"] == block and row["pair_id"] == pair
                and slot == f"{pair}/{arm}" and cache in ("cold", "warm")
                and row["primary_pi_panel"] is (panel == "R" and arm in PI)
                and native == (row["track"] == "native"), "Incorrect design slot identity")
        number(row["block_position"], integer=True, low=1)
        signature = tuple(row[k] for k in ("cluster_id", "variant", "input_sha256", "modality"))
        require(row["modality"] in ("text", "vision") and tasks.setdefault(task, signature) == signature,
                "Task, cluster or modality drift")
        extras = GRANT_FIELDS if current and "F" in arm else ()
        cfg = fields(row["config"], ("profile", "product", "entry", "tools", "trimmer_codex_sse",
                                     "dsh_provider", "manual_checkpoint", "prewarm", *extras))
        product = PRODUCTS[arm][1] if arm in PRODUCTS else {"S": "piSol", "C": "piClm"}.get(panel, "pi")
        entry = "sdk-rpc-binding" if current and panel in ("R", "A", "D", "X") else "bound-interactive-sdk"
        if arm in PRODUCTS:
            entry = "controlled-native-client"
        if current:
            check_profile(row, profiles, product)
        require(cfg["profile"] == arm and cfg["product"] == product
                and cfg["entry"] == ("product-interactive" if native else entry)
                and cfg["tools"] == ("stock-safe" if native else "controlled")
                and cfg["prewarm"] is (cache == "warm")
                and cfg["manual_checkpoint"] is (not native and row["variant"] == "cross-compaction")
                and cfg["trimmer_codex_sse"] is (panel == "A" and "T" in arm)
                and cfg["dsh_provider"] == ("llm-pi-ai" if arm == "DSH" and not native else None),
                "Invalid treatment controls")
        version = row["harness_version"]
        require(hosts.setdefault(product, version) == version, "Baseline and target builds differ")
        groups[panel].append(row)
    require(len({v[2] for v in tasks.values()}) == len(tasks), "Repeated input across distinct tasks")
    populations = {panel: {r["task_id"] for r in group} for panel, group in groups.items()}
    require(all(pop == populations["R"] if panel != "X" else pop <= populations["R"]
                for panel, pop in populations.items()), "Inconsistent panel population")
    for panel, group in sorted(groups.items()):
        if current:
            scope = profiles["panels"][panel]["scope"]
            require((set(array(scope)) == populations[panel] and len(scope) == len(populations[panel]))
                    if panel == "X" else scope == "all", "Profile population mismatch")
        binding = {(r["model"], r["route"], r["effort"]) for r in group}
        require(len(binding) == 1, "Mixed requested route, model or effort")
        model, route, effort = binding.pop()
        pairs_by_key, positions = defaultdict(list), {}
        for row in group:
            key = (row["task_id"], row["cache"], row["repeat"])
            pairs_by_key[key].append(row)
            pos = row["block_position"]
            require(positions.setdefault(pos, key) == key, "Repeated design position")
        count = len(populations[panel]) * 4
        require(set(positions) == set(range(1, count + 1)) and len(pairs_by_key) == count,
                "Incomplete repeat, cache or position coverage")
        for key, records in pairs_by_key.items():
            arms = roster[panel]
            require({r["arm"] for r in records} == arms
                    and {r["run_order"] for r in records} == set(range(1, len(arms) + 1))
                    and len({r["block_position"] for r in records}) == 1, "Incomplete planned pair")
            reverse = pairs_by_key[key[0], key[1], 3 - key[2]]
            for row in records:
                require(any(other["arm"] == row["arm"] and other["run_order"] + row["run_order"] == len(arms) + 1
                            and other["block_position"] + row["block_position"] == count + 1
                            for other in reverse), "Invalid repeat reversal")
        panels[panel] = {
            "slots": len(group), "pairs": count, "tasks": len(populations[panel]),
            "clusters": len({r["cluster_id"] for r in group}), "cache": dict(Counter(r["cache"] for r in group)),
            "arm_slots": dict(Counter(r["arm"] for r in group)), "track": group[0]["track"],
            "model": model, "route": route, "effort": effort, "observations": 0,
            "blocked": ["no_authorization", "no_approved_spend", "unverified_actual_bindings"]
                       + (["unbound_native_defaults"] if panel == "N" else []),
        }
        if current:
            panels[panel]["requested_feedback"] = dict(Counter(
                row["config"].get("freehand_expectation", "absent") for row in group))
    result = {"slots": len(plans), "authorized": False, "results": None, "panels": panels,
              "harness_versions": hosts, "plugin_versions": versions}
    if current:
        result.update(profiles=summary, matched_sets=sum(p["pairs"] for p in panels.values()),
                      primary_core=sum(r["primary_pi_panel"] for r in rows),
                      primary_with_local=sum(r["arm"] in PI | LOCAL for r in groups["R"]))
    else:
        result["rules"] = summary
    return result


def slot_reference(row):
    """Export a non-executable mapping with opaque slot, pair, task and block keys."""
    return {**{k + "_sha256": digest(row[k]) for k in
               ("study_id", "slot_id", "block_id", "pair_id", "task_id", "cluster_id")},
            **{k: row[k] for k in ("track", "scenario", "variant", "repeat", "arm", "run_order",
                                    "cache", "input_sha256", "grader_id", "block_position",
                                    "modality", "primary_pi_panel", "authorized")},
            "plan_row_sha256": digest(row), "config_sha256": digest(row["config"]),
            "observed": None}


def flash_row(plan, attempt, check):
    """Reconcile the historical clean-starter check with execution and metering."""
    fields(attempt, ("slot_id", "status", "started", "stop_reason", "actual", "resources", "source"))
    fields(check, ("slot_id", "grader_id", "independent_of_agent", "verified_patch", "all_tests",
                   "primary_passed", "primary_total", "strict_success", "decision_eligible"))
    cfg = fields(plan["config"], ("thinking", "system_bytes", "schema_bytes", "starter_sha256",
                                  "max_posts", "max_output_total", "max_catalog_usd", "declared_tools"))
    sha(cfg["starter_sha256"])
    for k in ("system_bytes", "schema_bytes", "max_posts", "max_output_total", "max_catalog_usd"):
        number(cfg[k], integer=k != "max_catalog_usd")
    tools = [tag(k) for k in array(cfg["declared_tools"])]
    require(len(set(tools)) == len(tools), "Duplicate declared tools")
    actual = fields(attempt["actual"], (*CONTROLS, "served_model", "loaded_plugins",
                    "effective_context_order", "order_evidence", "freehand_confirmed", "docs_shortened",
                    "feedback_mode", "usage_notes_prepared", "usage_note_copies", "thinking_wire",
                    "declared_max_tokens"))
    freehand = plan["arm"] == "F"
    require(all(actual[k] == plan[k] for k in CONTROLS)
            and actual["loaded_plugins"] == plan["plugins"]
            and actual["served_model"] is actual["effective_context_order"] is actual["order_evidence"] is None
            and actual["freehand_confirmed"] is (True if freehand else None)
            and actual["docs_shortened"] is (True if freehand else None)
            and cfg["thinking"] == ("explicit-enabled" if freehand else "provider-default")
            and actual["thinking_wire"] == ("enabled" if freehand else "default")
            and actual["feedback_mode"] == ("local_only" if freehand else "absent"),
            "Unverified historical treatment")
    for key in ("usage_notes_prepared", "usage_note_copies"):
        require(number(actual[key], nullable=True, integer=True) == (0 if freehand else None),
                "Historical feedback mismatch")
    for cap in array(actual["declared_max_tokens"]):
        number(cap, integer=True, low=1)
    status = attempt["status"]
    require(attempt["started"] is True and (status, attempt["stop_reason"]) in
            (("completed", "stop"), ("budget", "budget")), "Unknown historical status")
    metrics = fields(attempt["resources"], (*FLASH_COUNTERS, *FLASH_AMOUNTS))
    for k, value in metrics.items():
        number(value, integer=k in FLASH_COUNTERS, nullable=k in FLASH_AMOUNTS or k == "compactions")
    require(metrics["posts"] == metrics["sse_completed"] == metrics["network_dispatches"]
            and metrics["posts"] <= cfg["max_posts"] and metrics["missing_usage"] == 0
            and metrics["input"] == metrics["uncached"] + metrics["cache_read"] + metrics["cache_write"]
            and metrics["tokens"] == metrics["input"] + metrics["output"]
            and metrics["reasoning"] <= metrics["output"]
            and all(metrics[k] is None for k in ("actual_bill_usd", "active_seconds", "all_in_usd")),
            "Incomplete or inconsistent historical metering")
    passed = number(check["primary_passed"], integer=True)
    count = number(check["primary_total"], integer=True, low=1)
    patch = boolean(check["verified_patch"])
    strict = boolean(check["strict_success"])
    require(check["independent_of_agent"] is True and check["decision_eligible"] is False
            and check["grader_id"] == plan["grader_id"] and passed <= count
            and boolean(check["all_tests"]) == (passed == count) and (not patch or passed == count)
            and strict == (patch and status == "completed"), "Inconsistent historical verdict")
    return {"slot": digest(plan["slot_id"]), "cluster": digest(plan["cluster_id"]),
            "pair": digest(plan["pair_id"]), "order": plan["run_order"], "repeat": plan["repeat"],
            "arm": plan["arm"], "status": status, "functional": patch, "strict": strict,
            "primary_passed": passed, "primary_total": count, "critical": None, "issues": [],
            "protected": False, "input_sha256": plan["input_sha256"], "starter_sha256": cfg["starter_sha256"],
            "resources": metrics, "plan_row_sha256": digest(plan), "attempt_sha256": digest(attempt),
            "check_sha256": digest(check), "system_bytes": cfg["system_bytes"], "schema_bytes": cfg["schema_bytes"],
            "feedback_mode": actual["feedback_mode"], "freehand_confirmed": actual["freehand_confirmed"],
            "usage_note_copies": actual["usage_note_copies"], "served_model": None,
            "usage_notes_prepared": actual["usage_notes_prepared"], "docs_shortened": actual["docs_shortened"],
            "thinking_wire": actual["thinking_wire"], "stop_reason": attempt["stop_reason"],
            "all_tests": check["all_tests"], "independent_of_agent": True, "effective_context_order": None,
            "limits": {k: cfg[k] for k in ("max_posts", "max_output_total", "max_catalog_usd")},
            "declared_max_tokens": actual["declared_max_tokens"], "decision_eligible": False}


def historical_systems(plan_rows, attempts, checks):
    """Compute all-attempt descriptives for one historical, confounded system comparison."""
    plans, observed, graded = map(slot_index, (plan_rows, attempts, checks))
    require(plans.keys() == observed.keys() == graded.keys(), "Unmatched historical calibration slots")
    require(len({tuple(r[k] for k in ("study_id", "scenario", "grader_id", "model", "route", "effort"))
                 for r in plan_rows}) == 1, "Mixed historical panels")
    versions, tasks, treatments, groups = {}, {}, {}, defaultdict(dict)
    sources = set()
    joined = []
    for key, plan in sorted(plans.items()):
        fields(plan, (*COMMON, "eligible_for_outcome_ranking"))
        check_common(plan, versions)
        arm, task = plan["arm"], plan["task_id"]
        require(arm in ("F", "MCode") and plan["allocation"] == "historical-frozen"
                and plan["eligible_for_outcome_ranking"] is False and plan["track"] == "fixed_model"
                and plan["cache"] == "observed-uncontrolled" and plan["run_order"] <= 2
                and plan["block_id"] == task == plan["cluster_id"], "Invalid historical slot")
        source = observed[key]["source"]
        require(type(source) is str and source and source not in sources, "Duplicate historical source")
        sources.add(source)
        row = flash_row(plan, observed[key], graded[key])
        cfg = plan["config"]
        signature = (plan["input_sha256"], cfg["starter_sha256"], plan["variant"],
                     cfg["max_posts"], cfg["max_output_total"], cfg["max_catalog_usd"])
        require(tasks.setdefault(task, signature) == signature, "Prompt or starter digest drift")
        treatment = {"harness": plan["harness"], "version": plan["harness_version"],
                     "thinking": cfg["thinking"], "tools": cfg["declared_tools"],
                     "feedback": row["feedback_mode"], "plugins": plan["plugins"]}
        require(treatments.setdefault(arm, treatment) == treatment, "Mixed historical builds")
        group = groups[task, plan["repeat"]]
        require(arm not in group, "Repeated historical arm")
        group[arm] = row
        joined.append(row)
    require(len(groups) == 2 * len(tasks)
            and len({r["pair"] for r in joined}) == len(groups), "Historical repeats or pair IDs missing")
    for (task, repeat), group in groups.items():
        require(set(group) == {"MCode", "F"} and group["MCode"]["pair"] == group["F"]["pair"]
                and group["MCode"]["order"] != group["F"]["order"]
                and group["F"]["order"] + groups[task, 3 - repeat]["F"]["order"] == 3,
                "Historical pair order mismatch")
    by_arm = {arm: {r["pair"]: r for r in joined if r["arm"] == arm} for arm in ("MCode", "F")}
    counts = pairs(by_arm["MCode"], by_arm["F"], {digest(t): 1 / len(tasks) for t in tasks})
    descriptions = {k: describe(v.values(), (*FLASH_COUNTERS, *FLASH_AMOUNTS), {}) for k, v in by_arm.items()}
    return {"slots": len(joined), "tasks": len(tasks), "pairs": len(groups), "attempts": joined,
            "arm_config": treatments, "arms": descriptions, "paired_counts": counts["counts"],
            "provider_build": None, "cache": "observed-uncontrolled", "controlled_comparison": False,
            "isolation": "unknown",
            "noninferiority": None, "recommendation": None, "outcome_frontier": None}


def aggregate_check(case):
    """Use the same contrast, throughput and frontier functions on an aggregate oracle."""
    require(case["id"] == "factorial" and case["arm_fields"] == ["accepted", "spent_usd", "elapsed_seconds"]
            and case["arms"].keys() == PI, "Unknown factorial reference")
    n = number(case["n_per_arm"], integer=True, low=1)
    points = {}
    for arm, row in case["arms"].items():
        require(len(array(row)) == 3, "Invalid aggregate arm")
        wins = number(row[0], integer=True, low=1, high=n)
        cost, elapsed = number(row[1]), number(row[2])
        points[arm] = {"quality": wins / n, "cost": cost / wins, "seconds": elapsed / wins,
                       "assigned_cost": cost / n}
    coefficients = effects({"base": "P", "arms": points, "factorial": {k: k for k in ("T", "F", "TF", "FT")}})
    measured = {k: contrast(points, c, ("quality", "assigned_cost")) for k, c in coefficients.items()}
    observed = frontier(points, {"quality": "max", "cost": "min", "seconds": "min"})
    index = pair_metrics(points["P"], points["TF"], ["cost"])["index:cost"]
    expected = case["expected"]
    require(set(expected["observed_frontier"]) == set(observed["members"])
            and isclose(index, number(expected["TF_index_over_P"]), abs_tol=1e-6)
            and isclose(measured["order:TF-FT"]["quality_pp"], number(expected["order_TF_minus_FT_pp"], low=-100))
            and expected["formal_choice"] is None, "Aggregate oracle mismatch")
    for arm in PI:
        for key, label in (("cost", "cost_per_acceptance"), ("seconds", "seconds_per_acceptance")):
            require(isclose(points[arm][key], number(expected[label][arm])), "Aggregate resource mismatch")
    for arm in ("TF", "FT"):
        effect = measured["interaction:" + arm]
        require(isclose(effect["quality_pp"], number(expected["quality_interaction_pp"][arm], low=-200), abs_tol=1e-10)
                and isclose(effect["assigned_cost"], number(expected["spend_per_assignment_interaction_usd"][arm], low=-10**15),
                            abs_tol=1e-10), "Aggregate interaction mismatch")
    return {"passed": True, "synthetic": True, "paired_inference": None, "formal_choice": None,
            "points": points, "frontier": observed, "TF_index_over_P": round(index, 6),
            "TF_minus_FT_pp": round(measured["order:TF-FT"]["quality_pp"], 10),
            "interaction_pp": {k: round(measured["interaction:" + k]["quality_pp"], 10)
                               for k in ("TF", "FT")}}


def bridge(path, expected, directory, study="design"):
    """Read just the selected, bounded design without unpacking or joining different studies."""
    require(study in ("design", "freehand-0.2"), "Unknown preflight study")
    out = Path(directory)
    if study == "freehand-0.2":
        data = archive_members(path, expected, CURRENT)
        rows = [parse(line.decode()) for line in data["slots"].splitlines()]
        design = preflight(rows, profiles=parse(data["profiles"].decode()))
        report = {"schema": "preflight-profiles/v1", "engine": VERSION, "input_sha256": expected,
                  "preflight": design, "historical": None, "synthetic_reference": None}
        write(out / "slots.jsonl", (slot_reference(r) for r in rows), jsonl=True)
        write(out / "report.json", report)
        write(out / "report.md", bridge_markdown(report))
        return {"planned": design["slots"], "authorized": False, "prospective_results": None,
                "panels": {k: v["slots"] for k, v in design["panels"].items()},
                **{k: design[k] for k in ("matched_sets", "primary_core", "primary_with_local")},
                "historical_slots": 0, "recommendation": None}
    data = archive_members(path, expected, MEMBERS)
    rules, oracle = (parse(data.pop(key).decode()) for key in ("rules", "oracle"))
    files = {k: [parse(line.decode()) for line in raw.splitlines()] for k, raw in data.items()}
    design = preflight(files["slots"], rules)
    historical = historical_systems(files["plan"], files["attempts"], files["checks"])
    require(files["slots"][0]["study_id"] != files["plan"][0]["study_id"],
            "Calibration and design share a study identifier")
    reference = aggregate_check(array(oracle)[0])
    report = {"schema": "preflight-calibration/v1", "engine": VERSION, "input_sha256": expected,
              "preflight": design, "historical": historical, "synthetic_reference": reference}
    write(out / "slots.jsonl", (slot_reference(r) for r in files["slots"]), jsonl=True)
    write(out / "attempts.jsonl", historical["attempts"], jsonl=True)
    write(out / "report.json", report)
    write(out / "report.md", bridge_markdown(report))
    return {"planned": design["slots"], "authorized": False, "prospective_results": None,
            "panels": {k: v["slots"] for k, v in design["panels"].items()},
            "historical_slots": historical["slots"], "calibration": {
                k: {"strict": v["accepted"], "patch": v["functional"],
                    "posts": v["resources"]["posts"]["total"]} for k, v in historical["arms"].items()},
            "aggregate_check": reference["passed"], "recommendation": None}


def bridge_markdown(report):
    """Show design coverage and historical resource diagnostics in separate sections."""
    plan, historical, reference = (report[k] for k in ("preflight", "historical", "synthetic_reference"))
    title = "Conditional preflight and independent calibration" if historical else "FreeHand 0.2 preflight"
    lines = [f"# {title}", "",
             f"**{plan['slots']} planned slots. No authorization, spend or prospective results.** "
             "The design is blocked. All actual bindings and activation checks remain outstanding. "
             "Native model, route and effort remain unbound. The bindings below are requested only.", ""]
    lines += table(["Panel", "Track", "Slots", "Blocks by repeat", "Tasks", "Clusters", "Cold", "Warm",
                    "Model", "Route", "Effort", "Arms"],
                   [[name, d["track"], d["slots"], d["pairs"], d["tasks"], d["clusters"],
                     d["cache"]["cold"], d["cache"]["warm"], d["model"] or "—", d["route"] or "—",
                     d["effort"] or "—", ", ".join(sorted(d["arm_slots"]))]
                    for name, d in plan["panels"].items()])
    if historical is None:
        lines += [f"{plan['matched_sets']} matched sets. Panel R contains {plan['primary_core']} core Pi slots "
                  f"and {plan['primary_with_local']} Pi slots including the local controls. "
                  "Every requested grant and ordered revision matches the release profiles. "
                  "No earlier calibration or diagnostic runs are included.", ""]
        lines += table(["Panel", "Eligible", "Local", "Interactive confirmation", "Absent"],
                       [[k, *[p["requested_feedback"].get(t, 0) for t in
                                ("eligible", "local", "tui-confirm-and-observe", "absent")]]
                        for k, p in plan["panels"].items()])
        return "\n".join(lines + ["## Reproduction", "", "Set MATRIX to the approved local archive.", "",
                      "```sh", 'python3.12 -m harness_score bridge "$MATRIX" --study freehand-0.2 --sha256 '
                      + report["input_sha256"] + " --out .local/current-check", "```", ""])
    rules = plan["rules"]
    lines += [f"Rules {rules['version']} specify {rules['diagnostic_resamples']} diagnostic and "
              f"{rules['confirmatory_resamples']} confirmatory draws, a {rules['margin_pp']} pp "
              f"margin and a one-sided family of {rules['family_size']}. "
              "These settings are recorded only. The prospective protocol has its own quality, "
              "saving, weighting and joint power requirements. No decision was evaluated.", "",
              f"## Separate historical calibration · {historical['slots']} launches", "",
              f"{historical['tasks']} tasks and {historical['pairs']} matched pairs with reversed order. "
              "The independently verified patch can pass before a budget stop. A stop still fails strict "
              "acceptance. Provider build, order trace, full operating cost, bills and active time remain "
              "unknown. Historical review isolation is unknown. Thinking modes and tool sets differ. Cache was uncontrolled. "
              "No causal comparison, pooling, non-inferiority, outcome ranking or recommendation.", ""]
    lines += table(["Arm", "Build", "Thinking", "Tools", "Feedback", "Budget stops", "Verified patch", "Strict"],
                   [[name, cfg["version"], cfg["thinking"], len(cfg["tools"]), cfg["feedback"],
                     historical["arms"][name]["status"].get("budget", 0),
                     historical["arms"][name]["functional"], historical["arms"][name]["accepted"]]
                    for name, cfg in historical["arm_config"].items()])
    lines += ["All attempted resources include budget stops. A dash means missing coverage or no "
              "acceptances. C/W divides each total by strict acceptances. Reasoning is inside output.", ""]
    rows = []
    for metric in (*FLASH_COUNTERS, *FLASH_AMOUNTS):
        values = [historical["arms"][a]["resources"][metric] for a in ("MCode", "F")]
        rows.append([metric, *[fmt(x[k]) for x in values for k in ("known", "total", "per_acceptance")]])
    lines += table(["Resource", "MCode known", "MCode total", "MCode C/W", "F known", "F total", "F C/W"], rows)
    witnesses = reference["frontier"]["dominated"].get("TF", [])
    dominance = " ".join(f"{w['by']} dominates TF on " + ", ".join(w["better_on"]) + "." for w in witnesses)
    lines += ["## Synthetic aggregate arithmetic control", "",
              f"TF−FT {reference['TF_minus_FT_pp']:+g} pp. Interactions "
              f"TF {reference['interaction_pp']['TF']:+g} and FT {reference['interaction_pp']['FT']:+g} pp. "
              f"P and TF cost per acceptance are {fmt(reference['points']['P']['cost'])} and "
              f"{fmt(reference['points']['TF']['cost'])}. TF index {reference['TF_index_over_P']}. "
              "Frontier members are " + ", ".join(reference["frontier"]["members"]) + ". "
              + dominance + " Aggregate totals cannot identify paired uncertainty or a formal choice.", "",
              "## Reproduction", "", "Set MATRIX to the approved local archive. Only its ZIP digest, "
              "declared input and starter hash consistency and the supplied records were checked.", "",
              "```sh", 'python3.12 -m harness_score bridge "$MATRIX" --sha256 ' +
              report["input_sha256"] + " --out .local/bridge-check", "```", ""]
    return "\n".join(lines)
