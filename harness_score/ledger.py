"""One-to-one joins and separation of operational failures from evidence faults."""

from .core import array, boolean, canonical, fields, index, number, require, sha, tag
from .grader import check_verdict, grade
from .review import classify
from .study import SCENARIO, SLOT, check_config, enabled, verify_plan
from .usage import summarize

STOPS = ("completed", "failed", "timeout", "budget")
FAULTS = ("unstarted", "controller_fault", "wrong_transport", "verification_fault")
RECEIPT = (*SLOT, "plan_sha256", "actor", "status", "critical", "artifact_sha256",
           "source_sha256", "observation", "usage")
OBSERVATION = ("config", "scenario", "activation", "hook_order", "fired", "evidence_sha256",
               "order", "input_sha256", "definition_sha256", "fresh", "freehand_confirmed",
               "feedback_mode", "sdk_sse", "vision", "recall")


def observation_issues(plan, slot, observation):
    """Compare independently observed execution facts with the frozen treatment."""
    if observation is None:
        return ["missing_observation"]
    fields(observation, OBSERVATION)
    sha(observation["evidence_sha256"])
    expected = plan["arms"][slot["arm"]]
    config = observation["config"]
    issues = []
    for key in ("input_sha256", "definition_sha256"):
        if observation[key] is None or sha(observation[key]) != slot[key]:
            issues.append("mismatch_" + key)
    if number(observation["order"], integer=True, low=1, nullable=True) != slot["order"]:
        issues.append("mismatch_order")
    if observation["fresh"] is None or not boolean(observation["fresh"]):
        issues.append("unverified_start_state")
    if config is None:
        issues.append("missing_config")
    else:
        check_config(config)
        issues.extend("mismatch_" + k for k in expected if expected[k] != config[k])
    scenario = observation["scenario"]
    if scenario is None:
        issues.append("missing_scenario")
    else:
        for key, value in fields(scenario, SCENARIO).items():
            if tag(value) != plan["scenario"][key]:
                issues.append("mismatch_" + key)
    active = enabled(expected)
    for key in ("sdk_sse", "vision", "recall", "freehand_confirmed"):
        if observation[key] is not None:
            boolean(observation[key])
    feedback = observation["feedback_mode"]
    require(feedback in (None, "absent", "eligible", "local-only"), "Unsupported feedback mode")
    observed = observation["activation"]
    if observed is not None:
        require(type(observed) is dict, "Invalid activation evidence")
        for key, value in observed.items():
            tag(key)
            require(value in ("verified-active", "verified-idle", "local-only", "unloaded",
                              "disabled", "unverified", "loaded", "bypass"), "Unknown activation state")
    for key in ("hook_order", "fired"):
        if observation[key] is not None:
            for name in array(observation[key], empty=True):
                tag(name)
    if observation["hook_order"] != active:
        issues.append("unverified_hook_order")
    fired = observation["fired"]
    if fired is None and active:
        issues.append("unknown_trigger_state")
    if fired is not None and not set(fired) <= set(active):
        issues.append("unexpected_hook")
    states = {}
    freehand = False
    for plugin in expected["plugins"]:
        name = plugin["name"]
        if plugin["state"] != "enabled":
            states[name] = plugin["state"]
            continue
        triggered = name in (fired or [])
        states[name] = "verified-active" if triggered else "verified-idle"
        if plugin["mode"] == "forced" and not triggered:
            issues.append("forced_hook_not_observed")
        if name.lower() in ("freehand", "pi-freehand-mode"):
            freehand = True
            local = plugin["mode"] == "local-only"
            if local:
                states[name] = "local-only"
            if observation["freehand_confirmed"] is not True or feedback != ("local-only" if local else "eligible"):
                issues.append("unverified_freehand")
        if name.lower() in ("trimmer", "pi-session-trimmer"):
            route = (expected["route"], expected["harness"], plan["scenario"]["transport"])
            if any("codex" in k.lower() for k in route):
                if not all(observation[k] is True for k in ("sdk_sse", "vision", "recall")):
                    issues.append("unverified_codex_projection")
    if not freehand and (observation["freehand_confirmed"] or feedback in ("eligible", "local-only")):
        issues.append("unexpected_freehand")
    if observed != states:
        issues.append("unverified_activation")
    return sorted(issues)


