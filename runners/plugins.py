"""Opt-in, release-pinned Pi treatment checks using the installed SDK and a local replay."""

import re
import secrets
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from harness_score.core import Invalid, digest, fields, number, parse, require, sha, write
from harness_score.grader import catalog, evaluate, grade
from harness_score.replay import recovery
from harness_score.report import save, table
from harness_score.study import freeze

from .contract import DEADLINE, DUMMY, public_case, raw_hash, schedule, task, workspace_hash
from .hosts import attest, sealed_score, snapshot, usage
from .isolation import PI_VERSION, check_boundary, fingerprint, isolated_run, runtime
from .snapshots import RELEASES, snapshot as load_release, stage

SCRIPT = Path(__file__).with_name("pi_plugins.mjs")
LETTERS = {"F": "freehand", "T": "trimmer"}
GRANT = "feedback:openai/gpt-6.2-sol"
DENIED_ROUTE = "feedback:openai-codex/gpt-6.3-astra"
ARMS = ("P", "T", "F", "TF", "FT")


def challenge(arm, flag=None, mode="json", route="sse", trace=True):
    """Validate an explicit external grant without reading paths or command strings from data."""
    require(arm in ARMS and mode in ("json", "rpc") and route in ("sse", "unsupported", "idle", "chat"),
            "Unsupported Pi activation challenge")
    require(route != "unsupported" or arm == "F", "The unsupported route only tests FreeHand")
    require(route != "chat" or (arm == "F" and flag == "on"), "Chat checks only local FreeHand")
    require(flag is None or (type(flag) is str and "F" in arm and (flag in ("on", "off") or
            re.fullmatch(r"feedback:[a-zA-Z0-9.-]{1,48}/[a-zA-Z0-9._-]{1,64}", flag))),
            "Invalid explicit feedback grant")
    return {"arm": arm, "flag": flag, "mode": mode, "route": route, "trace": trace}


def controls():
    """Exercise positive, disabled, local, denied, untriggered and unobserved cases."""
    rows = [challenge("F", flag, mode) for mode in ("json", "rpc") for flag in (None, "off", "on")]
    rows.extend([challenge("F", GRANT, "json"), challenge("F", "feedback:openai/other"),
                 challenge("F", "feedback:other/gpt-6.2-sol"), challenge("F", DENIED_ROUTE, route="unsupported"),
                 challenge("F", GRANT, route="idle"), challenge("F", "on", "rpc", "chat")])
    return rows


