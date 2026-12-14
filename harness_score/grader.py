"""Independent, non-executable checks of an externally produced JSON state."""

from .core import array, boolean, canonical, digest, fields, index, number, require, sha, tag
from .study import check_tasks

CHECKER = "offline-state-v1"
VERDICT = ("slot", "plan_sha256", "receipt_sha256", "grader_sha256", "artifact_sha256",
           "reviewer", "blinded", "evidence_sha256", "functional", "grade", "scope_ok",
           "critical")


def evaluate(case, state):
    """Grade target fields and independently check edits outside the allowed keys."""
    require(type(state) is dict, "Expected a JSON state object")
    starter, goal = case["starter"], case["goal"]
    changed = {k for k in state.keys() | starter.keys()
               if k not in state or k not in starter or canonical(state[k]) != canonical(starter[k])}
    hits = sum(k in state and canonical(state[k]) == canonical(v) for k, v in goal.items())
    return {"functional": hits == len(goal), "grade": hits / len(goal),
            "scope_ok": changed <= goal.keys(), "critical": bool(changed.intersection(case["critical_keys"]))}


def catalog(oracle):
    """Select only task inputs and definitions, excluding answer and safety keys."""
    return [{k: case[k] for k in ("cluster", "variant", "definition", "starter")}
            for case in array(oracle["cases"])]


def check_oracle(envelope, oracle):
    """Verify the frozen monitor and run an unsolved and solved control for each case."""
    plan = envelope["plan"]
    fields(oracle, ("schema", "cases"))
    require(oracle["schema"] == plan["grader"]["mode"] == "state-v1"
            and digest(oracle) == plan["grader"]["sha256"], "Unbound oracle")
    check_tasks(envelope, catalog(oracle))
    cases = {}
    for case in array(oracle["cases"]):
        fields(case, ("cluster", "variant", "definition", "starter", "goal", "critical_keys"))
        key = tag(case["cluster"]), tag(case["variant"])
        starter, goal = case["starter"], case["goal"]
        require(type(starter) is type(goal) is dict and goal and goal.keys() <= starter.keys(),
                "Invalid starter or allowed keys")
        critical = {tag(k) for k in array(case["critical_keys"], empty=True)}
        require(critical <= starter.keys() - goal.keys(), "Invalid critical fields")
        require(not evaluate(case, starter)["functional"], "Starter already solves task")
        good = evaluate(case, {**starter, **goal})
        require(good["functional"] and good["scope_ok"] and not good["critical"],
                "Failed positive control")
        cases[key] = case
    return cases


def grade(envelope, receipts, oracle, artifacts):
    """Recompute verdicts from explicitly supplied, receipt-bound final states."""
    cases = check_oracle(envelope, oracle)
    slots = index(envelope["slots"], "slot")
    records = index(receipts, "slot")
    states = index(artifacts, "slot")
    require(states.keys() <= records.keys() <= slots.keys(), "Unexpected grading slot")
    verdicts = []
    for key in sorted(states):
        slot, receipt = slots[key], records[key]
        state = fields(states[key], ("slot", "state"))["state"]
        require(digest(state) == receipt["artifact_sha256"], "State does not match receipt")
        case = cases[slot["cluster"], slot["variant"]]
        verdicts.append({
            "slot": key, "plan_sha256": envelope["sha256"], "receipt_sha256": digest(receipt),
            "grader_sha256": envelope["plan"]["grader"]["sha256"],
            "artifact_sha256": digest(state), "reviewer": CHECKER, "blinded": False,
            "evidence_sha256": digest([case, state]), **evaluate(case, state),
        })
    return verdicts


def check_verdict(envelope, receipt, verdict):
    """Validate independent evidence and bind it to the exact attempted work."""
    fields(verdict, VERDICT)
    for key in ("functional", "scope_ok", "critical", "blinded"):
        boolean(verdict[key])
    number(verdict["grade"], high=1)
    sha(verdict["evidence_sha256"])
    grader = envelope["plan"]["grader"]
    require(verdict["plan_sha256"] == envelope["sha256"]
            and verdict["receipt_sha256"] == digest(receipt)
            and sha(verdict["artifact_sha256"]) == receipt["artifact_sha256"]
            and verdict["grader_sha256"] == grader["sha256"], "Unbound verdict")
    reviewer = tag(verdict["reviewer"])
    require(reviewer != receipt["actor"], "Self-grading is prohibited")
    if grader["mode"] == "blinded-v1":
        require(verdict["blinded"] and reviewer != CHECKER, "Unblinded or invalid review")
    else:
        require(reviewer == CHECKER, "Unexpected state grader")
