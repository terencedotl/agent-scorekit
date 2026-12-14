"""Narrow file adapters for existing external execution receipts."""

from math import isclose

from .core import (array, boolean, digest, fields, index, number, require, sha, tag)
from .harbor import elapsed, grant_status
from .ledger import check_receipts, observation_issues
from .study import verify_plan
from .usage import COUNTERS, MONEY, RUN, total

G_COUNTS = ("requests", "failed", "input_tokens", "output_tokens", "cached_tokens")
G_COSTS = ("usd", "unpriced")
G_OPTIONAL = ("cache_write_tokens", "usd_reserved")
TERMINATIONS = {"completed": "completed", "timeout": "timeout", "approval_stop": "failed",
                "harness_error": "failed", "model_error": "failed", "infra_error": "controller_fault",
                "exam_fault": "verification_fault", "request_cap": "budget"}


def model_charge(slot, name, primary):
    """Create an explicitly unknown charge with deterministic accounting identity."""
    return {"id": slot["slot"] + "-" + digest(name)[:16],
            "role": "primary" if name == primary else "auxiliary", "model": tag(name),
            **dict.fromkeys((*COUNTERS, *MONEY))}


def validate_g_usage(row, *, aggregate=False):
    """Check upstream numeric fields without guessing cache inclusion or invoice basis."""
    required = (*G_COUNTS, *G_COSTS, "by_model") if aggregate else (*G_COUNTS, *G_COSTS)
    fields(row, required, G_OPTIONAL)
    for key in (*G_COUNTS, *G_OPTIONAL, "usd"):
        if key in row:
            number(row[key], integer=key not in ("usd", "usd_reserved"), nullable=key in G_OPTIONAL)
    if type(row["unpriced"]) is not bool:
        number(row["unpriced"], integer=True)
    require(row["failed"] <= row["requests"], "Invalid failed request count")
    ordinary(row)


def ordinary(usage):
    """Subtract known cache reads and writes once from inclusive harness input."""
    remainder = usage["input_tokens"] - usage["cached_tokens"]
    write = usage.get("cache_write_tokens")
    require(remainder >= (write or 0), "Impossible g-harness cache components")
    return None if write is None else remainder - write


def g_usage(slot, record, sidecars):
    """Separate inclusive harness counts from the full meter and optional sidecar ledger."""
    wall = number(record["wall_ms"], integer=True, nullable=True)
    usage = record["usage"]
    metrics = dict.fromkeys(RUN)
    metrics["elapsed_seconds"] = None if wall is None else wall / 1000
    models = []
    meter = None
    if usage is not None:
        validate_g_usage(usage, aggregate=True)
        meter = None if usage["unpriced"] else usage["usd"]
        by_model = usage["by_model"]
        require(type(by_model) is dict, "Expected g-harness by_model object")
        for name, row in sorted(by_model.items()):
            validate_g_usage(row)
            if row["unpriced"]:
                meter = None
            charge = model_charge(slot, name, record["model"])
            charge.update(requests=row["requests"], failed=row["failed"], output=row["output_tokens"],
                          input_tokens=row["input_tokens"], uncached=ordinary(row),
                          cache_read=row["cached_tokens"], cache_write=row.get("cache_write_tokens"),
                          estimate_usd=None if row["unpriced"] or usage["unpriced"] else row["usd"])
            models.append(charge)
        if models:
            for key in (*G_COUNTS, "cache_write_tokens"):
                part = total(r.get(key) for r in by_model.values())
                if usage.get(key) is not None:
                    require(part == usage[key], "Inconsistent g-harness model breakdown")
    complete = False
    if sidecars is not None:
        fields(sidecars, ("source_sha256", "models"))
        sha(sidecars["source_sha256"])
        for item in array(sidecars["models"], empty=True):
            require(type(item) is dict and item.get("role") in ("auxiliary", "shared"),
                    "Invalid sidecar charge")
            models.append(item)
        complete = any(m["role"] == "primary" for m in models)
    return {"source_sha256": digest([record, sidecars]), "models": models, "metrics": metrics,
            "roster_complete": complete, "meter_estimate_usd": meter}


def g_manifest(manifest, mapping):
    """Check the runner's complete planned allocation before reading observed results."""
    fields(manifest, ("run_id", "cells", "trials"))
    require(tag(manifest["run_id"]) == mapping["run_id"]
            and digest(manifest) == mapping["manifest_sha256"], "Unbound runner manifest")
    cells = index(array(manifest["cells"]), "id")
    for cell in cells.values():
        fields(cell, ("id", "harness", "model"))
        tag(cell["harness"])
        tag(cell["model"])
    trials = index(array(manifest["trials"]), "id")
    for trial in trials.values():
        fields(trial, ("id", "cell", "task"))
        require(tag(trial["cell"]) in cells, "Unknown runner cell")
        tag(trial["task"])
    return cells, trials


