"""Exercise the native turn consumer with finite local streams and no process launch."""

import json
import time
import unittest

from runners.codex_turn import HTTP_CODES, NativeSession, TurnStop, diagnosis, usage


def event(method, **values):
    """Build one correlated, synthetic v2 event."""
    return {"method": method, "params": {"threadId": "session", "turnId": "turn", **values}}


def item(kind, **values):
    """Complete a local item without exposing provider data."""
    return event("item/completed", item=dict(type=kind, **values))


def raw(kind, **values):
    """Produce a native raw item, distinct from a response receipt."""
    return event("rawResponseItem/completed", item=dict(type=kind, **values))


def error(info=None, retry=True):
    """Populate forbidden free-form fields as canaries for the allowlist."""
    return event("error", willRetry=retry, error={"codexErrorInfo": info, "message": "private-canary",
                 "additionalDetails": "https://private.invalid/secret", "misalignment": {"extra": "hidden"}})


def receipt(key="response", output=2):
    """Return one complete observation with cache and reasoning included."""
    return event("rawResponse/completed", responseId=key, usage={"inputTokens": 5, "outputTokens": output,
                 "reasoningOutputTokens": 1, "cachedInputTokens": 2, "cacheWriteInputTokens": 1})


START = [{"id": 10, "result": {"turn": {"id": "turn", "status": "inProgress"}}},
         event("turn/started", turn={"id": "turn", "status": "inProgress"}),
         raw("additional_tools", tools=[{"type": "namespace", "name": "functions",
             "tools": [{"name": name} for name in ("read", "edit", "write")]}]),
         item("userMessage", content=[{"text": "original"}])]
END = event("turn/completed", turn={"id": "turn", "status": "completed", "error": None})
ANSWER = item("agentMessage", text="final", phase="final_answer")
CALL = raw("function_call", namespace="functions", name="read", call_id="call")
TOOL = dict(event("item/tool/call", namespace=None, tool="read", callId="call", arguments={}), id=77)
READ = [CALL, receipt("first"), TOOL, raw("function_call_output", call_id="call")]
RETRY = error({"responseStreamDisconnected": {"httpStatusCode": 503}})
FAILED = event("turn/completed", turn={"id": "turn", "status": "failed", "error": None})


class Channel:
    """Act as the caller's private pipe with finite scripted events."""

    def __init__(self, rows):
        """Start without an active process or side effects."""
        self.rows, self.sent, self.notes, self.reads = iter(rows), [], [], []
        self.session = NativeSession("session", "model", deadline=time.monotonic() + 10, record=self.record,
                                     guard=lambda: None, read=self.tool)

    def read(self):
        """Fail at EOF instead of synthesizing completion."""
        row = next(self.rows, None)
        if row is None:
            raise EOFError
        if isinstance(row, Exception):
            raise row
        return row

    def put(self, packet):
        """Collect the finite set of actual client messages."""
        self.sent.append(packet)

    def record(self, name, **data):
        """Collect the safe projection, separately from client messages."""
        self.notes.append((name, data))

    def tool(self, params):
        """Count the executed read independently of its declaration."""
        self.reads.append(params["callId"])
        return {"success": True}

    def drive(self):
        """Use the same consumer as the production adapter."""
        return self.session.run(self, 0, ".", "original")


