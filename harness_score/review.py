"""Receipt-bound isolation evidence and read-only post-cutoff review accounting."""

import hashlib
from collections import Counter
from pathlib import Path

from .core import LIMIT, array, boolean, digest, fields, number, parse, require, sha, tag, write
from .inference import PROTOCOL
from .usage import OPERATING, total

CHECKS = ("separate_workspace", "fresh_session", "inputs_only", "review_hidden", "no_intervention",
          "observer_parity")
EXPOSURES = ("metadata", "review_skill", "reference", "intervention", "shared_memory", "unplanned_observer")
STATES = ("clean_verified", "unknown", "contaminated")
COSTS = ("tokens", "usd", "active_seconds")


def pinned(path, expected):
    """Read one explicitly named, size-limited JSON document under its byte fingerprint."""
    require(Path(path).stat().st_size <= LIMIT, "Oversized review document")
    data = Path(path).read_bytes()
    require(hashlib.sha256(data).hexdigest() == sha(expected), "Review document digest mismatch")
    return parse(data.decode())


def study_costs(events, cutoff, ids, *, post):
    """Keep unique pre-seal grading and post-seal review charges outside the operation ledger."""
    if events is None:
        return {"events": None, **dict.fromkeys(COSTS)}
    for event in array(events):
        fields(event, ("id", "source_sha256", "at_ms", "role", *COSTS))
        key = digest(tag(event["id"]))
        require(key not in ids, "A study charge overlaps another charge")
        ids.add(key)
        sha(event["source_sha256"])
        at = number(event["at_ms"], integer=True)
        require((at > cutoff) == post and event["role"] == ("reviewer" if post else "grader"),
                "Charge belongs to another role or cutoff")
        for k in COSTS:
            number(event[k], integer=k == "tokens", nullable=True)
    return {"events": len(events), **{k: total(e[k] for e in events) for k in COSTS}}


def classify(receipt, cutoff, sessions):
    """Verify timing, identity, scope and consent without treating silence as isolation."""
    record = (receipt or {}).get("isolation")
    if record is None:
        return "unknown", ["no_contemporaneous_witness"]
    fields(record, ("slot", "plan_sha256", "source_sha256", "observation_sha256", "session_sha256",
                    "checked_ms", "started_ms", "settled_ms", "grant", "grant_ms", "checks", "exposures"))
    session = sha(record["session_sha256"])
    require(receipt["status"] != "unstarted" and record["slot"] == receipt["slot"]
            and record["plan_sha256"] == receipt["plan_sha256"]
            and record["source_sha256"] == receipt["source_sha256"]
            and sha(record["observation_sha256"]) == digest(receipt["observation"])
            and session not in sessions, "Unbound or reused isolation witness")
    sessions.add(session)
    checked, start, end = [number(record[k], integer=True) for k in ("checked_ms", "started_ms", "settled_ms")]
    require(start <= end and (cutoff is None or max(checked, end) <= cutoff), "Invalid seal chronology")
    exposed, missing = [], []
    if checked > start:
        missing.append("late_preflight")
    if cutoff is None:
        missing.append("missing_cutoff")
    for name, value in fields(record["checks"], CHECKS).items():
        if value is None:
            missing.append(name)
        elif not boolean(value):
            exposed.append(name)
    for event in array(record["exposures"], empty=True):
        fields(event, ("kind", "at_ms", "invoked", "source_sha256"))
        boolean(event["invoked"])
        sha(event["source_sha256"])
        at = number(event["at_ms"], integer=True)
        require(event["kind"] in EXPOSURES and (cutoff is None or at <= cutoff),
                "Exposure outside the sealed record")
        exposed.append(event["kind"])
    grant = record["grant"]
    require(grant in (None, "none", "fresh", "inherited"), "Unsupported grant evidence")
    consent = number(record["grant_ms"], integer=True, nullable=True)
    required = (receipt["observation"] or {}).get("freehand_confirmed")
    if grant == "inherited" or consent is not None and not checked <= consent <= start:
        exposed.append("inherited_or_late_grant")
    elif grant is None or (required and grant != "fresh") or (grant == "fresh" and consent is None):
        missing.append("unverified_grant")
    elif grant == "none":
        require(consent is None, "Inconsistent grant time")
    if not receipt["observation"] or receipt["observation"]["fresh"] is not True:
        missing.append("missing_observation")
    state = "contaminated" if exposed else "unknown" if missing else "clean_verified"
    return state, sorted(set(exposed + missing))


