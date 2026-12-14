"""Verify dispatch precision, clock evidence and disjoint transition windows."""

import unittest

from harness_score.core import Invalid
from runners.dispatch_order import check_creation

CREATED = ("worker_created", "dispatch_created", "dispatched", "task_created")
LIVE = {**dict.fromkeys(CREATED, "2026-12-12 11:35:51"),
        "worker_updated": "2026-12-12T11:35:51.366Z",
        "completed": "2026-12-12T11:33:54.173Z", "revoked": "2026-12-12T11:33:54.173Z"}


class DispatchOrderTests(unittest.TestCase):
    """Exercise chronology independently of any identity, login or launch."""

    def test_live_shape(self):
        """A UTC update covers only the exact shared second on a separately authenticated worker."""
        self.assertEqual(check_creation(**LIVE), "matched_utc_second")
        for name in CREATED:
            self.assertEqual(check_creation(**dict(LIVE, **{name: "2026-12-12T19:35:51+08:00"})),
                             "matched_utc_second")

    def test_offsets_are_instants(self):
        """An explicit offset can cross a date boundary without changing the instant."""
        stamps = dict.fromkeys(CREATED, "2026-12-13T00:00:01.000+08:00")
        stamps.update(dispatched="2026-12-12T16:00:01Z", worker_updated="2026-12-12T16:00:01.000Z",
                      completed="2026-12-12T15:59:59.900Z", revoked="2026-12-12T08:00:00.999-08:00")
        self.assertEqual(check_creation(**stamps), "explicit_instants")
        with self.assertRaises(Invalid):
            check_creation(**dict(stamps, revoked="2026-12-12T08:00:01.000-08:00"))

    def test_incomplete_or_later_anchor(self):
        """No missing, stale, differently localized or imprecise creation field can qualify."""
        for name in LIVE:
            with self.subTest(name=name), self.assertRaises(Invalid):
                check_creation(**dict(LIVE, **{name: None}))
        for name in CREATED:
            for bad in ("2026-12-12 11:35:50", "2026-12-12 11:35:52", "2026-12-12T11:35:51+02:00",
                        "2026-12-12T11:35:51.001", "2026-12-12T11:35:51.111Z"):
                with self.subTest(name=name, value=bad), self.assertRaises(Invalid):
                    check_creation(**dict(LIVE, **{name: bad}))
        for bad in ("2026-12-12 11:35:51", "2026-12-12T11:35:52.000Z", "2026-12-12T11:38:38.357Z",
                    "2026-12-12T11:35:51-00:00", "2026-12-12T19:35:51+08:00", "2026-12-12T11:35:51.1234567Z"):
            with self.subTest(bad=bad), self.assertRaises(Invalid):
                check_creation(**dict(LIVE, worker_updated=bad))

    def test_full_window_after_both_transitions(self):
        """Reject same-second overlap even if the worker update was later within that second."""
        for end in ("2026-12-12T11:35:51.001Z", "2026-12-12T11:35:51Z", "2026-12-12T11:35:52Z",
                    "2026-12-12 11:34:50", "2026-12-12T11:34:50+00:60"):
            with self.subTest(end=end), self.assertRaises(Invalid):
                check_creation(**dict(LIVE, revoked=end))
        with self.assertRaises(Invalid):
            check_creation(**dict(LIVE, completed="2026-12-12T11:35:51Z"))
        with self.assertRaises(Invalid):
            check_creation(**dict(LIVE, task_completed="2026-12-12T11:35:51.012Z"))
        with self.assertRaises(Invalid):
            check_creation(**dict(LIVE, revoked="2026-12-12T11:32:51Z"))
        self.assertEqual(check_creation(**dict(LIVE, revoked="2026-12-12T11:35:50.999Z")), "matched_utc_second")
