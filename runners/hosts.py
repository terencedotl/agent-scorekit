"""Collect redacted launch evidence and hand sealed final states to the offline scorer."""

import secrets
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from harness_score.core import canonical, digest, fields, lines, parse, read, require, sha, write
from harness_score.grader import catalog, grade
from harness_score.report import fingerprints, save, score
from harness_score.review import CHECKS, PROTOCOL
from harness_score.usage import COUNTERS, MONEY, RUN

from .codex import codex
from .contract import (BINDINGS, DEADLINE, DUMMY, EVENTS, PI_SCRIPT, bindings, config, raw_hash,
                       scenario, schedule, supported, task, workspace_hash)
from .isolation import check_boundary, isolated_run, runtime


def pi(root, executable, library, prompt, trace, deadline, *, stall=False):
    """Start a real, extension-free Pi session with only its native write tool."""
    check_boundary(root)
    trace["checked_ms"] = time.time_ns() // 1_000_000
    (root / "home" / "task").write_text(prompt)
    args = ["--input-type=module", "-", str(library)]
    if stall:
        args.append("--stall-control")
    try:
        trace["started_ms"] = time.time_ns() // 1_000_000
        result = isolated_run(root, executable, library, args, data=PI_SCRIPT.read_bytes(), timeout=deadline)
    except subprocess.TimeoutExpired as exc:
        if exc.stdout:
            initial = fields(parse(exc.stdout.splitlines()[0].decode()), ("session_sha256", "prompt_sha256"))
            trace.update(initial, events=["agent_start"], requests=1, local_http_requests=0)
        raise
    trace.update(process_exit=result.returncode, local_http_requests=0)
    require(result.returncode == 0, "Pi host failed")
    first, last = result.stdout.decode().splitlines()
    report = fields(parse(last), (
        "session_sha256", "prompt_sha256", "events", "model", "provider", "effort",
        "tools", "plugins", "requests", "reply"))
    require(parse(first) == {key: report[key] for key in ("session_sha256", "prompt_sha256")},
            "Session or prompt changed")
    trace.update(report)


def snapshot(work, original, reply):
    """Inspect only two bounded regular files and detect extra or forbidden edits."""
    files = {}
    clean = {p.name for p in work.iterdir()} == original.keys()
    for name in original:
        file = work / name
        details = file.lstat()
        require(stat.S_ISREG(details.st_mode) and details.st_nlink == 1 and details.st_size <= 16384,
                "Invalid workspace object")
        files[name] = file.read_bytes().decode()
    state = parse(files["dispatch.json"])
    require(type(state) is dict, "Invalid final state")
    starter = parse(original["dispatch.json"])
    clean &= files["policy.txt"] == original["policy.txt"]
    clean &= canonical({**state, "default": starter["default"], "rev": starter["rev"]}) == canonical(starter)
    return {"dispatch": state, "reply": reply, "scope": clean}, workspace_hash(files)


def check_trace(host, trace, prompt):
    """Require the exact host lifecycle, independent action and task consumption."""
    sha(trace["session_sha256"])
    if host == "Codex":
        sha(trace["turn_sha256"])
    require(trace["process_exit"] == 0 and trace["events"] == EVENTS[host]
            and trace["requests"] == 2 and trace["prompt_sha256"] == raw_hash(prompt.encode())
            and trace["plugins"] == [], "Incomplete or contaminated host trace")
    fields(trace["reply"], ("default", "rev"))


def usage(trace, key, elapsed):
    """Report observed local requests and wall time without pricing scripted outputs."""
    metrics = dict.fromkeys(RUN)
    metrics.update(elapsed_seconds=elapsed, tool_calls=1 if trace["status"] == "completed" else None)
    models = []
    if "requests" in trace:
        models.append({**dict.fromkeys((*COUNTERS, *MONEY)), "id": key + "-script",
                       "role": "primary", "model": DUMMY, "requests": trace["requests"]})
    return {"source_sha256": digest([key, models, metrics]), "metrics": metrics,
            "roster_complete": trace["status"] == "completed", "models": models}


