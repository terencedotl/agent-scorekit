"""Fixed-panel statistics with a common stratified cluster resample."""

import random
from array import array
from collections import Counter, defaultdict
from itertools import combinations
from math import fsum
from operator import mul

from .core import require
from .inference import (compare, contrast, decision, effects, frontier, interval,
                        frontier_views, joint_decision, pair_metrics)
from .usage import OPERATING, QUALITY, model_rollup, total


def tables(plan, rows):
    """Validate all planned pair identities and index the independent clusters."""
    arms = {name: {} for name in sorted(plan["arms"])}
    clusters = defaultdict(set)
    seen = {}
    for row in rows:
        name, pair, cluster = row["arm"], row["pair"], row["cluster"]
        require(name in arms and pair not in arms[name], "Duplicate or unknown arm in pair")
        identity = tuple(row[k] for k in ("cluster", "stratum", "variant", "repeat", "protected"))
        require(seen.setdefault(pair, identity) == identity, "Crossed pair")
        arms[name][pair] = row
        clusters[row["stratum"]].add(cluster)
    require(all(a.keys() == seen.keys() for a in arms.values()), "Missing planned assignment")
    groups = {s: sorted(clusters[s]) for s in sorted(clusters)}
    ids = [c for group in groups.values() for c in group]
    require(ids and len(set(ids)) == len(ids) and groups.keys() == plan["weights"].keys(),
            "Invalid independent clusters")
    return arms, groups, ids


def mix(groups, weights, rng=None, omit=None):
    """Draw whole clusters within stratum, preserving fixed population weights."""
    result = []
    for stratum, group in groups.items():
        size = len(group) - int(omit in group)
        if not size:
            return None
        weight = weights[stratum] / size
        if rng is None:
            result.extend(weight if c != omit else 0 for c in group)
        else:
            counts = Counter(rng.choices(group, k=size))
            result.extend(weight * counts[c] for c in group)
    return result


def cluster_means(rows, clusters, resources):
    """Average assignments within each cluster and suppress contaminated panels."""
    grouped = defaultdict(list)
    valid = True
    for row in rows:
        grouped[row["cluster"]].append(row)
        valid &= not row["issues"] and row["strict"] is not None
    columns = {}
    for metric in (*QUALITY, *resources):
        key = "strict" if metric == "quality" else metric
        means = []
        if valid:
            for cluster in clusters:
                group = grouped[cluster]
                values = [r[key] if metric in QUALITY else r["resources"][key] for r in group]
                if None in values:
                    break
                means.append(fsum(values) / len(group))
        columns[metric] = means if len(means) == len(clusters) else None
    return columns


def estimate(columns, weights):
    """Recompute quality and ratios of weighted totals for one joint draw."""
    points = {}
    for name, metrics in columns.items():
        point = {}
        for metric, values in metrics.items():
            value = fsum(map(mul, values, weights)) if values is not None else None
            if metric in QUALITY:
                point[metric] = value
            else:
                point["assigned:" + metric] = value
                point[metric] = value / point["quality"] if value is not None and point["quality"] else None
        points[name] = point
    return points