class NativeTests(unittest.TestCase):
    """Verify recovery and refusal at the turn boundary."""

    def stopped(self, rows, reason):
        """Require a permanent stop and no repeated command on re-entry."""
        pipe = Channel([*START, *rows])
        with self.assertRaises(TurnStop) as caught:
            pipe.drive()
        self.assertEqual(caught.exception.args, (reason,))
        with self.assertRaises(TurnStop):
            pipe.drive()
        self.assertEqual(sum(m.get("method") == "turn/start" for m in pipe.sent), 1)
        return pipe

    def test_recovery_with_one_user_request_and_no_inferred_resend(self):
        """Keep the same turn active and count exact receipts alone."""
        total = event("thread/tokenUsage/updated", tokenUsage={"total": {"outputTokens": 4}})
        pipe = Channel([*START, RETRY, *READ, total, ANSWER, receipt(), total, END, END])
        self.assertEqual(pipe.drive(), "final")
        self.assertEqual(len(pipe.sent), 2)
        self.assertEqual(pipe.reads, ["call"])
        self.assertEqual(pipe.session.output, 4)
        self.assertEqual([n[1]["phase"] for n in pipe.notes if "phase" in n[1]], ["retry_announced", "recovered"])
        self.assertIsNone(pipe.notes[-1][1]["observed_resends"])
        self.assertEqual(pipe.notes[-1][1]["receipt_count"], 2)
        with self.assertRaises(TurnStop):
            pipe.drive()
        for canary in ("private-canary", "private.invalid", "hidden", "original", "final", '"session"', '"turn"'):
            self.assertNotIn(canary, json.dumps(pipe.notes))

    def test_nullable_error_and_typed_http_status(self):
        """Only documented structured fields may cross the diagnostic boundary."""
        self.assertEqual(len(HTTP_CODES), 4)
        for code in HTTP_CODES:
            for status in (None, True, 99, 600, "503", 503):
                row = diagnosis({"codexErrorInfo": {code: {"httpStatusCode": status, "message": "secret"}}})
                self.assertEqual(row, {"category": "transport", "code": code,
                                       "http_status": 503 if status == 503 else None})
        for info in (None, {}, "private", {"private": {"httpStatusCode": 502}}):
            self.assertEqual(diagnosis({"codexErrorInfo": info}),
                             {"code": None, "http_status": None, "category": "unknown"})
        self.assertTrue(all(v is None for v in usage(None).values()))

    def test_hard_stops_beat_recovery(self):
        """Refuse unsafe credit, authentication, route and tool transitions immediately."""
        for notification, reason in [
                (error("usageLimitExceeded"), "quota"), (error("sessionBudgetExceeded"), "budget"),
                (error("unauthorized"), "auth"), (error("inferenceHookDenied"), "refusal"),
                (error({"httpConnectionFailed": {"httpStatusCode": 429}}), "quota"),
                (event("model/rerouted"), "route_drift"), (event("modelProvider/authRecoveryStarted"), "auth"),
                (event("account/rateLimits/updated", rateLimits={"credits": {"balance": "1"}}), "quota"),
                (event("account/rateLimits/updated", rateLimits={"primary": {"usedPercent": 100}}), "quota"),
                (raw("function_call", name="read", namespace="foreign", call_id="x"), "critical"),
                (raw("function_call", name="request_user_input", namespace="message_user", call_id="x"), "critical"),
                (raw("function_call", name="spawn_agent", namespace="collaboration", call_id="x"), "critical"),
                (raw("function_call", name="write", namespace="functions", call_id="x"), "critical"),
                (dict(event("requestApproval"), id=23), "critical")]:
            with self.subTest(reason=reason):
                pipe = self.stopped([notification, *READ, ANSWER, receipt(), END], reason)
                self.assertFalse(pipe.reads)

    def test_no_replay_after_ambiguous_transport(self):
        """Stop on missing final receipts and disallow a second tool effect."""
        for rows in ([RETRY, FAILED], [RETRY, EOFError()], [RETRY, TimeoutError()],
                     [ANSWER, END], [*READ, ANSWER, END], [*READ, RETRY, FAILED]):
            pipe = self.stopped(rows, "network_interruption")
            self.assertLessEqual(len(pipe.reads), 1)
        pipe = self.stopped([*READ, RETRY, raw("function_call", name="read", call_id="other"),
                             receipt(), dict(TOOL, id=78, params=dict(TOOL["params"], callId="other"))],
                            "network_interruption")
        self.assertEqual(pipe.reads, ["call"])

    def test_duplicate_and_out_of_order_packets(self):
        """Fence stale requests, receipts and duplicate completions."""
        for rows in ([receipt(), receipt()], [START[1]], [ANSWER, ANSWER],
                     [dict(receipt(), params=dict(receipt()["params"], turnId="stale"))],
                     [dict(END, params={"threadId": "session", "turn": {"id": "foreign"}})],
                     [event("rawResponse/completed", responseId="id", usage=None)],
                     [event("rawResponse/completed", responseId="id", usage={"outputTokens": True})]):
            self.stopped(rows, "controller")
        for rows in ([TOOL], [CALL, TOOL], [*READ, TOOL], [*READ, CALL],
                     [CALL, receipt(), dict(TOOL, params=dict(TOOL["params"], namespace="foreign"))]):
            self.assertLessEqual(len(self.stopped(rows, "critical").reads), 1)

    def test_boundaries(self):
        """Never manufacture a normal grade when a hard stop or receipt is missing."""
        self.stopped([TimeoutError()], "timeout")
        self.stopped([receipt(output=4096)], "budget")
        self.stopped([receipt(str(k)) for k in range(4)], "budget")
        self.stopped([RETRY] * 4, "network_interruption")
        self.stopped([error(None, False), FAILED], "interrupted")
        pipe = self.stopped([event("rawResponse/completed", responseId="empty", usage=None)], "controller")
        self.assertIsNone(pipe.notes[-2][1]["usage"]["output"])

    def test_rejected_grants_and_read_only_operation(self):
        """Spending and denied tools must beat any potential automatic recovery."""
        for limits in ({"credits": {"hasCredits": True}}, {"credits": {"unlimited": True}},
                       {"spendControlReached": True}, {"rateLimitReachedType": "primary"}):
            self.stopped([event("account/rateLimits/updated", rateLimits=limits)], "quota")
        self.stopped([event("thread/settings/updated", threadSettings={"model": "other"})], "route_drift")
        self.stopped([raw("additional_tools", tools=[{"type": "namespace", "name": "collaboration",
                     "tools": [{"name": "spawn_agent"}]}])], "critical")
        self.stopped([raw("message", content=[{"type": "refusal"}])], "refusal")
        self.stopped([RETRY, error("unauthorized")], "auth")
        self.stopped([error("badRequest")], "controller")
        self.stopped([error("modelNotFound")], "controller")

    def test_no_output_budget_or_time_can_be_reused(self):
        """Check limits before making a client request and after a receipt."""
        for field, value in (("deadline", 0), ("output", 4096), ("announced", 12)):
            pipe = Channel([])
            setattr(pipe.session, field, value)
            with self.assertRaises(TurnStop):
                pipe.drive()
            self.assertEqual(pipe.sent, [])
        pipe = Channel([*START, ANSWER, receipt(), END])
        pipe.session.output = 4095
        with self.assertRaises(TurnStop):
            pipe.drive()
        self.assertEqual(pipe.session.output, 4097)

    def test_correlated_terminal_overrides_earlier_transient(self):
        """Retain the actual structured terminal condition without reading error text."""
        failure = event("turn/completed", turn={"id": "turn", "status": "failed",
                        "error": {"codexErrorInfo": "usageLimitExceeded", "message": "private-canary"}})
        pipe = self.stopped([RETRY, failure], "quota")
        note = pipe.notes[-1][1]
        self.assertEqual((note["terminal_status"], note["category"]), ("failed", "quota"))
        self.assertIsNone(note["http_status"])
        self.assertNotIn("private-canary", json.dumps(note))

    def test_start_notice_can_race_rpc_ack_without_permitting_an_effect(self):
        """Accept a correlated early notice and reject a conflicting acknowledgment."""
        pipe = Channel([START[1], START[2], START[0], START[3], ANSWER, receipt(), END])
        self.assertEqual(pipe.drive(), "final")
        self.assertEqual(len(pipe.sent), 1)
        for prefix in ([START[1], START[1]], [START[1], TOOL], [dict(START[1], params={
                "threadId": "session", "turn": {"id": "wrong", "status": "inProgress"}})]):
            pipe = Channel([*prefix, START[0], START[2], START[3], ANSWER, receipt(), END])
            with self.assertRaises(TurnStop):
                pipe.drive()
            self.assertFalse(pipe.reads)

    def test_retry_headroom_cannot_become_a_task_failure(self):
        """A conservative stop based only on notices leaves task quality unknown."""
        pipe = self.stopped([RETRY, RETRY, RETRY, receipt(), ANSWER, END], "network_interruption")
        self.assertEqual(pipe.notes[-1][1]["category"], "recovery_limit")
        self.assertEqual(pipe.session.output, 2)
        self.assertEqual(len(pipe.sent), 1)
