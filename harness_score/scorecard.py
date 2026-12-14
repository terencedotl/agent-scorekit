"""Offline Pareto scores and cost diagnostics derived from a verified report."""

from pathlib import Path

from .core import canonical, digest
from .usage import MONEY, OPERATING, total

SCHEMA = "agent-scorekit/scorecard-v1"
COSTS = (OPERATING, *MONEY, "tokens", "elapsed_seconds", "active_seconds")


def pareto_scores(frontier, names):
    """Measure the share of peers that do not strictly dominate each configuration.

    Args:
        frontier: Observed frontier over the frozen objectives.
        names: All configurations in the original panel.

    Returns:
        Panel-relative scores, or nulls when any required coordinate is absent.
    """
    peers = len(names) - 1
    return {
        name: 100 * (peers - len(frontier["dominated"].get(name, []))) / peers
        if frontier["complete"] and peers > 0 else None
        for name in names
    }


def cost_detail(metric, arm, rows, shared):
    """Separate full effort from the diagnostic cost on shared successes.

    Args:
        metric: Resource measured in a single unit.
        arm: Standardized statistics for this configuration.
        rows: All assigned attempts for the configuration.
        shared: Baseline and candidate rows where both strictly passed.

    Returns:
        Raw spend by outcome, weighted unit costs and equally weighted matched costs.
    """
    resource = arm["resources"][metric]
    split = {True: [], False: [], None: []}
    for row in rows:
        split[row["strict"]].append(row["resources"][metric])
    baseline = total(a["resources"][metric] for a, _ in shared)
    candidate = total(b["resources"][metric] for _, b in shared)
    return {
        "known": resource["known"], "total": resource["total"],
        "observed_subtotal": resource["observed_subtotal"],
        "by_outcome": {label: total(split[key]) if split[key] else 0
                       for label, key in (("passed", True), ("failed", False), ("unresolved", None))},
        "per_assignment": arm["point"]["assigned:" + metric],
        "per_pass": arm["point"][metric],
        "shared_passes": {
            "count": len(shared),
            "baseline_mean": baseline / len(shared) if baseline is not None else None,
            "candidate_mean": candidate / len(shared) if candidate is not None else None,
            "saving": 1 - candidate / baseline if baseline and candidate is not None else None,
        },
    }


def scorecard(result):
    """Project a scored study without changing its sealed evidence or verdicts.

    Args:
        result: Reconciled report with frozen axes, outcomes and cost accounting.

    Returns:
        JSON-ready scores, dominance witnesses, comparable costs and task details.
    """
    plan, analysis = result["plan"], result["analysis"]
    arms, base, front = analysis["arms"], analysis["base"], analysis["frontier"]
    scores = pareto_scores(front, arms)
    primary = plan["policy"]["primary"]
    metrics = list(dict.fromkeys((primary, *COSTS)))
    by_arm = {name: {} for name in arms}
    for row in result["attempts"]:
        by_arm[row["arm"]][row["pair"]] = row
    configs = {}
    for name, arm in arms.items():
        rows = by_arm[name]
        comparison = analysis["comparisons"].get(name)
        shared = []
        tasks = []
        for pair, row in rows.items():
            control = by_arm[base][pair]
            if (not row["issues"] and not control["issues"]
                    and control["strict"] is True and row["strict"] is True):
                shared.append((control, row))
            task = {key: row[key] for key in ("slot", "pair", "external_task", "repeat", "protected",
                                               "status", "critical", "strict", "functional", "issues")}
            task["costs"] = {key: row["resources"][key] for key in metrics}
            tasks.append(task)
        costs = {key: cost_detail(key, arm, rows.values(), shared) for key in metrics}
        for key, detail in costs.items():
            detail["saving"] = analysis["ratios"][name]["saving:" + key] if comparison else None
        configs[name] = {
            "score": scores[name], "dominators": front["dominated"].get(name, []) if front["complete"] else None,
            "appearances": (front["stability"]["appearances"] or {}).get(name),
            "coordinates": {key: arm["point"][key] for key in front["axes"]},
            "strict_rate": arm["point"]["quality"], "passed": arm["accepted"], "planned": arm["planned"],
            "known": arm["known_strict"], "critical": len(arm["critical_slots"]),
            "decision": comparison["decision"] if comparison else None,
            "outcomes": comparison["counts"]["strict"] if comparison else None,
            "protected_losses": comparison["protected_losses"] if comparison else [],
            "excluded": front["excluded"].get(name, []),
            "activation": arm["activation"], "costs": costs,
            "tasks": tasks,
        }
    return {
        "schema": SCHEMA, "report_sha256": digest(result), "study": plan["study"], "block": plan["block"],
        "synthetic": plan["synthetic"], "track": plan["track"], "stage": plan["stage"],
        "base": base, "primary": primary, "metrics": metrics, "axes": front["axes"],
        "missing": front["missing"], "eligible": (front["eligible"] or {}).get("members"),
        "valid_draws": front["stability"]["valid"], "draws": plan["draws"],
        "isolation": result["isolation"]["counts"], "arms": configs,
    }


def render_html(card):
    """Embed the scorecard as inert data in a self-contained report.

    Args:
        card: JSON-ready study projection.

    Returns:
        HTML with no executable input or external resources.
    """
    template = Path(__file__).with_name("report.html").read_text(encoding="utf-8")
    data = canonical(card).decode().replace("<", "\\u003c")
    return template.replace("<!--SCORECARD-->", data)