def describe(rows, resources, point):
    """Retain raw all-attempt totals, denominators, exclusions and missing coverage."""
    rows = list(rows)
    accepted = sum(r["strict"] is True for r in rows)
    known = sum(r["strict"] is not None for r in rows)
    result = {
        "planned": len(rows), "status": dict(Counter(r["status"] for r in rows)),
        "accepted": accepted, "known_strict": known,
        "functional": sum(r["functional"] is True for r in rows),
        "known_functional": sum(r["functional"] is not None for r in rows),
        "critical_slots": [r["slot"] for r in rows if r["critical"]],
        "unknown_safety": sum(r["critical"] is None for r in rows),
        "issues": dict(Counter(issue for r in rows for issue in r["issues"])),
        "point": point, "resources": {},
    }
    if "receipt" in rows[0]:
        result.update(model_rollup(rows))
        activations = defaultdict(Counter)
        for row in rows:
            observation = (row["receipt"] or {}).get("observation") or {}
            for name, state in (observation.get("activation") or {}).items():
                activations[name][state] += 1
        result["activation"] = {k: dict(v) for k, v in activations.items()}
    for key in resources:
        values = [r["resources"][key] for r in rows]
        amount = total(values)
        result["resources"][key] = {
            "known": len(values) - values.count(None), "total": amount,
            "known_started": sum(r["status"] not in ("missing", "unstarted") and v is not None
                                 for r, v in zip(rows, values, strict=True)),
            "known_accepted": sum(r["strict"] is True and v is not None
                                  for r, v in zip(rows, values, strict=True)),
            "observed_subtotal": total(v for v in values if v is not None),
            "per_acceptance": (amount / accepted if amount is not None and accepted
                               and known == len(rows) and not result["issues"] else None),
        }
    return result


def pairs(a, b, weights):
    """Count matched strict and functional outcomes, lost passes and task contributions."""
    result = {"counts": {}, "lost": [], "protected_losses": [], "excluded": [], "clean_pairs": 0,
              "per_cluster": {}, "discordant_clusters": 0}
    for metric in ("strict", "functional"):
        counts = dict.fromkeys(("both", "A_only", "B_only", "neither", "unknown"), 0)
        for key, left in a.items():
            right = b[key]
            x, y = left[metric], right[metric]
            excluded = bool(left["issues"] or right["issues"] or x is None or y is None)
            if excluded:
                counts["unknown"] += 1
                if metric == "strict":
                    result["excluded"].append(key)
                continue
            counts[("neither", "B_only", "A_only", "both")[2 * x + y]] += 1
            if metric == "strict":
                result["clean_pairs"] += int(all(
                    r.get("isolation", {}).get("state") == "clean_verified" for r in (left, right)))
                c = left["cluster"]
                stats = result["per_cluster"].setdefault(
                    c, {"n": 0, "losses": 0, "gains": 0, "weight": weights[c]})
                stats["n"] += 1
                stats["losses"] += int(x and not y)
                stats["gains"] += int(y and not x)
                if x and not y:
                    result["lost"].append({"pair": key, "a": left["slot"], "b": right["slot"]})
                    if left["protected"]:
                        result["protected_losses"].append(key)
        result["counts"][metric] = counts
    result["comparable"] = not result["excluded"]
    result["clean_comparable"] = result["clean_pairs"] == len(a)
    bounds = defaultdict(list)
    missing = {"missing_receipt", "missing_verdict", "unstarted", "verification_fault",
               "missing_safety", "state_not_rechecked"}
    for key, left in a.items():
        right = b[key]
        if any(set(row["issues"]) - missing for row in (left, right)):
            bounds.clear()
            break
        x, y = left["strict"], right["strict"]
        bounds[left["cluster"]].append(((y is True) - (x is not False),
                                        (y is not False) - (x is True)))
    result["possible_delta_pp"] = [
        100 * fsum(weights[c] * sum(v[i] for v in values) / len(values) for c, values in bounds.items())
        for i in (0, 1)] if bounds else None
    for stats in result["per_cluster"].values():
        if stats["losses"] or stats["gains"]:
            result["discordant_clusters"] += 1
        change = 100 * (stats["gains"] - stats["losses"]) / stats["n"]
        stats["contribution_pp"] = stats["weight"] * change if result["comparable"] else None
    return result


def combination_pairs(plan):
    """Name both order-specific comparisons against the base and each single treatment."""
    names = plan["factorial"]
    if not names:
        return {}
    controls = {"base": plan["base"], "T": names["T"], "F": names["F"]}
    return {order + ":" + key: (reference, names[order])
            for order in ("TF", "FT") for key, reference in controls.items()}


