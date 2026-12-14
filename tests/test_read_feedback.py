"""Check the redacted read and receipt contract with synthetic digests."""

import unittest

from harness_score.core import Invalid, digest
from runners.read_feedback import assess


MODEL = "fixture-model"
TARGET = "openai-codex/" + MODEL
READY = {"modes": [{"source": "flag", "action": "on", "feedback": "eligible", "target": TARGET}],
         "bound_once": True, "flag": "feedback:" + TARGET, "loaded": ["F"], "transport": "sse"}
ONE, TWO = digest("first"), digest("second")
NOTE = {"call": TWO, "provider": digest(TWO), "copy": digest("full + note")}


def action(key, paged=False):
    """Declare a read without logging its argument values or file name."""
    data = dict(nested=False, success=True, timed=True, plain=True, structured=True, whole=True,
                declared=dict(offset="null", limit="pagination" if paged else "null"),
                effective=dict(offset="omitted", limit="pagination" if paged else "omitted"),
                eligible=not paged, exclusion="declared_range" if paged else None)
    return {"tool": "read", "id": key, "provider_id": digest(key), "read": data, "error": False}


def fixture(last_page=False):
    """Prepare a two-read batch with reversed completion order and two subsequent projections."""
    notes = [] if last_page else [NOTE]
    batch = dict(order=[ONE, TWO], last=TWO, last_whole=ONE if last_page else TWO,
                 candidate=None if last_page else TWO, exchange=1)
    run = dict(shortened=True, prepared=len(notes), payloadNotes=2 * len(notes), feedback="eligible")
    wires, receipts = [], []
    for i in range(3):
        copies = notes if i else []
        body = digest(i)
        wires.append(dict(body_sha256=body, wire_sha256=digest(body), notes=copies, prepared_notes=copies,
                          serialized_copies=len(copies), shortened=True, byte_count=12, retry=0))
        receipts.append(dict(status="completed", body_sha256=body, wire_sha256=digest(body),
                             response_sha256=digest(["r", i]), attempt=i+1,
                             http=200, bytes_sent=12, backend_model=MODEL))
    return dict(model=MODEL, ready=READY, actions=[action(TWO, last_page), action(ONE)],
                batches=[batch], run=run, meters=notes, wires=wires, receipts=receipts)


class FeedbackTests(unittest.TestCase):
    """Recompute the observer independently from each flag and receipt."""

    def test_last_declared_only(self):
        """A true final page has no candidate despite a previous qualifying read."""
        report = assess(**fixture(True))
        self.assertEqual(report["status"], "no_opportunity")
        self.assertEqual(report["batches"][0]["last_whole"], ONE)
        self.assertIsNone(report["batches"][0]["candidate"])
        self.assertEqual([r["call"] for r in report["reads"]], [ONE, TWO])

    def test_one_preparation_two_distinct_receipts(self):
        """A projected copy can occur again on later requests without a new preparation."""
        report = assess(**fixture())
        self.assertEqual(report["status"], "delivered")
        self.assertEqual((report["prepared"], report["serialized_copies"], report["delivered_copies"]), (1, 2, 2))
        self.assertEqual(report["confirmed_notes"], 1)

    def test_removed_copy_and_absent_receipts(self):
        """Do not promote hook-only evidence or infer acceptance from missing data."""
        data = fixture()
        for wire in data["wires"]:
            wire.update(notes=[], serialized_copies=0)
        self.assertEqual(assess(**data)["status"], "prepared_only")
        data = fixture()
        data["receipts"][1:] = [None, None]
        report = assess(**data)
        self.assertEqual(report["status"], "serialized_only")
        self.assertIsNone(report["delivered_copies"])
        data["ready"] = dict(READY, flag="on")
        self.assertEqual(assess(**data)["status"], "inactive")

    def test_reject_stale_or_inconsistent_evidence(self):
        """No wrong call, wrong response or stale flag is eligible."""
        for field, value in (("attempt", 1), ("body_sha256", digest(0)), ("wire_sha256", digest(0)),
                             ("response_sha256", digest(["r", 0])),
                             ("backend_model", "other"), ("bytes_sent", 1)):
            data = fixture()
            data["receipts"][1][field] = value
            with self.assertRaises(Invalid):
                assess(**data)
        data = fixture()
        data["actions"][0]["read"]["effective"]["offset"] = "pagination"
        with self.assertRaises(Invalid):
            assess(**data)
        data = fixture()
        data["wires"][1]["notes"] = [dict(NOTE, call=ONE)]
        with self.assertRaises(Invalid):
            assess(**data)
        data = fixture(True)
        data["meters"] = [dict(NOTE, call=ONE, provider=digest(ONE))]
        data["run"]["prepared"] = 1
        self.assertEqual(assess(**data)["status"], "inconsistent")