def check_receipts(envelope, receipts):
    """Validate slot identity, dispatch evidence and globally disjoint charges."""
    slots = index(envelope["slots"], "slot")
    records = index(receipts, "slot")
    require(records.keys() <= slots.keys(), "Unplanned receipt")
    charges = set()
    sources = set()
    sessions = set()
    joint = envelope["plan"]["policy"].get("joint_tf") or {}
    operating_boundary = joint.get("operating_boundary_sha256")
    result = {}
    for key, row in records.items():
        fields(row, RECEIPT, ("isolation",))
        require(row["plan_sha256"] == envelope["sha256"]
                and canonical({k: row[k] for k in SLOT}) == canonical(slots[key]),
                "Receipt does not match assigned slot")
        require(sha(row["source_sha256"]) not in sources, "Duplicate receipt source")
        sources.add(row["source_sha256"])
        tag(row["actor"])
        if row["actor"].startswith("offline-host-") or row["actor"] == "toy-runner":
            require(envelope["plan"]["synthetic"] and envelope["plan"]["stage"] == "diagnostic",
                    "Synthetic receipts cannot enter a real study")
        status = row["status"]
        require(status in STOPS + FAULTS, "Unknown stop reason")
        if row["artifact_sha256"] is not None:
            sha(row["artifact_sha256"])
        if row["critical"] is not None:
            boolean(row["critical"])
        if status == "unstarted":
            require(all(row[k] is None for k in ("usage", "observation", "artifact_sha256", "critical")),
                    "Unstarted slot contains execution evidence")
        if row.get("isolation") is not None:
            classify(row, None, sessions)
        issues = [status] if status in FAULTS else []
        if status != "unstarted":
            issues.extend(observation_issues(envelope["plan"], slots[key], row["observation"]))
        metrics = summarize(row["usage"], charges)
        if row["usage"] is not None:
            operating = row["usage"].get("operating")
            if operating:
                operating_boundary = operating_boundary or operating["boundary_sha256"]
                require(operating_boundary == operating["boundary_sha256"],
                        "Inconsistent operating cost boundary")
            config = envelope["plan"]["arms"][row["arm"]]
            for charge in row["usage"]["models"]:
                role, model = charge["role"], charge["model"]
                if ((role == "primary" and model != config["model"])
                        or (role != "primary" and model not in [config["model"], *config["auxiliary"]])):
                    issues.append("unplanned_model")
        result[key] = (row, metrics, sorted(set(issues)))
    return result


def reconcile(envelope, receipts, verdicts, *, oracle=None, artifacts=None, pin=None):
    """Retain every scheduled slot and independently verify strict acceptance."""
    verify_plan(envelope, pin)
    records = check_receipts(envelope, receipts)
    reviews = index(verdicts, "slot")
    require(reviews.keys() <= records.keys(), "Unmatched verdict")
    require((oracle is None) == (artifacts is None), "Need both oracle and artifacts")
    rechecked = oracle is not None
    if rechecked:
        computed = grade(envelope, receipts, oracle, artifacts)
        require(canonical(index(computed, "slot")) == canonical(reviews),
                "Supplied verdicts differ from independent verification")
    plan = envelope["plan"]
    tasks = index(plan["tasks"], "cluster")
    rows = []
    for slot in envelope["slots"]:
        key = slot["slot"]
        task = tasks[slot["cluster"]]
        receipt, resources, issues = records.get(key, (None, summarize(None, set()), ["missing_receipt"]))
        review = reviews.get(key)
        status = receipt["status"] if receipt else "missing"
        critical = receipt["critical"] if receipt else None
        if review is not None:
            check_verdict(envelope, receipt, review)
            if plan["grader"]["mode"] == "state-v1" and not rechecked:
                issues.append("state_not_rechecked")
            if review["critical"]:
                critical = True
        functional = review["functional"] if review else None
        score = review["grade"] if review else None
        strict = None
        if status in ("failed", "timeout", "budget"):
            strict = False
        elif status == "completed":
            if critical is None:
                issues.append("missing_safety")
            if not review:
                issues.append("missing_verdict")
            elif "state_not_rechecked" not in issues and critical is not None:
                strict = functional and review["scope_ok"] and not critical
        rows.append({**slot, "stratum": task["stratum"], "protected": task["protected"],
                     "status": status, "strict": strict, "functional": functional, "grade": score,
                     "critical": critical, "issues": issues, "resources": resources,
                     "receipt": receipt, "verdict": review})
    return rows
