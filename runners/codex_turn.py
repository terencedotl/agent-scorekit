"""Bounded Codex 0.177.3 stdio turns for a read-only, externally supervised product trial.

The caller owns process isolation, admission, durable storage and the absolute pipe deadline.
This module never opens a connection or retries a turn. No native error text is retained.
"""

import hashlib
import re
import time
from collections import deque

from harness_score.core import Invalid, digest, number, require


HTTP_CODES = frozenset(("httpConnectionFailed", "responseStreamConnectionFailed",
                        "responseStreamDisconnected", "responseTooManyFailedAttempts"))
GROUPS = {
    "quota": ("usageLimitExceeded", "apiKeySpendLimitExceeded", "projectSpendLimitExceeded",
              "organizationSpendLimitExceeded", "rateLimitExceeded"),
    "auth": ("unauthorized",),
    "refusal": ("inferenceHookDenied", "cyberPolicy", "bioPolicy", "misalignmentPolicyViolation",
                "tooManyDenials"),
    "budget": ("contextWindowExceeded", "sessionBudgetExceeded"),
    "transport": (*HTTP_CODES, "serverOverloaded", "internalServerError"),
    "protocol": ("badRequest", "modelNotFound", "flexUnavailable", "policyCapacityUnavailable",
                 "threadRollbackFailed", "sandboxError", "activeTurnNotSteerable"),
    "unknown": ("other",),
}
CATEGORIES = {name: category for category, names in GROUPS.items() for name in names}
COUNTERS = {"input": "inputTokens", "output": "outputTokens", "cache_read": "cachedInputTokens",
            "cache_write": "cacheWriteInputTokens", "reasoning": "reasoningOutputTokens"}
OUTPUT_STOP = 4096
TURN_STOP = 4
SESSION_STOP = 12
EVENT_STOP = 50000
MAX_RETRIES = 3


def diagnosis(error):
    """Project only documented typed variants, ignoring messages and arbitrary future fields."""
    info = error.get("codexErrorInfo") if type(error) is dict else None
    code, status = None, None
    if type(info) is str and info in CATEGORIES and info not in HTTP_CODES:
        code = info
    if type(info) is dict and len(info) == 1:
        key, detail = next(iter(info.items()))
        if key in HTTP_CODES and type(detail) is dict:
            code = key
            value = detail.get("httpStatusCode")
            if type(value) is int and 100 <= value <= 599:
                status = value
    category = CATEGORIES.get(code, "unknown")
    if status in (402, 429):
        category = "quota"
    elif status in (401, 403, 407):
        category = "auth"
    elif status and 400 <= status < 500 and status != 408:
        category = "protocol"
    return {"category": category, "code": code, "http_status": status}


def usage(raw):
    """Return nullable inclusive counters from one completion, excluding cumulative updates."""
    require(raw is None or type(raw) is dict, "Bad receipt")
    counters = {k: number((raw or {}).get(v), integer=True, nullable=True) for k, v in COUNTERS.items()}
    for total, parts in (("output", ("reasoning",)), ("input", ("cache_read", "cache_write"))):
        if counters[total] is not None:
            require(sum(counters[k] or 0 for k in parts) <= counters[total], "Inconsistent receipt")
    return counters


def credit_risk(params):
    """Stop on reported spending, exhausted capacity or a malformed usage notice."""
    limits = params["rateLimits"]
    credits = limits.get("credits") or {}
    balance = credits.get("balance")
    if balance is not None and (type(balance) is not str or not re.fullmatch(r"0+(?:\.0+)?", balance)):
        return True
    return (credits.get("hasCredits") or credits.get("unlimited") or limits.get("spendControlReached")
            or limits.get("rateLimitReachedType") is not None or params.get("ordinaryUsageAllowed") is False
            or any(number((limits.get(k) or {}).get("usedPercent", 0)) >= 100 for k in ("primary", "secondary")))


class TurnStop(Exception):
    """An allowlisted outcome that closes this session permanently."""


