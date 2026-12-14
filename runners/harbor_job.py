"""Run pinned local Harbor trials, then bind immutable originals to the offline scorer."""

import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import UUID, uuid4, uuid5

from harness_score.adapters import adapt
from harness_score.core import blob, canonical, digest, fields, index, lines, number, parse, read, require, sha, write
from harness_score.grader import catalog, grade
from harness_score.harbor import elapsed, reward_evidence, trajectory
from harness_score.report import save, score
from .harbor_docker import DATASET, IMAGE_AGENT, OVERLAY, OVERLAY_NAME, require_daemon
from .harbor_plan import COUNTER, SANDBOX, VERSION, hashes, read_state, reopen, tree
from .harbor_sandbox import invoke, stage, validate
from .hosts import attest, sealed_score

EVENTS = ["start", "environment-start", "agent-start", "agent-end", "verification-start", "end"]
LOCK_DIGEST = "sha256:3f9a685788321a8bb3a62f64f9cfb38470d9a9a1aa049c5c28e178a5129bde07"
TASK_CHECKSUM = "e3f6143c4ae122bdaa1c74fa5d08807b0a724154d2080003f960c0c21d2173ba"
PROOF_FILES = ("proof.json", "initial.txt", "final.txt", "events.jsonl")


def request_for(data, job, slot, run_id):
    """Reserve a unique Harbor trial identity before starting its process."""
    position = [a["name"] for a in data["selection"]["agents"]].index(slot["arm"])
    config = {"schema_version": 1, "job_id": run_id, "trial_name": slot["slot"], "trials_dir": "trials",
              "task": job["tasks"][0], "agent": job["agents"][position],
              "environment": job["environment"], "verifier": job["verifier"]}
    request = {"trial_id": str(uuid5(UUID(run_id), slot["slot"])), "config": config}
    if data["selection"]["dataset"] == DATASET:
        config["trial_name"] = f"hs-{run_id[:12]}-{slot['slot']}"
        request.update(docker=True, state="state" in data["selection"])
    return request


def launch(directory, request, files, code_pin):
    """Stage immutable task bytes, isolate one trial and preserve original files even on failure."""
    directory.mkdir()
    write(directory / "request.json", request)
    with tempfile.TemporaryDirectory(dir=directory) as base:
        guest = Path(base).resolve() / "session"
        work = guest / "work"
        stage(work, request["config"]["task"]["path"], files)
        docker = request.get("docker", False)
        timeout = 2 * request["config"]["verifier"]["override_timeout_sec"] + 300 if docker else 45
        try:
            process = invoke(guest, request, docker=docker, timeout=timeout, code_pin=code_pin)
            status = "returned" if process.returncode == 0 else "process_error"
        except subprocess.TimeoutExpired:
            status = "deadline"
        except OSError:
            status = "unavailable"
        trial = work / "trials" / request["config"]["trial_name"]
        if trial.is_dir():
            tree(trial)
            shutil.move(trial, directory / "trial")
        for name in PROOF_FILES:
            if (work / name).is_file():
                (directory / name).write_bytes(blob(work / name))
        write(directory / "dispatch.json", {"process": status})


def expected_info(arm):
    """Distinguish Harbor's no-model controls and a deterministic local model label."""
    return {"name": arm["harness"], "version": arm["revision"],
            "model_info": None if arm["harness"] not in (COUNTER, IMAGE_AGENT) else
            {"name": arm["model"], "provider": arm["provider"]}}


def bind_result(record, root, request, arm, binding):
    """Require the reserved ID, original task lock and actual agent, verifier and settings."""
    cfg = record["config"]
    locked = read(root / "trial/lock.json")
    expected = request["config"]
    path = expected["task"]["path"]
    require(record["id"] == request["trial_id"] and record["trial_name"] == expected["trial_name"]
            and cfg["job_id"] == expected["job_id"] and record["task_name"] == path
            and record["task_id"] == {"path": path} and record["task_checksum"] == binding["task_checksum"]
            and locked["task"]["digest"] == binding["task_digest"] and locked["task"]["path"] == path
            and record["verifier_environment_mode"] == "shared" and not record.get("step_results")
            and record["agent_info"] == expected_info(arm)
            and canonical(read(root / "trial/config.json")) == canonical(cfg), "Mixed Harbor trial or task")
    for key, value in expected.items():
        if isinstance(value, dict):
            require(all(number(cfg[key][k]) == v if k == "override_timeout_sec"
                        else canonical(cfg[key].get(k)) == canonical(v) for k, v in value.items()),
                    "Harbor resolved unexpected settings")
        else:
            require(canonical(cfg[key]) == canonical(value), "Harbor slot or job mismatch")
    agent, env = cfg["agent"], cfg["environment"]
    require(not any(agent.get(k) for k in ("skills", "mcp_servers", "env", "extra_allowed_hosts",
                                          "base_url", "load_trajectory", "resume_trajectory"))
            and not any(env.get(k) for k in ("mounts", "env", "extra_allowed_hosts"))
            and env.get("extra_docker_compose", []) == expected["environment"].get("extra_docker_compose", [])
            and not cfg["extra_instruction_paths"] and not cfg["extra_instructions"] and not cfg["user_agent"]
            and agent["kwargs"] == expected["agent"].get("kwargs", {})
            and not locked["skills"] and not cfg["verifier"].get("import_path"), "Unexpected plugin or input")


