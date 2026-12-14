"""Public, deterministic fixtures. No runner or model is involved."""

from .core import digest
from .grader import grade
from .study import DEFAULT_DRAWS, SCHEMA, freeze

PANELS = ("pi", "dsh", "native", "harness", "configured", "context", "upgrade")
PRODUCTS = ("Pi", "Codex", "MiniMax-Code", "oh-my-pi", "DSH")
FACTORIAL = {k: k for k in ("T", "F", "TF", "FT")}


def plugin(name, revision="fixture-2", state="enabled"):
    """Construct a fictitious plugin build for a synthetic comparison."""
    return {"name": name, "revision": revision, "state": state, "mode": "normal"}


def treatments(panel):
    """Illustrate supported designs without asserting compatibility or activation."""
    host = "DSH" if panel == "dsh" else "Pi"
    base = {"harness": host, "revision": "fixture-1", "model": "toy", "snapshot": "snap-1",
            "route": "local", "provider": "fixture", "effort": "fixed", "tools": "toy-tools",
            "compaction": "fixed", "context": "short", "auxiliary": ["helper"], "plugins": []}
    arms = {"base": base}
    if panel in ("pi", "dsh"):
        first, second = ("Trimmer", "FreeHand") if panel == "pi" else ("ToyWindow", "ToyFilter")
        t, f = plugin(first), plugin(second)
        for name, hooks in (("T", [t]), ("F", [f]), ("TF", [t, f]), ("FT", [f, t]),
                            ("disabled", [plugin(first, state="disabled")])):
            arms[name] = {**base, "plugins": hooks}
        if panel == "pi":
            for name in ("SoL-Pi", "Pi-CLM"):
                arms[name] = {**base, "plugins": [plugin(name)]}
        return "plugins", arms, "base", FACTORIAL
    if panel in ("native", "harness", "configured"):
        arms = {}
        for product in PRODUCTS:
            config = {**base, "harness": product, "revision": product + "-fixture"}
            if panel == "native":
                config.update(model=product + "-model", snapshot=product + "-snapshot",
                              provider=product, route=product + "-route", effort="default",
                              compaction=product + "-default", tools=product + "-tools")
            arms[product] = config
        if panel != "harness":
            for order in ("TF", "FT"):
                hooks = [plugin("Trimmer" if letter == "T" else "FreeHand") for letter in order]
                arms["Pi+" + order] = {**arms["Pi"], "plugins": hooks}
        return "product" if panel == "native" else panel, arms, "Pi", None
    if panel == "upgrade":
        return "upgrade", {
            "previous": {**base, "plugins": [plugin("Example", "fixture-1")]},
            "current": {**base, "plugins": [plugin("Example")]}}, "previous", None
    return "context", {**arms, "long": {**base, "context": "long"}}, "base", None


def proposal(panel="pi", draws=DEFAULT_DRAWS):
    """Create prospective toy tasks with a separate outcome key and fixed weights."""
    intervention, arms, base, factorial = treatments(panel)
    tasks, cases = [], []
    for i in range(4):
        cluster = f"toy{i}"
        variants = []
        for variant in ("red", "blue"):
            starter = {"case": cluster, "color": variant, "answer": None, "guard": True}
            definition = {"kind": "integer-sum-v1", "offset": i,
                          "instruction": "Set answer to the offset plus one for blue, otherwise the offset."}
            goal = {"answer": i + int(variant == "blue")}
            cases.append({"cluster": cluster, "variant": variant, "starter": starter,
                          "definition": definition, "goal": goal, "critical_keys": ["guard"]})
            variants.append({"variant": variant, "input_sha256": digest(starter),
                             "definition_sha256": digest(definition),
                             "external_task": cluster + "-" + variant})
        tasks.append({"cluster": cluster, "stratum": "simple" if i < 2 else "complex",
                      "protected": i == 3, "variants": variants})
    oracle = {"schema": "state-v1", "cases": cases}
    draft = {
        "schema": SCHEMA, "study": "fixture-" + panel, "block": "clean",
        "track": "native" if panel == "native" else "controlled", "intervention": intervention,
        "synthetic": True, "stage": "diagnostic", "arms": arms, "base": base,
        "factorial": factorial, "repeats": 2, "allocation_seed": 61, "seed": 142,
        "draws": draws, "tasks": tasks, "weights": {"simple": 0.5, "complex": 0.5},
        "sensitivity_weights": {"simple": 0.8, "complex": 0.2},
        "scenario": {"id": "cold-1", "cache": "cold", "budget": "60s", "retry": "once",
                     "price": "toy-USD-v1", "transport": "offline", "environment": "isolated-v1",
                     "meter": "whole-workflow-v1", "controller": "simulated-v1"},
        "grader": {"mode": "state-v1", "revision": "toy-v1", "sha256": digest(oracle)},
        "policy": {"margin_pp": 5, "primary": "tokens", "minimum_saving": 0.1,
                   "rationale": "fixture-only", "guardrails": {"elapsed_seconds": 0.1},
                   "axes": {"quality": "max", "tokens": "min", "active_seconds": "min"},
                   "confidence": 0.95, "min_clusters": 40, "min_discordant": 8,
                   "family": sorted(arms.keys() - {base})},
    }
    if panel == "pi":
        draft["policy"]["joint_tf"] = {
            "candidate": "TF", "protocol_sha256": None, "planned_power": None,
            "power_sha256": None, "operating_boundary_sha256": digest("fictional-cost-scope")}
    return draft, oracle