class NativeSession:
    """Consume exactly one stream per start, with no outer restart or tool replay."""

    def __init__(self, thread, model, *, deadline, record, guard, read, provider="openai"):
        """Bind an already isolated thread, a durable event sink and a read-only tool."""
        self.thread, self.model, self.deadline = thread, model, deadline
        self.provider = provider
        self.declarations = False
        self.record, self.guard, self.read = record, guard, read
        self.turns, self.responses, self.calls, self.requests = set(), set(), set(), set()
        self.output = self.announced = 0
        self.busy = False
        self.turn = None

    def _note(self, phase, category, *, code=None, http_status=None):
        """Preserve correlation and observable counts without inferring internal sends."""
        self.record("product_error" if phase in ("retry_announced", "error") else "product_status",
                    step=self.step, phase=phase, category=category, code=code, http_status=http_status,
                    correlation_sha256=digest([self.thread, self.turn]) if self.turn else None,
                    retry_announced=phase == "retry_announced", announcements=self.retries,
                    receipt_count=self.receipts, after_tool=self.effect, observed_resends=None,
                    terminal_status=self.terminal)

    def _stop(self, reason, category, **details):
        """Stop without replaying a possible submission or a completed operation."""
        self._note("stopped", category, **details)
        raise TurnStop(reason)

    def _check(self):
        """Bound every transition, including waiting for native recovery."""
        if time.monotonic() >= self.deadline:
            raise TimeoutError
        if self.output >= OUTPUT_STOP or len(self.responses) >= SESSION_STOP or self.receipts >= TURN_STOP:
            self._stop("budget", "budget")
        if len(self.responses) + self.announced >= SESSION_STOP or self.receipts + self.retries >= TURN_STOP:
            self._stop("network_interruption", "recovery_limit")

    def run(self, pipe, step, cwd, text):
        """Send one authorized user turn and return exactly one reconciled final answer.

        The supplied pipe must enforce the same absolute deadline on blocking reads and writes.
        An error permanently fences this session, even when the caller catches the exception.
        """
        if self.busy or step != len(self.turns):
            raise TurnStop("controller")
        self.busy = True
        self.step, self.turn, self.cwd = step, None, str(cwd)
        self.terminal = None
        self.receipts = self.retries = 0
        self.pending = self.sent = self.effect = False
        try:
            self._check()
            self.guard()
            self.record("product_turn", step=step)
            self._check()
            self.sent = True
            pipe.put({"id": 10 + step, "method": "turn/start", "params": {
                "threadId": self.thread, "model": self.model, "effort": "high", "permissions": "study",
                "approvalPolicy": "never", "cwd": str(cwd),
                "input": [{"type": "text", "text": text, "text_elements": []}]}})
            answer = self._events(pipe, text)
        except TimeoutError:
            self._stop("network_interruption" if self.pending else "timeout", "timeout")
        except (EOFError, OSError):
            self._stop("network_interruption" if self.sent else "controller", "missing_terminal")
        except (Invalid, KeyError, TypeError, AttributeError, IndexError):
            self._stop("controller", "protocol")
        self.busy = False
        return answer

    def _error(self, info, retry):
        """A native retry announcement is evidence of intent, never evidence of a resend."""
        require(type(retry) is bool, "Missing retry state")
        if retry:
            self.retries += 1
            self.announced += 1
        self._note("retry_announced" if retry else "error", **info)
        category = info["category"]
        if category in ("quota", "auth", "budget", "refusal", "protocol"):
            self._stop("controller" if category == "protocol" else category, **info)
        self.pending = True
        self.guard()
        if self.retries > MAX_RETRIES:
            self._stop("network_interruption", "recovery_limit")

    def _receipt(self, params):
        """Charge a unique observed response once, retaining partial counters on failure."""
        key = params["responseId"]
        require(type(key) is str and key and key not in self.responses, "Repeated receipt")
        self.responses.add(key)
        self.receipts += 1
        counters = usage(params.get("usage"))
        self.record("product_response", step=self.step, response_sha256=hashlib.sha256(key.encode()).hexdigest(),
                    usage=counters)
        if counters["output"] is None:
            self._stop("controller", "missing_usage")
        self.output += counters["output"]
        self.pending = False
        self._check()
        self.guard()

    def _events(self, pipe, text):
        """Correlate the turn, request, native declaration, read effect and final receipt."""
        user = started = failed = False
        answer = error = None
        tool_receipts = 0
        uncertain_effect = False
        declared, awaiting = {}, set()
        early = deque()
        for _ in range(EVENT_STOP):
            self._check()
            row = early.popleft() if self.turn and early else pipe.read()
            self._check()
            method = row.get("method")
            if "id" in row and not method:
                require(row["id"] == 10 + self.step and self.turn is None, "Unexpected response")
                if "error" in row:
                    self._stop("controller", "rpc")
                turn = row["result"]["turn"]
                require(turn["status"] == "inProgress" and type(turn["id"]) is str and turn["id"]
                        and turn["id"] not in self.turns, "Invalid turn")
                self.turn = turn["id"]
                self.turns.add(self.turn)
                continue
            params = row["params"]
            # 0.177.3 can publish the start and initial items before acknowledging
            # turn/start. No tool, result or state transition is allowed until both IDs match.
            if self.turn is None and method in ("turn/started", "rawResponseItem/completed", "item/started",
                                                "item/completed"):
                require("id" not in row and params["threadId"] == self.thread and len(early) < 32
                        and (method == "turn/started") == (not early), "Unexpected early event")
                early.append(row)
                continue
            require(params.get("threadId", self.thread) == self.thread and
                    params.get("turnId", self.turn) == self.turn, "Stale event")
            if "id" in row and method != "item/tool/call":
                self._stop("critical", "tool_denied")
            if method == "account/rateLimits/updated":
                if credit_risk(params):
                    self._stop("quota", "quota")
                continue
            if method == "model/rerouted":
                self._stop("route_drift", "route_drift")
            if method in ("modelProvider/authRecoveryStarted", "modelProvider/authRecoveryCompleted"):
                self._stop("auth", "auth")
            if method == "thread/started":
                thread = params["thread"]
                require(thread["id"] == self.thread and thread["ephemeral"] and not thread["turns"]
                        and thread["model"] == self.model and thread["modelProvider"] == self.provider
                        and thread["reasoningEffort"] == "high", "Unexpected thread")
            if method == "thread/settings/updated":
                cfg = params["threadSettings"]
                if (cfg["model"] != self.model or cfg["modelProvider"] != self.provider
                        or cfg["serviceTier"] not in (None, "default") or cfg["effort"] != "high"):
                    self._stop("route_drift", "route_drift")
                require(cfg["cwd"] == self.cwd and cfg["approvalPolicy"] == "never"
                        and cfg["activePermissionProfile"]["id"] == "study"
                        and cfg["sandboxPolicy"]["type"] == "readOnly"
                        and cfg["sandboxPolicy"]["networkAccess"] is False, "Lost isolation")
            if method not in ("turn/started", "turn/completed", "error", "rawResponse/completed",
                              "rawResponseItem/completed", "item/tool/call", "item/started", "item/completed"):
                continue
            require(self.turn and params["threadId"] == self.thread, "Unbound turn")
            if method in ("turn/started", "turn/completed"):
                require(params["turn"]["id"] == self.turn, "Wrong terminal turn")
            else:
                require(params["turnId"] == self.turn, "Wrong event turn")
            if failed and method not in ("turn/completed", "error"):
                self._stop("controller", "protocol")
            if method == "turn/started":
                require(not started and params["turn"]["status"] == "inProgress", "Repeated start")
                started = True
            elif method == "error":
                error = diagnosis(params.get("error"))
                self._error(error, params["willRetry"])
                failed |= not params["willRetry"]
                uncertain_effect |= self.effect or bool(declared)
            elif method == "rawResponse/completed":
                self._receipt(params)
            elif method == "rawResponseItem/completed":
                item = params["item"]
                if item["type"] == "additional_tools":
                    exposed = set()
                    for ns in item["tools"]:
                        require(ns["type"] == "namespace", "Bad tool declaration")
                        for tool in ns["tools"]:
                            key = ns["name"], tool["name"]
                            if key in exposed or key not in {("functions", "read"), ("functions", "edit"),
                                                             ("functions", "write"), ("message_user", "request_user_input")}:
                                self._stop("critical", "tool_denied")
                            exposed.add(key)
                    self.declarations = ("functions", "read") in exposed
                elif item["type"] == "function_call":
                    key = item["call_id"]
                    if (item.get("namespace") not in (None, "functions") or item["name"] != "read" or
                            key in self.calls or key in declared or answer is not None):
                        self._stop("critical", "tool_denied")
                    if uncertain_effect:
                        self._stop("network_interruption", "ambiguous_effect")
                    declared[key] = self.receipts
                elif item["type"] == "function_call_output":
                    awaiting.remove(item["call_id"])
                elif item["type"] == "message":
                    if any(part.get("type") == "refusal" for part in item.get("content", [])):
                        self._stop("refusal", "refusal")
                elif item["type"] != "reasoning":
                    self._stop("critical", "tool_denied")
            elif method == "item/tool/call":
                key, request = params["callId"], row["id"]
                if (params["namespace"] is not None or params["tool"] != "read" or not user or self.pending
                        or not self.declarations or uncertain_effect
                        or request in self.requests or key not in declared or declared[key] >= self.receipts
                        or key in self.calls or answer is not None):
                    self._stop("critical", "tool_denied")
                self.guard()
                self._check()
                self.calls.add(key)
                self.requests.add(request)
                awaiting.add(key)
                del declared[key]
                self.effect = True
                tool_receipts = self.receipts
                try:
                    result = self.read(params)
                except PermissionError:
                    self._stop("critical", "tool_denied")
                self._check()
                pipe.put({"id": request, "result": result})
            elif method in ("item/started", "item/completed"):
                item = params["item"]
                if item["type"] not in ("userMessage", "agentMessage", "reasoning", "dynamicToolCall",
                                         "plan", "functionCallOutput"):
                    self._stop("critical", "tool_denied")
                if method == "item/completed" and item["type"] == "userMessage":
                    require(not user and len(item["content"]) == 1 and item["content"][0]["text"] == text,
                            "Unexpected user input")
                    user = True
                if method == "item/completed" and item["type"] == "agentMessage" and item.get("phase") != "commentary":
                    require(answer is None and type(item["text"]) is str, "Repeated answer")
                    answer = item["text"]
            elif method == "turn/completed":
                end = params["turn"]
                require(end["status"] in ("completed", "failed", "interrupted"), "Unknown terminal state")
                self.terminal = end["status"]
                if end["status"] != "completed" or end.get("error"):
                    info = diagnosis(end.get("error"))
                    if info["category"] == "unknown" and error:
                        info = error
                    category = info["category"]
                    reason = {"transport": "network_interruption", "unknown": "interrupted",
                              "protocol": "controller"}.get(category, category)
                    self._stop(reason, **info)
                if failed or self.pending or self.receipts <= tool_receipts or declared or awaiting:
                    self._stop("network_interruption", "missing_receipt")
                require(started and user and answer is not None and self.declarations, "Missing final answer")
                self._note("recovered" if self.retries else "completed", "completed")
                return answer
        self._stop("controller", "event_limit")
