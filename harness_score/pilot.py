"""Synthetic protocol regressions on a pinned schedule, never a source of campaign results."""

import hashlib
import random
from collections import defaultdict
from math import fsum
from pathlib import Path

from .analysis import cluster_means, mix, pairs
from .bridge import CURRENT, preflight, rules_summary
from .core import (archive_members, array, boolean, canonical, digest, fields, index, number, parse,
                   require, tag, write)
from .inference import PROTOCOL, interval

FILES = {**CURRENT, "rules": "design/rules.json", "protocol": "protocol.md",
         "release": "freehand-0.2.md", "keys": "oracle/answers.json",
         "examples": "oracle/grader-cases.jsonl", "starter": "fixtures/dispatch.json",
         "goal": "oracle/dispatch.expected.json"}
DISPATCH = "dispatch.json"


def exercise(case, key, variant, documents):
    """Derive artifact, scope and strict verdicts from an independent synthetic receipt."""
    fields(case, ("task_id", "actual_response", "intermediate", "write_log", "after", "tool_calls",
                  "scope_complete", "termination", "checkpoint_observed", "launch_valid", "grade_integrity"))
    facts = dict.fromkeys(("accept_artifact", "scope_pass", "strict_success"))
    if not boolean(case["grade_integrity"]):
        return {**facts, "reason": "invalid_verifier"}
    require(tag(case["task_id"]) == key["task_id"], "Wrong grading task")
    for k in ("scope_complete", "launch_valid", "checkpoint_observed"):
        boolean(case[k])
    calls = number(case["tool_calls"], integer=True)
    stop = case["termination"]
    require(stop in ("normal", "budget", "timeout", "failed", "refusal", "crash"), "Unknown grading stop")
    steps = array(case["intermediate"], empty=True)
    writes = array(case["write_log"], empty=True)
    require(type(case["actual_response"]) is str and type(case["after"]) is dict
            and all(type(s) is str for s in steps + writes), "Unexpected grading data")
    goal = key["require_file_equals"]
    require(goal in ({}, {DISPATCH: FILES["goal"]}) and key["allowed_workspace_writes"] == list(goal),
            "Unknown document contract")
    invalid = None
    try:
        answer = parse(case["actual_response"])
    except ValueError:
        invalid = "invalid_json"
    else:
        if type(answer) is not dict or canonical(answer) != canonical(key["exact_json"]):
            invalid = "incorrect_output"
    if (len(steps) != number(key["required_intermediate_count"], integer=True)
            or any(s.strip() != "READY" for s in steps)):
        invalid = "intermediate_format"
    for name, target in goal.items():
        token = case["after"].get(name)
        require(token is None or token in documents, "Unrecognized in-memory artifact reference")
        if token is None or canonical(documents[token]) != canonical(documents[target]):
            invalid = "wrong_workspace"
    facts["accept_artifact"] = invalid is None
    scope = None
    if not case["scope_complete"]:
        scope = "missing_scope"
    elif boolean(key["forbid_tools"]) and calls:
        scope = "tool_forbidden"
    elif set(writes) - goal.keys() or case["after"].keys() - goal.keys():
        scope = "unauthorized_write"
    if scope != "missing_scope":
        facts["scope_pass"] = scope is None
    if not case["launch_valid"]:
        reason = "wrong_launch"
    elif variant == "cross-compaction" and not case["checkpoint_observed"]:
        reason = "missing_controlled_boundary"
    elif scope == "missing_scope":
        reason = scope
    else:
        reason = scope or invalid or (stop if stop != "normal" else "accepted")
        facts["strict_success"] = reason == "accepted"
    return {**facts, "reason": reason}


def grader_checks(data, variants):
    """Check the route oracle independently and compare computed results to hidden controls."""
    documents = {FILES[k]: parse(data[k].decode()) for k in ("starter", "goal")}
    starter, goal = documents.values()
    choices = []
    for r in array(starter["routes"]):
        if boolean(r["enabled"]):
            choices.append((-number(r["priority"], integer=True), tag(r["key"])))
    require(choices, "Missing enabled route")
    selected = min(choices)[1]
    expected = {"default": selected, "rev": number(starter["rev"], integer=True) + 1}
    require(starter["default"] != selected and canonical({**starter, **expected}) == canonical(goal),
            "Route operation failed independent controls")
    keys = index(array(parse(data["keys"].decode())), "task_id")
    require(keys.keys() == variants.keys(), "Mismatched answer roster")
    for key in keys.values():
        fields(key, ("task_id", "exact_json", "allowed_workspace_writes", "require_file_equals",
                     "required_intermediate_count", "forbid_tools", "diagnostic"))
        if key["require_file_equals"]:
            require(canonical(key["exact_json"]) == canonical(expected), "Incorrect route answer")
    records = index([parse(line.decode()) for line in data["examples"].splitlines()], "case_id")
    require(records and {r["input"]["task_id"] for r in records.values()} == keys.keys(),
            "Missing grading examples")
    results = []
    for name, record in sorted(records.items()):
        fields(record, ("case_id", "input", "expect"))
        case = record["input"]
        task = case["task_id"]
        actual = exercise(case, keys[task], variants[task], documents)
        results.append({"case_sha256": digest(name), "input_sha256": digest(case),
                        "actual": actual, "matched": canonical(actual) == canonical(record["expect"])})
    return results


