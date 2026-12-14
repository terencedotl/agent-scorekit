"""Exercise pending reads, high-effort notifications and hard stops using finite local streams."""

from copy import deepcopy
import json
import unittest

from runners.codex_read import OrderedReadSession
from runners.codex_turn import TurnStop
from tests.test_codex_turn import ANSWER, END, RETRY, START, Channel, error, event, item, raw, receipt

ARGS = {"path": "synthetic.png"}
OPEN = {"method": "thread/started", "params": {"thread": {
    "id": "session", "ephemeral": True, "turns": [], "model": "model",
    "modelProvider": "openai", "reasoningEffort": "high"}}}
CONFIG = raw("configuration_update", reasoning={"effort": "high"})
CALL = raw("function_call", namespace="functions", name="read", call_id="call", arguments=json.dumps(ARGS))
BEGIN = event("item/started", item=dict(type="dynamicToolCall", id="call", namespace=None, tool="read",
                                        status="inProgress", arguments=ARGS))
TOOL = dict(event("item/tool/call", namespace=None, tool="read", callId="call", arguments=ARGS), id=77)
FIRST = receipt("first")
TAIL = [item("dynamicToolCall", id="call", namespace=None, tool="read", status="completed", success=True,
             arguments=ARGS), raw("function_call_output", call_id="call"), ANSWER, receipt(), END]


def channel(rows, *, expected=True):
    """Use the existing fake pipe and record the number of receipts at each actual effect."""
    pipe = Channel(deepcopy(rows))
    pipe.admitted = []

    def read(params):
        """Count observed completions at the instant a scoped read becomes possible."""
        pipe.admitted.append(pipe.session.receipts)
        return pipe.tool(params)

    pipe.session = OrderedReadSession("session", "model", deadline=pipe.session.deadline, guard=lambda: None,
                                      record=pipe.record, read=read, expect_high_update=expected)
    return pipe


def change(row, **changes):
    """Replace only the requested parameters in one synthetic notification."""
    return dict(row, params={**row["params"], **changes})


