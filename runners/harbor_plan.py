"""Strict offline selection, immutable task bindings and Harbor job configuration."""

import hashlib
import re
import tomllib
from pathlib import Path

from harness_score.core import (LIMIT, array, blob, boolean, canonical, digest, fields, number, parse, read,
                                require, sha, tag, write)
from harness_score.fixtures import proposal
from harness_score.grader import check_oracle
from harness_score.study import freeze
from .harbor_docker import DATASET, IMAGE_AGENT, OVERLAY, OVERLAY_NAME, image_config, task_binding
from .harbor_sandbox import RUNTIME

VERSION = "0.28.0"
LOCAL = "local-counter@1"
COUNTER = "counter-agent"
SANDBOX = "counter-seatbelt"
CUSTOM_AGENT = "runners.harbor_runtime:CounterAgent"
CUSTOM_ENV = "runners.harbor_runtime:Sandbox"
CONTROLS = {"nop": "1.0.0", "oracle": "1.0.0", COUNTER: "1.0.0", IMAGE_AGENT: "1.0.0"}
INSTALLED = {"pi": "1.10.0", "codex": "0.177.3", "mcode": "0.8.8"}
LOCAL_SHA = "5cdf0153ac50a23ce34342cd5e8ff9e2a0d09efecb337c5e10a871d380d6ad35"
# Harbor v0.28.0 registry entries, plus independent byte digests of the named task.toml.
BENCHMARKS = {
    "terminal-bench@2.0": ("terminal-bench-2", "69671fbaac6d67a7ef0dfec016cc38a64ef7a77c",
                           "adaptive-rejection-sampler",
                           "4b743f614201e2df2138f70c2b6ede2478b5646801c726393cad02892d039683"),
    "swebench-verified@1.0": ("harbor-datasets", "86723674f04e4209ac479d0fb75d9d9f44b4377e",
                              "datasets/swebench-verified/django__django-15098",
                              "89760344f93862da427f7f5e9a443cb4cdbc04c75522a8f40e49acff3f0bc1b1"),
}


def tree(directory):
    """Capture a bounded input once so a later edit cannot change what gets staged."""
    path = Path(directory)
    require(path.is_dir() and not path.is_symlink(), "Select a local task directory")
    result = {}
    size = 0
    for count, file in enumerate(path.rglob("*"), 1):
        require(count <= 512 and not file.is_symlink(), "Unsafe or oversized task tree")
        if file.is_dir():
            continue
        name = file.relative_to(path).as_posix()
        data = blob(file)
        size += len(data)
        require(size <= LIMIT and all(re.fullmatch(r"[A-Za-z0-9_.+-]+", part) and not part.startswith(".")
                                      for part in Path(name).parts), "Unsupported task file")
        result[name] = data
    return result


