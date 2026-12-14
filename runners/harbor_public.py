"""Approved native Harbor jobs and offline verification of their publisher rewards."""

import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

from harness_score.core import canonical, digest, lines, number, read, require, sha, tag, write
from harness_score.harbor import elapsed, reward_evidence
from .harbor_docker import SOCKET, require_daemon
from .harbor_sandbox import HARBOR_TREE, verified_site
from .isolation import fingerprint

RUNTIME = Path(__file__).with_name("harbor_public_runtime.py")
BUNDLE = "harbor-public-bundle/v1"
JOB = "job.json"
USAGE = ("n_input_tokens", "n_cache_tokens", "n_output_tokens", "cost_usd")


def runtime_digest():
    """Bind public approvals to the native adapter and required wheel.

    Returns:
        Canonical digest of the public execution dependencies.
    """
    return digest({"harbor": HARBOR_TREE, "runtime": fingerprint(RUNTIME),
                   "controller": fingerprint(Path(__file__))})


def approved(prepared, pin):
    """Recompile the complete plan before fetching a repository or loading Harbor.

    Args:
        prepared: Directory with the original preflight and jobs.
        pin: Explicit public execution approval.

    Returns:
        The trusted preflight and its native Docker job.
    """
    from .harbor_plan import BENCHMARKS, prepare

    data = read(prepared / "preflight.json")
    require(digest(data) == sha(pin) and data["execution"] == "explicit-public-gate"
            and not data["blockers"], "Invalid or blocked public execution approval")
    selection = data["selection"]
    if selection["dataset"] == "catalog":
        from .harbor_catalog import catalog_plan

        expected, jobs, _ = catalog_plan(selection["profiles"], selection["explicit_tasks"],
                                         selection["agents"], selection["n_samples"])
    else:
        require(selection["dataset"] in BENCHMARKS, "Expected a published Git benchmark")
        expected, job, _, _ = prepare(selection, {})
        jobs = {JOB: job}
    require(canonical(expected) == canonical(data) and set(jobs) == {JOB}
            and jobs[JOB]["environment"] == {"type": "docker"}
            and canonical(read(prepared / JOB)) == canonical(jobs[JOB]), "Public job or runtime changed")
    return data, jobs[JOB]


