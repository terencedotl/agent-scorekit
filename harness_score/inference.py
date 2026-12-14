"""Paired contrasts, joint frontier stability and conservative decision gates."""

from itertools import combinations
from math import floor

from .study import enabled
from .usage import OPERATING, QUALITY

PROTOCOL = "paired-harness-v1-2026-12-12"


def interval(values, draws, confidence, family=1, *, one_sided=False):
    """Compute linearly interpolated percentiles and preserve undefined draws."""
    values = sorted(values)
    tail = (1 - confidence) / (family if one_sided else 2 * family)
    result = {"valid": len(values), "undefined": draws - len(values),
              "lower": None, "upper": None, "tail": tail}
    if values:
        for key, quantile in (("lower", tail), ("upper", 1 - tail)):
            index = quantile * (len(values) - 1)
            lo = floor(index)
            hi = min(lo + 1, len(values) - 1)
            result[key] = values[lo] + (values[hi] - values[lo]) * (index - lo)
    return result


def quality_rule(lower, upper, margin):
    """Apply the prespecified absolute loss rule in percentage points."""
    if margin is None or lower is None or upper is None:
        return "insufficient"
    if lower > -margin:
        return "noninferior"
    if upper < -margin:
        return "loss"
    return "inconclusive"


def reliable(ci):
    """Disallow undefined, degenerate or poorly resolved percentile bounds."""
    return (ci["undefined"] == 0 and ci["valid"] * ci["tail"] >= 10 - 1e-9
            and ci["lower"] is not None and ci["lower"] < ci["upper"])


def decision(plan, name, paired, adjusted, arms, counts, trusted, legacy, *, joint_reference=None):
    """Keep eligibility, non-inferiority and practical resource gains separate."""
    policy = plan["policy"]
    base = joint_reference or plan["base"]
    reasons = []
    if legacy:
        reasons.append("legacy_descriptive_only")
    if plan["synthetic"]:
        reasons.append("synthetic_only")
    if plan["stage"] != "held-out":
        reasons.append("diagnostic_only")
    if not trusted:
        reasons.append("unverified_provenance")
    if name not in policy["family"]:
        reasons.append("not_confirmatory")
    if not paired["comparable"]:
        reasons.append("incomplete_or_mismatched_assignments")
    if sum(counts) < max(20, policy["min_clusters"]) or min(counts) < 2:
        reasons.append("insufficient_independent_clusters")
    if paired["discordant_clusters"] < max(5, policy["min_discordant"]):
        reasons.append("sparse_discordance")
    if policy["margin_pp"] is None:
        reasons.append("missing_margin")
    ci = adjusted["quality_pp"]
    if not reliable(ci):
        reasons.append("unreliable_quality_interval")
    quality = "insufficient" if reasons else quality_rule(ci["lower"], ci["upper"],
                                                           policy["margin_pp"])
    if quality != "noninferior":
        reasons.append("quality_not_cleared")
    if not legacy and not joint_reference and len(enabled(plan["arms"][name])) > 1:
        reasons.append("baseline_alone_cannot_clear_combination")
    if arms[name]["critical_slots"]:
        reasons.append("critical_violation")
    if arms[base]["critical_slots"]:
        reasons.append("critical_control")
    if arms[name]["unknown_safety"] or arms[base]["unknown_safety"]:
        reasons.append("incomplete_safety_evidence")
    if any(arms[n].get("complete_rosters") != arms[n]["planned"] for n in (base, name)):
        reasons.append("incomplete_model_roster")
    if paired["protected_losses"]:
        reasons.append("protected_loss")
    if any(arm["point"][metric] is None for arm in arms.values() for metric in policy["axes"]):
        reasons.append("incomplete_declared_axes")
    threshold = policy["minimum_saving"]
    benefit = adjusted[OPERATING if joint_reference else policy["primary"]]
    if not threshold or not reliable(benefit) or (
            benefit["upper"] >= 1 - threshold if joint_reference else benefit["lower"] < threshold):
        reasons.append("meaningful_saving_not_established")
    for metric, cap in sorted(policy["guardrails"].items()):
        bound = adjusted[metric]
        if not reliable(bound) or (bound["upper"] > 1 + cap if joint_reference else bound["lower"] < -cap):
            reasons.append("guardrail_not_cleared_" + metric)
    if arms[name]["critical_slots"] or paired["protected_losses"]:
        action = "blocked"
    elif quality == "loss":
        action = "reject"
    elif reasons:
        action = "no_recommendation"
    else:
        action = "eligible"
    return {"quality": quality, "action": action, "reasons": reasons}


