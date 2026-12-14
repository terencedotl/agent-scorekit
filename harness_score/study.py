"""Freeze one homogeneous comparison block and verify its allocation."""

import math
import random

from .core import array, boolean, canonical, digest, fields, number, require, sha, tag
from .usage import QUALITY, RESOURCES

SCHEMA = "harness-score/v1"
DEFAULT_DRAWS = 10_000
SCENARIO = ("id", "cache", "budget", "retry", "price", "transport", "environment",
            "meter", "controller")
CONFIG = ("harness", "revision", "model", "snapshot", "route", "provider", "effort",
          "tools", "compaction", "context")
SLOT = ("slot", "study", "block", "scenario", "cluster", "variant", "repeat",
        "pair", "arm", "order", "input_sha256", "definition_sha256", "external_task")
POLICY = ("margin_pp", "primary", "minimum_saving", "guardrails", "family", "axes",
          "min_clusters", "min_discordant", "confidence", "rationale")
FACTORIAL = ("T", "F", "TF", "FT")


def check_config(config):
    """Check a concrete arm including every ordered plugin and its load policy."""
    fields(config, (*CONFIG, "plugins", "auxiliary"))
    for key in CONFIG:
        tag(config[key])
    aux = [tag(model) for model in array(config["auxiliary"], empty=True)]
    require(len(set(aux)) == len(aux), "Duplicate auxiliary model")
    names = set()
    for plugin in array(config["plugins"], empty=True):
        fields(plugin, ("name", "revision", "state", "mode"))
        name = tag(plugin["name"])
        require(name not in names, "Duplicate plugin")
        names.add(name)
        require(plugin["state"] in ("enabled", "disabled", "unloaded"), "Invalid plugin state")
        require(plugin["mode"] in ("normal", "forced", "local-only"), "Invalid plugin mode")
        if plugin["mode"] == "local-only":
            require(name.lower() in ("freehand", "pi-freehand-mode"), "Unsupported local-only control")
        if plugin["state"] == "unloaded":
            require(plugin["revision"] is None, "Unloaded control has a revision")
        else:
            tag(plugin["revision"])
        require(plugin["state"] == "enabled" or plugin["mode"] == "normal",
                "Cannot force an inactive plugin")


def enabled(config):
    """Return the prescribed order of active hooks, independent of execution order."""
    return [p["name"] for p in config["plugins"] if p["state"] == "enabled"]


def check_arms(plan):
    """Reject mixed interventions or invalid factorial treatment definitions."""
    arms = plan["arms"]
    require(type(arms) is dict and len(arms) >= 2 and tag(plan["base"]) in arms,
            "Missing comparison arms or baseline")
    base = arms[plan["base"]]
    design = plan["intervention"]
    require(design in ("plugins", "upgrade", "harness", "configured", "context", "product")
            and plan["track"] in ("controlled", "native")
            and (plan["track"] == "native") == (design == "product"), "Invalid track")
    changes = {"plugins": {"plugins"}, "upgrade": {"plugins"},
               "harness": {"harness", "revision"}, "context": {"context"},
               "configured": {"harness", "revision", "plugins"}}.get(design)
    versions = {}
    hosts = {}
    for name, config in arms.items():
        tag(name)
        check_config(config)
        if changes:
            require(all(config[k] == base[k] for k in config.keys() - changes),
                    "Confounded controlled comparison")
        if design == "configured":
            require(hosts.setdefault(config["harness"], config["revision"]) == config["revision"],
                    "Mixed host builds within a configured comparison")
        for plugin in config["plugins"]:
            if plugin["state"] != "unloaded" and design in ("plugins", "configured"):
                key = config["harness"], plugin["name"]
                setting = plugin["revision"], plugin["mode"]
                require(versions.setdefault(key, setting) == setting,
                        "Mixed plugin versions or use policies")
    treatments = {digest({**a, "plugins": [p for p in a["plugins"] if p["state"] != "unloaded"]})
                  for a in arms.values()}
    require(len(treatments) == len(arms), "Duplicate treatments")
    if design == "upgrade":
        require(len(arms) == 2 and len(enabled(base)) == 1, "Upgrade needs one previous release")
        for config in arms.values():
            require(len(config["plugins"]) == 1 and enabled(config) == enabled(base)
                    and config["plugins"][0]["mode"] == base["plugins"][0]["mode"],
                    "Upgrade must change only one revision")
    if design == "plugins":
        require(not enabled(base), "Use an inactive installation control")
    if plan["factorial"] is not None:
        names = fields(plan["factorial"], FACTORIAL)
        require(design == "plugins" and all(tag(n) in arms for n in names.values())
                and len(set(names.values()) | {plan["base"]}) == 5, "Invalid factorial arms")
        t, f, tf, ft = [arms[names[k]]["plugins"] for k in FACTORIAL]
        require(not base["plugins"] and len(t) == len(f) == 1
                and t[0]["state"] == f[0]["state"] == "enabled"
                and tf == t + f and ft == f + t, "Factorial requires both exact hook orders")


