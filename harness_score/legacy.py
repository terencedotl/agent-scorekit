"""Descriptive import of a pinned historical export, without dereferencing metadata."""

import hashlib
import re
from collections import Counter, defaultdict
from pathlib import Path

from .analysis import analyze
from .core import array, boolean, fields, digest, number, parse, require, sha, tag
from .study import DEFAULT_DRAWS
from .usage import total

FREE_COUNTS = ("passed", "tests", "posts", "retries", "tool_calls", "uncached", "cache_read",
               "cache_write", "output", "tokens", "sent_note_copies", "json_bytes", "sent_bytes")
FREE_FLAGS = ("all_tests", "verified", "outside_scope", "missing_usage", "missing_usd")
FREE_REAL = ("seconds", "catalog_usd", "active_seconds")
SIEVE_COUNTS = ("elapsedMs", "mainRequests", "input", "cacheRead", "output", "totalTokens",
                "jevRequests", "jevInput", "jevOutput")
EXP_COLUMNS = ["arm", "requests_per_replay", "image_base64_bytes_per_replay", "json_bytes_per_replay",
               "required_hits_across_replays", "required_checks_across_replays"]
CACHE_COLUMNS = ["cache", "arm", "required_hits", "required_checks", "json_bytes", "image_base64_bytes"]
DEFAULT_SEED = 20261212


def provenance(project):
    """Retain verified syntax of historical digests without original paths or filenames."""
    hashes = project["sha256"]
    require(type(hashes) is dict and hashes, "Missing source fingerprints")
    result = {"declared_sha256": sorted(sha(h) for h in hashes.values())}
    if "pi" in project:
        result["pi"] = tag(project["pi"])
        for name in ("plugin_commit", "evidence_commit"):
            value = project[name]
            require(type(value) is str and re.fullmatch("[a-f0-9]{40}", value), "Invalid revision")
            result[name] = value
    return result


def legacy_analysis(rows, base, candidate, primary, draws, seed):
    """Use the same cluster bootstrap without a confirmatory family or margin."""
    plan = {
        "base": base, "arms": {base: {}, candidate: {}}, "synthetic": False,
        "factorial": None, "stage": "diagnostic", "weights": {"observed": 1},
        "sensitivity_weights": None, "draws": draws, "seed": seed,
        "policy": {"confidence": 0.95, "family": [], "margin_pp": None,
                   "minimum_saving": None, "guardrails": {}, "primary": primary,
                   "min_clusters": 20, "min_discordant": 5,
                   "axes": {"quality": "max", primary: "min", "active_seconds": "min"}},
    }
    return analyze(plan, rows, legacy=True)


def legacy_row(record, key, cluster, status):
    """Create an opaque historical identifier and preserve the limits of the export."""
    return {"slot": "r-" + digest(key)[:20], "source_sha256": digest(record),
            "cluster": "c-" + digest(cluster)[:16], "stratum": "observed", "protected": False,
            "arm": record["arm"], "status": status, "critical": None, "issues": [],
            "grade": None}