def inspect_trial(root, request, slot, plan, data, binding):
    """Resolve launch, script, reward and scope evidence for a single planned slot."""
    require(canonical(read(root / "request.json")) == canonical(request), "Trial request changed")
    process = read(root / "dispatch.json")["process"]
    require(process in ("returned", "deadline", "unavailable", "process_error"), "Invalid dispatch")
    timeline = lines(root / "events.jsonl") if (root / "events.jsonl").exists() else []
    events = [e["event"] for e in timeline]
    times = [number(e["ms"], integer=True) for e in timeline]
    require(times == sorted(times) and len(events) == len(set(events)), "Invalid event chronology")
    trace = {"slot": slot["slot"], "trial_id": request["trial_id"], "agent": slot["arm"],
             "started": "agent-start" in events, "events": events, "process": process, "atif": None,
             "scripts": None, "reward": None, "reward_valid": None, "isolation": None,
             "elapsed_seconds": None, "verified_binding": False, "agent_info": None}
    path = root / "trial/result.json"
    record = read(path) if path.is_file() else None
    state = read_state((root / "final.txt").read_bytes()) if (root / "final.txt").is_file() else None
    if record is None:
        return trace, None, None, state
    arm = plan["plan"]["arms"][slot["arm"]]
    bind_result(record, root, request, arm, binding)
    trace["agent_info"] = record["agent_info"]
    trace["atif"] = trajectory(root / "trial", record)
    trace["reward"] = (record["verifier_result"] or {}).get("rewards")
    trace["reward_valid"] = record["reward_valid"]
    trace["elapsed_seconds"] = elapsed(record)
    observation = None
    docker = request.get("docker", False)
    has_state = state is not None if request.get("state", True) else True
    if process == "returned" and not record["exception_info"] and events == EVENTS and has_state:
        proof = read(root / "proof.json")
        require(proof["id"] == record["id"] and proof["agent"] == record["agent_info"]
                and proof["events"] == timeline and proof["version"] == VERSION
                and proof["checked_ms"] <= times[0], "Incomplete Harbor execution evidence")
        if "denied" in proof:
            expected = None if docker else ["outside_read", "outside_write", "bind", "connect"]
            require(proof["denied"] == expected and proof["telemetry"] == "off", "Invalid isolation probes")
            trace.update(denied=proof["denied"], telemetry=proof["telemetry"])
        if docker:
            container = proof["container"]
            require(proof["environment"] == "docker" and container["network"] == "none"
                    and container["image_id"].startswith("sha256:")
                    and sha(container["image_id"][7:]), "Unverified container")
            trace["container"] = container
            if request["state"]:
                require(digest(read(root / "initial.txt")) == slot["input_sha256"], "Unexpected initial state")
            if slot["arm"] == IMAGE_AGENT:
                kwargs = request["config"]["agent"]["kwargs"]
                require(record["agent_result"]["metadata"] == {**kwargs, "exit": 0}, "Unverified tool revision")
        else:
            scripts = ["tests/test.sh"]
            if slot["arm"] == "oracle":
                scripts.insert(0, "solution/solve.sh")
            require(proof["network"] == "no-network" and proof["environment"] == SANDBOX
                    and digest(parse(proof["initial"])) == slot["input_sha256"]
                    and proof["scripts"] == [{"script_sha256": data["task_files"][k], "exit": 0} for k in scripts]
                    and (slot["arm"] != COUNTER or trace["atif"]), "Incomplete Harbor execution evidence")
        trace["scripts"] = proof["scripts"]
        if trace["reward_valid"] and reward_evidence(root / "trial", trace["reward"]) == "matched":
            trace.update(verified_binding=True, isolation={
                "isolation_checked": True, "session_sha256": digest([record["config"]["job_id"], record["id"]]),
                "checked_ms": proof["checked_ms"], "started_ms": times[2], "settled_ms": times[-1],
                "process_exit": 0})
            observation = {"config": arm, "scenario": plan["plan"]["scenario"], "activation": {},
                           "hook_order": [], "fired": [], "freehand_confirmed": False, "feedback_mode": "absent",
                           "sdk_sse": None, "vision": None, "recall": None, "order": slot["order"],
                           "definition_sha256": slot["definition_sha256"], "input_sha256": slot["input_sha256"],
                           "fresh": True, "evidence_sha256": digest([proof, trace])}
    evidence = {"actor": ("docker-harbor-" if docker else "offline-host-harbor-") + slot["arm"],
                "observation": None if docker else observation,
                "artifact_sha256": digest(state) if state is not None else None,
                "critical": False if state is not None else None}
    return trace, record, evidence, state