def check_weights(weights, strata):
    """Require prespecified positive weights over exactly the planned strata."""
    require(type(weights) is dict and weights.keys() == strata, "Incorrect strata")
    require(all(number(w, high=1) > 0 for w in weights.values())
            and math.isclose(sum(weights.values()), 1, rel_tol=0, abs_tol=1e-12),
            "Weights must be positive and sum to one")


def check_policy(plan):
    """Check quality, resource, multiplicity and frontier declarations."""
    policy = fields(plan["policy"], POLICY, ("joint_tf",))
    if policy.get("joint_tf") is not None:
        joint = fields(policy["joint_tf"], ("candidate", "protocol_sha256", "planned_power",
                                             "power_sha256", "operating_boundary_sha256"))
        require(plan["factorial"] and joint["candidate"] == plan["factorial"]["TF"],
                "Prespecify only the Trimmer-first factorial candidate")
        number(joint["planned_power"], high=1, nullable=True)
        for key in ("protocol_sha256", "power_sha256", "operating_boundary_sha256"):
            if joint[key] is not None:
                sha(joint[key])
    number(policy["margin_pp"], nullable=True, high=100)
    number(policy["minimum_saving"], nullable=True, high=1)
    number(policy["min_clusters"], integer=True, low=1)
    number(policy["min_discordant"], integer=True, low=1)
    number(policy["confidence"], low=0.8, high=0.999)
    tag(policy["rationale"])
    require(policy["primary"] in RESOURCES, "Unknown primary resource")
    require(type(policy["guardrails"]) is dict, "Expected guardrail object")
    for metric, bound in policy["guardrails"].items():
        require(metric in RESOURCES and metric != policy["primary"], "Invalid guardrail")
        number(bound)
    family = [tag(n) for n in array(policy["family"], empty=True)]
    require(len(set(family)) == len(family)
            and set(family) <= plan["arms"].keys() - {plan["base"]}, "Invalid comparison family")
    require(type(policy["axes"]) is dict and policy["axes"], "Declare frontier dimensions")
    for key, direction in policy["axes"].items():
        require((key in QUALITY and direction == "max")
                or (key.removeprefix("assigned:") in RESOURCES and direction == "min"), "Invalid axis or direction")


