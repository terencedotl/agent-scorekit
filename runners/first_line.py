"""Verify FreeHand 0.2.2 read positions while retaining the sealed receipt checks."""

from harness_score.core import fields, require
from runners import read_feedback


def assess(*, actions, **session):
    """Recompute explicit first-line eligibility without altering source observations.

    Args:
        actions: Finalized tools with separate declared and effective field categories.
        **session: Grant, declaration order, notes, wire observations and receipts.

    Returns:
        The independent report, or unknown when an older range lacks a start category.
    """
    checks, positions = [], {}
    for action in actions:
        if action["tool"] != "read":
            checks.append(action)
            continue
        result = action["read"]
        declared, effective = result["declared"], result["effective"]
        for shape in ([declared] if effective is None else [declared, effective]):
            fields(shape, ("offset", "limit"))
            if shape["offset"] == "pagination":
                return dict(status="unobserved", reason="unknown_start", text_candidates=None,
                            delivered_copies=None, confirmed_notes=None)
            require(shape["offset"] in ("omitted", "null", "first", "later", "invalid"), "Unknown offset")
        start = declared["offset"]
        expected = "first" if start == "first" else "omitted"
        before = dict(declared, offset={"first": "omitted", "later": "pagination"}.get(start, start))
        after = None if effective is None else dict(
            effective, offset="omitted" if effective["offset"] == expected else "invalid")
        positions[action["id"]] = declared, effective
        checks.append(dict(action, read=dict(result, declared=before, effective=after)))
    report = read_feedback.assess(actions=checks, **session)
    for row in report["reads"]:
        row["declared"], row["effective"] = positions[row["call"]]
    return report