def launch(directory, job, selection):
    """Start a fresh Harbor process without inherited logins or controller settings.

    Args:
        directory: Newly created private evidence directory.
        job: Recompiled native job.
        selection: Approved manifest or catalog selection.

    Returns:
        Exit status of Harbor. Native errors leave evidence in the directory.
    """
    site = verified_site()
    require_daemon()
    request = {"job": job, "task_toml_sha256": selection.get("task_toml_sha256")}
    with tempfile.TemporaryDirectory() as home:
        env = {"HOME": home, "CFFIXED_USER_HOME": home, "TMPDIR": home, "DOCKER_CONFIG": home,
               "DOCKER_HOST": f"unix://{SOCKET}", "COMPOSE_DISABLE_ENV_FILE": "1",
               "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "GIT_TERMINAL_PROMPT": "0",
               "GIT_CONFIG_NOSYSTEM": "1", "HARBOR_TELEMETRY": "off", "PYTHON_DOTENV_DISABLED": "1",
               "LITELLM_LOCAL_MODEL_COST_MAP": "True", "OTEL_SDK_DISABLED": "true", "DO_NOT_TRACK": "1"}
        for agent in job["agents"]:
            if agent.get("model_name"):
                provider = agent["model_name"].split("/")[0].upper().replace("-", "_")
                key = provider + "_API_KEY"
                if key == "ANTHROPIC_API_KEY" and "deepsynth" in selection.get("benchmarks", {}):
                    continue
                if os.environ.get("SCOREKIT_" + key):
                    env[key] = os.environ["SCOREKIT_" + key]
        return subprocess.run([sys.executable, "-IBS", str(RUNTIME.resolve()), str(site), str(directory)],
                              input=canonical(request), cwd=home, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode


def inventory(directory):
    """Fingerprint private job files without following links or interpreting artifacts.

    Args:
        directory: Original public job bundle.

    Returns:
        File digests relative to the bundle.
    """
    files = {}
    for path in directory.rglob("*"):
        require(not path.is_symlink(), "Linked public evidence")
        if path == directory / "bundle.json" or path.is_dir():
            continue
        require(path.is_file() and path.stat().st_nlink == 1, "Unsafe public evidence")
        files[path.relative_to(directory).as_posix()] = fingerprint(path)
    return files


def observation(trial, entry, task, agent):
    """Reconcile a final result with its pinned Git identity and native verifier.

    Args:
        trial: Harbor trial directory.
        entry: Reserved trial identity and task checksum.
        task: Frozen Git task.
        agent: Frozen native agent.

    Returns:
        Native rewards, validity, resource measurements and exception category.
    """
    result = read(trial / "result.json")
    config = result["config"]
    require(canonical(read(trial / "config.json")) == canonical(config), "Conflicting native config")
    require(result["trial_name"] == config["trial_name"] == entry["trial"]
            and result["task_id"] == entry["task"] and result["task_checksum"] == entry["task_checksum"]
            and all(config["task"].get(k) == v for k, v in task.items())
            and all(config["agent"].get(k) == v for k, v in agent.items())
            and result["agent_info"]["name"] == agent["name"]
            and config["environment"]["type"] == "docker" and not config["verifier"]["disable"]
            and not config["verifier"].get("import_path"), "Unexpected public trial binding")
    lock = read(trial / "lock.json")
    require(lock["task"]["type"] == "git" and all(lock["task"].get(k) == v for k, v in task.items())
            and not lock["verifier"]["disable"], "Public task lock differs")
    rewards = (result.get("verifier_result") or {}).get("rewards")
    proof = reward_evidence(trial, rewards)
    valid = bool(rewards) and result["reward_valid"] is True
    usage = (result.get("agent_result") or {}) if not result.get("step_results") else {}
    return {"id": result["id"], "status": "graded" if valid else "ungraded",
            "exception": (result.get("exception_info") or {}).get("exception_type"),
            "rewards": rewards, "reward_file": proof, "task_checksum": entry["task_checksum"],
            "elapsed_seconds": elapsed(result), "observed_version": result["agent_info"]["version"],
            "usage": {k: usage.get(k) for k in USAGE}}


def collect(directory):
    """Reconstruct planned repeats and per-benchmark native means from immutable files.

    Args:
        directory: Public execution directory, including incomplete native jobs.

    Returns:
        Reproducible native results without assigning strict grades or filling missing costs.
    """
    data, job = read(directory / "preflight.json"), read(directory / JOB)
    require(digest(job) == data["jobs"][JOB], "Native job changed")
    selection = data["selection"]
    keys = selection["tasks"]
    raw = directory / "raw" / tag(job["job_name"])
    schedule = directory / "schedule.json"
    reserved = read(schedule) if schedule.exists() else [None] * data["slots"]
    require(len(reserved) == data["slots"], "Wrong native trial count")
    events = directory / "events.jsonl"
    history = defaultdict(list)
    for event in lines(events) if events.exists() else []:
        history[event["trial"]].append(event)
    rows, names = [], set()
    groups = defaultdict(list)
    for repeat in range(1, job["n_samples"] + 1):
        for key, task in zip(keys, job["tasks"], strict=True):
            identity = {k: task[k] for k in ("path", "git_url", "git_commit_id")}
            for agent in job["agents"]:
                entry = reserved[len(rows)]
                row = {"task": key, "source": task["source"], "agent": agent["name"], "repeat": repeat,
                       "model": agent.get("model_name"), "requested": agent.get("kwargs", {}),
                       "status": "unobserved", "rewards": None, "starts": 0, "attempts": 0}
                rows.append(row)
                groups[task["source"], agent["name"]].append(row)
                if entry is None:
                    continue
                name = tag(entry["trial"])
                require(name not in names and entry["task"] == identity and entry["agent"] == agent["name"],
                        "Unexpected native schedule")
                names.add(name)
                trial = raw / name
                ends = [e for e in history[name] if e["event"] == "end"]
                row.update(trial=name, starts=sum(e["event"] == "agent-start" for e in history[name]),
                           attempts=len(ends))
                if (trial / "result.json").exists():
                    row.update(observation(trial, entry, task, agent))
                    require(ends and ends[-1]["id"] == row["id"]
                            and digest(ends[-1]["result"]) == digest(read(trial / "result.json")),
                            "Public trial and completion history differ")
    require(history.keys() <= names and len(rows) == data["slots"], "Unscheduled Harbor event")
    if raw.exists():
        require(all(p.name in names for p in raw.iterdir() if p.is_dir()), "Unscheduled Harbor trial")
    summaries = []
    for (source, agent), group in groups.items():
        graded = [r["rewards"] for r in group if r["status"] == "graded"]
        metrics = sorted({k for rewards in graded for k in rewards})
        means = {key: sum(number(r[key], low=-(10**15)) for r in graded) / len(graded)
                 if all(key in r for r in graded) else None for key in metrics}
        metric = selection.get("benchmarks", {}).get(source, {}).get("metric")
        summaries.append({"source": source, "agent": agent, "metric": metric, "planned": len(group),
                          "graded": len(graded), "observed_means": means})
    process = read(directory / "process.json")
    return {"scope": "public-harbor", "scheduled": len(rows), "observed_starts": sum(r["starts"] for r in rows),
            "complete": process["exit_code"] == 0 and all(r["status"] == "graded" for r in rows),
            "process": process, "benchmarks": summaries, "trials": rows}


def summary(report, pin, *, imported):
    """Summarize native results without attributing new launches to reimport.

    Args:
        report: Recomputed publisher outcomes.
        pin: Sealed bundle fingerprint.
        imported: True during offline verification.

    Returns:
        Compact controller receipt.
    """
    return {**{k: v for k, v in report.items() if k != "trials"}, "bundle_sha256": pin,
            "new_launches": 0 if imported else report["observed_starts"]}


def execute_public(prepared, pin, output, *, task_dir=None):
    """Run only explicitly approved public jobs and seal original outputs.

    Args:
        prepared: Reviewed preflight directory.
        pin: Retained public approval digest.
        output: Fresh private destination.
        task_dir: Local task overrides are incompatible with public approvals.

    Returns:
        Controller receipt and independent verification digest.
    """
    require(task_dir is None, "Public execution resolves the pinned Git tree. Omit --task-dir")
    data, job = approved(Path(prepared), pin)
    directory = Path(output).resolve()
    require(directory.is_relative_to(Path.cwd()) and directory.relative_to(Path.cwd()).parts[:1]
            in ((".local",), ("out",)) and not directory.exists(), "Use a fresh ignored output directory")
    directory.mkdir(parents=True, mode=0o700)
    write(directory / "preflight.json", data)
    write(directory / JOB, job)
    code = launch(directory, job, data["selection"])
    files = inventory(directory)
    failure = read(directory / "failure.json") if "failure.json" in files else {}
    write(directory / "process.json", {"exit_code": code, "error": failure.get("error")})
    files["process.json"] = fingerprint(directory / "process.json")
    report = collect(directory)
    write(directory / "report.json", report)
    files["report.json"] = fingerprint(directory / "report.json")
    bundle = {"schema": BUNDLE, "run_id": str(uuid4()), "preflight_sha256": pin, "files": files}
    write(directory / "bundle.json", bundle)
    return summary(report, digest(bundle), imported=False)


def verify_public(directory, bundle, pin, output):
    """Check all public evidence and reproduce native results without Harbor.

    Args:
        directory: Original private bundle.
        bundle: Parsed seal.
        pin: Independently retained seal fingerprint.
        output: Optional separate export directory.

    Returns:
        Reimport receipt with no new starts.
    """
    require(digest(bundle) == sha(pin) and inventory(directory) == bundle["files"]
            and digest(read(directory / "preflight.json")) == bundle["preflight_sha256"],
            "Sealed public Harbor evidence changed")
    report = collect(directory)
    require(canonical(report) == canonical(read(directory / "report.json")), "Public reward reconstruction differs")
    if output:
        write(Path(output) / "report.json", report)
    return summary(report, pin, imported=True)