def hashes(files):
    """Fingerprint raw file bytes and preserve their relative names."""
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def agent_config(agent, timeout, blockers, *, public=False):
    """Resolve fixed agents without dynamic paths.

    Args:
        agent: Versioned agent declaration.
        timeout: Local override in seconds, or None for publisher settings.
        blockers: List to receive unsupported agent and plugin conditions.
        public: Use stock installed agents inside a published Harbor environment.

    Returns:
        A Harbor agent configuration.
    """
    fields(agent, ("name", "version"), ("model", "args", "plugins"))
    name = tag(agent["name"])
    require(name in (CONTROLS | INSTALLED) and agent["version"] == (CONTROLS | INSTALLED)[name],
            "Unsupported Harbor agent or version")
    settings = {} if timeout is None else {"override_timeout_sec": timeout}
    if name == IMAGE_AGENT:
        settings.update(image_config(agent))
    elif name == COUNTER:
        args = fields(agent.get("args", {}), ("change_label",))
        boolean(args["change_label"])
        require(agent.get("model") == "counter-v1", "The counter uses its fixed local model")
        settings.update(import_path=CUSTOM_AGENT, kwargs=args, model_name=agent["model"],
                        skip_model_parsing=True)
    else:
        args = fields(agent.get("args", {}), (), ("reasoning_effort",) if public and name in ("pi", "codex") else ())
        settings["name"] = name
        if name in INSTALLED:
            if not public:
                blockers.append("installed_agent_not_authorized")
            if args:
                require(args["reasoning_effort"] in ("minimal", "low", "medium", "high", "xhigh", "max"),
                        "Unsupported reasoning effort")
            require(re.fullmatch(r"[A-Za-z0-9._+-]+/[A-Za-z0-9._+-]+", agent.get("model", "")),
                    "Provide one explicit provider/model label")
            settings.update(model_name=agent["model"], skip_model_parsing=not public,
                            kwargs={"version": agent["version"], **args})
        else:
            require("model" not in agent, "Native controls do not use models")
    loaded = set()
    for plugin in array(agent.get("plugins", []), empty=True):
        fields(plugin, ("name", "version", "grant"))
        key = tag(plugin["name"])
        require(name == "pi" and key in ("freehand", "trimmer") and key not in loaded,
                "Unsupported or duplicate plugin")
        loaded.add(key)
        grant = plugin["grant"]
        if key == "freehand":
            require(plugin["version"] in ("0.1.0", "0.2.0")
                    and grant in ("omitted", "off", "on", "feedback:" + agent["model"]),
                    "Invalid FreeHand grant or target")
            if plugin["version"] == "0.1.0" and grant != "omitted":
                blockers.append("unsupported_legacy_grant")
        else:
            require(plugin["version"] == "1.2.1" and grant == "omitted", "Unsupported Trimmer policy")
        blockers.append("stock_pi_cannot_bind_plugins")
    return settings


def local_study(selection, files, manifest, code_hash):
    """Freeze assignments and an optional independent state contract outside Harbor."""
    counter = selection["dataset"] == LOCAL
    task = selection["tasks"][0]
    contract = selection.get("state")
    if counter:
        starter = read_state(files["environment/state.txt"])
        contract = {"starter": starter, "goal": {"count": starter["count"] + 3}, "critical_keys": ["label"]}
    if contract is not None:
        fields(contract, ("starter", "goal", "critical_keys"))
    definition = {"files": manifest, "selection_sha256": digest(selection)}
    if counter:
        definition["instruction"] = files["instruction.md"].decode()
    case = {"cluster": task, "variant": "edit", "definition": definition,
            **(contract or {"starter": {"tree_sha256": digest(manifest)}})}
    oracle = {"schema": "state-v1", "cases": [case]} if contract is not None else None
    draft, _ = proposal("native", 101)
    arms = {}
    for agent in selection["agents"]:
        name = agent["name"]
        custom = name in (COUNTER, IMAGE_AGENT)
        arms[name] = {"harness": name, "revision": agent["version"],
                      "model": agent.get("model", "no-model"),
                      "provider": "harbor-skip-parsing" if custom else "no-provider",
                      "snapshot": digest([VERSION, agent, code_hash]), "route": "local-only",
                      "effort": agent.get("args", {}).get("effort", "none"),
                      "tools": "fixed-counter" if counter else "pinned-image",
                      "compaction": "none", "context": "fresh",
                      "plugins": [], "auxiliary": []}
    variant = {"variant": case["variant"], "external_task": task,
               "input_sha256": digest(case["starter"]), "definition_sha256": digest(case["definition"])}
    scenario = {"id": "harbor-counter" if counter else "harbor-docker", "cache": "fresh-home",
                "budget": str(selection["timeout_sec"]) + "s", "retry": "off", "price": "unpriced",
                "transport": "no-network", "environment": selection["environment"], "meter": "harbor-v1",
                "controller": "offline-harbor-v1" if counter else "harbor-docker-v1"}
    draft.update(study=scenario["id"] + "-v1", synthetic=counter, scenario=scenario, arms=arms, base="nop",
                 repeats=selection["n_samples"], weights={"edit": 1}, sensitivity_weights=None,
                 tasks=[{"cluster": task, "stratum": "edit", "protected": True, "variants": [variant]}])
    if oracle is None:
        draft["grader"] = {"mode": "blinded-v1", "sha256": manifest["tests/test.sh"], "revision": "external-v1"}
    else:
        draft["grader"].update(sha256=digest(oracle), revision="counter-v1" if counter else "state-v1")
    draft["policy"].update(family=[], margin_pp=None, minimum_saving=None, guardrails={},
                           primary="elapsed_seconds", axes={"quality": "max", "billed_usd": "min"})
    plan = freeze(draft)
    if oracle is not None:
        check_oracle(plan, oracle)
    return plan, oracle


