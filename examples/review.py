"""Generate an entirely synthetic sealed handoff with a separate post-cutoff invoice."""

import argparse
import hashlib
from pathlib import Path

from harness_score.core import digest, write
from harness_score.fixtures import fixture
from harness_score.grader import grade
from harness_score.report import fingerprints, save, score
from harness_score.review import CHECKS, PROTOCOL


def charge(role, at):
    """Create a unique example charge in a study-only account."""
    return {"role": role, "id": role + "-example", "at_ms": at, "source_sha256": digest([role, at]),
            "tokens": 80, "active_seconds": 9, "usd": 0.03}


def evidence():
    """Construct hypothetical per-receipt observations for offline isolation tests."""
    plan, receipts, oracle, artifacts, _ = fixture("pi", 101)
    for i, r in enumerate(receipts):
        start = 1000 + 50 * i
        grant = r["observation"]["freehand_confirmed"]
        r["isolation"] = {**{k: r[k] for k in ("slot", "plan_sha256", "source_sha256")},
                          "observation_sha256": digest(r["observation"]),
                          "session_sha256": digest(["dummy-session", i]), "checked_ms": start - 10,
                          "started_ms": start, "settled_ms": start + 40,
                          "grant": "fresh" if grant else "none", "grant_ms": start - 1 if grant else None,
                          "checks": dict.fromkeys(CHECKS, True), "exposures": []}
    return plan, receipts, oracle, artifacts


def handoff(plan, receipts, oracle, artifacts):
    """Independently check states and seal the hypothetical cutoff after all receipts."""
    verdicts = grade(plan, receipts, oracle, artifacts)
    hashes = fingerprints(plan, receipts, verdicts, oracle, artifacts)
    seal = {"schema": "study-seal/v1", "protocol": PROTOCOL, "audit_sha256": hashes["audit"],
            "plan_sha256": hashes["plan"], "cutoff_ms": 10000, "grading": [charge("grader", 9500)]}
    return verdicts, seal


def generate(out):
    """Write sealed inputs, aggregate snapshot and post-seal events to a new local directory."""
    plan, receipts, oracle, artifacts = evidence()
    verdicts, seal = handoff(plan, receipts, oracle, artifacts)
    for name, data in (("plan", plan), ("oracle", oracle), ("seal", seal)):
        write(out / (name + ".json"), data)
    for name, data in (("verdicts", verdicts), ("receipts", receipts), ("artifacts", artifacts)):
        write(out / (name + ".jsonl"), data, jsonl=True)
    result = score(plan, receipts, verdicts, oracle=oracle, artifacts=artifacts, seal=seal, seal_pin=digest(seal))
    save(out, result)
    pin = hashlib.sha256((out / "snapshot.json").read_bytes()).hexdigest()
    write(out / "events.json", {"schema": "review-events/v1", "snapshot_sha256": pin,
                                "cutoff_ms": seal["cutoff_ms"], "events": [charge("reviewer", 11000)]})
    return pin, hashlib.sha256((out / "events.json").read_bytes()).hexdigest()


def main():
    """Print the synthetic byte pins for a reproducible review command."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(*generate(parser.parse_args().directory))


if __name__ == "__main__":
    main()