def calculate(points, coefficients, base, resources, combinations=None, costs=()):
    """Compute every contrast, savings and throughput in a single replicate."""
    metrics = next(iter(points.values())).keys()
    deltas = {name: contrast(points, terms, metrics) for name, terms in coefficients.items()}
    ratios = {name: pair_metrics(points[base], point, resources)
              for name, point in points.items() if name != base}
    values = {"arms": points, "effects": deltas, "ratios": ratios}
    if combinations:
        comparisons = values["combination"] = {}
        for key, (reference, candidate) in combinations.items():
            left, right = points[reference], points[candidate]
            metrics = contrast(points, {candidate: 1, reference: -1},
                               ("quality", *("assigned:" + k for k in resources)))
            for cost in costs:
                a, b = left[cost], right[cost]
                metrics[cost] = b / a if a and b is not None else None
            comparisons[key] = metrics
    return values


def resample(plan, groups, columns, coefficients, resources, observed, comparisons, costs):
    """Resample all arms together and retain joint frontier and reversal counts."""
    rng = random.Random(plan["seed"])
    axes = plan["policy"]["axes"]
    draws = plan["draws"]
    series = {kind: {name: {key: array("d") for key, value in metrics.items() if value is not None}
                     for name, metrics in data.items()} for kind, data in observed.items()}
    standings = frontier(observed["arms"], axes)
    relations = []
    if standings["complete"]:
        for a, b in combinations(columns, 2):
            relation = compare(observed["arms"][a], observed["arms"][b], axes)[0]
            relations.append({"a": a, "b": b, "observed": relation,
                              "counts": dict.fromkeys(("left", "right", "tradeoff", "tie", "undefined"), 0)})
    appearances = dict.fromkeys(columns, 0)
    undefined = 0
    for _ in range(draws):
        weights = mix(groups, plan["weights"], rng)
        points = estimate(columns, weights)
        values = calculate(points, coefficients, plan["base"], resources, comparisons, costs)
        for kind, treatments in series.items():
            for name, metrics in treatments.items():
                measured = values[kind][name]
                for key, samples in metrics.items():
                    if measured[key] is not None:
                        samples.append(measured[key])
        if not relations or any(p[m] is None for p in points.values() for m in axes):
            undefined += 1
            continue
        dominated = set()
        for pair in relations:
            a, b = pair["a"], pair["b"]
            relation = compare(points[a], points[b], axes)[0]
            pair["counts"][relation] += 1
            if relation in ("left", "right"):
                dominated.add(b if relation == "left" else a)
        for name in points.keys() - dominated:
            appearances[name] += 1
    for pair in relations:
        pair["counts"]["undefined"] = undefined
        opposite = {"left": "right", "right": "left"}.get(pair["observed"])
        pair["reversals"] = pair["counts"].get(opposite)
    standings["stability"] = {"appearances": appearances if undefined < draws else None,
                              "valid": draws - undefined, "undefined": undefined,
                              "relations": relations}
    return series, standings


def sensitivity(plan, groups, columns, coefficients, resources):
    """Recompute compact leave-one-cluster and alternate fixed-mix diagnostics."""
    variants = [("omit:" + c, mix(groups, plan["weights"], omit=c))
                for group in groups.values() for c in group]
    if plan["sensitivity_weights"]:
        variants.append(("alternate_mix", mix(groups, plan["sensitivity_weights"])))
    result = {}
    primary = plan["policy"]["primary"]
    for label, weights in variants:
        if weights is None:
            result[label] = None
            continue
        points = estimate(columns, weights)
        data = calculate(points, coefficients, plan["base"], resources)
        result[label] = {
            "effects": {n: {"quality_pp": v["quality_pp"], primary: v[primary]}
                        for n, v in data["effects"].items()},
            "index": {n: v["index:" + primary] for n, v in data["ratios"].items()},
            "frontier": frontier(points, plan["policy"]["axes"])["members"],
        }
    return result