def isolation(rows, hashes, seal, pin):
    """Check the immutable cutoff and preserve all grades, pair IDs and resource measurements."""
    cutoff = None
    require((seal is None) == (pin is None), "Supply both seal and seal pin")
    if seal is not None:
        fields(seal, ("schema", "protocol", "plan_sha256", "audit_sha256", "cutoff_ms", "grading"))
        require(seal["schema"] == "study-seal/v1" and seal["protocol"] == PROTOCOL
                and sha(pin) == digest(seal) and seal["audit_sha256"] == hashes["audit"]
                and seal["plan_sha256"] == hashes["plan"], "Seal binding mismatch")
        cutoff = number(seal["cutoff_ms"], integer=True, low=1)
    sessions, ids = set(), set()
    counts = Counter()
    for row in rows:
        receipt = row["receipt"]
        usage = (receipt or {}).get("usage") or {}
        ids.update(digest(c["id"]) for c in usage.get("models", []))
        if usage.get("operating"):
            ids.add(digest(usage["operating"]["id"]))
        state, reasons = classify(receipt, cutoff, sessions)
        counts[state] += 1
        row["isolation"] = {"state": state, "reasons": reasons}
        if state == "contaminated":
            row["issues"].append("review_contamination")
    grading = study_costs(seal and seal["grading"], cutoff, ids, post=False)
    return {"protocol": PROTOCOL, "seal_sha256": pin, "cutoff_ms": cutoff, "grading": grading,
            "charge_fingerprints": sorted(ids) if seal else None,
            "counts": {k: counts[k] for k in STATES}, "complete": counts["clean_verified"] == len(rows)}


def snapshot(result):
    """Reduce a sealed report to aggregate evidence for a separate, unprivileged reviewer."""
    rows, analysis = result["attempts"], result["analysis"]
    return {"schema": "review-snapshot/v1", "report_sha256": digest(result), "hashes": result["hashes"],
            "isolation": result["isolation"], "scheduled": len(rows),
            "measurement": {k: total(r["resources"][k] for r in rows) for k in ("tokens", OPERATING)},
            "comparisons": {name: {"counts": v["counts"]["strict"], "clean_pairs": v["clean_pairs"],
                                    "quality_pp": analysis["effects"][name]["quality_pp"],
                                    "decision": v["decision"]} for name, v in analysis["comparisons"].items()},
            "observed": analysis["frontier"]["members"],
            "eligible": (analysis["frontier"]["eligible"] or {}).get("members"),
            "joint_tf": analysis.get("combination", {}).get("joint_tf")}


def review(path, expected, directory, events=None, event_pin=None):
    """Verify a pinned aggregate snapshot and account for separate reviewer work without a target."""
    data = pinned(path, expected)
    fields(data, ("schema", "report_sha256", "hashes", "isolation", "scheduled", "measurement",
                  "comparisons", "observed", "eligible", "joint_tf"))
    witness = data["isolation"]
    fields(witness, ("protocol", "seal_sha256", "cutoff_ms", "grading", "charge_fingerprints",
                     "counts", "complete"))
    for key in ("tokens", OPERATING):
        number(data["measurement"][key], integer=key == "tokens", nullable=True)
    ids = [sha(v) for v in array(witness["charge_fingerprints"], empty=True)]
    require(len(ids) == len(set(ids)), "Duplicate sealed charge")
    require(data["schema"] == "review-snapshot/v1" and witness["protocol"] == PROTOCOL
            and sha(witness["seal_sha256"]) and sha(data["report_sha256"]), "Unsealed review input")
    cutoff = number(witness["cutoff_ms"], integer=True, low=1)
    counts = fields(witness["counts"], STATES)
    require(sum(number(n, integer=True) for n in counts.values()) == number(data["scheduled"], integer=True, low=1)
            and boolean(witness["complete"]) == (counts["clean_verified"] == data["scheduled"]),
            "Inconsistent isolation coverage")
    require((events is None) == (event_pin is None), "Supply both reviewer events and their pin")
    charges = None
    if events is not None:
        ledger = fields(pinned(events, event_pin), ("schema", "snapshot_sha256", "cutoff_ms", "events"))
        require(ledger["schema"] == "review-events/v1" and ledger["snapshot_sha256"] == expected
                and number(ledger["cutoff_ms"], integer=True) == cutoff, "Unbound reviewer events")
        charges = ledger["events"]
    cost = study_costs(charges, cutoff, set(ids), post=True)
    summary = {"protocol": PROTOCOL, "snapshot_sha256": expected, "events_sha256": event_pin,
               "cutoff_ms": cutoff, "isolation": counts, "measured": data["measurement"],
               "grading": witness["grading"], "reviewer": cost, "new_launches": 0,
               "new_target_messages": 0, "added_measured_tokens": 0, "added_operating_usd": 0,
               "launch_authorized": False}
    write(Path(directory) / "review.json", {**summary, "snapshot": data})
    return summary