def read_state(data):
    """Decode a bounded JSON object without allowing nonfinite data."""
    state = parse(data.decode())
    require(type(state) is dict, "Counter state must be an object")
    return state


def runtime_hash():
    """Bind the code staged in the trial to its exact deployed bytes."""
    return hashlib.sha256(RUNTIME.read_bytes()).hexdigest()


def public_plan(selection, jobs, blockers):
    """Pin every native job and require separate approval for public execution.

    Args:
        selection: Reviewed source, task and agent choices.
        jobs: Compiled native job documents by filename.
        blockers: Unmet dependencies or unsupported settings.

    Returns:
        A zero-launch preflight record.
    """
    from .harbor_public import runtime_digest

    slots = sum(len(job["tasks"]) * len(job["agents"]) * job["n_samples"] for job in jobs.values())
    return {"schema": "harbor-preflight/v1", "selection": selection, "runtime_sha256": runtime_digest(),
            "jobs": {name: digest(job) for name, job in jobs.items()},
            "execution": "blocked" if blockers else "explicit-public-gate",
            "blockers": sorted(set(blockers)), "slots": slots, "new_launches": 0, "observed": None}


def prepare(selection, files, *, sealed_code=None):
    """Compile a local task or immutable benchmark subset without launching trials.

    Args:
        selection: Parsed manifest.
        files: Local task files or optional benchmark metadata.
        sealed_code: Original local runtime pin for reimport.

    Returns:
        Preflight, Harbor job and any independent local plan and oracle.
    """
    fields(selection, ("schema", "harbor", "dataset", "revision", "tasks", "environment",
                       "n_samples", "max_retries", "timeout_sec", "agents"), ("task_toml_sha256", "state"))
    name = selection["dataset"]
    require(selection["schema"] == "harbor-selection/v1" and selection["harbor"] == VERSION,
            "Unsupported selection or Harbor schema")
    samples = number(selection["n_samples"], integer=True, low=1)
    require(name in BENCHMARKS or samples <= 4, "Invalid local sample count")
    number(selection["max_retries"], integer=True, high=0)
    timeout = number(selection["timeout_sec"], integer=True, low=1, high=3600)
    manifest = hashes(files)
    blockers = []
    require(name == DATASET or "state" not in selection, "Only a local Docker task accepts a state contract")
    if name == DATASET:
        task, env = task_binding(selection, files, manifest)
    elif name == LOCAL:
        require(sha(selection["revision"]) == digest(manifest) == LOCAL_SHA
                and selection["tasks"] == ["counter"] and selection["environment"] == SANDBOX
                and "task_toml_sha256" not in selection and timeout <= 5,
                "The trusted local task, revision or limits changed")
        task = {"path": "counter"}
        env = {"import_path": CUSTOM_ENV}
    else:
        require(name in BENCHMARKS, "Unknown pinned benchmark")
        repo, revision, path, pin = BENCHMARKS[name]
        require(selection["revision"] == revision and selection["tasks"] == [path]
                and selection["environment"] == "docker" and selection.get("task_toml_sha256") == pin
                and (not files or manifest.get("task.toml") == pin), "Benchmark pin or subset mismatch")
        task = {"path": path, "source": name, "git_url": f"https://github.com/laude-institute/{repo}.git",
                "git_commit_id": revision}
        env = {"type": "docker"}
    agents = array(selection["agents"])
    public = name in BENCHMARKS
    configs = [agent_config(agent, None if public else timeout, blockers, public=public) for agent in agents]
    names = {agent["name"] for agent in agents}
    require(len(names) == len(configs), "Duplicate agent attribution")
    if name in (LOCAL, DATASET) and not ("nop" in names and len(names) > 1):
        blockers.append("requires_nop_and_candidate")
    if name != LOCAL and COUNTER in names:
        blockers.append("counter_requires_local_environment")
    if name != DATASET and IMAGE_AGENT in names:
        blockers.append("image_agent_requires_operator_docker")
    if public:
        job = {"schema_version": 2, "job_name": "agent-scorekit-docker", "n_samples": samples,
               "agents": configs, "environment": env, "tasks": [task], "verifier": {"disable": False}}
        return public_plan(selection, {"job.json": job}, blockers), job, None, None
    job = {"schema_version": 2, "job_name": "harness-score", "n_samples": samples,
           "n_concurrent_trials": 1, "retry": {"max_retries": 0}, "agents": configs,
           "environment": env, "tasks": [task], "verifier": {"disable": False, "override_timeout_sec": timeout}}
    code = runtime_hash() if sealed_code is None else sha(sealed_code)
    plan, oracle = (None, None) if blockers else local_study(selection, files, manifest, code)
    data = {"schema": "harbor-preflight/v1", "selection": selection, "runtime_sha256": code,
            "task_files": manifest, "job_sha256": digest(job), "plan_sha256": plan and plan["sha256"],
            "blockers": sorted(set(blockers)), "execution": "blocked" if blockers else "explicit-gate",
            "slots": len(agents) * samples, "new_launches": 0, "observed": None}
    if name == DATASET:
        data["overlay_sha256"] = digest(OVERLAY)
        if not blockers:
            data["execution"] = "explicit-docker-gate"
    return data, job, plan, oracle


