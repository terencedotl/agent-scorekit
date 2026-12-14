"""Compare supervised dispatch timestamps without assuming a local timezone."""

import re
from datetime import datetime, timedelta, timezone

from harness_score.core import Invalid, require

STAMP = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2})"
                   r"(?:\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?")


def _window(value, anchor=None):
    """Return a half-open UTC precision interval and whether a UTC anchor was necessary."""
    match = STAMP.fullmatch(value) if type(value) is str else None
    require(match and match[3] != "-00:00", "Invalid timestamp")
    if not match[3]:
        require(anchor and not match[2] and value.replace(" ", "T") == anchor.strftime("%Y-%m-%dT%H:%M:%S"),
                "Unanchored creation second")
        start = anchor.replace(microsecond=0)
    else:
        start = datetime.fromisoformat(value).astimezone(timezone.utc)
    quantum = timedelta(microseconds=10 ** (6 - len(match[2] or "")))
    return start, start + quantum, not match[3]


def check_creation(*, worker_created, dispatch_created, dispatched, task_created,
                   worker_updated, completed, revoked, task_completed=None):
    """Require a single creation interval strictly after all prior lifecycle transitions.

    Args:
        worker_created: Creation stamp of the authenticated live worker.
        dispatch_created: Creation stamp of the matching dispatch.
        dispatched: Dispatch start stamp from the same dispatch.
        task_created: Creation stamp of the directly assigned task.
        worker_updated: Live update for this worker, with explicit UTC for offset-free stamps.
        completed: Prior dispatch completion with an explicit offset.
        revoked: Prior capability revocation with an explicit offset.
        task_completed: Prior task completion when reported separately.

    Returns:
        The timing evidence class. The caller must independently verify ownership and succession.
    """
    try:
        anchor = _window(worker_updated)
        stamps = [_window(value, anchor[0]) for value in (worker_created, dispatch_created, dispatched, task_created)]
        anchored = any(s[2] for s in stamps)
        require(not anchored or worker_updated.endswith(("Z", "+00:00")), "UTC anchor required")
        clocks = [*stamps, anchor]
        require(max(s[0] for s in clocks) < min(s[1] for s in clocks), "Conflicting creation evidence")
        end, revoke = _window(completed), _window(revoked)
        require(revoke[0] >= end[0], "Reversed revocation")
        cutoffs = [end[1], revoke[1]]
        if task_completed is not None:
            cutoffs.append(_window(task_completed)[1])
        require(min(s[0] for s in stamps) >= max(cutoffs), "Overlapping dispatch intervals")
        return "matched_utc_second" if anchored else "explicit_instants"
    except (ValueError, OverflowError) as exc:
        raise Invalid("Unverified dispatch chronology") from exc