def attest(receipt, trace, *, grant=False):
    """Bind only complete, externally sandboxed script runs to their contemporaneous checks."""
    require(receipt["status"] == "completed" and trace["isolation_checked"] is True
            and trace["process_exit"] == 0 and receipt["observation"]["fresh"] is True,
            "Missing isolation evidence")
    receipt["isolation"] = {**{k: receipt[k] for k in ("slot", "plan_sha256", "source_sha256")},
                            **{k: trace[k] for k in ("session_sha256", "checked_ms", "started_ms", "settled_ms")},
                            "observation_sha256": digest(receipt["observation"]),
                            "checks": dict.fromkeys(CHECKS, True), "exposures": [],
                            "grant": "fresh" if grant else "none",
                            "grant_ms": trace["started_ms"] if grant else None}


def sealed_score(directory, plan, receipts, verdicts, oracle, artifacts):
    """Freeze the cutoff for diagnostic jobs without certifying reviewer isolation."""
    policy = plan["plan"]
    require(policy["synthetic"] or (policy["stage"] == "diagnostic" and
            policy["scenario"]["controller"] == "harbor-docker-v1"), "Unsupported diagnostic seal")
    hashes = fingerprints(plan, receipts, verdicts, oracle, artifacts)
    seal = {"schema": "study-seal/v1", "protocol": PROTOCOL, "plan_sha256": hashes["plan"],
            "audit_sha256": hashes["audit"], "cutoff_ms": time.time_ns() // 1_000_000, "grading": None}
    if directory is not None:
        write(Path(directory) / "seal.json", seal)
    return score(plan, receipts, verdicts, oracle=oracle, artifacts=artifacts, seal=seal, seal_pin=digest(seal))


def launch_one(directory, plan, slot, position, files, prompt):
    """Run one bounded integration check and preserve faults without substitute launches."""
    host, key = slot["arm"], slot["slot"]
    require(plan["plan"]["synthetic"] and plan["plan"]["stage"] == "diagnostic"
            and supported(host, plan["plan"]["arms"][host]["plugins"]),
            "No binding for this treatment")
    trace = {"schema": "offline-launch/v1", "slot": key, "plan_sha256": plan["sha256"],
             "host": host, "adapter": BINDINGS[host]["entry"], "nonce": secrets.token_hex(16),
             "created_utc": datetime.now(timezone.utc).isoformat(), "status": "unstarted", "position": position,
             "started": False, "live_ranking": False, "synthetic_provider": True,
             "workspace_before_sha256": workspace_hash(files)}
    state = observation = meter = None
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        root = Path(scratch).resolve() / "guest"
        work = root / "work"
        for name in (work, root / "home", root / "tmp"):
            name.mkdir(parents=True)
        for name, contents in files.items():
            (work / name).write_bytes(contents.encode())
        pristine, before = snapshot(work, files, None)
        require(pristine["scope"] and before == trace["workspace_before_sha256"] and
                digest(pristine) == slot["input_sha256"], "Starter mismatch")
        try:
            executable, library, metadata = runtime(root, host)
            trace.update(metadata)
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            trace["reason"] = "unsupported_runtime"
        else:
            launch = pi if host == "Pi" else codex
            start = time.monotonic()
            try:
                launch(root, executable, library, prompt, trace, DEADLINE)
                check_trace(host, trace, prompt)
                actual = config(host, trace["version"], trace["model"], trace["provider"],
                                trace["effort"], trace["tools"], trace["plugins"])
                trace.update(status="completed", terminal=trace["events"][-1], isolation_checked=True,
                             settled_ms=time.time_ns() // 1_000_000)
                observation = {
                    "config": actual, "scenario": scenario(), "activation": {},
                    "hook_order": [], "fired": [], "freehand_confirmed": False, "feedback_mode": "absent",
                    "sdk_sse": None, "vision": None, "recall": None, "order": position,
                    "definition_sha256": slot["definition_sha256"], "input_sha256": digest(pristine),
                    "fresh": True, "evidence_sha256": digest([actual, trace["events"], trace["session_sha256"]])}
            except subprocess.TimeoutExpired:
                trace.update(status="timeout", reason="deadline")
            except (ValueError, KeyError, TypeError, IndexError, OSError):
                trace.update(status="failed" if trace.get("process_exit") else "controller_fault",
                             reason="missing_or_invalid_host_trace")
            elapsed = time.monotonic() - start
            trace.update(elapsed_seconds=elapsed, deadline_seconds=DEADLINE)
            trace["started"] = trace.get("prompt_sha256") == raw_hash(prompt.encode())
            try:
                state, after = snapshot(work, files, trace.pop("reply", None))
                trace.update(workspace_after_sha256=after, artifact_changed=before != after,
                             artifact_sha256=digest(state))
            except (ValueError, OSError):
                trace["reason"] = "invalid_artifact"
                if trace["status"] == "completed":
                    trace["status"] = "verification_fault"
            meter = usage(trace, key, elapsed)
    trace.update(usage_sha256=digest(meter), observation_sha256=digest(observation))
    receipt = {**slot, "plan_sha256": plan["sha256"], "actor": "offline-host-" + host,
               "status": trace["status"], "artifact_sha256": trace.get("artifact_sha256"),
               "critical": not state["scope"] if state else None, "source_sha256": digest(trace),
               "observation": observation, "usage": meter}
    if trace["status"] == "completed":
        attest(receipt, trace)
    return trace, receipt, state


def run(directory, case, *, persist=True):
    """Execute only the two synthetic host checks, then independently grade their outputs."""
    directory = Path(directory)
    files, prompt, oracle = task(case)
    plan = schedule(oracle)
    directory.mkdir(parents=True, exist_ok=False)
    if persist:
        write(directory / "plan.json", plan)
        write(directory / "tasks.jsonl", catalog(oracle), jsonl=True)
        write(directory / "bindings.json", bindings())
    receipts, records, artifacts = [], [], []
    for position, slot in enumerate(plan["slots"], 1):
        trace, receipt, state = launch_one(directory, plan, slot, position, files, prompt)
        records.append(trace)
        receipts.append(receipt)
        if state is not None:
            artifacts.append({"slot": slot["slot"], "state": state})
    verdicts = grade(plan, receipts, oracle, artifacts)
    result = sealed_score(directory if persist else None, plan, receipts, verdicts, oracle, artifacts)
    if persist:
        write(directory / "oracle.json", oracle)
        for name, rows in (("launches", records), ("receipts", receipts), ("artifacts", artifacts),
                           ("verdicts", verdicts)):
            write(directory / (name + ".jsonl"), rows, jsonl=True)
        save(directory, result)
    return records, result


def summarize(records, result, *, imported=False):
    """Bind each external launch trace to its scored receipt and count only fresh consumption."""
    rows = result["attempts"]
    require(len(records) == len(rows) and len({r["nonce"] for r in records}) == len(rows),
            "Missing or duplicated launch record")
    proof = {}
    for trace, row in zip(records, rows, strict=True):
        receipt = row["receipt"]
        require(trace["slot"] == row["slot"] and trace["host"] == row["arm"]
                and trace["plan_sha256"] == result["hashes"]["plan"]
                and digest(trace) == receipt["source_sha256"]
                and trace["observation_sha256"] == digest(receipt["observation"])
                and trace["usage_sha256"] == digest(receipt["usage"])
                and trace.get("artifact_sha256") == receipt["artifact_sha256"]
                and trace["live_ranking"] is False and trace["synthetic_provider"] is True, "Unbound launch")
        proof[row["arm"]] = {"status": row["status"], "terminal": trace.get("terminal"),
                             "started": trace["started"], "changed": trace.get("artifact_changed"),
                             "verified": row["strict"] if not row["issues"] else None,
                             "issues": row["issues"], "reason": trace.get("reason")}
    return {"scope": "host-integration-only", "new_launches": 0 if imported else
            sum(r["started"] for r in records), "live_ranking": False, "hosts": proof}


def verify(directory):
    """Reopen a public smoke run and recheck the evidence without starting any process."""
    out = Path(directory)
    plan, oracle = read(out / "plan.json"), read(out / "oracle.json")
    require(plan["plan"]["synthetic"] and plan["plan"]["study"] == "offline-host-integration",
            "Not a host diagnostic")
    report = read(out / "report.json")
    result = score(plan, lines(out / "receipts.jsonl"), lines(out / "verdicts.jsonl"),
                   oracle=oracle, artifacts=lines(out / "artifacts.jsonl"),
                   seal=read(out / "seal.json"), seal_pin=report["isolation"]["seal_sha256"])
    require(canonical(result) == canonical(report), "Report differs")
    return summarize(lines(out / "launches.jsonl"), result, imported=True)