def preflight(path, task_dir, directory, *, runtime=False, profiles=None, tasks=None, agents=None, samples=None):
    """Freeze an explicit manifest or a fresh catalog selection without launches.

    Args:
        path: Existing TOML manifest or None to use the packaged catalog.
        task_dir: Optional local task tree for a manifest.
        directory: Destination for the preflight and Harbor configuration.
        runtime: Check job schemas inside the isolated Harbor runtime.
        profiles: Ordered profile names and eligibility filters.
        tasks: Explicit catalog keys.
        agents: Optional file containing the requested agent declarations.
        samples: Optional repetitions per agent and task.

    Returns:
        The pinned preflight summary, including any execution blockers.
    """
    files = plan = None
    summary = {}
    if path is None:
        from .harbor_catalog import catalog_plan

        require(task_dir is None, "A local task directory requires a selection manifest")
        data, jobs, summary = catalog_plan(profiles, tasks, agents, samples)
    else:
        require(all(value is None for value in (profiles, tasks, agents, samples)),
                "Catalog options cannot override a selection manifest")
        selection = tomllib.loads(blob(Path(path)).decode())
        files = tree(task_dir) if task_dir else {}
        data, job, plan, _ = prepare(selection, files)
        jobs = {"job.json": job}
    if runtime:
        from .harbor_sandbox import validate

        for job in jobs.values():
            validate(job, files if data["selection"]["dataset"] in (LOCAL, DATASET) else None)
    directory = Path(directory)
    write(directory / "preflight.json", data)
    if data["selection"]["dataset"] == DATASET:
        write(directory / OVERLAY_NAME, OVERLAY)
    if "stock_pi_cannot_bind_plugins" not in data["blockers"]:
        for name, job in jobs.items():
            write(directory / name, job)
    if plan:
        write(directory / "plan.json", plan)
    return {**summary, "preflight_sha256": digest(data), "runtime_checked": runtime, **{
        key: data[key] for key in ("blockers", "execution", "slots", "new_launches")}}


def reopen(directory, files, pin, *, sealed=False):
    """Rebuild the checked selection and reject edited plans before any launch."""
    directory = Path(directory)
    data = read(directory / "preflight.json")
    require(digest(data) == sha(pin) and data["execution"] in ("explicit-gate", "explicit-docker-gate"),
            "Invalid execution approval")
    expected, job, plan, oracle = prepare(data["selection"], files,
                                          sealed_code=data["runtime_sha256"] if sealed else None)
    if "overlay_sha256" in data:
        require(digest(read(directory / OVERLAY_NAME)) == data["overlay_sha256"], "Docker isolation changed")
    require(plan and canonical(data) == canonical(expected)
            and digest(read(directory / "job.json")) == data["job_sha256"]
            and digest(read(directory / "plan.json")) == digest(plan), "Prepared inputs changed")
    return data, job, plan, oracle