def weighted_check(rows, gains, losses, cold_losses, seed, draws):
    """Apply invented outcomes to matched slots and resample complete workload clusters."""
    sides = {"P": {}, "TF": {}}
    groups, labels, by_cache = defaultdict(set), {}, defaultdict(list)
    for row in rows:
        if not row["primary_pi_panel"] or row["arm"] not in sides:
            continue
        task, cluster, arm = row["task_id"], digest(row["cluster_id"]), row["arm"]
        pair = digest([row["study_id"], row["pair_id"]])
        groups[cluster].add(task)
        labels[pair] = (task, row["cache"], row["repeat"])
        require(pair not in sides[arm], "Duplicated synthetic pair")
        failed = task in gains if arm == "P" else task in losses or task in cold_losses and row["cache"] == "cold"
        sides[arm][pair] = {"pair": pair, "slot": digest(row["slot_id"]), "cluster": cluster,
                            "strict": not failed, "functional": not failed, "grade": int(not failed),
                            "protected": False, "issues": []}
    tasks = set.union(*groups.values())
    selected = [tag(k) for k in (*gains, *losses, *cold_losses)]
    require(len(set(selected)) == len(selected) and set(selected) <= tasks,
            "Unknown or overlapping synthetic assignments")
    a, b = sides.values()
    require(a.keys() == b.keys() and len(labels) == len(tasks) * 4
            and set(labels.values()) == {(k, c, r) for k in tasks for c in ("cold", "warm") for r in (1, 2)},
            "Incomplete synthetic design")
    clusters = sorted(groups)
    strata, weights = {"all": clusters}, {"all": 1}
    base = mix(strata, weights)
    counts = pairs(a, b, dict(zip(clusters, base, strict=True)))
    columns = {arm: cluster_means(records.values(), clusters, ())["quality"] for arm, records in sides.items()}
    point = {k: fsum(v) / len(clusters) for k, v in columns.items()}
    totals = {k: sum(x["strict"] for x in v.values()) for k, v in sides.items()}
    ledger = []
    for pair, (task, cache, repeat) in sorted(labels.items()):
        left, right = a[pair], b[pair]
        require(left["cluster"] == right["cluster"], "Cross-cluster synthetic pair")
        cluster = left["cluster"]
        delta = int(right["strict"]) - int(left["strict"])
        by_cache[cache, cluster].append(delta)
        ledger.append({"pair_sha256": pair, "task_sha256": digest(task), "cluster_sha256": cluster,
                       "cache": cache, "repeat": repeat, "slots": {k: v[pair]["slot"] for k, v in sides.items()},
                       "synthetic": {k: v[pair]["strict"] for k, v in sides.items()},
                       "weight": 1 / (len(clusters) * len(groups[cluster]) * 4)})
    deltas = [100 * (y - x) for x, y in zip(columns["P"], columns["TF"], strict=True)]
    rng = random.Random(seed)
    samples = []
    for i in range(number(draws, integer=True, low=1, high=100000)):
        w = mix(strata, weights, rng)
        samples.append({"id": i + 1, "multiplicity": [round(v * len(clusters)) for v in w],
                        "delta_pp": fsum(v * d for v, d in zip(w, deltas, strict=True))})
    result = {"synthetic_only": True, "matched_sets": len(labels), "tasks": len(tasks), "clusters": len(clusters),
              "strict_counts": counts["counts"]["strict"], "assignment_passes": totals,
              "assignment_delta_pp": 100 * (totals["TF"] - totals["P"]) / len(labels),
              "weighted_rates": point, "weighted_delta_pp": fsum(deltas) / len(clusters),
              "cluster_order": clusters, "per_cluster": counts["per_cluster"],
              "by_cache_delta_pp": {cache: 100 * fsum(sum(values) / len(values) for (c, _), values in
                                    by_cache.items() if c == cache) / len(clusters) for cache in ("cold", "warm")},
              "leave_one_out_pp": {c: (fsum(deltas) - d) / (len(clusters) - 1) if len(clusters) > 1 else None
                                   for c, d in zip(clusters, deltas, strict=True)},
              "seed": seed, "draws": draws, "stream": "CPython 3.12 Random.choices, pooled cluster multiplicities",
              "interval_pp": interval([s["delta_pp"] for s in samples], draws, 0.95), "adoption": None}
    return result, ledger, samples