class ReadTests(unittest.TestCase):
    """Reconcile one dynamic call at a time under the inherited turn and usage limits."""

    def denied(self, rows, *, expected=True, effects=0):
        """Require a permanent fence, no additional tool effect and a safe denial label."""
        pipe = channel(rows, expected=expected)
        with self.assertRaises(TurnStop):
            pipe.drive()
        with self.assertRaises(TurnStop):
            pipe.drive()
        self.assertEqual(len(pipe.reads), effects)
        self.assertEqual(len(pipe.sent), effects + 1)
        detail = pipe.notes[-1][1]
        self.assertEqual(detail["phase"], "stopped")
        for marker in ("private-canary", "private.invalid", "synthetic.png", '"session"', "hidden-tool"):
            self.assertNotIn(marker, json.dumps(pipe.notes))
        return detail

    def test_streaming_and_complete_delivery(self):
        """The same native operation can precede its receipt or lifecycle notice."""
        for order in ((BEGIN, TOOL, FIRST), (FIRST, BEGIN, TOOL), (TOOL, BEGIN, FIRST), (TOOL, FIRST, BEGIN)):
            for ns in (None, "functions"):
                call = change(CALL, item={**CALL["params"]["item"], "namespace": ns})
                pipe = channel([*START, call, *order, *TAIL])
                self.assertEqual(pipe.drive(), "final")
                self.assertEqual(pipe.admitted, [1])
                self.assertEqual(pipe.session.output, 4)
                self.assertEqual(len(pipe.sent), 2)
                self.assertEqual(pipe.notes[-1][1]["receipt_count"], 2)

    def test_configuration_and_buffered_start(self):
        """Admit only an explicit high update in the verified initial context of the matching turn."""
        for opening in (START, [START[1], START[2], START[0], START[3]],
                        [START[1], START[2], START[3], CONFIG, START[0]]):
            notices = [{"method": k, "params": {}} for k in ("warning", "deprecationNotice")]
            rows = [OPEN, *notices, *opening, *([] if CONFIG in opening else [CONFIG]), ANSWER, receipt(), END]
            pipe = channel(rows)
            self.assertEqual(pipe.drive(), "final")
            self.assertFalse(pipe.reads)
            self.assertEqual(pipe.session.updates, 1)
        for rows in ([*START, CONFIG], [OPEN, CONFIG, *START], [OPEN, *START, CONFIG, CONFIG],
                     [OPEN, *START, receipt(), CONFIG], [OPEN, *START, change(CONFIG, turnId="stale")],
                     [OPEN, *START, change(CONFIG, threadId="stale")], [OPEN, *START, dict(CONFIG, id=9)],
                     [OPEN, *START, raw("configuration_update", reasoning={"effort": "low"})],
                     [OPEN, *START, raw("configuration_update", reasoning={"effort": "high", "extra": True})],
                     [OPEN, *START, raw("configuration_update", reasoning={"effort": "high"}, tools=[])]):
            self.denied(rows)
        self.denied([OPEN, *START, CONFIG], expected=False)

    def test_authorization_identity_and_order(self):
        """No early input, malformed declaration or mismatched lifecycle can authorize a read."""
        for part in ([TOOL], [CALL, TOOL, TOOL], [CALL, CALL], [CALL, change(TOOL, namespace="functions")],
                     [CALL, change(TOOL, callId="other")], [CALL, change(TOOL, threadId="other")],
                     [CALL, change(TOOL, turnId="other")], [CALL, change(TOOL, tool="write")],
                     [CALL, change(TOOL, arguments={"path": "other"})],
                     [CALL, change(BEGIN, item={**BEGIN["params"]["item"], "id": "wrong"})],
                     [CALL, BEGIN, BEGIN], [CALL, BEGIN, TOOL, change(FIRST, turnId="wrong")],
                     [raw("function_call", name="read", namespace="foreign", call_id="call", arguments="{}")],
                     [raw("function_call", name="read", call_id="call", arguments='{"path":"a","path":"a"}')],
                     [raw("function_call", name="hidden-tool", call_id="call", arguments="{}")]):
            self.denied([*START, *part, FIRST, *TAIL])
        for missing in range(len(START)):
            self.denied([*START[:missing], *START[missing + 1:], CALL, BEGIN, TOOL, FIRST, *TAIL])
        for duplicate in (CALL, TOOL, FIRST, change(BEGIN, item={**BEGIN["params"]["item"], "id": "new"})):
            self.denied([*START, CALL, BEGIN, TOOL, FIRST, duplicate, *TAIL], effects=1)

    def test_unverified_or_unsafe_waits(self):
        """Missing or partial evidence never advances the read, even on a terminal callback."""
        for tail in ([], [EOFError()], [TimeoutError()], [END], [RETRY, FIRST], [FIRST, FIRST],
                     [event("thread/tokenUsage/updated", tokenUsage={"total": {"outputTokens": 4}})]):
            detail = self.denied([*START, CALL, TOOL, *tail])
            self.assertNotEqual(detail["category"], "completed")
        for row, category in ((error("unauthorized"), "auth"), (error("usageLimitExceeded"), "quota"),
                              (event("model/rerouted"), "route_drift"), (receipt(output=4096), "budget"),
                              (event("account/rateLimits/updated", rateLimits={"credits": {"hasCredits": True}}), "quota"),
                              (event("rawResponse/completed", responseId="r", usage=None), "missing_usage")):
            self.assertEqual(self.denied([*START, CALL, BEGIN, TOOL, row, FIRST])["category"], category)
        self.denied([*START, CALL, BEGIN, TOOL, FIRST, *TAIL[:-2], END], effects=1)

    def test_distinct_early_denials(self):
        """Keep permission requests, unknown RPCs, declarations, lifecycle and transport separate."""
        for row, subcheck in ((dict(event("item/permissions/requestApproval"), id=16), "approval_request"),
                              (dict(event("unrecognized"), id=17), "unexpected_request"),
                              (raw("additional_tools", tools=[{"type": "namespace", "name": "foreign",
                                                              "tools": [{"name": "hidden-tool"}]}]), "tool_catalog"),
                              (raw("function_call", name="write"), "call_tool"),
                              (raw("function_call", name="read", namespace="foreign"), "call_namespace"),
                              (item("commandExecution"), "item_type"), (raw("other"), "raw_item_type")):
            detail = self.denied([*START, row])
            self.assertEqual(detail["subcheck"], subcheck)
            self.assertEqual(detail["stage"], "pre_receipt")
        pipe = channel([*START, RETRY, ANSWER, receipt(), END])
        self.assertEqual(pipe.drive(), "final")
        note = pipe.notes[1][1]
        self.assertEqual((note["phase"], note["http_status"], note["subcheck"]),
                         ("retry_announced", 503, "native_error"))
        self.assertIsNone(note["observed_resends"])
        self.assertEqual(pipe.notes[-1][1]["phase"], "recovered")

    def test_untrusted_notifications_and_pre_ack_requests(self):
        """Unknown notices, malformed data and privileged requests cannot use the buffer."""
        for unsupported in (event("unsupported"), event("unknown/notice"), event("hook/started"),
                            event("item/permissions/requestApproval"), event("item/tool/call")):
            self.denied([*START, unsupported, ANSWER, receipt(), END])
        for first in (dict(event("item/commandExecution/requestApproval"), id=22),
                      dict(event("item/fileChange/requestApproval"), id=23),
                      dict(event("untrusted"), id=24), TOOL):
            detail = self.denied([first, *START, ANSWER, receipt(), END])
            self.assertEqual(detail["stage"], "pre_ack")
        for attrs in ({"arguments": "{"}, {"arguments": "[]"}, {"arguments": '{"path":"x","secret":true}'},
                      {"arguments": None}, {"arguments": '{"path":null}'}, {"status": "failed"}):
            call = change(CALL, item={**CALL["params"]["item"], **attrs})
            self.denied([*START, call, BEGIN, TOOL, FIRST, *TAIL])
        for invalid in (None, False, "", [], {}):
            self.denied([*START, CALL, BEGIN, dict(TOOL, id=invalid), FIRST, *TAIL])

    def test_missing_receipt_and_typed_recovery(self):
        """No cumulative notification serves as a receipt, and errors cannot be replayed."""
        detail = self.denied([*START, CALL, BEGIN, TOOL,
                              event("thread/tokenUsage/updated", tokenUsage={"total": {"outputTokens": 42}})])
        self.assertEqual(detail["category"], "missing_receipt")
        self.assertEqual(detail["subcheck"], "missing_receipt")
        for packet in (RETRY, error(None, False)):
            pipe = channel([*START, CALL, BEGIN, TOOL, packet, FIRST, *TAIL])
            with self.assertRaises(TurnStop):
                pipe.drive()
            self.assertEqual(pipe.reads, [])
            self.assertEqual(len(pipe.sent), 1)
        pipe = channel([*START, RETRY, CALL, BEGIN, TOOL, FIRST, *TAIL])
        self.assertEqual(pipe.drive(), "final")
        self.assertEqual(pipe.admitted, [1])
        self.assertEqual(pipe.notes[-1][1]["phase"], "recovered")

    def test_late_duplicate_and_post_tool_evidence(self):
        """Require a fresh completion after the tool and exactly one terminal per start."""
        pipe = channel([*START, CALL, BEGIN, TOOL, FIRST, *TAIL, TOOL, END])
        self.assertEqual(pipe.drive(), "final")
        with self.assertRaises(TurnStop):
            pipe.drive()
        self.assertEqual(len(pipe.reads), 1)
        self.assertEqual(len(pipe.sent), 2)
        for final in (FIRST, change(receipt(), threadId="other"), change(receipt(), turnId="other")):
            self.denied([*START, CALL, BEGIN, TOOL, FIRST, *TAIL[:-2], final, END], effects=1)
        self.denied([*START, CALL, BEGIN, TOOL, FIRST, *TAIL[1:]], effects=1)
        self.denied([*START, CALL, BEGIN, TOOL, FIRST, TAIL[0], receipt(), TAIL[1], ANSWER, END], effects=1)
