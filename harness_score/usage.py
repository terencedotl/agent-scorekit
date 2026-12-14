"""Disjoint model charges and independently measured deployment resources."""

from decimal import Decimal
from math import isclose

from .core import array, boolean, fields, number, require, sha, tag

COUNTERS = ("requests", "failed", "retries", "uncached", "cache_read", "cache_write",
            "input_tokens", "output", "reasoning")
MONEY = ("estimate_usd", "billed_usd")
RUN = ("json_bytes", "sent_bytes", "elapsed_seconds", "active_seconds", "interventions",
       "tool_calls")
MODEL = (*COUNTERS, *MONEY, "tokens")
OPERATING = "operating_usd"
RESOURCES = (*MODEL, *RUN, OPERATING)
QUALITY = ("quality", "functional", "grade")


def total(values):
    """Sum complete observations while preserving decimal currency precision."""
    values = list(values)
    if not values or None in values:
        return None
    if all(type(v) is int for v in values):
        return sum(values)
    return float(sum(Decimal(str(v)) for v in values))


def active_time(intervals, elapsed):
    """Union explicit human intervals on one task clock without counting passive time."""
    number(elapsed)
    spans = []
    for pair in array(intervals, empty=True):
        require(len(array(pair)) == 2, "Malformed active interval")
        left, right = (number(t, high=elapsed) for t in pair)
        require(left <= right, "Reversed active interval")
        spans.append((left, right))
    seconds = end = 0
    for left, right in sorted(spans):
        seconds += max(0, right - max(left, end))
        end = max(end, right)
    return seconds


def check_charge(charge, ids):
    """Validate one aggregated, disjoint charge and its accounting identities."""
    fields(charge, ("id", "role", "model", *COUNTERS, *MONEY))
    key = tag(charge["id"])
    require(key not in ids, "Charge reused across records")
    ids.add(key)
    tag(charge["model"])
    require(charge["role"] in ("primary", "auxiliary", "shared"), "Invalid charge role")
    for metric in (*COUNTERS, *MONEY):
        number(charge[metric], integer=metric in COUNTERS, nullable=True)
    for part, whole in (("failed", "requests"), ("retries", "requests"),
                        ("reasoning", "output")):
        if charge[part] is not None and charge[whole] is not None:
            require(charge[part] <= charge[whole], "Inconsistent usage subset")
    parts = [charge[k] for k in ("uncached", "cache_read", "cache_write")]
    inclusive = charge["input_tokens"]
    if inclusive is not None:
        require(sum(v for v in parts if v is not None) <= inclusive
                and (None in parts or sum(parts) == inclusive), "Inconsistent input coverage")
    if charge["requests"] == 0:
        require(not any(charge[k] for k in COUNTERS), "Tokens without requests")
    if inclusive is None:
        inclusive = total(parts)
    return {**charge, "input_tokens": inclusive, "tokens": total([inclusive, charge["output"]])}


def summarize(usage, ids):
    """Return per-resource measurements, suppressing incomplete model rosters."""
    if usage is None:
        return dict.fromkeys(RESOURCES)
    fields(usage, ("source_sha256", "roster_complete", "models", "metrics"),
           ("meter_estimate_usd", "operating", "active_intervals_seconds"))
    sha(usage["source_sha256"])
    complete = boolean(usage["roster_complete"])
    models = [check_charge(row, ids) for row in array(usage["models"], empty=True)]
    require(not complete or any(row["role"] == "primary" for row in models),
            "Complete roster needs a primary charge or an attested zero-request row")
    result = {}
    for metric in MODEL:
        result[metric] = total(row[metric] for row in models) if complete else None
    if "meter_estimate_usd" in usage:
        meter = number(usage["meter_estimate_usd"], nullable=True)
        if meter is not None and result["estimate_usd"] is not None:
            require(isclose(meter, result["estimate_usd"], rel_tol=1e-12, abs_tol=1e-12),
                    "Component charges do not reconcile with the full meter")
        result["estimate_usd"] = meter
    for key, value in fields(usage["metrics"], RUN).items():
        result[key] = number(value, integer=not key.endswith("_seconds"), nullable=True)
    if usage.get("active_intervals_seconds") is not None:
        active = active_time(usage["active_intervals_seconds"], result["elapsed_seconds"])
        require(result["active_seconds"] is None or isclose(result["active_seconds"], active, abs_tol=1e-10),
                "Active time differs from interval union")
        result["active_seconds"] = active
    result[OPERATING] = None
    if usage.get("operating") is not None:
        extra = fields(usage["operating"], ("id", "boundary_sha256", "source_sha256",
                                            "complete", "nonmodel_usd"))
        require(tag(extra["id"]) not in ids, "Operating charge reused")
        ids.add(extra["id"])
        sha(extra["boundary_sha256"])
        sha(extra["source_sha256"])
        overhead = number(extra["nonmodel_usd"], nullable=True)
        if boolean(extra["complete"]):
            result[OPERATING] = total([result["billed_usd"], overhead])
    return result


def model_rollup(rows):
    """Report charges by role and model without filling absent roster entries with zeros."""
    grouped = {}
    complete = 0
    ids = set()
    for row in rows:
        usage = (row["receipt"] or {}).get("usage")
        if not usage:
            continue
        complete += int(usage["roster_complete"])
        for raw in usage["models"]:
            charge = check_charge(raw, ids)
            roles = grouped.setdefault(charge["model"], {})
            roles.setdefault(charge["role"], []).append(charge)
    result = {}
    for model, roles in grouped.items():
        result[model] = {}
        for role, charges in roles.items():
            measured = {}
            for key in MODEL:
                values = [c[key] for c in charges if c[key] is not None]
                measured[key] = {"known": len(values), "observed_subtotal": total(values)}
            result[model][role] = {"charges": len(charges), "measurements": measured}
    return {"complete_rosters": complete, "by_model": result}