def analyze(plan, rows, *, trusted=False, legacy=False):
    """Score one block with fixed assignment membership and joint uncertainty."""
    by_arm, groups, clusters = tables(plan, rows)
    resources = tuple(sorted(rows[0]["resources"]))
    coefficients = effects(plan)
    weights = mix(groups, plan["weights"])
    columns = {n: cluster_means(a.values(), clusters, resources) for n, a in by_arm.items()}
    points = estimate(columns, weights)
    policy = plan["policy"]
    cross = combination_pairs(plan)
    costs = sorted({OPERATING, policy["primary"], *policy["guardrails"]})
    observed = calculate(points, coefficients, plan["base"], resources, cross, costs)
    samples, standings = resample(plan, groups, columns, coefficients, resources, observed, cross, costs)
    draws, confidence = plan["draws"], policy["confidence"]
    family = len(policy["family"]) * (2 + len(policy["guardrails"]))
    arms = {n: describe(a.values(), resources, points[n]) for n, a in by_arm.items()}
    intervals = {}
    for kind, treatments in observed.items():
        intervals[kind] = {}
        for name, values in treatments.items():
            intervals[kind][name] = {
                key: interval(samples[kind][name].get(key, []), draws, confidence)
                for key in values}
    comparisons = {}
    for name, arm in by_arm.items():
        if name == plan["base"]:
            continue
        paired = pairs(by_arm[plan["base"]], arm, dict(zip(clusters, weights, strict=True)))
        if paired["comparable"]:
            control = columns[plan["base"]]
            for i, cluster in enumerate(clusters):
                paired["per_cluster"][cluster]["assigned_delta"] = {
                    key: weights[i] * (columns[name][key][i] - control[key][i])
                    if columns[name][key] is not None and control[key] is not None else None
                    for key in resources}
        adjusted = {"quality_pp": interval(samples["effects"][name].get("quality_pp", []),
                                           draws, confidence, max(1, family))}
        for key in (policy["primary"], *policy["guardrails"]):
            adjusted[key] = interval(samples["ratios"][name].get("saving:" + key, []),
                                     draws, confidence, max(1, family))
        paired["adjusted_intervals"] = adjusted
        paired["decision"] = decision(plan, name, paired, adjusted, arms,
                                      [len(g) for g in groups.values()], trusted, legacy)
        comparisons[name] = paired
    result = {"base": plan["base"], "arms": arms, "comparisons": comparisons,
            "effects": observed["effects"], "coefficients": coefficients, "ratios": observed["ratios"],
            "intervals": intervals, "frontier": standings, "clusters": len(clusters),
            "sensitivity": sensitivity(plan, groups, columns, coefficients, resources),
            "inference": {"weights": plan["weights"], "draws": draws, "seed": plan["seed"],
                          "confidence": confidence, "bonferroni_tests": family}}
    combined = None
    if cross:
        checks = {}
        for key, (reference, candidate) in cross.items():
            check = checks[key] = {"reference": reference, "candidate": candidate,
                                  "pairs": pairs(by_arm[reference], by_arm[candidate],
                                                 dict(zip(clusters, weights, strict=True))),
                                  "quality_and_cost_ratios": observed["combination"][key]}
            if key.startswith("TF:"):
                check["simultaneous"] = {
                    metric: interval(samples["combination"][key].get(metric, []), draws, confidence,
                                     3 * (2 + len(policy["guardrails"])), one_sided=True)
                    for metric in ("quality_pp", OPERATING, *policy["guardrails"])}
        joint = joint_decision(plan, checks, arms, [len(group) for group in groups.values()], trusted)
        result["combination"] = {"checks": checks, "joint_tf": joint}
        if joint["action"] == "eligible_in_tested_block":
            combined = joint["candidate"]
    qualified = trusted and not legacy and not plan["synthetic"] and plan["stage"] == "held-out"
    standings.update(frontier_views(points, policy["axes"], arms, comparisons,
                                    qualified=qualified, combined=combined))
    return result