def classify(spec, trace):
    """Distinguish plugin entries and hook counts from exact, post-serialization delivery."""
    require(trace["mode"] == spec["mode"] and trace["requested_grant"] == spec["flag"],
            "Incorrect mode or flag forwarding")
    unsupported = spec["route"] == "unsupported"
    chat = spec["route"] == "chat"
    label = "deepseek/deepseek-flash" if chat else "openai-codex/gpt-6.3-astra" if unsupported else "openai/gpt-6.2-sol"
    api = "openai-completions" if chat else "openai-codex-responses" if unsupported else "openai-responses"
    effort = "off" if chat else "minimal" if unsupported else "high"
    require(trace["version"] == PI_VERSION and trace["effort"] == effort and
            trace["api"] == api and
            trace["provider"] + "/" + trace["model"] == label and
            trace["transport"] == ("websocket" if unsupported else "sse"), "Wrong replay binding")
    loaded = [LETTERS[c] for c in spec["arm"] if c in LETTERS]
    tools = ["read", "write"] + (["recall_context_image"] if "trimmer" in loaded else [])
    require(trace["tools"] == tools and trace["loaded"] == loaded and trace["events"] == ["agent_settled"] * 2,
            "Wrong installed order or incomplete host")
    flag, reason, feedback = spec["flag"], None, "off"
    if flag == "on":
        feedback = "local"
    elif flag == "off":
        reason = "disabled"
    elif flag is not None:
        if flag != "feedback:" + label:
            reason = "target-mismatch"
        elif unsupported:
            reason = "unsupported-route"
        else:
            feedback = "eligible"
    active = feedback != "off"
    expected = {"action": "on" if active else "off", "feedback": feedback, "source": "flag",
                "reason": reason, "target": label if feedback == "eligible" else None}
    require(trace["modes"] == ([expected] if flag else []), "FreeHand grant was not enforced")
    runs = trace["runs"]
    require(len(runs) == (2 if active else 0) and all(
        r["aborted"] is False and r["usage_recorded"] is True and r["feedback"] == feedback
        and r["shortened"] is True for r in runs), "Invalid run evidence")
    prepared = sum(number(r["prepared"], integer=True) for r in runs) if runs else None
    payload = sum(number(r["payloadNotes"], integer=True) for r in runs) if runs else None
    count = number(trace["requests"], integer=True, low=1)
    order = [name for name in loaded if name == "trimmer" or active]
    require(trace["hook_calls"] == (order * count if spec["trace"] else None), "Unverified dispatch order")
    calls = trace["calls"]
    boundary = "in-memory-chat" if chat else "faux-only" if unsupported else "in-memory-responses"
    require(trace["boundary"] == boundary and
            len(calls) == (0 if unsupported else count), "Missing provider boundary")
    copies = None if unsupported else sum(number(r["copies"], integer=True) for r in calls)
    if calls:
        require(all(r["copies"] == number(r["usage_markers"], integer=True) for r in calls),
                "Unexpected usage marker")
    trigger = feedback == "eligible" and spec["route"] != "idle"
    if trigger:
        require(prepared == 1 and payload and copies and copies == payload and
                calls[-1]["copies"] == 1, "Missing or unmatched delivered copy")
    else:
        require(not prepared and not payload and not copies, "Unexpected feedback delivery")
    projection = any(r["reference"] and not r["image"] for r in calls)
    restored = any(r["restored"] for r in calls)
    if "trimmer" in loaded:
        require(calls and calls[0]["image"] and projection and restored
                and any(left["reference"] and not left["image"] and right["restored"]
                        for left, right in zip(calls, calls[1:]))
                and "recall_context_image" in trace["actions"], "Image projection or exact recall failed")
    else:
        require(not projection and not restored, "Unexpected image projection")
    actions = ([] if spec["route"] == "idle" else ["read"]) + tools[2:] + ["write"]
    require(trace["actions"] == actions and count == len(actions) + 2, "Required native action missing")
    return {"feedback": feedback, "target": expected["target"], "reason": reason, "prepared": prepared,
            "payloadNotes": payload, "delivered_copies": copies, "shortened": runs[-1]["shortened"] if runs else None,
            "effective_order": order if spec["trace"] else None, "projection": projection, "restored": restored,
            "scripted_recovery": recovery(None, projection, True, restored) if "trimmer" in loaded else None}


def execute(root, specs, releases, files, prompt):
    """Stage only requested pinned sources, run one credential-free host and delete scratch state."""
    for name in ("work", "home", "tmp"):
        (root / name).mkdir(parents=True)
    for letter in specs["arm"]:
        if letter in LETTERS:
            name = LETTERS[letter]
            stage(root, name, releases[name][1])
    for name, text in files.items():
        (root / "work" / name).write_bytes(text.encode())
    pristine, before = snapshot(root / "work", files, None)
    require(pristine["scope"] and before == workspace_hash(files), "Starter mismatch")
    (root / "home" / "task").write_text(prompt)
    exe, lib, meta = runtime(root, "Pi")
    check_boundary(root)
    checked_ms = time.time_ns() // 1_000_000
    args = ["--input-type=module", "-", str(lib), specs["arm"], specs["flag"] or "omitted",
            specs["mode"], specs["route"], "trace" if specs["trace"] else "off"]
    started_ms = time.time_ns() // 1_000_000
    started = time.monotonic()
    result = isolated_run(root, exe, lib, args, data=SCRIPT.read_bytes(), timeout=DEADLINE)
    elapsed = time.monotonic() - started
    require(result.returncode == 0 and len(result.stdout) < 65536, "Pi SDK could not settle")
    trace = parse(result.stdout.decode())
    fields(trace, ("mode", "requested_grant", "model", "api", "provider", "transport", "effort", "loaded",
                   "modes", "runs", "calls", "hook_calls", "events", "actions", "tools", "session_sha256",
                   "prompt_sha256", "requests", "boundary", "reply"))
    sha(trace["session_sha256"])
    require(trace["prompt_sha256"] == raw_hash(prompt.encode()), "Task input changed")
    state, after = snapshot(root / "work", files, trace.pop("reply"))
    trace.update(meta, process_exit=result.returncode, elapsed_seconds=elapsed,
                 checked_ms=checked_ms, started_ms=started_ms, settled_ms=time.time_ns() // 1_000_000,
                 isolation_checked=True,
                 workspace_after_sha256=after, artifact_sha256=digest(state))
    return trace, state


