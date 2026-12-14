"""Isolated public synthetic calibration with a deliberately unpriced observation."""

import json

from harness_score.core import digest
from harness_score.fixtures import fixture
from harness_score.grader import grade
from harness_score.report import score
from harness_score.study import freeze
from harness_score.usage import total


def calibration():
    """Keep an upstream subtotal separate from quality and strict local cost coverage."""
    envelope, receipts, oracle, states, _ = fixture("context", 31)
    plan = envelope["plan"]
    plan["study"] = "synthetic-reference-calibration"
    plan["policy"]["primary"] = "estimate_usd"
    plan["policy"]["axes"] = {"quality": "max", "estimate_usd": "min"}
    envelope = freeze(plan)
    reference = [r for r in receipts if r["arm"] == plan["base"]]
    upstream = [None] + [0.02] * (len(reference) - 1)
    for row, slot in zip(receipts, envelope["slots"], strict=True):
        row.update(slot, plan_sha256=envelope["sha256"], source_sha256=digest(["reference", slot]))
        row["observation"]["evidence_sha256"] = digest([slot, row["observation"]["config"]])
    missing = reference[0]["usage"]
    for model in missing["models"]:
        model["estimate_usd"] = None
    missing["source_sha256"] = digest(missing["models"])
    verdicts = grade(envelope, receipts, oracle, states)
    analysis = score(envelope, receipts, verdicts, oracle=oracle, artifacts=states)["analysis"]
    base = analysis["arms"][plan["base"]]
    cost = base["resources"]["estimate_usd"]
    return {
        "scope": "synthetic reference only", "reference_rows": base["planned"],
        "independent_acceptances": base["accepted"], "quality": base["point"]["quality"],
        "priced_rows": cost["known"], "local_complete_estimate_usd": cost["total"],
        "local_observed_subtotal_usd": cost["observed_subtotal"],
        "upstream_reference_subtotal_usd": total(v for v in upstream if v is not None),
        "local_index": analysis["ratios"]["long"]["index:estimate_usd"],
        "outcome_frontier": analysis["frontier"]["members"],
    }


if __name__ == "__main__":
    print(json.dumps(calibration(), sort_keys=True))
