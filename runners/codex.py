"""Use Codex app-server over stdio with a two-response loopback-only provider."""

import hashlib
import json
import secrets
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from harness_score.core import Invalid, canonical, digest, parse, require

from .isolation import check_boundary, sandbox

# This bundled catalog label selects the native freeform patch tool. No OpenAI model is served.
CATALOG_ALIAS = "gpt-5.5"
PROVIDER = "offline"
MAX_BODY = 2**20
SETTINGS = (
    'approval_policy="on-request"', "features.plugins=false", "features.apps=false",
    "features.shell_tool=false", "features.shell_snapshot=false", "features.multi_agent=false",
    'model_provider="offline"', 'model_providers.offline.name="offline"',
    'model_providers.offline.wire_api="responses"', "model_providers.offline.requires_openai_auth=false",
    "model_providers.offline.request_max_retries=0", "model_providers.offline.stream_max_retries=0",
    'model_reasoning_effort="none"', "check_for_update_on_startup=false", "analytics.enabled=false",
    "model_providers.offline.supports_websockets=false", 'web_search="disabled"',
)


def response(prompt, first):
    """Script a native patch, then a short reply, using only the original visible input."""
    original = parse(prompt)["dispatch.json"]
    state = parse(original)
    choices = [(route["priority"], route["key"]) for route in state["routes"] if route["enabled"]]
    target = min(key for priority, key in choices if priority == max(p for p, _ in choices))
    if target != state["default"]:
        state.update(default=target, rev=state["rev"] + 1)
    if first:
        patch = ["*** Begin Patch", "*** Update File: dispatch.json", "@@"]
        patch.extend("-" + line for line in original.splitlines())
        patch.extend("+" + line for line in json.dumps(state, indent=2).splitlines())
        item = {"id": "fn_patch", "type": "custom_tool_call", "call_id": "call_patch",
                "name": "apply_patch", "input": "\n".join([*patch, "*** End Patch"]), "status": "completed"}
    else:
        text = json.dumps({"default": target, "rev": state["rev"]})
        item = {"id": "msg_final", "type": "message", "role": "assistant", "phase": "final_answer",
                "status": "completed", "content": [{"type": "output_text", "text": text}]}
    result = {"id": "resp_patch" if first else "resp_final", "model": CATALOG_ALIAS, "object": "response",
              "status": "completed", "output": [item]}
    events = [{"type": "response.created", "response": dict(result, status="in_progress", output=[])},
              {"type": "response.output_item.done", "output_index": 0, "item": item},
              {"type": "response.completed", "response": result}]
    return b"".join(b"event: " + e["type"].encode() + b"\ndata: " + canonical(e) + b"\n\n" for e in events)


class FixtureHandler(BaseHTTPRequestHandler):
    """Accept only the two keyless Responses requests from this one smoke test."""

    timeout = 2

    def log_message(self, *args):
        """Discard URLs, headers and provider content."""

    def do_POST(self):
        """Validate the route, payload and previous tool result without retaining raw data.

        Reject requests containing the reviewer Skill under either public name.
        """
        server = self.server
        try:
            require(self.path == server.endpoint + "/responses" and server.calls < 2
                    and not any(k in self.headers for k in ("Authorization", "Cookie", "X-API-Key",
                                                            "Proxy-Authorization", "Transfer-Encoding")),
                    "Unexpected request")
            length = int(self.headers["Content-Length"])
            require(0 < length <= MAX_BODY, "Invalid provider input size")
            raw = self.rfile.read(length)
            data = parse(raw.decode())
            require(data["model"] == CATALOG_ALIAS and data["reasoning"]["effort"] == "none",
                    "Unexpected model or effort")
            tools = sorted(t.get("name", t["type"]) for t in data["tools"])
            require("apply_patch" in tools and set(tools) <= {"apply_patch", "view_image", "tool_search"},
                    "Unexpected tool capability")
            messages = [i for i in data["input"] if i.get("role") == "user"]
            require(messages[-1]["content"][0]["text"] == server.prompt, "Task differs")
            require(not any(marker in raw for marker in (b"harness-score/SKILL.md", b"agent-scorekit/SKILL.md",
                                                           b"oracle.json")),
                    "Evaluator leaked into host input")
            results = [i for i in data["input"] if i.get("type") == "custom_tool_call_output"]
            if server.calls:
                require(len(results) == 1 and results[0]["call_id"] == "call_patch"
                        and results[0]["output"].startswith("Exit code: 0\n") and tools == server.tools,
                        "Patch did not complete")
            else:
                require(not results, "Unexpected prior result")
            body = response(server.prompt, not server.calls)
            server.tools = tools
            server.calls += 1
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ValueError, KeyError, IndexError, TypeError, OSError):
            server.invalid = True
            self.send_error(400)