def g_result(slot, config, binding, record, cells, trials):
    """Map one g-harness receipt without promoting a runner grade to evidence."""
    trial = trials[binding["trial_id"]]
    cell = cells[trial["cell"]]
    require(trial["task"] == slot["external_task"] and trial["cell"] == binding["cell"]
            and cell["harness"] == config["harness"] and cell["model"] == config["model"],
            "g-harness cell, task or configuration mismatch")
    if record is None:
        return None
    fields(record, ("trial_id", "cell", "task", "harness", "model", "termination", "grade",
                    "consent_violation", "cap_stop", "usage", "wall_ms"))
    require(record["cell"] == trial["cell"] and record["task"] == trial["task"]
            and record["harness"] == cell["harness"] and record["model"] == cell["model"],
            "Trial and planned cell disagree")
    require(record["grade"] in ("pass", "fail", "n/a"), "Unsupported runner grade")
    require(tag(record["termination"]) in TERMINATIONS, "Unsupported runner termination")
    status = TERMINATIONS[record["termination"]]
    cap = boolean(record["cap_stop"])
    violation = boolean(record["consent_violation"])
    usage = g_usage(slot, record, binding.get("sidecars"))
    if cap and status not in ("controller_fault", "verification_fault"):
        status = "budget"
    diagnostic = {k: record[k] for k in ("grade", "termination", "cap_stop", "consent_violation",
                                         "usage", "wall_ms")}
    upstream = record["usage"]
    diagnostic.update(harness_tokens=(upstream["input_tokens"] + upstream["output_tokens"]
                                      if upstream else None),
                      ordinary_input=ordinary(upstream) if upstream else None,
                      sidecar_ledger_sha256=(binding.get("sidecars") or {}).get("source_sha256"))
    return status, violation, usage, diagnostic


HARBOR_METRICS = ("n_input_tokens", "n_cache_tokens", "n_output_tokens", "cost_usd")


def harbor_counts(row):
    """Validate inclusive Harbor input with an optional cached subset."""
    measured = {k: number(row.get(k), integer=k != "cost_usd", nullable=True) for k in HARBOR_METRICS}
    if measured["n_input_tokens"] is not None and measured["n_cache_tokens"] is not None:
        require(measured["n_input_tokens"] >= measured["n_cache_tokens"], "Invalid Harbor cache count")
    return measured


def harbor_models(slot, config, breakdown, measured, model_info):
    """Use disjoint model usage instead of adding it to the same agent totals."""
    if not breakdown:
        return [] if not model_info else [harbor_charge(slot, config, model_info["name"], measured)]
    if type(breakdown) is list:
        breakdown = index(breakdown, "model_name")
    require(type(breakdown) is dict, "Unknown Harbor model usage format")
    rows = {}
    for model, item in sorted(breakdown.items()):
        fields(item, ("n_input_tokens", "n_output_tokens"),
               ("model_name", "provider", "n_cache_tokens", "cost_usd"))
        require(item.get("model_name", model) == model, "Mismatched Harbor usage model")
        if model == config["model"]:
            require(item.get("provider") in (None, config["provider"]), "Mismatched Harbor usage provider")
        rows[tag(model)] = harbor_counts(item)
    for key in HARBOR_METRICS:
        parts = total(r[key] for r in rows.values())
        if measured[key] is not None and parts is not None:
            require(isclose(measured[key], parts, rel_tol=1e-12, abs_tol=1e-12),
                    "Harbor breakdown does not match aggregate")
    return [harbor_charge(slot, config, name, values) for name, values in rows.items()]


def harbor_charge(slot, config, model, values):
    """Convert one inclusive input counter without re-adding cache reads."""
    charge = model_charge(slot, model, config["model"])
    charge.update(input_tokens=values["n_input_tokens"], cache_read=values["n_cache_tokens"],
                  output=values["n_output_tokens"], estimate_usd=values["cost_usd"])
    return charge


