"""Retrospective Pi serialization diagnostics. Never infer provider outcomes."""

import hashlib
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import VERSION
from .core import (archive_members, array, boolean, digest, fields, number, parse, require, sha,
                   slot_index, tag, write)
from .report import table

ARMS = ("P", "T", "F", "TF", "FT")
TARGET = {"T": "pi-session-trimmer", "F": "pi-freehand-mode"}
TRACE = {"order-trace": "observed", "observer-off": "no-observer"}
MEMBERS = ("plan", "attempts", "checks", "replay-inputs", *TRACE.values())
CONTROL = ("harness", "harness_version", "model", "route", "effort", "cache")
PLAN = ("slot_id", "study_id", "track", "scenario", "block_id", "task_id", "cluster_id",
        "variant", "repeat", "pair_id", "arm", "run_order", *CONTROL, "plugins", "input_sha256",
        "grader_id", "config", "allocation", "eligible_for_outcome_ranking")
ACTUAL_FLAGS = ("freehand_confirmed", "docs_shortened", "image_projection_triggered",
                "text_projection_triggered", "checkpoint_observed")
MEASURED = ("serialized_requests", "network_dispatches", "json_bytes", "mock_fetch_body_bytes",
            "network_bytes", "auxiliary_calls")
UNMEASURED = ("provider_usage", "cache_read_tokens", "cache_write_tokens", "actual_bill_usd",
              "catalog_usd", "active_seconds", "elapsed_seconds")
CHECKS = ("activation", "declarations", "history", "image_delivery", "feedback", "checkpoint",
          "grouping", "recovery", "actual_order", "cache_flag", "execution")
REQUEST_FLAGS = ("exact", "overwritten", "short", "preview", "ref", "textRef", "old", "new", "plain")
REQUEST_COUNTS = ("jsonBytes", "bodyBytes", "sysBytes", "img", "notes")


def recovery(before, after, injected, exact):
    """Distinguish a recoverable object from independent discovery of its reference."""
    for value in (before, after, injected, exact):
        if value is not None:
            boolean(value)
    autonomous = exact if after is True and injected is False else None
    return {"source_readable": True if exact else None, "reference_discoverable": after,
            "reference_lost": before and not after if before is not None and after is not None else None,
            "autonomous_recall": autonomous, "end_to_end_proof": autonomous is True}


def read_inputs(raw):
    """Hash the exact serialized UTF-8 line, excluding the line terminator."""
    result = {}
    for line in raw.splitlines():
        entry = fields(parse(line.decode()), ("family", "procedure", "model", "image_png_sha256",
                                              "method_sha256"))
        scenario = tag(entry["family"])
        require(scenario not in result and type(entry["procedure"]) is str and entry["procedure"],
                "Duplicate or missing replay procedure")
        if entry["image_png_sha256"] is not None:
            sha(entry["image_png_sha256"])
        sha(entry["method_sha256"])
        result[scenario] = {"sha256": hashlib.sha256(line).hexdigest(), "model": entry["model"],
                            "image": entry["image_png_sha256"] is not None}
    return result