def allocate(plan):
    """Expand every variant and repeat into a randomized, counterbalanced block."""
    rng = random.Random(plan["allocation_seed"])
    result = []
    pairs = 0
    strata = set()
    clusters = set()
    inputs = set()
    for task in array(plan["tasks"]):
        fields(task, ("cluster", "stratum", "protected", "variants"))
        cluster = tag(task["cluster"])
        require(cluster not in clusters, "Duplicate task cluster")
        clusters.add(cluster)
        strata.add(tag(task["stratum"]))
        boolean(task["protected"])
        variants = set()
        for variant in array(task["variants"]):
            fields(variant, ("variant", "definition_sha256", "input_sha256", "external_task"))
            name = tag(variant["variant"])
            tag(variant["external_task"])
            sha(variant["definition_sha256"])
            key = sha(variant["input_sha256"])
            require(name not in variants and key not in inputs, "Duplicate variant or task input")
            inputs.add(key)
            variants.add(name)
            order = sorted(plan["arms"])
            for repeat in range(1, plan["repeats"] + 1):
                pairs += 1
                if repeat % 2:
                    rng.shuffle(order)
                else:
                    order.reverse()
                for position, arm in enumerate(order, 1):
                    result.append({
                        "slot": f"s{len(result) + 1:07}", "study": plan["study"],
                        "block": plan["block"], "scenario": plan["scenario"]["id"],
                        "cluster": cluster, **variant, "repeat": repeat, "pair": f"p{pairs:07}",
                        "arm": arm, "order": position,
                    })
    check_weights(plan["weights"], strata)
    if plan["sensitivity_weights"] is not None:
        check_weights(plan["sensitivity_weights"], strata)
    return result


def freeze(draft):
    """Validate a prospective plan and seal it with its full scheduled ledger."""
    require(type(draft) is dict, "Expected a draft object")
    plan = {"draws": DEFAULT_DRAWS, "sensitivity_weights": None, **draft}
    fields(plan, ("schema", "study", "block", "track", "intervention", "stage", "synthetic",
                  "scenario", "base", "arms", "factorial", "repeats", "tasks", "grader",
                  "weights", "sensitivity_weights", "allocation_seed", "seed", "draws", "policy"))
    require(plan["schema"] == SCHEMA, "Unsupported study schema")
    for key in ("study", "block"):
        tag(plan[key])
    require(plan["stage"] in ("diagnostic", "held-out"), "Invalid study stage")
    boolean(plan["synthetic"])
    for value in fields(plan["scenario"], SCENARIO).values():
        tag(value)
    for key in ("allocation_seed", "seed"):
        number(plan[key], integer=True)
    number(plan["repeats"], integer=True, low=1, high=1000)
    number(plan["draws"], integer=True, low=1, high=100_000)
    grader = fields(plan["grader"], ("mode", "revision", "sha256"))
    require(grader["mode"] in ("state-v1", "blinded-v1"), "Unknown grader")
    tag(grader["revision"])
    sha(grader["sha256"])
    check_arms(plan)
    if plan["scenario"]["controller"] in ("offline-host-v1", "offline-pi-release-v1", "offline-harbor-v1") or any(
            arm["model"] == "route-script-v1" or arm["provider"] in ("local-faux", "in-memory-replay", "fixture")
            for arm in plan["arms"].values()):
        require(plan["synthetic"] and plan["stage"] == "diagnostic",
                "Offline fixture providers are diagnostic only")
    check_policy(plan)
    envelope = {"plan": plan, "slots": allocate(plan)}
    return {**envelope, "sha256": digest(envelope)}


def verify_plan(envelope, pin=None):
    """Reconstruct the complete allocation and verify its digest and optional external pin."""
    fields(envelope, ("plan", "slots", "sha256"))
    require(canonical(freeze(envelope["plan"])) == canonical(envelope), "Plan or ledger changed")
    require(pin is None or sha(pin) == envelope["sha256"], "External plan pin mismatch")
    return envelope


def check_tasks(envelope, tasks):
    """Match a public task catalog to the frozen definitions and starting inputs."""
    expected = {(s["cluster"], s["variant"]): (s["definition_sha256"], s["input_sha256"])
                for s in envelope["slots"]}
    seen = set()
    for task in array(tasks):
        fields(task, ("cluster", "variant", "definition", "starter"))
        key = tag(task["cluster"]), tag(task["variant"])
        require(type(task["definition"]) is dict and task["definition"], "Empty task definition")
        actual = digest(task["definition"]), digest(task["starter"])
        require(key not in seen and expected.get(key) == actual, "Catalog or input mismatch")
        seen.add(key)
    require(seen == expected.keys(), "Incomplete task catalog")