def harbor_result(slot, config, binding, record):
    """Read a bounded Harbor v1 projection and suppress ambiguous multistep charges."""
    if record is None:
        return None
    fields(record, ("id", "trial_name", "task_name", "config", "agent_info",
                    "agent_result", "verifier_result", "exception_info"),
           ("schema_version", "task_checksum", "verifier_environment_mode",
            "step_results", "started_at", "finished_at", "trial_uri", "task_id", "job_id",
            "agent_execution", "environment_setup", "agent_setup", "verifier", "source", "reward_valid"))
    resolved = record["config"]
    require(tag(record["trial_name"]) == binding["trial_name"]
            and record["task_name"] == slot["external_task"]
            and type(resolved) is dict and resolved
            and digest(resolved) == sha(binding["config_sha256"])
            and resolved.get("trial_name", record["trial_name"]) == record["trial_name"],
            "Harbor trial, task or config mismatch")
    for document in (record, resolved):
        version = document.get("schema_version", 1)
        require(type(version) in (str, int) and version in ("1", 1), "Expected Harbor v1")
    if "task_id" in record and "task" in resolved:
        identity, task = record["task_id"], resolved["task"]
        require(type(identity) is dict and type(task) is dict, "Invalid Harbor task identity")
        if "org" in identity:
            require(task.get("name") == f"{identity['org']}/{identity['name']}"
                    and task.get("ref") == identity.get("ref"), "Mixed Harbor packages")
        else:
            require("path" in identity and all(identity.get(k) == task.get(k)
                    for k in ("path", "git_url", "git_commit_id")), "Mixed Harbor task sources")
    info = fields(record["agent_info"], ("name",), ("version", "model_info"))
    require(info["name"] == config["harness"] and info.get("version") in (None, config["revision"]),
            "Harbor agent mismatch")
    model_info = info.get("model_info")
    if model_info is not None:
        fields(model_info, ("name",), ("provider",))
        require(model_info["name"] == config["model"]
                and model_info.get("provider") in (None, config["provider"]), "Harbor model mismatch")
    agent = resolved.get("agent")
    if agent is not None:
        names = (None, config["model"], config["provider"] + "/" + config["model"])
        require(type(agent) is dict and agent.get("name") in (None, config["harness"])
                and type(agent.get("kwargs", {})) is dict
                and agent.get("kwargs", {}).get("version", config["revision"]) == config["revision"]
                and agent.get("model_name") in names, "Harbor agent config mismatch")
    steps = record.get("step_results")
    if steps is not None:
        require(type(steps) in (list, dict)
                and all(type(v) is dict for v in (steps.values() if type(steps) is dict else steps)),
                "Malformed Harbor steps")
    ambiguous = bool(steps and len(steps) > 1)
    result = record["agent_result"]
    models = []
    measured = None
    breakdown = None
    if result is not None:
        fields(result, ("n_input_tokens", "n_output_tokens"),
               ("n_cache_tokens", "cost_usd", "metadata", "additional_metrics", "model_usage", "rollout_details"))
        require(result.get("rollout_details") is None, "Unsupported nonempty Harbor rollout trace")
        measured = harbor_counts(result)
        breakdown = result.get("model_usage")
        require(breakdown is None or type(breakdown) in (list, dict), "Invalid model breakdown")
        components = harbor_models(slot, config, breakdown, measured, model_info)
        if not ambiguous:
            models = components
    verifier = record["verifier_result"]
    rewards = None
    if verifier is not None:
        rewards = fields(verifier, ("rewards",), ("metadata",))["rewards"]
        if rewards is not None:
            require(type(rewards) is dict, "Invalid rewards")
            for name, value in rewards.items():
                tag(name)
                number(value, low=-(10**15), nullable=True)
    if "reward_valid" in record:
        require(not boolean(record["reward_valid"]) or bool(rewards), "Inconsistent reward validity")
    exception = record["exception_info"]
    status = "verification_fault" if record.get("reward_valid") is False else "completed"
    if exception is not None:
        require(type(exception) is dict and "exception_type" in exception, "Unknown Harbor exception")
        kind = tag(exception["exception_type"])
        if kind in ("VerifierTimeoutError", "VerifierError", "VerifierOutputParseError", "RewardFileNotFoundError",
                    "RewardFileEmptyError", "AddTestsDirError", "DownloadVerifierDirError"):
            status = "verification_fault"
        else:
            status = {"AgentTimeoutError": "timeout", "AgentError": "failed"}.get(kind, "controller_fault")
    usage = {"source_sha256": digest(record), "models": models, "metrics": dict.fromkeys(RUN),
             "roster_complete": (any(m["role"] == "primary" for m in models)
                                 and (bool(breakdown) or not config["auxiliary"]))}
    usage["metrics"]["elapsed_seconds"] = elapsed(record)
    if not ambiguous and measured is not None and measured["cost_usd"] is not None:
        usage["meter_estimate_usd"] = measured["cost_usd"]
    diagnostic = {"rewards": rewards, "reward_valid": record.get("reward_valid"),
                  "reported": measured, "multistep_suppressed": ambiguous,
                  "model_unconfirmed": not model_info, "config_sha256": binding["config_sha256"],
                  "reported_components": components if result is not None else []}
    return status, False, usage, diagnostic