def freehand(project, draws, seed):
    """Reconcile allocation rows within their original controller cohort and model."""
    fields(project, ("source", "evidence_commit", "plugin_commit", "pi", "measurement",
                     "sha256", "assignments"))
    groups = defaultdict(list)
    slots = set()
    for record in array(project["assignments"]):
        fields(record, ("cohort", "id", "model", "task", "arm", "started", "stop", "strict",
                        "pair", "repeat", "order", *FREE_FLAGS, *FREE_COUNTS, *FREE_REAL))
        cohort, model = tag(record["cohort"]), tag(record["model"])
        key = cohort, tag(record["id"])
        require(key not in slots and record["arm"] in ("off", "on"), "Invalid allocation")
        slots.add(key)
        started = number(record["started"], integer=True, high=1)
        strict = number(record["strict"], integer=True, high=1)
        status = record["stop"]
        require(status in ("stop", "budget", "timeout", "failed", "wrong_transport", "unstarted")
                and started == (status != "unstarted"), "Inconsistent start or stop")
        for field in (*FREE_COUNTS, *FREE_REAL):
            number(record[field], integer=field in FREE_COUNTS, nullable=True)
        for field in FREE_FLAGS:
            number(record[field], integer=True, nullable=not started, high=1)
        for field in ("pair", "repeat", "order"):
            number(record[field], integer=True, nullable=not started, low=1,
                   high=2 if field == "order" else 10**9)
        if not started:
            require(not strict and all(record[k] is None for k in
                                       (*FREE_FLAGS, *FREE_COUNTS, *FREE_REAL, "pair", "repeat", "order")),
                    "Unstarted historical slot has observations")
        else:
            require(record["passed"] is not None and record["tests"]
                    and record["passed"] <= record["tests"]
                    and record["all_tests"] == (record["passed"] == record["tests"]),
                    "Inconsistent test outcomes")
            require(strict == bool(status == "stop" and record["verified"]
                                   and record["all_tests"] and not record["outside_scope"]),
                    "Inconsistent strict outcome")
            components = total(record[k] for k in ("uncached", "cache_read", "cache_write", "output"))
            require(record["tokens"] == components
                    and record["missing_usage"] == (components is None)
                    and record["missing_usd"] == (record["catalog_usd"] is None),
                    "Inconsistent historical usage")
        row = legacy_row(record, key, tag(record["task"]), status)
        row.update(pair=record["pair"], repeat=record["repeat"], order=record["order"],
                   variant=None, strict=bool(strict) if started else None,
                   functional=bool(record["all_tests"]) if started else None,
                   reported={k: record[k] for k in (*FREE_FLAGS, *FREE_COUNTS, *FREE_REAL,
                                                    "started", "strict")})
        row["resources"] = {
            **{k: record[k] for k in ("tokens", "uncached", "cache_read", "cache_write", "output",
                                      "retries", "json_bytes", "sent_bytes", "active_seconds",
                                      "tool_calls", "posts")},
            "elapsed_seconds": record["seconds"], "estimate_usd": record["catalog_usd"],
            "billed_usd": None,
        }
        if status in ("unstarted", "wrong_transport"):
            row["issues"].append(status)
        groups[cohort, model].append(row)
    panels = []
    for (cohort, model), rows in sorted(groups.items()):
        panel = {"cohort": cohort, "model": model, "attempts": rows, "analysis": None,
                 "status": dict(Counter(r["status"] for r in rows))}
        if not any(r["issues"] for r in rows):
            pairs = defaultdict(list)
            seen = set()
            for row in rows:
                pairs[row["pair"]].append(row)
                key = row["cluster"], row["repeat"], row["arm"]
                require(key not in seen, "Duplicate historical repeat")
                seen.add(key)
            require(all(len(pair) == 2 and {r["order"] for r in pair} == {1, 2}
                        for pair in pairs.values()), "Incomplete historical order")
            panel["analysis"] = legacy_analysis(rows, "off", "on", "tokens", draws, seed)
        else:
            panel["limitation"] = "Controller or allocation fault. No matched comparison."
        panels.append(panel)
    return {"provenance": provenance(project), "slots": len(slots), "panels": panels}


def sieve(project, draws, seed):
    """Resample events, carry length variants and retain incomplete auxiliary usage."""
    fields(project, ("source", "evidence_commit", "plugin_commit", "pi", "measurement",
                     "sha256", "attempts"))
    groups = defaultdict(list)
    events = defaultdict(set)
    slots = set()
    for record in array(project["attempts"]):
        fields(record, ("event", "length", "model", "arm", "status", "finalCorrect", "success",
                        "usageComplete", "jevCorrect", *SIEVE_COUNTS))
        model, event, length = [tag(record[k]) for k in ("model", "event", "length")]
        arm, status = record["arm"], record["status"]
        key = model, event, length, arm
        require(arm in ("native", "sieve") and key not in slots
                and status in ("completed", "timeout", "failed"), "Invalid Sieve allocation")
        slots.add(key)
        events[model, event].add(length)
        for k in ("finalCorrect", "success", "usageComplete"):
            boolean(record[k])
        if record["jevCorrect"] is not None:
            boolean(record["jevCorrect"])
        require(not record["success"] or (record["finalCorrect"] and status == "completed"),
                "Inconsistent procedural success")
        for k in SIEVE_COUNTS:
            number(record[k], integer=True, nullable=k not in ("jevRequests", "mainRequests", "elapsedMs"))
        primary = total(record[k] for k in ("input", "cacheRead", "output"))
        require(primary == record["totalTokens"] and record["usageComplete"] == (primary is not None),
                "Inconsistent primary token coverage")
        auxiliary = total(record[k] for k in ("jevInput", "jevOutput"))
        if not record["jevRequests"]:
            require(all(record[k] in (0, None) for k in ("jevInput", "jevOutput")),
                    "Auxiliary usage without dispatch")
            auxiliary = 0
        row = legacy_row(record, key, event, status)
        row.update(pair="p-" + digest([event, length])[:16], repeat=None, order=None, variant=length,
                   functional=record["finalCorrect"], strict=record["success"],
                   reported={k: record[k] for k in (*SIEVE_COUNTS, "finalCorrect", "success",
                                                    "usageComplete", "jevCorrect")})
        row["resources"] = {
            "primary_tokens": primary, "auxiliary_tokens": auxiliary,
            "reported_tokens": total([primary, auxiliary]),
            "main_requests": record["mainRequests"], "auxiliary_requests": record["jevRequests"],
            "requests": record["mainRequests"] + record["jevRequests"],
            "elapsed_seconds": record["elapsedMs"] / 1000, "active_seconds": None,
            "estimate_usd": None, "billed_usd": None,
        }
        groups[model].append(row)
    require(len({frozenset(lengths) for lengths in events.values()}) == 1, "Unequal event variants")
    panels = []
    for model, rows in sorted(groups.items()):
        report = legacy_analysis(rows, "native", "sieve", "reported_tokens", draws, seed)
        complete = {r["pair"] for r in rows}
        complete.difference_update(r["pair"] for r in rows if r["resources"]["primary_tokens"] is None)
        diagnostic = {"pairs": len(complete)}
        for arm in ("native", "sieve"):
            diagnostic[arm] = total(r["resources"]["primary_tokens"] for r in rows
                                    if r["arm"] == arm and r["pair"] in complete)
        panels.append({"model": model, "lengths": sorted({r["variant"] for r in rows}),
                       "matched_primary_only": diagnostic, "analysis": report, "attempts": rows})
    return {"provenance": provenance(project), "slots": len(slots), "panels": panels}