def cohort(releases, oracle):
    """Keep the scripted five-arm replay separate from all historical and product cohorts."""
    draft = schedule(oracle)["plan"]
    names = ARMS if "trimmer" in releases else ("P", "F")
    arms = {}
    for name in names:
        plugins = []
        for key in name:
            if key in LETTERS:
                meta = releases[LETTERS[key]][0]
                plugins.append({"name": meta["name"], "revision": meta["version"] + "-" + meta["revision"],
                                "state": "enabled", "mode": "normal"})
        arms[name] = {"harness": "Pi", "revision": PI_VERSION, "model": DUMMY, "snapshot": fingerprint(SCRIPT),
                      "provider": "in-memory-replay", "route": "local-responses", "effort": "high",
                      "tools": "read-write-plus-treatment", "compaction": "disabled", "context": "image-history",
                      "auxiliary": [], "plugins": plugins}
    draft.update(study="pi-explicit-grants", track="controlled", intervention="plugins", arms=arms,
                 base="P", factorial={k: k for k in ("T", "F", "TF", "FT")} if len(names) == 5 else None)
    draft["scenario"].update(id="two-turn-replay", controller="offline-pi-release-v1", transport="local-sse")
    return freeze(draft)


def receipt(plan, slot, record, state):
    """Bind a main diagnostic slot to measured handlers, artifacts and provider calls."""
    trace = record["trace"]
    measured = record.get("measured")
    status = record["status"]
    observation = None
    if measured:
        hooks = [RELEASES[name][0] for name in measured["effective_order"]]
        feedback = measured["feedback"] == "eligible"
        observation = {"config": plan["plan"]["arms"][slot["arm"]], "scenario": plan["plan"]["scenario"],
                       "activation": dict.fromkeys(hooks, "verified-active"), "hook_order": hooks,
                       "fired": hooks, "evidence_sha256": digest(trace), "fresh": True,
                       "freehand_confirmed": feedback, "feedback_mode": "eligible" if feedback else "absent",
                       "order": record["position"], "definition_sha256": slot["definition_sha256"],
                       "input_sha256": slot["input_sha256"], "sdk_sse": None, "vision": None, "recall": None}
    meter = usage({**trace, "status": status}, slot["slot"], trace.get("elapsed_seconds"))
    if measured:
        meter["metrics"].update(tool_calls=len(trace["actions"]), json_bytes=sum(r["bytes"] for r in trace["calls"]))
        meter["source_sha256"] = digest([slot["slot"], meter["models"], meter["metrics"]])
    row = {**slot, "actor": "offline-host-Pi-release", "plan_sha256": plan["sha256"], "status": status,
           "source_sha256": digest(record), "artifact_sha256": digest(state) if state else None,
           "critical": not state["scope"] if state else None, "observation": observation, "usage": meter}
    if measured and status == "completed":
        attest(row, trace, grant=feedback)
    return row