def validate_slot(plan, inputs, versions):
    """Verify the common plan, treatment order and retrospective allocation."""
    fields(plan, PLAN)
    variant, scenario, arm = plan["variant"], tag(plan["scenario"]), plan["arm"]
    tag(plan["study_id"])
    tag(plan["grader_id"])
    require(variant in TRACE and arm in ARMS and scenario in inputs, "Unknown replay design")
    block = f"{variant}/{scenario}"
    repeat = number(plan["repeat"], integer=True, low=1)
    pair = f"{block}/{repeat}"
    require(plan["slot_id"] == f"{pair}/{arm}" and plan["block_id"] == block
            and plan["pair_id"] == pair and tag(plan["task_id"]) == plan["cluster_id"]
            and number(plan["run_order"], integer=True) == ARMS.index(arm) + 1,
            "Invalid replay identity or execution order")
    require(plan["track"] == "mechanism" and plan["allocation"] == "retrospective-scripted"
            and plan["eligible_for_outcome_ranking"] is False, "Invalid replay eligibility")
    require(plan["harness"] == "pi" and plan["effort"] is None
            and plan["model"] == inputs[scenario]["model"] and type(plan["model"]) is str
            and re.fullmatch(r"faux:[a-zA-Z0-9_.-]+", plan["model"])
            and plan["input_sha256"] == inputs[scenario]["sha256"], "Replay control mismatch")
    tag(plan["harness_version"])
    codex = scenario in ("codex-ordinary", "codex-sdk")
    route = "faux+openai-codex-responses-sse" if codex else "faux+openai-responses-sse"
    cache = "simulated-disabled" if scenario == "grouped-cold" else "simulated-session"
    require(plan["route"] == route and plan["cache"] == cache, "Incorrect route or cache control")
    hooks = [TARGET[k] for k in arm if k != "P"]
    plugins = array(plan["plugins"], empty=True)
    for plugin in plugins:
        fields(plugin, ("name", "version", "revision"))
        tag(plugin["version"])
        require(type(plugin["revision"]) is str and re.fullmatch("[a-f0-9]{40}", plugin["revision"])
                and versions.setdefault(tag(plugin["name"]), plugin) == plugin,
                "Mixed or invalid plugin versions")
    require([p["name"] for p in plugins] == hooks, "Planned hook order disagrees with arm")
    config = fields(plan["config"], ("tools", "trim_text_results", "codex_transport_declaration",
                                     "handler_observer", "checkpoint_insert"))
    traced = variant == "order-trace"
    require(config["handler_observer"] is traced and config["checkpoint_insert"] is (scenario == "checkpoint"),
            "Observer or checkpoint mismatch")
    trimmer = "T" in arm
    text = scenario in ("grouped-cold", "grouped-warm", "grouped-outside")
    tools = ["read"]
    if trimmer and scenario != "recall-blocked":
        tools.append("recall_context_image")
    if trimmer and text:
        tools.append("trimmer_recall_context_result")
    require(config["tools"] == tools and config["trim_text_results"] is (text if trimmer else None)
            and config["codex_transport_declaration"] == ("sse" if trimmer and scenario == "codex-sdk" else None),
            "Inconsistent treatment controls")
    return hooks


