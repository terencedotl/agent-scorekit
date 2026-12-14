"""Compile catalog choices into pinned Harbor Git task configurations."""

import hashlib
import re
import tomllib
from importlib.resources import files
from pathlib import Path

from harness_score.core import Invalid, array, blob, fields, require
from .harbor_plan import CONTROLS, INSTALLED, VERSION, agent_config, public_plan

CATALOG_SHA256 = "6fc26dcea60ae4a28c31f8b8aa51d4d2afa3fcced51172a58187df0292629ee2"
FILTERS = {"no_model_judge", "no_web_research"}


def load_catalog():
    """Read the pinned catalog only when planning a new comparison.

    Returns:
        The reviewed catalog, resolved relative to the runner package.

    Raises:
        Invalid: If the dependency, verified resource or profile contents are missing.
    """
    try:
        import yaml
    except ImportError as exc:
        raise Invalid("Catalog planning needs PyYAML. Use the Harbor .venv or install PyYAML==6.0.4.") from exc
    try:
        raw = files(__package__).joinpath("harbor-task-catalog.yaml").read_bytes()
    except OSError as exc:
        raise Invalid("Cannot read the packaged Harbor task catalog") from exc
    require(hashlib.sha256(raw).hexdigest() == CATALOG_SHA256, "Harbor catalog digest mismatch")
    catalog = yaml.safe_load(raw)
    require(catalog["catalog_version"] == 1, "Unsupported Harbor catalog version")
    for profile in catalog["profiles"].values():
        keys = array(profile["tasks"])
        require(len(keys) == len(set(keys)) == profile["count"]
                and all(catalog["tasks"][key]["status"] in ("candidate", "optional") for key in keys),
                "Invalid Harbor catalog profile")
    return catalog


def select_keys(catalog, profiles, tasks):
    """Combine profiles in order, intersect constraints and preserve explicit keys.

    Args:
        catalog: Verified selection catalog.
        profiles: Requested profile names, including restrictive profiles.
        tasks: Exact task keys requested in addition to any positive profiles.

    Returns:
        Ordered unique keys and the profile keys excluded by constraints.
    """
    available = catalog["profiles"]
    require(all(name in available for name in profiles),
            "Unknown Harbor profile. Choose from " + ", ".join(available))
    for key in tasks:
        require(key in catalog["tasks"], "Unknown Harbor task. Use an exact catalog key")
        require(catalog["tasks"][key]["status"] in ("candidate", "optional"),
                "Task pending review is ineligible for catalog planning")
    filters = [name for name in profiles if name in FILTERS]
    groups = [name for name in profiles if name not in FILTERS]
    if not groups and not tasks:
        groups = filters[:1]
    keys = dict.fromkeys([key for name in groups for key in available[name]["tasks"]] + tasks)
    excluded = {key: [name for name in filters if key not in available[name]["tasks"]] for key in keys}
    excluded = {key: reasons for key, reasons in excluded.items() if reasons}
    require(excluded.keys().isdisjoint(tasks), "An explicit task conflicts with the requested filters")
    selected = [key for key in keys if key not in excluded]
    require(selected, "No eligible Harbor tasks match the requested selection")
    return selected, excluded


def git_task(catalog, key):
    """Bind one catalog key to the exact published task directory.

    Args:
        catalog: Verified selection catalog.
        key: A selected local task key.

    Returns:
        A Harbor TaskConfig mapping with a per-benchmark metric group.
    """
    task = catalog["tasks"][key]
    benchmark = task["benchmark"]
    source = catalog["sources"][catalog["benchmarks"][benchmark]["source"]]
    repo, commit, path = source["repository"], source["commit"], task["directory"]
    require(re.fullmatch(r"https://github.com/[\w.-]+/[\w.-]+", repo)
            and re.fullmatch("[0-9a-f]{40}", commit)
            and re.fullmatch(r"(?:[\w-]+/)+[\w][\w.-]*", path)
            and key == f"{benchmark}/{Path(path).name}" and task["link"] == f"{repo}/tree/{commit}/{path}",
            "Invalid pinned Harbor task directory")
    return {"git_url": repo, "git_commit_id": commit, "path": path, "source": benchmark}