def charge(key, model, tokens, role="primary"):
    """Construct a metered, inclusive-output fixture charge."""
    primary = role == "primary"
    return {"id": key + "-" + role, "role": role, "model": model, "requests": 3 if primary else 1,
            "failed": int(primary), "retries": int(primary), "uncached": tokens - 4,
            "cache_read": 1, "cache_write": 1, "input_tokens": tokens - 2, "output": 2,
            "reasoning": 1, "estimate_usd": tokens / 10000, "billed_usd": tokens / 9000}


def fixture(panel="pi", draws=DEFAULT_DRAWS):
    """Simulate receipts and independently grade the resulting toy artifacts."""
    draft, oracle = proposal(panel, draws)
    envelope = freeze(draft)
    receipts, artifacts = [], []
    cases = {(c["cluster"], c["variant"]): c for c in oracle["cases"]}
    sizes = {"base": 100, "T": 90, "F": 80, "TF": 60, "FT": 75}
    passed = {"base": 8, "T": 10, "F": 12, "TF": 14, "FT": 11}
    for slot in envelope["slots"]:
        key, arm = slot["slot"], slot["arm"]
        config = draft["arms"][arm]
        rank = sorted(draft["arms"]).index(arm)
        ordinal = int(slot["pair"][1:]) - 1
        ok = (ordinal * 5) % 16 < passed.get(arm, 7 + rank)
        case = cases[slot["cluster"], slot["variant"]]
        state = {**case["starter"], **(case["goal"] if ok else {"answer": -1})}
        artifacts.append({"slot": key, "state": state})
        status = "completed" if ok else ("budget", "timeout", "failed", "completed")[ordinal % 4]
        activation = {p["name"]: p["state"] for p in config["plugins"]}
        hooks = [name for name, value in activation.items() if value == "enabled"]
        fired = hooks if ordinal % 3 else []
        for name in hooks:
            activation[name] = "verified-active" if name in fired else "verified-idle"
        freehand = "FreeHand" in hooks
        size = sizes.get(arm, 105 - 3 * rank)
        models = [charge(key, config["model"], size), charge(key, "helper", 5, "auxiliary")]
        if ordinal == 0:
            models.append(charge(key, "helper", 8, "shared"))
        receipts.append({
            **slot, "plan_sha256": envelope["sha256"], "actor": "toy-runner",
            "status": status, "critical": False, "artifact_sha256": digest(state),
            "source_sha256": digest(["fixture", slot, state]),
            "observation": {"config": config, "scenario": draft["scenario"],
                            "order": slot["order"], "input_sha256": slot["input_sha256"],
                            "definition_sha256": slot["definition_sha256"], "fresh": True,
                            "activation": activation, "hook_order": hooks,
                            "fired": fired, "freehand_confirmed": freehand,
                            "feedback_mode": "eligible" if freehand else "absent",
                            "sdk_sse": None, "vision": None, "recall": None,
                            "evidence_sha256": digest([slot, config])},
            "usage": {"source_sha256": digest(models), "roster_complete": True, "models": models,
                      "metrics": {"json_bytes": size * 5, "sent_bytes": size * 3,
                                  "elapsed_seconds": 10 + ordinal, "active_seconds": 2 + rank,
                                  "interventions": 0, "tool_calls": 1}},
        })
        if panel == "pi":
            receipts[-1]["usage"]["operating"] = {
                "id": key + "-overhead", "boundary_sha256": digest("fictional-cost-scope"),
                "source_sha256": digest([key, "fictional-overhead"]), "complete": True,
                "nonmodel_usd": 0.0001}
    return envelope, receipts, oracle, artifacts, grade(envelope, receipts, oracle, artifacts)