def validate_trace(plan, actual, trace, measured, hooks):
    """Cross-check request counters, observed handlers and delivery evidence."""
    fields(trace, ("family", "arm", "active", "simCache", "checkpoints", "marked", "confirmed",
                   "mode", "meter", "rawNote", "rawImg", "rawOld", "errors", "ctx", "start", "req"))
    arm, config = plan["arm"], plan["config"]
    require(trace["family"] == plan["scenario"] and trace["arm"] == arm
            and trace["active"] == config["tools"], "Wrong trace reference or active tools")
    for key in ("checkpoints", "marked", "meter", "rawImg", "errors"):
        number(trace[key], integer=True)
    for key in ("confirmed", "mode"):
        number(trace[key], integer=True, high=1)
    boolean(trace["rawNote"])
    boolean(trace["rawOld"])
    requests = array(trace["req"])
    require(len(requests) == measured["serialized_requests"] == len(array(trace["simCache"])),
            "Serialization count mismatch")
    for pair in trace["simCache"]:
        require(len(array(pair)) == 2 and all(type(v) is bool for v in pair)
                and (plan["cache"] != "simulated-disabled" or not any(pair)), "Cache flag mismatch")
    for request in requests:
        fields(request, (*REQUEST_FLAGS, *REQUEST_COUNTS, "tools", "noteOn", "codec"))
        for key in REQUEST_FLAGS:
            boolean(request[key])
        for key in REQUEST_COUNTS:
            number(request[key], integer=True)
        require(request["tools"] == trace["active"]
                and request["codec"] in ("plain", "zstd")
                and (request["codec"] != "plain" or request["bodyBytes"] == request["jsonBytes"])
                and len(array(request["noteOn"], empty=True)) == request["notes"],
                "Invalid serialized request evidence")
        for label in request["noteOn"]:
            tag(label)
    for field, raw in (("json_bytes", "jsonBytes"), ("mock_fetch_body_bytes", "bodyBytes")):
        require(measured[field] == sum(r[raw] for r in requests), "Request byte total mismatch")
    if config["handler_observer"]:
        code = "" if arm == "P" else arm
        start = trace["start"]
        require(actual["order_evidence"] == "extension_event_trace"
                and actual["effective_context_order"] == hooks and trace["ctx"] == code * len(requests)
                and type(start) is str and (start == "" if not code else
                    bool(start) and start == code * (len(start) // len(code))),
                "Unverified or mismatched hook order")
    else:
        require(actual["order_evidence"] == "not_measured"
                and actual["effective_context_order"] is None and trace["start"] == trace["ctx"] == "",
                "Unmeasured hook order must remain null")
    active = "F" in arm
    require(trace["confirmed"] == trace["mode"] == int(active)
            and actual["freehand_confirmed"] is active and actual["docs_shortened"] is active
            and all(q["short"] is active for q in requests), "Unconfirmed FreeHand activation")
    feedback = actual["feedback_mode"]
    require(feedback in (("eligible", "local-only") if active else ("absent",))
            and actual["usage_notes_prepared"] == trace["meter"]
            and actual["usage_note_copies"] == sum(r["notes"] for r in requests)
            and (feedback == "eligible" or not actual["usage_note_copies"])
            and (active or not trace["meter"]), "Feedback or usage note mismatch")
    image, text = any(r["ref"] for r in requests), any(r["textRef"] for r in requests)
    require(actual["image_projection_triggered"] is image and actual["text_projection_triggered"] is text
            and (not text or config["trim_text_results"] is True)
            and (not image or ("recall_context_image" in trace["active"]
                               and plan["scenario"] != "codex-ordinary"))
            and actual["checkpoint_observed"] is bool(trace["checkpoints"])
            and actual["checkpoint_observed"] is config["checkpoint_insert"], "Projection mismatch")


def validate_check(plan, check, trace):
    """Keep scripted request assertions independent of strict task quality."""
    fields(check, ("slot_id", "grader_id", "grader_scope", "independent_of_agent", "mechanism_pass",
                   "strict_success", "quality", "critical_failures", "expected_image_counts",
                   "expected_note_counts", "checks", "decision_eligible"))
    require(check["grader_id"] == plan["grader_id"] and check["independent_of_agent"] is True
            and check["grader_scope"] == "offline scripted request properties"
            and check["strict_success"] is check["quality"] is None
            and check["decision_eligible"] is False, "Unsupported outcome or eligibility claim")
    flags = fields(check["checks"], CHECKS)
    for key, value in flags.items():
        if key == "actual_order" and not plan["config"]["handler_observer"]:
            require(value is None, "Observer-off order cannot be checked")
        else:
            boolean(value)
    for name in array(check["critical_failures"], empty=True):
        tag(name)
    passed = boolean(check["mechanism_pass"])
    require(passed == (False not in flags.values() and not check["critical_failures"]),
            "Contradictory mechanism checks")
    if passed:
        require(not trace["errors"] and not trace["rawNote"]
                and not any(q["overwritten"] for q in trace["req"]), "Failed trace control")
        for key, counter in (("expected_image_counts", "img"), ("expected_note_counts", "notes")):
            require(check[key] == "".join(str(r[counter]) for r in trace["req"]),
                    "Scripted request counts disagree")


def join_slot(plan, attempt, check, traces, sources, hooks, has_image):
    """Join one scripted slot and redact raw filenames, messages and procedure text."""
    fields(attempt, ("slot_id", "status", "started", "stop_reason", "actual", "resources", "source"))
    require(attempt["status"] == "completed" and attempt["started"] is True
            and attempt["stop_reason"] == "script_exhausted", "Incomplete replay")
    actual = fields(attempt["actual"], (*CONTROL, "served_model", "loaded_plugins",
                                       "effective_context_order", "order_evidence", *ACTUAL_FLAGS,
                                       "feedback_mode", "usage_notes_prepared", "usage_note_copies"))
    require(actual["served_model"] is None and actual["loaded_plugins"] == plan["plugins"]
            and all(actual[k] == plan[k] for k in CONTROL), "Actual replay configuration mismatch")
    for key in ACTUAL_FLAGS:
        boolean(actual[key])
    for key in ("usage_notes_prepared", "usage_note_copies"):
        number(actual[key], integer=True)
    resources = fields(attempt["resources"], (*MEASURED, *UNMEASURED))
    for k in MEASURED:
        number(resources[k], integer=True)
    require(all(resources[k] is None for k in UNMEASURED) and not resources["network_dispatches"]
            and not resources["network_bytes"] and not resources["auxiliary_calls"],
            "Replay cannot establish provider use, dispatch or time")
    name = TRACE[plan["variant"]]
    source = attempt["source"]
    require(type(source) is str and source not in sources, "Duplicate request reference")
    match = re.fullmatch(re.escape(name) + r"\.jsonl#L([1-9][0-9]{0,7})", source)
    require(match and int(match[1]) <= len(traces[name]), "Invalid request reference")
    sources.add(source)
    trace = traces[name][int(match[1]) - 1]
    validate_trace(plan, actual, trace, resources, hooks)
    validate_check(plan, check, trace)
    arm = plan["arm"]
    trimmer = "absent"
    if "T" in arm:
        if actual["image_projection_triggered"]:
            trimmer = "image_projection"
        elif actual["text_projection_triggered"]:
            trimmer = "text_projection"
        elif has_image:
            trimmer = "silent_bypass"
        elif trace["marked"]:
            trimmer = "marked_without_projection"
        else:
            trimmer = "idle"
    feedback = actual["feedback_mode"]
    if feedback == "eligible":
        feedback = "notes_sent" if actual["usage_note_copies"] else "verified_idle"
    return {**plan, "actual": actual, "status": attempt["status"], "resources": resources,
            "checks": check["checks"], "mechanism_pass": check["mechanism_pass"],
            "critical_failures": check["critical_failures"], "strict_success": None, "quality": None,
            "decision_eligible": False, "trimmer": trimmer, "freehand": feedback,
            "group_markers": trace["marked"], "exact_restorations": sum(r["exact"] for r in trace["req"]),
            "trace_sha256": digest(trace), "attempt_sha256": digest(attempt), "check_sha256": digest(check)}


def byte_effects(group, metric):
    """Calculate signed descriptive differences on a single observed five-arm block."""
    p, t, f, tf, ft = [group[arm]["resources"][metric] for arm in ARMS]
    return {"T-P": t - p, "F-P": f - p, "TF-P": tf - p, "FT-P": ft - p,
            "TF-T-F+P": tf - t - f + p, "FT-T-F+P": ft - t - f + p,
            "TF-FT": tf - ft, "FT-TF": ft - tf}


def replay(path, expected):
    """Validate linked evidence and compute per-scenario mechanism diagnostics only."""
    data = archive_members(path, expected, {k: "evidence/" + k + ".jsonl" for k in MEMBERS})
    inputs = read_inputs(data.pop("replay-inputs"))
    files = {k: [parse(line.decode()) for line in raw.splitlines()] for k, raw in data.items()}
    plan, attempts, checks = [slot_index(files[k]) for k in ("plan", "attempts", "checks")]
    require(plan.keys() == attempts.keys() == checks.keys(), "Replay files have different slot sets")
    groups = defaultdict(dict)
    versions, conditions = {}, {}
    sources = set()
    rows = []
    study = set()
    for key, slot in sorted(plan.items()):
        hooks = validate_slot(slot, inputs, versions)
        variant, scenario, arm = slot["variant"], slot["scenario"], slot["arm"]
        study.add(tuple(slot[k] for k in ("study_id", "grader_id", "harness_version", "model")))
        condition = tuple(slot[k] for k in ("task_id", "input_sha256", "repeat"))
        require(conditions.setdefault(scenario, condition) == condition
                and arm not in groups[variant, scenario], "Mixed replay conditions")
        row = join_slot(slot, attempts[key], checks[key], files, sources, hooks, inputs[scenario]["image"])
        groups[variant, scenario][arm] = row
        rows.append(row)
    require(len(study) == 1 and len(sources) == sum(len(files[k]) for k in TRACE.values()),
            "Mixed study or unreferenced request evidence")
    require(groups.keys() == {(v, s) for v in TRACE for s in inputs}
            and all(set(g) == set(ARMS) for g in groups.values()), "Incomplete five-arm replay")
    variants = {}
    for variant in TRACE:
        subset = [r for r in rows if r["variant"] == variant]
        variants[variant] = {
            "slots": len(subset), "mechanism_pass": sum(r["mechanism_pass"] for r in subset),
            "measured_order": sum(r["actual"]["effective_context_order"] is not None for r in subset),
            "feedback": dict(Counter(r["freehand"] for r in subset)),
            "projection": dict(Counter(r["trimmer"] for r in subset)),
            **{k: sum(r["resources"][k] for r in subset) for k in MEASURED},
        }
    contrasts = {}
    for scenario in sorted(inputs):
        group = groups["order-trace", scenario]
        contrasts[scenario] = None
        if all(r["mechanism_pass"] for r in group.values()):
            contrasts[scenario] = {k: byte_effects(group, k) for k in ("json_bytes", "mock_fetch_body_bytes")}
    return {"schema": "pi-replay-diagnostics/v1", "engine": VERSION, "input_sha256": expected,
            "scope": "Retrospective scripted request diagnostics only", "isolation": "unknown",
            "clusters": len({r["cluster_id"] for r in rows}), "scenarios": len(inputs),
            "mechanism_checks": len(rows), "mechanism_passes": sum(r["mechanism_pass"] for r in rows),
            "outcome_eligible": sum(r["decision_eligible"] for r in rows),
            "variants": variants, "order_trace_contrasts": contrasts, "attempts": rows,
            "strict_success": None, "quality": None, "served_model": None, "cost": None,
            "active_seconds": None, "noninferiority": None, "outcome_frontier": None,
            "recommendation": None}


def replay_markdown(result):
    """Explain measured hook behavior without pooling instrumentation variants."""
    lines = ["# Pi request replay · retrospective diagnostics", "",
             f"**{result['mechanism_checks']} mechanism checks, {result['mechanism_passes']} passed, "
             f"{result['outcome_eligible']} outcome-eligible cases.**", "",
             f"{result['scenarios']} scenarios use {result['clusters']} scripted task clusters. "
             "P is unloaded, T is Trimmer and F is confirmed FreeHand. TF and FT designate hook "
             "order. Execution positions were fixed. The observer-off pass is separate, with "
             "unknown hook order. Neither pass is a set of independent outcomes.", "",
             "A mechanism pass can include an expected bypass. Strict success, quality, served "
             "model, cost, active time, non-inferiority, outcome frontier and recommendation "
             "are unavailable. Review isolation is unknown. No real provider was called.", ""]
    keys = ("slots", "mechanism_pass", "measured_order", "serialized_requests", "json_bytes",
            "mock_fetch_body_bytes", "network_dispatches")
    lines += table(["Variant", "Slots", "Checks passed", "Order measured", "Requests",
                    "JSON bytes", "Mock body bytes", "Network calls"],
                   [[v, *[totals[k] for k in keys]] for v, totals in result["variants"].items()])
    lines += ["## Observed hook order only", "",
              "Each signed change is in bytes per scripted workflow. Positive means more bytes. "
              "Branch-specific recall can add a request. Compression may change the mock body delta. "
              "TF−FT subtracts FreeHand-first from Trimmer-first. FT−TF shows the reverse sign. "
              "No causal ordering claim follows.", ""]
    names = ("T-P", "F-P", "TF-P", "FT-P", "TF-T-F+P", "FT-T-F+P", "TF-FT", "FT-TF")
    for key, title in (("json_bytes", "Serialized JSON"), ("mock_fetch_body_bytes", "Mock fetch body")):
        lines += ["### " + title, ""] + table(["Scenario", *names], [
            [s, *[f"{v[key][k]:+d}" if v else "—" for k in names]]
            for s, v in result["order_trace_contrasts"].items()])
    lines += ["## Treatment diagnostics", "",
              "Prepared markers and copies in requests count different things. A verified idle plugin "
              "remains an exposure. Local-only feedback means notes are withheld from requests. "
              "Silent bypass describes an image case with a loaded Trimmer and no image projection. "
              "Grouped text may be marked without projection. Restorations count exact recovered content.", ""]
    for variant, totals in result["variants"].items():
        lines += [f"### {variant}", "", f"Local-only slots {totals['feedback'].get('local-only', 0)}.", ""]
        rows = []
        for row in result["attempts"]:
            if row["variant"] != variant:
                continue
            actual, metrics = row["actual"], row["resources"]
            rows.append([row["scenario"], row["arm"], row["run_order"], row["trimmer"], row["freehand"],
                         actual["usage_notes_prepared"], actual["usage_note_copies"], row["group_markers"],
                         row["exact_restorations"], metrics["serialized_requests"], metrics["json_bytes"],
                         metrics["mock_fetch_body_bytes"], "yes" if row["mechanism_pass"] else "no"])
        lines += table(["Scenario", "Arm", "Position", "Trimmer", "FreeHand", "Prepared", "Copies",
                        "Marked", "Restored", "Requests", "JSON", "Body", "Pass"], rows)
    lines += ["## Reproduction", "", "Set REPLAY to the explicitly approved local ZIP.", "",
              "```sh", 'python3.12 -m harness_score replay "$REPLAY" --sha256 ' +
              result["input_sha256"] + " --out .local/replay-check", "```", ""]
    return "\n".join(lines)


def save_replay(directory, result):
    """Write only joined sanitized evidence and diagnostics."""
    out = Path(directory)
    write(out / "report.json", result)
    write(out / "report.md", replay_markdown(result))
    write(out / "attempts.jsonl", result["attempts"], jsonl=True)