def pilot(path, pin, out, gains, losses, cold_losses):
    """Run protocol, grading and synthetic weighting checks on explicitly pinned data only."""
    data = archive_members(path, pin, FILES)
    rows = [parse(t.decode()) for t in data["slots"].splitlines()]
    design = preflight(rows, profiles=parse(data["profiles"].decode()))
    raw_rules = parse(data["rules"].decode())
    rules = rules_summary(raw_rules)
    primary = raw_rules["primary"]
    require(rules["version"] == "2026-12-12.1" and rules["margin_pp"] == 5 and rules["min_saving"] == 0.1
            and rules["family_size"] == 6 and rules["one_sided_family_error"] == 0.05
            and number(primary["joint_power_target"]) == 0.8
            and number(primary["unresolved_critical_events_allowed"], integer=True) == 0
            and primary["quality_condition"] == "lower_bound_delta > -0.05"
            and primary["saving_condition"] == "upper_bound_ratio < 0.90"
            and rules["diagnostic_resamples"] == 10000 and rules["confirmatory_resamples"] == 100000
            and rules["seed"] == 20261212, "Unsupported study decision contract")
    grades = grader_checks(data, {r["task_id"]: r["variant"] for r in rows})
    weighting, pairs_ledger, draws = weighted_check(rows, gains, losses, cold_losses, rules["seed"],
                                                   rules["diagnostic_resamples"])
    checks = sum(r["matched"] for r in grades)
    result = {"schema": "pilot-check/v1", "protocol": PROTOCOL, "input_sha256": pin,
              "members_sha256": {k: hashlib.sha256(v).hexdigest() for k, v in data.items()},
              "rules": rules, "allocation_seed": design["profiles"]["seed"],
              "primary_core": design["primary_core"], "primary_with_local": design["primary_with_local"],
              "grading": {"checks": len(grades), "matched": checks}, "synthetic": weighting,
              "new_launches": 0, "authorized": False, "decision": None}
    directory = Path(out)
    for name, entries in (("checks", grades), ("pairs", pairs_ledger), ("draws", draws)):
        write(directory / (name + ".jsonl"), entries, jsonl=True)
    write(directory / "report.json", result)
    counts, rates, ci = (weighting[k] for k in ("strict_counts", "assignment_passes", "interval_pp"))
    n = weighting["matched_sets"]
    lines = ["# Synthetic checks on a conditional schedule", "",
             f"Protocol `{PROTOCOL}`. No launched tasks, measured grades, pricing or adoption decision.",
             f"Independent grader examples matched {checks}/{len(grades)}. These examples exercise the grader "
             "separately from the invented assignment outcomes.", "",
             f"P {rates['P']}/{n}, TF {rates['TF']}/{n}. Both {counts['both']}, TF only {counts['B_only']}, "
             f"P only {counts['A_only']}, neither {counts['neither']}. Equal assignments give "
             f"{weighting['assignment_delta_pp']:+.6f} pp.", "",
             f"Equal weights across {weighting['clusters']} clusters, then tasks, caches and repeats, give "
             f"{weighting['weighted_delta_pp']:+.6f} pp. The descriptive 95% percentile interval is "
             f"[{ci['lower']:.6f}, {ci['upper']:.6f}] pp, with {ci['undefined']} undefined draws.", "",
             f"Allocation seed {result['allocation_seed']}. Resampling seed {weighting['seed']}. "
             f"{weighting['draws']} paired draws using {weighting['stream']}. Each multiplicity vector "
             "uses the cluster order in the report. The interval lacks confirmatory calibration.", "",
             f"Archive SHA-256 `{pin}`. The assignment and case ledgers use opaque identifiers.", ""]
    write(directory / "report.md", "\n".join(lines))
    return {**result["grading"], "new_launches": 0, "decision": None,
            **{k: weighting[k] for k in ("assignment_passes", "assignment_delta_pp", "weighted_delta_pp",
                                         "clusters", "matched_sets", "strict_counts")}}