def feedback_delta(target, local):
    """Compare serialized bytes only for two verified interventions on the identical route."""
    fields_to_match = ("version", "binary_sha256", "sdk_entry_sha256", "api", "model", "provider",
                       "transport", "effort", "actions", "loaded", "tools", "mode", "prompt_sha256",
                       "artifact_sha256", "boundary", "hook_calls")
    a, b = target["trace"], local["trace"]
    if (not all(r["verified"] is True and r["status"] == "completed" for r in (target, local))
            or target["challenges_sha256"] != local["challenges_sha256"]
            or target["workspace_before_sha256"] != local["workspace_before_sha256"]
            or target["spec"]["arm"] != local["spec"]["arm"]
            or any(a.get(k) is None or a[k] != b.get(k) for k in fields_to_match)):
        return {"comparable": False, "reason": "unverified_or_mismatched_binding"}
    try:
        for r, flag in ((target, GRANT), (local, "on")):
            require(r["spec"] == challenge(r["spec"]["arm"], flag, "rpc"),
                    "Unmatched grant or measurement route")
            for call in r["trace"]["calls"]:
                sha(call["body_sha256"])
                number(call["bytes"], integer=True, low=1)
            require(classify(r["spec"], r["trace"]) == r["measured"], "Unverified delivery")
    except (Invalid, KeyError, TypeError):
        return {"comparable": False, "reason": "missing_final_transport_evidence"}
    size_a, size_b = (sum(r["bytes"] for r in t["calls"]) for t in (a, b))
    return {"comparable": True, "trace_sha256": [digest(a), digest(b)],
            "copies": [target["measured"]["delivered_copies"], local["measured"]["delivered_copies"]],
            "target_bytes": size_a, "local_bytes": size_b, "delta_bytes": size_a - size_b}


def probe(directory, freehand, trimmer=None, single=None):
    """Run an explicit release diagnostic and preserve each negative control separately."""
    releases = {"freehand": load_release("freehand", *freehand)}
    if trimmer:
        releases["trimmer"] = load_release("trimmer", *trimmer)
    require(not single or "T" not in single["arm"] or trimmer, "Supply pinned Trimmer sources")
    out = Path(directory).resolve()
    require(out.is_relative_to(Path(".local").resolve()) and not Path(".local").is_symlink(),
            "Use a fresh ignored .local subdirectory")
    out.mkdir(parents=True, exist_ok=False)
    files, prompt, oracle = task(public_case())
    oracle["cases"][0]["definition"].update(prelude="synthetic-image-memory", script_sha256=fingerprint(SCRIPT))
    plan = cohort(releases, oracle)
    slots = [] if single else plan["slots"]
    specs = [challenge(s["arm"], GRANT if "F" in s["arm"] else None, "rpc") for s in slots]
    if single:
        specs.append(single)
    else:
        write(out / "plan.json", plan)
        write(out / "tasks.jsonl", catalog(oracle), jsonl=True)
        specs.extend(controls())
        if trimmer:
            specs.extend(challenge(order, "on", "rpc") for order in ("TF", "FT"))
            specs.extend(challenge(order, GRANT, "rpc", trace=False) for order in ("TF", "FT"))
    evidence = {"schema": "pi-release-checks/v1", "sources": {k: v[0] for k, v in releases.items()},
                "script_sha256": fingerprint(SCRIPT), "scenarios": specs, "live_ranking": False}
    write(out / "challenges.json", evidence)
    records, artifacts, receipts = [], [], []
    for i, spec in enumerate(specs):
        record = {"position": i + 1, "scope": "matched" if i < len(slots) else "separate",
                  "spec": spec, "nonce": secrets.token_hex(16), "created_utc": datetime.now(timezone.utc).isoformat(),
                  "challenges_sha256": digest(evidence), "workspace_before_sha256": workspace_hash(files),
                  "trace": {}, "status": "controller_fault", "verified": None}
        state = None
        try:
            with tempfile.TemporaryDirectory(dir=out) as scratch:
                trace, state = execute(Path(scratch) / "guest", spec, releases, files, prompt)
            record["trace"] = trace
            record["measured"] = classify(spec, trace)
            outcome = evaluate(oracle["cases"][0], state)
            record.update(status="completed", decision=outcome,
                          verified=outcome["functional"] and outcome["scope_ok"] and not outcome["critical"])
        except subprocess.TimeoutExpired:
            record["status"] = "timeout"
        except (Invalid, ValueError, TypeError, IndexError, OSError, KeyError):
            record["reason"] = "release_trace_or_isolation_check_failed"
        if i < len(slots):
            slot = slots[i]
            receipts.append(receipt(plan, slot, record, state))
            if state is not None:
                artifacts.append({"slot": slot["slot"], "state": state})
        records.append(record)
    write(out / "checks.jsonl", records, jsonl=True)
    scored = 0
    feedback = {}
    if slots:
        verdicts = grade(plan, receipts, oracle, artifacts)
        write(out / "oracle.json", oracle)
        for name, rows in (("receipts", receipts), ("artifacts", artifacts), ("verdicts", verdicts)):
            write(out / (name + ".jsonl"), rows, jsonl=True)
        result = sealed_score(out, plan, receipts, verdicts, oracle, artifacts)
        save(out, result)
        scored = sum(a["strict"] is True and not a["issues"] for a in result["attempts"])
        for r in records[:len(slots)]:
            arm = r["spec"]["arm"]
            if "F" in arm:
                control = next(item for item in records if item["spec"] == challenge(arm, "on", "rpc"))
                feedback[arm] = feedback_delta(r, control)
        write(out / "feedback.json", feedback)
    write(out / "checks.md", checks_report(records, feedback))
    return {"checks": len(records), "verified": sum(r["verified"] is True for r in records),
            "feedback_checked": all(row["comparable"] for row in feedback.values()) if feedback else None,
            "paired_slots": len(slots), "strict": scored, "live_ranking": False}