def requirements(catalog, bindings, blockers):
    """Keep publisher scoring, service prerequisites and costs on the controller.

    Args:
        catalog: Verified selection catalog.
        bindings: Selected Harbor tasks by key.
        blockers: List to receive unverified or missing prerequisites.

    Returns:
        Benchmark policies, unknown fee components and publisher resource settings.
    """
    limits = {}
    policies = {}
    fees = {"solver": None, "sandbox": None}
    for key in bindings:
        task = catalog["tasks"][key]
        limits[key] = {k: task[k] for k in ("agent_timeout_sec", "agent_step_timeouts_sec", "cpus",
                                           "memory", "memory_mb") if k in task}
    if "terminal-bench/live-database-cutover" in bindings:
        blockers.append("database_sidecars_and_capacity_unverified")
    for benchmark in dict.fromkeys(binding["source"] for binding in bindings.values()):
        policy = catalog["benchmarks"][benchmark]
        policies[benchmark] = {k: policy[k] for k in ("metric", "rule", "model_judge", "web_research", "requires")}
        if policy["web_research"]:
            fees["search"] = None
        if policy["model_judge"].startswith("required"):
            fees["judge"] = None
            blockers.append("judge_not_configured")
        elif policy["model_judge"] == "optional":
            policies[benchmark]["semantic_fallback"] = "disabled"
        elif policy["model_judge"] == "check_task":
            fees["possible_judge"] = None
            blockers.append("evaluation_services_unverified")
        if benchmark == "wandr":
            fees["paid_page_fetch"] = None
            blockers.append("paid_page_fetch_not_configured")
        if benchmark == "swe-interact":
            fees["user_simulator"] = None
            blockers.append("multi_turn_simulator_not_configured")
        if benchmark == "theagentcompany":
            fees["company_services"] = None
            blockers.append("company_services_not_configured")
        if benchmark == "swe-lancer":
            blockers.append("x86_64_browser_support_unverified")
    return policies, fees, limits


def catalog_plan(profiles, tasks, agents, samples):
    """Prepare a public preflight and native jobs without fetching any task.

    Args:
        profiles: Ordered profiles and filters, or None for implicit selection.
        tasks: Exact task keys or None.
        agents: Agents-only TOML, pinned agent declarations or None for controls.
        samples: Requested repetitions per arm and task, defaulting to one.

    Returns:
        The preflight record, Harbor jobs by filename and a controller summary.
    """
    catalog = load_catalog()
    if profiles is None:
        profiles = ["daily"] if tasks is None else []
    keys, excluded = select_keys(catalog, profiles, tasks or [])
    samples = 1 if samples is None else samples
    require(type(samples) is int and samples >= 1, "Samples must be a positive integer")
    blockers = []
    if agents is None:
        arms = [{"name": name, "version": CONTROLS[name]} for name in ("nop", "oracle")]
    elif isinstance(agents, list):
        arms = array(agents)
    else:
        arms = array(fields(tomllib.loads(blob(Path(agents)).decode()), ("agents",))["agents"])
    configs = [agent_config(arm, None, blockers, public=True) for arm in arms]
    names = [arm["name"] for arm in arms]
    require(len(names) == len(set(names)), "Duplicate agent attribution")
    require(all(name in INSTALLED or name in ("nop", "oracle") for name in names),
            "Local fixture agents cannot run published tasks")

    bindings = {key: git_task(catalog, key) for key in keys}
    policies, fees, limits = requirements(catalog, bindings, blockers)
    groups = {}
    for binding in bindings.values():
        environment = "modal" if binding["source"] in ("swe-atlas-qna", "swe-interact") else "docker"
        groups.setdefault(environment, []).append(binding)
    if "modal" in groups:
        blockers.append("modal_setup_unverified")
        fees["modal"] = None
    jobs = {}
    for environment, group in groups.items():
        name = "job.json" if len(groups) == 1 else f"job-{environment}.json"
        jobs[name] = {"schema_version": 2, "job_name": f"agent-scorekit-{environment}", "n_samples": samples,
                      "agents": configs, "tasks": group, "environment": {"type": environment},
                      "verifier": {"disable": False}}
    selection = {"schema": "harbor-catalog/v1", "harbor": VERSION, "dataset": "catalog",
                 "catalog_sha256": CATALOG_SHA256, "catalog_version": catalog["catalog_version"],
                 "reviewed_on": catalog["reviewed_on"], "profiles": profiles, "explicit_tasks": tasks or [],
                 "tasks": keys, "excluded": excluded, "bindings": bindings, "publisher_limits": limits,
                 "agents": arms, "n_samples": samples, "fees_usd": fees, "benchmarks": policies,
                 "reporting": catalog["reporting"]}
    data = public_plan(selection, jobs, blockers)
    summary = {k: selection[k] for k in ("profiles", "tasks", "excluded", "agents", "n_samples", "fees_usd",
                                        "benchmarks", "reporting", "publisher_limits")}
    summary["task_count"] = len(keys)
    return data, jobs, summary