def interrupted(trace):
    """Classify an outer deadline by its last witnessed phase."""
    if trace["process"] == "deadline":
        if "verification-start" in trace["events"]:
            return "verification_fault"
        if trace["started"] and "agent-end" not in trace["events"]:
            return "timeout"
    return "controller_fault"


def collect(directory, data, job, plan, run_id):
    """Feed the actual v1 files and independent snapshots through the existing receipt adapter."""
    traces, records, states, entries = [], [], [], []
    raw = directory / "raw"
    docker = data["selection"]["dataset"] == DATASET
    binding = read(directory / "task-binding.json") if docker else {
        "task_checksum": TASK_CHECKSUM, "task_digest": LOCK_DIGEST}
    require({p.name for p in raw.iterdir()} == {s["slot"] for s in plan["slots"]}, "Trial count mismatch")
    for slot in plan["slots"]:
        key = slot["slot"]
        request = request_for(data, job, slot, run_id)
        trace, record, evidence, state = inspect_trial(raw / key, request, slot, plan, data, binding)
        traces.append(trace)
        config = record["config"] if record else request["config"]
        entries.append({"trial_id": request["trial_id"], "trial_name": request["config"]["trial_name"],
                        "slot": key, "slot_sha256": digest(slot), "config_sha256": digest(config),
                        "result_sha256": digest(record) if record else None, "evidence": evidence})
        if record:
            records.append(record)
        if state is not None:
            states.append({"slot": key, "state": state})
    mapping = {"schema": "harbor/v1", "plan_sha256": plan["sha256"], "run_id": run_id, "entries": entries}
    receipts, diagnostics = adapt("harbor", plan, mapping, records)
    by_slot = index(receipts, "slot")
    for slot, trace in zip(plan["slots"], traces, strict=True):
        key = slot["slot"]
        row = by_slot.get(key)
        if row is None:
            artifact = next((s["state"] for s in states if s["slot"] == key), None)
            by_slot[key] = {**slot, "plan_sha256": plan["sha256"],
                            "actor": "docker-harbor" if docker else "offline-host-harbor",
                            "source_sha256": digest(trace), "artifact_sha256": digest(artifact) if artifact is not None else None,
                            "observation": None, "usage": None, "critical": None, "status": interrupted(trace)}
            continue
        if trace["verified_binding"] and not docker:
            attest(row, trace["isolation"])
        elif not trace["verified_binding"] and row["status"] == "completed":
            row["status"] = "verification_fault" if trace["started"] else "controller_fault"
    return traces, [by_slot[s["slot"]] for s in plan["slots"]], diagnostics, states, mapping


def build(directory, pin, run_id, *, sealed=False):
    """Recompute all grades, cost coverage and immutable result files from the original job."""
    files = tree(directory / "source")
    data, job, plan, oracle = reopen(directory, files, pin, sealed=sealed)
    traces, receipts, diagnostics, states, mapping = collect(directory, data, job, plan, run_id)
    if oracle is None:
        require(not states, "Unexpected state without an independent contract")
        states = None
    verdicts = grade(plan, receipts, oracle, states) if oracle else []
    if sealed:
        seal = read(directory / "seal.json")
        report = score(plan, receipts, verdicts, oracle=oracle, artifacts=states, seal=seal, seal_pin=digest(seal))
    else:
        report = sealed_score(directory, plan, receipts, verdicts, oracle, states)
    for trace, row in zip(traces, report["attempts"], strict=True):
        trace.update({k: row[k] for k in ("status", "functional", "grade", "critical", "strict", "issues")})
        trace["isolation"] = row["isolation"]["state"]
    outputs = {"mapping.json": mapping, "receipts.jsonl": receipts, "verdicts.jsonl": verdicts,
               "trials.jsonl": traces, "diagnostics.jsonl": diagnostics, "plan.json": plan,
               "seal.json": read(directory / "seal.json")}
    if oracle:
        outputs.update({"oracle.json": oracle, "tasks.jsonl": catalog(oracle), "artifacts.jsonl": states})
    return report, outputs