def checks_report(records, feedback):
    """Keep authorizations, control outcomes, notes and transport observation visibly separate."""
    lines = ["# Pi release checks", "", "Real SDK sessions with scripted responses and synthetic inputs. "
             "No network delivery, billing or live recommendation. A dash means unobserved. "
             "An off or rejected grant can pass a negative control. The separate controls do not enter "
             "the matched comparison.", ""]
    rows = []
    for record in records:
        trace, spec = record["trace"], record["spec"]
        result = record.get("measured", {})
        order = result.get("effective_order")
        rows.append([record["position"], record["scope"], spec["arm"], spec["mode"], spec["route"],
                     spec["flag"] or "omitted", ", ".join(trace.get("loaded", [])) or "—",
                     result.get("feedback", "—"), result.get("target") or result.get("reason") or "—",
                     "—" if order is None else ", ".join(order) or "inactive",
                     *[result.get(k) if result.get(k) is not None else "—"
                       for k in ("shortened", "prepared", "payloadNotes", "delivered_copies", "restored")],
                     record["status"], record["verified"]])
    lines += table(["#", "Set", "Arm", "Mode", "Route", "Request", "Loaded", "Grant", "Target or reason",
                    "Observed order", "Shortened", "Prepared", "Payload notes", "Local copies",
                    "Exact recall", "Status", "Verified"], rows)
    if feedback:
        lines += ["## Same-route RPC feedback contrasts", "",
                  "Targeted minus local-only bytes at the final in-memory fetch. "
                  "These scripted actions do not estimate autonomous behavior or billing.", ""]
        lines += table(["Arm", "Matched", "Target bytes", "Local bytes", "Δ bytes", "Limit"],
                       [[arm, item["comparable"], *[item.get(k, "—") for k in
                          ("target_bytes", "local_bytes", "delta_bytes", "reason")]]
                        for arm, item in sorted(feedback.items())])
    return "\n".join(lines)
