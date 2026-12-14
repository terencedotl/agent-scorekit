# Verifying a supervised handoff

Use `runners.dispatch_order.check_creation` only after authenticating a direct handoff. The caller must verify the coordinator, operator, task, run, workspace, current worker and terminal ownership. Require both handoff links, the complete preceding owner list, prior completion and capability revocation. A worker update by itself establishes none of those facts.

The four creation observations come from the worker, dispatch, dispatch start and task. An explicit offset identifies an instant. Compare these instants in UTC and retain the precision of each timestamp. A creation field without an offset must have whole-second precision and match the UTC calendar second of the live worker update on that same dispatch. Never attach a default timezone to such a field. A changed or settled worker update cannot stand in for its live creation evidence.

All observations must agree within their stated precision. The entire creation window must follow both prior completion and revocation, including the separately recorded task completion when present. An absent anchor, conflicting instant, reversed revocation or overlapping precision window stops admission. Timing evidence cannot confer launch authority.

Run `python3.12 -B -m unittest tests.test_dispatch_order` for the local timestamp checks.