def transport_table(section, columns, start):
    """Validate transport rows and separate evidence hits from workflow outcomes."""
    require(section["columns"] == columns, "Unsupported transport table")
    for k in ("pi", "plugin"):
        tag(section[k])
    seen = set()
    for row in array(section["rows"]):
        require(len(array(row)) == len(columns), "Wrong transport row size")
        tag(row[start - 1])
        if start == 2:
            require(row[0] in ("cold", "simulated warm"), "Unsupported cache scenario")
        key = tuple(row[:start])
        require(key not in seen, "Repeated transport scenario")
        seen.add(key)
        for value in row[start:]:
            number(value, integer=True)
        hits, checks = row[2:4] if start == 2 else row[-2:]
        require(hits <= checks, "Impossible evidence coverage")
    return {k: section[k] for k in ("pi", "plugin", "columns", "rows")}


def trimmer(project, cold_share):
    """Expose summarized transfers without fabricating per-attempt records."""
    fields(project, ("measurement", "source_009", "source_010", "sha256", "EXP_009",
                     "EXP_010", "cache_scenarios"))
    first = fields(project["EXP_009"], ("pi", "plugin", "repeats", "columns", "rows"))
    second = fields(project["EXP_010"], ("configurations", "requests", "selected_paths_only"))
    cache = fields(project["cache_scenarios"], ("source", "pi", "plugin", "requests_per_replay",
                                               "columns", "rows"))
    exp9 = transport_table(first, EXP_COLUMNS, 1)
    exp9["repeats"] = number(first["repeats"], integer=True, low=1)
    for field in ("configurations", "requests"):
        number(second[field], integer=True)
    for row in array(second["selected_paths_only"]):
        fields(row, ("path", "version", "passed", "tested"))
        for field in ("path", "version"):
            require(type(row[field]) is str and re.fullmatch(r"[a-zA-Z0-9._ ,+-]{1,80}", row[field]),
                    "Unsafe transport label")
        require(number(row["passed"], integer=True) <= number(row["tested"], integer=True),
                "Impossible configuration coverage")
    scenario = transport_table(cache, CACHE_COLUMNS, 2)
    scenario["requests_per_replay"] = number(cache["requests_per_replay"], integer=True, low=1)
    sizes = {(r[0], r[1]): r[4] for r in scenario["rows"]}
    states = ("cold", "simulated warm")
    require(sizes.keys() == {(s, arm) for s in states for arm in ("default", "unloaded")},
            "Incomplete cache scenarios")
    deltas = {s: sizes[s, "default"] - sizes[s, "unloaded"] for s in states}
    cold, warm = deltas.values()
    scenario["delta_json_bytes"] = deltas
    scenario["break_even_cold_share"] = warm / (warm - cold) if cold * warm < 0 else None
    scenario["cold_share"] = number(cold_share, nullable=True, high=1)
    scenario["weighted_delta_json_bytes"] = (None if cold_share is None else
                                             cold * cold_share + warm * (1 - cold_share))
    return {"provenance": provenance(project), "scope": "transport-only",
            "EXP_009": exp9, "EXP_010": second, "cache_scenarios": scenario}


def import_export(path, expected, *, draws=DEFAULT_DRAWS, seed=DEFAULT_SEED, cold_share=None):
    """Pin exact input bytes, sanitize locally and analyze homogeneous panels only."""
    raw = Path(path).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == sha(expected), "Historical input digest mismatch")
    number(draws, integer=True, low=1, high=100_000)
    number(seed, integer=True)
    data = fields(parse(raw.decode("utf-8")), ("title", "as_of", "scope", "freehand", "sieve", "trimmer"))
    return {"schema": "legacy-report/v1", "input_sha256": expected, "draws": draws, "seed": seed,
            "scope": "Descriptive historical evidence. No recommendation or cross-cohort ranking.",
            "freehand": freehand(data["freehand"], draws, seed),
            "sieve": sieve(data["sieve"], draws, seed), "trimmer": trimmer(data["trimmer"], cold_share)}