def joint_decision(plan, checks, arms, counts, trusted, *, calibrated=False):
    """Apply six strict bounds, withholding a formal choice from uncalibrated estimates."""
    policy, names = plan["policy"], plan["factorial"]
    joint = policy.get("joint_tf") or {}
    candidate = names["TF"]
    reasons = []
    if (joint.get("candidate") != candidate or not joint.get("protocol_sha256")
            or policy["family"] != [candidate] or policy["primary"] != OPERATING
            or policy["confidence"] != 0.95 or plan["draws"] != 100_000
            or policy["margin_pp"] != 5 or policy["minimum_saving"] != 0.1 or policy["guardrails"]):
        reasons.append("unregistered_or_incomplete_confirmatory_protocol")
    if not calibrated:
        reasons.append("uncalibrated_percentile_bootstrap")
    if not joint.get("operating_boundary_sha256"):
        reasons.append("missing_operating_boundary")
    if not joint.get("power_sha256") or (joint.get("planned_power") or 0) < 0.8:
        reasons.append("insufficient_joint_power_evidence")
    if any(arm["critical_slots"] for arm in arms.values()):
        reasons.append("critical_violation")
    decisions = {}
    for key, control in (("base", plan["base"]), ("T", names["T"]), ("F", names["F"])):
        check = checks["TF:" + key]
        outcome = decision(plan, candidate, check["pairs"], check["simultaneous"], arms,
                           counts, trusted, False, joint_reference=control)
        decisions[control] = outcome
        if outcome["action"] != "eligible":
            reasons.append("not_cleared_against_" + control)
    return {"candidate": candidate, "resource": OPERATING, "comparators": decisions,
            "protocol": PROTOCOL, "calibrated": calibrated,
            "one_sided_family_error": 1 - policy["confidence"],
            "endpoints": 3 * (2 + len(policy["guardrails"])), "reasons": reasons,
            "action": "no_recommendation" if reasons else "eligible_in_tested_block",
            "universal_default": False, "ft_equivalence": None}


def effects(plan):
    """Declare differences from control and both order-specific factorial contrasts."""
    base = plan["base"]
    contrasts = {name: {name: 1, base: -1} for name in plan["arms"] if name != base}
    if plan["factorial"]:
        t, f, tf, ft = [plan["factorial"][k] for k in ("T", "F", "TF", "FT")]
        for label, both in (("TF", tf), ("FT", ft)):
            contrasts[f"interaction:{label}"] = {both: 1, t: -1, f: -1, base: 1}
            contrasts[f"main:T:{label}"] = {t: 0.5, base: -0.5, both: 0.5, f: -0.5}
            contrasts[f"main:F:{label}"] = {f: 0.5, base: -0.5, both: 0.5, t: -0.5}
        contrasts["order:TF-FT"] = {tf: 1, ft: -1}
    return contrasts


def compare(a, b, axes):
    """Return the exact relation and objectives strictly favoring each point."""
    left, right = [], []
    for metric, direction in axes.items():
        x, y = a[metric], b[metric]
        if x is None or y is None:
            return "undefined", [], []
        if x != y:
            (left if (x > y) == (direction == "max") else right).append(metric)
    relation = ("tradeoff" if right else "left") if left else ("right" if right else "tie")
    return relation, left, right


def frontier(points, axes):
    """Keep an incomplete set of measured competitors distinct from the full frontier."""
    axes = dict(sorted(axes.items()))
    missing = {n: [m for m in axes if p[m] is None] for n, p in points.items()}
    missing = {n: ms for n, ms in missing.items() if ms}
    result = {"axes": axes, "missing": missing, "complete": not missing,
              "members": None, "dominated": {}, "ties": []}
    measured = points.keys() - missing.keys()
    view = result
    if missing:
        view = result["partial"] = {"dominated": {}, "ties": [], "incomparable": sorted(missing)}
    for a, b in combinations(sorted(measured), 2):
        relation, left, right = compare(points[a], points[b], axes)
        if relation == "tie":
            view["ties"].append([a, b])
        elif relation in ("left", "right"):
            better, worse = (a, b) if left else (b, a)
            view["dominated"].setdefault(worse, []).append(
                {"by": better, "better_on": left or right})
    view["members"] = sorted(measured - view["dominated"].keys())
    return result


def frontier_views(points, axes, arms, comparisons, *, qualified, combined=None):
    """Separate two-axis descriptions, safety exclusions and actual decision eligibility."""
    projections = [frontier(points, {k: axes[k] for k in pair})
                   for pair in combinations(sorted(axes), 2)] if len(axes) > 2 else []
    exclusions = {}
    for name, arm in arms.items():
        reasons = []
        if arm["critical_slots"]:
            reasons.append("critical_violation")
        if arm["unknown_safety"]:
            reasons.append("incomplete_safety_evidence")
        if any(points[name][k] is None for k in axes):
            reasons.append("incomplete_axes")
        if not qualified:
            reasons.append("descriptive_only")
        if name in comparisons and name != combined and comparisons[name]["decision"]["action"] != "eligible":
            reasons.append("decision_not_cleared")
        if reasons:
            exclusions[name] = reasons
    eligible = {k: v for k, v in points.items() if k not in exclusions}
    full = all("incomplete_axes" not in reasons for reasons in exclusions.values())
    return {"projections": projections, "excluded": exclusions,
            "eligible": frontier(eligible, axes) if eligible and full else None}


def pair_metrics(control, candidate, resources):
    """Calculate baseline-100 throughput and fractional savings at preserved output."""
    result = {}
    for metric in resources:
        a, b = control[metric], candidate[metric]
        result["saving:" + metric] = 1 - b / a if a and b is not None else None
        result["index:" + metric] = 100 * a / b if a and b else None
    return result


def contrast(point, coefficients, metrics):
    """Compute percentage-point effects and resource differences at fixed mix."""
    result = {}
    for metric in metrics:
        terms = [point[arm][metric] for arm in coefficients]
        delta = None
        if None not in terms:
            delta = sum(x * w for x, w in zip(terms, coefficients.values(), strict=True))
            if metric in QUALITY:
                delta *= 100
        result[metric + "_pp" if metric in QUALITY else metric] = delta
    return result