def adapt(kind, envelope, mapping, records, manifest=None):
    """Bind external trials to planned slots without inventing absent sidecar facts."""
    verify_plan(envelope)
    is_g = kind == "g-harness"
    require(kind in ("g-harness", "harbor") and is_g == (manifest is not None),
            "Only g-harness requires a manifest")
    fields(mapping, ("schema", "run_id", "plan_sha256", "entries"),
           ("manifest_sha256",) if is_g else ())
    tag(mapping["run_id"])
    require(mapping["schema"] == kind + "/v1" and mapping["plan_sha256"] == envelope["sha256"],
            "Incorrect adapter schema or study digest")
    slots = index(envelope["slots"], "slot")
    entries = index(array(mapping["entries"]), "trial_id")
    require(index(mapping["entries"], "slot").keys() == slots.keys(), "Incomplete slot mapping")
    observed = index(records, "trial_id" if is_g else "id")
    require(observed.keys() <= entries.keys(), "Unmapped runner trial")
    if is_g:
        require("manifest_sha256" in mapping, "Missing manifest fingerprint")
        cells, trials = g_manifest(manifest, mapping)
        require(trials.keys() == entries.keys(), "Runner plan mapping is incomplete")
    receipts, diagnostics = [], []
    arm_cells = {}
    trial_names = set()
    task_checksums = {}
    grant_pins = set()
    for trial_id, binding in sorted(entries.items()):
        extra = ("cell",) if is_g else ("trial_name", "config_sha256")
        fields(binding, ("trial_id", "slot", "slot_sha256", "result_sha256", "evidence", *extra),
               ("sidecars",) if is_g else ("freehand_grant",))
        slot = slots[binding["slot"]]
        require(binding["slot_sha256"] == digest(slot), "Incorrect slot hash")
        config = envelope["plan"]["arms"][slot["arm"]]
        record = observed.get(trial_id)
        require(binding["result_sha256"] == (digest(record) if record else None),
                "Runner receipt digest mismatch")
        if is_g:
            cell = tag(binding["cell"])
            require(arm_cells.setdefault(slot["arm"], cell) == cell
                    and len(set(arm_cells.values())) == len(arm_cells), "Ambiguous cell-to-arm mapping")
            result = g_result(slot, config, binding, record, cells, trials)
        else:
            require(tag(binding["trial_name"]) not in trial_names, "Duplicate Harbor trial name")
            trial_names.add(binding["trial_name"])
            sha(binding["config_sha256"])
            result = harbor_result(slot, config, binding, record)
            if record:
                require(all(item.get("job_id") in (None, mapping["run_id"])
                            for item in (record, record["config"])), "Mixed Harbor jobs")
                if "task_checksum" in record:
                    checksum = sha(record["task_checksum"])
                    key = slot["external_task"], slot["definition_sha256"], slot["input_sha256"]
                    require(task_checksums.setdefault(key, checksum) == checksum, "Mixed Harbor task revisions")
        evidence = binding["evidence"]
        if result is None:
            require(evidence is None and binding.get("sidecars") is None and binding.get("freehand_grant") is None,
                    "Evidence without a receipt")
            continue
        status, violation, usage, diagnostic = result
        if evidence is None:
            evidence = {"actor": "external-runner", "observation": None, "artifact_sha256": None,
                        "critical": None}
        fields(evidence, ("actor", "observation", "artifact_sha256", "critical"))
        if not is_g:
            observation = evidence["observation"]
            grant = grant_status(config, binding, record, observation, grant_pins)
            if grant:
                diagnostic.update(freehand_grant=binding.get("freehand_grant"), grant_status=grant)
                if observation is not None:
                    observation_issues(envelope["plan"], slot, observation)
                    pin = observation["evidence_sha256"]
                    diagnostic["observation_sha256"] = pin
                    combined = digest([pin, binding.get("freehand_grant"), grant])
                    observation = {**observation, "evidence_sha256": combined}
                    if grant != "matched":
                        observation.update(activation=None, freehand_confirmed=None)
                    evidence = {**evidence, "observation": observation}
        if evidence["critical"] is not None:
            boolean(evidence["critical"])
        receipt = {**slot, **evidence, "status": status, "source_sha256": digest(record),
                   "plan_sha256": envelope["sha256"], "usage": usage,
                   "critical": violation or evidence["critical"]}
        receipts.append(receipt)
        diagnostics.append({"slot": slot["slot"], "source_sha256": digest(record),
                            "mapping_sha256": digest(mapping), "kind": kind, **diagnostic})
    check_receipts(envelope, receipts)
    return receipts, diagnostics
