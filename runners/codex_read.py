"""Correlate read-only Codex tool notifications with the actual completion of their stream."""

from types import SimpleNamespace

from harness_score.core import fields, number, parse, require
from runners.codex_turn import EVENT_STOP, NativeSession


HIGH = {"type": "configuration_update", "reasoning": {"effort": "high"}}
APPROVAL = {"item/permissions/requestApproval", "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval", "applyPatchApproval", "execCommandApproval"}
NOTICES = {"warning", "deprecationNotice", "configWarning"}
RAW = "rawResponseItem/completed"
CALL = "item/tool/call"
RECEIPT = "rawResponse/completed"
NOTIFICATIONS = NOTICES | {RAW, CALL, RECEIPT, "thread/started", "thread/settings/updated",
                           "thread/status/changed", "turn/started", "turn/completed", "item/started",
                           "item/completed", "account/rateLimits/updated", "thread/tokenUsage/updated",
                           "modelProvider/authRecoveryStarted", "modelProvider/authRecoveryCompleted",
                           "model/rerouted", "error", "item/agentMessage/delta", "item/plan/delta",
                           "item/reasoning/summaryPartAdded", "item/reasoning/summaryTextDelta",
                           "item/reasoning/textDelta"}


class OrderedReadSession(NativeSession):
    """Supervise a read-only session with one outstanding dynamic call and bounded diagnostics.

    The caller must separately authorize each file and enforce the absolute pipe deadline.
    Set expect_high_update only for a verified built-in descriptor supporting effort updates.
    """

    def __init__(self, *args, expect_high_update=False, **kwargs):
        """Opt into the extended event projection without changing the sealed consumer."""
        super().__init__(*args, **kwargs)
        self.allow_update = expect_high_update is True and self.provider == "openai"
        self.verified_thread = False
        self.stage, self.subcheck = "pre_ack", "admission"
        emit = self.record

        def record(kind, **data):
            """Append only fixed category labels to status and error events."""
            if kind in ("product_status", "product_error"):
                data.update(stage=self.stage, subcheck=self.subcheck)
            emit(kind, **data)

        self.record = record

    def _events(self, pipe, text):
        """Leave all accounting, safety checks, receipts and actual effects with the parent."""
        self.updates = self.deferred = 0
        stream = self._ordered(pipe)
        return super()._events(SimpleNamespace(read=stream.__next__, put=pipe.put), text)

    def _reject(self, check):
        """Refuse an unauthorized action without disclosing the tool or its inputs."""
        self.subcheck = check
        self._stop("critical", "tool_denied")

    def _ordered(self, pipe):
        """Hold the original tool RPC until its lifecycle and same-turn receipt are verified."""
        waiting = declaration = early = None
        started = user = lifecycle = finished = False
        for _ in range(EVENT_STOP):
            self._check()
            self.stage = ("pre_ack" if not self.turn else "waiting" if waiting else "after_tool" if self.effect
                          else "after_receipt" if self.receipts else "pre_receipt")
            self.subcheck = "notification"
            if waiting and self.pending and self.retries != declaration[3]:
                self.subcheck = "interrupted_read"
                self._stop("network_interruption", "ambiguous_effect")
            if waiting and lifecycle and self.receipts == declaration[2] + 1:
                self.subcheck = "read_scope"
                yield waiting
                waiting = None
                continue
            if early and self.turn:
                row, early = early, None
            else:
                try:
                    row = pipe.read()
                except (TimeoutError, EOFError, OSError):
                    if waiting:
                        self.subcheck = "missing_lifecycle" if not lifecycle else "missing_receipt"
                        self._stop("network_interruption", "missing_receipt")
                    raise
            method = row.get("method")
            params = row.get("params", {})
            if method in APPROVAL:
                self._reject("approval_request")
            if "id" in row and method and method != CALL:
                self._reject("unexpected_request")
            if method is None and "id" in row:
                self.subcheck = "turn_ack"
            elif method not in NOTIFICATIONS:
                self.subcheck = "unknown_notification"
                self._stop("controller", "protocol")
            if method in ("thread/started", "thread/settings/updated"):
                self.subcheck = "thread_settings"
                yield row
                self.verified_thread = True
                continue
            if method == "turn/started":
                self.subcheck = "turn_start"
                started = True
            elif method == "error":
                self.subcheck = "native_error"
            elif method == "turn/completed":
                self.subcheck = "unresolved_read" if waiting else "terminal"
            elif method in NOTICES:
                self.subcheck = "host_notice"
            elif method == "account/rateLimits/updated":
                self.subcheck = "entitlement"
            elif method == RECEIPT:
                self.subcheck = "response_receipt"
                if declaration and self.receipts > declaration[2]:
                    self._stop("controller", "protocol")
            elif method == RAW:
                item = params["item"]
                kind = item["type"]
                self.subcheck = "raw_item_type"
                if kind == "configuration_update":
                    self.subcheck = "effort_update"
                    fields(row, ("method", "params"), ("emittedAtMs",))
                    fields(params, ("threadId", "turnId", "item"))
                    if "emittedAtMs" in row:
                        number(row["emittedAtMs"], integer=True)
                    require(self.allow_update and self.verified_thread and started and user and not early
                            and not self.updates and not self.receipts and not declaration and not self.pending
                            and params["threadId"] == self.thread, "Unexpected configuration")
                    if item != HIGH:
                        self._stop("route_drift", "route_drift")
                    if not self.turn:
                        early = row
                        continue
                    require(params["turnId"] == self.turn, "Unscoped configuration")
                    self.updates += 1
                    continue
                if kind == "additional_tools":
                    self.subcheck = "tool_catalog"
                if kind == "function_call":
                    self.subcheck = "call_declaration"
                    if not started or not user or not self.turn or not self.declarations:
                        self._reject("call_authorization")
                    if item.get("name") != "read":
                        self._reject("call_tool")
                    if item.get("namespace") not in (None, "functions"):
                        self._reject("call_namespace")
                    if declaration or item.get("call_id") in self.calls:
                        self._reject("call_duplicate")
                    key = item["call_id"]
                    self.subcheck = "read_arguments"
                    try:
                        args = fields(parse(item["arguments"]), ("path",))
                    except (ValueError, TypeError, RecursionError):
                        self._stop("controller", "protocol")
                    require(item.get("status", "completed") == "completed", "Incomplete declaration")
                    require(type(key) is str and key and type(args["path"]) is str and args["path"],
                            "Invalid read declaration")
                    declaration = key, args, self.receipts, self.retries
                    lifecycle = finished = False
                if kind == "function_call_output":
                    self.subcheck = "read_output"
                    require(declaration and finished and item["call_id"] == declaration[0], "Unbound result")
                    declaration = None
            elif method in ("item/started", "item/completed"):
                self.subcheck = "item_type"
                item = params["item"]
                if item["type"] == "userMessage" and method == "item/completed":
                    user = True
                if item["type"] == "dynamicToolCall":
                    self.subcheck = "read_lifecycle"
                    if (not declaration or item["id"] != declaration[0] or item["arguments"] != declaration[1]
                            or item["namespace"] is not None or item["tool"] != "read"):
                        self._reject("read_lifecycle")
                    if method == "item/started":
                        require(not lifecycle and item["status"] == "inProgress", "Repeated start")
                        lifecycle = True
                    else:
                        require(not waiting and not finished and item["id"] in self.calls
                                and item["status"] == "completed" and item["success"] is True, "Unsettled read")
                        finished = True
            elif method == CALL:
                self.subcheck = "read_request"
                if (not self.turn or not started or not user or not self.declarations or not declaration
                        or params.get("threadId") != self.thread or params.get("turnId") != self.turn):
                    self._reject("read_authorization")
                if params["namespace"] is not None or params["tool"] != "read":
                    self._reject("read_namespace")
                rpc = row.get("id")
                require(type(rpc) is int or (type(rpc) is str and rpc), "Invalid tool RPC")
                if waiting or params["callId"] in self.calls or rpc in self.requests:
                    self._reject("read_duplicate")
                if params["callId"] != declaration[0] or params["arguments"] != declaration[1]:
                    self._reject("read_identity")
                waiting = row
                self.deferred += int(not lifecycle or self.receipts == declaration[2])
                continue
            yield row
        self._stop("controller", "event_limit")