def publish(directory, report, outputs):
    """Write only deterministic offline scoring products and a path-free trial summary."""
    for name, value in outputs.items():
        write(directory / name, value, jsonl=name.endswith(".jsonl"))
    save(directory, report, harbor_trials=outputs["trials.jsonl"])


def inventory(directory):
    """Pin all originals and scored files while allowing a later separate review directory."""
    return {**hashes({p.name: blob(p) for p in directory.iterdir() if p.is_file() and p.name != "bundle.json"}),
            **{name: digest(hashes(tree(directory / name))) for name in ("source", "raw")}}


def summary(outputs, pin, *, imported):
    """Separate observed agent starts from re-import and from strict success."""
    traces = outputs["trials.jsonl"]
    scope = "real-harbor-synthetic-task" if outputs["plan.json"]["plan"]["synthetic"] else "operator-docker"
    return {"scope": scope, "bundle_sha256": pin, "seal_pin": digest(outputs["seal.json"]),
            "new_launches": 0 if imported else sum(t["started"] for t in traces),
            "scheduled": len(traces), "strict": (sum(t["strict"] is True for t in traces)
                                                 if all(t["strict"] is not None for t in traces) else None),
            "complete": all(t["verified_binding"] for t in traces),
            "live_ranking": False, "trials": [{k: r[k] for k in ("slot", "agent", "status", "reward", "strict")}
                                              for r in traces]}


def execute(prepared, task_dir, pin, output, *, docker=False):
    """Revalidate the task and backend-specific approval before any launch."""
    files = tree(task_dir)
    data, job, plan, _ = reopen(prepared, files, pin)
    require(docker == (data["selection"]["dataset"] == DATASET), "This approval targets a different backend")
    directory = Path(output).resolve()
    require(directory.is_relative_to(Path.cwd()) and directory.relative_to(Path.cwd()).parts[:1]
            in ((".local",), ("out",)), "Use a fresh ignored output directory")
    require(not directory.exists(), "Execution requires a new directory")
    binding = validate(job, files)
    if docker:
        require_daemon()
    directory.mkdir(parents=True, mode=0o700)
    run_id = str(uuid4())
    if docker:
        write(directory / OVERLAY_NAME, OVERLAY)
        write(directory / "task-binding.json", binding)
    for name, contents in files.items():
        source = directory / "source" / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(contents)
    for name, content in (("job.json", job), ("preflight.json", data), ("plan.json", plan)):
        write(directory / name, content)
    (directory / "raw").mkdir()
    for slot in plan["slots"]:
        launch(directory / "raw" / slot["slot"], request_for(data, job, slot, run_id), files, data["runtime_sha256"])
    report, outputs = build(directory, pin, run_id)
    publish(directory, report, outputs)
    bundle = {"schema": "harbor-bundle/v1", "run_id": run_id, "preflight_sha256": pin,
              "files": inventory(directory)}
    write(directory / "bundle.json", bundle)
    return summary(outputs, digest(bundle), imported=False)


def reimport(source, pin, output=None):
    """Reopen pinned trial files with zero launches.

    Args:
        source: Original sealed directory.
        pin: Independently retained bundle digest.
        output: Optional destination for reproduced results.

    Returns:
        Native public rewards or independent local grades.
    """
    directory = Path(source)
    require(directory.is_dir() and not directory.is_symlink(), "Select the original bundle directory")
    if output:
        require(not Path(output).resolve().is_relative_to(directory.resolve()), "Export outside the sealed job")
    bundle = fields(parse(blob(directory / "bundle.json").decode()), ("schema", "run_id", "preflight_sha256", "files"))
    if bundle["schema"] == "harbor-public-bundle/v1":
        from .harbor_public import verify_public

        return verify_public(directory, bundle, pin, output)
    require(bundle["schema"] == "harbor-bundle/v1" and digest(bundle) == sha(pin)
            and inventory(directory) == bundle["files"], "Sealed Harbor evidence changed")
    report, outputs = build(directory, bundle["preflight_sha256"], bundle["run_id"], sealed=True)
    require(digest(report) == digest(read(directory / "report.json")), "Reproduced Harbor report differs")
    if output:
        publish(Path(output), report, outputs)
    return summary(outputs, pin, imported=True)
