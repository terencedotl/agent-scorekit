"""Check versioned first-line observation without changing sealed read evidence."""

import copy
import unittest

from harness_score.core import Invalid
from runners.first_line import assess
from tests.test_read_feedback import fixture


class FirstLineTests(unittest.TestCase):
    """Verify candidate, removal and missing historical distinctions independently."""

    def test_numeric_first(self):
        """Validate matching first lines and return the original unmodified evidence."""
        data = fixture()
        for action in data["actions"]:
            action["read"]["declared"]["offset"] = "first"
            action["read"]["effective"]["offset"] = "first"
        before = copy.deepcopy(data)
        verdict = assess(**data)
        self.assertEqual(data, before)
        self.assertEqual(verdict["status"], "delivered")
        self.assertEqual(verdict["reads"][0]["declared"]["offset"], "first")
        data["receipts"] = [None] * 3
        self.assertIsNone(assess(**data)["delivered_copies"])
        for wire in data["wires"]:
            wire.update(notes=[], serialized_copies=0)
        self.assertEqual(assess(**data)["status"], "prepared_only")

    def test_no_reclassification(self):
        """An explicit range without first-line evidence must stay unknown."""
        for key in ("declared", "effective"):
            data = fixture()
            data["actions"][0]["read"][key]["offset"] = "pagination"
            verdict = assess(**data)
            self.assertEqual(verdict["status"], "unobserved")
            self.assertIsNone(verdict["text_candidates"])
            self.assertIsNone(verdict["delivered_copies"])

    def test_false_eligibility_rejected(self):
        """Neither a rewrite nor a full-length result can validate an optimistic flag."""
        for declared, effective in (("first", "omitted"), ("null", "first"), ("invalid", "first"),
                                    ("later", "first"), ("first", "later"), ("later", "later")):
            data = fixture()
            observation = data["actions"][0]["read"]
            observation["declared"]["offset"] = declared
            observation["effective"]["offset"] = effective
            with self.assertRaises(Invalid):
                assess(**data)