def exchange(proc, cwd, prompt, trace):
    """Bind the requested thread, turn, user task, file change and terminal event."""
    def send(method, params, key=None):
        """Write one strictly framed app-server request."""
        request = {"method": method, "params": params}
        if key is not None:
            request["id"] = key
        proc.stdin.write(canonical(request) + b"\n")
        proc.stdin.flush()

    send("initialize", {"clientInfo": {"name": "local-adapter", "version": "1.0"}}, 1)
    thread = turn = None
    events = []
    trace["events"] = events
    for _ in range(256):
        raw = proc.stdout.readline(MAX_BODY + 1)
        require(raw and len(raw) <= MAX_BODY, "Missing or oversized server event")
        row = parse(raw.decode())
        require("error" not in row, "App-server request failed")
        if "id" in row:
            result = row["result"]
            if row["id"] == 1:
                send("initialized", {})
                send("config/read", {"includeLayers": False, "cwd": str(cwd)}, 4)
            elif row["id"] == 4:
                settings = result["config"]
                require(settings["model_provider"] == PROVIDER and
                        all(settings["features"][key] is False for key in
                            ("plugins", "apps", "shell_tool", "multi_agent", "shell_snapshot")),
                        "Unexpected enabled capability")
                trace["plugin_discovery_disabled"] = True
                send("thread/start", {"cwd": str(cwd), "ephemeral": True, "model": CATALOG_ALIAS,
                     "modelProvider": PROVIDER, "sandbox": "workspace-write", "approvalPolicy": "on-request"}, 2)
            elif row["id"] == 2:
                require(thread is None and result["modelProvider"] == PROVIDER and result["model"] == CATALOG_ALIAS,
                        "Unknown provider or duplicate thread")
                require(trace.get("plugin_discovery_disabled") and not result.get("instructionSources")
                        and result["cwd"] == str(cwd), "Unexpected resource or workspace")
                thread = result["thread"]["id"]
                trace["session_sha256"] = digest(thread)
                send("turn/start", {"threadId": thread, "input": [{"type": "text", "text": prompt}],
                     "effort": "none", "sandboxPolicy": {"type": "externalSandbox",
                                                         "networkAccess": "restricted"}}, 3)
            elif row["id"] == 3:
                require(turn is None and result["turn"]["status"] == "inProgress", "Invalid turn start")
                turn = result["turn"]["id"]
                trace["turn_sha256"] = digest(turn)
            else:
                raise Invalid("Unexpected server request")
            continue
        method, params = row["method"], row.get("params", {})
        if method not in ("thread/started", "turn/started", "item/completed", "turn/completed"):
            continue
        if method == "thread/started":
            require(thread and params["thread"]["id"] == thread, "Wrong thread")
            events.append(method)
            continue
        require(thread and turn and params["threadId"] == thread and
                (params["turnId"] if method == "item/completed" else params["turn"]["id"]) == turn,
                "Wrong thread or turn")
        if method == "item/completed":
            item = params["item"]
            if item["type"] == "userMessage":
                require(item["content"][0]["text"] == prompt, "Unmatched task input")
                trace["prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
            elif item["type"] == "fileChange":
                changes = item["changes"]
                require(item["status"] == "completed" and len(changes) == 1 and
                        changes[0]["path"] == str(cwd / "dispatch.json"), "Invalid file change")
            elif item["type"] == "agentMessage":
                trace["reply"] = parse(item["text"])
            events.append(item["type"])
        else:
            events.append(method)
            if method == "turn/completed":
                require(params["turn"]["status"] == "completed" and not params["turn"]["error"],
                        "Unsuccessful turn")
                return
    raise Invalid("Missing terminal event")


def codex(root, executable, library, prompt, trace, deadline):
    """Launch the pinned app-server with only a single IPv4 loopback destination."""
    with HTTPServer(("127.0.0.1", 0), FixtureHandler) as server:
        server.endpoint = "/" + secrets.token_hex(16) + "/v1"
        server.prompt, server.calls, server.invalid = prompt, 0, False
        port = server.server_port
        check_boundary(root, port)
        trace["checked_ms"] = time.time_ns() // 1_000_000
        command, settings = sandbox(root, executable, library, port)
        command.extend(["app-server", "--stdio"])
        base = f'http://127.0.0.1:{port}{server.endpoint}'
        for cfg in (*SETTINGS, f'model_providers.offline.base_url="{base}"'):
            command.extend(["-c", cfg])
        listener = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        listener.start()
        try:
            trace["started_ms"] = time.time_ns() // 1_000_000
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, **settings) as proc:
                expired = threading.Event()

                def stop():
                    """Record a deadline expiry separately from an invalid transcript."""
                    expired.set()
                    proc.kill()

                timer = threading.Timer(deadline, stop)
                timer.start()
                try:
                    exchange(proc, root / "work", prompt, trace)
                    proc.stdin.close()
                    proc.wait()
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    trace["process_exit"] = proc.wait()
                    timer.cancel()
                    timer.join()
                    if expired.is_set():
                        raise subprocess.TimeoutExpired("codex", deadline)
        finally:
            server.shutdown()
            listener.join()
            trace.update(requests=server.calls, local_http_requests=server.calls)
        require(trace["process_exit"] == 0 and server.calls == 2 and not server.invalid, "Host execution failed")
        trace.update(provider=PROVIDER, model="route-script-v1", catalog_alias=CATALOG_ALIAS,
                     effort="none", tools=server.tools, plugins=[])
